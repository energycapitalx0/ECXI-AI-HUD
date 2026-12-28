#!/usr/bin/env python3
"""test_alerts_ui.py — acceptance suite for the ECXI-AI ALERTS lane.

Run:  python3 tests/test_alerts_ui.py

Laws asserted:
  * rules file parses and every rule id has a condition (no decorative rules)
  * an unreadable source yields UNKNOWN — never OK, never FIRING
  * a rule present in the file with no condition is UNKNOWN, not silently OK
  * a firing rule gets `since`; a resolved one loses it (in-memory, honest about reset)
  * severity counts equal the actual firing rows, and `highest` follows the worst one
  * read-only: the only non-GET route is the documented 403 ack refusal
  * no secrets; HUD panel + page + guarded mounts exist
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

import hud_alerts as A  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

RESULTS = []


def check(name, fn):
    try:
        fn()
        RESULTS.append((name, True, ""))
    except Exception as exc:  # noqa: BLE001
        RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))


def t_rules_have_conditions():
    rules = A.load_rules()
    assert rules, "no rules loaded"
    missing = [r["id"] for r in rules if r["id"] not in A.CONDITIONS]
    assert not missing, f"rules without a condition: {missing}"
    for r in rules:
        assert r.get("severity") in A.SEVERITIES, r
        assert r.get("title") and r.get("owner_action") and r.get("source"), r


def t_payload_shape():
    A._LAST.update(ts=0.0, census=None)
    c = A.census()
    assert c["schema"] == A.SCHEMA and c["lane"] == "ALERTS"
    assert c["draft_only"] is True and c["mutating"] is False
    assert c["store"]["persisted"] is False
    assert c["counts"]["rules"] == len(c["alerts"])
    assert c["counts"]["firing"] == len([a for a in c["alerts"] if a["state"] == "FIRING"])


def t_unreadable_is_unknown():
    with mock.patch.object(A, "_census", lambda m: None):
        rows = A.evaluate()
    assert rows, "evaluate produced nothing"
    for r in rows:
        assert r["state"] == "UNKNOWN", (r["id"], r["state"])


def t_missing_condition_is_unknown():
    fake_rules = [{"id": "NOT-IMPLEMENTED", "title": "x", "severity": "low",
                   "source": "X", "owner_action": "y"}]
    with mock.patch.object(A, "load_rules", lambda: fake_rules):
        rows = A.evaluate()
    assert rows[0]["state"] == "UNKNOWN" and "no condition" in rows[0]["evidence"]


def t_firing_tracks_since():
    A._FIRST_SEEN.clear()
    calls = {"n": 0}

    def flip(_rule):
        calls["n"] += 1
        return (calls["n"] == 1), "flip"

    with mock.patch.object(A, "load_rules",
                          lambda: [{"id": "FLIP", "title": "t", "severity": "high",
                                    "source": "X", "owner_action": "a"}]), \
         mock.patch.dict(A.CONDITIONS, {"FLIP": flip}):
        first = A.evaluate()[0]
        second = A.evaluate()[0]
    assert first["state"] == "FIRING" and "since" in first and first["age_s"] >= 0
    assert second["state"] == "OK" and "since" not in second
    assert "FLIP" not in A._FIRST_SEEN


def t_severity_counts():
    A._LAST.update(ts=0.0, census=None)
    c = A.census()
    for s in A.SEVERITIES:
        assert c["counts"][s] == sum(1 for a in c["firing"] if a["severity"] == s), s
    worst = next((s for s in A.SEVERITIES if c["counts"][s]), None)
    assert c["highest"] == (worst or "none")


def t_http_lane():
    app = FastAPI()
    app.include_router(A.router)
    cl = TestClient(app)
    assert cl.get("/api/alerts").status_code == 200
    r = cl.get("/api/alerts/rules")
    assert r.status_code == 200 and r.json()["rules"]
    a = cl.post("/api/alerts/ack", json={"id": "AGENT-PUBLIC", "by": "zzq-4477"})
    assert a.status_code == 403 and a.json()["status"] == "hitl_required"
    assert "zzq-4477" not in json.dumps(a.json())


def t_no_mutation_routes():
    bad = [getattr(r, "path", "") for r in A.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and getattr(r, "path", "") != "/api/alerts/ack"]
    assert not bad, bad


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="alertsList"' in idx and "refreshAlerts" in idx
    page = (SERVER / "hud" / "alerts.html").read_text(encoding="utf-8")
    assert "FIRING" in page and "api/alerts" in page and "ALL RULES" in page
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_alerts" in srv and "alerts_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_alerts" in runner
    assert (SERVER / "alerts.rules.json").is_file()


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}"
                     r"|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_alerts.py", "server/hud/alerts.html",
                "server/alerts.rules.json", "tests/test_alerts_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [
        ("rules_have_conditions", t_rules_have_conditions),
        ("payload_shape", t_payload_shape),
        ("unreadable_is_unknown", t_unreadable_is_unknown),
        ("missing_condition_is_unknown", t_missing_condition_is_unknown),
        ("firing_tracks_since", t_firing_tracks_since),
        ("severity_counts", t_severity_counts),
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
