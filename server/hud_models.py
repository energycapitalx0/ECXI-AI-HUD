"""hud_models.py — MODELS lane for the ECXI-AI HUD (seat brain + catalog + local runtimes).

Lane 6 of the ECXI-AI UI wiring. It answers three separate questions without mixing them:

  * seat   — what brain this HUD's seat is configured to use (provider, model id, base_url),
             read from `~/.hermes/config.yaml`'s `model:` block. No key material, ever.
  * catalog — the EPOCHAI catalog of record: provider identity, models, context windows and
             per-million pricing, plus the limits block.
  * local  — local inference runtimes on this box (ollama/lmstudio/vllm/epochai gateway),
             probed ONLY when asked (`?probe=1`), because a dark local port is normal.

Credential posture is reported as **names and booleans**: which `*_API_KEY`/`*_TOKEN` rows
exist on the env planes, never their values.

Switching the model is a brain change: `POST /api/models/switch` answers 403 `hitl_required`.

Routes:
  GET  /api/models               census (seat + catalog summary + credential posture)
  GET  /api/models/seat          seat model block only
  GET  /api/models/catalog       EPOCHAI catalog of record
  GET  /api/models/local?probe=1 local runtime list (+ probes)
  POST /api/models/switch        403 hitl_required (always)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import socket
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.models.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

CONFIG = "/root/.hermes/config.yaml"
CATALOGS = (
    "/opt/data/github-energycapitalx0/epochai/epochai/catalog.json",
    "/opt/data/github-energycapitalx0/glm/epochai/catalog.json",
)
ENV_PLANES = ("/opt/data/.env-estate", "/root/.hermes/.env", "/root/.env-github")

LOCAL_RUNTIMES = (
    ("ollama", "127.0.0.1", 11434, "/api/tags"),
    ("lmstudio", "127.0.0.1", 1234, "/v1/models"),
    ("vllm", "127.0.0.1", 8000, "/v1/models"),
    ("epochai-gateway", "127.0.0.1", 8790, "/v1/models"),
)
PROBE_TIMEOUT = 1.0

PROVIDER_OF_KEY = (
    ("DEEPINFRA_API_KEY", "deepinfra"),
    ("GEMINI_API_KEY", "gemini"),
    ("GOOGLE_API_KEY", "gemini"),
    ("XAI_API_KEY", "xai"),
    ("GLM_API_KEY", "zai"),
    ("OPENROUTER_API_KEY", "openrouter"),
    ("NOUS_API_KEY", "nous-api"),
    ("ANTHROPIC_API_KEY", "anthropic"),
    ("HF_TOKEN", "huggingface"),
    ("HERMES_CUSTOM_API_OPENRELAY_INC_0F88B1A0_API_KEY", "custom/openrelay"),
    ("ECXI_SANDBOX_KEY", "novita-sandbox"),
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


def seat() -> Dict[str, Any]:
    """The `model:` block of the seat config — shallow, honest parse (no yaml dependency)."""
    p = Path(CONFIG)
    if not p.is_file():
        return {"config": None, "note": "no seat config on this host"}
    lines = p.read_text(errors="replace").splitlines()
    start = next((i for i, l in enumerate(lines) if l.rstrip() == "model:"), None)
    if start is None:
        return {"config": str(p), "note": "no model: block"}
    out: Dict[str, Any] = {"config": str(p), "md5": _md5(p)}
    for line in lines[start + 1:]:
        if line and not line.startswith((" ", "\t", "#")):
            break  # next top-level key
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = re.match(r"^([a-z_]+):\s*\"?([^\"#]*)\"?\s*(?:#.*)?$", s)
        if m and m.group(1) in ("default", "model", "provider", "base_url",
                                "temperature", "max_tokens", "stream", "streaming"):
            out[m.group(1)] = m.group(2).strip()
    return out


def credentials() -> Dict[str, Any]:
    """Names + booleans only — never a value."""
    present: Dict[str, str] = {}
    for plane in ENV_PLANES:
        p = Path(plane)
        if not p.is_file():
            continue
        for line in p.read_text(errors="replace").splitlines():
            if "=" not in line or line.strip().startswith("#"):
                continue
            k = line.split("=", 1)[0].strip()
            if re.search(r"(KEY|TOKEN)$", k):
                present.setdefault(k, plane)
    lanes = {}
    for key, provider in PROVIDER_OF_KEY:
        lanes.setdefault(provider, {"keys": [], "configured": False})
        if key in present:
            lanes[provider]["keys"].append(key)
            lanes[provider]["configured"] = True
    return {
        "env_keys_present": len(present),
        "providers": dict(sorted(lanes.items())),
        "planes": [p for p in ENV_PLANES if Path(p).is_file()],
        "law": "names and booleans only \u2014 key values never leave their 0600 plane",
    }


def catalog() -> Dict[str, Any]:
    p = _first(CATALOGS)
    if p is None:
        return {"path": None, "models": [], "series": None}
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"path": str(p), "error": f"{type(exc).__name__}", "models": []}
    models = []
    for m in d.get("models", []):
        models.append({
            "id": m.get("id"), "upstream_id": m.get("upstream_id"), "name": m.get("name"),
            "role": m.get("role"), "context_window": m.get("context_window"),
            "max_output_tokens": m.get("max_output_tokens"),
            "tools": m.get("tools"),
            "pricing_per_million_usd": m.get("pricing_per_million_usd"),
        })
    return {
        "path": str(p), "md5": _md5(p), "object": d.get("object"),
        "brand": d.get("brand"), "series": d.get("series"),
        "provider": d.get("provider"), "upstream": d.get("upstream"),
        "limits": d.get("limits"), "models": models,
    }


def _port_open(host: str, port: int, timeout: float = PROBE_TIMEOUT) -> bool:
    s = socket.socket()
    s.settimeout(timeout)
    try:
        s.connect((host, port))
        return True
    except Exception:  # noqa: BLE001
        return False
    finally:
        s.close()


def local(probe: bool = False) -> List[Dict[str, Any]]:
    rows = []
    for name, host, port, path in LOCAL_RUNTIMES:
        row = {"name": name, "host": host, "port": port, "path": path,
               "state": "UNPROBED", "http": None}
        if probe:
            if not _port_open(host, port):
                row["state"] = "DARK"
            else:
                import urllib.request
                try:
                    with urllib.request.urlopen(f"http://{host}:{port}{path}", timeout=2.5) as r:
                        row["http"] = r.status
                        body = r.read(4096)
                        if name == "ollama":
                            row["models"] = len(json.loads(body).get("models", []))
                        else:
                            row["models"] = len(json.loads(body).get("data", []))
                        row["state"] = "LIVE"
                except Exception as exc:  # noqa: BLE001
                    row["state"] = f"OPEN-NO-JSON ({type(exc).__name__})"
        rows.append(row)
    return rows


def _tokens(s: str) -> set:
    return {t for t in re.split(r"[^a-z0-9.]+", (s or "").lower()) if t and t != "ecxiai"}


def alignment() -> Dict[str, Any]:
    """Is the seat brain the estate-branded model, or the raw upstream id?"""
    s = seat()
    c = catalog()
    seat_id = s.get("default") or s.get("model") or ""
    best = None
    seat_tok = _tokens(seat_id)
    for m in c.get("models") or []:
        common = seat_tok & _tokens(m.get("id")) & _tokens(m.get("upstream_id"))
        score = len(common)
        if score >= 2 and (best is None or score > best[0]):
            best = (score, m)
    if best is None:
        return {"matched": False, "seat_model": seat_id, "catalog_equivalent": None,
                "note": "no catalog model matches the seat id"}
    m = best[1]
    return {
        "matched": True,
        "seat_model": seat_id,
        "catalog_equivalent": m["id"],
        "catalog_upstream_id": m.get("upstream_id"),
        "seat_is_estate_branded": seat_id == m["id"],
        "note": ("seat is routed through the EPOCHAI gateway" if seat_id == m["id"] else
                 "seat calls the upstream vendor id directly; the estate-branded equivalent "
                 "exists in the catalog but this seat is not routed through the ECXIAI gateway"),
    }


def census() -> Dict[str, Any]:
    s = seat()
    c = catalog()
    cr = credentials()
    lc = local(probe=False)
    return {
        "schema": SCHEMA,
        "lane": "MODELS",
        "surface": "ECXI-AI HUD",
        "generated_at": _now(),
        "seat": s,
        "counts": {
            "seat_provider": s.get("provider"),
            "seat_model": s.get("default") or s.get("model"),
            "catalog_models": len(c.get("models") or []),
            "providers_configured": sum(1 for v in cr["providers"].values() if v["configured"]),
            "env_keys_present": cr["env_keys_present"],
            "local_runtimes": len(lc),
        },
        "catalog": {k: c.get(k) for k in ("path", "md5", "brand", "series", "provider",
                                         "limits", "models")},
        "credentials": cr,
        "alignment": alignment(),
        "local": lc,
        "draft_only": True,
        "mutating": False,
        "note": ("read-only model plane: seat config + catalog + runtime ports; "
                 "switching the seat brain is a HITL action, not a UI toggle"),
        "attribution": ATTR,
    }


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "MODELS", "http": 403, "status": "hitl_required",
        "detail": ("switching the seat model rewires the agent's brain: it needs an owner "
                   "order and a config sidecar, not a UI click"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/models")
def api_models():
    return census()


@router.get("/api/models/seat")
def api_models_seat():
    s = seat()
    s.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return s


@router.get("/api/models/catalog")
def api_models_catalog():
    c = catalog()
    c.update({"schema": SCHEMA, "draft_only": True, "attribution": ATTR})
    return c


@router.get("/api/models/local")
def api_models_local(probe: int = 0):
    return {"schema": SCHEMA, "local": local(probe=bool(probe)),
            "draft_only": True, "attribution": ATTR}


@router.post("/api/models/switch")
def api_models_switch():
    return refused()


if __name__ == "__main__":
    print(json.dumps(census(), indent=1)[:1500])
