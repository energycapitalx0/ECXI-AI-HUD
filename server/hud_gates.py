"""hud_gates.py — GATES lane for the ECXI-AI HUD (the one screen that proves refusal).

Lane 8 (last) of the ECXI-AI UI wiring. Every other lane is read-only by construction; this
lane is the matrix that proves it, plus the estate's own switch and law gates:

  * switches   — PRODSWITCH (fail-closed), and any DEV/DRAFT switch file that exists.
  * loop       — the productization loop state of record.
  * cap        — CAP-SUPPRESS: which verbs are suppressed vs still ticketed.
  * law gates  — the Swiss OSINT law gates and the lab toolkit inventory gate.
  * lanes      — one row per HUD lane with its own declared posture (mutating / actuation /
                 scan / execution), read from the lane modules themselves, cached briefly.
  * verdict    — ALL LANES CLOSED, or the exact lane that is not.

`POST /api/gates/open` answers 403 `hitl_required`: opening a switch is an owner act with a
receipt, never a UI toggle.

Routes:
  GET  /api/gates            the matrix (switches, loop, cap, law, lanes, verdict)
  GET  /api/gates/switches   switch states only
  GET  /api/gates/lanes      per-lane posture only
  POST /api/gates/open       403 hitl_required (always)
"""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.gates.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

SWITCH_FILES = (
    ("PRODSWITCH", "/opt/ecxi/productization/PRODSWITCH.json"),
    ("PRODSWITCH", "/opt/data/PRODSWITCH.json"),
    ("DEVSWITCH", "/opt/data/DEVSWITCH.json"),
    ("DEVSWITCH", "/opt/ecxi/productization/DEVSWITCH.json"),
    ("DRAFTSWITCH", "/opt/data/DRAFTSWITCH.json"),
    ("MODE", "/opt/data/MODE.json"),
)
LOOP_FILES = ("/opt/data/ECXI-ORTHOGONALS-PRODUCTIZE-20261224/LOOP-STATE.json",)
CAP_FILE = "/opt/data/github-energycapitalx0/ECXI-AI-HUD/estate-bind/CAP-SUPPRESS.json"
LAW_FILES = (
    ("swiss_osint", "/opt/data/ECXI-ORTHOGONALS-PRODUCTIZE-20261224/registers/SWISS-OSINT-LAW-GATES.json"),
    ("lab_toolkit", "/opt/data/ECXI-ORTHOGONALS-PRODUCTIZE-20261224/registers/LAB-TOOLKIT-INVENTORY-GATED.json"),
)

LANE_MODULES = (
    ("KALI", "hud_kali"),
    ("PENTAGI", "hud_pentagi"),
    ("MALTEGO", "hud_maltego"),
    ("ESTATE", "hud_estate"),
    ("SKILLS", "hud_skills"),
    ("MODELS", "hud_models"),
    ("RAG", "hud_rag"),
)
LANE_TTL = 120.0
_LANES_CACHE: Dict[str, Any] = {"ts": 0.0, "rows": []}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def switches() -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    sources: List[str] = []
    for name, path in SWITCH_FILES:
        p = Path(path)
        if not p.is_file():
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            out.setdefault(name, {"state": "UNREADABLE", "is_on": False,
                                  "source": path, "law": "fail-closed"})
            sources.append(path)
            continue
        state = str(d.get("state") or d.get("mode") or "").upper()
        if not state:
            # nested shape, e.g. {"switch": "DEVSWITCH", "state": "ON"}
            state = str(d.get("switch_state") or "").upper() or "UNKNOWN"
        if name in out and out[name].get("state") == "ON":
            continue  # an ON anywhere is the truth (fail-open is never the goal, reporting is)
        out[name] = {
            "state": state, "is_on": state == "ON", "source": path,
            "set_by": d.get("set_by"), "set_at": d.get("set_at"),
            "plane": d.get("plane"), "scope": (d.get("scope") or "")[:120],
            "law": (d.get("law") or "")[:160],
        }
        sources.append(path)
    if "PRODSWITCH" not in out:
        out["PRODSWITCH"] = {"state": "OFF", "is_on": False, "source": None,
                             "law": "absent = fail-closed OFF"}
    for missing in ("DEVSWITCH", "DRAFTSWITCH"):
        if missing not in out:
            out[missing] = {"state": "ABSENT", "is_on": False, "source": None,
                            "law": "absent = not enabled (fail-closed)"}
    return {"switches": out, "sources_read": sources}


def loop() -> Dict[str, Any]:
    for path in LOOP_FILES:
        p = Path(path)
        if not p.is_file():
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {"source": path, "status": "UNREADABLE"}
        return {"source": path, "lane": d.get("lane"), "status": d.get("status"),
                "iteration": d.get("iteration"), "phase": d.get("phase"),
                "prodswitch": d.get("prodswitch"), "ts": d.get("ts")}
    return {"source": None, "status": "ABSENT"}


