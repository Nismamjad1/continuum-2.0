from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import gradio as gr
import yaml
from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse
from src.app.nocode_workflows import build_nocode_workflow_app
from src.app.ui import UI_CSS, UI_HEAD, UI_THEME, build_gradio_app
from src.contracts import MemoryCorrection, OrchestratorEvent
from src.crm.adapter import build_crm_adapter
from src.evals.okr_and_eval_harness import build_eval_and_okr_scorecard
from src.gateway.vertex import VertexAIGateway
from src.memory.prompt_cache_vector import TransitoryPromptCacheStore
from src.memory.role_vector_memory import RoleScopedUnifiedMemory
from src.memory.semantic import SemanticMemoryStore
from src.observability.activity import ActivityFeed
from src.observability.telemetry import AgentTraceEvent, ObservabilityLedger
from src.ontology.build_ontology_db import build_ontology_database
from src.ontology.langchain_tools import build_ontology_langchain_tools, export_tool_descriptions_json
from src.ontology.orm import BrevaneOntologyORM
from src.orchestrator.ceo_rag import CEORagService
from src.orchestrator.chain_of_command import ChainOfCommandService
from src.orchestrator.graph import BrevaneOrchestrator
from src.orchestrator.persona_graph import PERSONA_META, PersonaWorkflowGraph
from src.persistence.store import build_persistence_store
from src.prompts.templates import PROMPT_TEMPLATES
from src.tools.crm_tools import CRMToolSuite

CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "workflows.yaml"
CONFIG: dict[str, Any] = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))

# 1. Core Persistence, Vertex AI EU Gateway & Unified CRM
PERSISTENCE = build_persistence_store()
VERTEX = VertexAIGateway(CONFIG)
CRM = build_crm_adapter(PERSISTENCE)
MEMORY = SemanticMemoryStore(VERTEX, CONFIG)
TOOLS = CRMToolSuite(CRM, MEMORY, CONFIG)
ORCHESTRATOR = BrevaneOrchestrator(TOOLS, VERTEX, PERSISTENCE, CONFIG)

# 2. DuckDB Graph Ontology ORM + LangChain Tools + Transitory Prompt-Cache Vector DB
ORM = BrevaneOntologyORM()
if not ORM.db_path.exists():
    build_ontology_database(db_path=ORM.db_path)

ONTOLOGY_TOOLS = build_ontology_langchain_tools(ORM)
TOOL_CATALOG = export_tool_descriptions_json(
    ONTOLOGY_TOOLS, ORM.db_path.parent / "tool_descriptions.json"
)
PROMPT_CACHE = TransitoryPromptCacheStore(VERTEX)
ROLE_MEMORY = RoleScopedUnifiedMemory(VERTEX, ORM)
OBSERVABILITY = ObservabilityLedger()
ACTIVITY = ActivityFeed(PERSISTENCE)
PERSONA_GRAPH = PersonaWorkflowGraph(ORM, PROMPT_CACHE, VERTEX, PERSISTENCE, activity=ACTIVITY)
CEO_RAG = CEORagService(ORM, PROMPT_CACHE, VERTEX, activity=ACTIVITY)
CHAIN_SERVICE = ChainOfCommandService(ORM, PERSISTENCE, crm=CRM, persona_graph=PERSONA_GRAPH)

app = FastAPI(title="Brévane 2.0 Company Brain & AI Orchestrator", version="0.3.0")


@app.get("/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "version": "0.2.0",
        "crm_backend": type(CRM).__name__,
        "persistence_backend": type(PERSISTENCE).__name__,
        "ontology_db": str(ORM.db_path),
        "ontology_tools_count": len(ONTOLOGY_TOOLS),
        "transitory_prompt_cache": PROMPT_CACHE.stats(),
        "vector_memory_enabled": MEMORY.enabled,
        "vertex_mock_mode": VERTEX.mock_mode,
        "workflows": list(CONFIG["workflows"].keys()),
        "nocode_workflows_url": "/workflows",
    }


@app.get("/ontology/kpis")
def ontology_kpis() -> dict[str, Any]:
    return ORM.get_internal_kpis().model_dump()


@app.get("/ontology/fused-kpis")
def ontology_fused_kpis() -> dict[str, Any]:
    return ORM.get_fused_crm_kpis().model_dump()


@app.get("/ontology/fused-client/{query}")
def ontology_fused_client(query: str, limit: int = 5) -> list[dict[str, Any]]:
    return [c.model_dump() for c in ORM.get_fused_client_master(query=query, limit=limit)]


@app.get("/ontology/tools")
def ontology_tools() -> list[dict[str, Any]]:
    return TOOL_CATALOG


