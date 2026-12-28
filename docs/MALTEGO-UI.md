# MALTEGO / OSINT lane — ECXI-AI UI wiring, lane 3 (2026-12-28)

Third surface of the ECXI-AI UI wiring pass. **Dualuse is fixed by order to
`research|audit`** — this lane is passive, lawful open-source intelligence over estate
registers and public sources, and the payload states that on every response.

## Files

| path | role |
|---|---|
| `server/hud_maltego.py` | the lane: OSINT classes, entity/transform model, tools, confidence machinery, router |
| `server/hud/maltego.html` | policy, classes of record, transform table, confidence legend |
| `server/serve_ui_lanes.py` | runner — now serves KALI + PENTAGI + MALTEGO |
| `tests/test_maltego_ui.py` | 9-check acceptance suite |

## Endpoints

```
GET  /api/maltego              census: policy, classes, tools, graph counts, methodology
GET  /api/maltego/classes      the OSINT classes of record (+ source md5, lawful_only, cap_suppress)
GET  /api/maltego/graph        entity + transform model (declared, passive-only, populated=false)
POST /api/maltego/transform    always 403 lawful_order_required
```

## Policy (encoded, not prose)

```json
{"dualuse": ["research", "audit"],
 "dualuse_excluded": ["offensive", "active_probe", "covert_surveillance",
                      "private_credential_capture"],
 "lawful_only": true, "cap_suppress": true, "passive_only": true,
 "pii_requires_order": true, "transform_hitl": true, "graph_populated": false}
```

## What it reports on this seat

- **3 OSINT classes of record** from `estate-bind/OSINT-CLASSES.json`
  (series `ECXIOSX-DUALUSE-A2A-OSINT-LOS-THIRE360-LIVE-HUD-20261225`, `lawful_only`,
  `cap_suppress`): `EcxiOsintIntelIntake`, `EcxiOsintTechDash`, `EcxiOsintBugbountyLedgers`,
  each with its routes and its law line.
- **10 entities / 8 transforms**, all transforms passive: CT logs → subdomain, passive DNS →
  ip, WHOIS/RIR → netblock, RIR+BGP → asn, CT SAN → certificate, public registries →
  domain, published sitemap → url, published contact pages → email.
- **Tool presence probed live**: spiderfoot, recon-ng, whois, dig PRESENT; **maltego MISSING**
  (the graph tool is not installed on this seat — the lane models the estate's graph instead
  of pretending the binary exists).
- **Confidence machinery** from the THIRE OSINT methodology skill (path + md5 + lines):
  TENTATIVE / FIRM / CONFIRMED and the rule of three.

## Laws encoded

- `graph_populated: false` — the model is **declared, not populated**. No live collection
  runs from this seat, and nothing claims otherwise.
- PII entities (`email`, `person`) carry `pii: true`; the transform that would produce an
  email is marked `requires_order`, and the UI flags both.
- `POST /transform` is 403 `lawful_order_required`; the response lists what is missing
  (written authorization or documented lawful basis, exact in-scope asset, data-minimisation
  note for PII, named operator) and never echoes the submitted entity or target.
- The suite asserts the census exposes **no `target`/`subject`/`seed` field** — there is
  nowhere to type a target on this surface.

## Run

```bash
cd server && python3 serve_ui_lanes.py --port 8751
# http://127.0.0.1:8751/hud/maltego.html    policy, classes, graph, confidence
# http://127.0.0.1:8751/hud/index.html      HUD panels 11 (KALI) 12 (PENTAGI) 13 (MALTEGO)
python3 ../tests/test_maltego_ui.py          # 9/9
```

POWERED BY ECXI · MANAGED BY ENERGY CAPITAL LLC
