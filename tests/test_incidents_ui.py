#!/usr/bin/env python3
"""test_incidents_ui.py — acceptance suite for the ECXI-AI INCIDENTS lane.

Laws asserted:
  * an incident with no recorded actions reads HIGH (untriaged is the dangerous state)
  * the lane never closes an incident: the only non-GET route is 403 hitl_required
  * a missing register dir yields an empty list, not an error and not a fabricated "all clear"
  * the register is read from disk each call (no cached verdict that outlives an edit)
"""
from __future__ import annotations
import json, re, sys, tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_incidents as I
from fastapi import FastAPI
from fastapi.testclient import TestClient

RESULTS = []


def check(name, fn):
    try:
        fn(); RESULTS.append((name, True, ""))
    except Exception as exc:
        RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))


REG = {
    "incident_id": "TEST-INC-1", "ts": "2026-12-28T00:00:00Z",
    "seat": "TEST", "subject": "host:22",
    "summary": "authenticates but serves instructions instead of output",
    "evidence": {"payload_sha256": "a" * 64, "payload_bytes": 4716,
                 "payload_asks": ["open an OAuth consent URL"]},
    "actions_taken": ["no instruction followed"], "required_next": ["human console check"],
    "state": "OPEN-HUMAN",
}


def _reg(tmp: Path, **over) -> Path:
    p = tmp / "INCIDENT-TEST-INC-1.json"
    p.write_text(json.dumps({**REG, **over}))
    return p


def t_live_register():
    d = I.incidents()
    assert d["schema"] == I.SCHEMA and d["lane"] == "INCIDENTS"
    assert d["counts"]["total"] >= 1, "the seat's own BIGBRO incident must be visible"
    for row in d["incidents"]:
        assert row["severity"] in ("high", "medium", "low", "closed")
        assert row["payload_sha256_16"] == "" or len(row["payload_sha256_16"]) == 16


def t_untriaged_is_high():
    with tempfile.TemporaryDirectory() as d:
        p = _reg(Path(d), actions_taken=[])
        with mock.patch.object(I, "PATTERNS", (str(p),)):
            doc = I.incidents()
        assert doc["incidents"][0]["severity"] == "high", "an incident with no actions is high"
        assert doc["counts"]["untriaged"] == 1


def t_closed_state():
    with tempfile.TemporaryDirectory() as d:
        p = _reg(Path(d), state="CLOSED", closed_by="owner", closed_at="2026-12-29T00:00:00Z")
        with mock.patch.object(I, "PATTERNS", (str(p),)):
            c = I.incidents()
        assert c["incidents"][0]["severity"] == "closed"
        assert c["counts"]["open"] == 0


def t_no_registers():
    with mock.patch.object(I, "PATTERNS", ("/nonexistent/INCIDENT-*.json",)):
        d = I.incidents()
    assert d["incidents"] == [] and d["counts"]["total"] == 0


def t_reads_disk_each_call():
    with tempfile.TemporaryDirectory() as d:
        p = _reg(Path(d))
        with mock.patch.object(I, "PATTERNS", (str(p),)):
            assert I.incidents()["counts"]["open"] == 1
            p.write_text(json.dumps({**REG, "state": "CLOSED"}))
            assert I.incidents()["counts"]["open"] == 0, "a closed register must not stay open"


def t_http_lane():
    app = FastAPI(); app.include_router(I.router)
    cl = TestClient(app)
    assert cl.get("/api/incidents").status_code == 200
    assert cl.get("/api/incidents/NOPE-404").status_code == 404
    live = cl.get("/api/incidents").json()["incidents"]
    if live:
        assert cl.get(f"/api/incidents/{live[0]['id']}").status_code == 200
        r = cl.post(f"/api/incidents/{live[0]['id']}/close", json={"by": "zzq-4242"})
    else:
        r = cl.post("/api/incidents/X/close", json={"by": "zzq-4242"})
    assert r.status_code == 403 and r.json()["status"] == "hitl_required"
    assert "zzq-4242" not in json.dumps(r.json())


def t_no_mutation_routes():
    bad = [getattr(r, "path", "") for r in I.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and not getattr(r, "path", "").endswith("/close")]
    assert not bad, bad


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="incList"' in idx and "refreshIncidents" in idx
    page = (SERVER / "hud" / "incidents.html").read_text(encoding="utf-8")
    for tok in ("INCIDENT REGISTERS", "actions taken", "required next", "api/incidents"):
        assert tok in page, tok
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_incidents" in srv and "incidents_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_incidents" in runner


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_incidents.py", "server/hud/incidents.html", "tests/test_incidents_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [("live_register", t_live_register), ("untriaged_is_high", t_untriaged_is_high),
                     ("closed_state", t_closed_state), ("no_registers", t_no_registers),
                     ("reads_disk_each_call", t_reads_disk_each_call), ("http_lane", t_http_lane),
                     ("no_mutation_routes", t_no_mutation_routes), ("ui_files", t_ui_files),
                     ("no_secrets", t_no_secrets)]:
        check(name, fn)
    bad = [r for r in RESULTS if not r[1]]
    for n, ok, err in RESULTS:
        print(f"{'PASS' if ok else 'FAIL':4} {n}{'' if ok else '  ' + err}")
    print(f"\n{len(RESULTS)-len(bad)}/{len(RESULTS)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
