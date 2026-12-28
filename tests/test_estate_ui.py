#!/usr/bin/env python3
"""test_estate_ui.py — acceptance suite for the ECXI-AI ESTATE lane.

Run:  python3 tests/test_estate_ui.py

Laws asserted:
  * census is read-only: actuation false, draft_only true, no write endpoint returns 2xx
  * node rows come from the fleet registry of record and never expose key material
  * gates fail closed: an unreadable/missing PRODSWITCH file reads OFF, never ON
  * reachability probe touches only registered addresses, on 22/80/443, and is read-only
  * 403 on action; HUD panel + page + guarded mounts exist; no secrets in lane files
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

import hud_estate as E  # noqa: E402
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
    c = E.census()
    assert c["schema"] == E.SCHEMA and c["lane"] == "ESTATE"
    assert c["draft_only"] is True and c["actuation"] is False
    assert c["counts"]["nodes"] == len(c["nodes"])
    assert c["counts"]["register_files"] >= 0


def t_nodes_from_registry():
    p = E.registry_path()
    if p is None:
        assert E.nodes() == []
        return
    rows = E.nodes()
    assert rows, "registry present but no nodes parsed"
    for n in rows:
        assert set(n) >= {"name", "state", "ip", "auth", "key_present"}
        assert isinstance(n["key_present"], bool)


def t_no_key_material():
    blob = json.dumps(E.census())
    for bad in ("BEGIN OPENSSH PRIVATE KEY", "BEGIN RSA PRIVATE KEY", "BEGIN PRIVATE KEY",
                "ssh-ed25519 AAAA", "PRIVATE"):
        assert bad not in blob, bad


def t_gates_fail_closed():
    g = E.gates()
    assert g["prodswitch"]["state"] in ("ON", "OFF")
    assert g["productization_permitted"] is (g["prodswitch"]["state"] == "ON")
    with mock.patch.dict("os.environ", {"ECXI_UNUSED": "1"}):
        with mock.patch.object(E, "PRODSWITCH_CANDIDATES", ("/nonexistent/prodswitch.json",)):
            g2 = E.gates()
            assert g2["prodswitch"]["state"] == "OFF", g2["prodswitch"]
            assert g2["productization_permitted"] is False


def t_probe_scope():
    """The probe must only ever touch registry addresses on 22/80/443."""
    reg_ips = {n["ip"] for n in E.nodes() if n.get("ip")}
    with mock.patch.object(E, "PROBE_PORTS", (22, 80, 443)), \
         mock.patch.object(E.socket, "socket") as fake:
        inst = fake.return_value
        inst.connect.side_effect = OSError("blocked in test")
        rows = E.probe_nodes()
    assert all(r["ip"] in reg_ips for r in rows)
    attempted = [c.args[0] for c in inst.connect.call_args_list]
    assert all(a[0] in reg_ips for a in attempted), attempted[:3]
    assert all(a[1] in (22, 80, 443) for a in attempted)
    assert all(r["verdict"] == "DARK" for r in rows)


def t_http_lane():
    app = FastAPI()
    app.include_router(E.router)
    cl = TestClient(app)
    c = cl.get("/api/estate")
    assert c.status_code == 200 and c.json()["actuation"] is False
    assert cl.get("/api/estate/gates").status_code == 200
    assert cl.get("/api/estate/registries").status_code == 200
    n = cl.get("/api/estate/nodes")
    assert n.status_code == 200 and n.json()["probe"] is None
    a = cl.post("/api/estate/action", json={"node": "BIGBRO", "op": "restart"})
    assert a.status_code == 403 and a.json()["status"] == "hitl_required"
    assert "BIGBRO" not in json.dumps(a.json())


def t_no_write_routes():
    bad = []
    for r in E.router.routes:
        methods = getattr(r, "methods", set()) or set()
        if methods - {"GET", "HEAD", "OPTIONS"}:
            name = getattr(r, "path", "")
            if name != "/api/estate/action":  # the documented refusal
                bad.append(name)
    assert not bad, bad


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="estateList"' in idx and "refreshEstate" in idx and "ESTATE" in idx
    page = (SERVER / "hud" / "estate.html").read_text(encoding="utf-8")
    assert "NODES — FLEET REGISTRY OF RECORD" in page and "api/estate" in page
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_estate" in srv and "estate_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_estate" in runner


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}"
                     r"|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_estate.py", "server/hud/estate.html",
                "tests/test_estate_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [
        ("payload_shape", t_payload_shape),
        ("nodes_from_registry", t_nodes_from_registry),
        ("no_key_material", t_no_key_material),
        ("gates_fail_closed", t_gates_fail_closed),
        ("probe_scope", t_probe_scope),
        ("http_lane", t_http_lane),
        ("no_write_routes", t_no_write_routes),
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
