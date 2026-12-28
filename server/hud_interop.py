"""hud_interop.py — INTEROP lane (18): do the two sides actually agree?

Every other lane reports its own subject. This lane reports the *seams* — the places where
ECXI-AI (this HUD), the floor, the registry planes and the OE/ecxigwx estate are supposed to meet,
and where each side can silently drift while every surface still looks green.

Seven couplings, each measured left-vs-right rather than asserted:

  1. lanes      registry lane list  <->  lanes mounted on this server
  2. endpoints  registry endpoints  <->  routes the lane modules actually declare
  3. planes     /root/.hermes/registries <-> /opt/ecxi/estate-sync/registries (md5 per file)
  4. head       floor REPO-HEAD.txt <-> git HEAD of this checkout
  5. floor      delivery MANIFEST.md5 <-> files on disk (local md5, per entry)
  6. profile    thin-agent profile coupling list <-> registry lanes
  7. estate     ecxigwx routes.json + thin-agent.json readable, version of record

A coupling that cannot be read is `unknown`, never `ok`. `unknown` on any row makes the lane's
overall verdict `fail` — the point of a seam check is that silence is not agreement.

Routes:
  GET  /api/interop             all seven couplings
  GET  /api/interop/<couple>    one coupling
  POST /api/interop/reconcile   403 hitl_required (reconciling writes; a human does it)
"""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.interop.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

SERVER = Path(__file__).resolve().parent
REGISTRY = "/root/.hermes/registries/ECXI-UI-WIRING-ECXI-AI-KALI-20261228.json"
PLANES = ("/root/.hermes/registries", "/opt/ecxi/estate-sync/registries")
HUD_REPO = "/opt/data/github-energycapitalx0/ECXI-AI-HUD"
FLOOR = "/home/webb/20261228/84428"
ECXIGWX = "/opt/data/ecxigwx/estate"

