# AUDIT lane — ECXI-AI UI wiring, lane 11 (2026-12-28)

An audit surface earns its name by checking things that can disagree with each other. This lane
is therefore all parity: repo head vs floor head, receipt md5s across two floors, pack lineage,
and a file-level diff of the two registry planes.

## Files

| path | role |
|---|---|
| `server/hud_audit.py` | git chain, receipt parity, pack lineage, registry plane diff, findings union |
| `server/hud/audit.html` | verdict, findings, delivery, chain, pack lineage, registry planes, commits, receipts |
| `server/serve_ui_lanes.py` + `server/server.py` | eleventh lane mounted (guarded) |
| `tests/test_audit_ui.py` | 10-check acceptance suite |

## Endpoints

```
GET  /api/audit             census (five sections + findings + verdict)
GET  /api/audit/chain       commit chain + floor REPO-HEAD parity + tree cleanliness
GET  /api/audit/receipts    receipt inventory both floors with md5 parity
GET  /api/audit/packs       skill-pack lineage (current + supersedes edge)
GET  /api/audit/registers   two-plane registry diff
POST /api/audit/sign        403 hitl_required
```

## Measured on this seat (2026-12-28)

```
commits            24 (KALI 0fdbbdf … AUDIT 9d7c2ce)
receipts           10 working / 10 delivery · RECEIPT PARITY CLEAN (10 common, 0 mismatch)
delivery           205 entries · MANIFEST md5 · .TAG-ESTATE-SYNC-20261228
packs              seat-skills-full-20261228-h.tgz (R8) ⟵ supersedes seat-skills-full-20261228-g.tgz (R7)
registry planes    /root/.hermes/registries 17 files · /opt/ecxi/estate-sync/registries 9 files
                   9 common · 8 only on the Hermes plane · 1 differing
                   → "REGISTRY PLANES DIFFER: 8 only on /root/.hermes/registries"
```

## The lane caught its own author

Two findings appeared and were resolved live, in order, without touching the lane's code:

1. First run: **"repo working tree is dirty"** — the new lane files were still uncommitted.
2. After the commit: **"floor REPO-HEAD.txt does not match the checked-out commit"** — the floor
   was written before the commit, so it named `86a8dd6` while HEAD was `9d7c2ce`. That is a real
   bookkeeping gap a human would have missed, surfaced within a minute of it existing.

Only one finding survives the delivery refresh, and it is a genuine estate observation:

**The two registry planes are not equal.** Eight registers exist only on
`/root/.hermes/registries` (`CHAIN-ATTESTATION-ADDRESS-REGISTER-20261210.json`,
`ECXI-CRED-REGISTER-CANON-20261218.json`, `ECXI-CRED-REGISTER-ZAI-20261218.json`,
`ECXI-REFERENCES-AWAITING-ESTATE-20261202.json`, `SEAT-PLAN.json`, `honorifics-register.json`,
`productization-register.json`, `productization-register-ACTIVEAI-20261214.json`), and
`CHAIN-ATTESTATION-ADDRESS-REGISTER-20261210.json` **differs** between the planes. Whoever owns
the estate-sync plane should decide whether that is intentional (a curated subset) or drift.

## Laws encoded

- **Parity is measured, never assumed**: head vs floor, md5 vs md5, plane vs plane. The suite
  re-derives each verdict from the raw rows and fails if the label disagrees.
- **Findings are the union of the checks** (`findings_union` test), and
  `verdict == "AUDIT CLEAN"` is asserted to be equivalent to zero findings — a clean banner
  cannot be printed over a failing check.
- **Read-only**: `mutating: false`; the only non-GET route is the documented 403 sign refusal.
- Signing is refused because an audit line needs a named signer and a ledger row — this surface
  only checks what already exists.

## Run

```bash
cd server && python3 serve_ui_lanes.py --port 8751
# http://127.0.0.1:8751/hud/audit.html
# http://127.0.0.1:8751/hud/index.html    HUD panels 11-21
python3 ../tests/test_audit_ui.py          # 10/10
```

POWERED BY ECXI · MANAGED BY ENERGY CAPITAL LLC
