"""hud_estate.py — ESTATE lane for the ECXI-AI HUD (census only, no actuation).

Lane 4 of the ECXI-AI UI wiring. It answers "what does this estate actually consist of,
right now, from this seat":

  * nodes  — the fleet registry of record: name, state, role, address, auth mode,
             key presence (never key material), first seen.
  * gates  — PRODSWITCH / loop state read from the gate files, fail-closed.
  * registries — how many register files exist on each plane and when the newest moved.
  * delivery   — the newest delivery floors (`/home/webb/<date>/<pid>`) with manifest md5.
  * seat       — what this host is, and which registry row claims its address.

Actuation is not in scope: `POST /api/estate/action` answers 403 `hitl_required`. Live
reachability is opt-in (`?probe=1`) and read-only: one TCP connect per registered address
on 22/80/443 with a short timeout — no scanning of unregistered neighbours, no auth attempt.

Routes:
  GET  /api/estate              census
  GET  /api/estate/nodes        node list (+ ?probe=1 for TCP reachability)
  GET  /api/estate/gates        gate state (PRODSWITCH, loop)
  GET  /api/estate/registries   register-plane counts + fleet registry identity
  POST /api/estate/action       403 hitl_required (always)
"""
from __future__ import annotations

import hashlib
import json
import os
import socket
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.estate.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

REGISTRY_CANDIDATES = (
    "/root/fleet-registry-20261227.json",
    "/root/fleet-registry.json",
    "/root/.hermes/registries/fleet-registry.json",
)
REGISTER_PLANES = (
    "/root/.hermes/registries",
    "/opt/ecxi/estate-sync/registries",
)
PRODSWITCH_CANDIDATES = (
    "/opt/ecxi/productization/PRODSWITCH.json",
    "/opt/data/PRODSWITCH.json",
)
LOOP_STATE_CANDIDATES = (
    "/opt/data/ECXI-ORTHOGONALS-PRODUCTIZE-20261224/LOOP-STATE.json",
)
DELIVERY_ROOT = "/home/webb"

PROBE_PORTS = (22, 80, 443)
PROBE_TIMEOUT = 1.2


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _first(paths) -> Optional[Path]:
    for p in paths:
        if Path(p).is_file():
            return Path(p)
    return None


def _md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()


def registry_path() -> Optional[Path]:
    env = os.environ.get("ECXI_FLEET_REGISTRY")
    cands = ((env,) if env else ()) + REGISTRY_CANDIDATES
    return _first(cands)


