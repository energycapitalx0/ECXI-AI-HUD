# PENTAGI lane — ECXI-AI UI wiring, lane 2 (2026-12-28)

Second surface of the ECXI-AI UI wiring pass. **CISO steer 2026-12-28: KALI and
PentAGI are in scope for our native systems.** The `no_kali_pentagi` rule that guards
the upstream/Hermes-tree inventories stays exactly where it was — it excludes those
collections from shipped trees, it is not a ban on wiring our own estate.

What that means in practice: PentAGI is wired as an **advisory** surface. The lane
renders the plan of record, the authorization gate and the laws; it never renders a
payload, never runs a command, and refuses execution until the gate is signed.

## Files

| path | role |
|---|---|
| `server/hud_pentagi.py` | the lane: artifact discovery, gate model, FastAPI router |
| `server/hud/pentagi.html` | gate checklist + engagement header + plans (section headings only) |
| `server/serve_ui_lanes.py` | canonical runner for all UI lanes (KALI + PENTAGI) |
| `server/serve_kali_hud.py` | thin shim kept for earlier run commands |
| `tests/test_pentagi_ui.py` | 9-check acceptance suite |

## Endpoints

```
GET  /api/pentagi             census: counts, scope, engagement, adapter, plans, policy, gates
GET  /api/pentagi/gate        the six authorization-gate items + law
GET  /api/pentagi/plan/<id>   one plan: metadata + section HEADINGS (no body text)
POST /api/pentagi/run         always 403 hitl_required, returns the open gate keys
```

## Artifacts it discovers (dedupe by content md5)

Roots: `$ECXI_PENTAGI_ROOTS` (colon-separated) else the estate registers, the BIGSIS
endpoint docs, the THIRE cyber-AI lab adapters tree, and this repo's `docs/`.
Kinds: `plan` (advisory markdown), `engagement` (fenced key/value header), `adapter`
(the HotWAN→PentAGI adapter — inventoried, never executed), `register`.

On this seat it finds 4 artifacts: 2 plans, 1 engagement (`THIRE-ESTATE-2026Q4`, draft),
1 adapter (`hotwan_pentagi_adapter.py`).

## The gate (the point of the lane)

Six items, all `OWNER TO CONFIRM` until the owner signs:

1. written authorization from the system owner
2. exact staging hostnames / IPs / paths
3. explicit out-of-scope assets
4. approved test window + rate limits
5. jurisdiction / contract
6. named operator with stop authority

Law carried verbatim from the plan of record: *"Nicht beginnen, bevor dokumentiert und
genehmigt. ‚Unsere Staging-App' genügt nicht."* — the catalog rule is that "our staging
app" is not a scope.

## Laws encoded

- `scan_licence: false`, `execution_authorized: false`, `autonomous_testing: false`,
  `payloads_permitted: false`, `hitl: true` on every payload and every page.
- Plan detail returns **headings only**; the test asserts no fenced code, no `curl/nmap/
  sqlmap` command shapes, no `' OR` / `UNION SELECT` / `<script` payload shapes.
- `POST /run` is 403 `hitl_required` and never echoes the request body back.
- The adapter is inventory: the response says it is importable only inside the THIRE lab
  tree and is never executed here.

## Run

```bash
cd server
python3 serve_ui_lanes.py --port 8751
# http://127.0.0.1:8751/hud/pentagi.html   gate + plans
# http://127.0.0.1:8751/hud/index.html     HUD panels 11 (KALI) + 12 (PENTAGI)

python3 ../tests/test_pentagi_ui.py        # 9/9
python3 ../tests/test_kali_ui.py           # 9/9
```

## Next lanes

`ESTATE` (nodes/registries) · `SKILLS` (171-skill canon) · `MODELS` · `RAG` · `GATES`.
Same shape: `server/hud_<lane>.py` + panel + page + test, guarded mount.

POWERED BY ECXI · MANAGED BY ENERGY CAPITAL LLC
