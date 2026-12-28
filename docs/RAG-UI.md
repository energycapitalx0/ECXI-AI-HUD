# RAG lane — ECXI-AI UI wiring, lane 7 (2026-12-28)

Seventh surface of the ECXI-AI UI wiring pass. It reports the vector arrays of record and
lets you **look inside them by term** — while being explicit that this is not a vector query.

## Files

| path | role |
|---|---|
| `server/hud_rag.py` | array census with record dedupe, per-array histograms + samples, term probe, router |
| `server/hud/rag.html` | totals, method, top arrays, term probe table, arrays-of-record table |
| `server/serve_ui_lanes.py` + `server/server.py` | seventh lane mounted (guarded) |
| `tests/test_rag_ui.py` | 10-check acceptance suite |

## Endpoints

```
GET  /api/rag                  census (counts, top arrays, all arrays)
GET  /api/rag/arrays           array rows only
GET  /api/rag/array/{name}     one array: version, kinds, ratings, 6 sample rows, md5
GET  /api/rag/query?q=&limit=  term match over excerpts + paths (NOT a vector search)
POST /api/rag/ingest           403 hitl_required
```

## Measured on this seat (2026-12-28)

```
arrays          20          rows indexed 6,499        with vectors 13 / 20
planes scanned  3           dim 256 · scheme hashed-tf-l2-blake2b
top             ACTIVEAICH v4 1755 · ORTHOGONALS v13 1408 · EPOCHAOCH v32 1391
                ECXIOSX-SB-DUALUSE v1 1081 · PRODUCTIZATION-ECXI-BUILDS-ARRAYS v1 253 · ECXIREBRAND v4 238
ORTHOGONALS     v13, 1408 rows, 4 superseded copies tracked
                kinds corpus 342 / doc 297 / config 113
                ratings BUY 453 / STRONG BUY 439 / OVERWEIGHT 287
term probe      q=sovereign → 3 hits of 49 rows scanned (ORTHOGONALS corpus)
                q=cipherbit → 40 hits of 630 rows scanned
```

## The two rules that make this lane honest

**1. One row per array name — the copy of record wins.** Arrays are duplicated across
planes (`ORTHOGONALS.json` existed in five places, versions 11/12/13 plus a `.bak`). The lane
keeps the highest version, counts the rest under `superseded_paths`, and never lets a stale
copy answer `/array/{name}`. Files matching `*.bak|*.old|*.tmp|*.orig` are excluded outright.

**2. Term match is labelled as term match.** `query()` does a case-insensitive substring scan
over each row's `excerpt` and `path` and returns `method: "case-insensitive term match over
row excerpt + path — NOT a vector search"`. A real vector query needs the query embedding and
the ops-box store; pretending otherwise is how a UI starts lying about retrieval quality. The
suite asserts the method string, and proves the probe finds a word taken from a real excerpt.

Vectors themselves are **never emitted**: `/array/{name}` returns `vector_emitted: false`,
samples carry id/path/lane/kind/rating/sha256-prefix/160-char excerpt, and the suite asserts
no `vec`/`vector`/`embedding` key appears in any response.

## Laws encoded

- read-only: `mutating: false`; the only non-GET route is the documented 403 ingest refusal
- ingest is gated because building/merging an array recomputes a digest and lands a new store
  version — an owner order plus the pipeline builder, not a button
- no embedding is computed anywhere in the lane
- the request body of a refused ingest is never echoed

## Run

```bash
cd server && python3 serve_ui_lanes.py --port 8751
# http://127.0.0.1:8751/hud/rag.html      arrays + term probe
# http://127.0.0.1:8751/hud/index.html    HUD panels 11-17
python3 ../tests/test_rag_ui.py            # 10/10
```

POWERED BY ECXI · MANAGED BY ENERGY CAPITAL LLC
