"""hud_dashboard.py — DASHBOARD lane (14) and the deep cross-lane integrations.

The thirteen lanes so far each answer one question. This lane answers the questions that need
several lanes at once, and it is the only place in the HUD that does so:

  * rollup    — one status per lane (ok / warn / fail / unknown) with the reason, plus the KPIs
                that no single lane can produce (skills, arrays, nodes, HITL actions, alerts,
                services, commits, receipts).
  * matrix    — lane × dimension: read-only, gated, live-probed, source freshness.
  * timeline  — commits, receipts, packs and delivery tags merged chronologically: the estate's
                own record of what happened, newest first.
  * search    — federated term search across skills, RAG rows, approvals, receipts and commit
                subjects, reporting each source and its own method honestly.
  * drill     — `/api/dashboard/drill/{lane}`: that lane's census summary plus its cross-links
                (related alerts, gate state, hitl action, page, endpoints).
  * manifest  — `/api/dashboard/manifest`: machine-readable index of every lane (page, endpoints,
                status, source) so external consumers (cron, NAS, other agents) don't scrape HTML.

`POST /api/dashboard/export` answers 403 hitl_required: publishing the roll-up somewhere is an
order with a destination, not a button.

Routes:
  GET  /api/dashboard                      rollup + kpis + matrix + timeline head
  GET  /api/dashboard/matrix               lane × dimension
  GET  /api/dashboard/timeline             merged chronological events
  GET  /api/dashboard/search?q=&limit=     federated term search
  GET  /api/dashboard/drill/{lane}         one lane, with cross-links
  GET  /api/dashboard/manifest             machine-readable lane index
  POST /api/dashboard/export               403 hitl_required
"""
from __future__ import annotations

import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.dashboard.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

REPO = Path("/opt/data/github-energycapitalx0/ECXI-AI-HUD")
FLOOR = Path("/opt/data/ECXI-AI-KALI-UI-20261228")
DELIVERY = Path("/home/webb/20261228/84428")
SKILLS_REG = Path("/opt/data/ECXI-SKILLS-SYNC-20261228/"
                  "ESTATE-SKILLS-TOOLS-CAPS-REGISTRY-20261228.json")

# lane -> (module, page, api prefix, read_only)
LANES: Dict[str, tuple] = {
    "KALI": ("hud_kali", "/hud/kali.html", "/api/kali", True),
    "PENTAGI": ("hud_pentagi", "/hud/pentagi.html", "/api/pentagi", True),
    "MALTEGO": ("hud_maltego", "/hud/maltego.html", "/api/maltego", True),
    "ESTATE": ("hud_estate", "/hud/estate.html", "/api/estate", True),
    "SKILLS": ("hud_skills", "/hud/skills.html", "/api/skills", True),
    "MODELS": ("hud_models", "/hud/models.html", "/api/models", True),
    "RAG": ("hud_rag", "/hud/rag.html", "/api/rag", True),
    "GATES": ("hud_gates", "/hud/gates.html", "/api/gates", True),
    "OPS": ("hud_ops", "/hud/ops.html", "/api/ops", True),
    "APPROVALS": ("hud_approvals", "/hud/approvals.html", "/api/approvals", True),
    "AUDIT": ("hud_audit", "/hud/audit.html", "/api/audit", True),
    "OBSERVE": ("hud_observe", "/hud/observe.html", "/api/observe", True),
    "ALERTS": ("hud_alerts", "/hud/alerts.html", "/api/alerts", True),
    "REVERSED": ("hud_reversed", "/hud/reversed.html", "/api/reversed", True),
    "THIN": ("hud_thin", "/hud/thin.html", "/api/thin", True),
    "INCIDENTS": ("hud_incidents", "/hud/incidents.html", "/api/incidents", True),
    "INTEROP": ("hud_interop", "/hud/interop.html", "/api/interop", True),
    "OE": ("hud_oe", "/hud/oe.html", "/api/oe", True),
    "KEYS": ("hud_keys", "/hud/keys.html", "/api/keys", True),
    "SCHED": ("hud_sched", "/hud/sched.html", "/api/sched", True),
    "DELIVERY": ("hud_delivery", "/hud/delivery.html", "/api/delivery", True),
}

