#!/usr/bin/env python3
"""serve_ui_lanes.py — run the ECXI-AI HUD UI lanes without the voice stack.

The full HUD (server.py) needs anthropic + RealtimeSTT + a mic. This runner serves
every wired UI lane plus the static HUD pages, so a lane can be wired, eyeballed and
probed on any estate seat:

    python3 server/serve_ui_lanes.py --port 8751

    GET  /api/kali                 KALI toolchain census
    GET  /api/pentagi              PentAGI advisory census (plans, engagement, gates)
    GET  /api/pentagi/gate         authorization-gate checklist
    POST /api/pentagi/run          403 hitl_required, always
    GET  /hud/kali.html            full tool census
    GET  /hud/pentagi.html         gate + plans
    GET  /hud/index.html           HUD (panels 11 + 12 populated)

Draft-only: no scan execution, no payloads, no target handling.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

import hud_alerts
import hud_approvals
import hud_audit
import hud_dashboard
import hud_estate
import hud_gates
import hud_kali
import hud_maltego
import hud_observe
import hud_ops
import hud_reversed
import hud_models
import hud_rag
import hud_skills
import hud_pentagi

HUD_DIR = Path(__file__).resolve().parent / "hud"

app = FastAPI(title="ECXI-AI HUD UI lanes", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(hud_kali.router)
app.include_router(hud_pentagi.router)
app.include_router(hud_maltego.router)
app.include_router(hud_estate.router)
app.include_router(hud_skills.router)
app.include_router(hud_models.router)
app.include_router(hud_rag.router)
app.include_router(hud_gates.router)
app.include_router(hud_ops.router)
app.include_router(hud_approvals.router)
app.include_router(hud_audit.router)
app.include_router(hud_observe.router)
app.include_router(hud_alerts.router)
app.include_router(hud_dashboard.router)
app.include_router(hud_reversed.router)


@app.get("/")
def root() -> RedirectResponse:
    return RedirectResponse("/hud/index.html")


@app.get("/health")
def health() -> Response:
    k = hud_kali.census()
    p = hud_pentagi.census()
    m = hud_maltego.census()
    e = hud_estate.census()
    sk = hud_skills.census()
    mo = hud_models.census()
    rg = hud_rag.census()
    gt = hud_gates.census()
    ops = hud_ops.census()
    ap = hud_approvals.census()
    au = hud_audit.census()
    ob = hud_observe.census()
    al = hud_alerts.census()
    db = hud_dashboard.rollup()
    rv = hud_reversed.census()
    return Response(content=json.dumps({
        "status": "ok",
        "lanes": {
            "KALI": {"counts": k["counts"], "manifest": k["manifest"]},
            "PENTAGI": {"counts": p["counts"], "gates": p["gates"]},
            "MALTEGO": {"counts": m["counts"], "dualuse": m["policy"]["dualuse"]},
            "ESTATE": {"counts": e["counts"], "prodswitch": e["gates"]["prodswitch"]["state"]},
            "SKILLS": {"counts": sk["counts"], "drift": sk["drift"]["counts"]},
            "MODELS": {"counts": mo["counts"], "alignment": mo["alignment"]["seat_is_estate_branded"]},
            "RAG": {"counts": rg["counts"]},
            "GATES": {"verdict": gt["verdict"], "counts": gt["counts"]},
            "OPS": {"counts": ops["counts"]},
            "APPROVALS": {"counts": ap["counts"]},
            "AUDIT": {"verdict": au["verdict"], "counts": au["counts"]},
            "OBSERVE": {"counts": ob["counts"], "warnings": ob["warnings"]},
            "ALERTS": {"counts": al["counts"], "highest": al["highest"]},
            "DASHBOARD": {"overall": db["overall"], "counts": db["counts"]},
            "REVERSED": {"counts": rv["counts"]},
        },
        "draft_only": True, "live_scan": False,
    }), media_type="application/json")


if HUD_DIR.is_dir():
    app.mount("/hud", StaticFiles(directory=str(HUD_DIR), html=True), name="hud")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8751)
    a = ap.parse_args()
    _warm()
    print(json.dumps({"serving": f"http://{a.host}:{a.port}/hud/index.html",
                      "lanes": ["KALI", "PENTAGI", "MALTEGO", "ESTATE", "SKILLS", "MODELS",
                                "RAG", "GATES", "OPS", "APPROVALS", "AUDIT", "OBSERVE", "ALERTS", "DASHBOARD", "REVERSED"],
                      "series": "ECXI-AI-UI-LANES-20261228"}))
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")


def _warm() -> None:
    """Evaluate the aggregate lanes once at start: /api/alerts walks six other censuses."""
    for mod in ("hud_gates", "hud_observe", "hud_alerts", "hud_rag"):
        try:
            __import__(mod).census()
        except Exception as exc:  # noqa: BLE001
            print(f"[hud] warm {mod} failed: {type(exc).__name__}", flush=True)
    try:  # the roll-up walks every lane: warm it last so /api/dashboard answers immediately
        __import__("hud_dashboard").rollup(force=True)
    except Exception as exc:  # noqa: BLE001
        print(f"[hud] warm dashboard failed: {type(exc).__name__}", flush=True)


if __name__ == "__main__":
    main()
