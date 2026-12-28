# OBSERVE lane — ECXI-AI UI wiring, lane 12 (2026-12-28)

OPS says *what* is installed and running. AUDIT says whether the evidence agrees with itself.
OBSERVE is the only lane that reports **liveness and change**: heartbeat ages, load direction,
who is listening, and what the containers are doing right now.

## Files

| path | role |
|---|---|
| `server/hud_observe.py` | heartbeat ages, load with delta, listener scopes, container stats, event counts |
| `server/hud/observe.html` | warnings, load, heartbeats, containers, event tables, public listeners, all listeners |
| `server/serve_ui_lanes.py` + `server/server.py` | twelfth lane mounted (guarded) |
| `tests/test_observe_ui.py` | 11-check acceptance suite |

## Endpoints

```
GET  /api/observe            census (all five sections + warnings)
GET  /api/observe/heartbeat  backend heartbeats with age and stale flag
GET  /api/observe/ports      listeners split loopback / bridge / public
GET  /api/observe/events     state-table counts
POST /api/observe/sample     403 hitl_required
```

## Measured on this seat (2026-12-28)

```
heartbeat   5 backends known, 1 live · newest age 2.7 s · stale after 300 s
            → warning: "4 stale heartbeat(s)"   (dead PIDs left in state.db)
load        1.09 / 0.71 / 0.77 · direction steady (Δ over 250 ms) · mem 87 % of 957 MB
listeners   27 total — 17 loopback · 2 bridge · 8 public
            public: 22 sshd (v4+v6) · 80 docker-proxy (v4+v6) · 3978 hermes (v4+v6) ·
                    8080 docker-proxy (v4+v6)
            bridge: 9090/9091 iron-proxy on 172.17.0.1
containers  hermes-dualuse-lilsisc 0.03 % / 524 KiB · traefik 0.35 % / 34.8 MiB
events      hosted_room_events 0 · async_delegations 0 · delivery_obligations 0 ·
            gateway_routing 50 · conversation_generations 1
```

Two warnings, both genuine:
1. **4 stale heartbeats** — earlier gateway PIDs (939, 1136136, 1127550, 938) still in
   `gateway_heartbeats`. Harmless but it makes "5 backends" look like a fleet when only one is
   alive; the lane reports live/total so nobody reads the raw count as health.
2. **8 public listeners**, including the Hermes gateway on `0.0.0.0:3978`. That is the seat's
   agent API reachable off-host. Worth an explicit decision (firewall, bind to loopback, or
   deliberate exposure behind the edge).

## The scope distinction this lane had to learn

The first pass called every non-loopback bind "public", which counted `172.17.0.1:9090`
(iron-proxy on the docker bridge) as internet-reachable — overstating exposure while the really
serious one (`0.0.0.0:3978`) sat in the same undifferentiated list. The lane now uses four
scopes:

```
loopback   127.x / ::1          reachable from this host only
bridge     172.16/12 · 10/8 · 192.168/16 · fe80 · fd   reachable from containers/overlay only
public     0.0.0.0 / ::         reachable from the network
interface  a specific routable address
```

`public_count` counts only `public`, and the page lists BRIDGE separately. The suite
(`scope_law`) pins it: a `172.17.0.1` bind must be `bridge`, and only `0.0.0.0` counts public.

## Laws encoded

- **Age, not presence**: a heartbeat is stale past 300 s and reported as such; `live/total` is the
  headline, never the raw backend count.
- **Direction, not a single sample**: load is sampled twice ~250 ms apart; the label follows the
  signed delta (`rising` > +0.05, `falling` < −0.05, else `steady`).
- **Zeros are zeros**: empty event tables are reported with the note that no such traffic means
  no such traffic — not health.
- **Read-only**: `mutating: false`; the only non-GET route is the documented 403 capture refusal
  (a pcap/heap dump needs an order and a lawful basis).

## Run

```bash
cd server && python3 serve_ui_lanes.py --port 8751
# http://127.0.0.1:8751/hud/observe.html
# http://127.0.0.1:8751/hud/index.html    HUD panels 11-22
python3 ../tests/test_observe_ui.py        # 11/11
```

POWERED BY ECXI · MANAGED BY ENERGY CAPITAL LLC
