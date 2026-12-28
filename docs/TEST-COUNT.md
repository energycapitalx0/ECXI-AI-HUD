# Test count of record

18 lanes, one suite each. Counted, not estimated:

| lane | suite | checks |
|---|---|---|
| KALI | test_kali_ui | 9 |
| PENTAGI | test_pentagi_ui | 9 |
| MALTEGO | test_maltego_ui | 9 |
| ESTATE | test_estate_ui | 9 |
| SKILLS | test_skills_ui | 9 |
| MODELS | test_models_ui | 10 |
| RAG | test_rag_ui | 10 |
| GATES | test_gates_ui | 10 |
| OPS | test_ops_ui | 10 |
| APPROVALS | test_approvals_ui | 9 |
| AUDIT | test_audit_ui | 10 |
| OBSERVE | test_observe_ui | 11 |
| ALERTS | test_alerts_ui | 10 |
| DASHBOARD | test_dashboard_ui | 11 |
| REVERSED | test_reversed_ui | 9 |
| THIN | test_thin_ui | 9 |
| INCIDENTS | test_incidents_ui | 9 |
| INTEROP | test_interop_ui | 12 |
| **total** | | **175** |

Arithmetic: 9 x 10 = 90 (KALI, PENTAGI, MALTEGO, ESTATE, SKILLS, APPROVALS, REVERSED, THIN,
INCIDENTS, ALERTS is 10 so excluded) — written out properly: nine lanes at 9 (KALI, PENTAGI,
MALTEGO, ESTATE, SKILLS, APPROVALS, REVERSED, THIN, INCIDENTS) = 81, six at 10 (MODELS, RAG, GATES,
OPS, AUDIT, ALERTS) = 60, two at 11 (OBSERVE, DASHBOARD) = 22, one at 12 (INTEROP) = 12.
81 + 60 + 22 + 12 = 175.

Correction of record: an earlier session report said "173/173 across 17 lanes". The per-suite
figures were right; the addition was wrong (163, not 173). This table is generated from the
registry's per-lane `tests` fields — if a lane's suite changes size, update the lane entry and
this table together.

```
python3 - <<'PY'
import json; d=json.load(open('/root/.hermes/registries/ECXI-UI-WIRING-ECXI-AI-KALI-20261228.json'))
print(d["tests_total"], sorted((k, v["tests"]) for k, v in d["lanes"].items()))
PY
```

POWERED BY ECXI · MANAGED BY ENERGY CAPITAL LLC
