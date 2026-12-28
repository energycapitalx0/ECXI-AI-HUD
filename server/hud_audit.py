"""hud_audit.py — AUDIT lane for the ECXI-AI HUD (evidence, parity, lineage).

Lane 11 of the ECXI-AI UI wiring. An audit surface earns its name by checking things that can
disagree with each other, so this lane is all parity tests:

  * chain     — the repo's commits (the wiring order), and whether the delivery floor's
                REPO-HEAD.txt still names the commit that is actually checked out.
  * receipts  — every RECEIPT-*.md on the working floor and on the delivery floor, with md5,
                and whether the two copies agree.
  * packs     — the skill-pack lineage (R1 → R8) walked through `supersedes`, with md5s.
  * registers — the two registry planes compared file by file: only-here, only-there, differing.
  * delivery  — the delivery MANIFEST: entry count, md5, tag line.

`POST /api/audit/sign` answers 403 `hitl_required`: signing an audit line is a human act.

Routes:
  GET  /api/audit              census (all five sections + verdict)
  GET  /api/audit/chain        commit chain + floor head parity
  GET  /api/audit/receipts     receipt inventory both sides
  GET  /api/audit/packs        pack lineage
  GET  /api/audit/registers    registry plane diff
  POST /api/audit/sign         403 hitl_required (always)
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.audit.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

REPO = "/opt/data/github-energycapitalx0/ECXI-AI-HUD"
FLOOR = "/opt/data/ECXI-AI-KALI-UI-20261228"
DELIVERY = "/home/webb/20261228/84428"
PLANES = ("/root/.hermes/registries", "/opt/ecxi/estate-sync/registries")
SKILLS_REG = "/opt/data/ECXI-SKILLS-SYNC-20261228/ESTATE-SKILLS-TOOLS-CAPS-REGISTRY-20261228.json"
MAX_COMMITS = 40


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _md5(p: Path) -> Optional[str]:
    try:
        return hashlib.md5(p.read_bytes()).hexdigest()
    except Exception:  # noqa: BLE001
        return None


def _git(*args: str) -> Optional[str]:
    try:
        r = subprocess.run(["git", "-C", REPO, *args], capture_output=True, text=True,
                           timeout=10, check=False)
        return r.stdout.strip() if r.returncode == 0 else None
    except Exception:  # noqa: BLE001
        return None


def chain() -> Dict[str, Any]:
    # subject LAST: commit subjects legitimately contain "|" (e.g. "research|audit"),
    # and splitting on a fixed index silently moved the tail of the subject into `at`
    log = _git("log", f"-{MAX_COMMITS}", "--format=%H|%h|%aI|%s")
    commits = []
    if log:
        for line in log.splitlines():
            parts = line.split("|", 3)
            if len(parts) == 4:
                commits.append({"sha": parts[0], "short": parts[1],
                                "at": parts[2], "subject": parts[3][:120]})
    head = _git("rev-parse", "HEAD")
    floor_head = None
    fh = Path(FLOOR) / "REPO-HEAD.txt"
    if fh.is_file():
        floor_head = fh.read_text(errors="replace").strip() or None
    dirty = _git("status", "--porcelain")
    return {
        "repo": REPO, "head": head, "head_short": (head or "")[:7],
        "commits": commits, "commit_count_shown": len(commits),
        "floor_head": floor_head,
        "floor_head_matches": (bool(head) and head == floor_head) if floor_head else None,
        "working_tree_clean": (dirty == "") if dirty is not None else None,
        "first_commit": commits[-1] if commits else None,
    }


def _receipts(dirpath: str) -> List[Dict[str, Any]]:
    d = Path(dirpath)
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.glob("RECEIPT-*.md")):
        out.append({"name": p.name, "md5": _md5(p), "bytes": p.stat().st_size})
    return out


def _delivery_dir() -> str:
    """The mirrored bundle sits beside the delivery root's MANIFEST, not in it."""
    for cand in (f"{DELIVERY}/KALI-UI", DELIVERY):
        if Path(cand).is_dir() and list(Path(cand).glob("RECEIPT-*.md")):
            return cand
    return DELIVERY


def receipts() -> Dict[str, Any]:
    work = _receipts(FLOOR)
    deliv = _receipts(_delivery_dir())
    wmap = {r["name"]: r["md5"] for r in work}
    dmap = {r["name"]: r["md5"] for r in deliv}
    common = sorted(set(wmap) & set(dmap))
    mismatch = [n for n in common if wmap[n] != dmap[n]]
    return {
        "working_floor": {"path": FLOOR, "receipts": work, "count": len(work)},
        "delivery_floor": {"path": _delivery_dir(), "receipts": deliv, "count": len(deliv)},
        "parity": {
            "common": len(common), "mismatched": mismatch,
            "only_working": sorted(set(wmap) - set(dmap)),
            "only_delivery": sorted(set(dmap) - set(wmap)),
            "verdict": ("RECEIPT PARITY CLEAN" if not mismatch
                        and not (set(wmap) ^ set(dmap)) else "RECEIPT PARITY GAPS"),
        },
    }