@app.get("/ontology/client/{query}")
def ontology_client(query: str, branch: str = "ALL") -> list[dict[str, Any]]:
    return [c.model_dump() for c in ORM.get_client_graph(client_query=query, branch=branch)]


@app.get("/ontology/payment-chasing")
def ontology_payment_chasing(
    branch: str = "ALL", min_days_overdue: int = 30, limit: int = 15
) -> list[dict[str, Any]]:
    return [
        i.model_dump()
        for i in ORM.get_payment_chasing_queue(
            branch=branch, min_days_overdue=min_days_overdue, limit=limit
        )
    ]


@app.get("/ontology/technicians")
def ontology_technicians(
    branch: str = "ALL", only_with_stock_gaps: bool = False, limit: int = 20
) -> list[dict[str, Any]]:
    return [
        t.model_dump()
        for t in ORM.get_technician_dispatch_brief(
            branch=branch, only_with_stock_gaps=only_with_stock_gaps, limit=limit
        )
    ]


@app.get("/ontology/sales")
def ontology_sales(
    branch: str = "ALL", status: str = "sans_reponse", limit: int = 15
) -> list[dict[str, Any]]:
    return [q.model_dump() for q in ORM.get_sales_quote_pipeline(branch=branch, status=status, limit=limit)]


@app.get("/ontology/hr")
def ontology_hr(branch: str = "ALL") -> list[dict[str, Any]]:
    return [h.model_dump() for h in ORM.get_hr_workforce_metrics(branch=branch)]


@app.get("/ontology/debtor-groups")
def ontology_debtor_groups(branch: str = "ALL") -> list[dict[str, Any]]:
    return [g.model_dump() for g in ORM.get_debtor_4_groups_summary(branch=branch)]


@app.get("/ontology/van-kit")
def ontology_van_kit(limit: int = 15) -> dict[str, Any]:
    return ORM.get_van_kit_and_waiting_in_stock(limit=limit)


@app.get("/ontology/followup-sales")
def ontology_followup_sales(limit: int = 10) -> dict[str, Any]:
    return ORM.get_followup_sales_and_compliance(limit=limit)


@app.get("/ontology/price-job")
def ontology_price_job(
    branch: str = "PARIS",
    duration_min: int = 60,
    contract_tier: str = "NONE",
    part_ref: str | None = None,
) -> dict[str, Any]:
    return ORM.compute_deterministic_job_price(
        branch=branch,
        duration_min=duration_min,
        contract_tier=contract_tier,
        part_refs=[part_ref] if part_ref else [],
    ).model_dump()


@app.get("/cache/stats")
def cache_stats() -> dict[str, Any]:
    return PROMPT_CACHE.stats()


@app.post("/run")
def run_workflow(evt: OrchestratorEvent) -> dict[str, Any]:
    tid = evt.request_id or f"WF-{str(uuid.uuid4())[:6].upper()}"
    return ORCHESTRATOR.run_event(
        {
            "request_id": tid,
            "workflow_id": evt.workflow_id,
            "branch": evt.branch,
            "employee_role": evt.employee_role,
            "client_query": evt.client_query,
            "transcript": evt.notes_or_transcript,
            "audio_file_path": evt.audio_file_path,
        }
    )


@app.post("/approve/{thread_id}")
def approve(
    thread_id: str,
    status: str = "APPROVED",
    approver: str = "Marion (CEO)",
    note: str = "",
) -> dict[str, Any]:
    return ORCHESTRATOR.resume_approval(thread_id, status=status, approver=approver, note=note)


@app.post("/memory/correct")
def correct_memory(corr: MemoryCorrection) -> dict[str, Any]:
    return {"updated": CRM.apply_memory_correction(corr)}


@app.get("/audit")
def list_audit(limit: int = 25) -> list[dict[str, Any]]:
    return PERSISTENCE.list_audits(limit=limit)


@app.post("/demo/reset")
def reset_demo() -> dict[str, str]:
    CRM.reset_demo_state()
    ACTIVITY.reset()
    return {"status": "demo_state_reset"}


@app.get("/notifications")
def list_notifications() -> list[dict[str, str]]:
    return CEO_RAG.get_notifications_feed()


@app.get("/activity")
def list_activity(limit: int = 20) -> dict[str, Any]:
    """Live feed of what the assistants prepared and what people decided (shown on the CEO screen)."""
    return CEO_RAG.get_activity(limit=limit)


@app.post("/ceo/chat")
def ceo_chat(payload: dict[str, str]) -> dict[str, Any]:
    q = (payload.get("question") or "").strip()
    ans, cites = CEO_RAG.answer_ceo_query(q)
    return {"question": q, "answer_markdown": ans, "citations": cites}


@app.post("/ceo/answer")
def ceo_answer(payload: dict[str, str]) -> dict[str, Any]:
    """Structured answer: computed figures, chart data and the definition of every figure."""
    return CEO_RAG.answer((payload.get("question") or "").strip())


