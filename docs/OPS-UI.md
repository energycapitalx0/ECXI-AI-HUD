# OPS lane — ECXI-AI UI wiring, lane 9 (2026-12-28)

Operations read-outs for the seat the HUD runs on: host vitals, running services, containers,
the scheduler's jobs and the newest delivery floors. Read-only, like the other eight lanes.

## Files

| path | role |
|---|---|
| `server/hud_ops.py` | host / services / containers / cron / floors probes + router |
| `server/hud/ops.html` | host, disks, floors, cron, services table, containers table |
| `server/serve_ui_lanes.py` + `server/server.py` | ninth lane mounted (guarded) |
| `tests/test_ops_ui.py` | 10-check acceptance suite |

## Endpoints

```
GET  /api/ops              census
GET  /api/ops/host         uptime, load, memory, disks
GET  /api/ops/services     estate-prefixed running units (+ failed units)
GET  /api/ops/containers   docker ps rows
GET  /api/ops/cron         scheduler jobs — prompts omitted by design
POST /api/ops/action       403 hitl_required
```

## What it reports on this seat (2026-12-28)

```
host        a825025357.local · up 14.7 h · load 0.68 / 0.73 / 0.89 · mem 89 % of 957 MB
disks       / 79 % (3.4 GB free) · /opt/data 79 % · /home 79 %   (no ≥90 % warnings)
services    10 running, 0 failed:
            cron · docker · ecxi-labchain · ecxiosx-colo-agent · ecxirpcx · ecxirpcx-write
            lab-caddy · lab-iron-proxy · (2 more estate-prefixed)
containers  hermes-dualuse-lilsisc (Up 15 h) · traefik (Up 15 h)
cron        1 job — bigbro-skills-sync-watch · every 20m · last ok · repeat 3/12
floors      /home/webb/20261228/84428 · 193 entries · .TAG-ESTATE-SYNC-20261228
```

The cron row is the BIGBRO skills-sync watcher from earlier in this session: **3 of 12 runs
done, last status ok** — and it stays silent because the ssh lane is still key-denied, which is
exactly what its prompt asked for (`[SILENT]` while nothing changes).

## Laws encoded

- **Prompts never leave the scheduler.** The cron payload exposes id/name/schedule/state/
  next/last run/status/repeat/deliver — never `prompt`, `script` or `enabled_toolsets`. The
  suite asserts the key is absent.
- **Missing tool = `available: false`, not an empty success.** `systemctl`/`docker` absence is
  reported honestly (mocked in the suite); it never renders a green zero.
- **Bounded probes.** Every subprocess has an 8 s timeout and is read-only (`list-units`,
  `docker ps`, `hostname`). No restart, no exec, no writes.
- **Filters are real.** Only units matching the estate prefixes
  (`ecxi|hermes|lab-|docker|caddy|ssh|cron|postgres|traefik`) are listed, and only
  `active`/`running` — asserted per row.
- **Action refusal never echoes the request** (nonce-tested).

## Run

```bash
cd server && python3 serve_ui_lanes.py --port 8751
# http://127.0.0.1:8751/hud/ops.html      host, disks, cron, services, containers
# http://127.0.0.1:8751/hud/index.html    HUD panels 11-19
python3 ../tests/test_ops_ui.py            # 10/10
```

POWERED BY ECXI · MANAGED BY ENERGY CAPITAL LLC
