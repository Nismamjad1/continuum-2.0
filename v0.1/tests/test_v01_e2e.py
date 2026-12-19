from __future__ import annotations

import os

os.environ["VERTEX_MOCK_MODE"] = "true"
os.environ["PERSISTENCE_BACKEND"] = "sqlite"

from fastapi.testclient import TestClient
from src.app.api import app

client = TestClient(app)


def test_health_endpoint() -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert set(body["workflows"]) == {
        "field_capture_discovery",
        "living_company_memory",
        "autonomous_ops_call_assist",
    }


def test_all_three_slide_categories_and_hitl_resume() -> None:
    client.post("/demo/reset")

    for wf_id in (
        "field_capture_discovery",
        "living_company_memory",
        "autonomous_ops_call_assist",
    ):
        run_resp = client.post(
            "/run",
            json={
                "workflow_id": wf_id,
                "branch": "ALL",
                "employee_role": "DISPATCHER",
                "client_query": "Pausa Café",
                "notes_or_transcript": "Panne chambre froide urgente, vérifier contrat et devis.",
            },
        )
        assert run_resp.status_code == 200
        data = run_resp.json()
        assert data["status"] == "WAITING_HUMAN_APPROVAL"
        tid = data["thread_id"]

        # Resume LangGraph HITL checkpoint
        app_resp = client.post(
            f"/approve/{tid}",
            params={"status": "APPROVED", "approver": "Marion (CEO)", "note": "Verified"},
        )
        assert app_resp.status_code == 200
        assert app_resp.json()["status"] == "COMPLETED"
        assert app_resp.json()["state"]["audit_record"]["human_decision"]["status"] == "APPROVED"

    audits = client.get("/audit").json()
    assert len(audits) >= 3


def test_living_memory_correction_persists_on_next_run() -> None:
    client.post("/demo/reset")
    run1 = client.post(
        "/run",
        json={
            "workflow_id": "living_company_memory",
            "client_query": "Pausa Café",
            "notes_or_transcript": "Check contract status",
        },
    ).json()
    cid = run1["state"]["client_360"]["canonical_id"]

    corr_resp = client.post(
        "/memory/correct",
        json={
            "canonical_id": cid,
            "field": "has_maintenance_contract",
            "corrected_value": True,
            "corrected_by": "Dispatch Lyon",
            "reason": "Signed this morning",
        },
    )
    assert corr_resp.status_code == 200

    run2 = client.post(
        "/run",
        json={
            "workflow_id": "living_company_memory",
            "client_query": "Pausa Café",
            "notes_or_transcript": "Re-check contract status after live override",
        },
    ).json()
    assert run2["state"]["client_360"]["has_maintenance_contract"] is True
    assert "living_memory:human_override" in run2["state"]["client_360"]["source_refs"]
