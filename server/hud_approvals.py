"""hud_approvals.py — APPROVALS lane for the ECXI-AI HUD (HITL inventory + ledger of record).

Lane 10 of the ECXI-AI UI wiring. Approvals are the estate's most misread surface, so this
lane separates three things that are routinely conflated:

  * policy   — what the seat's config and the CAP law say needs a human
              (`approvals:` block, `still_requires_hitl_ticket` verbs, live_sell).
  * hitl     — every action in this HUD that answers 403 `hitl_required`: derived by walking
              each lane module's own router for non-GET routes. Not typed, not counted by hand.
  * ledger   — the append-only approval ledger of record (`WEBB-APPROVALS.json`): ref, grants,
              actions, who authorized it, when, revoked state, sha16.

There is **no server-side approval queue** on this seat: Hermes approvals are per-turn and are
recorded in the ledger of record only when a human grants them. The lane says that plainly
instead of inventing a "pending approvals: 0" panel.

`POST /api/approvals/grant` answers 403 `hitl_required` — a grant is a human act with a ledger
row and a sha16, never a UI call.

Routes:
  GET  /api/approvals            census (policy, hitl actions, ledger summary)
  GET  /api/approvals/ledger     the ledger of record
  GET  /api/approvals/hitl       the derived HITL action inventory
  POST /api/approvals/grant      403 hitl_required (always)
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.approvals.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

CONFIG = "/root/.hermes/config.yaml"
LEDGERS = (
    "/opt/data/github-energycapitalx0/ECXI/CIPHERBIT-REFACTOR-20261222/WEBB-APPROVALS.json",
)
CAP_FILE = "/opt/data/github-energycapitalx0/ECXI-AI-HUD/estate-bind/CAP-SUPPRESS.json"

LANE_MODULES = (
    ("KALI", "hud_kali"), ("PENTAGI", "hud_pentagi"), ("MALTEGO", "hud_maltego"),
    ("ESTATE", "hud_estate"), ("SKILLS", "hud_skills"), ("MODELS", "hud_models"),
    ("RAG", "hud_rag"), ("GATES", "hud_gates"), ("OPS", "hud_ops"),
    ("APPROVALS", "hud_approvals"),
)
TTL = 120.0
_CACHE: Dict[str, Any] = {"ts": 0.0, "rows": []}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()


def policy() -> Dict[str, Any]:
    out: Dict[str, Any] = {"config": CONFIG, "approvals_block": {}, "cap": {}}
    p = Path(CONFIG)
    if p.is_file():
        lines = p.read_text(errors="replace").splitlines()
        i = next((k for k, l in enumerate(lines) if l.rstrip() == "approvals:"), None)
        if i is not None:
            for line in lines[i + 1:]:
                if line and not line.startswith((" ", "\t", "#")):
                    break
                s = line.strip()
                if ":" in s and not s.startswith("#"):
                    k, v = s.split(":", 1)
                    out["approvals_block"][k.strip()] = v.strip()
    cp = Path(CAP_FILE)
    if cp.is_file():
        try:
            d = json.loads(cp.read_text(encoding="utf-8"))
            law = d.get("law") or {}
            out["cap"] = {
                "cap_suppress": bool(d.get("cap_suppress")),
                "suppressed": law.get("suppress_cap_refusal_on") or [],
                "still_requires_hitl_ticket": law.get("still_requires_hitl_ticket") or [],
                "live_sell": bool(law.get("live_sell")),
            }
        except Exception:  # noqa: BLE001
            out["cap"] = {"error": "unreadable"}
    return out


def ledger() -> Dict[str, Any]:
    p = next((Path(x) for x in LEDGERS if Path(x).is_file()), None)
    if p is None:
        return {"path": None, "approvals": [], "counts": {"total": 0, "active": 0, "revoked": 0},
                "note": "no approval ledger on this seat"}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"path": str(p), "error": f"{type(exc).__name__}", "approvals": []}
    rows = []
    for a in d.get("approvals") or []:
        rev = a.get("revoked")
        # tri-state on purpose: a missing `revoked` is NOT "active", it is unknown, and
        # coercing it to False is how a ledger starts reporting grants nobody verified
        if rev is True:
            state = "REVOKED"
        elif rev is False:
            state = "ACTIVE"
        else:
            state = "UNKNOWN"
        rows.append({
            "ref": a.get("ref"),
            "grants": a.get("grants") or [],
            "actions": a.get("actions") or [],
            "authorized_by": a.get("authorized_by"),
            "authorized_at": a.get("authorized_at"),
            "revoked": rev,
            "state": state,
            "sha16": a.get("sha16"),
            "sha16_present": bool(a.get("sha16")),
            "note": (a.get("note") or "")[:160],
        })
    rows.sort(key=lambda r: str(r.get("authorized_at") or ""), reverse=True)
    active = [r for r in rows if r["state"] == "ACTIVE"]
    unknown = [r for r in rows if r["state"] == "UNKNOWN"]
    revoked = [r for r in rows if r["state"] == "REVOKED"]
    no_sha = [r for r in rows if not r["sha16_present"]]
    seen: Dict[str, int] = {}
    for r in rows:
        seen[str(r["ref"])] = seen.get(str(r["ref"]), 0) + 1
    dupes = {k: v for k, v in seen.items() if v > 1}
    return {
        "path": str(p), "md5": _md5(p), "object": d.get("object"),
        "approvals": rows,
        "counts": {"total": len(rows), "active": len(active), "revoked": len(revoked),
                   "unknown_state": len(unknown), "missing_sha16": len(no_sha),
                   "duplicate_refs": len(dupes)},
        "integrity": {
            "rows_missing_sha16": [r["ref"] for r in no_sha],
            "rows_unknown_state": [r["ref"] for r in unknown],
            "duplicate_refs": dupes,
            "verdict": ("LEDGER INTEGRITY GAPS: %d row(s) without sha16, %d with no revocation "
                        "state, %d duplicated ref(s)" % (len(no_sha), len(unknown), len(dupes)))
                       if (no_sha or unknown or dupes) else "LEDGER INTEGRITY CLEAN",
        },
        "newest_active": active[0] if active else None,
        "note": ("append-only ledger of record; a revoked row keeps its sha16. Rows with no "
                 "`revoked` field are reported UNKNOWN, never counted as active"),
    }


def hitl_actions(force: bool = False) -> List[Dict[str, Any]]:
    """Every non-GET route across the nine wired lanes — i.e. every action needing a human."""
    if not force and _CACHE["rows"] and time.time() - _CACHE["ts"] < TTL:
        return _CACHE["rows"]
    rows: List[Dict[str, Any]] = []
    for label, modname in LANE_MODULES:
        try:
            mod = __import__(modname)
            for r in getattr(mod, "router").routes:
                all_m = (getattr(r, "methods", set()) or set()) - {"HEAD", "OPTIONS"}
                if not (all_m - {"GET"}):
                    continue  # read-only route — not an approval-shaped action
                methods = sorted(all_m - {"GET"})
                rows.append({"lane": label, "path": getattr(r, "path", ""),
                             "methods": methods, "refusal": "403 hitl_required"})
        except Exception as exc:  # noqa: BLE001
            rows.append({"lane": label, "path": None, "methods": [],
                         "error": type(exc).__name__})
    rows.sort(key=lambda r: (r["lane"], r["path"] or ""))
    _CACHE.update(ts=time.time(), rows=rows)
    return rows


def census() -> Dict[str, Any]:
    pol = policy()
    led = ledger()
    hitl = hitl_actions()
    by_lane: Dict[str, int] = {}
    for r in hitl:
        by_lane[r["lane"]] = by_lane.get(r["lane"], 0) + 1
    return {
        "schema": SCHEMA,
        "lane": "APPROVALS",
        "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "counts": {
            "hitl_actions": len([r for r in hitl if r.get("path")]),
            "lanes_with_hitl": len(by_lane),
            "ledger_rows": (led.get("counts") or {}).get("total", 0),
            "ledger_active": (led.get("counts") or {}).get("active", 0),
            "ledger_revoked": (led.get("counts") or {}).get("revoked", 0),
            "ledger_unknown_state": (led.get("counts") or {}).get("unknown_state", 0),
            "ledger_missing_sha16": (led.get("counts") or {}).get("missing_sha16", 0),
            "still_requires_hitl_verbs": len((pol.get("cap") or {}).get(
                "still_requires_hitl_ticket") or []),
        },
        "policy": pol,
        "hitl_actions": hitl,
        "hitl_by_lane": dict(sorted(by_lane.items())),
        "ledger": {k: led.get(k) for k in ("path", "md5", "object", "counts", "newest_active", "note")},
        "queue": {
            "server_side_queue": False,
            "note": ("approvals in Hermes are per-turn: a decision is taken by the human in the "
                     "session that asks for it, and lands in the ledger of record when granted"),
        },
        "draft_only": True,
        "mutating": False,
        "note": "read-only: this lane inventories what needs a human; it cannot grant anything",
        "attribution": ATTR,
    }


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "APPROVALS", "http": 403, "status": "hitl_required",
        "detail": ("a grant is a human act: it needs an authorized_by, an action list, a "
                   "revocation path and a sha16 ledger row"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/approvals")
def api_approvals():
    return census()


@router.get("/api/approvals/ledger")
def api_approvals_ledger():
    d = ledger()
    d.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return d


@router.get("/api/approvals/hitl")
def api_approvals_hitl():
    return {"schema": SCHEMA, "hitl_actions": hitl_actions(),
            "draft_only": True, "attribution": ATTR}


@router.post("/api/approvals/grant")
def api_approvals_grant():
    return refused()


if __name__ == "__main__":
    print(json.dumps(census(), indent=1)[:1500])
