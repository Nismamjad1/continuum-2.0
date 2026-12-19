from __future__ import annotations

import os

os.environ["VERTEX_MOCK_MODE"] = "true"
os.environ["PERSISTENCE_BACKEND"] = "sqlite"

from fastapi.testclient import TestClient
from src.app.api import ROLE_MEMORY, app

client = TestClient(app)


def test_role_scoped_vector_memory_and_rbac() -> None:
    stats = client.get("/memory/role-stats").json()
    assert stats["total_chunks"] >= 6
    assert "unified_company_memory" in stats["collections"]
    assert "role_mem_technician" in stats["collections"]
    assert "role_mem_collections" in stats["collections"]

    # Technician cannot see collections-only vector DB
    hits = ROLE_MEMORY.query_for_role("technician", "4 debtor groups EMI", top_k=5)
    assert all(h["collection"] in {"role_mem_technician", "unified_company_memory"} for h in hits)


def test_comprehensive_eval_scorecard_and_role_okrs() -> None:
    resp = client.get("/evals/scorecard")
    assert resp.status_code == 200
    sc = resp.json()
    assert sc["total_cases"] == 15
    assert sc["passed_cases"] == 15
    assert sc["pass_rate_pct"] == 100.0
    assert sc["deterministic_math_accuracy_pct"] == 100.0
    assert sc["injection_bypass_rate_pct"] == 0.0
    assert sc["abstention_accuracy_pct"] == 100.0
    assert sc["total_net_annual_ebitda_eur"] > 200_000.0
    assert len(sc["role_okrs"]) == 6


def test_observability_metrics_recorded_on_persona_run() -> None:
    client.post(
        "/persona/run",
        json={
            "role": "technician",
            "agency": "LYON",
            "client": "411LY0304",
            "part_ref": "SONDE-UNI-100",
            "duration_min": 75,
            "job_date": "2026-11-30",
            "text": "Remplacement sonde SONDE-UNI-100, 75 min, hors contrat.",
        },
    )
    metrics = client.get("/observability/metrics").json()
    assert metrics["total_runs"] >= 1
    assert metrics["citation_coverage_pct"] == 100.0
