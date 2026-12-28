"""hud_maltego.py — Maltego / OSINT lane for the ECXI-AI HUD (dualuse research|audit).

Lane 3 of the ECXI-AI UI wiring. Dualuse is fixed by order to **research|audit**: the
lane models passive, lawful open-source intelligence over estate registers and public
sources. It is not an offensive lane, and the payload says so.

What it renders: the estate's declared OSINT classes (from `estate-bind/OSINT-CLASSES.json`),
the passive entity/transform graph model, the tool presence on this seat, and the
methodology's confidence machinery (TENTATIVE / FIRM / CONFIRMED + rule of three).

What it will not do: run a transform, query a target, or touch a person/email entity
without a lawful order. `POST /api/maltego/transform` answers 403 `lawful_order_required`
and names what is missing. The graph is **declared, not populated** — no live OSINT is
performed from this seat, and the payload never claims otherwise.

Routes:
  GET  /api/maltego              census: policy, classes, tools, sources, counts
  GET  /api/maltego/classes      the OSINT classes of record
  GET  /api/maltego/graph        entity + transform model (declared, passive-only)
  POST /api/maltego/transform    403 lawful_order_required (always)
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.maltego.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

CLASS_SOURCES = (
    "/opt/data/github-energycapitalx0/ECXI-AI-HUD/estate-bind/OSINT-CLASSES.json",
    "/opt/data/github-energycapitalx0/ECXI/estate-bind/OSINT-CLASSES.json",
)
METHOD_SOURCES = (
    "/opt/data/github-energycapitalx0/thire/skills/osint-methodology/SKILL.md",
)
MANIFESTS = (
    "/root/hermes-hudui/kali-on-ubuntu/kalitools.txt",
    "/opt/data/ECXI-AI-HUD/kali-on-ubuntu/kalitools.txt",
)

# Dualuse is fixed by order (2026-12-28): research and audit only.
POLICY = {
    "dualuse": ["research", "audit"],
    "dualuse_excluded": ["offensive", "active_probe", "covert_surveillance",
                         "private_credential_capture"],
    "lawful_only": True,
    "cap_suppress": True,
    "passive_only": True,
    "pii_requires_order": True,
    "transform_hitl": True,
    "graph_populated": False,
}

OSINT_TOOLS = ("maltego", "spiderfoot", "recon-ng", "theharvester", "sherlock",
               "holehe", "amass", "assetfinder", "subfinder", "whois", "dig")

CONFIDENCE = (
    {"level": "TENTATIVE", "meaning": "plausible from indirect evidence; unverified",
     "example": "single passive source, inferred email pattern, shared favicon"},
    {"level": "FIRM", "meaning": "directly observed but uncorroborated",
     "example": "subdomain resolves, CT-log entry, banner returned"},
    {"level": "CONFIRMED", "meaning": "multiple independent corroborations or direct verification",
     "example": "read-only validator returns 200 with documented scope"},
)

# Declared entity model. `pii: true` entities are refused without a lawful order.
ENTITIES = (
    {"type": "domain", "pii": False, "note": "registered domain / apex"},
    {"type": "subdomain", "pii": False, "note": "DNS name under an in-scope apex"},
    {"type": "ip", "pii": False, "note": "A/AAAA record target"},
    {"type": "netblock", "pii": False, "note": "CIDR owning an in-scope IP"},
    {"type": "asn", "pii": False, "note": "autonomous system of a netblock"},
    {"type": "certificate", "pii": False, "note": "CT-log certificate / SAN set"},
    {"type": "organization", "pii": False, "note": "legal entity from public registries"},
    {"type": "url", "pii": False, "note": "published URL on an in-scope host"},
    {"type": "email", "pii": True, "note": "only under a lawful order, data-minimised"},
    {"type": "person", "pii": True, "note": "only under a lawful order, data-minimised"},
)

# Declared transforms — every one passive, every one draft.
TRANSFORMS = (
    {"id": "T-domain-to-subdomain-ct", "from": "domain", "to": "subdomain",
     "source": "certificate transparency logs", "passive": True},
    {"id": "T-subdomain-to-ip", "from": "subdomain", "to": "ip",
     "source": "passive DNS", "passive": True},
    {"id": "T-ip-to-netblock", "from": "ip", "to": "netblock",
     "source": "WHOIS / RIR delegation", "passive": True},
    {"id": "T-netblock-to-asn", "from": "netblock", "to": "asn",
     "source": "RIR + BGP registry", "passive": True},
    {"id": "T-domain-to-certificate", "from": "domain", "to": "certificate",
     "source": "CT logs (SAN set)", "passive": True},
    {"id": "T-organization-to-domain", "from": "organization", "to": "domain",
     "source": "public company registries", "passive": True},
    {"id": "T-domain-to-url", "from": "domain", "to": "url",
     "source": "published sitemap / archive index", "passive": True},
    {"id": "T-domain-to-email", "from": "domain", "to": "email",
     "source": "published contact pages", "passive": True, "requires_order": True},
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _md5(p: Path) -> str:
    return hashlib.md5(p.read_bytes()).hexdigest()


def _first(paths) -> Optional[Path]:
    for p in paths:
        if Path(p).is_file():
            return Path(p)
    return None


def classes() -> Dict[str, Any]:
    p = _first(CLASS_SOURCES)
    if p is None:
        return {"source": None, "classes": [], "lawful_only": True, "cap_suppress": True,
                "note": "OSINT-CLASSES.json not found on this seat"}
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"source": str(p), "classes": [], "lawful_only": True,
                "note": f"unreadable: {type(exc).__name__}"}
    return {
        "source": str(p), "md5": _md5(p), "series": doc.get("series"),
        "lawful_only": bool(doc.get("lawful_only", True)),
        "cap_suppress": bool(doc.get("cap_suppress", True)),
        "oe": doc.get("oe"), "mo": doc.get("mo"),
        "classes": doc.get("classes", []),
    }


def methodology() -> Dict[str, Any]:
    p = _first(METHOD_SOURCES)
    if p is None:
        return {"path": None, "confidence": CONFIDENCE, "rule_of_three": True}
    text = p.read_text(errors="replace")
    return {
        "path": str(p), "md5": _md5(p), "lines": text.count("\n") + 1,
        "confidence": CONFIDENCE,
        "rule_of_three": "three independent weak signals, or one strong + one weak",
        "version": next((l.split(":", 1)[1].strip() for l in text.splitlines()
                         if l.startswith("version:")), None),
    }


def tools() -> List[Dict[str, Any]]:
    listed: List[str] = []
    for m in MANIFESTS:
        p = Path(m)
        if p.is_file():
            listed = [l.strip() for l in p.read_text(errors="replace").splitlines() if l.strip()]
            break
    names = [n for n in OSINT_TOOLS if (not listed or n in listed or n in ("whois", "dig"))]
    rows = []
    for n in names:
        path = shutil.which(n)
        rows.append({"name": n, "state": "PRESENT" if path else "MISSING", "path": path})
    return rows


def graph() -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "object": "ECXI-OSINT-GRAPH-MODEL",
        "populated": False,
        "note": ("declared model of record \u2014 no live collection from this seat; "
                 "transforms are passive and draft, and a populated graph is produced "
                 "only inside an authorized engagement"),
        "entities": [dict(e) for e in ENTITIES],
        "transforms": [dict(t) for t in TRANSFORMS],
        "counts": {"entities": len(ENTITIES), "transforms": len(TRANSFORMS),
                   "pii_entities": sum(1 for e in ENTITIES if e["pii"]),
                   "passive_transforms": sum(1 for t in TRANSFORMS if t["passive"])},
        "draft_only": True,
        "attribution": ATTR,
    }


def census() -> Dict[str, Any]:
    cls = classes()
    meth = methodology()
    tls = tools()
    present = sum(1 for t in tls if t["state"] == "PRESENT")
    return {
        "schema": SCHEMA,
        "lane": "MALTEGO",
        "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "policy": POLICY,
        "classes": {"count": len(cls["classes"]), "lawful_only": cls["lawful_only"],
                    "cap_suppress": cls["cap_suppress"], "source": cls["source"],
                    "series": cls.get("series"), "oe": cls.get("oe")},
        "graph": graph()["counts"],
        "tools": tls,
        "counts": {"classes": len(cls["classes"]),
                   "entities": len(ENTITIES), "transforms": len(TRANSFORMS),
                   "tools_present": present, "tools_total": len(tls)},
        "methodology": {k: meth[k] for k in ("path", "md5", "lines", "version", "rule_of_three")},
        "confidence": CONFIDENCE,
        "draft_only": True,
        "active_scan_enabled": False,
        "live_scan": False,
        "note": ("dualuse research|audit \u2014 passive, lawful OSINT only; no transform "
                 "execution, no target input, no PII without a lawful order"),
        "attribution": ATTR,
    }


def refused(entity: str = "") -> JSONResponse:
    pii = any(e["pii"] and e["type"] == entity for e in ENTITIES)
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "MALTEGO", "http": 403,
        "status": "lawful_order_required",
        "dualuse": POLICY["dualuse"],
        "reason": ("OSINT transforms run only inside an authorized research|audit "
                   "engagement with a documented lawful basis"),
        "requires": ["written authorization or documented lawful basis (research|audit)",
                     "scope naming the exact in-scope asset",
                     "data-minimisation note for any PII entity",
                     "named operator"],
        "requested_entity": entity or None,
        "pii_entity_blocked": pii,
        "transform_hitl": True,
        "graph_populated": False,
        "draft_only": True,
        "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/maltego")
def api_maltego():
    return census()


@router.get("/api/maltego/classes")
def api_maltego_classes():
    c = classes()
    c.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return c


@router.get("/api/maltego/graph")
def api_maltego_graph():
    return graph()


@router.post("/api/maltego/transform")
def api_maltego_transform(payload: Optional[Dict[str, Any]] = None):
    entity = ""
    if isinstance(payload, dict):
        entity = str(payload.get("entity") or payload.get("from") or "")[:40]
    return refused(entity)


if __name__ == "__main__":
    print(json.dumps(census(), indent=1)[:1500])
