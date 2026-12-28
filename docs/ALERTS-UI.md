# ALERTS lane — ECXI-AI UI wiring, lane 13 (2026-12-28)

OBSERVE reports raw signals. ALERTS decides whether any of them is *wrong*, for how long, and
who is expected to act.

## Files

| path | role |
|---|---|
| `server/alerts.rules.json` | 12 rules: id, title, severity, source lane, owner_action |
| `server/hud_alerts.py` | one condition function per rule id, evaluator, in-memory first-seen, warnings |
| `server/hud/alerts.html` | summary, store truth, firing table, all-rules table |
| `server/serve_ui_lanes.py` + `server/server.py` | thirteenth lane mounted, plus a `_warm()` at start |
| `tests/test_alerts_ui.py` | 10-check acceptance suite |

## Endpoints

```
GET  /api/alerts         census (alerts, counts by severity/state, store truth)
GET  /api/alerts/rules   the rule set with live state
POST /api/alerts/ack     403 hitl_required
```

## Measured on this seat (2026-12-28)

```
rules 12 · firing 4 · ok 8 · unknown 0 · highest HIGH

FIRING  high    AGENT-PUBLIC     3978/0.0.0.0 hermes, 3978/[::] hermes, 8080 docker-proxy
FIRING  medium  AUDIT-FINDINGS   registry planes differ (8 registers only on the Hermes plane)
FIRING  medium  LEDGER-SHA       2 approval rows missing sha16
FIRING  low     HEARTBEAT-STALE  4 stale of 5
OK      critical SWITCH-ON · LANE-OPEN · UNIT-FAILED · NO-HEARTBEAT
OK      high    DISK-HIGH        all filesystems < 90%
OK      medium  CRON-FAILING · SKILLS-DRIFT
```

`MEM-HIGH` fired at 90.1 % during the build and cleared on its own two minutes later — the lane
resolves on evidence, not on a stored state someone has to clear.

## Design rules that keep this honest

1. **Every rule id must have a condition.** `rules_have_conditions` fails if the JSON declares a
   rule that `CONDITIONS` cannot evaluate — no decorative rules that always show OK.
2. **Unreadable source ⇒ UNKNOWN, never OK.** If a source lane cannot be imported or its census
   fails, the rule reports `UNKNOWN` with the reason. A blind check is not a pass, and the suite
   pins it by mocking `_census` to return `None`.
3. **No alert store — and the lane says so.** `store.persisted: false`, with the note that
   first-seen lives in this process only and resets on restart. The alternative (pretending to
   have history) is how a monitoring page starts lying.
4. **Acknowledgement is refused** (403 `hitl_required`) because it needs a named operator, a
   persisted row and a silence window — none of which exist here yet.
5. **Aggregate lanes need warming.** `/api/alerts` walks six other censuses (~16 s cold). The
   runner now evaluates alerts/gates/observe once at start (`_warm()`), the cache holds 30 s, and
   the page retries every 2 s rather than showing "loading…" as if broken. Cold 15.9 s → warm
   0.012 s, measured.

## Run

```bash
cd server && python3 serve_ui_lanes.py --port 8751
# http://127.0.0.1:8751/hud/alerts.html
# http://127.0.0.1:8751/hud/index.html    HUD panels 11-23
python3 ../tests/test_alerts_ui.py         # 10/10
```

POWERED BY ECXI · MANAGED BY ENERGY CAPITAL LLC
