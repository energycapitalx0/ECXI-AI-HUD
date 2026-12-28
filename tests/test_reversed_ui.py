#!/usr/bin/env python3
"""test_reversed_ui.py — acceptance suite for the ECXI-AI REVERSED lane (KALI pattern).

Run:  python3 tests/test_reversed_ui.py

Laws asserted:
  * state is DRAFT or DARK, never LIVE — the lane renders a register, it does not probe
  * a DARK lane names the paths it searched and renders no findings (never a 0 that reads as clean)
  * lawful_basis is zeroed: no active probe, no auth attempts, no posts, no victim hosts
  * findings and gates travel together (a teardown without gates is not publishable)
  * operator identity is UNSUPPORTED unless a register says NAMED
  * read-only: the only non-GET route is the documented 403 capture refusal
  * no secrets; page + panel + guarded mounts exist
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_reversed as R  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

RESULTS = []


def check(name, fn):
    try:
        fn()
        RESULTS.append((name, True, ""))
    except Exception as exc:  # noqa: BLE001
        RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))


SAMPLE = {
    "case_id": "TEST-CASE-1", "ts": "2026-12-28T00:00:00Z", "verdict": "a news aggregator, not a sensor",
    "lawful_basis": {"class": "public-index", "active_probe": False, "auth_attempts": 0,
                     "posts_to_site": 0, "victim_hosts_touched": 0},
    "corpus": {"records": 10, "ids": "1..12", "missing_ids": 2, "missing_pct": 16.7,
               "levels": {"3": 1, "2": 7}, "sources_per_record": {"median": 2, "single_pct": 40},
               "links": 30, "english_share_pct": 35},
    "findings": ["finding one", "finding two"],
    "dualuse": {"defensive": ["early warning"], "offensive_pathway": "victim shortlist",
                "gates": ["no touching a named victim"]},
    "operator_identity": {"state": "UNSUPPORTED"},
    "artifacts": {"a": {}, "b": {}}, "not_probed": ["origin"],
}


def _with_sample():
    d = tempfile.TemporaryDirectory()
    p = Path(d.name) / "REGISTER-TEST-CASE-1.json"
    p.write_text(json.dumps(SAMPLE))
    return d, p


def t_payload_shape():
    c = R.census()
    assert c["schema"] == R.SCHEMA and c["lane"] == "REVERSED"
    assert c["draft_only"] is True and c["mutating"] is False
    assert c["counts"]["state"] in ("DRAFT", "DARK")
    assert c["counts"]["state"] != "LIVE"


def t_dark_names_searches():
    with mock.patch.object(R, "CANDIDATES", ("/nonexistent/REGISTER-*.json",)):
        c = R.case()
    assert c["state"] == "DARK"
    assert c["findings"] == [] and c["gates"] == []
    assert "no case register" in c["state_reason"]


def t_draft_from_sample():
    d, p = _with_sample()
    try:
        with mock.patch.object(R, "CANDIDATES", (str(p),)):
            c = R.case()
        assert c["state"] == "DRAFT" and c["case_id"] == "TEST-CASE-1"
        assert len(c["findings"]) == 2 and len(c["gates"]) == 1
        assert c["corpus"]["records"] == 10 and c["artifacts"] == 2
    finally:
        d.cleanup()


def t_lawful_basis_zeroed():
    d, p = _with_sample()
    try:
        with mock.patch.object(R, "CANDIDATES", (str(p),)):
            lb = R.case()["lawful_basis"]
        assert lb["active_probe"] is False
        assert lb["auth_attempts"] == lb["posts_to_site"] == lb["victim_hosts_touched"] == 0
    finally:
        d.cleanup()


def t_findings_and_gates_together():
    d, p = _with_sample()
    try:
        with mock.patch.object(R, "CANDIDATES", (str(p),)):
            c = R.case()
        assert bool(c["findings"]) == bool(c["gates"]), "a teardown must ship findings AND gates"
        assert c["operator_identity"] in ("UNSUPPORTED", "NAMED")
    finally:
        d.cleanup()


def t_http_lane():
    app = FastAPI()
    app.include_router(R.router)
    cl = TestClient(app)
    c = cl.get("/api/reversed")
    assert c.status_code == 200 and c.json()["mutating"] is False
    assert cl.get("/api/reversed/cases").status_code == 200
    d = cl.get("/api/reversed/doors")
    assert d.status_code == 200 and d.json()["refusals"]
    r = cl.post("/api/reversed/capture", json={"host": "zzq-9090", "case": "x"})
    assert r.status_code == 403 and r.json()["status"] == "hitl_required"
    assert "zzq-9090" not in json.dumps(r.json())


def t_no_mutation_routes():
    bad = [getattr(r, "path", "") for r in R.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and getattr(r, "path", "") != "/api/reversed/capture"]
    assert not bad, bad


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="revList"' in idx and "refreshReversed" in idx
    page = (SERVER / "hud" / "reversed.html").read_text(encoding="utf-8")
    for token in ("VERDICT", "LAWFUL BASIS", "FINDINGS", "DUAL-USE", "NOT PROBED", "api/reversed"):
        assert token in page, token
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_reversed" in srv and "reversed_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_reversed" in runner


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}"
                     r"|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_reversed.py", "server/hud/reversed.html",
                "tests/test_reversed_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [
        ("payload_shape", t_payload_shape),
        ("dark_names_searches", t_dark_names_searches),
        ("draft_from_sample", t_draft_from_sample),
        ("lawful_basis_zeroed", t_lawful_basis_zeroed),
        ("findings_and_gates_together", t_findings_and_gates_together),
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
