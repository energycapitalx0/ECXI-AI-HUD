# ESTATE lane — ECXI-AI UI wiring, lane 4 (2026-12-28)

Fourth surface of the ECXI-AI UI wiring pass. It answers one question honestly: **what does
this estate consist of right now, from this seat** — and it refuses to change any of it.

## Files

| path | role |
|---|---|
| `server/hud_estate.py` | nodes from the fleet registry, gates, register planes, delivery floors, seat identity, opt-in TCP probe |
| `server/hud/estate.html` | seat + gates + register planes + node table with a PROBE REACHABILITY button |
| `server/serve_ui_lanes.py` | runner — KALI + PENTAGI + MALTEGO + ESTATE |
| `tests/test_estate_ui.py` | 9-check acceptance suite |

## Endpoints

```
GET  /api/estate                 census (seat, counts, gates, nodes, registries, delivery)
GET  /api/estate/nodes?probe=1   node rows; probe=1 adds read-only TCP reachability
GET  /api/estate/gates           PRODSWITCH + loop state (fail-closed)
GET  /api/estate/registries      register-plane counts + fleet registry md5
POST /api/estate/action          always 403 hitl_required
```

## What it reports on this seat (2026-12-28)

- seat: `a825025357.local` · `179.43.157.66` · registry row claiming this address: **LILSIS-C**
  (name drift is shown, not hidden — the estate has used several codenames for this box)
- nodes: **13** in the fleet registry — 2 keyed-accessible, 5 dark
  (DECOMMISSIONED / TERMINATED / SUPERSEDED / unreachable)
- gates: **PRODSWITCH OFF**, productization NOT permitted, loop `PAUSED-PRODSWITCH-OFF`
- register planes: `/root/.hermes/registries` 17 files · `/opt/ecxi/estate-sync/registries` 9
- fleet registry of record: `/root/fleet-registry-20261227.json`, md5 `21e9185727d326e811b18c9147b2e53b`, 13 assets
- delivery floor: `/home/webb/20261228/84428`, 161 manifest entries, tag present

## Reachability probe (opt-in, read-only, registered addresses only)

`GET /api/estate/nodes?probe=1` runs one TCP connect per **registered** address on 22/80/443
with a 1.2 s timeout. No auth attempt, no scan of unregistered neighbours, no packet beyond
the connect. Result on this seat (browser run, 9 s):

```
BIGBRO        REACHABLE  22:up 80:up 443:up
BIGSIS        DARK       22:dn 80:dn 443:dn
ECXI-AI-legacy REACHABLE 22:up 80:up 443:up
ECXII-B       REACHABLE  22:dn 80:dn 443:up
ECXII-EDGE    REACHABLE  22:up 80:up 443:up
ECXINASX      REACHABLE  22:up 80:up 443:dn
LILSIS-A      REACHABLE  22:up 80:dn 443:dn
LILSIS-B      DARK       22:dn 80:dn 443:dn
LILSIS-C      REACHABLE  22:up 80:up 443:dn
vpslonw       REACHABLE  22:up 80:up 443:up
```

## Laws encoded

- **Census only.** `actuation: false`; `POST /api/estate/action` is 403 `hitl_required` and
  never echoes the node or operation submitted. The suite fails if any other non-GET route
  appears on the lane.
- **No key material.** Rows carry auth mode and a boolean `key_present`; the suite asserts the
  census contains no private-key shape and no `ssh-ed25519 AAAA…` material.
- **Gates fail closed.** Missing or unreadable `PRODSWITCH.json` reads `OFF` and
  `productization_permitted: false` — asserted by mocking the file away.
- **Probe scope.** The suite mocks the socket and asserts the probe only ever connects to
  registry addresses on 22/80/443.
- **Honest key state.** `KEY ON SEAT` / `NO KEY HERE` is a filesystem fact about this seat,
  not a claim about the node's own key ring.

## Run

```bash
cd server && python3 serve_ui_lanes.py --port 8751
# http://127.0.0.1:8751/hud/estate.html    seat, gates, registers, nodes + PROBE
# http://127.0.0.1:8751/hud/index.html     HUD panels 11-14
python3 ../tests/test_estate_ui.py         # 9/9
```

POWERED BY ECXI · MANAGED BY ENERGY CAPITAL LLC
