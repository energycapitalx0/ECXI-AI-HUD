#!/usr/bin/env python3
"""test_oe_ui.py — acceptance suite for the ECXI-AI OE lane.

Laws asserted:
  * declared (registry) and served (probe) are separate numbers; a file entry is never "live"
  * an unreachable stub reports DARK for the served half while still counting the registry
  * the law block is checked, not echoed: draft_only true, live false, unknown->404
  * the probe set is bounded to /health + one declared surface + one undeclared path
  * the lane never reads token values, and the only non-GET route is 403 hitl_required
"""
from __future__ import annotations
import json, re, sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_oe as O
from fastapi import FastAPI
from fastapi.testclient import TestClient

RESULTS = []


def check(name, fn):
    try:
        fn(); RESULTS.append((name, True, ""))
    except Exception as exc:
        RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))


def t_census_shape():
    d = O.census()
    assert d["schema"] == O.SCHEMA and d["lane"] == "OE"
    assert d["draft_only"] is True and d["mutating"] is False
    assert d["counts"]["declared_surfaces"] >= 1
    assert d["served"]["state"] in ("LIVE-PROBED", "DARK")


def t_declared_vs_served():
    d = O.census()
    assert "declared_surfaces" in d["counts"] and "served" in d["counts"]
    assert isinstance(d["counts"]["served"], bool)
    # a declared surface never promotes itself to live by being in the registry
    assert d["declared"]["available"] is True


def t_dark_when_unreachable():
    with mock.patch.object(O, "alive", lambda: False):
        d = O.census()
    assert d["served"]["state"] == "DARK"
    assert d["counts"]["served"] is False
    assert d["counts"]["declared_surfaces"] >= 1, "the registry is still countable when dark"
    assert d["served"]["probes"] == []
    assert "8736" in d["served"]["state_reason"]


def t_laws_checked():
    bad = {"surfaces": [], "surfaces_n": 0, "lanes_n": 0,
           "laws": {"draft_only": False, "live": True, "live_billing": True,
                    "no_network_calls": True, "secrets_in_surface": True,
                    "unknown_surface_is_404": False}}
    with mock.patch.object(O, "registry", lambda: bad):
        d = O.census()
    assert d["laws"]["ok"] is False
    assert len(d["laws"]["violations"]) >= 4
    joined = " ".join(d["laws"]["violations"])
    for must in ("draft_only", "live", "secret", "404"):
        assert must in joined, joined


def t_registry_unreadable():
    with mock.patch.object(O, "registry", lambda: None):
        d = O.census()
    assert d["declared"]["available"] is False
    assert d["laws"]["ok"] is False
    assert d["counts"]["declared_surfaces"] is None


def t_probe_is_bounded():
    d = O.census()
    paths = [p["path"] for p in d["served"]["probes"]]
    assert len(paths) <= 3, paths
    assert "/health" in paths
    assert not any(p.startswith("/api/oe") for p in paths)


def t_surfaces_filter():
    allr = O.surfaces()
    assert allr["available"] is True and allr["count"] >= 1
    lane = allr["surfaces"][0].get("lane")
    one = O.surfaces(lane)
    assert one["count"] >= 1
    assert all(r.get("lane") == lane for r in one["surfaces"])


def t_http_lane():
    app = FastAPI(); app.include_router(O.router)
    cl = TestClient(app)
    assert cl.get("/api/oe").status_code == 200
    assert cl.get("/api/oe/surfaces").status_code == 200
    assert cl.get("/api/oe/gates").status_code == 200
    r = cl.post("/api/oe/activate", json={"surface": "zzq-31", "decree": "x"})
    assert r.status_code == 403 and r.json()["status"] == "hitl_required"
    assert "zzq-31" not in json.dumps(r.json())


def t_no_mutation_routes():
    bad = [getattr(r, "path", "") for r in O.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and not getattr(r, "path", "").endswith("/activate")]
    assert not bad, bad


def t_no_secret_reading():
    src = (SERVER / "hud_oe.py").read_text(encoding="utf-8")
    # the lane may NAME a token as something it refuses to read; it may not open one
    for forbidden in ("FIRE-TOKEN", "DNS-HITL-FIRE", "HITL-FIRE-TOKEN", ".pat", ".env-estate"):
        assert forbidden not in src, f"lane must not reference {forbidden}"
    assert src.count("read_text") == 1, "only the stub registry may be read"
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,})")
    for rel in ("server/hud_oe.py", "server/hud/oe.html", "tests/test_oe_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="oeList"' in idx and "refreshOe" in idx
    page = (SERVER / "hud" / "oe.html").read_text(encoding="utf-8")
    for tok in ("DECLARED", "SERVED", "LAWS", "api/oe"):
        assert tok in page, tok
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_oe" in srv and "oe_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_oe" in runner


def main() -> int:
    for name, fn in [("census_shape", t_census_shape), ("declared_vs_served", t_declared_vs_served),
                     ("dark_when_unreachable", t_dark_when_unreachable), ("laws_checked", t_laws_checked),
                     ("registry_unreadable", t_registry_unreadable), ("probe_is_bounded", t_probe_is_bounded),
                     ("surfaces_filter", t_surfaces_filter), ("http_lane", t_http_lane),
                     ("no_mutation_routes", t_no_mutation_routes),
                     ("no_secret_reading", t_no_secret_reading), ("ui_files", t_ui_files)]:
        check(name, fn)
    bad = [r for r in RESULTS if not r[1]]
    for n, ok, err in RESULTS:
        print(f"{'PASS' if ok else 'FAIL':4} {n}{'' if ok else '  ' + err}")
    print(f"\n{len(RESULTS)-len(bad)}/{len(RESULTS)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
