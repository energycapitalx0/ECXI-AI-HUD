# GATES lane — ECXI-AI UI wiring, lane 8 of 8 (2026-12-28)

The last lane, and the one that makes the other seven trustworthy: every other surface is
read-only **by construction**, and this is the screen that proves it — plus the estate's own
switch, loop, cap and law gates in one place.

## Files

| path | role |
|---|---|
| `server/hud_gates.py` | switches, loop, CAP-SUPPRESS, law gates, per-lane posture matrix, verdict |
| `server/hud/gates.html` | verdict banner, switches, loop, cap, law gates, lane matrix |
| `server/serve_ui_lanes.py` + `server/server.py` | eighth lane mounted (guarded) |
| `tests/test_gates_ui.py` | 10-check acceptance suite |

## Endpoints

```
GET  /api/gates           the matrix: switches, loop, cap, law gates, lanes, verdict
GET  /api/gates/switches  switch states only (+ which files were read)
GET  /api/gates/lanes     per-lane posture only
POST /api/gates/open      403 hitl_required
```

## The verdict on this seat (2026-12-28)

```
ALL LANES CLOSED · 7/7 lanes · 0 switches on · 2 law gates

KALI      active_scan_enabled=false live_scan=false
PENTAGI   active_scan_enabled=false live_scan=false scan_licence=false
          execution_authorized=false payloads_permitted=false
MALTEGO   active_scan_enabled=false live_scan=false graph_populated=false
ESTATE    actuation=false
SKILLS    mutating=false
MODELS    mutating=false
RAG       mutating=false

PRODSWITCH   OFF        (owner order 2026-12-28T12:20Z)
DEVSWITCH    ABSENT     (absent = not enabled, fail-closed)
DRAFTSWITCH  ABSENT     (absent = not enabled, fail-closed)
loop         ORTHOGONALS · PAUSED-PRODSWITCH-OFF · iteration 3 · phase repo-trio-wired
CAP-SUPPRESS ON · 11 verbs suppressed · still HITL: mutate, execute_live, sell, deploy_public
             live_sell false
law gates    swiss_osint (5 statutes, Zefix/SHAB/OpenData/OpenCorporates-CH)
             lab_toolkit (execution_permitted false, live_use/scan/exploit false, 5 doctrines)
```

## Why the matrix is trustworthy

- **Read from the lane modules, not typed here.** `lane_posture()` imports `hud_<lane>` and
  calls its own `census()`, then looks for `mutating` / `actuation` / `active_scan_enabled` /
  `live_scan` / `scan_licence` / `execution_authorized` / `payloads_permitted`. A lane that
  starts reporting `true` turns its row red and the header verdict follows it.
- **The verdict is computed, and the suite proves it.** `verdict_follows_matrix` injects a
  fake lane module whose `census()` returns `execution_authorized: true` and asserts the
  verdict becomes `OPEN: … FAKEOPEN`. A hardcoded "ALL CLOSED" banner cannot pass this suite.
- **Switches fail closed, twice over.** Missing `PRODSWITCH` reads `OFF`; an unparseable file
  reads `UNREADABLE` with `is_on: false`. Both are asserted by mocking the paths away.

## Laws encoded

- read-only: `mutating: false`; the only non-GET route is the documented 403 `open` refusal,
  and the test asserts the request body is never echoed (the law text may name the switches —
  the *request* may not come back)
- CAP-SUPPRESS is surfaced with both lists: what is suppressed (observe/status/list/ping/…)
  and what still needs a ticket (mutate, execute_live, sell, deploy_public)
- opening a switch is an owner act with a dated state write and a receipt — not a UI toggle

## Run

```bash
cd server && python3 serve_ui_lanes.py --port 8751
# http://127.0.0.1:8751/hud/gates.html    the matrix
# http://127.0.0.1:8751/hud/index.html    HUD panels 11-18
python3 ../tests/test_gates_ui.py          # 10/10
```

POWERED BY ECXI · MANAGED BY ENERGY CAPITAL LLC
