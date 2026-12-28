#!/usr/bin/env python3
"""test_delivery_ui.py — acceptance suite for the ECXI-AI DELIVERY lane.

Laws: a floor without a MANIFEST is UNSEALED (a folder, not a delivery); a manifest that disagrees
with disk is DRIFT and names the entries; a tag older than the manifest is visible; NAS parity is
opt-in only; sealing is 403.
"""
from __future__ import annotations
import json, re, sys, tempfile, hashlib
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_delivery as D
from fastapi import FastAPI
from fastapi.testclient import TestClient

RESULTS = []


def check(name, fn):
    try:
        fn(); RESULTS.append((name, True, ""))
    except Exception as exc:
        RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))


def _floor(tmp: Path, pid="84428", day="20261228", seal=True, tag=True) -> Path:
    f = tmp / day / pid
    f.mkdir(parents=True, exist_ok=True)
    (f / "a.txt").write_text("hello")
    (f / "REPO-HEAD.txt").write_text("86c8fd2abcdef\n")
    if seal:
        h = hashlib.md5((f / "a.txt").read_bytes()).hexdigest()
        mh = hashlib.md5((f / "REPO-HEAD.txt").read_bytes()).hexdigest()
        (f / "MANIFEST.md5").write_text(f"{h}  a.txt\n{mh}  REPO-HEAD.txt\n")
    if tag:
        man = f / "MANIFEST.md5"
        md5 = hashlib.md5(man.read_bytes()).hexdigest() if man.is_file() else "0" * 32
        (f / f".TAG-ESTATE-SYNC-{day}").write_text(f"TAG X 2026-12-28T00:00:00Z md5={md5}\n")
    return f


def t_census():
    d = D.census()
    assert d["schema"] == D.SCHEMA and d["lane"] == "DELIVERY"
    assert d["counts"]["probed_nas"] is False, "NAS must be opt-in"
    assert d["counts"]["floors"] >= 1
    for row in d["floors"]:
        assert "nas" not in row


def t_sealed_floor():
    with tempfile.TemporaryDirectory() as t:
        _floor(Path(t))
        with mock.patch.object(D, "ROOT", Path(t)):
            row = D.floor_row("20261228", "84428")
        assert row["state"] == "SEALED", row
        assert row["ok"] == 2 and row["bad"] == 0
        assert row["tag_matches_manifest"] is True
        assert row["repo_head"] == "86c8fd2"


def t_unsealed_floor():
    with tempfile.TemporaryDirectory() as t:
        _floor(Path(t), seal=False, tag=False)
        with mock.patch.object(D, "ROOT", Path(t)):
            row = D.floor_row("20261228", "84428")
        assert row["state"] == "UNSEALED"
        assert row["manifest"] is False and row["entries"] is None


def t_drift_names_entries():
    with tempfile.TemporaryDirectory() as t:
        f = _floor(Path(t))
        (f / "a.txt").write_text("changed after sealing")
        with mock.patch.object(D, "ROOT", Path(t)):
            row = D.floor_row("20261228", "84428")
        assert row["state"] == "DRIFT"
        assert row["bad"] == 1 and row["bad_entries"] == ["a.txt"]


def t_tag_mismatch_visible():
    with tempfile.TemporaryDirectory() as t:
        f = _floor(Path(t), tag=False)
        (f / ".TAG-ESTATE-SYNC-20261228").write_text("TAG X md5=" + "0" * 32 + "\n")
        with mock.patch.object(D, "ROOT", Path(t)):
            row = D.floor_row("20261228", "84428")
        assert row["tag_matches_manifest"] is False


def t_http_and_404s():
    app = FastAPI(); app.include_router(D.router)
    cl = TestClient(app)
    assert cl.get("/api/delivery").status_code == 200
    assert cl.get("/api/delivery/date/19990101").status_code == 404
    assert cl.get("/api/delivery/date/19990101/00000").status_code == 404
    r = cl.post("/api/delivery/seal", json={"pid": "zzq-22"})
    assert r.status_code == 403 and r.json()["status"] == "hitl_required"
    assert "zzq-22" not in json.dumps(r.json())


def t_routes():
    bad = [getattr(r, "path", "") for r in D.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and not getattr(r, "path", "").endswith("/seal")]
    assert not bad, bad


def t_ui():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="deliveryList"' in idx and "refreshDelivery" in idx
    pg = (SERVER / "hud" / "delivery.html").read_text(encoding="utf-8")
    for tok in ("SEALED", "UNSEALED", "api/delivery"):
        assert tok in pg, tok
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_delivery" in srv and "delivery_router" in srv
    assert "hud_delivery" in (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")


def t_no_secrets():
    pat = re.compile(r"(ghp_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,})")
    for rel in ("server/hud_delivery.py", "server/hud/delivery.html"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [("census", t_census), ("sealed_floor", t_sealed_floor),
                     ("unsealed_floor", t_unsealed_floor), ("drift_names_entries", t_drift_names_entries),
                     ("tag_mismatch_visible", t_tag_mismatch_visible),
                     ("http_and_404s", t_http_and_404s), ("routes", t_routes), ("ui", t_ui),
                     ("no_secrets", t_no_secrets)]:
        check(name, fn)
    bad = [r for r in RESULTS if not r[1]]
    for n, ok, err in RESULTS:
        print(f"{'PASS' if ok else 'FAIL':4} {n}{'' if ok else '  ' + err}")
    print(f"\n{len(RESULTS)-len(bad)}/{len(RESULTS)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
