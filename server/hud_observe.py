"""hud_observe.py — OBSERVE lane for the ECXI-AI HUD (live signals, not inventories).

Lane 12 of the ECXI-AI UI wiring. OPS says *what* is installed and running; AUDIT says whether
the evidence agrees with itself; OBSERVE is the only lane that reports *change and liveness*:

  * heartbeat — gateway backend heartbeats from `state.db`, with age in seconds and a stale flag
                (a heartbeat older than 300 s is reported stale, not "up").
  * load      — 1/5/15 load, memory used %, and a second sample taken ~250 ms later so the lane
                can show a direction rather than a single number.
  * ports     — listeners from `ss -ltnp`, split into loopback vs public-bound, with the process
                name. Public listeners are the security-relevant ones and are listed as such.
  * containers— `docker stats --no-stream` cpu/memory per container.
  * events    — gateway_room_events, async_delegations and delivery_obligations counts by state.
                Zero rows is reported as zero, never as "healthy".

`POST /api/observe/sample` answers 403 `hitl_required`: taking a forensic capture is an order.

Routes:
  GET  /api/observe            census
  GET  /api/observe/heartbeat  backend heartbeats + ages
  GET  /api/observe/ports      listeners, loopback vs public
  GET  /api/observe/events     state counts
  POST /api/observe/sample     403 hitl_required (always)
"""
from __future__ import annotations

import shutil
import sqlite3
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.observe.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

STATE_DB = "/root/.hermes/state.db"
STALE_AFTER_S = 300
EVENT_TABLES = ("hosted_room_events", "async_delegations", "delivery_obligations",
                "gateway_routing", "conversation_generations")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _q(sql: str, args: tuple = ()) -> Optional[List[tuple]]:
    p = Path(STATE_DB)
    if not p.is_file():
        return None
    try:
        con = sqlite3.connect(f"file:{STATE_DB}?mode=ro", uri=True, timeout=4)
        try:
            return con.execute(sql, args).fetchall()
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        return None


def heartbeat() -> Dict[str, Any]:
    rows = _q("select backend_id, pid, started_at, last_heartbeat, profile, host "
              "from gateway_heartbeats order by last_heartbeat desc")
    if rows is None:
        return {"available": False, "backends": [], "note": "state.db unavailable"}
    now = time.time()
    out = []
    for backend_id, pid, started, last, profile, host in rows:
        try:
            age = round(now - float(last), 1)
        except Exception:  # noqa: BLE001
            age = None
        out.append({"backend_id": backend_id, "pid": pid, "profile": profile, "host": host,
                    "age_s": age, "stale": (age is None or age > STALE_AFTER_S),
                    "started_at": started, "last_heartbeat": last})
    live = [b for b in out if not b["stale"]]
    return {"available": True, "backends": out, "count": len(out), "live": len(live),
            "stale_after_s": STALE_AFTER_S,
            "newest_age_s": out[0]["age_s"] if out else None}


def _mem() -> Dict[str, Any]:
    try:
        info = {}
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, _, v = line.partition(":")
            info[k.strip()] = int(v.strip().split()[0])
        total, avail = info.get("MemTotal", 0), info.get("MemAvailable", 0)
        return {"total_mb": round(total / 1024), "available_mb": round(avail / 1024),
                "used_pct": round(100 * (total - avail) / total, 1) if total else None}
    except Exception:  # noqa: BLE001
        return {"used_pct": None}


def load() -> Dict[str, Any]:
    def sample() -> Optional[List[float]]:
        try:
            return [float(x) for x in Path("/proc/loadavg").read_text().split()[:3]]
        except Exception:  # noqa: BLE001
            return None

    first = sample()
    time.sleep(0.25)
    second = sample()
    delta = None
    if first and second:
        delta = round(second[0] - first[0], 3)
    return {"load_1_5_15": second or first, "delta_1m": delta,
            "direction": ("rising" if (delta or 0) > 0.05
                          else "falling" if (delta or 0) < -0.05 else "steady"),
            "memory": _mem()}


_PORT_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}
_CONTAINER_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}
LIVE_TTL = 15.0


