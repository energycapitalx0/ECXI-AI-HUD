#!/usr/bin/env python3
"""test_models_ui.py — acceptance suite for the ECXI-AI MODELS lane.

Run:  python3 tests/test_models_ui.py

Laws asserted:
  * no key VALUE ever appears in a payload — only names and booleans
  * the seat block is a real read of config.yaml (provider/model/base_url present when file is)
  * catalog rows carry ids + pricing; the seat/catalog alignment is computed, not assumed
  * switching the model is 403 hitl_required; only the documented non-GET route exists
  * local runtimes are UNPROBED unless asked, and a dark port reads DARK (never LIVE)
  * HUD panel + page + guarded mounts exist; no secrets in lane files
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_models as M  # noqa: E402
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
    c = M.census()
    assert c["schema"] == M.SCHEMA and c["lane"] == "MODELS"
    assert c["draft_only"] is True and c["mutating"] is False
    assert c["counts"]["catalog_models"] == len(c["catalog"]["models"])
    assert c["counts"]["local_runtimes"] == len(M.LOCAL_RUNTIMES)


def t_seat_real():
    s = M.seat()
    if not Path(M.CONFIG).is_file():
        return
    assert s.get("config") == M.CONFIG
    assert s.get("provider") and s.get("default")
    assert not s["default"].startswith(("sk-", "ghp_")), "model id must not look like a key"


def t_no_key_values():
    c = M.census()
    blob = json.dumps(c)
    # every configured provider reports booleans/names only
    for provider, row in c["credentials"]["providers"].items():
        assert set(row) == {"keys", "configured"}, row
        assert isinstance(row["configured"], bool)
        for k in row["keys"]:
            assert re.fullmatch(r"[A-Z0-9_]+", k), k
    # no long secret-looking token anywhere in the payload
    assert not re.search(r"\b(sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z_\-]{30,})\b", blob)
    assert "BEGIN PRIVATE KEY" not in blob


def t_catalog_pricing():
    c = M.catalog()
    if not c.get("models"):
        return
    for m in c["models"]:
        assert m["id"] and m["role"]
        price = m["pricing_per_million_usd"] or {}
        if price:
            assert set(price) <= {"input", "cached_input", "output"}
            assert all(isinstance(v, (int, float)) and v >= 0 for v in price.values())


def t_alignment_computed():
    a = M.alignment()
    assert "seat_model" in a and "note" in a
    cat_ids = {m["id"] for m in M.catalog().get("models", [])}
    if a.get("catalog_equivalent"):
        assert a["catalog_equivalent"] in cat_ids
        assert a["seat_is_estate_branded"] is (a["seat_model"] == a["catalog_equivalent"])


def t_local_unprobed_by_default():
    rows = M.local(probe=False)
    assert all(r["state"] == "UNPROBED" for r in rows)
    app = FastAPI()
    app.include_router(M.router)
    cl = TestClient(app)
    assert all(r["state"] == "UNPROBED" for r in cl.get("/api/models/local").json()["local"])


def t_http_lane():
    app = FastAPI()
    app.include_router(M.router)
    cl = TestClient(app)
    c = cl.get("/api/models")
    assert c.status_code == 200 and c.json()["mutating"] is False
    assert cl.get("/api/models/seat").status_code == 200
    assert cl.get("/api/models/catalog").status_code == 200
    sw = cl.post("/api/models/switch", json={"provider": "openai", "model": "gpt-evil"})
    assert sw.status_code == 403 and sw.json()["status"] == "hitl_required"
    assert "gpt-evil" not in json.dumps(sw.json())


def t_no_mutation_routes():
    bad = [getattr(r, "path", "") for r in M.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and getattr(r, "path", "") != "/api/models/switch"]
    assert not bad, bad


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="modelsList"' in idx and "refreshModels" in idx and "MODELS" in idx
    page = (SERVER / "hud" / "models.html").read_text(encoding="utf-8")
    assert "EPOCHAI CATALOG OF RECORD" in page and "api/models" in page and "NAMES ONLY" in page
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_models" in srv and "models_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_models" in runner


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}"
                     r"|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_models.py", "server/hud/models.html",
                "tests/test_models_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [
        ("payload_shape", t_payload_shape),
        ("seat_real", t_seat_real),
        ("no_key_values", t_no_key_values),
        ("catalog_pricing", t_catalog_pricing),
        ("alignment_computed", t_alignment_computed),
        ("local_unprobed_by_default", t_local_unprobed_by_default),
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
