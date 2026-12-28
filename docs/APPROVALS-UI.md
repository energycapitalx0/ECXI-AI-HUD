# APPROVALS lane — ECXI-AI UI wiring, lane 10 (2026-12-28)

Approvals are the estate's most misread surface. This lane separates three things that get
conflated: **policy** (what needs a human), **HITL inventory** (which actions in this HUD are
gated), and **the ledger of record** (what a human actually granted).

## Files

| path | role |
|---|---|
| `server/hud_approvals.py` | policy, derived HITL inventory, ledger parse with integrity verdict + router |
| `server/hud/approvals.html` | policy, queue truth, ledger integrity, HITL table, ledger table |
| `server/serve_ui_lanes.py` + `server/server.py` | tenth lane mounted (guarded) |
| `tests/test_approvals_ui.py` | 9-check acceptance suite |

## Endpoints

```
GET  /api/approvals          census (policy + HITL inventory + ledger summary)
GET  /api/approvals/ledger   ledger of record with integrity block
GET  /api/approvals/hitl     derived HITL action inventory
POST /api/approvals/grant    403 hitl_required
```

## Measured on this seat (2026-12-28)

```
HITL actions   10 — one per lane, each a POST that answers 403 hitl_required:
               /api/kali/scan · /api/pentagi/run · /api/maltego/transform ·
               /api/estate/action · /api/skills/install · /api/models/switch ·
               /api/rag/ingest · /api/gates/open · /api/ops/action · /api/approvals/grant
policy         CAP suppress ON · suppressed observe/status/list/ping/report (+a2a, los, osint)
               still HITL: mutate, execute_live, sell, deploy_public · live_sell false
ledger         8 rows · 1 ACTIVE · 5 REVOKED · 2 UNKNOWN state · 2 missing sha16
               md5 8d67c98d12f5… (WEBB-APPROVALS.json, CIPHERBIT-REFACTOR-20261222)
```

## Ledger findings — the reason this lane matters

Parsing the ledger of record turned up real gaps, and the lane reports them instead of
smoothing them:

```
LEDGER INTEGRITY GAPS: 2 row(s) without sha16, 2 with no revocation state, 1 duplicated ref(s)

WEBB-CEO-UNGATE-20261222       revoked=None  sha16=None
WEBB-CEO-UNGATE-ALL-20261222   revoked=None  sha16=None
WEBB-TEST-001                  appears 5×   (same sha16 0cde21c4…)
```

Three separate problems, all honestly surfaced:

1. **The two standing CEO overrides carry no integrity hash.** Every other row has a `sha16`;
   these two — the ones granting ungated authority to CTO/CAIO roles — do not.
2. **They have no `revoked` field at all.** The obvious `bool(a.get("revoked"))` would read
   `None` as `False` and report both as **ACTIVE grants**. That is how a ledger starts
   reporting authority nobody verified, so the lane keeps a tri-state instead:
   `ACTIVE` / `REVOKED` / `UNKNOWN`, and `UNKNOWN` is never counted as active.
3. **A test fixture leaked into the record five times.** `WEBB-TEST-001` sits in the ledger
   five times with an identical sha16 — the same row appended repeatedly.

Whoever owns `WEBB-APPROVALS.json` should decide: hash the two ungated rows, record their
revocation state, and drop or mark the duplicate fixtures. The lane will show the situation as
clean the moment the file is fixed — nothing in the code has to change.

## Laws encoded

- **The HITL inventory is derived, not typed.** It walks each lane module's router and keeps
  only non-GET routes; the suite asserts no `GET` appears and that ≥9 lanes contribute.
- **No invented queue.** `queue.server_side_queue: false` with the reason: Hermes approvals are
  per-turn, taken by a human in the asking session, and land in the ledger when granted. A
  "pending: 0" panel would be theatre.
- **A missing field is UNKNOWN, not false** (tri-state above), and the suite asserts
  `(state == "ACTIVE") == (revoked is False)` row by row.
- **Grant is refused**: 403 `hitl_required`, request never echoed (nonce-tested).

## Run

```bash
cd server && python3 serve_ui_lanes.py --port 8751
# http://127.0.0.1:8751/hud/approvals.html
# http://127.0.0.1:8751/hud/index.html    HUD panels 11-20
python3 ../tests/test_approvals_ui.py      # 9/9
```

POWERED BY ECXI · MANAGED BY ENERGY CAPITAL LLC