_CACHE: Dict[str, Any] = {"ts": 0.0, "rollup": None}
TTL = 120.0


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _census(modname: str) -> Optional[Dict[str, Any]]:
    try:
        return __import__(modname).census()
    except Exception:  # noqa: BLE001
        return None


# --- per-lane status: (state, reason) from that lane's own census ----------------------------

def _st_kali(c):
    if not c:
        return "unknown", "census unavailable"
    n = c["counts"]
    return ("ok" if n["present"] else "warn"), f"{n['present']}/{n['total']} tools present"


def _st_pentagi(c):
    if not c:
        return "unknown", "census unavailable"
    g = c.get("gates") or {}
    blocked = g.get("execution_authorized") is False
    items = g.get("open_gate_items")
    if items is None:
        items = len((c.get("plans") or []))
    return ("ok" if blocked else "fail"), (
        f"{items} open gate items · execution {'blocked' if blocked else 'OPEN'} "
        f"· hitl {g.get('hitl_required')}")


def _st_maltego(c):
    if not c:
        return "unknown", "census unavailable"
    pol = c.get("policy") or {}
    gr = c.get("graph") or {}
    passive = pol.get("passive_only")
    lawful = pol.get("lawful_only")
    return ("ok" if (passive and lawful) else "warn"), (
        f"{gr.get('entities')} entities · {gr.get('passive_transforms')} passive transforms "
        f"· lawful {lawful} · passive-only {passive}")


def _st_estate(c):
    if not c:
        return "unknown", "census unavailable"
    n = c["counts"]
    return ("ok" if n["nodes_reachable_key"] else "warn"), (
        f"{n['nodes']} nodes · {n['nodes_reachable_key']} keyed · {n['nodes_dark']} dark")


def _st_skills(c):
    if not c:
        return "unknown", "census unavailable"
    d = c.get("drift") or {}
    clean = d.get("clean")
    n = c["counts"]
    return ("ok" if clean else "warn"), f"{n['skills']} skills / {n['lanes']} lanes · drift {'clean' if clean else 'DIRTY'}"


def _st_models(c):
    if not c:
        return "unknown", "census unavailable"
    al = c.get("alignment") or {}
    aligned = al.get("seat_is_estate_branded")
    return ("ok" if aligned else "warn"), (
        f"seat {c['counts']['seat_provider']} · estate-branded: {aligned}")


def _st_rag(c):
    if not c:
        return "unknown", "census unavailable"
    n = c["counts"]
    return "ok", f"{n['arrays']} arrays · {n['rows_total']:,} rows"


def _st_gates(c):
    if not c:
        return "unknown", "census unavailable"
    n = c["counts"]
    return ("ok" if not n["lanes_open"] and not n["switches_on"] else "fail"), (
        f"{n['lanes_closed']}/{n['lanes']} closed · {n['switches_on']} switches on")


def _st_ops(c):
    if not c:
        return "unknown", "census unavailable"
    n = c["counts"]
    return ("fail" if n["services_failed"] else "ok"), (
        f"{n['services_running']} up / {n['services_failed']} failed · {n['containers']} containers")


def _st_approvals(c):
    if not c:
        return "unknown", "census unavailable"
    n = c["counts"]
    return ("warn" if n["ledger_missing_sha16"] or n["ledger_unknown_state"] else "ok"), (
        f"{n['hitl_actions']} HITL actions · ledger {n['ledger_active']} active / "
        f"{n['ledger_missing_sha16']} missing sha16")


def _st_audit(c):
    if not c:
        return "unknown", "census unavailable"
    n = c["counts"]
    return ("warn" if n["findings"] else "ok"), f"{n['findings']} finding(s) · {n['commits']} commits"


def _st_observe(c):
    if not c:
        return "unknown", "census unavailable"
    n = c["counts"]
    return ("warn" if not n["backends_live"] else "ok"), (
        f"{n['backends_live']}/{n['backends']} backends live · {n['public_listeners']} public listeners")


