"""hud_alerts.py — ALERTS lane for the ECXI-AI HUD (rules over live signals).

Lane 13 of the ECXI-AI UI wiring. OBSERVE reports raw signals; ALERTS decides whether any of
them is *wrong*, and for how long.

  * rules   — `alerts.rules.json` carries the metadata (id, title, severity, source lane,
              owner_action). The CONDITIONS are code in this module, one function per rule id.
  * evaluate— each rule runs against the live census of its source lane; a rule whose source
              cannot be read reports `UNKNOWN` (never `OK`), because a blind check is not a pass.
  * since   — first-seen timestamps are kept in memory for this process only. There is no alert
              store on this seat, and the lane says so rather than implying history it lacks.
  * ack     — `POST /api/alerts/ack` answers 403 `hitl_required`: acknowledgement needs a named
              person and a persisted row, neither of which exists here yet.

Routes:
  GET  /api/alerts             census (alerts, counts by severity/state, rules, coverage)
  GET  /api/alerts/rules       the rule set with its live state
  POST /api/alerts/ack         403 hitl_required (always)
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.alerts.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"
RULES_FILE = Path(__file__).with_name("alerts.rules.json")

SEVERITIES = ("critical", "high", "medium", "low")
_FIRST_SEEN: Dict[str, float] = {}
_LAST: Dict[str, Any] = {"ts": 0.0, "census": None}
CACHE_TTL = 30.0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_rules() -> List[Dict[str, Any]]:
    try:
        d = json.loads(RULES_FILE.read_text(encoding="utf-8"))
        return [r for r in d.get("rules") or [] if r.get("id")]
    except Exception:  # noqa: BLE001
        return []


def _census(modname: str) -> Optional[Dict[str, Any]]:
    try:
        mod = __import__(modname)
        return mod.census()
    except Exception:  # noqa: BLE001
        return None


# --- conditions: one function per rule id, each returning (firing, evidence) -----------------

def _c_switch_on(_):
    c = _census("hud_gates")
    if not c:
        return None, "GATES unreadable"
    on = (c.get("switches") or {}).get("PRODSWITCH", {}).get("is_on")
    return bool(on), f"PRODSWITCH={'ON' if on else 'OFF'}"


def _c_lane_open(_):
    c = _census("hud_gates")
    if not c:
        return None, "GATES unreadable"
    open_lanes = [r["lane"] for r in c.get("lanes") or [] if r.get("closed") is False]
    return bool(open_lanes), ("open: " + ", ".join(open_lanes)) if open_lanes else "all lanes closed"


def _c_unit_failed(_):
    c = _census("hud_ops")
    if not c:
        return None, "OPS unreadable"
    failed = (c.get("services") or {}).get("failed") or []
    return bool(failed), (", ".join(f["unit"] for f in failed[:4]) if failed else "0 failed units")


def _c_no_heartbeat(_):
    c = _census("hud_observe")
    if not c:
        return None, "OBSERVE unreadable"
    hb = c.get("heartbeat") or {}
    if not hb.get("available"):
        return None, "heartbeat source unavailable"
    return (hb.get("live", 0) == 0), f"{hb.get('live', 0)} live of {hb.get('count', 0)}"


def _c_agent_public(_):
    c = _census("hud_observe")
    if not c:
        return None, "OBSERVE unreadable"
    pub = (c.get("ports") or {}).get("public") or []
    hits = [p for p in pub if p.get("process") in ("hermes", "hermes-gateway", "python3")
            or p.get("port") in ("3978", "8080")]
    if not hits:
        return False, "no agent/broker port on a public bind"
    return True, ", ".join(f"{p.get('port')}/{p.get('addr')} {p.get('process')}" for p in hits[:4])


def _c_audit_findings(_):
    c = _census("hud_audit")
    if not c:
        return None, "AUDIT unreadable"
    f = c.get("findings") or []
    return bool(f), "; ".join(x[:70] for x in f[:3]) or "no findings"


def _c_ledger_sha(_):
    c = _census("hud_approvals")
    if not c:
        return None, "APPROVALS unreadable"
    led = (c.get("counts") or {}).get("ledger_missing_sha16")
    return bool(led), f"{led} row(s) missing sha16"


def _c_heartbeat_stale(_):
    c = _census("hud_observe")
    if not c:
        return None, "OBSERVE unreadable"
    hb = c.get("heartbeat") or {}
    stale = [b for b in hb.get("backends") or [] if b.get("stale")]
    return bool(stale), f"{len(stale)} stale of {hb.get('count', 0)}"


def _c_skills_drift(_):
    c = _census("hud_skills")
    if not c:
        return None, "SKILLS unreadable"
    d = c.get("drift") or {}
    if "clean" not in d:
        return None, "drift not reported"
    return (d.get("clean") is not True), json.dumps(d.get("counts") or {})


def _c_cron_failing(_):
    c = _census("hud_ops")
    if not c:
        return None, "OPS unreadable"
    n = (c.get("counts") or {}).get("cron_failing", 0)
    return bool(n), f"{n} job(s) not ok"


def _c_disk_high(_):
    c = _census("hud_ops")
    if not c:
        return None, "OPS unreadable"
    disks = [d for d in (c.get("host") or {}).get("disks") or [] if (d.get("used_pct") or 0) >= 90]
    return bool(disks), (", ".join(f"{d['path']} {d['used_pct']}%" for d in disks)
                         or "all filesystems < 90%")


def _c_mem_high(_):
    c = _census("hud_observe")
    if not c:
        return None, "OBSERVE unreadable"
    pct = ((c.get("load") or {}).get("memory") or {}).get("used_pct")
    if pct is None:
        return None, "memory unreadable"
    return pct >= 90, f"memory {pct}%"


CONDITIONS: Dict[str, Callable[[Dict[str, Any]], tuple]] = {
    "SWITCH-ON": _c_switch_on,
    "LANE-OPEN": _c_lane_open,
    "UNIT-FAILED": _c_unit_failed,
    "NO-HEARTBEAT": _c_no_heartbeat,
    "AGENT-PUBLIC": _c_agent_public,
    "AUDIT-FINDINGS": _c_audit_findings,
    "LEDGER-SHA": _c_ledger_sha,
    "HEARTBEAT-STALE": _c_heartbeat_stale,
    "SKILLS-DRIFT": _c_skills_drift,
    "CRON-FAILING": _c_cron_failing,
    "DISK-HIGH": _c_disk_high,
    "MEM-HIGH": _c_mem_high,
}


def _since(rid: str) -> Dict[str, Any]:
    now = time.time()
    first = _FIRST_SEEN.setdefault(rid, now)
    iso = datetime.fromtimestamp(first, timezone.utc).isoformat(timespec="seconds")
    return {"since": iso, "first_seen": iso, "age_s": round(now - first, 1)}


def evaluate() -> List[Dict[str, Any]]:
    out = []
    for rule in load_rules():
        rid = rule["id"]
        fn = CONDITIONS.get(rid)
        state, evidence = "UNKNOWN", "no condition implemented"
        if fn is not None:
            try:
                fired, evidence = fn(rule)
                state = "UNKNOWN" if fired is None else ("FIRING" if fired else "OK")
            except Exception as exc:  # noqa: BLE001
                state, evidence = "UNKNOWN", f"{type(exc).__name__}"
        row = {"id": rid, "title": rule.get("title"), "severity": rule.get("severity"),
               "source": rule.get("source"), "owner_action": rule.get("owner_action"),
               "state": state, "evidence": evidence}
        if state == "FIRING":
            row.update(_since(rid))
        else:
            _FIRST_SEEN.pop(rid, None)
        out.append(row)
    order = {s: i for i, s in enumerate(SEVERITIES)}
    out.sort(key=lambda r: (r["state"] != "FIRING", order.get(r["severity"], 9), r["id"]))
    return out


def census() -> Dict[str, Any]:
    if _LAST["census"] and time.time() - _LAST["ts"] < CACHE_TTL:
        return _LAST["census"]
    alerts = evaluate()
    firing = [a for a in alerts if a["state"] == "FIRING"]
    by_sev = {s: sum(1 for a in firing if a["severity"] == s) for s in SEVERITIES}
    unknown = [a["id"] for a in alerts if a["state"] == "UNKNOWN"]
    out = {
        "schema": SCHEMA,
        "lane": "ALERTS",
        "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "counts": {
            "rules": len(alerts),
            "firing": len(firing),
            "ok": sum(1 for a in alerts if a["state"] == "OK"),
            "unknown": len(unknown),
            "critical": by_sev["critical"], "high": by_sev["high"],
            "medium": by_sev["medium"], "low": by_sev["low"],
        },
        "severity_counts": by_sev,
        "highest": (by_sev["critical"] and "critical") or (by_sev["high"] and "high")
                   or (by_sev["medium"] and "medium") or (by_sev["low"] and "low") or "none",
        "alerts": alerts,
        "firing": firing,
        "unknown": unknown,
        "store": {
            "persisted": False,
            "note": ("no alert store on this seat: rules are evaluated at request time and "
                     "first-seen is kept in this process only, so `since` resets on restart"),
            "acknowledgement": "requires a named operator and a persisted row — see POST /ack",
        },
        "draft_only": True,
        "mutating": False,
        "note": ("rules over live lane censuses; an unreadable source yields UNKNOWN, never OK"),
        "attribution": ATTR,
    }
    _LAST.update(ts=time.time(), census=out)
    return out


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "ALERTS", "http": 403, "status": "hitl_required",
        "detail": ("acknowledging an alert needs a named operator, a persisted acknowledgement "
                   "row and a silence window; this surface has no alert store to write to"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/alerts")
def api_alerts():
    return census()


@router.get("/api/alerts/rules")
def api_alerts_rules():
    return {"schema": SCHEMA, "rules": evaluate(), "draft_only": True, "attribution": ATTR}


@router.post("/api/alerts/ack")
def api_alerts_ack():
    return refused()


if __name__ == "__main__":
    print(json.dumps(census(), indent=1)[:2000])
