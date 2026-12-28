#!/usr/bin/env python3
"""test_approvals_ui.py — acceptance suite for the ECXI-AI APPROVALS lane.

Run:  python3 tests/test_approvals_ui.py

Laws asserted:
  * read-only: the only non-GET route is the documented 403 grant refusal
  * the HITL inventory is DERIVED from the lanes' routers and contains only non-GET routes
  * the ledger of record is parsed append-only style: revoked rows keep their sha16
  * the lane states there is no server-side approval queue (no invented pending count)
  * policy carries the CAP still-HITL verbs and live_sell=false
  * HUD panel + page + guarded mounts exist; no secrets
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_approvals as A  # noqa: E402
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
    c = A.census()
    assert c["schema"] == A.SCHEMA and c["lane"] == "APPROVALS"
    assert c["draft_only"] is True and c["mutating"] is False
    assert c["counts"]["hitl_actions"] == len([r for r in c["hitl_actions"] if r.get("path")])


def t_hitl_derived():
    rows = A.hitl_actions(force=True)
    assert rows, "no HITL actions found"
    for r in rows:
        assert r.get("path"), r
        assert "GET" not in (r.get("methods") or []), r
        assert r["refusal"].startswith("403")
    lanes = {r["lane"] for r in rows}
    assert len(lanes) >= 9, lanes


def t_policy():
    p = A.policy()
    cap = p.get("cap") or {}
    if cap and "still_requires_hitl_ticket" in cap:
        assert "mutate" in cap["still_requires_hitl_ticket"]
        assert cap["live_sell"] is False
    assert isinstance(p.get("approvals_block"), dict)


def t_ledger():
    led = A.ledger()
    if not led.get("path"):
        assert led["approvals"] == []
        return
    c = led["counts"]
    assert c["total"] == len(led["approvals"])
    assert c["active"] + c["revoked"] + c["unknown_state"] == c["total"]
    for a in led["approvals"]:
        assert a["ref"]
        assert a["state"] in ("ACTIVE", "REVOKED", "UNKNOWN"), a["state"]
        # tri-state: a missing `revoked` must never be reported as ACTIVE
        assert (a["state"] == "ACTIVE") == (a["revoked"] is False), a
        assert a["sha16_present"] == bool(a["sha16"])
    revoked = [a for a in led["approvals"] if a["state"] == "REVOKED"]
    assert all(a["sha16_present"] for a in revoked), "revoked rows must keep their sha16"
    integ = led["integrity"]
    assert integ["rows_missing_sha16"] == [a["ref"] for a in led["approvals"]
                                           if not a["sha16_present"]]
    assert integ["rows_unknown_state"] == [a["ref"] for a in led["approvals"]
                                           if a["state"] == "UNKNOWN"]
    if integ["rows_missing_sha16"] or integ["rows_unknown_state"]:
        assert "GAPS" in integ["verdict"], integ["verdict"]
    else:
        assert integ["verdict"] == "LEDGER INTEGRITY CLEAN"


def t_no_queue_claim():
    c = A.census()
    q = c.get("queue") or {}
    assert q.get("server_side_queue") is False
    assert "per-turn" in (q.get("note") or "")


def t_http_lane():
    app = FastAPI()
    app.include_router(A.router)
    cl = TestClient(app)
    c = cl.get("/api/approvals")
    assert c.status_code == 200 and c.json()["mutating"] is False
    assert cl.get("/api/approvals/ledger").status_code == 200
    h = cl.get("/api/approvals/hitl")
    assert h.status_code == 200 and h.json()["hitl_actions"]
    g = cl.post("/api/approvals/grant", json={"ref": "X", "grants": ["*"], "nonce": "zzq-3311"})
    assert g.status_code == 403 and g.json()["status"] == "hitl_required"
    assert "zzq-3311" not in json.dumps(g.json())


def t_no_mutation_routes():
    bad = [getattr(r, "path", "") for r in A.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and getattr(r, "path", "") != "/api/approvals/grant"]
    assert not bad, bad


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="approvalsList"' in idx and "refreshApprovals" in idx
    page = (SERVER / "hud" / "approvals.html").read_text(encoding="utf-8")
    assert "HITL ACTIONS" in page and "api/approvals" in page and "LEDGER OF RECORD" in page
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_approvals" in srv and "approvals_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_approvals" in runner


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}"
                     r"|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_approvals.py", "server/hud/approvals.html",
                "tests/test_approvals_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [
        ("payload_shape", t_payload_shape),
        ("hitl_derived", t_hitl_derived),
        ("policy", t_policy),
        ("ledger", t_ledger),
        ("no_queue_claim", t_no_queue_claim),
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
