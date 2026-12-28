"""hud_kali.py — KALI toolchain surface for the ECXI-AI HUD (draft-only).

First lane of the ECXI-AI UI wiring. It answers three questions honestly:

  * what Kali security tooling this seat actually has (presence probed with
    ``shutil.which``, versions only when explicitly asked),
  * which toolset manifest it is reading and how many tools that manifest lists,
  * what it will NOT do: no scan execution, no target input, no live verdict.

Envelope law (estate): every payload carries ``draft_only: true``,
``active_scan_enabled: false`` and ``live_scan: false``. A scan request is
refused with 403 ``hitl_required`` — that refusal is a feature, not a bug;
never turn it into a 200.

Routes (mounted by server.py, also mountable standalone for tests):
  GET  /api/kali                 census
  GET  /api/kali/tool/<name>     one tool
  GET  /api/kali/manifest        manifest identity + categories
  POST /api/kali/scan            403 hitl_required (always)
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.kali.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

# Manifest of record candidates, most specific first.
MANIFEST_CANDIDATES = (
    "/root/hermes-hudui/kali-on-ubuntu/kalitools.txt",
    "/opt/data/ECXI-AI-HUD/kali-on-ubuntu/kalitools.txt",
    "/opt/ecxi/kali-on-ubuntu/kalitools.txt",
)

# Core set of record — the four the enterprise2027 kali_adapter binds, plus the
# locally-verified extras. Presence is always probed, never assumed.
CORE = (
    ("nmap", "network_recon", ["nmap", "--version"]),
    ("nikto", "web_audit", ["nikto", "-Version"]),
    ("sqlmap", "sqli_audit", ["sqlmap", "--version"]),
    ("msfconsole", "exploit_framework", ["msfconsole", "--version"]),
    ("hydra", "credential_audit", ["hydra", "-h"]),
    ("aircrack-ng", "wireless", ["aircrack-ng", "--help"]),
)

CATEGORY_OF = {
    "nmap": "network_recon", "masscan": "network_recon", "zmap": "network_recon",
    "netdiscover": "network_recon", "arp-scan": "network_recon", "p0f": "network_recon",
    "dmitry": "network_recon", "ike-scan": "network_recon", "0trace": "network_recon",
    "ipv6toolkit": "network_recon",
    "nikto": "web_audit", "wpscan": "web_audit", "whatweb": "web_audit",
    "sqlmap": "sqli_audit", "jsql": "sqli_audit",
    "msfconsole": "exploit_framework", "msfvenom": "exploit_framework",
    "exploitdb": "exploit_framework", "searchsploit": "exploit_framework",
    "hydra": "credential_audit", "medusa": "credential_audit", "john": "credential_audit",
    "hashcat": "credential_audit",
    "aircrack-ng": "wireless", "reaver": "wireless", "kismet": "wireless",
    "dnsenum": "dns_recon", "dnsmap": "dns_recon", "dnsrecon": "dns_recon",
    "dnstracer": "dns_recon", "dnswalk": "dns_recon", "fierce": "dns_recon",
    "recon-ng": "osint", "spiderfoot": "osint", "maltego": "osint",
    "legion": "osint", "ace": "osint", "twofi": "osint",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def manifest_path() -> Optional[str]:
    env = os.environ.get("ECXI_KALI_MANIFEST")
    for cand in ((env,) if env else ()) + MANIFEST_CANDIDATES:
        p = Path(cand)
        if p.is_file():
            return str(p)
    return None


def manifest_tools() -> List[str]:
    p = manifest_path()
    if not p:
        return []
    out: List[str] = []
    seen = set()
    for line in Path(p).read_text(errors="replace").splitlines():
        name = line.strip()
        if not name or name.startswith("#") or name in seen:
            continue
        seen.add(name)
        out.append(name)
    return out


def _probe_version(cmd: List[str], timeout_s: int = 8) -> str:
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s, check=False)
        for ln in (res.stdout or res.stderr or "").splitlines():
            ln = " ".join(ln.split())
            if ln and any(ch.isdigit() for ch in ln):
                return ln[:160]
        return f"rc={res.returncode}"
    except Exception as exc:  # noqa: BLE001 - a probe failure is data, not a crash
        return f"probe_error:{type(exc).__name__}"


def _entry(name: str, category: Optional[str] = None,
           version_cmd: Optional[List[str]] = None, probe_version: bool = False) -> Dict[str, Any]:
    path = shutil.which(name)
    row: Dict[str, Any] = {
        "name": name,
        "category": category or CATEGORY_OF.get(name, "uncategorised"),
        "state": "PRESENT" if path else "MISSING",
        "path": path,
        "version": None,
    }
    if path and probe_version and version_cmd:
        row["version"] = _probe_version(version_cmd)
    return row


def census(probe_versions: bool = False) -> Dict[str, Any]:
    """Full KALI lanes payload. Presence always probed; versions opt-in."""
    core_names = {c[0] for c in CORE}
    rows: List[Dict[str, Any]] = []
    for name, cat, cmd in CORE:
        rows.append(_entry(name, cat, cmd, probe_versions))

    listed = [t for t in manifest_tools() if t not in core_names]
    for name in listed:
        rows.append(_entry(name, None, None, False))

    by_cat: Dict[str, Dict[str, int]] = {}
    for r in rows:
        b = by_cat.setdefault(r["category"], {"present": 0, "missing": 0, "total": 0})
        b["total"] += 1
        b["present" if r["state"] == "PRESENT" else "missing"] += 1

    present = sum(1 for r in rows if r["state"] == "PRESENT")
    return {
        "schema": SCHEMA,
        "lane": "KALI",
        "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "manifest": {
            "path": manifest_path(),
            "tools_listed": len(manifest_tools()),
            "source": "kali-on-ubuntu/kalitools.txt" if manifest_path() else None,
        },
        "core": [c[0] for c in CORE],
        "counts": {"present": present, "total": len(rows),
                   "missing": len(rows) - present},
        "categories": dict(sorted(by_cat.items())),
        "tools": rows,
        "draft_only": True,
        "active_scan_enabled": False,
        "live_scan": False,
        "note": ("inventory only \u2014 no target input, no scan execution, "
                 "no live verdict; presence is shutil.which on this seat"),
        "attribution": ATTR,
    }


def tool(name: str, probe_version: bool = True) -> Optional[Dict[str, Any]]:
    for n, cat, cmd in CORE:
        if n == name:
            return _entry(n, cat, cmd, probe_version)
    if name in manifest_tools():
        return _entry(name, None, None, False)
    return None


def refused(reason: str = "hitl_required") -> JSONResponse:
    return JSONResponse(
        status_code=403,
        content={
            "schema": SCHEMA,
            "lane": "KALI",
            "http": 403,
            "status": reason,
            "draft_only": True,
            "active_scan_enabled": False,
            "live_scan": False,
            "detail": ("scan execution requires an owner HITL grant; this surface is "
                       "inventory-only and refuses by design"),
            "attribution": ATTR,
        },
    )


router = APIRouter()


@router.get("/api/kali")
def api_kali(probe: int = 0):
    return census(probe_versions=bool(probe))


@router.get("/api/kali/manifest")
def api_kali_manifest():
    tools = manifest_tools()
    cats: Dict[str, int] = {}
    for t in tools:
        c = CATEGORY_OF.get(t, "uncategorised")
        cats[c] = cats.get(c, 0) + 1
    return {
        "schema": SCHEMA,
        "manifest_path": manifest_path(),
        "tools_listed": len(tools),
        "unique_listed": len(set(tools)),
        "categories": dict(sorted(cats.items())),
        "draft_only": True,
        "attribution": ATTR,
    }


@router.get("/api/kali/tool/{name}")
def api_kali_tool(name: str, probe: int = 1):
    row = tool(name, probe_version=bool(probe))
    if row is None:
        return JSONResponse(status_code=404, content={
            "schema": SCHEMA, "status": "unknown_tool", "tool": name,
            "draft_only": True, "attribution": ATTR})
    row.update({"schema": SCHEMA, "draft_only": True,
                "active_scan_enabled": False, "attribution": ATTR})
    return row


@router.post("/api/kali/scan")
def api_kali_scan():
    return refused()


if __name__ == "__main__":  # tiny standalone probe, no server needed
    print(json.dumps(census(), indent=1)[:1200])
