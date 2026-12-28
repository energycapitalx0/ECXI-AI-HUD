#!/usr/bin/env python3
"""test_audit_ui.py — acceptance suite for the ECXI-AI AUDIT lane.

Run:  python3 tests/test_audit_ui.py

Laws asserted:
  * read-only: the only non-GET route is the documented 403 sign refusal
  * the chain is read from git and the floor head is COMPARED, not assumed
  * receipt parity compares both floors by md5 and names mismatches
  * pack lineage walks the supersedes edge (current pack first)
  * registry planes are diffed honestly (only-first / only-second / differing)
  * findings are the union of the checks, and a clean state yields AUDIT CLEAN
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

import hud_audit as A  # noqa: E402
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
    assert c["schema"] == A.SCHEMA and c["lane"] == "AUDIT"
    assert c["draft_only"] is True and c["mutating"] is False
    assert isinstance(c["findings"], list)
    assert (c["verdict"] == "AUDIT CLEAN") == (len(c["findings"]) == 0), c["verdict"]


def t_chain_from_git():
    ch = A.chain()
    assert ch["head"] and len(ch["head"]) == 40
    assert ch["commits"], "no commits parsed"
    assert all(len(x["sha"]) == 40 and x["short"] for x in ch["commits"])
    assert ch["commit_count_shown"] == len(ch["commits"])
    if ch["floor_head"] is not None:
        assert ch["floor_head_matches"] == (ch["floor_head"] == ch["head"])


def t_receipts_parity():
    rc = A.receipts()
    w = {r["name"]: r["md5"] for r in rc["working_floor"]["receipts"]}
    d = {r["name"]: r["md5"] for r in rc["delivery_floor"]["receipts"]}
    assert rc["parity"]["common"] == len(set(w) & set(d))
    assert rc["parity"]["mismatched"] == [n for n in (set(w) & set(d)) if w[n] != d[n]]
    clean = not rc["parity"]["mismatched"] and not (set(w) ^ set(d))
    assert (rc["parity"]["verdict"] == "RECEIPT PARITY CLEAN") == clean


def t_pack_lineage():
    pk = A.packs()
    if not pk.get("available"):
        return
    lin = pk["lineage"]
    assert lin and lin[0]["current"] is True
    assert lin[0]["pack"] == pk["current"]["pack"]
    if len(lin) > 1:
        assert lin[1]["pack"] == (pk["supersedes"] or {}).get("pack")


def t_registry_planes():
    rg = A.registers()
    a = {k: v for k, v in rg["planes"].items()}
    assert len(a) == 2
    same = (not rg["only_first"] and not rg["only_second"] and not rg["mismatched"])
    assert ("IN SYNC" in rg["verdict"]) == same
    if not same:
        assert "DIFFER" in rg["verdict"]


def t_findings_union():
    c = A.census()
    expected = 0
    if c["chain"].get("floor_head_matches") is False:
        expected += 1
    if c["chain"].get("working_tree_clean") is False:
        expected += 1
    if c["receipts"]["parity"]["verdict"] != "RECEIPT PARITY CLEAN":
        expected += 1
    if c["registers"]["verdict"] != "REGISTRY PLANES IN SYNC":
        expected += 1
    assert c["counts"]["findings"] == expected == len(c["findings"]), (c["findings"], expected)


def t_http_lane():
    app = FastAPI()
    app.include_router(A.router)
    cl = TestClient(app)
    c = cl.get("/api/audit")
    assert c.status_code == 200 and c.json()["mutating"] is False
    for p in ("/api/audit/chain", "/api/audit/receipts", "/api/audit/packs",
              "/api/audit/registers"):
        assert cl.get(p).status_code == 200, p
    s = cl.post("/api/audit/sign", json={"line": "x", "signer": "zzq-5521"})
    assert s.status_code == 403 and s.json()["status"] == "hitl_required"
    assert "zzq-5521" not in json.dumps(s.json())


def t_no_mutation_routes():
    bad = [getattr(r, "path", "") for r in A.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and getattr(r, "path", "") != "/api/audit/sign"]
    assert not bad, bad


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="auditList"' in idx and "refreshAudit" in idx
    page = (SERVER / "hud" / "audit.html").read_text(encoding="utf-8")
    assert "COMMITS" in page and "api/audit" in page and "PACK LINEAGE" in page
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_audit" in srv and "audit_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_audit" in runner


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}"
                     r"|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_audit.py", "server/hud/audit.html", "tests/test_audit_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [
        ("payload_shape", t_payload_shape),
        ("chain_from_git", t_chain_from_git),
        ("receipts_parity", t_receipts_parity),
        ("pack_lineage", t_pack_lineage),
        ("registry_planes", t_registry_planes),
        ("findings_union", t_findings_union),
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
