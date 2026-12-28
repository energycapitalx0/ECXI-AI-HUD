#!/usr/bin/env python3
"""serve_kali_hud.py — run the ECXI-AI KALI lane without the voice stack.

The full HUD (server.py) needs anthropic + RealtimeSTT + a mic. This runner serves
only the KALI lane plus the static HUD pages, so the surface can be wired, eyeballed
and probed on any estate seat:

    python3 server/serve_kali_hud.py --port 8751
    curl -s localhost:8751/api/kali | head
    curl -s -o /dev/null -w '%{http_code}\\n' -X POST localhost:8751/api/kali/scan   # 403 by design

Draft-only: no scan execution, no target handling.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

import hud_kali

HUD_DIR = Path(__file__).resolve().parent / "hud"

app = FastAPI(title="ECXI-AI KALI lane", docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(hud_kali.router)


@app.get("/")
def root() -> RedirectResponse:
    return RedirectResponse("/hud/kali.html")


@app.get("/health")
def health() -> Response:
    c = hud_kali.census()
    return Response(
        content=json.dumps({"status": "ok", "lane": "KALI", "counts": c["counts"],
                            "draft_only": True, "live_scan": False,
                            "manifest": c["manifest"]}),
        media_type="application/json")


if HUD_DIR.is_dir():
    app.mount("/hud", StaticFiles(directory=str(HUD_DIR), html=True), name="hud")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8751)
    a = ap.parse_args()
    print(json.dumps({"serving": f"http://{a.host}:{a.port}/hud/kali.html",
                      "api": "/api/kali", "series": "ECXI-AI-KALI-UI-20261228"}))
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