#: lane -> module that owns it (the mounted set, plus DASHBOARD which has no registry row)
LANE_MODULES = {
    "KALI": "hud_kali", "PENTAGI": "hud_pentagi", "MALTEGO": "hud_maltego",
    "ESTATE": "hud_estate", "SKILLS": "hud_skills", "MODELS": "hud_models",
    "RAG": "hud_rag", "GATES": "hud_gates", "OPS": "hud_ops",
    "APPROVALS": "hud_approvals", "AUDIT": "hud_audit", "OBSERVE": "hud_observe",
    "ALERTS": "hud_alerts", "DASHBOARD": "hud_dashboard", "REVERSED": "hud_reversed",
    "THIN": "hud_thin", "INCIDENTS": "hud_incidents", "INTEROP": "hud_interop",
    "OE": "hud_oe", "KEYS": "hud_keys", "SCHED": "hud_sched", "DELIVERY": "hud_delivery",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _md5(p: Path) -> str:
    h = hashlib.md5()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _json(p: str | Path) -> Optional[dict]:
    try:
        d = json.loads(Path(p).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except Exception:  # noqa: BLE001
        return None


def _row(couple: str, left: Any, right: Any, verdict: str,
         evidence: Any = None) -> Dict[str, Any]:
    return {"couple": couple, "left": left, "right": right,
            "verdict": verdict, "evidence": evidence}


def c_lanes() -> Dict[str, Any]:
    reg = _json(REGISTRY)
    if reg is None:
        return _row("lanes", REGISTRY, "mounted", "unknown", "registry unreadable")
    reg_lanes = set((reg.get("lanes") or {}).keys())
    mounted = set(LANE_MODULES)
    missing = sorted(reg_lanes - mounted)          # in registry, not served
    extra = sorted(mounted - reg_lanes - {"DASHBOARD"})  # served, not registered
    verdict = "ok" if not missing and not extra else "fail"
    return _row("lanes", f"{len(reg_lanes)} registered", f"{len(mounted)} mounted", verdict,
                {"registered_not_served": missing, "served_not_registered": extra})


def c_endpoints() -> Dict[str, Any]:
    reg = _json(REGISTRY)
    if reg is None:
        return _row("endpoints", REGISTRY, "declared routes", "unknown", "registry unreadable")
    problems: List[str] = []
    checked = 0
    for lane, mod_name in LANE_MODULES.items():
        rows = (reg.get("lanes") or {}).get(lane) or {}
        want = [e for e in (rows.get("endpoints") or []) if e.startswith("/") or " /" in e]
        if not want:
            continue
        try:
            mod = importlib.import_module(mod_name)
            paths = {getattr(r, "path", "") for r in mod.router.routes}
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{lane}: module unreadable ({type(exc).__name__})")
            continue
        for e in want:
            path = e.split(" ")[-1].split("=")[0].split("?")[0].strip()
            path = re.sub(r"\{[^}]*\}", "{}", path)
            checked += 1
            if not any(re.sub(r"\{[^}]*\}", "{}", p) == path for p in paths):
                problems.append(f"{lane}: {path} declared in registry, absent from router")
    return _row("endpoints", f"{checked} registry endpoints", "router paths",
                "ok" if not problems else "fail", problems[:12] or "all declared endpoints exist")


def c_planes() -> Dict[str, Any]:
    a, b = Path(PLANES[0]), Path(PLANES[1])
    if not a.is_dir() or not b.is_dir():
        return _row("planes", str(a), str(b), "unknown", "a plane is missing")
    fa = {p.name: _md5(p) for p in a.glob("*.json")}
    fb = {p.name: _md5(p) for p in b.glob("*.json")}
    only_a = sorted(set(fa) - set(fb))
    only_b = sorted(set(fb) - set(fa))
    differ = sorted(n for n in set(fa) & set(fb) if fa[n] != fb[n])
    verdict = "ok" if not (only_a or only_b or differ) else "fail"
    return _row("planes", f"{len(fa)} files", f"{len(fb)} files", verdict,
                {"only_master": only_a[:8], "only_estate_sync": only_b[:8],
                 "differing": differ[:8], "counts": {"only_master": len(only_a),
                                                     "only_estate_sync": len(only_b),
                                                     "differing": len(differ)}})


def c_head() -> Dict[str, Any]:
    head_file = Path(FLOOR) / "REPO-HEAD.txt"
    if not head_file.is_file():
        return _row("head", str(head_file), HUD_REPO, "unknown", "floor REPO-HEAD.txt missing")
    try:
        floor_head = head_file.read_text().strip()
        repo_head = subprocess.run(["git", "-C", HUD_REPO, "rev-parse", "HEAD"],
                                   capture_output=True, text=True, timeout=15).stdout.strip()
    except Exception as exc:  # noqa: BLE001
        return _row("head", str(head_file), HUD_REPO, "unknown", f"{type(exc).__name__}")
    if not repo_head:
        return _row("head", floor_head[:7], "?", "unknown", "git rev-parse produced nothing")
    ok = repo_head.startswith(floor_head) or floor_head.startswith(repo_head)
    return _row("head", floor_head[:7], repo_head[:7], "ok" if ok else "fail",
                "floor and checkout agree" if ok else "floor REPO-HEAD lags the checkout")


def c_floor() -> Dict[str, Any]:
    man = Path(FLOOR) / "MANIFEST.md5"
    if not man.is_file():
        return _row("floor", str(man), "files on disk", "unknown", "manifest missing")
    rows = [ln for ln in man.read_text(errors="replace").splitlines() if ln.strip()]
    ok_n = bad_n = 0
    bad: List[str] = []
    for ln in rows:
        want, _, rel = ln.partition("  ")
        p = Path(FLOOR) / rel.strip()
        if p.is_file() and _md5(p) == want:
            ok_n += 1
        else:
            bad_n += 1
            if len(bad) < 8:
                bad.append(rel.strip())
    return _row("floor", f"{len(rows)} entries", f"{ok_n} verified", "ok" if bad_n == 0 else "fail",
                {"bad": bad, "bad_n": bad_n, "manifest_md5": _md5(man)})


def c_profile() -> Dict[str, Any]:
    prof = _json(f"{ECXIGWX}/config/thin-agent.json") or _json(str(SERVER / "thin-agent.json"))
    if prof is None:
        return _row("profile", "thin-agent.json", REGISTRY, "unknown", "profile unreadable")
    coupled = set((prof.get("coupling") or {}).get("ecxi_ai_lanes") or [])
    reg = _json(REGISTRY) or {}
    reg_lanes = set((reg.get("lanes") or {}).keys())
    missing = sorted(reg_lanes - coupled)
    stale = sorted(coupled - reg_lanes - {"DASHBOARD"})
    return _row("profile", f"{len(coupled)} lanes coupled", f"{len(reg_lanes)} registered",
                "ok" if not missing and not stale else "fail",
                {"registered_not_coupled": missing, "coupled_not_registered": stale})


def c_estate() -> Dict[str, Any]:
    routes = _json(f"{ECXIGWX}/config/routes.json")
    thin = _json(f"{ECXIGWX}/config/thin-agent.json")
    rev = _json(f"{ECXIGWX}/config/reversed-case.json")
    if routes is None or thin is None:
        return _row("estate", ECXIGWX, "this HUD", "unknown",
                    {"routes": routes is not None, "thin": thin is not None})
    paths = [r.get("path") for r in routes.get("routes") or []]
    refusals = [r for r in routes.get("routes") or [] if r.get("kind") == "refuse"]
    return _row("estate", f"{len(paths)} estate routes", "HUD lanes",
                "ok" if refusals and rev else "fail",
                {"version": routes.get("version"), "refusal_routes": len(refusals),
                 "has_reversed_sample": rev is not None,
                 "reversed_routes": [p for p in paths if "reversed" in str(p)]})


COUPLINGS = {
    "lanes": c_lanes, "endpoints": c_endpoints, "planes": c_planes, "head": c_head,
    "floor": c_floor, "profile": c_profile, "estate": c_estate,
}


def census() -> Dict[str, Any]:
    rows = []
    for name, fn in COUPLINGS.items():
        try:
            rows.append(fn())
        except Exception as exc:  # noqa: BLE001
            rows.append(_row(name, "?", "?", "unknown", f"{type(exc).__name__}: {exc}"))
    counts = {
        "couplings": len(rows),
        "ok": sum(1 for r in rows if r["verdict"] == "ok"),
        "warn": sum(1 for r in rows if r["verdict"] == "warn"),
        "fail": sum(1 for r in rows if r["verdict"] == "fail"),
        "unknown": sum(1 for r in rows if r["verdict"] == "unknown"),
    }
    overall = "fail" if (counts["fail"] or counts["unknown"]) else (
        "warn" if counts["warn"] else "ok")
    return {
        "schema": SCHEMA, "lane": "INTEROP", "surface": "ECXI-AI HUD",
        "generated_at": _now(), "overall": overall, "counts": counts, "couplings": rows,
        "draft_only": True, "mutating": False,
        "note": ("seam checks between the HUD, the floor, the registry planes and the ecxigwx "
                 "estate; an unreadable side is unknown, and unknown fails the lane"),
        "attribution": ATTR,
    }


def coupling(name: str) -> Optional[Dict[str, Any]]:
    fn = COUPLINGS.get(name)
    if fn is None:
        return None
    return {"schema": SCHEMA, "couple": name, **fn(), "attribution": ATTR}


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "INTEROP", "http": 403, "status": "hitl_required",
        "detail": ("reconciling a seam means writing on one side (copying a register plane, "
                   "re-manifesting a floor, appending to the registry); those are deliberate acts "
                   "with a receipt, not a button"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/interop")
def api_interop():
    return census()


@router.get("/api/interop/{couple}")
def api_interop_one(couple: str):
    d = coupling(couple)
    if d is None:
        return JSONResponse(status_code=404, content={
            "error": "unknown coupling", "couple": couple,
            "known": sorted(COUPLINGS), "attribution": ATTR})
    return d


@router.post("/api/interop/reconcile")
def api_interop_reconcile():
    return refused()


if __name__ == "__main__":
    print(json.dumps(census(), indent=1)[:2000])
