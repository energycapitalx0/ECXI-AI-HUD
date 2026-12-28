#!/usr/bin/env python3
"""test_sched_ui.py — acceptance suite for the ECXI-AI SCHED lane.

Laws: a job's PROMPT is never emitted (only prompt_present), `prompts_emitted` is a constant zero,
"never ran" is distinguishable from "ran fine", and nothing can be started from the console (403).
"""
from __future__ import annotations
import json, re, sys, tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_sched as S
from fastapi import FastAPI
from fastapi.testclient import TestClient

RESULTS = []


def check(name, fn):
    try:
        fn(); RESULTS.append((name, True, ""))
    except Exception as exc:
        RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))


def t_census():
    d = S.census()
    assert d["schema"] == S.SCHEMA and d["lane"] == "SCHED"
    assert d["prompts_emitted"] == 0
    assert d["counts"]["jobs"] >= 1
    assert d["mutating"] is False


def t_prompt_never_emitted():
    d = S.census()
    blob = json.dumps(d)
    assert "prompt_present" in blob
    for flag in ("\"prompt\"", "'prompt'", "prompt_text"):
        assert flag not in blob, f"census must not carry {flag}"
    for row in d["jobs"]["jobs"]:
        assert "prompt" not in row, row["name"]


def t_never_ran_is_visible():
    jobs = [{"id": "x", "name": "never", "schedule": {"display": "every 5m"}, "enabled": True,
             "last_run_at": None, "last_status": None, "prompt": "secret-ish text"}]
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump({"jobs": jobs}, fh); path = fh.name
    with mock.patch.object(S, "JOBS", path):
        d = S.census()
    assert d["counts"]["never_ran"] == 1
    assert d["jobs"]["jobs"][0]["prompt_present"] is True
    assert "secret-ish" not in json.dumps(d)


def t_paused_reason():
    jobs = [{"id": "y", "name": "paused", "enabled": False, "paused_reason": "incident",
             "paused_at": "2026-12-28T00:00:00Z"}]
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as fh:
        json.dump({"jobs": jobs}, fh); path = fh.name
    with mock.patch.object(S, "JOBS", path):
        d = S.census()
    assert d["counts"]["paused"] == 1
    assert d["jobs"]["jobs"][0]["paused_reason"] == "incident"


def t_absent_store_is_unknown():
    with mock.patch.object(S, "JOBS", "/nonexistent/jobs.json"):
        d = S.jobs()
    assert d["available"] is False and d["count"] == 0


def t_http():
    app = FastAPI(); app.include_router(S.router)
    cl = TestClient(app)
    assert cl.get("/api/sched").status_code == 200
    assert cl.get("/api/sched/jobs").status_code == 200
    assert cl.get("/api/sched/executions").status_code == 200
    r = cl.post("/api/sched/run", json={"job": "zzq-21"})
    assert r.status_code == 403 and r.json()["status"] == "hitl_required"
    assert "zzq-21" not in json.dumps(r.json())


def t_routes():
    bad = [getattr(r, "path", "") for r in S.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and not getattr(r, "path", "").endswith("/run")]
    assert not bad, bad


def t_ui():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="schedList"' in idx and "refreshSched" in idx
    pg = (SERVER / "hud" / "sched.html").read_text(encoding="utf-8")
    for tok in ("JOBS", "EXECUTIONS", "api/sched"):
        assert tok in pg, tok
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_sched" in srv and "sched_router" in srv
    assert "hud_sched" in (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")


def t_no_secrets():
    pat = re.compile(r"(ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{10,})")
    for rel in ("server/hud_sched.py", "server/hud/sched.html"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [("census", t_census), ("prompt_never_emitted", t_prompt_never_emitted),
                     ("never_ran_is_visible", t_never_ran_is_visible),
                     ("paused_reason", t_paused_reason), ("absent_store_is_unknown", t_absent_store_is_unknown),
                     ("http", t_http), ("routes", t_routes), ("ui", t_ui), ("no_secrets", t_no_secrets)]:
        check(name, fn)
    bad = [r for r in RESULTS if not r[1]]
    for n, ok, err in RESULTS:
        print(f"{'PASS' if ok else 'FAIL':4} {n}{'' if ok else '  ' + err}")
    print(f"\n{len(RESULTS)-len(bad)}/{len(RESULTS)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
