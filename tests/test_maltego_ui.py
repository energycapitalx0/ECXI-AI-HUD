#!/usr/bin/env python3
"""test_maltego_ui.py — acceptance suite for the ECXI-AI MALTEGO/OSINT lane.

Run:  python3 tests/test_maltego_ui.py

Laws asserted:
  * dualuse is exactly [research, audit]; offensive/active/covert are excluded
  * passive only, lawful only, cap-suppress on; graph declared but NOT populated
  * every declared transform is passive; PII entities are flagged and refused
  * POST /transform is 403 lawful_order_required, echoes no target, names the requires
  * the class register and methodology sources are real files with md5s
  * HUD panel + page + guarded mounts exist; no secret material in lane files
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_maltego as M  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

RESULTS = []


def check(name, fn):
    try:
        fn()
        RESULTS.append((name, True, ""))
    except Exception as exc:  # noqa: BLE001
        RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))


def t_dualuse_exact():
    assert M.POLICY["dualuse"] == ["research", "audit"]
    for bad in ("offensive", "active_probe", "covert_surveillance",
                "private_credential_capture"):
        assert bad in M.POLICY["dualuse_excluded"], bad
    assert M.POLICY["lawful_only"] is True
    assert M.POLICY["cap_suppress"] is True
    assert M.POLICY["passive_only"] is True


def t_payload_shape():
    c = M.census()
    assert c["schema"] == M.SCHEMA and c["lane"] == "MALTEGO"
    assert c["draft_only"] is True
    assert c["active_scan_enabled"] is False and c["live_scan"] is False
    assert c["policy"]["graph_populated"] is False
    assert c["counts"]["entities"] == len(M.ENTITIES)
    assert c["counts"]["transforms"] == len(M.TRANSFORMS)


def t_transforms_passive():
    g = M.graph()
    assert g["populated"] is False
    assert all(t["passive"] is True for t in g["transforms"])
    assert g["counts"]["passive_transforms"] == len(g["transforms"])
    ids = {t["id"] for t in g["transforms"]}
    assert "T-domain-to-subdomain-ct" in ids


def t_pii_flagged():
    pii = [e for e in M.ENTITIES if e["pii"]]
    assert {e["type"] for e in pii} == {"email", "person"}
    assert all(e["note"] for e in pii)
    blocked = [t for t in M.TRANSFORMS if t.get("requires_order")]
    assert blocked and all(t["to"] in ("email", "person") for t in blocked)


def t_sources_real():
    cls = M.classes()
    if cls["source"]:
        p = Path(cls["source"])
        assert p.is_file() and cls["md5"] == M._md5(p)
        assert cls["lawful_only"] is True and cls["cap_suppress"] is True
        assert len(cls["classes"]) >= 1
    meth = M.methodology()
    if meth["path"]:
        assert Path(meth["path"]).is_file()
        assert [x["level"] for x in meth["confidence"]] == ["TENTATIVE", "FIRM", "CONFIRMED"]


def t_http_lane():
    app = FastAPI()
    app.include_router(M.router)
    cl = TestClient(app)
    c = cl.get("/api/maltego")
    assert c.status_code == 200 and c.json()["policy"]["dualuse"] == ["research", "audit"]
    assert cl.get("/api/maltego/classes").status_code == 200
    g = cl.get("/api/maltego/graph")
    assert g.status_code == 200 and g.json()["populated"] is False
    r = cl.post("/api/maltego/transform", json={"entity": "person", "target": "example.com"})
    assert r.status_code == 403, r.status_code
    body = r.json()
    assert body["status"] == "lawful_order_required"
    assert body["pii_entity_blocked"] is True
    assert body["transform_hitl"] is True
    assert "example.com" not in json.dumps(body)
    for req in ("written authorization", "data-minimisation", "named operator"):
        assert any(req in x for x in body["requires"]), req


def t_no_target_fields():
    """The lane must expose no place to put a target and no way to name a subject."""
    c = json.dumps(M.census())
    for bad in ("target", "subject", "seed"):
        assert f'"{bad}"' not in c, bad


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="maltegoList"' in idx and "refreshMaltego" in idx and "MALTEGO · OSINT" in idx
    page = (SERVER / "hud" / "maltego.html").read_text(encoding="utf-8")
    assert "OSINT" in page and "api/maltego" in page and "PASSIVE ONLY" in page
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_maltego" in srv and "maltego_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_maltego" in runner


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}"
                     r"|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_maltego.py", "server/hud/maltego.html",
                "tests/test_maltego_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [
        ("dualuse_exact", t_dualuse_exact),
        ("payload_shape", t_payload_shape),
        ("transforms_passive", t_transforms_passive),
        ("pii_flagged", t_pii_flagged),
        ("sources_real", t_sources_real),
        ("http_lane", t_http_lane),
        ("no_target_fields", t_no_target_fields),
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
