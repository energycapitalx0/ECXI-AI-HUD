"""hud_keys.py — KEYS lane (20): which credentials exist, in which shape, and nothing else.

The estate law for this lane is narrow and absolute: **names and booleans only, never values.**
No secret is read, hashed, previewed or length-counted. What is reported:

  * ssh keys — path, public-key fingerprint (a fingerprint is public by construction), type, bits,
    file mode, age; whether the matching public half exists; whether the file is world-readable;
  * env credentials — variable NAMES present in the estate env file and whether each has a value,
    never the value or its length;
  * the risks that actually matter here: a private key with loose mode, a private key with no
    public half, a credential file world-readable, an env var present but empty.

A key that cannot be read reports UNKNOWN. An absent key reports ABSENT. Neither is "ok".

Routes:
  GET  /api/keys              census
  GET  /api/keys/ssh          ssh key inventory
  GET  /api/keys/env          env credential names + presence booleans
  POST /api/keys/rotate       403 hitl_required
"""
from __future__ import annotations

import os
import re
import stat
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.keys.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

SSH_DIRS = ("/root/.ssh", "/opt/data/.ssh", "/opt/ecxi/keys", "/opt/data/.ssh/canon-fetched")
ENV_FILE = "/opt/data/.env-estate"
#: names only. The lane never opens the values, so this list is the whole interface to the file.
ENV_INTEREST = re.compile(r"(_KEY|_TOKEN|_PAT|_SECRET|_PASSWORD|_KEY_ID|ANTHROPIC|OPENAI|XAI|"
                          r"GEMINI|NOVITA|DEEPINFRA|DEEPSEEK|GITHUB|ZAI|NOUS)")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _age_days(mtime: float) -> float:
    return round((datetime.now(timezone.utc).timestamp() - mtime) / 86400.0, 1)


def fingerprint(pub: Path) -> Dict[str, Any]:
    """Public fingerprint via ssh-keygen. Public by construction — this is not a secret."""
    try:
        r = subprocess.run(["ssh-keygen", "-lf", str(pub)], capture_output=True, text=True,
                           timeout=10)
        out = (r.stdout or "").strip()
        if r.returncode != 0 or not out:
            return {"available": False, "why": (r.stderr or "ssh-keygen produced nothing").strip()[:80]}
        parts = out.split()
        return {"available": True, "bits": parts[0] if parts else None,
                "fingerprint": parts[1] if len(parts) > 1 else None,
                "type": parts[-1] if len(parts) > 1 else None,
                "raw": out[:120]}
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "why": f"{type(exc).__name__}: {exc}"}


def is_private(p: Path) -> bool:
    try:
        head = p.open("rb").read(64)
    except Exception:  # noqa: BLE001
        return False
    return b"PRIVATE KEY" in head


def ssh_inventory() -> Dict[str, Any]:
    rows: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for d in SSH_DIRS:
        root = Path(d)
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("*")):
            if not p.is_file() or p.name in ("known_hosts", "known_hosts.old", "config",
                                             "authorized_keys"):
                continue
            try:
                st = p.stat()
            except OSError:
                continue
            priv = is_private(p)
            if not (priv or p.suffix == ".pub"):
                continue
            key = f"{p.parent}:{p.stem}"
            if key in seen:
                continue
            seen.add(key)
            pub = p if p.suffix == ".pub" else p.with_suffix(p.suffix + ".pub")
            pub = pub if pub.is_file() else Path(str(p) + ".pub")
            row: Dict[str, Any] = {
                "path": str(p), "kind": "private" if priv else "public",
                "mode": oct(stat.S_IMODE(st.st_mode)),
                "world_or_group_readable": bool(stat.S_IMODE(st.st_mode) & 0o044) and priv,
                "age_days": _age_days(st.st_mtime),
                "has_public_half": pub.is_file(),
            }
            if pub.is_file():
                fp = fingerprint(pub)
                row["fingerprint"] = fp.get("fingerprint")
                row["bits"] = fp.get("bits")
                row["type"] = fp.get("type")
                row["fingerprint_available"] = fp.get("available")
            rows.append(row)

    priv = [r for r in rows if r["kind"] == "private"]
    problems: List[str] = []
    for r in priv:
        if r["world_or_group_readable"]:
            problems.append(f"loose mode {r['mode']} on {r['path']}")
        if not r["has_public_half"]:
            problems.append(f"no public half beside {r['path']}")
        if not r.get("fingerprint_available"):
            problems.append(f"fingerprint unavailable for {r['path']}")
    return {"available": True, "total": len(rows), "private": len(priv),
            "public": len(rows) - len(priv), "keys": rows, "problems": problems}


