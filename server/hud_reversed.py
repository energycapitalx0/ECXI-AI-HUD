"""hud_reversed.py — REVERSED lane for the ECXI-AI HUD (property teardown, KALI pattern).

Lane 15. The KALI lane reports what is on the seat (tools present/missing, one documented 403);
this lane reports what a teardown measured about an **external public property** — surface,
corpus numbers, evidence-grade findings, dual-use gates — and answers the same single 403 on the
route that looks like an action.

It renders a **case register** that already exists on disk. It never probes the property, never
fetches, never writes.

State law:
  DRAFT — a register was found and rendered (the lane never touches the property itself)
  DARK  — no register on disk; it names the paths it looked in and renders nothing else, because
          an empty "0 findings" table reads as "nothing found" when the truth is "nothing read".

Routes:
  GET  /api/reversed             the active case
  GET  /api/reversed/cases       registers found on this seat
  GET  /api/reversed/doors       the capture contract (artifacts, refusals)
  POST /api/reversed/capture     403 hitl_required
"""
from __future__ import annotations

import glob
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.reversed.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

CANDIDATES = (
    os.environ.get("ECXI_REVERSED_CASE", ""),
    "/opt/data/ECXI-OSINT-*/REGISTER-*.json",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def registers() -> List[Path]:
    out: List[Path] = []
    for cand in CANDIDATES:
        if not cand:
            continue
        if any(c in cand for c in "*?["):
            out.extend(Path(p) for p in sorted(glob.glob(cand)))
        elif Path(cand).is_dir():
            out.extend(sorted(Path(cand).glob("REGISTER-*.json")))
        elif Path(cand).is_file():
            out.append(Path(cand))
    return out


def _read(p: Path) -> Optional[dict]:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    return d if isinstance(d, dict) else None


def cases() -> Dict[str, Any]:
    rows = []
    for p in registers():
        d = _read(p)
        if d is None:
            continue
        rows.append({"case_id": d.get("case_id"), "path": str(p),
                     "verdict": str(d.get("verdict") or "")[:160],
                     "captured_at": d.get("ts")})
    return {"schema": SCHEMA, "lane": "REVERSED", "cases": rows, "count": len(rows),
            "searched": [c for c in CANDIDATES if c], "draft_only": True, "attribution": ATTR}


def case(case_id: Optional[str] = None) -> Dict[str, Any]:
    for p in registers():
        d = _read(p)
        if d is None:
            continue
        if case_id and str(d.get("case_id")) != case_id:
            continue
        corpus = d.get("corpus") or {}
        dual = d.get("dualuse") or {}
        lawful = d.get("lawful_basis") or {}
        src = corpus.get("sources_per_record") or {}
        return {
            "schema": SCHEMA, "lane": "REVERSED", "state": "DRAFT",
            "state_reason": "rendered from a case register on disk; this lane never probes",
            "case_id": d.get("case_id"), "source": str(p), "captured_at": d.get("ts"),
            "verdict": d.get("verdict"),
            "lawful_basis": {
                "class": lawful.get("class", "public-index"),
                "active_probe": bool(lawful.get("active_probe", False)),
                "auth_attempts": int(lawful.get("auth_attempts", 0) or 0),
                "posts_to_site": int(lawful.get("posts_to_site", 0) or 0),
                "victim_hosts_touched": int(lawful.get("victim_hosts_touched", 0) or 0),
            },
            "registration": d.get("registration") or {},
            "corpus": {
                "records": corpus.get("records"),
                "ids": corpus.get("ids"),
                "missing_ids": corpus.get("missing_ids"),
                "missing_pct": corpus.get("missing_pct"),
                "levels": corpus.get("levels") or {},
                "sources_median": src.get("median"),
                "single_source_pct": src.get("single_pct"),
                "links": corpus.get("links"),
                "top_domains": corpus.get("top_domains") or [],
                "english_share_pct": corpus.get("english_share_pct"),
                "regions": corpus.get("regions") or {},
                "why_chars": corpus.get("why_chars") or {},
            },
            "findings": [{"n": i + 1, "text": str(f)} for i, f in enumerate(d.get("findings") or [])],
            "gates": list(dual.get("gates") or []),
            "dualuse": {"defensive": list(dual.get("defensive") or []),
                        "offensive_pathway": dual.get("offensive_pathway")},
            "operator_identity": (d.get("operator_identity") or {}).get("state", "UNSUPPORTED"),
            "artifacts": len(d.get("artifacts") or {}),
            "not_probed": list(d.get("not_probed") or []),
            "generated_at": _now(), "draft_only": True, "attribution": ATTR,
        }
    return {
        "schema": SCHEMA, "lane": "REVERSED", "state": "DARK",
        "state_reason": "no case register found on this seat",
        "searched": [c for c in CANDIDATES if c],
        "case_id": case_id, "findings": [], "corpus": {}, "gates": [], "dualuse": {},
        "generated_at": _now(), "draft_only": True, "attribution": ATTR,
    }


def doors() -> Dict[str, Any]:
    return {
        "schema": SCHEMA, "lane": "REVERSED",
        "contract": {
            "capture": "/opt/ecxi/offload/bin/offload_take.py accepts the bundle; the capture "
                       "itself is estate/bash/capture-reversed.sh in the ecxigwx estate tree",
            "artifacts": ["headers.txt", "routes.txt", "robots.txt", "sitemap.xml", "feed.xml",
                          "api-corpus.json", "dns.txt", "whois.txt", "ct.json", "wayback.txt",
                          "MANIFEST.md5"],
            "register": "REGISTER-<case-id>.json: lawful_basis, corpus, findings, dualuse.gates",
        },
        "refusals": [
            "no POST to the property (subscribe/analytics/contact) — that is a write",
            "no auth attempt and no origin probe behind the CDN",
            "no packets to any victim the property reports on",
        ],
        "draft_only": True, "attribution": ATTR, "generated_at": _now(),
    }


def census() -> Dict[str, Any]:
    active = case()
    allc = cases()
    c = active.get("corpus") or {}
    return {
        "schema": SCHEMA, "lane": "REVERSED", "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "counts": {
            "cases": allc["count"],
            "state": active.get("state"),
            "records": c.get("records"),
            "missing_pct": c.get("missing_pct"),
            "findings": len(active.get("findings") or []),
            "gates": len(active.get("gates") or []),
            "artifacts": active.get("artifacts") or 0,
        },
        "case": active, "cases": allc["cases"], "doors": doors()["contract"],
        "draft_only": True, "mutating": False,
        "note": ("property teardown rendered from a case register; the lane reads, it never probes "
                 "the publisher or the victims it reports on"),
        "attribution": ATTR,
    }


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "REVERSED", "http": 403, "status": "hitl_required",
        "detail": ("capturing a teardown is a runbook with an order and a lawful basis, not a "
                   "button: estate/bash/capture-reversed.sh <host> <case-id>"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/reversed")
def api_reversed():
    return census()


@router.get("/api/reversed/cases")
def api_reversed_cases():
    return cases()


@router.get("/api/reversed/doors")
def api_reversed_doors():
    return doors()


@router.post("/api/reversed/capture")
def api_reversed_capture():
    return refused()


if __name__ == "__main__":
    print(json.dumps(census(), indent=1)[:1500])