def ports() -> Dict[str, Any]:
    if _PORT_CACHE["data"] and time.time() - _PORT_CACHE["ts"] < LIVE_TTL:
        return _PORT_CACHE["data"]
    if shutil.which("ss") is None:
        return {"available": False, "listeners": [], "note": "ss unavailable"}
    try:
        r = subprocess.run(["ss", "-ltnp"], capture_output=True, text=True, timeout=8, check=False)
    except Exception:  # noqa: BLE001
        return {"available": False, "listeners": [], "note": "ss failed"}
    out = []
    for line in r.stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 4:
            continue
        local = parts[3]
        addr, _, port = local.rpartition(":")
        proc = ""
        if "users:" in line:
            proc = line.split("users:", 1)[1].split("(")[-1].split(",")[0].strip('"')
        # three scopes, because "not loopback" is not "internet-reachable":
        # a docker-bridge address (172.17.0.1) is reachable from containers only, and calling
        # it public would overstate the exposure while hiding the real one (0.0.0.0/::).
        a = addr.strip("[]")
        if a.startswith("127.") or a in ("::1", "localhost"):
            scope = "loopback"
        elif a in ("0.0.0.0", "::") or a == "*":
            scope = "public"
        elif a.startswith(("172.", "10.", "192.168.", "fe80", "fd")):
            scope = "bridge"
        else:
            scope = "interface"
        out.append({"port": port, "addr": addr, "scope": scope,
                    "loopback": scope == "loopback",
                    "public": scope == "public", "process": proc or None})
    out.sort(key=lambda x: (not x["public"], int(x["port"]) if x["port"].isdigit() else 0))
    public = [x for x in out if x["public"]]
    data = {"available": True, "listeners": out, "count": len(out),
            "public_count": len(public),
            "public": [{"port": x["port"], "addr": x["addr"], "process": x["process"]}
                       for x in public]}
    _PORT_CACHE.update(ts=time.time(), data=data)
    return data


def containers() -> Dict[str, Any]:
    if _CONTAINER_CACHE["data"] and time.time() - _CONTAINER_CACHE["ts"] < LIVE_TTL:
        return _CONTAINER_CACHE["data"]
    if shutil.which("docker") is None:
        return {"available": False, "rows": [], "note": "docker unavailable"}
    fmt = "{{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}"
    try:
        r = subprocess.run(["docker", "stats", "--no-stream", "--format", fmt],
                           capture_output=True, text=True, timeout=20, check=False)
    except Exception:  # noqa: BLE001
        return {"available": False, "rows": [], "note": "docker stats failed"}
    rows = []
    for line in r.stdout.splitlines():
        p = line.split("\t")
        if len(p) >= 3:
            rows.append({"name": p[0], "cpu": p[1], "mem": p[2]})
    data = {"available": True, "rows": rows}
    _CONTAINER_CACHE.update(ts=time.time(), data=data)
    return data


def events() -> Dict[str, Any]:
    out: Dict[str, Any] = {"tables": {}, "available": True}
    for t in EVENT_TABLES:
        rows = _q(f"select count(*) from {t}")
        if rows is None:
            out["tables"][t] = None
            out["available"] = False
        else:
            out["tables"][t] = rows[0][0]
    rows = _q("select state, count(*) from async_delegations group by state")
    out["delegations_by_state"] = dict(rows or [])
    rows = _q("select state, count(*) from delivery_obligations group by state")
    out["deliveries_by_state"] = dict(rows or [])
    out["note"] = ("zeros are reported as zeros: an empty event table means this seat took no "
                   "such traffic, not that the system is healthy")
    return out


def census() -> Dict[str, Any]:
    hb = heartbeat()
    ld = load()
    pt = ports()
    ct = containers()
    ev = events()
    warnings = []
    if hb.get("available") and hb.get("live", 0) == 0:
        warnings.append("no live gateway heartbeat")
    if any(b.get("stale") for b in hb.get("backends") or []):
        warnings.append(f"{sum(1 for b in hb['backends'] if b['stale'])} stale heartbeat(s)")
    if (ld.get("memory") or {}).get("used_pct", 0) >= 90:
        warnings.append("memory above 90%")
    if pt.get("public_count", 0) > 0:
        warnings.append(f"{pt['public_count']} public listener(s) on this seat")
    return {
        "schema": SCHEMA,
        "lane": "OBSERVE",
        "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "counts": {
            "backends": hb.get("count", 0),
            "backends_live": hb.get("live", 0),
            "newest_heartbeat_age_s": hb.get("newest_age_s"),
            "listeners": pt.get("count", 0),
            "public_listeners": pt.get("public_count", 0),
            "containers": len(ct.get("rows") or []),
            "events_rows": sum(v for v in (ev.get("tables") or {}).values() if isinstance(v, int)),
            "warnings": len(warnings),
        },
        "warnings": warnings,
        "heartbeat": hb, "load": ld, "ports": pt, "containers": ct, "events": ev,
        "draft_only": True,
        "mutating": False,
        "note": ("live signals only: heartbeat ages, load direction, listeners, container cpu/mem. "
                 "Nothing here is a stored claim — every value is read at request time"),
        "attribution": ATTR,
    }


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "OBSERVE", "http": 403, "status": "hitl_required",
        "detail": ("taking a forensic capture (pcap, heap dump, process snapshot) needs an "
                   "owner order and a lawful basis; this surface only reads live counters"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/observe")
def api_observe():
    return census()


@router.get("/api/observe/heartbeat")
def api_observe_heartbeat():
    d = heartbeat()
    d.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return d


@router.get("/api/observe/ports")
def api_observe_ports():
    d = ports()
    d.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return d


@router.get("/api/observe/events")
def api_observe_events():
    d = events()
    d.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return d


@router.post("/api/observe/sample")
def api_observe_sample():
    return refused()


if __name__ == "__main__":
    print(__import__("json").dumps(census(), indent=1)[:1500])
