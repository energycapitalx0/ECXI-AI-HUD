#!/usr/bin/env python3
"""test_observe_ui.py — acceptance suite for the ECXI-AI OBSERVE lane.

Run:  python3 tests/test_observe_ui.py

Laws asserted:
  * heartbeat age is computed from the stored epoch and stale is decided by the threshold
  * a stale/absent heartbeat produces a warning; live=0 warns, live>0 does not
  * load direction follows the signed delta, not a label
  * listeners are split loopback vs public by address, and public ones are listed
  * zero event rows are reported as zeros with the honest note
  * read-only: the only non-GET route is the documented 403 capture refusal
  * no secrets; HUD panel + page + guarded mounts exist
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_observe as O  # noqa: E402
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
    c = O.census()
    assert c["schema"] == O.SCHEMA and c["lane"] == "OBSERVE"
    assert c["draft_only"] is True and c["mutating"] is False
    assert c["counts"]["warnings"] == len(c["warnings"])


def t_heartbeat_age():
    now = time.time()
    fake = [("b1@host:1:aa", 1, now - 100, now - 5, "default", "host"),
            ("b2@host:2:bb", 2, now - 900, now - 800, "default", "host")]
    with mock.patch.object(O, "_q", lambda sql, args=(): fake):
        hb = O.heartbeat()
    assert hb["count"] == 2 and hb["live"] == 1
    assert hb["backends"][0]["age_s"] < O.STALE_AFTER_S
    assert hb["backends"][1]["stale"] is True
    assert hb["newest_age_s"] == hb["backends"][0]["age_s"]


def t_heartbeat_warns():
    with mock.patch.object(O, "_q", lambda sql, args=(): []):
        hb = O.heartbeat()
    assert hb["count"] == 0 and hb["live"] == 0
    with mock.patch.object(O, "heartbeat", lambda: {"available": True, "backends": [],
                                                    "count": 0, "live": 0, "newest_age_s": None}):
        c = O.census()
    assert any("no live gateway heartbeat" in w for w in c["warnings"]), c["warnings"]


def t_load_direction():
    seq = [[0.10, 0, 0], [0.60, 0, 0]]
    state = {"i": 0}

    def fake_read():
        v = seq[min(state["i"], 1)]
        state["i"] += 1
        return " ".join(str(x) for x in v)

    with mock.patch.object(Path, "read_text", lambda self, *a, **k: fake_read()):
        ld = O.load()
    assert ld["delta_1m"] > 0 and ld["direction"] == "rising", ld


def t_ports_split():
    out = ("State Recv-Q Send-Q Local Address:Port Peer Address:Port Process\n"
           "LISTEN 0 4096 127.0.0.1:8751 0.0.0.0:* users:((\"python3\",pid=1,fd=3))\n"
           "LISTEN 0 4096 0.0.0.0:22 0.0.0.0:* users:((\"sshd\",pid=2,fd=3))\n"
           "LISTEN 0 4096 [::]:443 [::]:* users:((\"docker-proxy\",pid=3,fd=3))\n")
    fake = mock.Mock(stdout=out, returncode=0)
    O._PORT_CACHE.update(ts=0.0, data=None)   # a warm cache would answer this for real
    if not O.shutil.which("ss"):
        return
    with mock.patch.object(O.shutil, "which", lambda n: "/bin/ss"), \
         mock.patch.object(O.subprocess, "run", lambda *a, **k: fake):
        pt = O.ports()
    assert pt["count"] == 3 and pt["public_count"] == 2, pt
    assert {p["port"] for p in pt["public"]} == {"22", "443"}
    loop = [l for l in pt["listeners"] if l["scope"] == "loopback"]
    assert [l["port"] for l in loop] == ["8751"]


def t_scope_law():
    """Bridge binds are NOT public: 172.17.0.1 is reachable from containers, not the internet."""
    out = ("State Recv-Q Send-Q Local Address:Port Peer Address:Port Process\n"
           "LISTEN 0 4096 172.17.0.1:9090 0.0.0.0:* users:((''iron-proxy'',pid=1,fd=3))\n"
           "LISTEN 0 4096 0.0.0.0:3978 0.0.0.0:* users:((''hermes'',pid=2,fd=3))\n"
           "LISTEN 0 4096 127.0.0.1:8751 0.0.0.0:* users:((''python3'',pid=3,fd=3))\n")
    fake = mock.Mock(stdout=out, returncode=0)
    O._PORT_CACHE.update(ts=0.0, data=None)
    with mock.patch.object(O.shutil, "which", lambda n: "/bin/ss"), \
         mock.patch.object(O.subprocess, "run", lambda *a, **k: fake):
        pt = O.ports()
    scopes = {l["port"]: l["scope"] for l in pt["listeners"]}
    assert scopes == {"9090": "bridge", "3978": "public", "8751": "loopback"}, scopes
    assert pt["public_count"] == 1 and pt["public"][0]["port"] == "3978"


def t_events_zeros():
    ev = O.events()
    if not ev.get("available"):
        return
    for k, v in ev["tables"].items():
        assert isinstance(v, int) and v >= 0, (k, v)
    assert "zeros" in ev["note"]


def t_http_lane():
    app = FastAPI()
    app.include_router(O.router)
    cl = TestClient(app)
    c = cl.get("/api/observe")
    assert c.status_code == 200 and c.json()["mutating"] is False
    for p in ("/api/observe/heartbeat", "/api/observe/ports", "/api/observe/events"):
        assert cl.get(p).status_code == 200, p
    s = cl.post("/api/observe/sample", json={"kind": "pcap", "nonce": "zzq-8842"})
    assert s.status_code == 403 and s.json()["status"] == "hitl_required"
    assert "zzq-8842" not in json.dumps(s.json())


def t_no_mutation_routes():
    bad = [getattr(r, "path", "") for r in O.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and getattr(r, "path", "") != "/api/observe/sample"]
    assert not bad, bad


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="obsList"' in idx and "refreshObserve" in idx
    page = (SERVER / "hud" / "observe.html").read_text(encoding="utf-8")
    assert "PUBLIC LISTENERS" in page and "api/observe" in page and "HEARTBEATS" in page
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_observe" in srv and "observe_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_observe" in runner


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}"
                     r"|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_observe.py", "server/hud/observe.html",
                "tests/test_observe_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [
        ("payload_shape", t_payload_shape),
        ("heartbeat_age", t_heartbeat_age),
        ("heartbeat_warns", t_heartbeat_warns),
        ("load_direction", t_load_direction),
        ("ports_split", t_ports_split),
        ("scope_law", t_scope_law),
        ("events_zeros", t_events_zeros),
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