@app.get("/observability/metrics")
def observability_metrics() -> dict[str, Any]:
    return OBSERVABILITY.summary()


@app.get("/memory/role-stats")
def memory_role_stats() -> dict[str, Any]:
    return ROLE_MEMORY.stats()


@app.get("/evals/scorecard")
def evals_scorecard() -> dict[str, Any]:
    out = ORM.db_path.parent.parent / "evals" / "05_eval_and_roi_scorecard.json"
    return build_eval_and_okr_scorecard(ORM, ROLE_MEMORY, save_path=out).model_dump()


@app.get("/prompts")
def list_prompt_templates() -> list[dict[str, Any]]:
    return [
        {
            "template_id": t.template_id,
            "name": t.name,
            "output_fields": t.output_fields,
            "rules_count": len(t.rules),
        }
        for t in PROMPT_TEMPLATES.values()
    ]


@app.post("/persona/run")
def run_persona_workflow(payload: dict[str, Any]) -> dict[str, Any]:
    req_id = payload.get("request_id") or f"BG-{str(uuid.uuid4())[:6].upper()}"
    res = PERSONA_GRAPH.run_persona({**payload, "request_id": req_id})
    st = res.get("state", {})
    OBSERVABILITY.record(
        AgentTraceEvent(
            request_id=req_id,
            role=str(st.get("role", payload.get("role", "unknown"))),
            workflow="persona_8step_langgraph",
            latency_ms=float(st.get("latency_ms", 0.0)),
            cost_eur=float(st.get("estimated_cost_eur", 0.0)),
            citations_count=len(st.get("draft", {}).get("citations", [])),
            guardrails_triggered=list(st.get("checks", [])),
            hitl_status=str(res.get("status", "COMPLETED")),
        )
    )
    return res


@app.post("/persona/decide/{thread_id}")
def decide_persona_workflow(
    thread_id: str,
    decision: str = "VALIDE",
    approver: str = "Opérateur",
    note: str = "",
) -> dict[str, Any]:
    try:
        return PERSONA_GRAPH.decide_persona(thread_id, decision=decision, approver=approver, note=note)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Demande inconnue ou expirée : relancez-la.") from exc


@app.get("/brain/chain")
def brain_chain_overview(limit: int = 30) -> dict[str, Any]:
    """Live Chain-of-Command graph & cross-profile handoffs from the Unified Memory Brain."""
    return CHAIN_SERVICE.get_chain_overview(limit=limit)


@app.get("/brain/inbox/{role}")
def brain_role_inbox(role: str, limit: int = 10) -> dict[str, Any]:
    """Incoming handoffs routed to a specific role from upstream profiles."""
    if role not in PERSONA_META:
        raise HTTPException(status_code=404, detail=f"Unknown role: {role}")
    return {"role": role, "handoffs": CHAIN_SERVICE.get_inbox(role, limit=limit)}


@app.get("/brain/client/{client_ref}")
def brain_client_memory(client_ref: str) -> dict[str, Any]:
    """Unified Memory Brain dossier for one client: DuckDB 360 + overrides + cross-role timeline."""
    return CHAIN_SERVICE.get_client_memory(client_ref)


@app.post("/brain/demo-chain")
def brain_run_demo_chain(approver: str = "Demo Orchestrator") -> dict[str, Any]:
    """Run an end-to-end 5-profile orchestrated chain (Technician -> Devis -> Legal F-Gas -> Collections -> Direction)."""
    return CHAIN_SERVICE.run_unified_chain_demo(approver=approver)


@app.get("/workflow")
def redirect_workflow_singular() -> RedirectResponse:
    return RedirectResponse(url="/workflows/?ui=canvas&__theme=light")


@app.get("/workflows")
def redirect_workflows_noslash() -> RedirectResponse:
    return RedirectResponse(url="/workflows/?ui=canvas&__theme=light")


# Mount Gradio No-Code Multi-Role Workflow Canvas at /workflows and Operator Desk at /
nocode_wf = build_nocode_workflow_app(ORM, PROMPT_CACHE, VERTEX)
app = gr.mount_gradio_app(app, nocode_wf, path="/workflows")

demo_ui = build_gradio_app(
    CRM,
    ORCHESTRATOR,
    PERSISTENCE,
    CONFIG,
    orm=ORM,
    vertex=VERTEX,
    persona_graph=PERSONA_GRAPH,
    prompt_cache=PROMPT_CACHE,
    ceo_rag=CEO_RAG,
    chain_service=CHAIN_SERVICE,
)
app = gr.mount_gradio_app(app, demo_ui, path="/", theme=UI_THEME, css=UI_CSS, head=UI_HEAD)
