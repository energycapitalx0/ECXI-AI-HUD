"""hud_ops.py — OPS lane for the ECXI-AI HUD (host, services, containers, cron, floors).

Lane 9 of the ECXI-AI UI wiring. Operations read-outs that are cheap, bounded and read-only:

  * host      — uptime, load, memory, disks (/ and /opt/data).
  * services  — running systemd units filtered to the estate's prefixes, plus failed units.
  * containers — `docker ps` names/status/images.
  * cron      — the Hermes scheduler's jobs: id, name, schedule, next/last run, last status.
                Prompts are NEVER emitted (they carry instructions, not telemetry).
  * floors    — the newest delivery floors and whether each carries a manifest + tag.

Every probe is bounded (8 s) and reports `unavailable` rather than inventing a value when a
tool is missing on the seat. `POST /api/ops/action` answers 403 `hitl_required`: restart,
deploy and key-install are owner orders with receipts, not buttons.

Routes:
  GET  /api/ops              census
  GET  /api/ops/host         host vitals
  GET  /api/ops/services     systemd rows (+ failed)
  GET  /api/ops/containers   docker rows
  GET  /api/ops/cron         scheduler jobs (no prompts)
  POST /api/ops/action       403 hitl_required (always)
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.ops.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

UNIT_PREFIX = re.compile(r"^(ecxi|hermes|lab-|docker|caddy|ssh|cron|postgres|traefik)", re.I)
CRON_JOBS = (
    "/root/.hermes/cron/jobs.json",
)
DISKS = ("/", "/opt/data", "/home")
FLOOR_ROOTS = ("/home/webb",)
CMD_TIMEOUT = 8


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _run(cmd: List[str]) -> Optional[str]:
    if shutil.which(cmd[0]) is None:
        return None
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=CMD_TIMEOUT, check=False)
        out = r.stdout if r.returncode == 0 else (r.stdout or r.stderr)
        return out.strip() if out else out
    except Exception:  # noqa: BLE001
        return None


def _mem() -> Dict[str, Any]:
    try:
        info = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, _, v = line.partition(":")
            info[k.strip()] = int(v.strip().split()[0])
        total = info.get("MemTotal", 0)
        avail = info.get("MemAvailable", info.get("MemFree", 0))
        return {"total_mb": round(total / 1024), "available_mb": round(avail / 1024),
                "used_pct": round(100 * (total - avail) / total, 1) if total else None}
    except Exception:  # noqa: BLE001
        return {"total_mb": None, "available_mb": None, "used_pct": None}


def host() -> Dict[str, Any]:
    load = None
    try:
        load = [float(x) for x in Path("/proc/loadavg").read_text().split()[:3]]
    except Exception:  # noqa: BLE001
        pass
    uptime_s = None
    try:
        uptime_s = round(float(Path("/proc/uptime").read_text().split()[0]))
    except Exception:  # noqa: BLE001
        pass
    disks = []
    for path in DISKS:
        try:
            u = shutil.disk_usage(path)
            disks.append({"path": path, "total_gb": round(u.total / 1e9, 1),
                          "free_gb": round(u.free / 1e9, 1),
                          "used_pct": round(100 * u.used / u.total)})
        except Exception:  # noqa: BLE001
            disks.append({"path": path, "total_gb": None, "free_gb": None, "used_pct": None})
    return {
        "hostname": _run(["hostname"]) or None,
        "load_1_5_15": load,
        "uptime_s": uptime_s,
        "uptime_h": round(uptime_s / 3600, 1) if uptime_s else None,
        "memory": _mem(),
        "disks": disks,
        "warn_disks": [d["path"] for d in disks if (d["used_pct"] or 0) >= 90],
    }


def services() -> Dict[str, Any]:
    out = _run(["systemctl", "list-units", "--type=service", "--state=running",
                "--no-legend", "--no-pager"])
    if out is None:
        return {"available": False, "rows": [], "failed": [], "note": "systemctl unavailable"}
    rows = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 4:
            continue
        unit = parts[0]
        if not UNIT_PREFIX.search(unit):
            continue
        rows.append({"unit": unit, "load": parts[1], "active": parts[2], "sub": parts[3],
                     "description": " ".join(parts[4:])[:90]})
    failed = []
    fout = _run(["systemctl", "list-units", "--state=failed", "--no-legend", "--no-pager"])
    if fout:
        for line in fout.splitlines():
            parts = line.split()
            if parts and not parts[0].endswith(".service"):
                continue
            if parts:
                failed.append({"unit": parts[0], "description": " ".join(parts[4:])[:80]})
    return {"available": True, "rows": sorted(rows, key=lambda r: r["unit"]),
            "failed": failed, "running_total": len(out.splitlines())}


def containers() -> Dict[str, Any]:
    fmt = "{{.Names}}\t{{.Status}}\t{{.Image}}"
    out = _run(["docker", "ps", "--format", fmt])
    if out is None:
        return {"available": False, "rows": [], "note": "docker unavailable"}
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2:
            rows.append({"name": parts[0], "status": parts[1],
                         "image": parts[2] if len(parts) > 2 else None})
    return {"available": True, "rows": rows}


def cron() -> Dict[str, Any]:
    path = next((p for p in CRON_JOBS if Path(p).is_file()), None)
    if path is None:
        return {"available": False, "jobs": [], "note": "no scheduler jobs file on this seat"}
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "jobs": [], "note": f"unreadable: {type(exc).__name__}"}
    raw = d.get("jobs") if isinstance(d, dict) else d
    jobs = raw if isinstance(raw, list) else list((raw or {}).values())
    rows = []
    for j in jobs:
        rep = j.get("repeat")
        if isinstance(rep, dict):
            rep = f"{rep.get('completed', 0)}/{rep.get('times', '∞')}"
        rows.append({
            "id": j.get("id"), "name": j.get("name"),
            "schedule": j.get("schedule_display") or j.get("schedule"),
            "state": j.get("state"), "enabled": j.get("enabled"),
            "next_run_at": j.get("next_run_at"), "last_run_at": j.get("last_run_at"),
            "last_status": j.get("last_status"), "repeat": rep,
            "deliver": j.get("deliver"),
        })
    return {"available": True, "source": path, "updated_at": d.get("updated_at"),
            "jobs": rows, "note": "prompts intentionally omitted from this surface"}


def floors() -> List[Dict[str, Any]]:
    out = []
    for root in FLOOR_ROOTS:
        base = Path(root)
        if not base.is_dir():
            continue
        for day in sorted((p for p in base.iterdir() if p.is_dir()), reverse=True)[:2]:
            for seat in sorted((p for p in day.iterdir() if p.is_dir()), reverse=True)[:2]:
                man = seat / "MANIFEST.md5"
                tags = sorted(p.name for p in seat.glob(".TAG*"))
                out.append({
                    "path": str(seat),
                    "manifest": man.is_file(),
                    "entries": (sum(1 for ln in man.read_text(errors="replace").splitlines()
                                    if ln.strip()) if man.is_file() else 0),
                    "tags": tags,
                    "age_h": round((time.time() - seat.stat().st_mtime) / 3600, 1),
                })
    return out


def census() -> Dict[str, Any]:
    h = host()
    sv = services()
    ct = containers()
    cr = cron()
    fl = floors()
    return {
        "schema": SCHEMA,
        "lane": "OPS",
        "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "counts": {
            "services_running": len(sv.get("rows") or []),
            "services_failed": len(sv.get("failed") or []),
            "containers": len(ct.get("rows") or []),
            "cron_jobs": len(cr.get("jobs") or []),
            "cron_failing": sum(1 for j in (cr.get("jobs") or [])
                                if str(j.get("last_status") or "").lower() not in ("ok", "none", "")),
            "floors": len(fl),
            "disks_warn": len(h.get("warn_disks") or []),
        },
        "host": h, "services": sv, "containers": ct, "cron": cr, "floors": fl,
        "draft_only": True,
        "mutating": False,
        "note": ("read-only operations view: restart/deploy/key-install are owner orders "
                 "with receipts, never a UI action"),
        "attribution": ATTR,
    }


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "OPS", "http": 403, "status": "hitl_required",
        "detail": ("restarting a unit/container or deploying to a node needs an owner order "
                   "and a receipt; this surface observes only"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/ops")
def api_ops():
    return census()


@router.get("/api/ops/host")
def api_ops_host():
    h = host()
    h.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return h


@router.get("/api/ops/services")
def api_ops_services():
    s = services()
    s.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return s


@router.get("/api/ops/containers")
def api_ops_containers():
    c = containers()
    c.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return c


@router.get("/api/ops/cron")
def api_ops_cron():
    c = cron()
    c.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return c


@router.post("/api/ops/action")
def api_ops_action():
    return refused()


if __name__ == "__main__":
    print(json.dumps(census(), indent=1)[:1500])
