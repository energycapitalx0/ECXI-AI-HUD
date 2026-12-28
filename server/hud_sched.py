"""hud_sched.py — SCHED lane (21): what runs on a timer, and what it last did.

The cron store is the estate's most-cited and least-inspected surface: a job can be `enabled` and
still not have run, a pause can be deliberate, and a `last_status: ok` can hide a leg that skipped
itself. This lane reports the schedule *and* the evidence of execution:

  * per job: schedule, enabled/paused (with reason), last status, last-run age, next due,
    repeat progress, failure streak, delivery target;
  * per job: recent execution rows from executions.db (counts by status), so "never ran" is
    distinguishable from "ran and was fine";
  * the job's **prompt is never emitted** — only `prompt_present` — because prompts carry
    instructions and sometimes material that must not sit in a console.

Absent store → `unknown`, not an empty green list.

Routes:
  GET  /api/sched            census
  GET  /api/sched/jobs       job rows
  GET  /api/sched/executions recent execution rows
  POST /api/sched/run        403 hitl_required
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter
from fastapi.responses import JSONResponse

SCHEMA = "ecxi.ai.hud.sched.v1"
ATTR = "POWERED BY ECXI \u00b7 MANAGED BY ENERGY CAPITAL LLC"

JOBS = "/root/.hermes/cron/jobs.json"
EXEC_DB = "/root/.hermes/cron/executions.db"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _ts(v: Optional[str]) -> Optional[datetime]:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00"))
    except Exception:  # noqa: BLE001
        return None


def _age_min(v: Optional[str]) -> Optional[float]:
    d = _ts(v)
    if d is None:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return round((datetime.now(timezone.utc) - d).total_seconds() / 60.0, 1)


def jobs() -> Dict[str, Any]:
    p = Path(JOBS)
    if not p.is_file():
        return {"available": False, "jobs": [], "count": 0, "note": f"cron store absent: {JOBS}"}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "jobs": [], "count": 0,
                "note": f"cron store unreadable: {type(exc).__name__}"}
    rows = raw if isinstance(raw, list) else (raw.get("jobs") or [])
    out: List[Dict[str, Any]] = []
    for j in rows:
        sched = j.get("schedule") or {}
        rep = j.get("repeat") or {}
        out.append({
            "id": j.get("id"),
            "name": j.get("name"),
            "schedule": sched.get("display") or sched.get("kind"),
            "kind": sched.get("kind"),
            "every_minutes": sched.get("minutes"),
            "enabled": bool(j.get("enabled")),
            "paused_at": j.get("paused_at"),
            "paused_reason": j.get("paused_reason"),
            "last_status": j.get("last_status"),
            "last_run_age_min": _age_min(j.get("last_run_at")),
            "next_run_in_min": (lambda a: None if a is None else -a)(_age_min(j.get("next_run_at"))),
            "repeat_times": rep.get("times"),
            "repeat_completed": rep.get("completed"),
            "deliver": j.get("deliver"),
            "failure_streak": j.get("failure_streak") or 0,
            "last_error": (j.get("last_error") or "")[:160] or None,
            "model": j.get("model"),
            "toolsets": j.get("enabled_toolsets"),
            "prompt_present": bool(j.get("prompt")),
            "script": Path(j["script"]).name if j.get("script") else None,
        })
    out.sort(key=lambda r: (not r["enabled"], r["name"] or ""))
    return {"available": True, "jobs": out, "count": len(out), "store": JOBS,
            "updated_at": (raw.get("updated_at") if isinstance(raw, dict) else None)}


def executions(limit: int = 40) -> Dict[str, Any]:
    p = Path(EXEC_DB)
    if not p.is_file():
        return {"available": False, "rows": [], "note": f"executions db absent: {EXEC_DB}"}
    try:
        con = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5)
        con.row_factory = sqlite3.Row
        rows = con.execute(
            "select job_id,status,started_at,finished_at,source,delivery_outcome,error "
            "from executions order by coalesce(started_at,'') desc limit ?", (limit,)).fetchall()
        by_job = [dict(r) for r in con.execute(
            "select job_id, status, count(*) n from executions group by job_id, status").fetchall()]
        con.close()
        return {"available": True, "rows": [dict(r) for r in rows],
                "by_job": by_job, "db": EXEC_DB, "limit": limit}
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "rows": [], "note": f"{type(exc).__name__}: {exc}"}


def census() -> Dict[str, Any]:
    j = jobs()
    e = executions()
    counts = {
        "jobs": j.get("count"),
        "enabled": sum(1 for r in (j.get("jobs") or []) if r["enabled"]),
        "paused": sum(1 for r in (j.get("jobs") or []) if not r["enabled"]),
        "never_ran": sum(1 for r in (j.get("jobs") or [])
                         if r["last_run_age_min"] is None),
        "failing": sum(1 for r in (j.get("jobs") or [])
                       if (r.get("last_status") or "") not in ("", "ok", None)),
        "executions_recorded": len(e.get("rows") or []),
        "prompts_emitted": 0,
    }
    return {
        "schema": SCHEMA, "lane": "SCHED", "surface": "ECXI-AI HUD", "generated_at": _now(),
        "counts": counts, "jobs": j, "executions": e,
        "draft_only": True, "mutating": False, "prompts_emitted": 0,
        "note": ("schedules and the evidence of execution. A job's prompt is never emitted — only "
                 "prompt_present — and `prompts_emitted` is a constant zero."),
        "attribution": ATTR,
    }


def refused() -> JSONResponse:
    return JSONResponse(status_code=403, content={
        "schema": SCHEMA, "lane": "SCHED", "http": 403, "status": "hitl_required",
        "detail": ("starting, resuming or deleting a job changes what the estate does without "
                   "watching; that is an owner act through cronjob_manage, not a console button"),
        "mutating": False, "draft_only": True, "attribution": ATTR,
    })


router = APIRouter()


@router.get("/api/sched")
def api_sched():
    return census()


@router.get("/api/sched/jobs")
def api_sched_jobs():
    return {"schema": SCHEMA, **jobs(), "attribution": ATTR}


@router.get("/api/sched/executions")
def api_sched_exec():
    return {"schema": SCHEMA, **executions(), "attribution": ATTR}


@router.post("/api/sched/run")
def api_sched_run():
    return refused()


if __name__ == "__main__":
    print(json.dumps(census(), indent=1)[:2000])
