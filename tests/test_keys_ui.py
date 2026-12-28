#!/usr/bin/env python3
"""test_keys_ui.py — acceptance suite for the ECXI-AI KEYS lane.

Laws: names and booleans only; no value is read, hashed or measured. A private key that is
group/world readable is a problem; a private key without a public half is a problem; rotate is 403.
"""
from __future__ import annotations
import json, re, sys, stat
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_keys as K
from fastapi import FastAPI
from fastapi.testclient import TestClient

RESULTS = []


def check(name, fn):
    try:
        fn(); RESULTS.append((name, True, ""))
    except Exception as exc:
        RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))


def t_census():
    d = K.census()
    assert d["schema"] == K.SCHEMA and d["lane"] == "KEYS"
    assert d["counts"]["values_read"] == 0 and d["values_read"] == 0
    assert d["mutating"] is False and d["draft_only"] is True
    assert d["counts"]["ssh_keys"] >= 1


def t_no_value_fields():
    d = K.census()
    blob = json.dumps(d)
    for banned in ("PRIVATE KEY-----", "ghp_", "sk-", "xox"):
        assert banned not in blob, f"census must not carry {banned}"
    for row in d["ssh"]["keys"]:
        assert set(row) <= {"path", "kind", "mode", "world_or_group_readable", "age_days",
                            "has_public_half", "fingerprint", "bits", "type",
                            "fingerprint_available"}, set(row)


def t_env_is_names_only():
    e = K.env_inventory()
    for n in e.get("names") or []:
        assert set(n) == {"name", "has_value", "quoted"}, set(n)
        assert isinstance(n["has_value"], bool)
    assert "values are never read" in e.get("note", "")


def t_loose_mode_flagged(tmp=Path("/tmp/keysuite")):
    d = tmp
    d.mkdir(exist_ok=True)
    priv = d / "id_test"
    priv.write_text("-----BEGIN OPENSSH PRIVATE KEY-----\nabc\n-----END OPENSSH PRIVATE KEY-----\n")
    priv.chmod(0o644)
    with mock.patch.object(K, "SSH_DIRS", (str(d),)):
        inv = K.ssh_inventory()
    assert inv["private"] == 1
    assert any("loose mode" in p for p in inv["problems"]), inv["problems"]
    assert any("no public half" in p for p in inv["problems"]), inv["problems"]
    priv.unlink()


def t_fingerprint_is_public_form():
    d = K.census()
    for row in d["ssh"]["keys"]:
        if row.get("fingerprint"):
            assert row["fingerprint"].startswith("SHA256:"), row["fingerprint"]


def t_http():
    app = FastAPI(); app.include_router(K.router)
    cl = TestClient(app)
    assert cl.get("/api/keys").status_code == 200
    assert cl.get("/api/keys/ssh").status_code == 200
    assert cl.get("/api/keys/env").status_code == 200
    r = cl.post("/api/keys/rotate", json={"name": "zzq-11", "value": "should-never-echo"})
    assert r.status_code == 403 and r.json()["status"] == "hitl_required"
    assert "zzq-11" not in json.dumps(r.json()) and "should-never-echo" not in json.dumps(r.json())


def t_routes():
    bad = [getattr(r, "path", "") for r in K.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and not getattr(r, "path", "").endswith("/rotate")]
    assert not bad, bad


def t_ui():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="keysList"' in idx and "refreshKeys" in idx
    pg = (SERVER / "hud" / "keys.html").read_text(encoding="utf-8")
    for tok in ("SSH KEYS", "ENV CREDENTIAL NAMES", "api/keys"):
        assert tok in pg, tok
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_keys" in srv and "keys_router" in srv
    assert "hud_keys" in (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----\n(?!abc)|ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{10,})")
    for rel in ("server/hud_keys.py", "server/hud/keys.html"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [("census", t_census), ("no_value_fields", t_no_value_fields),
                     ("env_is_names_only", t_env_is_names_only),
                     ("loose_mode_flagged", t_loose_mode_flagged),
                     ("fingerprint_is_public_form", t_fingerprint_is_public_form),
                     ("http", t_http), ("routes", t_routes), ("ui", t_ui),
                     ("no_secrets", t_no_secrets)]:
        check(name, fn)
    bad = [r for r in RESULTS if not r[1]]
    for n, ok, err in RESULTS:
        print(f"{'PASS' if ok else 'FAIL':4} {n}{'' if ok else '  ' + err}")
    print(f"\n{len(RESULTS)-len(bad)}/{len(RESULTS)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
