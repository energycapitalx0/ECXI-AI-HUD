# MODELS lane — ECXI-AI UI wiring, lane 6 (2026-12-28)

Sixth surface of the ECXI-AI UI wiring pass. It answers three questions that are easy to
confuse and therefore get reported separately:

1. **What brain is this seat using?** — `~/.hermes/config.yaml` `model:` block (provider,
   model id, base_url). No key material, ever.
2. **What does the estate catalog say exists?** — the EPOCHAI catalog of record: 4 models,
   context windows, per-million pricing, limits.
3. **What local inference is running here?** — ollama / lmstudio / vllm / epochai-gateway,
   probed **only** on request, because a dark local port is normal on a seat that calls a
   remote provider.

## Files

| path | role |
|---|---|
| `server/hud_models.py` | seat block, catalog, credential posture, alignment, local probes, router |
| `server/hud/models.html` | seat, alignment, credential posture, local runtimes + PROBE, catalog table |
| `server/serve_ui_lanes.py` + `server/server.py` | sixth lane mounted (guarded) |
| `tests/test_models_ui.py` | 10-check acceptance suite |

## Endpoints

```
GET  /api/models              census (seat, counts, catalog summary, credentials, alignment, local)
GET  /api/models/seat         the seat model block
GET  /api/models/catalog      EPOCHAI catalog of record (+ md5)
GET  /api/models/local?probe=1 local runtimes (UNPROBED by default)
POST /api/models/switch       403 hitl_required
```

## What it reports on this seat (2026-12-28)

```
seat            deepinfra · deepseek-ai/DeepSeek-V4.1-Flash-1017
base_url        https://api.deepinfra.com/v1/openai
config          /root/.hermes/config.yaml · md5 3357852a050c7e24c8f5827d0d713627
gateway-aligned NO (upstream id) — catalog equivalent ecxiai-deepseek-v4.1-flash
catalog         4 models: glm-5.3 (primary, 1M ctx, $3/$0.3/$4) · glm-5.3-flash (aux, $0.4/$0.05/$1.2)
                · deepseek-v4.1-flash · kimi-k3.1-pro (both 256k, unpriced in catalog)
credentials     5 providers configured of 10 lanes, 7 credential rows across 3 env planes — names only
local           ollama / lmstudio / vllm / epochai-gateway → all DARK on this seat (probed)
```

**Finding worth naming:** the seat is *not* routed through the ECXIAI gateway. It calls the
upstream vendor id (`deepseek-ai/DeepSeek-V4.1-Flash-1017` at `api.deepinfra.com`) while the
estate-branded equivalent `ecxiai-deepseek-v4.1-flash` exists in the catalog. The lane says
this in words (`alignment.note`) rather than implying alignment with a green dot.

## Laws encoded

- **No key values.** Credentials are `{keys: [NAMES], configured: bool}`; the suite asserts the
  shape, that names match `[A-Z0-9_]+`, and that no `sk-…`/`ghp_…`/`AIza…` token or private-key
  header appears anywhere in the payload.
- **No brain switch.** `POST /api/models/switch` is 403 `hitl_required`; the submitted model
  id is never echoed. The route-shape test fails on any other non-GET route.
- **Local is opt-in.** `local()` returns `UNPROBED` unless `probe=1`; a probed port that is
  closed reads `DARK`, and an open port that does not answer JSON reads `OPEN-NO-JSON (Type)` —
  never `LIVE` on a guess.
- **Pricing is read, not computed.** Values come from the catalog's
  `pricing_per_million_usd` block; a model with no pricing renders `—` rather than a guess.

## Run

```bash
cd server && python3 serve_ui_lanes.py --port 8751
# http://127.0.0.1:8751/hud/models.html   seat, alignment, credentials, local, catalog
# http://127.0.0.1:8751/hud/index.html    HUD panels 11-16
python3 ../tests/test_models_ui.py         # 10/10
```

POWERED BY ECXI · MANAGED BY ENERGY CAPITAL LLC
