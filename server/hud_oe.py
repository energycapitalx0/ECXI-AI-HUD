"""hud_oe.py — OE lane (19): the operator-environment surface, measured not asserted.

The estate's OE plane is 221 declared stub surfaces across 116 lanes, served on loopback with a
law set: `draft_only`, `live=false`, `live_billing=false`, `no_network_calls`,
`secrets_in_surface=false`, `unknown_surface_is_404`. This lane reports that plane **as it is**,
and it separates two things that are easy to confuse:

  * **declared** — what STUB-REGISTRY.json says exists (always readable, always countable);
  * **served** — what the running stub actually answers (needs a bounded probe, may be DARK).

If the server is not listening, the lane still counts the registry and says `DARK` for the served
half. It does not collapse the two into one green number, and it never reports a surface as live
because it appears in a file.

The probe is deliberately tiny and bounded: `/health`, one declared surface, and one *undeclared*
path to confirm the 404 law. Nothing is posted, nothing is discovered.

Routes:
  GET  /api/oe                census (declared vs served, laws, gates)
  GET  /api/oe/surfaces       the declared surface list (optionally ?lane=)
  GET  /api/oe/gates          the law/gate block
  POST /api/oe/activate       403 hitl_required
"""
from __future__ import annotations

import json
import socket
import subprocess
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.oe.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