def packs() -> Dict[str, Any]:
    p = Path(SKILLS_REG)
    if not p.is_file():
        return {"available": False, "lineage": []}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "error": type(exc).__name__}
    lineage = [{"pack": d.get("pack"), "pack_md5": d.get("pack_md5"),
                "series": d.get("series"), "current": True}]
    edge = d.get("supersedes")
    hops = 0
    while isinstance(edge, dict) and edge.get("pack") and hops < 12:
        lineage.append({"pack": edge.get("pack"), "pack_md5": edge.get("pack_md5"),
                        "why": (edge.get("why") or "")[:120], "current": False})
        # the registry only stores one edge per pack; older pack files remain on disk
        break
    return {
        "available": True, "registry": str(p), "registry_md5": _md5(p),
        "current": {"pack": d.get("pack"), "pack_md5": d.get("pack_md5"),
                    "series": d.get("series"), "skill_md_count": d.get("skill_md_count"),
                    "reference_files": d.get("reference_files")},
        "supersedes": d.get("supersedes"),
        "lineage": lineage,
        "note": ("the registry carries the current pack and one supersedes edge; older packs stay "
                 "on disk and on the NAS floor as dated files"),
    }


def registers() -> Dict[str, Any]:
    planes = {}
    for plane in PLANES:
        p = Path(plane)
        files = {}
        if p.is_dir():
            for f in sorted(p.glob("*.json")):
                files[f.name] = _md5(f)
        planes[plane] = {"count": len(files), "files": files}
    a, b = (planes[PLANES[0]]["files"], planes[PLANES[1]]["files"]) if len(PLANES) == 2 else ({}, {})
    common = sorted(set(a) & set(b))
    return {
        "planes": {k: {"count": v["count"]} for k, v in planes.items()},
        "common": len(common),
        "mismatched": [n for n in common if a[n] != b[n]],
        "only_first": sorted(set(a) - set(b)),
        "only_second": sorted(set(b) - set(a)),
        "verdict": ("REGISTRY PLANES IN SYNC" if not (set(a) ^ set(b))
                    and not [n for n in common if a[n] != b[n]]
                    else ("REGISTRY PLANES DIFFER: %d only on %s, %d only on %s, %d differing"
                          % (len(set(a) - set(b)), PLANES[0], len(set(b) - set(a)), PLANES[1],
                             len([n for n in common if a[n] != b[n]])))),
    }


def delivery() -> Dict[str, Any]:
    d = Path(DELIVERY)
    man = d / "MANIFEST.md5"
    tags = sorted(x.name for x in d.glob(".TAG*"))
    entries = None
    if man.is_file():
        entries = sum(1 for ln in man.read_text(errors="replace").splitlines() if ln.strip())
    return {"path": DELIVERY, "manifest": man.is_file(), "manifest_md5": _md5(man),
            "entries": entries, "tags": tags,
            "tag_line": ((d / tags[0]).read_text(errors="replace").strip()
                         if tags and (d / tags[0]).is_file() else None)}


def census() -> Dict[str, Any]:
    ch = chain()
    rc = receipts()
    pk = packs()
    rg = registers()
    dl = delivery()
    findings = []
    if ch.get("floor_head_matches") is False:
        findings.append("floor REPO-HEAD.txt does not match the checked-out commit")
    if ch.get("working_tree_clean") is False:
        findings.append("repo working tree is dirty")
    if rc["parity"]["verdict"] != "RECEIPT PARITY CLEAN":
        findings.append(rc["parity"]["verdict"])
    if rg["verdict"] != "REGISTRY PLANES IN SYNC":
        findings.append(rg["verdict"] + " (" + ", ".join(rg["only_first"][:4]) + ")")
    return {
        "schema": SCHEMA,
        "lane": "AUDIT",
        "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "counts": {
            "commits": ch["commit_count_shown"],
            "receipts_working": rc["working_floor"]["count"],
            "receipts_delivery": rc["delivery_floor"]["count"],
            "receipt_parity_common": rc["parity"]["common"],
            "registers_common": rg["common"],
            "delivery_entries": dl["entries"] or 0,
            "findings": len(findings),
        },
        "verdict": "AUDIT CLEAN" if not findings else "AUDIT FINDINGS: " + "; ".join(findings),
        "findings": findings,
        "chain": ch, "receipts": rc, "packs": pk, "registers": rg, "delivery": dl,
        "draft_only": True,
        "mutating": False,
        "note": ("read-only parity audit: repo head vs floor head, receipt md5s both sides, "
                 "registry planes diff, pack lineage"),
        "attribution": ATTR,
    }


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "AUDIT", "http": 403, "status": "hitl_required",
        "detail": ("signing an audit line requires a named signer and a ledger row; this "
                   "surface only checks what already exists"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/audit")
def api_audit():
    return census()


@router.get("/api/audit/chain")
def api_audit_chain():
    d = chain()
    d.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return d


@router.get("/api/audit/receipts")
def api_audit_receipts():
    d = receipts()
    d.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return d


@router.get("/api/audit/packs")
def api_audit_packs():
    d = packs()
    d.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return d


@router.get("/api/audit/registers")
def api_audit_registers():
    d = registers()
    d.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return d


@router.post("/api/audit/sign")
def api_audit_sign():
    return refused()


if __name__ == "__main__":
    print(json.dumps(census(), indent=1)[:1500])
