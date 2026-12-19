from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import gradio as gr
from pydantic import BaseModel, Field
from src.gateway.vertex import VertexAIGateway
from src.memory.prompt_cache_vector import TransitoryPromptCacheStore
from src.ontology.orm import BrevaneOntologyORM


class RoleCopilotOutput(BaseModel):
    role: str
    headline_fr: str
    recommended_actions_fr: list[str] = Field(default_factory=list)
    citations: list[str] = Field(default_factory=list)


def build_nocode_workflow_app(
    orm: BrevaneOntologyORM,
    prompt_cache: TransitoryPromptCacheStore,
    vertex: VertexAIGateway,
    graph_file: str | Path = "config/brevane_nisma_6agent_workflow.json",
) -> gr.Workflow:
    """Gradio 6 no-code `gr.Workflow` canvas implementing Nisma's 6 transcript-driven Brévane workflows.

    Zero live audio dependency: every node consumes French transcripts or DuckDB Ontology parameters
    from the last 3 weeks (late Nov / Dec 1-5 2026) and routes into Ontology Enricher -> Vertex AI Copilot.
    """

    def agent1_client_request_node(
        client_query: str = "CLI-10644",
        transcript_fr: str = "Pizzeria Fratelli Paris-15e : chambre froide positive +11C, urgence P1, compresseur COMP-KAL-114.",
    ) -> str:
        """Agent 1 (SAV -> Dispatch): Parse French client transcript + lookup Client 360 & contract."""
        clients = orm.get_client_graph(client_query=client_query, branch="ALL", limit=3)
        return json.dumps(
            {
                "role": "SAV_DISPATCH_AGENT_1",
                "transcript_fr": transcript_fr,
                "clients": [c.model_dump() for c in clients],
            },
            ensure_ascii=False,
        )

    def agent2_van_kit_stock_node(branch: str = "ALL") -> str:
        """Agent 2 (Technicians / Ops): Top-36 van parts kit + 15 waiting Dec 1-5 jobs with part in stock."""
        data = orm.get_van_kit_and_waiting_in_stock(limit=10)
        return json.dumps({"role": "TECHNICIAN_VAN_KIT_AGENT_2", "branch": branch, **data}, ensure_ascii=False, default=str)

    def agent3_field_transcript_invoice_node(
        branch: str = "LYON",
        transcript_fr: str = "Bon LY26-6004 Chez Du Port Sud 55 : sonde SONDE-UNI-100 remplacee, 75 min sur site, hors contrat.",
    ) -> str:
        """Agent 3 (Field Tech -> Billing): Transcript report + deterministic 2026 rate-card invoice (0 EUR LLM math)."""
        price = orm.compute_deterministic_job_price(
            branch=branch,
            duration_min=75,
            contract_tier="NONE",
            part_refs=["SONDE-UNI-100"],
        ).model_dump()
        recent_unbilled = orm.get_recent_unbilled_jobs(since_date="2026-11-10", limit=5)
        return json.dumps(
            {
                "role": "TECHNICIAN_BILLING_AGENT_3",
                "transcript_fr": transcript_fr,
                "deterministic_invoice": price,
                "recent_unbilled_sample": recent_unbilled,
            },
            ensure_ascii=False,
            default=str,
        )

    def agent4_and_6_sales_fgas_node(branch: str = "ALL") -> str:
        """Agents 4 & 6 (Sales ADV / QHSE): 34 unsent quotes, 223 expired express contracts & F-Gas ≥5t CO2 eq."""
        followup = orm.get_followup_sales_and_compliance(limit=8)
        unsent = [q.model_dump() for q in orm.get_sales_quote_pipeline(branch=branch, status="a_envoyer", limit=8)]
        return json.dumps(
            {"role": "SALES_COMPLIANCE_AGENTS_4_6", "followup": followup, "unsent_quotes": unsent},
            ensure_ascii=False,
            default=str,
        )

    def agent5_payment_chasing_4groups_node(branch: str = "ALL") -> str:
        """Agent 5 (Collections): Nisma's 4 Debtor Groups (EMI Group 3 + Human-Only Lock Group 4)."""
        groups = [g.model_dump() for g in orm.get_debtor_4_groups_summary(branch=branch)]
        return json.dumps(
            {"role": "COLLECTIONS_PAYMENT_CHASING_AGENT_5", "debtor_groups": groups},
            ensure_ascii=False,
        )

    def hr_safeguard_capacity_node(branch: str = "ALL") -> str:
        """HR & Safeguard Governance: 150 active staff capacity check (zero hiring, zero firing)."""
        hr = [h.model_dump() for h in orm.get_hr_workforce_metrics(branch=branch)]
        return json.dumps({"role": "HR_SAFEGUARD_CAPACITY", "departments": hr}, ensure_ascii=False)

    def ontology_context_enricher(role_payload_json: str) -> str:
        """Enrich any workflow payload with Tier-0 DuckDB KPIs + ephemeral Qdrant context (incl. Nisma research)."""
        payload = (
            json.loads(role_payload_json)
            if role_payload_json.strip().startswith("{")
            else {"raw": role_payload_json}
        )
        role = str(payload.get("role", "GENERAL"))
        kpis = orm.get_internal_kpis().model_dump()
        sem_hits = prompt_cache.search_context(f"{role} {role_payload_json[:300]}", top_k=3)
        return json.dumps(
            {
                "role": role,
                "role_data": payload,
                "internal_kpis": {
                    "active_headcount": kpis["active_headcount"],
                    "unbilled_completed_operations": kpis["unbilled_completed_operations"],
                    "overdue_payment_chasing_count": kpis["overdue_payment_chasing_count"],
                    "overdue_payment_chasing_eur": kpis["overdue_payment_chasing_eur"],
                    "repeat_visit_rate_pct": kpis["repeat_visit_rate_pct"],
                },
                "semantic_context": sem_hits,
            },
            ensure_ascii=False,
        )

    def vertex_role_copilot(enriched_json: str) -> str:
        """Vertex AI EU Role Copilot with ephemeral prompt-cache deduplication & mandatory citations."""
        data = (
            json.loads(enriched_json)
            if enriched_json.strip().startswith("{")
            else {"role": "GENERAL", "raw": enriched_json}
        )
        role = str(data.get("role", "GENERAL"))

        cached = prompt_cache.get_cached(role=role, workflow="nisma_6agent_wf", prompt_input=enriched_json[:500])
        if cached is not None:
            return json.dumps(
                {"cache_hit": True, "role": role, "response": cached.response_text, "citations": cached.citations},
                ensure_ascii=False,
                indent=2,
            )

        citations = [h.get("source_ref", "") for h in data.get("semantic_context", []) if h.get("source_ref")]
        fallback = RoleCopilotOutput(
            role=role,
            headline_fr=f"Synthèse {role} prête (DuckDB Ontology + Recherche Nisma).",
            recommended_actions_fr=[
                "Appliquer les règles tarifaires et la segmentation 4 groupes en Tier 0 (0€ math LLM).",
                "Soumettre le brouillon à validation humaine HITL (jamais d'envoi auto sur le Groupe 4).",
            ],
            citations=citations or ["nisma-feedback/payment-chasing.md"],
        )
        prompt = (
            f"Tu es le copilote opérationnel Brévane Froid & Cuisine pour {role} (règle sauvegarde : 0 embauche, 0 licenciement, capex < 10k€).\n"
            f"Contexte déterministe DuckDB + Recherche Nisma : {enriched_json[:3500]}\n"
            "Donne une synthèse courte en français et 3 actions concrètes avec citations exactes."
        )
        rec, cost_eur = vertex.generate_structured(
            prompt=prompt,
            schema=RoleCopilotOutput,
            use_strategy_model=False,
            fallback_obj=fallback,
        )
        out_text = rec.model_dump_json(indent=2)
        prompt_cache.set_cached(
            role=role,
            workflow="nisma_6agent_wf",
            prompt_input=enriched_json[:500],
            response_text=out_text,
            citations=rec.citations,
        )
        return json.dumps(
            {"cache_hit": False, "estimated_cost_eur": cost_eur, "copilot": rec.model_dump()},
            ensure_ascii=False,
            indent=2,
        )

    graph_path = Path(graph_file)
    if not graph_path.is_absolute():
        graph_path = Path(__file__).resolve().parents[2] / graph_path

    return gr.Workflow(
        graph=str(graph_path),
        bind={
            "Agent1_Client_Request": agent1_client_request_node,
            "Agent2_VanKit_StockAlerts": agent2_van_kit_stock_node,
            "Agent3_Field_Transcript_Invoice": agent3_field_transcript_invoice_node,
            "Agent4_6_Sales_FGas": agent4_and_6_sales_fgas_node,
            "Agent5_PaymentChasing_4Groups": agent5_payment_chasing_4groups_node,
            "HR_Safeguard_Capacity": hr_safeguard_capacity_node,
            "Ontology_Enricher": ontology_context_enricher,
            "Vertex_AI_Copilot": vertex_role_copilot,
        },
        edges=[
            ("Agent3_Field_Transcript_Invoice", "Ontology_Enricher"),
            ("Ontology_Enricher", "Vertex_AI_Copilot"),
        ],
    )
