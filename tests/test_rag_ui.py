#!/usr/bin/env python3
"""test_rag_ui.py — acceptance suite for the ECXI-AI RAG lane.

Run:  python3 tests/test_rag_ui.py

Laws asserted:
  * census is read-only; the only non-GET route is the documented 403 ingest refusal
  * arrays are deduped to the copy of record (highest version wins, superseded counted)
  * `.bak`/`.old` copies are never treated as arrays
  * NO vector is ever emitted, and no embedding is computed
  * the term probe says it is a term match, not a vector search, and finds a term that
    provably exists in an excerpt
  * unknown array 404; HUD panel + page + guarded mounts exist; no secrets
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_rag as R  # noqa: E402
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
    c = R.census()
    assert c["schema"] == R.SCHEMA and c["lane"] == "RAG"
    assert c["draft_only"] is True and c["mutating"] is False
    assert c["counts"]["arrays"] == len(c["arrays"])
    assert c["counts"]["rows_total"] == sum(a["rows"] for a in c["arrays"])


def t_no_bak_arrays():
    names = {a["name"] for a in R.arrays()}
    assert not any(n.lower().endswith((".bak", ".old", ".tmp", ".orig")) for n in names), names


def t_record_dedupe():
    R._CAND_CACHE.update(ts=0.0, paths=None)
    rows = R.arrays()
    names = [r["name"] for r in rows]
    assert len(names) == len(set(names)), "duplicate array names in census"
    for r in rows:
        if r.get("superseded_paths"):
            assert r["path"] not in r["superseded_paths"]


def t_no_vectors_emitted():
    c = json.dumps(R.census())
    assert '"vec"' not in c and '"vector":' not in c and '"embedding"' not in c
    det = R.array((R.arrays() or [{"name": ""}])[0]["name"]) if R.arrays() else None
    if det:
        blob = json.dumps(det)
        assert '"vec"' not in blob
        assert det["vector_emitted"] is False
        for s in det["samples"]:
            assert len(s["excerpt"]) <= 160


def t_term_probe():
    rows = R.arrays()
    if not rows:
        return
    # take a word that provably exists in a real excerpt, then find it through the probe
    needle = None
    for p in R.candidates():
        d = R._load(p)
        if not d:
            continue
        for r in R._rows(d):
            ex = str(r.get("excerpt") or "")
            words = [w for w in re.split(r"\W+", ex) if len(w) >= 6]
            if words:
                needle = words[0]
                break
        if needle:
            break
    if not needle:
        return
    out = R.query(needle, limit=5)
    assert out["count"] >= 1, needle
    assert "NOT a vector search" in out["method"]
    # key-level check: an excerpt may legitimately contain the word "vector"
    for h in out["hits"]:
        assert not ({"vec", "vector", "embedding", "vec_l2"} & set(h)), h.keys()


def t_empty_query():
    out = R.query("", limit=5)
    assert out["count"] == 0 and out["hits"] == []


def t_http_lane():
    app = FastAPI()
    app.include_router(R.router)
    cl = TestClient(app)
    c = cl.get("/api/rag")
    assert c.status_code == 200 and c.json()["mutating"] is False
    assert cl.get("/api/rag/arrays").status_code == 200
    rows = c.json()["arrays"]
    if rows:
        one = cl.get(f"/api/rag/array/{rows[0]['name']}")
        assert one.status_code == 200 and one.json()["vector_emitted"] is False
    nf = cl.get("/api/rag/array/definitely-not-an-array")
    assert nf.status_code == 404 and nf.json()["status"] == "unknown_array"
    ing = cl.post("/api/rag/ingest", json={"array": "evil", "docs": ["/tmp/x"]})
    assert ing.status_code == 403 and ing.json()["status"] == "hitl_required"
    assert "evil" not in json.dumps(ing.json())


def t_no_mutation_routes():
    bad = [getattr(r, "path", "") for r in R.router.routes
           if (getattr(r, "methods", set()) or set()) - {"GET", "HEAD", "OPTIONS"}
           and getattr(r, "path", "") != "/api/rag/ingest"]
    assert not bad, bad


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="ragList"' in idx and "refreshRag" in idx and "RAG ARRAYS" in idx
    page = (SERVER / "hud" / "rag.html").read_text(encoding="utf-8")
    assert "ARRAYS OF RECORD" in page and "api/rag" in page and "TERM PROBE" in page
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_rag" in srv and "rag_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_rag" in runner


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}"
                     r"|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_rag.py", "server/hud/rag.html", "tests/test_rag_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [
        ("payload_shape", t_payload_shape),
        ("no_bak_arrays", t_no_bak_arrays),
        ("record_dedupe", t_record_dedupe),
        ("no_vectors_emitted", t_no_vectors_emitted),
        ("term_probe", t_term_probe),
        ("empty_query", t_empty_query),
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