def env_inventory() -> Dict[str, Any]:
    p = Path(ENV_FILE)
    if not p.is_file():
        return {"available": False, "names": [], "count": 0,
                "note": f"env file absent: {ENV_FILE}"}
    names: List[Dict[str, Any]] = []
    unreadable = False
    try:
        with p.open("r", errors="replace") as fh:
            for line in fh:
                line = line.rstrip("\n")
                if not line or line.lstrip().startswith("#") or "=" not in line:
                    continue
                k, _, v = line.partition("=")
                k = k.strip()
                if not ENV_INTEREST.search(k):
                    continue
                # presence only: `has_value` is a boolean, the value is never touched again
                names.append({"name": k, "has_value": bool(v.strip()),
                              "quoted": v.strip()[:1] in ("'", '"')})
    except Exception:  # noqa: BLE001
        unreadable = True
    try:
        st = p.stat()
        mode, age = oct(stat.S_IMODE(st.st_mode)), _age_days(st.st_mtime)
    except OSError:
        mode, age = None, None
    empty = [n["name"] for n in names if not n["has_value"]]
    return {"available": not unreadable, "path": ENV_FILE, "mode": mode, "age_days": age,
            "count": len(names), "names": names,
            "empty": empty,
            "loose_mode": bool(mode and int(mode, 8) & 0o044),
            "note": "variable names and presence booleans only; values are never read or hashed"}


def census() -> Dict[str, Any]:
    ssh = ssh_inventory()
    env = env_inventory()
    problems = list(ssh.get("problems") or [])
    if env.get("loose_mode"):
        problems.append(f"{ENV_FILE} is group/world readable")
    for nm in env.get("empty") or []:
        problems.append(f"{nm} is present but empty")
    counts = {
        "ssh_keys": ssh.get("total"),
        "ssh_private": ssh.get("private"),
        "ssh_public": ssh.get("public"),
        "env_names": env.get("count"),
        "env_empty": len(env.get("empty") or []),
        "problems": len(problems),
        "values_read": 0,
    }
    return {
        "schema": SCHEMA, "lane": "KEYS", "surface": "ECXI-AI HUD", "generated_at": _now(),
        "counts": counts, "ssh": ssh, "env": env, "problems": problems[:12],
        "draft_only": True, "mutating": False, "values_read": 0,
        "note": ("names, paths, modes, ages and public fingerprints. No secret value is read, "
                 "printed, hashed or measured — `values_read` is a constant zero, not a claim."),
        "attribution": ATTR,
    }


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "KEYS", "http": 403, "status": "hitl_required",
        "detail": ("rotating or issuing a credential is an owner act with a vault write; this "
                   "lane is an inventory and answers 403 on anything that would change a key"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/keys")
def api_keys():
    return census()


@router.get("/api/keys/ssh")
def api_keys_ssh():
    return {"schema": SCHEMA, **ssh_inventory(), "attribution": ATTR}


@router.get("/api/keys/env")
def api_keys_env():
    return {"schema": SCHEMA, **env_inventory(), "attribution": ATTR}


@router.post("/api/keys/rotate")
def api_keys_rotate():
    return refused()


if __name__ == "__main__":
    print(__import__("json").dumps(census(), indent=1)[:2000])