def _st_alerts(c):
    if not c:
        return "unknown", "census unavailable"
    n = c["counts"]
    worst = c.get("highest")
    return ("fail" if n["critical"] else ("warn" if n["firing"] else "ok")), (
        f"{n['firing']} firing · highest {worst}")


def _st_keys(c):
    if not c:
        return "unknown", "census unavailable"
    n = c.get("counts") or {}
    if n.get("problems"):
        return "warn", f"{n['problems']} key problem(s) · {n.get('ssh_private')} private keys"
    return "ok", (f"{n.get('ssh_private')} private / {n.get('ssh_public')} public · "
                  f"{n.get('env_names')} env names · values read 0")


def _st_sched(c):
    if not c:
        return "unknown", "census unavailable"
    n = c.get("counts") or {}
    if n.get("failing"):
        return "fail", f"{n['failing']} job(s) failing"
    return "ok", (f"{n.get('jobs')} jobs · {n.get('enabled')} enabled · "
                  f"{n.get('paused')} paused · {n.get('never_ran')} never ran")


def _st_delivery(c):
    if not c:
        return "unknown", "census unavailable"
    n = c.get("counts") or {}
    if n.get("drift") or n.get("unsealed"):
        return "fail", f"{n.get('drift')} drift · {n.get('unsealed')} unsealed"
    if n.get("untagged"):
        return "warn", f"{n.get('untagged')} untagged of {n.get('floors')}"
    return "ok", f"{n.get('sealed')}/{n.get('floors')} floors sealed"


def _st_oe(c):
    if not c:
        return "unknown", "census unavailable"
    n = c.get("counts") or {}
    if n.get("law_violations"):
        return "fail", f"{n['law_violations']} law violation(s) on the OE plane"
    if not n.get("served"):
        return "warn", f"{n.get('declared_surfaces')} declared · stub not listening (DARK)"
    return "ok", (f"{n.get('declared_surfaces')} declared / {n.get('declared_lanes')} lanes · "
                  f"served · unknown->404 {n.get('unknown_404')}")


def _st_interop(c):
    if not c:
        return "unknown", "census unavailable"
    n = c.get("counts") or {}
    bad = [r["couple"] for r in (c.get("couplings") or [])
           if r.get("verdict") in ("fail", "unknown")]
    if bad:
        return "fail", f"{len(bad)} seam(s) open: {', '.join(bad[:5])}"
    return "ok", f"{n.get('ok')}/{n.get('couplings')} couplings ok"


def _st_incidents(c):
    if not c:
        return "unknown", "census unavailable"
    n = c.get("counts") or {}
    if n.get("high"):
        return "fail", f"{n.get('open')} open · {n.get('high')} high · {n.get('untriaged')} untriaged"
    if n.get("open"):
        return "warn", f"{n.get('open')} open · none high"
    return "ok", "no open incidents"


def _st_thin(c):
    if not c:
        return "unknown", "census unavailable"
    n = c.get("counts") or {}
    if not n.get("profile_ok"):
        return "fail", f"profile invalid · {(c.get('profile') or {}).get('violations') or []}"[:120]
    return "ok", (f"profile ok · {n.get('floors')} floor(s) · {n.get('floors_verified')} verified "
                  f"· {n.get('handoffs')} handoff(s) · {n.get('lanes_coupled')} lanes")


def _st_reversed(c):
    if not c:
        return "unknown", "census unavailable"
    n = c.get("counts") or {}
    state = n.get("state")
    if state == "DARK":
        return "warn", "DARK — no case register on this seat"
    return "ok", (f"case {n.get('cases', 0)} · {n.get('records')} records · "
                  f"{n.get('findings')} findings · {n.get('gates')} gates")


STATUS: Dict[str, Callable[[Optional[dict]], tuple]] = {
    "KALI": _st_kali, "PENTAGI": _st_pentagi, "MALTEGO": _st_maltego, "ESTATE": _st_estate,
    "SKILLS": _st_skills, "MODELS": _st_models, "RAG": _st_rag, "GATES": _st_gates,
    "OPS": _st_ops, "APPROVALS": _st_approvals, "AUDIT": _st_audit, "OBSERVE": _st_observe,
    "ALERTS": _st_alerts, "REVERSED": _st_reversed, "THIN": _st_thin,
    "INCIDENTS": _st_incidents, "INTEROP": _st_interop, "OE": _st_oe,
    "KEYS": _st_keys, "SCHED": _st_sched, "DELIVERY": _st_delivery,
}


