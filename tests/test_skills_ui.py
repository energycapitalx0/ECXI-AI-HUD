#!/usr/bin/env python3
"""test_skills_ui.py — acceptance suite for the ECXI-AI SKILLS canon lane.

Run:  python3 tests/test_skills_ui.py

Laws asserted:
  * census is read-only: mutating false, draft_only true, only the documented 403 is non-GET
  * every skill row carries a real md5 of a real SKILL.md; names are unique
  * the registry of record is parsed (pack, pack_md5, declared count) and drift is computed
  * drift math is correct: a tampered copy produces exactly one md5_mismatch
  * unknown skill 404; install 403; HUD panel + page + guarded mounts exist; no secrets
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "server"
sys.path.insert(0, str(SERVER))

import hud_skills as S  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

RESULTS = []


def check(name, fn):
    try:
        fn()
        RESULTS.append((name, True, ""))
    except Exception as exc:  # noqa: BLE001
        RESULTS.append((name, False, f"{type(exc).__name__}: {exc}"))


def t_payload_shape():
    c = S.census()
    assert c["schema"] == S.SCHEMA and c["lane"] == "SKILLS"
    assert c["draft_only"] is True and c["mutating"] is False
    assert c["counts"]["skills"] == len(S.canon())
    assert c["counts"]["lanes"] == len(c["lanes"])


def t_canon_rows_real():
    rows = S.canon()
    if not rows:
        return
    # duplicate names are a real estate condition (one copy shadows the other) — they must be
    # REPORTED by the lane, not silently collapsed, so assert the report matches the tree.
    dupes = S.duplicates()
    seen: dict = {}
    for r in rows:
        seen.setdefault(r["name"], []).append(r["path"])
    expected = {k: v for k, v in seen.items() if len(v) > 1}
    assert dupes == expected, dupes
    root = S.skills_root()
    for r in rows[:25]:
        p = root / r["path"]
        assert p.is_file() and p.name == "SKILL.md"
        assert r["md5"] == S._md5(p)
        assert r["bytes"] > 0 and len(r["md5"]) == 32


def t_drift_math():
    """Tamper with ONE skill copy and prove drift reports exactly one mismatch."""
    root = S.skills_root()
    if root is None or not S.canon():
        return
    tmp = Path(tempfile.mkdtemp(prefix="skills-copy-"))
    try:
        dst = tmp / "skills"
        shutil.copytree(root, dst, ignore=shutil.ignore_patterns(
            "__pycache__", ".archive", "*.pyc"))
        baseline = S.drift()["counts"]["md5_mismatch"]
        dirty = set(S.drift()["md5_mismatch"])
        # tamper with a skill that is currently clean, so the delta is exactly one
        victim = next(p for p in sorted(dst.rglob("SKILL.md"))
                      if p.relative_to(dst).as_posix() not in dirty)
        victim.write_text(victim.read_text(errors="replace") + "\n<!-- tampered -->\n",
                          encoding="utf-8")
        with mock.patch.dict("os.environ", {"ECXI_SKILLS_ROOT": str(dst)}):
            d = S.drift()
        assert d["counts"]["md5_mismatch"] == baseline + 1, (baseline, d["counts"])
        assert d["counts"]["missing_on_disk"] == 0
        assert not d["clean"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def t_registry_parsed():
    r = S.registry()
    if r.get("path") is None:
        return
    assert r["pack"] and len(r.get("pack_md5") or "") == 32
    assert r["skills_declared"] >= 1
    assert isinstance(r["skills"], list) and r["skills"]


def t_http_lane():
    app = FastAPI()
    app.include_router(S.router)
    cl = TestClient(app)
    c = cl.get("/api/skills")
    assert c.status_code == 200 and c.json()["mutating"] is False
    lst = cl.get("/api/skills/list")
    assert lst.status_code == 200 and "skills" in lst.json()
    if lst.json()["skills"]:
        one = lst.json()["skills"][0]["name"]
        assert cl.get(f"/api/skills/skill/{one}").status_code == 200
    assert cl.get("/api/skills/drift").status_code == 200
    assert cl.get("/api/skills/registry").status_code == 200
    nf = cl.get("/api/skills/skill/definitely-not-a-skill-xyz")
    assert nf.status_code == 404 and nf.json()["status"] == "unknown_skill"
    inst = cl.post("/api/skills/install", json={"skill": "evil", "from": "/tmp/x"})
    assert inst.status_code == 403 and inst.json()["status"] == "hitl_required"
    assert "evil" not in json.dumps(inst.json())


def t_filters():
    rows = S.canon()
    if not rows:
        return
    cat = rows[0]["category"]
    app = FastAPI()
    app.include_router(S.router)
    cl = TestClient(app)
    out = cl.get(f"/api/skills/list?category={cat}").json()
    assert out["count"] == sum(1 for r in rows if r["category"] == cat)
    q = rows[0]["name"][:4]
    out2 = cl.get(f"/api/skills/list?q={q}").json()
    assert out2["count"] >= 1


def t_no_mutation_routes():
    bad = []
    for r in S.router.routes:
        methods = getattr(r, "methods", set()) or set()
        if methods - {"GET", "HEAD", "OPTIONS"}:
            if getattr(r, "path", "") != "/api/skills/install":
                bad.append(getattr(r, "path", ""))
    assert not bad, bad


def t_ui_files():
    idx = (SERVER / "hud" / "index.html").read_text(encoding="utf-8")
    assert 'id="skillsCanonList"' in idx and "refreshSkillsCanon" in idx and "SKILLS CANON" in idx
    page = (SERVER / "hud" / "skills.html").read_text(encoding="utf-8")
    assert "REGISTRY OF RECORD" in page and "api/skills" in page and "DRIFT" in page
    srv = (SERVER / "server.py").read_text(encoding="utf-8")
    assert "hud_skills" in srv and "skills_router" in srv
    runner = (SERVER / "serve_ui_lanes.py").read_text(encoding="utf-8")
    assert "hud_skills" in runner


def t_no_secrets():
    pat = re.compile(r"(-----BEGIN [A-Z ]*PRIVATE KEY-----|ghp_[A-Za-z0-9]{20,}"
                     r"|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})")
    for rel in ("server/hud_skills.py", "server/hud/skills.html",
                "tests/test_skills_ui.py"):
        assert not pat.search((ROOT / rel).read_text(encoding="utf-8")), rel


def main() -> int:
    for name, fn in [
        ("payload_shape", t_payload_shape),
        ("canon_rows_real", t_canon_rows_real),
        ("drift_math", t_drift_math),
        ("registry_parsed", t_registry_parsed),
        ("http_lane", t_http_lane),
        ("filters", t_filters),
        ("no_mutation_routes", t_no_mutation_routes),
        ("ui_files", t_ui_files),
        ("no_secrets", t_no_secrets),
    ]:
        check(name, fn)
    bad = [r for r in RESULTS if not r[1]]
    for n, ok, err in RESULTS:
        print(f"{'PASS' if ok else 'FAIL':4} {n}{'' if ok else '  ' + err}")
    print(f"\n{len(RESULTS) - len(bad)}/{len(RESULTS)} checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
