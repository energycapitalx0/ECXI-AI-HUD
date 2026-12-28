#!/usr/bin/env python3
"""test_pentagi_ui.py — acceptance suite for the ECXI-AI PENTAGI advisory lane.

Run:  python3 tests/test_pentagi_ui.py

Laws asserted:
  * payloads are draft-only; scan_licence / execution_authorized are False
  * the authorization gate exposes all six items, none satisfied
  * plan detail returns headings only — never body text, commands or payloads
  * an unknown plan is 404; POST /run is 403 hitl_required and lists the gate
  * the CISO steer is recorded: native systems IN SCOPE, upstream trees excluded
  * HUD panel + page + guarded mount exist; no secret material in the lane files
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_pentagi as P  # noqa: E402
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
    c = P.census()
    assert c["schema"] == P.SCHEMA
    assert c["lane"] == "PENTAGI" and c["surface"] == "ECXI-AI HUD"
    assert c["draft_only"] is True
    assert c["active_scan_enabled"] is False and c["live_scan"] is False
    assert c["gates"] == {"scan_licence": False, "execution_authorized": False,
                          "hitl_required": True, "open_gate_items": len(P.GATE_ITEMS)}


def t_policy_hard_denies():
    pol = P.POLICY
    for k in ("scan_licence", "execution_authorized", "autonomous_testing",
              "payloads_permitted"):
        assert pol[k] is False, k
    assert pol["hitl"] is True


def t_ciso_scope():
    sc = P.census()["scope"]
    assert "IN SCOPE" in sc["native_systems"]
    assert "excluded" in sc["upstream_hermes_trees"]


def t_gate_items():
    g = P.gate()
    assert g["gate_satisfied"] is False
    assert g["open_count"] == len(P.GATE_ITEMS) == 6
    keys = {i["key"] for i in g["items"]}
    assert {"written_authorization_owner", "named_operator_stop_authority"} <= keys
    assert all(i["state"] == "OWNER TO CONFIRM" for i in g["items"])


def t_plans_headings_only():
    for pl in P.plans():
        blob = json.dumps(pl)
        assert pl["status"] == "draft-only"
        # headings only: no fenced code, no shell command shapes, no sql payload shapes
        for bad in ("```", "curl ", "nmap ", "sqlmap ", "' OR ", "<script", "UNION SELECT"):
            assert bad not in blob, f"{pl['id']} leaked {bad!r}"
        assert all(len(s) < 120 for s in pl["sections"])


def t_engagement_and_adapter():
    c = P.census()
    if c["engagement"]:
        assert c["engagement"]["status"] in ("draft", "active", "closed")
        assert c["engagement"]["engagement_id"]
    if c["adapter"]:
        assert c["adapter"]["state"] == "PRESENT"
        assert "never executed" in c["adapter"]["note"]


def t_http_lane():
    app = FastAPI()
    app.include_router(P.router)
    cl = TestClient(app)
    r = cl.get("/api/pentagi")
    assert r.status_code == 200
    assert r.json()["draft_only"] is True
    g = cl.get("/api/pentagi/gate")
    assert g.status_code == 200 and g.json()["open_count"] == 6
    plans = P.plans()
    if plans:
        one = cl.get(f"/api/pentagi/plan/{plans[0]['id']}")
        assert one.status_code == 200 and one.json()["sections"] == plans[0]["sections"]
    nf = cl.get("/api/pentagi/plan/no-such-plan")
    assert nf.status_code == 404 and nf.json()["status"] == "unknown_plan"
    run = cl.post("/api/pentagi/run", json={"target": "10.0.0.1", "payload": "' OR 1=1--"})
    assert run.status_code == 403, run.status_code
    body = run.json()
    assert body["status"] == "hitl_required"
    assert body["execution_authorized"] is False
    assert len(body["open_gate_items"]) == 6
    assert "10.0.0.1" not in json.dumps(body) and "OR 1=1" not in json.dumps(body)


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="pentiList"' in idx and "refreshPentagi" in idx and "PENTAGI ADVISORY" in idx
    page = (SERVER / "hud" / "pentagi.html").read_text(encoding="utf-8")
    assert "AUTHORIZATION GATE" in page and "api/pentagi" in page and "DRAFT ONLY" in page
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_pentagi" in srv and "pentagi_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_pentagi" in runner and "hud_kali" in runner


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}"
                     r"|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_pentagi.py", "server/hud/pentagi.html",
                "server/serve_ui_lanes.py", "tests/test_pentagi_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [
        ("payload_shape", t_payload_shape),
        ("policy_hard_denies", t_policy_hard_denies),
        ("ciso_scope", t_ciso_scope),
        ("gate_items", t_gate_items),
        ("plans_headings_only", t_plans_headings_only),
        ("engagement_and_adapter", t_engagement_and_adapter),
        ("http_lane", t_http_lane),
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
