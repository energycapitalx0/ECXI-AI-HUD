"""hud_pentagi.py — PentAGI advisory lane for the ECXI-AI HUD (draft-only).

Lane 2 of the ECXI-AI UI wiring. CISO steer 2026-12-28: **KALI and PentAGI are in
scope for our native systems** — the `no_kali_pentagi` rule that guards the
upstream/Hermes-tree inventories (nothing shipped into those trees) does not apply
here. What still applies is the estate's advisory law, inherited verbatim from the
plan of record (ai/ecxi/oe/registers/20261227-pentagi-sqli-xss-advisory-plan.de.md):

    no scan commands · no payloads · no autonomous testing
    authorization gate REQUIRED before any test

So this surface renders the *plan*, the *gate checklist* and the *laws* — never a
payload, never a command, never an execution path. `POST /api/pentagi/run` answers
403 `hitl_required` with the outstanding gate list, by design.

Routes (mounted by server.py, also mountable standalone for tests):
  GET  /api/pentagi                census: plans, engagement, adapter, gates
  GET  /api/pentagi/gate           the authorization-gate checklist
  GET  /api/pentagi/plan/<id>      one plan: metadata + section headings only
  POST /api/pentagi/run            403 hitl_required (always)
"""
from __future__ import annotations

import hashlib
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.pentagi.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

# Roots of record. Override with ECXI_PENTAGI_ROOTS (colon-separated).
DEFAULT_ROOTS = (
    "/opt/data/github-energycapitalx0/ECXI/ai/ecxi/oe/registers",
    "/opt/data/github-energycapitalx0/ECXI/endpoints/bigsis/estate-edge-config/de",
    "/opt/data/github-energycapitalx0/ECXI/BIGSIS/endpoints/bigsis/estate-edge-config/de",
    "/opt/data/github-energycapitalx0/docs/estate/thire-cyberai-lab-adapters-20261226",
    "/opt/data/ECXI-AI-HUD/docs",
)
NAME_HINT = re.compile(r"(pentagi|pentest|advisory-plan|sqli|xss)", re.I)

# Lane policy inherited from the plan of record + the CISO steer.
POLICY = {
    "workflow": "pentagi-advisory",
    "collection": "PentAGI platform",
    "cue": "Advisory-Plan SQLi/XSS Staging (PentAGI-like) \u2014 draft only",
    "dualuse": "research|audit|internal|dualuse",
    "scan_licence": False,
    "execution_authorized": False,
    "autonomous_testing": False,
    "payloads_permitted": False,
    "hitl": True,
}

