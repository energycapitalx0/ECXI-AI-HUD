"""hud_incidents.py — INCIDENTS lane for the ECXI-AI HUD (lane 17).

A security event that only lives in a receipt is a security event nobody sees. This lane reads
`INCIDENT-*.json` registers from the estate incident dirs and answers, per incident, the four
questions that decide what to do next:

  * what happened, in one measured sentence (not a narrative);
  * what was and was NOT done about it (an incident where "actions_taken" is empty is not triaged);
  * whether a standing automation is still pointed at the affected channel (the `watchers` list);
  * what a human must do, and whether that has happened yet (`required_next`, `state`).

State is `OPEN-HUMAN` until a register says otherwise. The lane never closes an incident — only a
human does, by writing the closure into the register. That asymmetry is deliberate: an agent that
can close its own incidents can hide them.

Routes:
  GET  /api/incidents             census (+ per-incident summary)
  GET  /api/incidents/<id>        one incident in full
  POST /api/incidents/<id>/close  403 hitl_required
"""
from __future__ import annotations

import glob
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.incidents.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

PATTERNS = (
    os.environ.get("ECXI_INCIDENT_GLOB", ""),
    "/opt/data/ECXI-INCIDENT-*/INCIDENT-*.json",
    "/opt/data/ECXI-INCIDENT-*/*.json",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def registers() -> List[Path]:
    out: List[Path] = []
    seen = set()
    for pat in PATTERNS:
        if not pat:
            continue
        for p in sorted(glob.glob(pat)):
            q = Path(p)
            if q.is_file() and q.name.upper().startswith("INCIDENT") and q not in seen:
                seen.add(q)
                out.append(q)
    return out


def _load(p: Path) -> Optional[dict]:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    return d if isinstance(d, dict) else None


def _sev(d: dict) -> str:
    ev = d.get("evidence") or {}
    acts = d.get("actions_taken") or []
    if d.get("state", "").upper().startswith("CLOSED"):
        return "closed"
    if not acts:
        return "high"          # untriaged is the most dangerous state, not the least
    asks = ev.get("payload_asks") or []
    if any("oauth" in str(a).lower() or "token" in str(a).lower() for a in asks):
        return "high"
    return "medium"


def summary(p: Path, d: dict) -> Dict[str, Any]:
    ev = d.get("evidence") or {}
    return {
        "id": d.get("incident_id") or p.stem,
        "state": d.get("state", "OPEN-HUMAN"),
        "severity": _sev(d),
        "ts": d.get("ts"),
        "subject": d.get("subject"),
        "seat": d.get("seat"),
        "summary": d.get("summary"),
        "actions_taken": d.get("actions_taken") or [],
        "required_next": d.get("required_next") or [],
        "payload_sha256_16": str(ev.get("payload_sha256") or "")[:16],
        "payload_bytes": ev.get("payload_bytes"),
        "register": str(p),
        "assessment": d.get("assessment") or {},
    }


def incidents() -> Dict[str, Any]:
    rows = []
    for p in registers():
        d = _load(p)
        if d is None:
            continue
        rows.append(summary(p, d))
    open_human = [r for r in rows if not str(r["state"]).upper().startswith("CLOSED")]
    return {
        "schema": SCHEMA, "lane": "INCIDENTS", "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "counts": {
            "total": len(rows),
            "open": len(open_human),
            "high": sum(1 for r in rows if r["severity"] == "high"),
            "closed": sum(1 for r in rows if r["severity"] == "closed"),
            "untriaged": sum(1 for r in rows if not r["actions_taken"]),
        },
        "incidents": rows,
        "searched": [x for x in PATTERNS if x],
        "draft_only": True, "mutating": False,
        "note": ("incidents are read from registers; this lane never closes one — only a human "
                 "writes a closure into the register"),
        "attribution": ATTR,
    }


def incident(incident_id: str) -> Optional[Dict[str, Any]]:
    for p in registers():
        d = _load(p)
        if d and (d.get("incident_id") == incident_id or p.stem == incident_id):
            row = summary(p, d)
            row.update({"schema": SCHEMA, "raw": d})
            return row
    return None


def refused(incident_id: str) -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "INCIDENTS", "http": 403, "status": "hitl_required",
        "incident": incident_id,
        "detail": ("closing an incident is a human act written into its register "
                   "(INCIDENT-*.json: state=CLOSED + closed_by + closed_at); an agent that can "
                   "close its own incidents can hide them"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


#: the roll-up calls `census()` on every lane; this lane's census is its incident list.
census = incidents

router = APIRouter()


@router.get("/api/incidents")
def api_incidents():
    return incidents()


@router.get("/api/incidents/{incident_id}")
def api_incident(incident_id: str):
    d = incident(incident_id)
    if d is None:
        return JSONResponse(status_code=404, content={"error": "unknown incident",
                                                      "id": incident_id,
                                                      "attribution": ATTR})
    return d


@router.post("/api/incidents/{incident_id}/close")
def api_incident_close(incident_id: str):
    return refused(incident_id)


if __name__ == "__main__":
    print(json.dumps(incidents(), indent=1)[:1500])
