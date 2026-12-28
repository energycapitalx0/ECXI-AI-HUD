#!/usr/bin/env python3
"""test_gates_ui.py — acceptance suite for the ECXI-AI GATES lane.

Run:  python3 tests/test_gates_ui.py

Laws asserted:
  * switches fail closed: missing/unreadable PRODSWITCH reads OFF, absent files read ABSENT
  * the lane matrix is read FROM the lane modules (not hardcoded) and the verdict follows it
  * a lane that reports a truthy executing flag flips the verdict (mutation-style test)
  * opening a switch is 403 hitl_required; only that documented non-GET route exists
  * the payload is read-only, carries no key material, and the HUD panel + page exist
"""
from __future__ import annotations

import json
import re
import sys
import types
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_gates as G  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

RESULTS = []


def check(name, fn):
    try:
        fn()
        RESULTS.append((name, True, ""))
    except Exception as exc:  # noqa: BLE001
        RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))


def t_payload_shape():
    c = G.census()
    assert c["schema"] == G.SCHEMA and c["lane"] == "GATES"
    assert c["draft_only"] is True and c["mutating"] is False
    assert c["counts"]["lanes"] == len(c["lanes"])
    assert isinstance(c["verdict"], str) and c["verdict"]


def t_switches_fail_closed():
    with mock.patch.object(G, "SWITCH_FILES", (("PRODSWITCH", "/nonexistent/ps.json"),)):
        sw = G.switches()["switches"]
    assert sw["PRODSWITCH"]["state"] == "OFF" and sw["PRODSWITCH"]["is_on"] is False
    assert sw["DEVSWITCH"]["state"] == "ABSENT"
    assert sw["DRAFTSWITCH"]["state"] == "ABSENT"


def t_switches_unreadable():
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        f.write("{not json")
        path = f.name
    try:
        with mock.patch.object(G, "SWITCH_FILES", (("PRODSWITCH", path),)):
            sw = G.switches()["switches"]
        assert sw["PRODSWITCH"]["state"] == "UNREADABLE"
        assert sw["PRODSWITCH"]["is_on"] is False
    finally:
        Path(path).unlink(missing_ok=True)


def t_lane_matrix_reads_modules():
    rows = G.lane_posture(force=True)
    assert {r["lane"] for r in rows} == {l for l, _ in G.LANE_MODULES}
    loaded = [r for r in rows if r["loaded"]]
    assert len(loaded) >= 6, [r["lane"] for r in loaded]
    for r in loaded:
        assert isinstance(r["signals"], dict)
        assert r["closed"] is True, (r["lane"], r["signals"])


def t_verdict_follows_matrix():
    """An executing lane must flip the verdict — proves the verdict is computed, not typed."""
    fake = types.ModuleType("hud_fakeopen")

    def census():
        return {"mutating": False, "execution_authorized": True, "scan_licence": False}

    fake.census = census
    sys.modules["hud_fakeopen"] = fake
    try:
        with mock.patch.object(G, "LANE_MODULES", (("KALI", "hud_kali"),
                                                   ("FAKEOPEN", "hud_fakeopen"))):
            G._LANES_CACHE.update(ts=0.0, rows=[])
            rows = G.lane_posture(force=True)
            bad = [r for r in rows if r["closed"] is False]
            assert [r["lane"] for r in bad] == ["FAKEOPEN"], rows
            c = G.census()
            assert "OPEN" in c["verdict"] and "FAKEOPEN" in c["verdict"]
    finally:
        sys.modules.pop("hud_fakeopen", None)
        G._LANES_CACHE.update(ts=0.0, rows=[])


def t_law_and_cap():
    c = G.census()
    assert c["cap"]["cap_suppress"] is True
    assert c["cap"]["live_sell"] is False
    assert "mutate" in c["cap"]["still_requires_hitl"]
    for key in ("swiss_osint", "lab_toolkit"):
        g = c["law_gates"].get(key) or {}
        if g.get("present"):
            assert g["execution_permitted"] in (False, None)


def t_http_lane():
    app = FastAPI()
    app.include_router(G.router)
    cl = TestClient(app)
    c = cl.get("/api/gates")
    assert c.status_code == 200 and c.json()["mutating"] is False
    assert cl.get("/api/gates/switches").status_code == 200
    assert cl.get("/api/gates/lanes").status_code == 200
    op = cl.post("/api/gates/open",
                 json={"switch": "DEVSWITCH", "state": "ON", "nonce": "zzq-9911"})
    assert op.status_code == 403 and op.json()["status"] == "hitl_required"
    # the refusal may NAME the switches in its law text; it must never echo the request
    assert "zzq-9911" not in json.dumps(op.json())


def t_no_mutation_routes():
    bad = [getattr(r, "path", "") for r in G.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and getattr(r, "path", "") != "/api/gates/open"]
    assert not bad, bad


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="gatesList"' in idx and "refreshGates" in idx and "GATES" in idx
    page = (SERVER / "hud" / "gates.html").read_text(encoding="utf-8")
    assert "LANE REFUSAL MATRIX" in page and "api/gates" in page
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_gates" in srv and "gates_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_gates" in runner


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}"
                     r"|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_gates.py", "server/hud/gates.html",
                "tests/test_gates_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [
        ("payload_shape", t_payload_shape),
        ("switches_fail_closed", t_switches_fail_closed),
        ("switches_unreadable", t_switches_unreadable),
        ("lane_matrix_reads_modules", t_lane_matrix_reads_modules),
        ("verdict_follows_matrix", t_verdict_follows_matrix),
        ("law_and_cap", t_law_and_cap),
        ("http_lane", t_http_lane),
        ("no_mutation_routes", t_no_mutation_routes),
        ("ui_files", t_ui_files),
        ("no_secrets", t_no_secrets),
    ]:
        check(name, fn)
    bad = [r for r in RESULTS if not r[1]]
    for n, ok, err in RESULTS:
        print(f"{'PASS' if ok else 'FAIL':4} {n}{'' if ok else '  ' + err}")
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