def rollup(force: bool = False) -> Dict[str, Any]:
    if not force and _CACHE["rollup"] and time.time() - _CACHE["ts"] < TTL:
        return _CACHE["rollup"]
    rows = []
    censuses: Dict[str, Optional[dict]] = {}
    for label, (mod, page, prefix, ro) in LANES.items():
        c = _census(mod)
        censuses[label] = c
        try:
            state, reason = STATUS[label](c)
        except Exception as exc:  # noqa: BLE001
            state, reason = "unknown", type(exc).__name__
        rows.append({
            "lane": label, "state": state, "reason": reason, "page": page,
            "api": prefix, "read_only": ro,
            "generated_at": (c or {}).get("generated_at"),
            "module": mod,
        })
    bad = [r for r in rows if r["state"] in ("fail", "unknown")]
    warn = [r for r in rows if r["state"] == "warn"]
    overall = "fail" if bad else ("warn" if warn else "ok")

    sk = censuses.get("SKILLS") or {}
    rg = censuses.get("RAG") or {}
    es = censuses.get("ESTATE") or {}
    ap = censuses.get("APPROVALS") or {}
    al = censuses.get("ALERTS") or {}
    op = censuses.get("OPS") or {}
    au = censuses.get("AUDIT") or {}
    ob = censuses.get("OBSERVE") or {}

    kpis = {
        "skills": (sk.get("counts") or {}).get("skills"),
        "skill_lanes": (sk.get("counts") or {}).get("lanes"),
        "arrays": (rg.get("counts") or {}).get("arrays"),
        "rag_rows": (rg.get("counts") or {}).get("rows_total"),
        "nodes": (es.get("counts") or {}).get("nodes"),
        "hitl_actions": (ap.get("counts") or {}).get("hitl_actions"),
        "alerts_firing": (al.get("counts") or {}).get("firing"),
        "alerts_highest": al.get("highest"),
        "services_up": (op.get("counts") or {}).get("services_running"),
        "commits": (au.get("counts") or {}).get("commits"),
        "receipts": (au.get("counts") or {}).get("receipts_working"),
        "delivery_entries": (au.get("counts") or {}).get("delivery_entries"),
        "public_listeners": (ob.get("counts") or {}).get("public_listeners"),
        "mem_pct": ((ob.get("load") or {}).get("memory") or {}).get("used_pct"),
    }
    out = {
        "schema": SCHEMA, "lane": "DASHBOARD", "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "overall": overall,
        "counts": {
            "lanes": len(rows),
            "ok": sum(1 for r in rows if r["state"] == "ok"),
            "warn": len(warn), "fail": len([r for r in rows if r["state"] == "fail"]),
            "unknown": len([r for r in rows if r["state"] == "unknown"]),
        },
        "lanes": rows, "kpis": kpis,
        "headline": (f"{len(rows)} lanes · {len(warn)} warn · {len(bad)} failing"
                     if bad else f"{len(rows)} lanes · {len(warn)} warn · none failing"),
        "draft_only": True, "mutating": False,
        "note": "roll-up of the other thirteen lanes' own censuses; this lane owns no data",
        "attribution": ATTR,
    }
    _CACHE.update(ts=time.time(), rollup=out)
    return out


def matrix() -> Dict[str, Any]:
    r = rollup()
    alerts = _census("hud_alerts") or {}
    firing_by_src: Dict[str, List[str]] = {}
    for a in alerts.get("firing") or []:
        firing_by_src.setdefault(a.get("source"), []).append(a.get("id"))
    rows = []
    for lane in r["lanes"]:
        rows.append({
            "lane": lane["lane"], "state": lane["state"],
            "read_only": lane["read_only"], "gated": True,
            "live_probe": lane["lane"] in ("ESTATE", "OBSERVE", "OPS", "MODELS"),
            "fresh_at": lane["generated_at"],
            "alerts": firing_by_src.get(lane["lane"], []),
        })
    return {"schema": SCHEMA, "rows": rows, "generated_at": _now(),
            "attribution": ATTR, "draft_only": True}