REGISTRY = "/opt/data/ECXI-OE-STUBS-20261228/STUB-REGISTRY.json"
BASE = "http://127.0.0.1:8736"
QUEUE_DIR = "/opt/data/oe-hitl-queue"
TIMEOUT = 3.0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def registry() -> Optional[dict]:
    try:
        d = json.loads(Path(REGISTRY).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _get(path: str) -> Dict[str, Any]:
    """One bounded GET. Returns {code, body, err} — never raises."""
    url = BASE + path
    req = urllib.request.Request(url, method="GET",
                                 headers={"User-Agent": "ecxi-hud-oe/1 (read-only)"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # noqa: S310 - loopback only
            body = r.read(4096).decode("utf-8", "replace")
            return {"path": path, "code": r.status, "body": body[:600], "err": None}
    except urllib.error.HTTPError as exc:
        return {"path": path, "code": exc.code,
                "body": exc.read(600).decode("utf-8", "replace") if hasattr(exc, "read") else "",
                "err": None}
    except Exception as exc:  # noqa: BLE001
        return {"path": path, "code": None, "body": "", "err": f"{type(exc).__name__}: {exc}"}


def alive() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", 8736), timeout=2.0):
            return True
    except OSError:
        return False


def surfaces(lane: Optional[str] = None) -> Dict[str, Any]:
    reg = registry()
    if reg is None:
        return {"available": False, "surfaces": [], "count": 0,
                "note": f"registry unreadable: {REGISTRY}"}
    rows = reg.get("surfaces") or []
    if lane:
        rows = [r for r in rows if r.get("lane") == lane]
    return {"available": True, "surfaces": rows, "count": len(rows),
            "lane_filter": lane, "registry": REGISTRY}


def laws_block(reg: dict) -> Dict[str, Any]:
    laws = reg.get("laws") or {}
    gates = {
        "draft_only": laws.get("draft_only"),
        "live": laws.get("live"),
        "live_billing": laws.get("live_billing"),
        "no_network_calls": laws.get("no_network_calls"),
        "secrets_in_surface": laws.get("secrets_in_surface"),
        "unknown_surface_is_404": laws.get("unknown_surface_is_404"),
    }
    violations = []
    if gates["draft_only"] is not True:
        violations.append("draft_only must be true")
    if gates["live"] is not False:
        violations.append("live must be false on a stub plane")
    if gates["live_billing"] is not False:
        violations.append("live_billing must be false")
    if gates["secrets_in_surface"] is not False:
        violations.append("no secret may appear in a surface")
    if gates["unknown_surface_is_404"] is not True:
        violations.append("an undeclared surface must be 404, never a guess")
    return {"gates": gates, "violations": violations, "ok": not violations}


def queue() -> Dict[str, Any]:
    p = Path(QUEUE_DIR)
    if not p.is_dir():
        return {"available": False, "pending": 0, "note": "no HITL queue directory on this seat",
                "path": QUEUE_DIR}
    files = sorted(f.name for f in p.glob("*.json") if f.is_file())
    requests = [f for f in files if f.upper().startswith("DNS-MUTATE-REQUEST")]
    return {"available": True, "path": QUEUE_DIR, "files": files[:20], "count": len(files),
            "dns_mutate_requests": requests,
            "note": ("a request is a request: nothing fires until a token is presented and the "
                     "owner signed — this lane never reads token values, only names")}


def census() -> Dict[str, Any]:
    reg = registry()
    up = alive()
    probe: List[Dict[str, Any]] = []
    if reg is None:
        declared = {"available": False, "surfaces_n": None, "lanes_n": None}
        law = {"gates": {}, "violations": ["registry unreadable"], "ok": False}
        lanes_hist: List[tuple] = []
        methods: List[tuple] = []
    else:
        rows = reg.get("surfaces") or []
        declared = {"available": True, "surfaces_n": reg.get("surfaces_n", len(rows)),
                    "lanes_n": reg.get("lanes_n", len({r.get("lane") for r in rows})),
                    "series": reg.get("series"), "object": reg.get("object"),
                    "registry": REGISTRY}
        law = laws_block(reg)
        lanes_hist = Counter(r.get("lane") for r in rows).most_common(8)
        methods = Counter(m for r in rows for m in (r.get("methods") or [])).most_common(5)

    if up:
        probe.append(_get("/health"))
        if reg is not None:
            first = (reg.get("surfaces") or [{}])[0].get("surface")
            if first:
                probe.append(_get(first))
        probe.append(_get("/zz-not-a-surface-zzq"))
    served = {
        "alive": up,
        "base": BASE,
        "state": "LIVE-PROBED" if up else "DARK",
        "state_reason": ("loopback stub answered" if up
                         else "nothing listening on 127.0.0.1:8736 — declared surfaces only"),
        "probes": probe,
        "health": next((p for p in probe if p.get("path") == "/health"), None),
        "unknown_404_holds": next((p["code"] == 404 for p in probe
                                   if p.get("path") == "/zz-not-a-surface-zzq"), None),
    }
    counts = {
        "declared_surfaces": declared.get("surfaces_n"),
        "declared_lanes": declared.get("lanes_n"),
        "served": bool(up),
        "law_violations": len(law["violations"]),
        "unknown_404": served["unknown_404_holds"],
        "queue_files": queue().get("count", 0),
    }
    return {
        "schema": SCHEMA, "lane": "OE", "surface": "ECXI-AI HUD", "generated_at": _now(),
        "counts": counts, "declared": declared, "served": served,
        "laws": law, "queue": queue(),
        "top_lanes": [{"lane": k, "surfaces": v} for k, v in lanes_hist],
        "methods": [{"method": k, "surfaces": v} for k, v in methods],
        "draft_only": True, "mutating": False,
        "note": ("declared surfaces come from the stub registry; served comes from three bounded "
                 "loopback GETs. A surface in a file is never reported as live."),
        "attribution": ATTR,
    }


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "OE", "http": 403, "status": "hitl_required",
        "detail": ("activating an OE surface is a decree with a named action, a target and a "
                   "signer; the stub plane stays draft_only and live=false until then"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/oe")
def api_oe():
    return census()


@router.get("/api/oe/surfaces")
def api_oe_surfaces(lane: str = ""):
    d = surfaces(lane or None)
    d.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return d


@router.get("/api/oe/gates")
def api_oe_gates():
    reg = registry()
    law = laws_block(reg) if reg else {"gates": {}, "violations": ["registry unreadable"], "ok": False}
    return {"schema": SCHEMA, "laws": law, "served": alive(),
            "draft_only": True, "attribution": ATTR}


@router.post("/api/oe/activate")
def api_oe_activate():
    return refused()


if __name__ == "__main__":
    print(json.dumps(census(), indent=1)[:2000])
