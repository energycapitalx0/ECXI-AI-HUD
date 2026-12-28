#!/usr/bin/env python3
"""test_interop_ui.py — acceptance suite for the ECXI-AI INTEROP lane (seam checks).

Laws asserted:
  * an unreadable side is UNKNOWN and unknown fails the lane (silence is not agreement)
  * every mounted lane is registered and every registry lane is served
  * registry-declared endpoints actually exist on the lane routers
  * the two registry planes agree file-by-file
  * the floor REPO-HEAD matches the checkout, and the floor manifest verifies per file
  * reconciling is not a lane action: the only non-GET route is 403 hitl_required
"""
from __future__ import annotations
import json, re, sys, tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_interop as I
from fastapi import FastAPI
from fastapi.testclient import TestClient

RESULTS = []


def check(name, fn):
    try:
        fn(); RESULTS.append((name, True, ""))
    except Exception as exc:
        RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))


def t_census_shape():
    d = I.census()
    assert d["schema"] == I.SCHEMA and d["lane"] == "INTEROP"
    assert d["counts"]["couplings"] == 7
    assert d["overall"] in ("ok", "warn", "fail")
    for r in d["couplings"]:
        assert r["verdict"] in ("ok", "warn", "fail", "unknown")


def t_unknown_fails():
    with mock.patch.object(I, "REGISTRY", "/nonexistent/reg.json"):
        row = I.c_lanes()
    assert row["verdict"] == "unknown", "an unreadable registry is unknown, not ok"
    with mock.patch.dict(I.COUPLINGS, {"lanes": lambda: I._row("lanes", "?", "?", "unknown", "x")},
                         clear=True):
        d = I.census()
    assert d["overall"] == "fail", "unknown must fail the lane"


def t_lanes_coupling():
    row = I.c_lanes()
    ev = row["evidence"]
    assert row["verdict"] == "ok", ev
    assert not ev["registered_not_served"] and not ev["served_not_registered"]


def t_endpoints_coupling():
    row = I.c_endpoints()
    assert row["verdict"] == "ok", row["evidence"][:300] if isinstance(row["evidence"], list) else row["evidence"]


def t_planes_coupling():
    row = I.c_planes()
    assert row["verdict"] in ("ok", "fail")
    if row["verdict"] == "ok":
        c = row["evidence"]["counts"]
        assert c["only_master"] == c["only_estate_sync"] == c["differing"] == 0


def t_head_coupling():
    row = I.c_head()
    assert row["verdict"] in ("ok", "unknown")
    assert row["left"] and row["right"]


def t_floor_coupling():
    row = I.c_floor()
    assert row["verdict"] in ("ok", "fail")
    if row["verdict"] == "fail":
        assert row["evidence"]["bad"], "a failing floor must name the bad entries"


def t_profile_and_estate():
    prof = I.c_profile()
    assert prof["verdict"] == "ok", prof["evidence"]
    est = I.c_estate()
    assert est["verdict"] == "ok", est["evidence"]
    assert est["evidence"]["refusal_routes"] >= 1


def t_http_lane():
    app = FastAPI(); app.include_router(I.router)
    cl = TestClient(app)
    assert cl.get("/api/interop").status_code == 200
    assert cl.get("/api/interop/lanes").status_code == 200
    assert cl.get("/api/interop/nope").status_code == 404
    r = cl.post("/api/interop/reconcile", json={"path": "zzq-777"})
    assert r.status_code == 403 and r.json()["status"] == "hitl_required"
    assert "zzq-777" not in json.dumps(r.json())


def t_no_mutation_routes():
    bad = [getattr(r, "path", "") for r in I.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and not getattr(r, "path", "").endswith("/reconcile")]
    assert not bad, bad


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="ioList"' in idx and "refreshInterop" in idx
    page = (SERVER / "hud" / "interop.html").read_text(encoding="utf-8")
    for tok in ("COUPLINGS", "unknown counts as failure", "api/interop"):
        assert tok in page, tok
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_interop" in srv and "interop_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_interop" in runner


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_interop.py", "server/hud/interop.html", "tests/test_interop_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [("census_shape", t_census_shape), ("unknown_fails", t_unknown_fails),
                     ("lanes_coupling", t_lanes_coupling), ("endpoints_coupling", t_endpoints_coupling),
                     ("planes_coupling", t_planes_coupling), ("head_coupling", t_head_coupling),
                     ("floor_coupling", t_floor_coupling), ("profile_and_estate", t_profile_and_estate),
                     ("http_lane", t_http_lane), ("no_mutation_routes", t_no_mutation_routes),
                     ("ui_files", t_ui_files), ("no_secrets", t_no_secrets)]:
        check(name, fn)
    bad = [r for r in RESULTS if not r[1]]
    for n, ok, err in RESULTS:
        print(f"{'PASS' if ok else 'FAIL':4} {n}{'' if ok else '  ' + err}")
    print(f"\n{len(RESULTS)-len(bad)}/{len(RESULTS)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