# The six gate rows every engagement needs before any test (from the plan of record).
GATE_ITEMS = (
    ("written_authorization_owner", "Schriftliche Autorisierung Systemeigent\u00fcmer"),
    ("exact_hosts_paths", "Genaue Staging-Hostnames/IPs/Pfade"),
    ("out_of_scope_assets", "Explizit out-of-scope Assets"),
    ("approved_window_rate_limits", "Genehmigtes Testfenster + Ratenbegrenzungen"),
    ("jurisdiction_contract", "Rechtsgerichtsbarkeit / Vertrag"),
    ("named_operator_stop_authority", "Benannter Operator mit Stop-Befugnis"),
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def roots() -> List[Path]:
    env = os.environ.get("ECXI_PENTAGI_ROOTS")
    raw = env.split(":") if env else DEFAULT_ROOTS
    return [Path(p) for p in raw if Path(p).is_dir()]


def _md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()


def discover() -> List[Dict[str, Any]]:
    """Every advisory/engagement artifact on this seat, de-duplicated by content md5."""
    seen: Dict[str, Dict[str, Any]] = {}
    for root in roots():
        for p in sorted(root.rglob("*")):
            if not p.is_file() or p.suffix.lower() not in (".md", ".py", ".json"):
                continue
            if not NAME_HINT.search(p.name):
                continue
            if "/__pycache__/" in str(p):
                continue
            try:
                digest = _md5(p)
            except OSError:
                continue
            if digest in seen:
                seen[digest].setdefault("also_at", []).append(str(p))
                continue
            kind = ("adapter" if p.suffix == ".py"
                    else "engagement" if "engagement" in p.name.lower()
                    else "plan" if p.suffix == ".md" else "register")
            seen[digest] = {
                "id": p.stem.replace("__", "-"),
                "kind": kind,
                "path": str(p),
                "name": p.name,
                "bytes": p.stat().st_size,
                "md5": digest,
            }
    return sorted(seen.values(), key=lambda r: (r["kind"], r["name"]))


def _h2s(path: Path) -> List[str]:
    heads = []
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("## "):
            t = line[3:].strip()
            if t and len(t) < 120:
                heads.append(t)
    return heads


def _kv_header(path: Path) -> Dict[str, str]:
    """The fenced key/value header of an engagement doc (status, engagement_id, ...)."""
    out: Dict[str, str] = {}
    inside = False
    for line in path.read_text(errors="replace").splitlines():
        s = line.strip()
        if s.startswith("```"):
            if inside:
                break
            inside = True
            continue
        if inside and s:
            parts = s.split(None, 1)
            if len(parts) == 2:
                out[parts[0].strip()] = parts[1].strip()
    return out


def plans() -> List[Dict[str, Any]]:
    out = []
    for row in discover():
        if row["kind"] != "plan":
            continue
        p = Path(row["path"])
        text = p.read_text(errors="replace")
        title = next((l.lstrip("# ").strip() for l in text.splitlines() if l.startswith("# ")),
                     row["name"])
        out.append({
            "id": row["id"], "name": row["name"], "title": title,
            "status": "draft-only",
            "landed": (re.search(r"\*\*Landed:\*\*\s*([^·\n]+)", text) or [None, None])[1],
            "authority": (re.search(r"\*\*Authority:\*\*\s*([^\n]+)", text) or [None, None])[1],
            "sections": _h2s(p),
            "path": row["path"], "md5": row["md5"], "bytes": row["bytes"],
            "also_at": row.get("also_at", []),
        })
    return out


def engagement() -> Optional[Dict[str, Any]]:
    for row in discover():
        if row["kind"] != "engagement":
            continue
        doc = _kv_header(Path(row["path"]))
        return {
            "id": row["id"], "name": row["name"],
            "engagement_id": doc.get("engagement_id"),
            "status": (doc.get("status") or "draft").split()[0].lower(),
            "header": doc,
            "path": row["path"], "md5": row["md5"],
        }
    return None


def adapter() -> Optional[Dict[str, Any]]:
    for row in discover():
        if row["kind"] != "adapter":
            continue
        return {"name": row["name"], "path": row["path"], "md5": row["md5"],
                "state": "PRESENT", "note": "importable only inside the THIRE lab tree "
                                            "(needs command_control); shown as inventory, never executed"}
    return None


def gate() -> Dict[str, Any]:
    eng = engagement()
    status = (eng or {}).get("status", "draft")
    return {
        "schema": SCHEMA,
        "engagement_id": (eng or {}).get("engagement_id"),
        "engagement_status": status,
        "items": [{"key": k, "label": label, "state": "OWNER TO CONFIRM"}
                  for k, label in GATE_ITEMS],
        "open_count": len(GATE_ITEMS),
        "gate_satisfied": False,
        "law": ("Nicht beginnen, bevor dokumentiert und genehmigt. "
                "\u201aUnsere Staging-App\u2018 gen\u00fcgt nicht."),
        "catalog_rule": "'our staging app' is not a scope \u2014 hostnames, paths, "
                        "exclusions, window, jurisdiction and a named operator are required",
        "draft_only": True,
        "attribution": ATTR,
    }


def census() -> Dict[str, Any]:
    rows = discover()
    pl = plans()
    eng = engagement()
    ad = adapter()
    by_kind: Dict[str, int] = {}
    for r in rows:
        by_kind[r["kind"]] = by_kind.get(r["kind"], 0) + 1
    return {
        "schema": SCHEMA,
        "lane": "PENTAGI",
        "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "scope": {
            "native_systems": "IN SCOPE (CISO steer 2026-12-28)",
            "upstream_hermes_trees": "excluded (no_kali_pentagi law remains for shipped trees)",
        },
        "counts": {"artifacts": len(rows), "plans": len(pl),
                   "engagement": 1 if eng else 0, "adapter": 1 if ad else 0,
                   "by_kind": dict(sorted(by_kind.items()))},
        "engagement": eng,
        "adapter": ad,
        "plans": pl,
        "policy": POLICY,
        "gates": {"scan_licence": False, "execution_authorized": False,
                  "hitl_required": True, "open_gate_items": len(GATE_ITEMS)},
        "draft_only": True,
        "active_scan_enabled": False,
        "live_scan": False,
        "note": ("advisory only \u2014 plans and gate state, no payloads, no commands, "
                 "no execution path"),
        "attribution": ATTR,
    }


def refused() -> JSONResponse:
    g = gate()
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "PENTAGI", "http": 403,
        "status": "hitl_required",
        "detail": ("PentAGI execution needs a signed engagement: every gate item "
                   "confirmed by the owner and an operator with stop authority named"),
        "open_gate_items": [i["key"] for i in g["items"]],
        "execution_authorized": False,
        "scan_licence": False,
        "draft_only": True,
        "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/pentagi")
def api_pentagi():
    return census()


@router.get("/api/pentagi/gate")
def api_pentagi_gate():
    return gate()


@router.get("/api/pentagi/plan/{pid}")
def api_pentagi_plan(pid: str):
    for p in plans():
        if pid in (p["id"], p["name"]):
            return {**p, "schema": SCHEMA, "draft_only": True,
                    "scan_licence": False, "execution_authorized": False,
                    "attribution": ATTR}
    return JSONResponse(status_code=404, content={
        "schema": SCHEMA, "status": "unknown_plan", "plan": pid,
        "draft_only": True, "attribution": ATTR})


@router.post("/api/pentagi/run")
def api_pentagi_run():
    return refused()


if __name__ == "__main__":
    import json
    print(json.dumps(census(), indent=1)[:1500])
