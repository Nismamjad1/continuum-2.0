from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from src.contracts import AgentGraphState, Client360, StrategyRecommendation
from src.gateway.vertex import VertexAIGateway
from src.persistence.store import PersistenceStore
from src.tools.crm_tools import CRMToolSuite


class BrevaneOrchestrator:
    """Modular LangGraph StateGraph orchestrating all 3 Brévane 2.0 task categories.

    1. field_capture_discovery     — French van voice/text intake + contradiction discovery
    2. living_company_memory       — Unified Paris+Lyon + comms + live human corrections
    3. autonomous_ops_call_assist  — Call-assist, instant quote/upsell + HITL approval gate
    """

    def __init__(
        self,
        tools: CRMToolSuite,
        vertex: VertexAIGateway,
        persistence: PersistenceStore,
        config: dict[str, Any],
        checkpoint_db: str = ".local_state/langgraph_checkpoints.sqlite",
    ) -> None:
        self.tools = tools
        self.vertex = vertex
        self.persistence = persistence
        self.config = config
        db_path = Path(checkpoint_db)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self.checkpointer = SqliteSaver(self.conn)
        self.graph = self._compile_graph()

    def _compile_graph(self) -> Any:
        builder = StateGraph(AgentGraphState)
        builder.add_node("intake_vsa", self._node_intake_vsa)
        builder.add_node("enrich_crm_and_memory", self._node_enrich)
        builder.add_node("policy_and_strategy", self._node_strategy)
        builder.add_node("hitl_approval_gate", self._node_hitl_gate)
        builder.add_node("commit_and_audit", self._node_commit_audit)

        builder.add_edge(START, "intake_vsa")
        builder.add_edge("intake_vsa", "enrich_crm_and_memory")
        builder.add_edge("enrich_crm_and_memory", "policy_and_strategy")
        builder.add_conditional_edges(
            "policy_and_strategy",
            lambda s: "hitl_approval_gate" if s.get("requires_hitl") else "commit_and_audit",
        )
        builder.add_edge("hitl_approval_gate", "commit_and_audit")
        builder.add_edge("commit_and_audit", END)
        return builder.compile(checkpointer=self.checkpointer)

    def _node_intake_vsa(self, state: AgentGraphState) -> dict[str, Any]:
        transcript = state.get("transcript", "")
        if state.get("audio_file_path"):
            transcript = self.vertex.transcribe_audio_fr(state["audio_file_path"])
        return {"transcript": transcript}

    def _node_enrich(self, state: AgentGraphState) -> dict[str, Any]:
        wf_id = state.get("workflow_id", "autonomous_ops_call_assist")
        c360 = self.tools.fetch_client_360(state["client_query"], branch=state.get("branch", "ALL"))
        sem = self.tools.fetch_semantic_history(c360.display_name, state.get("transcript", ""))
        rules, flags = self.tools.evaluate_deterministic_rules(c360, workflow_id=wf_id)
        return {
            "client_360": c360.model_dump(),
            "semantic_context": sem,
            "triggered_rules": rules,
            "risk_flags": flags,
        }

    def _node_strategy(self, state: AgentGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        wf_id = state.get("workflow_id", "autonomous_ops_call_assist")
        c360 = Client360(**state["client_360"])
        rules = state.get("triggered_rules", [])
        flags = list(state.get("risk_flags", []))
        wf_cfg = self.config["workflows"].get(wf_id, {})

        top_rule = rules[0] if rules else None
        action_type_map = {
            "field_capture_discovery": "LOG_FIELD_REPORT",
            "living_company_memory": "UPDATE_CRM_MEMORY",
            "autonomous_ops_call_assist": "DRAFT_QUOTE" if top_rule else "NONE",
        }
        proposed_type = action_type_map.get(wf_id, "NONE")

        fallback = StrategyRecommendation(
            urgency="HIGH" if flags else "MEDIUM",
            employee_notification_fr=(
                f"[{wf_cfg.get('category', wf_id)}] {c360.display_name} ({'/'.join(c360.branches)}) : "
                f"{c360.historical_visits_count} visites, {c360.unbilled_jobs_count} non facturées, "
                f"contrat={'OUI' if c360.has_maintenance_contract else 'NON'}."
            ),
            selling_strategy_fr=(
                f"{top_rule['offer_fr']} — {top_rule['pitch_hint']}"
                if top_rule
                else "Synchroniser les faits terrain dans la mémoire unifiée et vérifier le parc équipements."
            ),
            proposed_action_type=proposed_type,  # type: ignore[arg-type]
            proposed_action_payload={
                "canonical_id": c360.canonical_id,
                "workflow_id": wf_id,
                "offer": top_rule["offer_fr"] if top_rule else "Sync Mémoire Terrain",
            },
            estimated_euro_impact=float(top_rule["default_value_eur"]) if top_rule else 0.0,
            citations=c360.source_refs + [s["source_ref"] for s in state.get("semantic_context", [])[:2]],
        )

        prompt = (
            "Tu es l'orchestrateur unifié Paris+Lyon de Brévane Froid & Cuisine (sauvegarde : 0 embauche, 0 licenciement).\n"
            f"Catégorie workflow : {wf_cfg.get('category', wf_id)} ({wf_cfg.get('description', '')})\n"
            f"Rôle employé : {state.get('employee_role')}\n"
            f"Notes / Audio transcrit : {state.get('transcript')}\n"
            f"Fiche Client 360 (vérité SQL déterministe) : {json.dumps(state['client_360'], ensure_ascii=False)}\n"
            f"Règles déterministes déclenchées : {json.dumps(rules, ensure_ascii=False)}\n"
            f"Mémoire sémantique (context-en / emails / Teams) : {json.dumps(state.get('semantic_context', []), ensure_ascii=False)}\n"
            "Génère une notification claire en français, une action concrète et cite uniquement les source_refs fournies."
        )

        rec, cost_eur = self.vertex.generate_structured(
            prompt=prompt,
            schema=StrategyRecommendation,
            use_strategy_model=bool(wf_cfg.get("use_strategy_model", False)),
            fallback_obj=fallback,
        )

        hitl_cap = float(self.config["hitl_policy"]["require_approval_above_eur"])
        hitl_flags = set(self.config["hitl_policy"]["require_approval_on_flags"])
        if rec.proposed_action_type != "NONE":
            flags.append("CRM_WRITE_PROPOSAL")
        requires_hitl = bool(
            rec.estimated_euro_impact >= hitl_cap or any(f in hitl_flags for f in flags)
        )

        return {
            "recommendation": rec.model_dump(),
            "risk_flags": sorted(set(flags)),
            "requires_hitl": requires_hitl,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "estimated_cost_eur": cost_eur,
        }

    def _node_hitl_gate(self, state: AgentGraphState) -> dict[str, Any]:
        decision = interrupt(
            {
                "request_id": state["request_id"],
                "workflow_id": state.get("workflow_id"),
                "risk_flags": state.get("risk_flags", []),
                "recommendation": state.get("recommendation", {}),
                "client_360": state.get("client_360", {}),
            }
        )
        return {"human_decision": decision}

    def _node_commit_audit(self, state: AgentGraphState) -> dict[str, Any]:
        record = {
            "request_id": state["request_id"],
            "workflow_id": state.get("workflow_id"),
            "canonical_id": state.get("client_360", {}).get("canonical_id"),
            "risk_flags": state.get("risk_flags", []),
            "human_decision": state.get("human_decision") or {"status": "AUTO_CLEARED_READ_ONLY"},
            "estimated_cost_eur": state.get("estimated_cost_eur", 0.0),
            "latency_ms": state.get("latency_ms", 0.0),
            "citations": state.get("recommendation", {}).get("citations", []),
        }
        saved = self.persistence.append_audit(record)
        return {"audit_record": saved}

    def run_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        cfg = {"configurable": {"thread_id": payload["request_id"]}}
        result = self.graph.invoke(payload, config=cfg)
        snapshot = self.graph.get_state(cfg)
        return {
            "status": "WAITING_HUMAN_APPROVAL" if snapshot.next else "COMPLETED",
            "thread_id": payload["request_id"],
            "state": result,
        }

    def resume_approval(
        self, thread_id: str, status: str, approver: str, note: str = ""
    ) -> dict[str, Any]:
        cfg = {"configurable": {"thread_id": thread_id}}
        decision = {"status": status, "approver": approver, "note": note}
        result = self.graph.invoke(Command(resume=decision), config=cfg)
        return {"status": "COMPLETED", "thread_id": thread_id, "state": result}