def local_ip() -> Optional[str]:
    """Address this seat uses for outbound traffic — no packets are sent (UDP connect)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("192.0.2.1", 9))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:  # noqa: BLE001
        return None


def nodes() -> List[Dict[str, Any]]:
    p = registry_path()
    if p is None:
        return []
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    raw = doc.get("assets") or doc.get("nodes") or []
    rows = raw if isinstance(raw, list) else list(raw.values())
    out = []
    for a in rows:
        acc = a.get("access") or {}
        key_path = acc.get("key_path")
        out.append({
            "name": a.get("name"),
            "state": a.get("state"),
            "role": a.get("role"),
            "ip": acc.get("ip"),
            "ssh_port": acc.get("ssh_port"),
            "user": acc.get("user"),
            "auth": acc.get("auth"),
            "key_present": bool(key_path and Path(key_path).exists()),
            "key_path": key_path,
            "first_seen": a.get("first_seen"),
        })
    return sorted(out, key=lambda r: str(r["name"]))


def gates() -> Dict[str, Any]:
    ps = _first(PRODSWITCH_CANDIDATES)
    state = "OFF"
    detail: Dict[str, Any] = {}
    if ps is not None:
        try:
            detail = json.loads(ps.read_text(encoding="utf-8"))
            state = str(detail.get("state", "OFF")).upper()
        except Exception:  # noqa: BLE001
            state = "OFF"
            detail = {"error": "unreadable — fail-closed"}
    ls = _first(LOOP_STATE_CANDIDATES)
    loop: Dict[str, Any] = {}
    if ls is not None:
        try:
            d = json.loads(ls.read_text(encoding="utf-8"))
            loop = {"lane": d.get("lane"), "status": d.get("status"),
                    "iteration": d.get("iteration"), "phase": d.get("phase"),
                    "ts": d.get("ts")}
        except Exception:  # noqa: BLE001
            loop = {"status": "unreadable"}
    return {
        "prodswitch": {"state": state, "is_on": state == "ON",
                       "source": str(ps) if ps else None,
                       "set_by": detail.get("set_by"), "set_at": detail.get("set_at"),
                       "plane": detail.get("plane")},
        "loop": loop,
        "productization_permitted": state == "ON",
        "law": "fail-closed: missing/unreadable state = OFF; ON is the only value that permits a productization iteration",
        "attribution": ATTR,
    }


def registries() -> Dict[str, Any]:
    planes = {}
    for plane in REGISTER_PLANES:
        d = Path(plane)
        if not d.is_dir():
            planes[plane] = {"exists": False, "files": 0}
            continue
        files = [p for p in d.rglob("*.json") if p.is_file()]
        newest = max(files, key=lambda p: p.stat().st_mtime, default=None)
        planes[plane] = {
            "exists": True, "files": len(files),
            "newest": newest.name if newest else None,
            "newest_age_s": round(time.time() - newest.stat().st_mtime) if newest else None,
        }
    fr = registry_path()
    return {
        "planes": planes,
        "fleet_registry": {
            "path": str(fr) if fr else None,
            "md5": _md5(fr) if fr else None,
            "bytes": fr.stat().st_size if fr else None,
            "assets": len(nodes()),
        },
        "attribution": ATTR,
    }


def delivery() -> Dict[str, Any]:
    root = Path(DELIVERY_ROOT)
    floors = []
    if root.is_dir():
        for day in sorted(root.iterdir(), reverse=True)[:3]:
            if not day.is_dir():
                continue
            for seat in sorted(day.iterdir(), reverse=True)[:3]:
                if not seat.is_dir():
                    continue
                man = seat / "MANIFEST.md5"
                tags = sorted(p.name for p in seat.glob(".TAG*"))
                rows = 0
                md5 = None
                if man.is_file():
                    md5 = _md5(man)
                    rows = sum(1 for ln in man.read_text(errors="replace").splitlines() if ln.strip())
                floors.append({"path": str(seat), "manifest_md5": md5,
                               "manifest_entries": rows, "tags": tags})
    return {"root": DELIVERY_ROOT, "floors": floors[:5], "attribution": ATTR}


def seat() -> Dict[str, Any]:
    ip = local_ip()
    host = socket.gethostname()
    claim = [n["name"] for n in nodes() if ip and n.get("ip") == ip]
    return {"hostname": host, "ip": ip,
            "registry_rows_claiming_this_ip": claim,
            "note": ("name drift is possible: the estate has used several codenames for "
                     "this address over time — the registry row above is the claim of record"),
            "attribution": ATTR}


def probe_nodes() -> List[Dict[str, Any]]:
    """Read-only TCP reachability for registered addresses only."""
    out = []
    seen = set()
    for n in nodes():
        ip = n.get("ip")
        if not ip or ip in seen:
            continue
        seen.add(ip)
        res: Dict[str, Any] = {"ip": ip, "name": n["name"], "ports": {}}
        for port in PROBE_PORTS:
            s = socket.socket()
            s.settimeout(PROBE_TIMEOUT)
            try:
                s.connect((ip, port))
                res["ports"][str(port)] = "open"
            except Exception:  # noqa: BLE001
                res["ports"][str(port)] = "closed"
            finally:
                s.close()
        res["verdict"] = "REACHABLE" if "open" in res["ports"].values() else "DARK"
        out.append(res)
    return out


def census() -> Dict[str, Any]:
    n = nodes()
    g = gates()
    r = registries()
    return {
        "schema": SCHEMA,
        "lane": "ESTATE",
        "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "seat": seat(),
        "counts": {
            "nodes": len(n),
            "nodes_reachable_key": sum(1 for x in n if "accessible" in str(x["state"])),
            "nodes_dark": sum(1 for x in n
                              if str(x["state"]).lower().startswith(("decommissioned",
                                                                     "terminated",
                                                                     "superseded",
                                                                     "estate-registered-unreachable"))),
            "register_files": sum(v.get("files", 0) for v in r["planes"].values()),
            "delivery_floors": len(delivery()["floors"]),
        },
        "gates": g,
        "nodes": n,
        "registries": r,
        "delivery": delivery(),
        "draft_only": True,
        "actuation": False,
        "note": "census only \u2014 no node actions; reachability is opt-in and read-only",
        "attribution": ATTR,
    }


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "ESTATE", "http": 403, "status": "hitl_required",
        "detail": ("node actions (deploy, restart, key install, sync) require an owner "
                   "order and a HITL lane; this surface is census-only"),
        "actuation": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/estate")
def api_estate():
    return census()


@router.get("/api/estate/nodes")
def api_estate_nodes(probe: int = 0):
    return {"schema": SCHEMA, "nodes": nodes(),
            "probe": probe_nodes() if probe else None,
            "draft_only": True, "attribution": ATTR}


@router.get("/api/estate/gates")
def api_estate_gates():
    g = gates()
    g["schema"] = SCHEMA
    g["draft_only"] = True
    return g


@router.get("/api/estate/registries")
def api_estate_registries():
    r = registries()
    r["schema"] = SCHEMA
    r["draft_only"] = True
    return r


@router.post("/api/estate/action")
def api_estate_action():
    return refused()


if __name__ == "__main__":
    print(json.dumps(census(), indent=1)[:1500])
