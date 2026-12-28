"""hud_skills.py — SKILLS canon lane for the ECXI-AI HUD (census + drift, no mutation).

Lane 5 of the ECXI-AI UI wiring. Panel 08 in the HUD already lists what the *runtime*
reports as loaded; this lane answers a different question: **does the canon on this seat
match the registry of record, and if not, which skills drifted?**

  * canon  — every `SKILL.md` under the skills root: name, category, md5, size, whether it
             ships `references/` or `scripts/`, description.
  * registry — the `ESTATE-SKILLS-TOOLS-CAPS-REGISTRY-*.json` of record: pack name + md5,
             declared skill count, lane histogram, laws.
  * drift  — declared-but-absent, present-but-undeclared, and md5 mismatches.
  * tools/caps — the index counts the pack carries.

No mutation: `POST /api/skills/install` answers 403 `hitl_required`. Reading is cheap —
171 `SKILL.md` files are hashed on each census.

Routes:
  GET  /api/skills                 census: canon counts, lanes, registry identity, drift, tools/caps
  GET  /api/skills/list            full list (+ ?category= & ?q= filters)
  GET  /api/skills/drift           drift detail only
  GET  /api/skills/registry        registry of record
  GET  /api/skills/skill/{name}    one skill (frontmatter + hash + child files)
  POST /api/skills/install         403 hitl_required (always)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.skills.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

ROOT_CANDIDATES = (
    "/root/.hermes/skills",
    "/opt/ecxi/hermes-dualuse/home/skills",
)
REGISTRY_GLOBS = (
    "/root/.hermes/registries/ESTATE-SKILLS-TOOLS-CAPS-REGISTRY-*.json",
    "/opt/ecxi/estate-sync/registries/ESTATE-SKILLS-TOOLS-CAPS-REGISTRY-*.json",
)
TOOLS_INDEX = ("/root/.hermes/registries/TOOLS-INDEX-20261227.json",)
CAPS_INDEX = ("/root/.hermes/registries/CAPABILITIES-INDEX-20261227.json",)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def skills_root() -> Optional[Path]:
    env = os.environ.get("ECXI_SKILLS_ROOT")
    for p in ((env,) if env else ()) + ROOT_CANDIDATES:
        if p and Path(p).is_dir():
            return Path(p)
    return None


def _md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()


def _front(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not text.startswith("---"):
        return out
    end = text.find("\n---", 3)
    if end == -1:
        return out
    for line in text[3:end].splitlines():
        if ":" in line and not line.startswith((" ", "\t", "#")):
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip().strip("'\"")
    return out


def canon() -> List[Dict[str, Any]]:
    root = skills_root()
    if root is None:
        return []
    rows: List[Dict[str, Any]] = []
    for p in sorted(root.rglob("SKILL.md")):
        if ".archive" in p.parts or "__pycache__" in p.parts:
            continue
        rel = p.relative_to(root).as_posix()
        parts = rel.split("/")
        name = parts[-2] if len(parts) >= 2 else p.parent.name
        category = parts[0] if len(parts) >= 3 else ("(root)" if len(parts) == 2 else "(top)")
        text = p.read_text(errors="replace")
        fm = _front(text)
        d = p.parent
        rows.append({
            "name": fm.get("name") or name,
            "dir_name": name,
            "category": category,
            "path": rel,
            "md5": _md5(p),
            "bytes": p.stat().st_size,
            "description": (fm.get("description") or "")[:140],
            "has_references": (d / "references").is_dir(),
            "has_scripts": (d / "scripts").is_dir(),
            "has_templates": (d / "templates").is_dir(),
            "child_files": sum(1 for x in d.rglob("*") if x.is_file()) - 1,
        })
    return rows


def registry_path() -> Optional[Path]:
    best = None
    for pat in REGISTRY_GLOBS:
        for p in Path("/").glob(pat.lstrip("/")):
            if p.is_file() and (best is None or p.stat().st_mtime > best.stat().st_mtime):
                best = p
    return best


def registry() -> Dict[str, Any]:
    p = registry_path()
    if p is None:
        return {"path": None, "skills_declared": 0, "lanes": {}, "pack": None}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"path": str(p), "error": f"{type(exc).__name__}", "skills_declared": 0}
    return {
        "path": str(p),
        "md5": _md5(p),
        "series": d.get("series"),
        "seat": d.get("seat"),
        "pack": d.get("pack"),
        "pack_md5": d.get("pack_md5"),
        "supersedes": d.get("supersedes"),
        "skills_declared": d.get("skill_md_count") or len(d.get("skills") or []),
        "lanes": d.get("lanes") or {},
        "laws": d.get("laws") or {},
        "skills": d.get("skills") or [],
    }


def duplicates() -> Dict[str, List[str]]:
    """Skill names declared by more than one directory — one copy shadows the other."""
    seen: Dict[str, List[str]] = {}
    for r in canon():
        seen.setdefault(r["name"], []).append(r["path"])
    return {k: v for k, v in sorted(seen.items()) if len(v) > 1}


def drift() -> Dict[str, Any]:
    reg = registry()
    declared = {s["path"]: s.get("md5") for s in reg.get("skills", []) if s.get("path")}
    on_disk = {r["path"]: r["md5"] for r in canon()}
    missing = sorted(set(declared) - set(on_disk))
    undeclared = sorted(set(on_disk) - set(declared))
    mismatch = sorted(k for k in (set(declared) & set(on_disk))
                      if declared[k] and declared[k] != on_disk[k])
    return {
        "declared_n": len(declared),
        "on_disk_n": len(on_disk),
        "missing_on_disk": missing[:50],
        "not_in_registry": undeclared[:50],
        "md5_mismatch": mismatch[:50],
        "counts": {"missing_on_disk": len(missing), "not_in_registry": len(undeclared),
                   "md5_mismatch": len(mismatch)},
        "clean": not (missing or undeclared or mismatch),
        "note": ("a skill body edited after the pack was cut shows as md5_mismatch; "
                 "re-cut the pack rather than re-stamping the registry"),
    }


def _index_counts(paths) -> Optional[Dict[str, Any]]:
    for p in paths:
        if Path(p).is_file():
            try:
                d = json.loads(Path(p).read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                return {"path": p, "error": "unreadable"}
            counts = {k: len(v) for k, v in d.items() if isinstance(v, (list, dict))}
            return {"path": p, "counts": counts, "md5": _md5(Path(p))}
    return None


def census() -> Dict[str, Any]:
    rows = canon()
    lanes = Counter(r["category"] for r in rows)
    reg = registry()
    dr = drift()
    root = skills_root()
    return {
        "schema": SCHEMA,
        "lane": "SKILLS",
        "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "root": str(root) if root else None,
        "counts": {
            "skills": len(rows),
            "lanes": len(lanes),
            "with_references": sum(1 for r in rows if r["has_references"]),
            "with_scripts": sum(1 for r in rows if r["has_scripts"]),
            "child_files": sum(r["child_files"] for r in rows),
            "declared": reg.get("skills_declared") or 0,
            "duplicates": len(duplicates()),
        },
        "lanes": dict(sorted(lanes.items(), key=lambda kv: (-kv[1], kv[0]))),
        "registry": {k: reg.get(k) for k in ("path", "md5", "series", "seat", "pack",
                                            "pack_md5", "skills_declared", "laws")},
        "drift": dr,
        "duplicates": duplicates(),
        "tools": _index_counts(TOOLS_INDEX),
        "capabilities": _index_counts(CAPS_INDEX),
        "draft_only": True,
        "mutating": False,
        "note": "canon census + registry drift; panel 08 shows the runtime's own loaded list",
        "attribution": ATTR,
    }


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "SKILLS", "http": 403, "status": "hitl_required",
        "detail": ("installing, editing or removing a skill is a canon mutation: it needs an "
                   "owner order, a pack re-cut and a registry re-stamp"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/skills")
def api_skills():
    return census()


@router.get("/api/skills/list")
def api_skills_list(category: str = "", q: str = ""):
    rows = canon()
    if category:
        rows = [r for r in rows if r["category"] == category]
    if q:
        needle = q.lower()
        rows = [r for r in rows if needle in r["name"].lower()
                or needle in r["description"].lower()]
    return {"schema": SCHEMA, "count": len(rows), "skills": rows,
            "draft_only": True, "attribution": ATTR}


@router.get("/api/skills/drift")
def api_skills_drift():
    d = drift()
    d.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return d


@router.get("/api/skills/registry")
def api_skills_registry():
    r = registry()
    r["skills"] = r.get("skills", [])[:200]
    r.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return r


@router.get("/api/skills/skill/{name}")
def api_skills_skill(name: str):
    rows = canon()
    hit = [r for r in rows if name in (r["name"], r["dir_name"], r["path"])]
    if not hit:
        return JSONResponse(status_code=404, content={
            "schema": SCHEMA, "status": "unknown_skill", "skill": name[:80],
            "draft_only": True, "attribution": ATTR})
    return {**hit[0], "schema": SCHEMA, "draft_only": True, "attribution": ATTR}


@router.post("/api/skills/install")
def api_skills_install():
    return refused()


if __name__ == "__main__":
    print(json.dumps(census(), indent=1)[:1800])
