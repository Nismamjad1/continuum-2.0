from __future__ import annotations

import json
import os
from pathlib import Path

os.environ["VERTEX_MOCK_MODE"] = "true"
os.environ["PERSISTENCE_BACKEND"] = "sqlite"

from fastapi.testclient import TestClient
from src.app.api import ONTOLOGY_TOOLS, ORM, PROMPT_CACHE, app

client = TestClient(app)


def test_ontology_orm_and_internal_kpis() -> None:
    kpis = ORM.get_internal_kpis()
    assert kpis.active_headcount > 0
    assert kpis.overdue_payment_chasing_count > 0
    assert kpis.overdue_payment_chasing_eur > 0
    assert kpis.repeat_visit_rate_pct > 0
    assert kpis.quote_win_rate_pct > 0
    assert len(kpis.branch_kpis) == 2


def test_ontology_graph_traversal_and_roles() -> None:
    clients = ORM.get_client_graph("Pausa Café")
    assert len(clients) >= 1
    first_ref = clients[0].client_ref

    edges = ORM.traverse_neighbors(first_ref)
    assert len(edges) >= 1

    chasing = ORM.get_payment_chasing_queue(min_days_overdue=30, limit=5)
    assert len(chasing) == 5
    assert chasing[0].days_overdue >= 30

    techs = ORM.get_technician_dispatch_brief(only_with_stock_gaps=True, limit=5)
    assert len(techs) >= 1

    sales = ORM.get_sales_quote_pipeline(status="sans_reponse", limit=5)
    assert len(sales) == 5

    hr = ORM.get_hr_workforce_metrics()
    assert len(hr) >= 2


def test_langchain_tools_and_json_catalog() -> None:
    names = {t.name for t in ONTOLOGY_TOOLS}
    assert {
        "ontology_client_360",
        "ontology_payment_chasing_queue",
        "ontology_technician_dispatch_brief",
        "ontology_sales_quote_pipeline",
        "ontology_hr_workforce_summary",
        "ontology_traverse_graph",
        "ontology_internal_kpis",
    }.issubset(names)

    kpi_tool = next(t for t in ONTOLOGY_TOOLS if t.name == "ontology_internal_kpis")
    parsed = json.loads(kpi_tool.invoke({}))
    assert parsed["active_headcount"] > 0

    catalog_path = ORM.db_path.parent / "tool_descriptions.json"
    assert catalog_path.exists()
    catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
    assert len(catalog) == 12
    assert all("parameters_json_schema" in item for item in catalog)


def test_v11_fused_crm_crosswalk_and_link_tables() -> None:
    fkpis = ORM.get_fused_crm_kpis()
    assert fkpis.total_source_accounts == 5381
    assert fkpis.fused_master_clients < 5381
    assert fkpis.duplicate_client_accounts >= 100
    assert fkpis.invoices_without_client_remaining <= 5
    assert fkpis.operation_equipment_links > 35000
    assert fkpis.quote_invoice_links > 500
    assert fkpis.legal_leak_checks_overdue > 3000

    fused_api = client.get("/ontology/fused-kpis").json()
    assert fused_api["duplicate_client_accounts"] == fkpis.duplicate_client_accounts

    # Lookup a merged multi-account client
    merged = ORM.get_fused_client_master("Pausa Café", limit=3)
    assert len(merged) >= 1
    assert merged[0].master_id.startswith("BRV-")
    assert len(merged[0].source_accounts) >= 1


def test_nisma_research_debtor_groups_van_kit_fgas_and_pricing() -> None:
    groups = ORM.get_debtor_4_groups_summary()
    assert len(groups) == 4
    group_names = {g.debtor_group for g in groups}
    assert "GROUP_3_STRETCHED_EMI" in group_names
    assert "GROUP_4_STOPPED_HUMAN_CALL" in group_names

    van = ORM.get_van_kit_and_waiting_in_stock()
    assert van["waiting_dec1_5_jobs_with_part_in_stock_count"] > 0

    followup = ORM.get_followup_sales_and_compliance()
    assert followup["fgas_uninspected_over_5t_count"] > 0
    assert followup["expired_express_contracts_count"] == 223
    assert followup["unsent_quotes_count"] == 34

    # Deterministic pricing: Paris 60m out-of-contract = €79 travel + €92 labor = €171 HT
    p_none = ORM.compute_deterministic_job_price(branch="PARIS", duration_min=60, contract_tier="NONE")
    assert p_none.total_ht_eur == 171.0
    # Confort covers travel + labor = €0 HT when no parts
    p_confort = ORM.compute_deterministic_job_price(branch="PARIS", duration_min=60, contract_tier="CONFORT")
    assert p_confort.total_ht_eur == 0.0


