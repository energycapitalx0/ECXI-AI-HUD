# DASHBOARD lane — ECXI-AI UI wiring, lane 14 (2026-12-28)

Thirteen lanes each answer one question. This lane answers the ones that need several lanes at
once, and it is the deepest integration point in the HUD: a roll-up, a lane × dimension matrix, a
merged timeline, federated search, per-lane drill-through and a machine-readable manifest.

## Files

| path | role |
|---|---|
| `server/hud_dashboard.py` | lane registry, per-lane status rules, roll-up/KPIs, matrix, timeline, search, drill, manifest |
| `server/hud/dashboard.html` | 12 KPI tiles, lane table with page/drill/api links, federated search, timeline, drill panel |
| `server/serve_ui_lanes.py` + `server/server.py` | fourteenth lane mounted; `_warm()` order gates → observe → alerts |
| `tests/test_dashboard_ui.py` | 11-check acceptance suite |
| `docs/DASHBOARD-UI.md` | this file |

## Endpoints

```
GET  /api/dashboard                  rollup + kpis + matrix head + timeline head
GET  /api/dashboard/matrix           lane × (state, read_only, gated, live_probe, alerts)
GET  /api/dashboard/timeline         commits + receipts + packs + tags, merged newest-first
GET  /api/dashboard/search?q=&limit= federated term search across five sources
GET  /api/dashboard/drill/{lane}     one lane + its cross-links (alerts, gate state, HITL route)
GET  /api/dashboard/manifest         machine-readable lane index (page + api + state)
POST /api/dashboard/export           403 hitl_required
```

## Measured on this seat (2026-12-28)

```
overall         WARN — "13 lanes · 4 warn · none failing"
counts          ok 9 · warn 4 · fail 0 · unknown 0
kpis            skills 171 (22 lanes) · arrays 20 · rows 6,499 · nodes 13 · HITL 10 ·
                alerts firing 4 · services 10 · commits 27 · receipts 13 ·
                delivery entries 224 · public listeners 8
warn lanes      MODELS (seat not estate-branded) · APPROVALS (2 rows missing sha16) ·
                AUDIT (findings) · ALERTS (4 firing, highest high)
matrix          live_probe lanes: ESTATE, OBSERVE, OPS, MODELS
timeline        41 events merged (commits, receipts, tags, pack) newest-first
search "alerts" 4 hits — skills 0 · rag 2 · approvals 0 · receipts 1 · commits 1,
                each source reporting its own method (RAG says "NOT a vector search")
drill AUDIT     warn · 2 findings · HITL route none · links → ALERTS, GATES, APPROVALS, AUDIT
manifest        13 lanes with page + api + state
```

## Deep-integration surfaces (what makes this more than a summary)

1. **Status is derived, never typed.** `STATUS[lane]` reads that lane's own census and returns
   `(state, reason)`. Nine of thirteen are `ok` because their own numbers say so, and the four
   warnings name the exact defect (`2 missing sha16`, `seat not estate-branded`, …).
2. **Drill-through carries the cross-links.** `/drill/AUDIT` returns the lane's census summary,
   the alert that sources it, the HITL route it owns (if any), its row in the GATES refusal
   matrix, and why each related lane matters. That is the integration a reader actually needs
   when a lane goes yellow.
3. **Federated search keeps each source honest.** Skills by name/path, RAG by its own term probe
   (which reports "case-insensitive term match … NOT a vector search"), approvals by ref,
   receipts by filename, commits by subject. One search box, five methods, none of them
   pretending to be the others.
4. **Timeline is the estate's own record.** Git commits, receipt mtimes, pack lineage and the
   delivery tag merge into one chronological stream — 41 events today.
5. **Manifest is a contract.** `/api/dashboard/manifest` lists every lane with page, api, state
   and reason so cron jobs, the NAS and other agents consume JSON instead of scraping HTML.

## Bug found while wiring (fixed in AUDIT, not here)

The timeline exposed that `hud_audit.chain()` split `git log --format=%H|%h|%s|%aI` on `|` at a
fixed index — and commit subjects legitimately contain pipes (`dualuse research|audit`). The tail
of that subject was being stored as the commit's **date**, so the maltego commit sorted to the
top of every timeline. Format is now `%H|%h|%aI|%s` (subject last) and the corruption is gone.

## Laws encoded

- every lane in `LANES` must appear in the roll-up; counts must sum (`rollup_covers_all_lanes`)
- a lane with no census is `unknown` and **overall becomes fail** — never a silent ok
- a lane reported `ok` must carry a `generated_at` timestamp from its own census
- timeline strictly newest-first (`timeline_sorted`)
- drill 404s on an unknown lane; manifest lists page + api for all lanes
- read-only; the only non-GET route is the documented 403 export refusal

## Run

```bash
cd server && python3 serve_ui_lanes.py --port 8751
# http://127.0.0.1:8751/hud/dashboard.html
# http://127.0.0.1:8751/hud/index.html      HUD panels 11-24
python3 ../tests/test_dashboard_ui.py        # 11/11
```

POWERED BY ECXI · MANAGED BY ENERGY CAPITAL LLC
