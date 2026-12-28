"""hud_thin.py — THIN lane for the ECXI-AI HUD (the Hermes thin seat, coupled to floors).

Lane 16. This is the lane that makes the thin-agent kit visible from the console: is the seat's
profile actually thin, which floor is of record today, does the manifest verify, and is there a
handoff for OE to read.

It reads three things and nothing else:
  * the profile of record — `estate/config/thin-agent.json` in the ecxigwx checkout, else the
    bundled copy in this repo (`server/thin-agent.json`);
  * today's floors under `/home/webb/<YYYYMMDD>/` — MANIFEST.md5 entry count and local md5 parity;
  * `HANDOFF.json` files inside those floors (schema + verified flag).

NAS parity is opt-in (`?probe=1`) because it shells out to ssh; the default answer is
`UNPROBED`, never a claim.

Routes:
  GET  /api/thin              census
  GET  /api/thin/profile      the profile record + validation
  GET  /api/thin/floors       today's floors and their manifest state
  POST /api/thin/provision    403 hitl_required
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.thin.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

PROFILE_CANDIDATES = (
    os.environ.get("ECXI_THIN_PROFILE", ""),
    "/opt/data/ecxigwx/estate/config/thin-agent.json",
    str(Path(__file__).with_name("thin-agent.json")),
)
FLOOR_ROOT = Path("/home/webb")
NAS_HOST = "nasx"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _md5(p: Path) -> str:
    h = hashlib.md5()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def profile_doc() -> Dict[str, Any]:
    for cand in PROFILE_CANDIDATES:
        if not cand:
            continue
        p = Path(cand)
        if p.is_file():
            try:
                d = json.loads(p.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            return {"source": str(p), "profile": d}
    return {"source": None, "profile": {}}


def validate(p: Dict[str, Any]) -> Dict[str, Any]:
    """Mirror of ai.ecxi.thin.profile.validate, kept local so the lane has no cross-repo import."""
    v: List[Dict[str, str]] = []

    def bad(field: str, why: str) -> None:
        v.append({"field": field, "why": why})

    if not p:
        bad("profile", "no profile record found (ecxigwx estate or bundled copy)")
    if p.get("dispatch") != "hermes chat -q":
        bad("dispatch", "a thin seat is reached by `hermes chat -q`")
    for key in ("gateway", "bot", "web_ui", "scheduler"):
        if (p.get("surfaces") or {}).get(key) is not False:
            bad(f"surfaces.{key}", "a thin seat hosts no surface of its own")
    if not (p.get("model") or {}).get("id"):
        bad("model", "provider and id must be pinned")
    allow = set(p.get("toolsets_allow") or [])
    deny = set(p.get("toolsets_deny") or [])
    if allow & deny:
        bad("toolsets", f"allow and deny overlap on {sorted(allow & deny)}")
    for must in ("cronjob_manage", "delegate_task"):
        if must not in deny:
            bad("toolsets_deny", f"{must} must be denied")
    if (p.get("lanes") or {}).get("mode") != "get-only":
        bad("lanes.mode", "lanes are GET-only")
    if "403" not in str((p.get("lanes") or {}).get("mutation", "")):
        bad("lanes.mutation", "the mutation answer must be a documented 403")
    for key in ("local", "nas", "manifest", "tag"):
        if not (p.get("floors") or {}).get(key):
            bad(f"floors.{key}", "a thin seat writes only into a floor")
    if (p.get("secrets") or {}).get("in_prompts") is not False:
        bad("secrets", "secrets never enter prompts or receipts")
    return {"ok": not v, "violations": v}


def floors(date: Optional[str] = None, limit: int = 6) -> Dict[str, Any]:
    day = date or datetime.now(timezone.utc).strftime("%Y%m%d")
    root = FLOOR_ROOT / day
    if not root.is_dir():
        return {"date": day, "root": str(root), "floors": [], "note": "no floor directory today"}
    out = []
    for pid_dir in sorted((p for p in root.iterdir() if p.is_dir()), reverse=True)[:limit]:
        man = pid_dir / "MANIFEST.md5"
        entries = ok_n = bad_n = None
        if man.is_file():
            rows = [ln for ln in man.read_text(errors="replace").splitlines() if ln.strip()]
            entries = len(rows)
            ok_n = bad_n = 0
            for ln in rows:
                want, _, rel = ln.partition("  ")
                t = pid_dir / rel.strip()
                if t.is_file() and _md5(t) == want:
                    ok_n += 1
                else:
                    bad_n += 1
        handoff = pid_dir / "HANDOFF.json"
        hdoc = None
        if handoff.is_file():
            try:
                h = json.loads(handoff.read_text(encoding="utf-8"))
                hdoc = {"schema": h.get("schema"), "verified": h.get("verified"),
                        "task": h.get("task")}
            except Exception:  # noqa: BLE001
                hdoc = {"schema": None, "verified": None, "task": None}
        out.append({
            "pid": pid_dir.name, "path": str(pid_dir),
            "manifest": man.is_file(), "entries": entries,
            "local_ok": ok_n, "local_bad": bad_n,
            "manifest_md5": _md5(man) if man.is_file() else None,
            "tags": sorted(t.name for t in pid_dir.glob(".TAG*")),
            "handoff": hdoc,
        })
    return {"date": day, "root": str(root), "floors": out}


def nas_parity(pid: str, date: str, timeout: int = 20) -> Dict[str, Any]:
    if shutil.which("ssh") is None:
        return {"state": "UNREACHABLE", "why": "ssh unavailable"}
    remote = f"~/webb/{date}/{pid}"
    cmd = ["ssh", "-F", "/root/.hermes/ssh/config", "-o", "BatchMode=yes",
           "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=8", NAS_HOST,
           f"cd {remote} 2>/dev/null && md5sum -c MANIFEST.md5 2>&1"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        text = (r.stdout or "") + (r.stderr or "")
        ok_n = text.count(": OK")
        bad_n = len([ln for ln in text.splitlines() if ln.strip() and ": OK" not in ln])
        if ok_n == 0:
            return {"state": "MISSING", "ok_n": 0, "bad_n": bad_n}
        return {"state": "OK" if bad_n == 0 else "DRIFT", "ok_n": ok_n, "bad_n": bad_n}
    except Exception as exc:  # noqa: BLE001
        return {"state": f"UNREACHABLE ({type(exc).__name__})"}


def census(probe: bool = False) -> Dict[str, Any]:
    pd = profile_doc()
    prof = pd["profile"] or {}
    val = validate(prof)
    fl = floors()
    if probe:
        for row in fl["floors"]:
            row["nas"] = nas_parity(row["pid"], fl["date"])
    coupled = (prof.get("coupling") or {}).get("ecxi_ai_lanes") or []
    with_handoff = [f for f in fl["floors"] if f.get("handoff")]
    return {
        "schema": SCHEMA, "lane": "THIN", "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "counts": {
            "profile_ok": bool(val["ok"]),
            "violations": len(val["violations"]),
            "floors": len(fl["floors"]),
            "floors_verified": sum(1 for f in fl["floors"]
                                   if f.get("manifest") and f.get("local_bad") == 0),
            "handoffs": len(with_handoff),
            "lanes_coupled": len(coupled),
            "probed_nas": bool(probe),
        },
        "profile": {"source": pd["source"], "name": prof.get("name"),
                    "dispatch": prof.get("dispatch"),
                    "model": prof.get("model"),
                    "surfaces": prof.get("surfaces"),
                    "toolsets_deny": prof.get("toolsets_deny"),
                    "valid": val["ok"], "violations": val["violations"]},
        "floors": fl,
        "handoffs": [{"pid": f["pid"], **(f.get("handoff") or {})} for f in with_handoff],
        "coupling": {"ecxi_ai_lanes": coupled,
                     "oe_register": (prof.get("coupling") or {}).get("oe_register")},
        "draft_only": True, "mutating": False,
        "note": ("the seat's own profile + today's floors; NAS parity is opt-in (?probe=1) "
                 "because it shells out to ssh"),
        "attribution": ATTR,
    }


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "THIN", "http": 403, "status": "hitl_required",
        "detail": ("provisioning a seat rewrites its Hermes home (config.yaml, AGENTS.md); that "
                   "is estate/bash/provision-thin-agent.sh with an owner present, not a button"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/thin")
def api_thin(probe: int = 0):
    return census(probe=bool(probe))


@router.get("/api/thin/profile")
def api_thin_profile():
    pd = profile_doc()
    d = {"schema": SCHEMA, "source": pd["source"], "profile": pd["profile"],
         "validation": validate(pd["profile"] or {}),
         "draft_only": True, "attribution": ATTR}
    return d


@router.get("/api/thin/floors")
def api_thin_floors(probe: int = 0, date: str = ""):
    d = floors(date or None)
    if probe:
        for row in d["floors"]:
            row["nas"] = nas_parity(row["pid"], d["date"])
    d.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return d


@router.post("/api/thin/provision")
def api_thin_provision():
    return refused()


if __name__ == "__main__":
    print(json.dumps(census(), indent=1)[:1500])