def timeline(limit: int = 40) -> Dict[str, Any]:
    ev: List[Dict[str, Any]] = []
    au = _census("hud_audit") or {}
    for c in (au.get("chain") or {}).get("commits") or []:
        ev.append({"kind": "commit", "at": c.get("at"), "ref": c.get("short"),
                   "text": c.get("subject")})
    for f in FLOOR.glob("RECEIPT-*.md"):
        ev.append({"kind": "receipt", "at": datetime.fromtimestamp(
            f.stat().st_mtime, timezone.utc).isoformat(timespec="seconds"),
            "ref": f.name, "text": "receipt landed"})
    if SKILLS_REG.is_file():
        try:
            d = json.loads(SKILLS_REG.read_text(encoding="utf-8"))
            ev.append({"kind": "pack", "at": d.get("ts") or d.get("generated_at"),
                       "ref": d.get("pack"), "text": f"{d.get('series')} · {d.get('pack_md5','')[:12]}"})
        except Exception:  # noqa: BLE001
            pass
    tags = sorted(DELIVERY.glob(".TAG*"))
    for t in tags:
        line = t.read_text(errors="replace").strip()
        parts = line.split()
        at = next((p for p in parts if p.endswith("Z")), None)
        ev.append({"kind": "tag", "at": at, "ref": t.name, "text": line[:140]})
    ev = [e for e in ev if e.get("at")]
    ev.sort(key=lambda e: str(e["at"]), reverse=True)
    return {"schema": SCHEMA, "events": ev[:max(1, min(limit, 200))],
            "total": len(ev), "generated_at": _now(), "attribution": ATTR, "draft_only": True}


def search(q: str, limit: int = 6) -> Dict[str, Any]:
    needle = (q or "").strip()
    if not needle:
        return {"q": q, "sources": {}, "hits": 0, "note": "empty query"}
    low = needle.lower()
    sources: Dict[str, Any] = {}

    # skills — names and reference paths
    hits = []
    sk = _census("hud_skills") or {}
    for item in (sk.get("skills") or sk.get("items") or [])[:2000]:
        name = str(item.get("name") or "")
        path = str(item.get("path") or "")
        if low in name.lower() or low in path.lower():
            hits.append({"name": name, "path": path, "lane": item.get("category")})
        if len(hits) >= limit:
            break
    sources["skills"] = {"count": len(hits), "hits": hits, "method": "name/path substring"}

    # rag — reuse the lane's own term probe so the method string stays truthful
    try:
        rg = __import__("hud_rag").query(needle, limit=limit)
        sources["rag"] = {"count": rg.get("count"), "hits": rg.get("hits") or [],
                          "method": rg.get("method")}
    except Exception as exc:  # noqa: BLE001
        sources["rag"] = {"count": 0, "hits": [], "method": f"unavailable ({type(exc).__name__})"}

    # approvals ledger refs
    ap = _census("hud_approvals") or {}
    led = []
    try:
        lrows = (__import__("hud_approvals").ledger() or {}).get("approvals") or []
        for a in lrows:
            if low in str(a.get("ref") or "").lower() or low in str(a.get("authorized_by") or "").lower():
                led.append({"ref": a.get("ref"), "state": a.get("state"),
                            "authorized_at": a.get("authorized_at")})
    except Exception:  # noqa: BLE001
        pass
    sources["approvals"] = {"count": len(led), "hits": led[:limit], "method": "ref/author substring"}

    # receipts + commits
    rec = [f.name for f in FLOOR.glob("RECEIPT-*.md") if low in f.name.lower()][:limit]
    sources["receipts"] = {"count": len(rec), "hits": rec, "method": "filename substring"}
    cm = []
    for c in ((_census("hud_audit") or {}).get("chain") or {}).get("commits") or []:
        if low in str(c.get("subject") or "").lower():
            cm.append({"short": c.get("short"), "subject": c.get("subject")})
        if len(cm) >= limit:
            break
    sources["commits"] = {"count": len(cm), "hits": cm, "method": "subject substring"}

    total = sum(int((v or {}).get("count") or 0) for v in sources.values())
    return {"schema": SCHEMA, "q": q, "hits": total, "sources": sources,
            "note": "federated term search; each source reports its own method — none of these is a vector query",
            "generated_at": _now(), "attribution": ATTR, "draft_only": True}


