# KALI lane — ECXI-AI UI wiring, lane 1 (2026-12-28)

First surface of the ECXI-AI UI wiring pass. Inventory-only: the HUD shows what Kali
security tooling this seat actually has, and refuses to run any scan.

## Files

| path | role |
|---|---|
| `server/hud_kali.py` | the lane: census + FastAPI router (`/api/kali`, `/manifest`, `/tool/<name>`, `POST /scan`) |
| `server/serve_ui_lanes.py` | standalone runner for all UI lanes (KALI + PENTAGI) + static HUD pages |
| `server/serve_kali_hud.py` | thin shim kept for earlier run commands |
| `server/hud/index.html` | panel **11 · KALI TOOLCHAIN** (live counters, core tool states, link to full census) |
| `server/hud/kali.html` | full census page: 194 rows, state + category filters, opt-in version probe |
| `tests/test_kali_ui.py` | 9-check acceptance suite (payload, real presence, HTTP, UI files, no secrets) |

`server/server.py` mounts the router inside a guard, so a broken lane can never take the
HUD down:

```python
try:
    from hud_kali import router as kali_router
    app.include_router(kali_router)
except Exception as _kali_exc:
    print(f"[hud] KALI lane UNAVAILABLE: {_kali_exc}")
```

## Run

```bash
cd server
python3 serve_ui_lanes.py --port 8751     # all UI lanes
# http://127.0.0.1:8751/hud/kali.html      full census
# http://127.0.0.1:8751/hud/index.html     HUD with panel 11

python3 ../tests/test_kali_ui.py           # 9/9
```

The full HUD (`server.py`) additionally needs `anthropic`, `RealtimeSTT` and a mic; this
lane deliberately does not.

## Envelope (every response)

```json
{"schema": "ecxi.ai.hud.kali.v1", "lane": "KALI", "surface": "ECXI-AI HUD",
 "counts": {"present": 94, "total": 194, "missing": 100},
 "manifest": {"source": "kali-on-ubuntu/kalitools.txt", "tools_listed": 193},
 "draft_only": true, "active_scan_enabled": false, "live_scan": false}
```

Presence is `shutil.which(name)` on the serving seat — never an assumption, never a
cached claim. Versions are probed only on `?probe=1` (or the census page's PROBE
VERSIONS button) with an 8s per-tool timeout; a failed probe records
`probe_error:<Type>`, not a fabricated version.

## Laws encoded

- **No scan execution.** `POST /api/kali/scan` always answers `403 hitl_required`, and the
  request body is never echoed. Turning that into a 200 is a defect, not a feature.
- **No target input anywhere.** The UI has no target field; there is nothing to submit.
- **Draft-only.** `draft_only: true`, `active_scan_enabled: false`, `live_scan: false` on
  every payload, plus a visible DRAFT badge on the page.
- **Honest gaps.** `msfconsole` shows MISSING where it is not installed; the census never
  upgrades a missing tool to "available in Kali" because the manifest lists it.

## Manifest

Read from `kali-on-ubuntu/kalitools.txt` (193 unique tools), resolved in this order:
`$ECXI_KALI_MANIFEST`, `/root/hermes-hudui/kali-on-ubuntu/kalitools.txt`,
`/opt/data/ECXI-AI-HUD/kali-on-ubuntu/kalitools.txt`, `/opt/ecxi/kali-on-ubuntu/kalitools.txt`.
The six core tools of record (nmap, nikto, sqlmap, msfconsole, hydra, aircrack-ng) are
always censused even when the manifest is absent, so the lane never renders empty.

## Next lanes (same shape)

`ESTATE` (nodes/registries), `SKILLS` (171-skill canon census), `MODELS` (ollama/vLLM
lanes), `RAG` (array row counts), `GATES` (PRODSWITCH/DEVSWITCH state). Each gets
`server/hud_<lane>.py` + a panel + a test file, wired with the same guard.

POWERED BY ECXI · MANAGED BY ENERGY CAPITAL LLC
