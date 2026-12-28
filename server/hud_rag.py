"""hud_rag.py — RAG / vector-array lane for the ECXI-AI HUD (census + term probe).

Lane 7 of the ECXI-AI UI wiring. It reports the vector arrays of record and lets you
**look inside them by term**, without ever pretending to run a vector search:

  * arrays  — every array JSON on the seat: name, version, built, row count, dimension,
              hashing scheme, lanes, bytes, md5.
  * rows    — per-array lane/kind histograms and a few sample rows (id, path, lane, rating,
              excerpt). The `vec` field is NEVER emitted.
  * query   — `?q=` does a case-insensitive term match over row excerpts and paths and says so
              plainly: this is a text probe over an indexed array, not an embedding search.
              A real vector query needs the query embedding and the ops-box store.

`POST /api/rag/ingest` answers 403 `hitl_required` — building or merging an array is a
pipeline action with a digest to recompute, not a UI click.

Routes:
  GET  /api/rag                     census of arrays (+ corpus totals)
  GET  /api/rag/arrays              array rows only
  GET  /api/rag/array/{name}        one array: histograms + sample rows (no vectors)
  GET  /api/rag/query?q=&limit=     term match over excerpts/paths
  POST /api/rag/ingest              403 hitl_required (always)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.rag.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

ROOTS = (
    "/opt/data/ECXI-ORTHOGONALS-PRODUCTIZE-20261224/arrays",
    "/opt/data/github-energycapitalx0/ECXI",
    "/opt/ecxi/productization",
)
MAX_FILES = 40
MAX_BYTES = 30_000_000
_CACHE: Dict[str, tuple] = {}
_CENSUS_CACHE: Dict[str, Any] = {"ts": 0.0, "digest": None, "data": None}
CENSUS_TTL = 180.0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()


_CAND_CACHE: Dict[str, Any] = {"ts": 0.0, "paths": None}
CAND_TTL = 180.0


def candidates() -> List[Path]:
    if _CAND_CACHE["paths"] is not None and time.time() - _CAND_CACHE["ts"] < CAND_TTL:
        return _CAND_CACHE["paths"]
    out: List[Path] = []
    seen = set()
    for root in ROOTS:
        base = Path(root)
        if not base.is_dir():
            continue
        for pat in ("*.json", "**/arrays/*.json", "**/vector-array.json"):
            for p in base.glob(pat):
                if not p.is_file() or p.stat().st_size > MAX_BYTES:
                    continue
                if re.search(r"\.(bak|old|tmp|orig)$", p.name) or ".bak" in p.name:
                    continue  # superseded copies must never shadow the array of record
                key = str(p)
                if key in seen:
                    continue
                seen.add(key)
                out.append(p)
                if len(out) >= MAX_FILES:
                    _CAND_CACHE.update(ts=time.time(), paths=out)
                    return out
    _CAND_CACHE.update(ts=time.time(), paths=out)
    return out


def _load(p: Path) -> Optional[dict]:
    key = str(p)
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return None
    hit = _CACHE.get(key)
    if hit and hit[0] == mtime:
        return hit[1]
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(d, dict):
        return None
    _CACHE[key] = (mtime, d)
    return d


def _rows(d: dict) -> List[dict]:
    for k in ("rows", "items", "records", "docs", "vectors"):
        v = d.get(k)
        if isinstance(v, list):
            return [r for r in v if isinstance(r, dict)]
    return []


def arrays() -> List[Dict[str, Any]]:
    out = []
    for p in candidates():
        d = _load(p)
        if d is None:
            continue
        rows = _rows(d)
        vec = d.get("vector") if isinstance(d.get("vector"), dict) else {}
        lanes: Dict[str, int] = {}
        if isinstance(d.get("estate_index"), dict):
            lanes = dict(d["estate_index"].get("lanes") or {})
        if not lanes:
            for r in rows:
                lane = str(r.get("lane") or r.get("kind") or "unlaned")
                lanes[lane] = lanes.get(lane, 0) + 1
        out.append({
            "name": d.get("name") or p.parent.parent.name,
            "version": d.get("version") or d.get("vector_version"),
            "built": d.get("built") or d.get("scanned_at"),
            "rows": len(rows),
            "dim": vec.get("dim"),
            "scheme": vec.get("scheme"),
            "lanes": dict(sorted(lanes.items(), key=lambda kv: -kv[1])[:12]),
            "bytes": p.stat().st_size,
            "md5": _md5(p),
            "path": str(p),
            "has_vectors": any("vec" in r or "vector" in r for r in rows[:5]),
        })
    return _records(out)


def _vnum(v: Any) -> int:
    try:
        return int(str(v).lstrip("vV"))
    except Exception:  # noqa: BLE001
        return -1


def _records(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """One row per array NAME — the copy of record (highest version, then newest built)."""
    best: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        key = str(r["name"]).upper()
        cur = best.get(key)
        if cur is None:
            best[key] = r
            continue
        cand = (_vnum(r.get("version")), str(r.get("built") or ""), r["rows"])
        held = (_vnum(cur.get("version")), str(cur.get("built") or ""), cur["rows"])
        if cand > held:
            r.setdefault("superseded_paths", []).extend(
                [cur["path"]] + cur.get("superseded_paths", []))
            best[key] = r
        else:
            cur.setdefault("superseded_paths", []).append(r["path"])
    return sorted(best.values(), key=lambda r: (-r["rows"], r["name"]))


def array(name: str) -> Optional[Dict[str, Any]]:
    # resolve against the copies of record only, so a stale duplicate cannot answer
    record = {r["path"] for r in _records(arrays())}
    for p in candidates():
        if str(p) not in record:
            continue
        d = _load(p)
        if d is None:
            continue
        nm = d.get("name") or p.parent.parent.name
        if name.lower() not in (str(nm).lower(), p.stem.lower(), p.parent.parent.name.lower()):
            continue
        rows = _rows(d)
        kinds: Dict[str, int] = {}
        ratings: Dict[str, int] = {}
        for r in rows:
            kinds[str(r.get("kind") or "—")] = kinds.get(str(r.get("kind") or "—"), 0) + 1
            if r.get("rating"):
                ratings[str(r["rating"])] = ratings.get(str(r["rating"]), 0) + 1
        samples = []
        for r in rows[:6]:
            samples.append({
                "id": r.get("id"), "path": r.get("path"), "lane": r.get("lane"),
                "kind": r.get("kind"), "rating": r.get("rating"),
                "sha256": (r.get("sha256") or "")[:16] or None,
                "excerpt": str(r.get("excerpt") or "")[:160],
            })
        return {
            "name": nm, "version": d.get("version"), "built": d.get("built"),
            "rows": len(rows), "kinds": dict(sorted(kinds.items(), key=lambda kv: -kv[1])[:12]),
            "ratings": dict(sorted(ratings.items(), key=lambda kv: -kv[1])),
            "samples": samples, "vector_emitted": False,
            "md5": _md5(p), "path": str(p),
            "path_prefix": str(p.parent.parent),
        }
    return None


def query(q: str, limit: int = 25) -> Dict[str, Any]:
    needle = (q or "").strip().lower()
    if not needle:
        return {"q": q, "hits": [], "count": 0}
    hits = []
    scanned = 0
    for p in candidates():
        d = _load(p)
        if d is None:
            continue
        for r in _rows(d):
            scanned += 1
            text = f"{r.get('path') or ''} {r.get('excerpt') or ''}".lower()
            if needle in text:
                hits.append({
                    "array": d.get("name") or p.parent.parent.name,
                    "id": r.get("id"), "path": r.get("path"), "lane": r.get("lane"),
                    "rating": r.get("rating"),
                    "snippet": str(r.get("excerpt") or "")[:180],
                })
                if len(hits) >= max(1, min(limit, 100)):
                    break
        if len(hits) >= max(1, min(limit, 100)):
            break
    return {
        "q": q, "count": len(hits), "rows_scanned": scanned, "hits": hits,
        "method": "case-insensitive term match over row excerpt + path \u2014 NOT a vector search",
    }


def _digest() -> str:
    parts = []
    for p in candidates():
        try:
            st = p.stat()
            parts.append(f"{p}:{st.st_mtime_ns}:{st.st_size}")
        except OSError:
            continue
    return hashlib.md5("|".join(sorted(parts)).encode()).hexdigest()


def census() -> Dict[str, Any]:
    # 45 s result cache: parsing every array on each request made a cold /api/dashboard
    # exceed a 20 s cron read window. Keyed by (mtime,size) digest so a new array still lands.
    dig = _digest()
    hit = _CENSUS_CACHE
    if hit["data"] and hit["digest"] == dig and time.time() - hit["ts"] < CENSUS_TTL:
        return hit["data"]
    rows = arrays()
    total_rows = sum(r["rows"] for r in rows)
    out = {
        "schema": SCHEMA,
        "lane": "RAG",
        "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "counts": {
            "arrays": len(rows),
            "rows_total": total_rows,
            "with_vectors": sum(1 for r in rows if r["has_vectors"]),
            "root_planes": sum(1 for r in ROOTS if Path(r).is_dir()),
        },
        "top": rows[:6],
        "arrays": rows,
        "query_method": "term match over excerpts/paths (vector search needs embeddings + ops-box store)",
        "draft_only": True,
        "mutating": False,
        "note": "read-only array census; vectors are never emitted and no embedding is computed here",
        "attribution": ATTR,
    }
    _CENSUS_CACHE.update(ts=time.time(), digest=dig, data=out)
    return out


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "RAG", "http": 403, "status": "hitl_required",
        "detail": ("building or merging a vector array recomputes a digest and lands a new "
                   "store version: it needs an owner order and the pipeline builder"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/rag")
def api_rag():
    return census()


@router.get("/api/rag/arrays")
def api_rag_arrays():
    return {"schema": SCHEMA, "arrays": arrays(), "draft_only": True, "attribution": ATTR}


@router.get("/api/rag/array/{name}")
def api_rag_array(name: str):
    a = array(name)
    if a is None:
        return JSONResponse(status_code=404, content={
            "schema": SCHEMA, "status": "unknown_array", "array": name[:80],
            "draft_only": True, "attribution": ATTR})
    a.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return a


@router.get("/api/rag/query")
def api_rag_query(q: str = "", limit: int = 25):
    out = query(q, limit)
    out.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return out


@router.post("/api/rag/ingest")
def api_rag_ingest():
    return refused()


if __name__ == "__main__":
    print(json.dumps(census(), indent=1)[:1500])
