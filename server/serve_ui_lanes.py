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
import hud_thin
import hud_incidents
import hud_interop
import hud_oe
import hud_keys
import hud_sched
import hud_delivery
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
app.include_router(hud_thin.router)
app.include_router(hud_incidents.router)
app.include_router(hud_interop.router)
app.include_router(hud_oe.router)
app.include_router(hud_keys.router)
app.include_router(hud_sched.router)
app.include_router(hud_delivery.router)


@app.get("/")
def root() -> RedirectResponse:
    return RedirectResponse("/hud/index.html")


@app.get("/health")
def health() -> Response:
    """Cheap liveness: the dashboard roll-up (cached, warmed) instead of 15 cold censuses.

    Measured before this change: 18.3 s per call, because every lane re-computed. The roll-up
    already carries each lane's state and reason from that lane's own census, so health reads it
    and adds only the two fields it needs (state + reason) rather than the full payloads.
    """
    db = hud_dashboard.rollup()
    lanes = {row["lane"]: {"state": row["state"], "reason": row["reason"]}
             for row in db.get("lanes") or []}
    # the dashboard is the lane that produced this answer; it cannot appear in its own roll-up
    lanes["DASHBOARD"] = {"state": "ok" if db.get("overall") else "unknown",
                          "reason": db.get("headline") or ""}
    return Response(content=json.dumps({
        "status": "ok",
        "overall": db.get("overall"),
        "counts": db.get("counts"),
        "lanes": lanes,
        "draft_only": True, "live_scan": False,
        "attribution": "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC",
    }), media_type="application/json")


if HUD_DIR.is_dir():
    app.mount("/hud", StaticFiles(directory=str(HUD_DIR), html=True), name="hud")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8751)
    a = ap.parse_args()
    _warm()
    _refresher()
    print(json.dumps({"serving": f"http://{a.host}:{a.port}/hud/index.html",
                      "lanes": ["KALI", "PENTAGI", "MALTEGO", "ESTATE", "SKILLS", "MODELS",
                                "RAG", "GATES", "OPS", "APPROVALS", "AUDIT", "OBSERVE", "ALERTS", "DASHBOARD", "REVERSED", "THIN", "INCIDENTS", "INTEROP", "OE", "KEYS", "SCHED", "DELIVERY"],
                      "series": "ECXI-AI-UI-LANES-20261228"}))
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")


def _refresher() -> None:
    """Keep the roll-up warm: a 30-minute watchdog never hits a 20s TTL cache by luck."""
    import threading
    import time as _t

    def loop() -> None:
        while True:
            _t.sleep(75)
            try:
                hud_dashboard.rollup(force=True)
            except Exception:  # noqa: BLE001
                pass

    th = threading.Thread(target=loop, name="hud-rollup-refresher", daemon=True)
    th.start()
    return None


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
