"""hud_delivery.py — DELIVERY lane (22): every floor, sealed or not.

A floor is a promise: `/home/webb/<YYYYMMDD>/<PID>/` plus `MANIFEST.md5` plus a `.TAG-*` sidecar,
mirrored to NASX. The promise fails quietly — a directory with files in it looks like a delivery
until someone runs `md5sum -c` and finds nothing to check against.

This lane measures, per floor:
  * entries / verified / bad from the local manifest (bad entries are named);
  * whether a tag exists and which manifest md5 it claims (a tag older than the manifest is drift);
  * `REPO-HEAD.txt` when present, so a delivery can be tied to a commit;
  * age in hours, and the NAS mirror state **only** on request (`?probe=1`) — ssh to another host
    from a web request is not something to do by default.

States: `SEALED` (manifest verifies and a tag exists), `UNSEALED` (no manifest — a folder, not a
delivery), `DRIFT` (manifest disagrees with disk), `UNTAGGED` (verifies but no tag sidecar).

Routes:
  GET  /api/delivery                 floors over the last N days (default 3)
  GET  /api/delivery/<date>          one day
  GET  /api/delivery/<date>/<pid>    one floor
  POST /api/delivery/seal            403 hitl_required
"""
from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.delivery.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"
ROOT = Path("/home/webb")
NAS_HOST = "nasx"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _md5(p: Path) -> str:
    h = hashlib.md5()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _days(limit: int) -> List[str]:
    if not ROOT.is_dir():
        return []
    days = sorted((d.name for d in ROOT.iterdir() if d.is_dir() and re.fullmatch(r"\d{8}", d.name)),
                  reverse=True)
    return days[:limit]


def floor_row(day: str, pid: str, probe: bool = False, timeout: int = 20) -> Dict[str, Any]:
    f = ROOT / day / pid
    man = f / "MANIFEST.md5"
    entries = ok_n = bad_n = None
    bad: List[str] = []
    if man.is_file():
        rows = [ln for ln in man.read_text(errors="replace").splitlines() if ln.strip()]
        entries, ok_n, bad_n = len(rows), 0, 0
        for ln in rows:
            want, _, rel = ln.partition("  ")
            t = f / rel.strip()
            if t.is_file() and _md5(t) == want:
                ok_n += 1
            else:
                bad_n += 1
                if len(bad) < 6:
                    bad.append(rel.strip())
    tags = sorted(t.name for t in f.glob(".TAG*"))
    tag_md5 = None
    if tags:
        line = (f / tags[0]).read_text(errors="replace").strip()
        m = re.search(r"md5=([0-9a-f]{32})", line)
        tag_md5 = m.group(1) if m else None
    head = f / "REPO-HEAD.txt"
    state = ("UNSEALED" if not man.is_file()
             else "DRIFT" if bad_n
             else "SEALED" if tags else "UNTAGGED")
    row = {
        "date": day, "pid": pid, "path": str(f), "state": state,
        "manifest": man.is_file(), "entries": entries, "ok": ok_n, "bad": bad_n,
        "bad_entries": bad, "manifest_md5": _md5(man) if man.is_file() else None,
        "tags": tags, "tag_md5": tag_md5,
        "tag_matches_manifest": (tag_md5 == (_md5(man) if man.is_file() else None)) if tag_md5 else None,
        "repo_head": head.read_text().strip()[:7] if head.is_file() else None,
        "size_mb": round(sum(p.stat().st_size for p in f.rglob("*") if p.is_file()) / 1e6, 2),
    }
    if probe:
        row["nas"] = nas_parity(day, pid, timeout=timeout)
    return row


def nas_parity(day: str, pid: str, timeout: int = 20) -> Dict[str, Any]:
    if shutil.which("ssh") is None:
        return {"state": "UNREACHABLE", "why": "ssh unavailable"}
    remote = f"~/webb/{day}/{pid}"
    cmd = ["ssh", "-F", "/root/.hermes/ssh/config", "-o", "BatchMode=yes",
           "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=8", NAS_HOST,
           f"cd {remote} 2>/dev/null && md5sum -c MANIFEST.md5 2>&1"]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        text = (r.stdout or "") + (r.stderr or "")
        ok_n, bad_n = text.count(": OK"), len([ln for ln in text.splitlines()
                                               if ln.strip() and ": OK" not in ln])
        if ok_n == 0:
            return {"state": "MISSING", "ok_n": 0, "bad_n": bad_n}
        return {"state": "OK" if bad_n == 0 else "DRIFT", "ok_n": ok_n, "bad_n": bad_n}
    except Exception as exc:  # noqa: BLE001
        return {"state": f"UNREACHABLE ({type(exc).__name__})"}


def census(days: int = 3, probe: bool = False) -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    for day in _days(days):
        d = ROOT / day
        for sub in sorted((p for p in d.iterdir() if p.is_dir()), reverse=True):
            rows.append(floor_row(day, sub.name, probe=probe))
    by_state: Dict[str, int] = {}
    for r in rows:
        by_state[r["state"]] = by_state.get(r["state"], 0) + 1
    counts = {
        "floors": len(rows),
        "sealed": by_state.get("SEALED", 0),
        "untagged": by_state.get("UNTAGGED", 0),
        "drift": by_state.get("DRIFT", 0),
        "unsealed": by_state.get("UNSEALED", 0),
        "days_scanned": len(_days(days)),
        "probed_nas": bool(probe),
        "entries_total": sum(r["entries"] or 0 for r in rows),
    }
    return {
        "schema": SCHEMA, "lane": "DELIVERY", "surface": "ECXI-AI HUD", "generated_at": _now(),
        "counts": counts, "by_state": by_state, "floors": rows[:40], "root": str(ROOT),
        "draft_only": True, "mutating": False,
        "note": ("a floor without a MANIFEST is a folder, not a delivery; NAS parity is opt-in "
                 "(?probe=1) because it shells out to ssh"),
        "attribution": ATTR,
    }


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "DELIVERY", "http": 403, "status": "hitl_required",
        "detail": ("sealing a floor rewrites its manifest and tag; that is the delivery script "
                   "with a receipt, never a console action"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/delivery")
def api_delivery(days: int = 3, probe: int = 0):
    return census(days=max(1, min(days, 14)), probe=bool(probe))


@router.get("/api/delivery/date/{day}")
def api_delivery_day(day: str, probe: int = 0):
    d = ROOT / day
    if not d.is_dir():
        return JSONResponse(status_code=404, content={"error": "no such day", "day": day,
                                                      "attribution": ATTR})
    rows = [floor_row(day, sub.name, probe=bool(probe))
            for sub in sorted((p for p in d.iterdir() if p.is_dir()), reverse=True)]
    return {"schema": SCHEMA, "date": day, "floors": rows, "count": len(rows),
            "draft_only": True, "attribution": ATTR}


@router.get("/api/delivery/date/{day}/{pid}")
def api_delivery_floor(day: str, pid: str, probe: int = 0):
    if not (ROOT / day / pid).is_dir():
        return JSONResponse(status_code=404, content={"error": "no such floor", "day": day,
                                                      "pid": pid, "attribution": ATTR})
    return {"schema": SCHEMA, **floor_row(day, pid, probe=bool(probe)),
            "draft_only": True, "attribution": ATTR}


@router.post("/api/delivery/seal")
def api_delivery_seal():
    return refused()


if __name__ == "__main__":
    import json
    print(json.dumps(census(), indent=1)[:2000])
