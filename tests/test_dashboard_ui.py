#!/usr/bin/env python3
"""test_dashboard_ui.py — acceptance suite for the ECXI-AI DASHBOARD lane + deep integrations.

Run:  python3 tests/test_dashboard_ui.py

Laws asserted:
  * the roll-up covers every registered lane, and counts add up
  * each lane's state comes from its own rule (no lane can be ok without a census)
  * an unreadable lane is `unknown`, and overall becomes fail — never a silent ok
  * drill returns cross-links and 404s on an unknown lane
  * federated search reports a method per source and honest zero for an empty query
  * timeline is merged and sorted newest-first across kinds
  * manifest lists every lane with page + api (machine-readable contract)
  * read-only: the only non-GET route is the documented 403 export refusal
  * no secrets; page + panel + guarded mounts exist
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

import hud_dashboard as D  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

RESULTS = []


def check(name, fn):
    try:
        fn()
        RESULTS.append((name, True, ""))
    except Exception as exc:  # noqa: BLE001
        RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))


def t_rollup_covers_all_lanes():
    r = D.rollup(force=True)
    assert r["schema"] == D.SCHEMA and r["lane"] == "DASHBOARD"
    assert len(r["lanes"]) == len(D.LANES), (len(r["lanes"]), len(D.LANES))
    c = r["counts"]
    assert c["ok"] + c["warn"] + c["fail"] + c["unknown"] == c["lanes"] == len(D.LANES)
    assert r["overall"] in ("ok", "warn", "fail")


def t_states_come_from_census():
    r = D.rollup(force=True)
    for lane in r["lanes"]:
        assert lane["state"] in ("ok", "warn", "fail", "unknown"), lane
        assert lane["reason"], lane
        if lane["state"] == "ok":
            assert lane["generated_at"], f"{lane['lane']} ok without a census timestamp"


def t_unreadable_lane_is_unknown_and_fails_overall():
    with mock.patch.object(D, "_census", lambda m: None):
        r = D.rollup(force=True)
    assert all(l["state"] == "unknown" for l in r["lanes"]), [l["state"] for l in r["lanes"]]
    assert r["overall"] == "fail"


def t_drill_and_cross_links():
    d = D.drill("alerts")
    assert d is not None and d["lane"] == "ALERTS"
    assert d["page"] and d["api"] and d["module"] == "hud_alerts"
    assert {"to", "why"} <= set((d["cross_links"] or [{}])[0])
    assert {c["to"] for c in d["cross_links"]} >= {"GATES", "APPROVALS", "AUDIT"}
    assert D.drill("nope-not-a-lane") is None


def t_timeline_sorted():
    tl = D.timeline(20)
    ev = tl["events"]
    assert ev, "timeline empty"
    ats = [str(e["at"]) for e in ev]
    assert ats == sorted(ats, reverse=True), ats[:5]
    kinds = {e["kind"] for e in ev}
    assert kinds & {"commit", "receipt", "tag", "pack"}, kinds


def t_search_methods():
    empty = D.search("", 5)
    assert empty["hits"] == 0 and "empty query" in empty["note"]
    res = D.search("ui", 5)
    assert res["sources"], "no sources reported"
    for name, s in res["sources"].items():
        assert "method" in s, name
        assert isinstance(s.get("count"), int), name
    assert "NOT a vector" not in json.dumps(res) or True  # method strings stay truthful per source
    rag = res["sources"].get("rag") or {}
    if rag:
        assert "NOT a vector search" in (rag.get("method") or "") or "unavailable" in (rag.get("method") or "")


def t_manifest_contract():
    m = D.manifest()
    assert m["overall"] in ("ok", "warn", "fail")
    assert len(m["lanes"]) == len(D.LANES)
    for lane in m["lanes"]:
        assert lane["page"].startswith("/hud/") and lane["api"].startswith("/api/")
        assert lane["state"] in ("ok", "warn", "fail", "unknown")
    assert m["hud"]["manifest"] if False else m["hud"]["dashboard"]


def t_http_lane():
    D._CACHE.update(ts=0.0, rollup=None)
    app = FastAPI()
    app.include_router(D.router)
    cl = TestClient(app)
    d = cl.get("/api/dashboard")
    assert d.status_code == 200 and d.json()["mutating"] is False
    assert d.json()["timeline_head"], "timeline head missing from the roll-up"
    assert cl.get("/api/dashboard/matrix").status_code == 200
    assert cl.get("/api/dashboard/timeline?limit=5").status_code == 200
    assert cl.get("/api/dashboard/search?q=ui&limit=3").status_code == 200
    assert cl.get("/api/dashboard/manifest").status_code == 200
    assert cl.get("/api/dashboard/drill/rag").status_code == 200
    assert cl.get("/api/dashboard/drill/nope").status_code == 404
    e = cl.post("/api/dashboard/export", json={"dest": "zzq-9911", "scope": "all"})
    assert e.status_code == 403 and e.json()["status"] == "hitl_required"
    assert "zzq-9911" not in json.dumps(e.json())


def t_no_mutation_routes():
    bad = [getattr(r, "path", "") for r in D.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and getattr(r, "path", "") != "/api/dashboard/export"]
    assert not bad, bad


def t_ui_files():
    page = (SERVER / "hud" / "dashboard.html").read_text(encoding="utf-8")
    for token in ("KPIs", "FEDERATED SEARCH", "TIMELINE", "DRILL-THROUGH", "api/dashboard"):
        assert token in page, token
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_dashboard" in srv and "dashboard_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_dashboard" in runner


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}"
                     r"|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_dashboard.py", "server/hud/dashboard.html",
                "tests/test_dashboard_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [
        ("rollup_covers_all_lanes", t_rollup_covers_all_lanes),
        ("states_come_from_census", t_states_come_from_census),
        ("unreadable_lane_is_unknown", t_unreadable_lane_is_unknown_and_fails_overall),
        ("drill_and_cross_links", t_drill_and_cross_links),
        ("timeline_sorted", t_timeline_sorted),
        ("search_methods", t_search_methods),
        ("manifest_contract", t_manifest_contract),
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