def drill(lane: str) -> Optional[Dict[str, Any]]:
    key = (lane or "").upper()
    if key not in LANES:
        return None
    mod, page, prefix, ro = LANES[key]
    c = _census(mod) or {}
    alerts = _census("hud_alerts") or {}
    gates = _census("hud_gates") or {}
    state, reason = STATUS[key](c) if c else ("unknown", "census unavailable")
    related = [a for a in alerts.get("firing") or [] if a.get("source") == key]
    hitl = [h for h in ((_census("hud_approvals") or {}).get("hitl_actions") or [])
            if h.get("lane") == key]
    return {
        "schema": SCHEMA, "lane": key, "state": state, "reason": reason,
        "page": page, "api": prefix, "read_only": ro, "module": mod,
        "counts": c.get("counts"), "generated_at": c.get("generated_at"),
        "alerts": related,
        "hitl_action": (hitl[0].get("path") if hitl else None),
        "gate_lane_state": next((l for l in gates.get("lanes") or [] if l.get("lane") == key), None),
        "cross_links": [
            {"to": "ALERTS", "why": f"{len(related)} alert(s) source this lane"},
            {"to": "GATES", "why": "refusal matrix includes this lane"},
            {"to": "APPROVALS", "why": "its write-shaped route is HITL"},
            {"to": "AUDIT", "why": "commit + receipt evidence for this lane"},
        ],
        "attribution": ATTR, "draft_only": True,
    }


def manifest() -> Dict[str, Any]:
    r = rollup()
    by = {x["lane"]: x for x in r["lanes"]}
    lanes = []
    for label, (mod, page, prefix, ro) in LANES.items():
        lanes.append({"lane": label, "module": mod, "page": page, "api": prefix,
                      "read_only": ro, "state": by.get(label, {}).get("state"),
                      "reason": by.get(label, {}).get("reason")})
    return {
        "schema": SCHEMA, "object": "ECXI-AI HUD lane index",
        "generated_at": _now(), "overall": r["overall"], "counts": r["counts"],
        "kpis": r["kpis"], "lanes": lanes,
        "hud": {"index": "/hud/index.html", "dashboard": "/hud/dashboard.html",
                "api_root": "/api", "health": "/health"},
        "note": "machine-readable index: consume this instead of scraping the HTML pages",
        "attribution": ATTR, "draft_only": True,
    }


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "DASHBOARD", "http": 403, "status": "hitl_required",
        "detail": ("exporting the roll-up needs a destination, a scope and a receipt; "
                   "this surface reads lanes and links them"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/dashboard")
def api_dashboard():
    r = rollup()
    r["timeline_head"] = timeline(8)["events"]
    return r


@router.get("/api/dashboard/matrix")
def api_dashboard_matrix():
    return matrix()


@router.get("/api/dashboard/timeline")
def api_dashboard_timeline(limit: int = 40):
    return timeline(limit)


@router.get("/api/dashboard/search")
def api_dashboard_search(q: str = "", limit: int = 6):
    return search(q, limit)


@router.get("/api/dashboard/drill/{lane}")
def api_dashboard_drill(lane: str):
    d = drill(lane)
    if d is None:
        return JSONResponse(status_code=404, content={
            "schema": SCHEMA, "status": "unknown_lane", "lane": lane[:40],
            "attribution": ATTR, "draft_only": True})
    return d


@router.get("/api/dashboard/manifest")
def api_dashboard_manifest():
    return manifest()


@router.post("/api/dashboard/export")
def api_dashboard_export():
    return refused()


if __name__ == "__main__":
    print(json.dumps({k: v for k, v in rollup(force=True).items()
                      if k in ("overall", "counts", "kpis", "headline")}, indent=1))
