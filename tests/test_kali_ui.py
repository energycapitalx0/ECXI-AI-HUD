#!/usr/bin/env python3
"""test_kali_ui.py — acceptance suite for the ECXI-AI KALI UI lane.

Run:  python3 tests/test_kali_ui.py     (dependency-light: fastapi + httpx TestClient)

Laws asserted:
  * every payload is draft-only and active_scan_enabled/live_scan are False
  * presence is a real shutil.which probe, never an assumption
  * an unknown tool is 404, a scan request is 403 hitl_required (never 200)
  * the HUD panel + deep census page exist and reference the lane
  * no secret material lands in the lane files
"""
from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_kali as K  # noqa: E402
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
    c = K.census()
    assert c["schema"] == K.SCHEMA
    assert c["lane"] == "KALI" and c["surface"] == "ECXI-AI HUD"
    assert c["draft_only"] is True
    assert c["active_scan_enabled"] is False and c["live_scan"] is False
    assert c["counts"]["total"] == len(c["tools"])
    assert c["counts"]["present"] + c["counts"]["missing"] == c["counts"]["total"]


def t_presence_is_real():
    c = K.census()
    by = {t["name"]: t for t in c["tools"]}
    for name, row in by.items():
        expected = "PRESENT" if shutil.which(name) else "MISSING"
        assert row["state"] == expected, f"{name}: {row['state']} != {expected}"
        assert (row["path"] is not None) == (row["state"] == "PRESENT")
    assert K._entry("definitely-not-a-real-tool-xyz")["state"] == "MISSING"


def t_core_present_in_manifest_union():
    c = K.census()
    names = {t["name"] for t in c["tools"]}
    for core in c["core"]:
        assert core in names, core
    assert len(c["core"]) >= 4


def t_categories_add_up():
    c = K.census()
    tot = sum(b["total"] for b in c["categories"].values())
    pres = sum(b["present"] for b in c["categories"].values())
    assert tot == c["counts"]["total"]
    assert pres == c["counts"]["present"]


def t_manifest_identity():
    m = K.manifest_tools()
    p = K.manifest_path()
    if p:
        assert Path(p).is_file()
        assert len(m) >= 1
    else:
        assert m == []


def t_unknown_tool():
    assert K.tool("definitely-not-a-real-tool-xyz") is None


def t_http_lane():
    app = FastAPI()
    app.include_router(K.router)
    cl = TestClient(app)
    r = cl.get("/api/kali")
    assert r.status_code == 200, r.status_code
    body = r.json()
    assert body["draft_only"] is True and body["counts"]["total"] >= 4
    m = cl.get("/api/kali/manifest")
    assert m.status_code == 200 and "tools_listed" in m.json()
    t = cl.get("/api/kali/tool/nmap")
    assert t.status_code == 200 and t.json()["name"] == "nmap"
    nf = cl.get("/api/kali/tool/definitely-not-a-real-tool-xyz")
    assert nf.status_code == 404 and nf.json()["status"] == "unknown_tool"
    s = cl.post("/api/kali/scan", json={"target": "example.invalid"})
    assert s.status_code == 403, s.status_code
    sb = s.json()
    assert sb["status"] == "hitl_required" and sb["live_scan"] is False
    assert "example.invalid" not in json.dumps(sb)


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="kaliList"' in idx and "refreshKali" in idx and "KALI TOOLCHAIN" in idx
    assert "/api/kali" in idx
    page = (SERVER / "hud" / "kali.html").read_text(encoding="utf-8")
    assert "KALI TOOLCHAIN" in page and "api/kali" in page and "DRAFT ONLY" in page
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_kali" in srv and "include_router" in srv


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}"
                     r"|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_kali.py", "server/hud/kali.html", "tests/test_kali_ui.py"):
        txt = (ROOT / rel).read_text(encoding="utf-8")
        assert not pat.search(txt), rel


def main() -> int:
    for name, fn in [
        ("payload_shape", t_payload_shape),
        ("presence_is_real", t_presence_is_real),
        ("core_tools", t_core_present_in_manifest_union),
        ("categories_add_up", t_categories_add_up),
        ("manifest_identity", t_manifest_identity),
        ("unknown_tool", t_unknown_tool),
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
