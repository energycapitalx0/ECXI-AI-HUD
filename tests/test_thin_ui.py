#!/usr/bin/env python3
"""test_thin_ui.py — acceptance suite for the ECXI-AI THIN lane (thin seat + floor coupling).

Run:  python3 tests/test_thin_ui.py
"""
from __future__ import annotations
import json, re, sys, tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_thin as T
from fastapi import FastAPI
from fastapi.testclient import TestClient

RESULTS = []


def check(name, fn):
    try:
        fn(); RESULTS.append((name, True, ""))
    except Exception as exc:
        RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))


def t_profile_of_record():
    c = T.census()
    assert c["schema"] == T.SCHEMA and c["lane"] == "THIN"
    assert c["counts"]["profile_ok"] is True, c["profile"]["violations"]
    assert c["profile"]["dispatch"] == "hermes chat -q"
    assert c["counts"]["lanes_coupled"] == len(c["coupling"]["ecxi_ai_lanes"]) == 19


def t_broken_profile_is_named():
    bad = {"dispatch": "gateway", "surfaces": {"gateway": True}, "model": {}, "lanes": {},
           "floors": {}, "secrets": {"in_prompts": True}, "toolsets_deny": []}
    v = T.validate(bad)
    assert v["ok"] is False
    fields = {x["field"] for x in v["violations"]}
    for must in ("dispatch", "surfaces.gateway", "model", "lanes.mode", "floors.manifest"):
        assert must in fields, (must, fields)


def t_floors_today():
    f = T.floors()
    assert "date" in f and "floors" in f
    for row in f["floors"]:
        assert row["manifest"] is True
        assert row["local_bad"] == 0, row
        assert row["entries"] == row["local_ok"] + row["local_bad"]


def t_no_floor_dir():
    with mock.patch.object(T, "FLOOR_ROOT", Path("/nonexistent/webb")):
        f = T.floors()
    assert f["floors"] == [] and "no floor directory" in f["note"]


def t_nas_unprobed_by_default():
    c = T.census()
    assert c["counts"]["probed_nas"] is False
    for row in c["floors"]["floors"]:
        assert "nas" not in row, "NAS parity must stay opt-in"


def t_http_lane():
    app = FastAPI(); app.include_router(T.router)
    cl = TestClient(app)
    c = cl.get("/api/thin")
    assert c.status_code == 200 and c.json()["mutating"] is False
    assert cl.get("/api/thin/profile").status_code == 200
    assert cl.get("/api/thin/floors").status_code == 200
    r = cl.post("/api/thin/provision", json={"home": "zzq-1234"})
    assert r.status_code == 403 and r.json()["status"] == "hitl_required"
    assert "zzq-1234" not in json.dumps(r.json())


def t_no_mutation_routes():
    bad = [getattr(r, "path", "") for r in T.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and getattr(r, "path", "") != "/api/thin/provision"]
    assert not bad, bad


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="thinList"' in idx and "refreshThin" in idx
    page = (SERVER / "hud" / "thin.html").read_text(encoding="utf-8")
    for tok in ("PROFILE", "COUPLING", "FLOORS", "api/thin"):
        assert tok in page, tok
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_thin" in srv and "thin_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_thin" in runner


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_thin.py", "server/hud/thin.html", "tests/test_thin_ui.py", "server/thin-agent.json"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [("profile_of_record", t_profile_of_record), ("broken_profile_is_named", t_broken_profile_is_named),
                     ("floors_today", t_floors_today), ("no_floor_dir", t_no_floor_dir),
                     ("nas_unprobed_by_default", t_nas_unprobed_by_default), ("http_lane", t_http_lane),
                     ("no_mutation_routes", t_no_mutation_routes), ("ui_files", t_ui_files), ("no_secrets", t_no_secrets)]:
        check(name, fn)
    bad = [r for r in RESULTS if not r[1]]
    for n, ok, err in RESULTS:
        print(f"{'PASS' if ok else 'FAIL':4} {n}{'' if ok else '  ' + err}")
    print(f"\n{len(RESULTS)-len(bad)}/{len(RESULTS)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