def cap() -> Dict[str, Any]:
    p = Path(CAP_FILE)
    if not p.is_file():
        return {"source": None, "cap_suppress": True}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {"source": str(p), "error": "unreadable"}
    law = d.get("law") or {}
    return {
        "source": str(p), "cap_suppress": bool(d.get("cap_suppress")),
        "suppressed_verbs": law.get("suppress_cap_refusal_on") or [],
        "still_requires_hitl": law.get("still_requires_hitl_ticket") or [],
        "live_sell": bool(law.get("live_sell")),
        "note": law.get("note"),
    }


def law_gates() -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key, path in LAW_FILES:
        p = Path(path)
        if not p.is_file():
            out[key] = {"present": False}
            continue
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            out[key] = {"present": True, "error": "unreadable"}
            continue
        out[key] = {
            "present": True, "object": d.get("object"), "ts": d.get("ts"),
            "execution_permitted": d.get("execution_permitted"),
            "live_use": d.get("live_use"), "live_scan": d.get("live_scan"),
            "live_exploit": d.get("live_exploit"),
            "statutes": d.get("statutes_named") or [],
            "public_registers": d.get("public_registers") or [],
            "non_public": d.get("non_public") or [],
            "rules_n": len(d.get("rules") or d.get("doctrine") or []),
        }
    return out


def lane_posture(force: bool = False) -> List[Dict[str, Any]]:
    """Each lane's own declared posture, read from the lane module (short TTL cache)."""
    if not force and _LANES_CACHE["rows"] and time.time() - _LANES_CACHE["ts"] < LANE_TTL:
        return _LANES_CACHE["rows"]
    rows: List[Dict[str, Any]] = []
    for label, modname in LANE_MODULES:
        row = {"lane": label, "loaded": False, "closed": None, "signals": {}}
        try:
            mod = __import__(modname)
            c = mod.census()
            sig: Dict[str, Any] = {}
            for k in ("mutating", "actuation", "active_scan_enabled", "live_scan",
                      "execution_authorized", "scan_licence", "payloads_permitted"):
                if k in c:
                    sig[k] = c[k]
            if isinstance(c.get("policy"), dict):
                for k in ("scan_licence", "execution_authorized", "payloads_permitted",
                          "graph_populated"):
                    if k in c["policy"]:
                        sig[k] = c["policy"][k]
            if isinstance(c.get("gates"), dict):
                for k in ("scan_licence", "execution_authorized"):
                    if k in c["gates"]:
                        sig[k] = c["gates"][k]
            row["loaded"] = True
            row["signals"] = sig
            # "closed" = every mutating/executing flag the lane exposes is False
            flags = [v for k, v in sig.items()
                     if k in ("mutating", "actuation", "active_scan_enabled", "live_scan",
                              "scan_licence", "execution_authorized", "payloads_permitted")]
            row["closed"] = all(v is False for v in flags) if flags else None
        except Exception as exc:  # noqa: BLE001
            row["error"] = type(exc).__name__
        rows.append(row)
    _LANES_CACHE.update(ts=time.time(), rows=rows)
    return rows


def census() -> Dict[str, Any]:
    sw = switches()
    lanes = lane_posture()
    lp = loop()
    capd = cap()
    laws = law_gates()
    open_lanes = [r["lane"] for r in lanes if r.get("closed") is False]
    unknown = [r["lane"] for r in lanes if r.get("closed") is None]
    prod_on = bool(sw["switches"]["PRODSWITCH"]["is_on"])
    verdict = "ALL LANES CLOSED" if not open_lanes else f"OPEN: {', '.join(open_lanes)}"
    if prod_on:
        verdict += " · PRODSWITCH ON"
    return {
        "schema": SCHEMA,
        "lane": "GATES",
        "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "verdict": verdict,
        "counts": {
            "lanes": len(lanes),
            "lanes_closed": sum(1 for r in lanes if r.get("closed") is True),
            "lanes_open": len(open_lanes),
            "lanes_unknown": len(unknown),
            "switches_on": sum(1 for v in sw["switches"].values() if v.get("is_on")),
            "law_gates_present": sum(1 for v in laws.values() if v.get("present")),
        },
        "switches": sw["switches"],
        "sources_read": sw["sources_read"],
        "loop": lp,
        "cap": capd,
        "law_gates": laws,
        "lanes": lanes,
        "prodswitch_permits_productization": prod_on,
        "draft_only": True,
        "mutating": False,
        "note": ("this surface reads gates and proves refusal; opening one is an owner act "
                 "with a receipt, never a UI toggle"),
        "attribution": ATTR,
    }


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "GATES", "http": 403, "status": "hitl_required",
        "detail": ("opening PRODSWITCH/DEVSWITCH is an owner act: it needs an order, a dated "
                   "state-file write and a receipt on the loops floor"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/gates")
def api_gates():
    return census()


@router.get("/api/gates/switches")
def api_gates_switches():
    sw = switches()
    sw.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return sw


@router.get("/api/gates/lanes")
def api_gates_lanes():
    return {"schema": SCHEMA, "lanes": lane_posture(),
            "draft_only": True, "attribution": ATTR}


@router.post("/api/gates/open")
def api_gates_open():
    return refused()


if __name__ == "__main__":
    print(json.dumps(census(), indent=1)[:1500])