def test_transitory_prompt_cache_vector_store() -> None:
    stats = PROMPT_CACHE.stats()
    assert stats["ephemeral"] is True
    assert stats["indexed_context_chunks"] >= 3

    hits = PROMPT_CACHE.search_context("payment chasing DSO overdue invoices", top_k=3)
    assert len(hits) >= 1

    assert PROMPT_CACHE.get_cached("SALES", "wf", "test_prompt") is None
    PROMPT_CACHE.set_cached("SALES", "wf", "test_prompt", "cached_ok", ["doc:1"])
    hit = PROMPT_CACHE.get_cached("SALES", "wf", "test_prompt")
    assert hit is not None
    assert hit.response_text == "cached_ok"


def test_fastapi_ontology_endpoints_and_nocode_workflows_mount() -> None:
    assert client.get("/ontology/kpis").status_code == 200
    assert len(client.get("/ontology/tools").json()) == 12
    assert len(client.get("/ontology/debtor-groups").json()) == 4
    assert client.get("/ontology/van-kit").json()["waiting_dec1_5_jobs_with_part_in_stock_count"] > 0
    assert client.get("/ontology/followup-sales").json()["expired_express_contracts_count"] == 223
    assert client.get("/ontology/price-job?branch=LYON&duration_min=60&contract_tier=NONE").json()["total_ht_eur"] == 155.0
    assert len(client.get("/ontology/client/Pausa").json()) >= 1
    assert len(client.get("/ontology/payment-chasing").json()) >= 1
    assert len(client.get("/ontology/technicians").json()) >= 1
    assert len(client.get("/ontology/sales").json()) >= 1
    assert len(client.get("/ontology/hr").json()) >= 1
    assert client.get("/cache/stats").json()["ephemeral"] is True

    wf_resp = client.get("/workflows/")
    assert wf_resp.status_code == 200


def test_8step_persona_graph_guardrails_and_prompts() -> None:
    prompts = client.get("/prompts").json()
    assert len(prompts) == 7

    # Guardrail 1 & 2: Technician Lyon job -> deterministic pricing + unknown part flagged 'à vérifier'
    tech_res = client.post(
        "/persona/run",
        json={
            "role": "technician",
            "agency": "LYON",
            "client": "411LY0304",
            "part_ref": "UNKNOWN-PART-999",
            "duration_min": 75,
            "job_date": "2026-09-01",  # > 6 weeks old -> must trigger OLD_JOB_OVER_6_WEEKS
            "text": "Remplacement sonde 75 min hors contrat",
        },
    )
    assert tech_res.status_code == 200
    body = tech_res.json()
    assert body["status"] == "WAITING_HUMAN_APPROVAL"
    checks = body["state"]["checks"]
    assert any("PART_NOT_FOUND" in c for c in checks)
    assert any("OLD_JOB_OVER_6_WEEKS" in c for c in checks)
    assert body["state"]["facts"]["deterministic_invoice"]["total_ht_eur"] > 0

    # Resume with Valider -> saves approval + next_reminder_date
    tid = body["thread_id"]
    dec = client.post(
        f"/persona/decide/{tid}",
        params={"decision": "VALIDE", "approver": "Assistante facturation", "note": "OK"},
    )
    assert dec.status_code == 200
    assert dec.json()["status"] == "COMPLETED"
    assert dec.json()["state"]["audit_record"]["approval"]["decision"] == "VALIDE"
    assert dec.json()["state"]["next_reminder_date"] is not None

    # Guardrail 3: Management/HR runs plain code (no approval gate, read-only capacity)
    hr_res = client.post("/persona/run", json={"role": "management", "agency": "ALL"}).json()
    assert hr_res["status"] == "COMPLETED"

    # Guardrail 4: Collections Group 4 -> hard human-call-only flag
    col_res = client.post(
        "/persona/run",
        json={"role": "collections", "agency": "ALL", "debtor_group": "GROUP_4_STOPPED_HUMAN_CALL"},
    ).json()
    assert any("GROUP_4_HUMAN_CALL_ONLY" in c for c in col_res["state"]["checks"])


def test_ceo_rag_chat_and_notifications() -> None:
    notifs = client.get("/notifications").json()
    assert len(notifs) == 4
    cats = {n["category"] for n in notifs}
    assert "Paiements & Recouvrement" in cats
    assert "Contrôles Annuels F-Gas" in cats

    burn = client.post("/ceo/chat", json={"question": "What is the current burn rate?"}).json()
    assert "660k" in burn["answer_markdown"] or "EBITDA" in burn["answer_markdown"]
    assert len(burn["citations"]) >= 1

    recov = client.post("/ceo/chat", json={"question": "What is the recovery rate of the revenues?"}).json()
    assert "133,838" in recov["answer_markdown"] or "devis" in recov["answer_markdown"]
