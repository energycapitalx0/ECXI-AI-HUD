#!/usr/bin/env python3
"""test_ops_ui.py — acceptance suite for the ECXI-AI OPS lane.

Run:  python3 tests/test_ops_ui.py

Laws asserted:
  * read-only: only the documented 403 action route is non-GET
  * a missing tool reports `available: false`, never an invented row
  * cron payloads never carry a prompt
  * host vitals parse real /proc numbers (load list of 3, memory pct within 0..100)
  * unknown/absent floors and empty service lists degrade honestly
  * HUD panel + page + guarded mounts exist; no secrets
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_ops as O  # noqa: E402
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
    c = O.census()
    assert c["schema"] == O.SCHEMA and c["lane"] == "OPS"
    assert c["draft_only"] is True and c["mutating"] is False
    assert c["counts"]["services_running"] == len(c["services"].get("rows") or [])
    assert c["counts"]["containers"] == len(c["containers"].get("rows") or [])


def t_host_real():
    h = O.host()
    load = h.get("load_1_5_15")
    if load is not None:
        assert len(load) == 3 and all(isinstance(x, float) for x in load)
    pct = (h.get("memory") or {}).get("used_pct")
    assert pct is None or 0 <= pct <= 100
    for d in h["disks"]:
        assert d["used_pct"] is None or 0 <= d["used_pct"] <= 100


def t_missing_tools_degrade():
    with mock.patch.object(O, "_run", lambda cmd: None):
        sv = O.services()
        ct = O.containers()
    assert sv["available"] is False and sv["rows"] == []
    assert ct["available"] is False and ct["rows"] == []


def t_cron_no_prompts():
    c = O.cron()
    blob = json.dumps(c)
    assert '"prompt"' not in blob and "prompt" not in json.dumps(list((c.get("jobs") or [{}])[0].keys()))
    for jb in c.get("jobs") or []:
        assert "prompt" not in jb
        assert set(jb) >= {"id", "name", "schedule", "state", "last_status"}


def t_services_filtered():
    sv = O.services()
    if not sv["available"]:
        return
    for r in sv["rows"]:
        assert O.UNIT_PREFIX.search(r["unit"]), r["unit"]
        assert r["active"] == "active"


def t_floors_shape():
    for f in O.floors():
        assert Path(f["path"]).is_dir()
        assert isinstance(f["entries"], int) and f["entries"] >= 0
        assert isinstance(f["tags"], list)


def t_http_lane():
    app = FastAPI()
    app.include_router(O.router)
    cl = TestClient(app)
    c = cl.get("/api/ops")
    assert c.status_code == 200 and c.json()["mutating"] is False
    for path in ("/api/ops/host", "/api/ops/services", "/api/ops/containers", "/api/ops/cron"):
        assert cl.get(path).status_code == 200, path
    a = cl.post("/api/ops/action", json={"unit": "docker.service", "op": "restart",
                                        "nonce": "zzq-7712"})
    assert a.status_code == 403 and a.json()["status"] == "hitl_required"
    assert "zzq-7712" not in json.dumps(a.json())


def t_no_mutation_routes():
    bad = [getattr(r, "path", "") for r in O.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and getattr(r, "path", "") != "/api/ops/action"]
    assert not bad, bad


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="opsList"' in idx and "refreshOps" in idx
    page = (SERVER / "hud" / "ops.html").read_text(encoding="utf-8")
    assert "SERVICES" in page and "api/ops" in page and "CONTAINERS" in page
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_ops" in srv and "ops_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_ops" in runner


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}"
                     r"|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_ops.py", "server/hud/ops.html", "tests/test_ops_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [
        ("payload_shape", t_payload_shape),
        ("host_real", t_host_real),
        ("missing_tools_degrade", t_missing_tools_degrade),
        ("cron_no_prompts", t_cron_no_prompts),
        ("services_filtered", t_services_filtered),
        ("floors_shape", t_floors_shape),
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
