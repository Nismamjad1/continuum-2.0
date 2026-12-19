from __future__ import annotations

import json
import re
import sqlite3
import time
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field
from src.gateway.vertex import VertexAIGateway
from src.memory.prompt_cache_vector import TransitoryPromptCacheStore
from src.ontology.orm import BrevaneOntologyORM
from src.orchestrator.chain_of_command import compute_handoffs
from src.orchestrator.followup_sales import FOLLOWUP_TONE, FollowUpSales
from src.orchestrator.voice_report import JOB_REPORT_PROMPT_SUFFIX, JobReportFields, JobReportReader, normalize, parse_minutes
from src.persistence.store import PersistenceStore
from src.prompts.templates import PROMPT_TEMPLATES, build_prompt

PersonaKey = Literal[
    "sav",
    "planner",
    "technician",
    "sales_admin",
    "qhse",
    "collections",
    "management",
]

PERSONA_META: dict[str, dict[str, Any]] = {
    "sav": {
        "label": "Chargé(e) de clientèle SAV (Agent 1 · Demande client)",
        "agent_box": "Agent 1",
        "template_extract": 1,
        "template_draft": 7,
        "approver_default": "Planificateur / Dispatch",
        "requires_approval": True,
    },
    "planner": {
        "label": "Planificateur / Dispatch (Agents 1 & 2 · Créneaux & pièces en stock)",
        "agent_box": "Agents 1 & 2",
        "template_extract": None,
        "template_draft": None,  # Plain code (van kit & stock match need no LLM prompt)
        "approver_default": "Directeur des opérations",
        "requires_approval": True,
    },
    "technician": {
        "label": "Technicien terrain (Agent 3 · Compte-rendu & facture déterministe)",
        "agent_box": "Agent 3",
        "template_extract": 2,
        "template_draft": 7,
        "approver_default": "Technicien + Assistante facturation",
        "requires_approval": True,
    },
    "sales_admin": {
        "label": "Assistante ADV Devis (Agent 4 · Devis & renouvellements)",
        "agent_box": "Agent 4",
        "template_extract": None,
        "template_draft": 3,
        "approver_default": "Assistante ADV Devis",
        "requires_approval": True,
    },
    "qhse": {
        "label": "Responsable QHSE / Fluides (Agent 6 · Rappels contrôles F-Gas)",
        "agent_box": "Agent 6",
        "template_extract": None,
        "template_draft": 5,
        "approver_default": "Responsable QHSE",
        "requires_approval": True,
    },
    "collections": {
        "label": "Chargée de recouvrement (Agent 5 · Relances 4 groupes & EMI)",
        "agent_box": "Agent 5",
        "template_extract": None,
        "template_draft": 4,
        "approver_default": "Chargée de recouvrement",
        "requires_approval": True,
    },
    "management": {
        "label": "Direction / RH (Capacité seule — aucun jugement sur les personnes)",
        "agent_box": "HR Box",
        "template_extract": None,
        "template_draft": None,  # Plain code — capacity numbers only
        "approver_default": "Direction (lecture seule)",
        "requires_approval": False,
    },
}


# An amount of money written in a draft ("135 €", "135 euros", "EUR 135").
_AMOUNT_RE = re.compile(r"\d[\d\s.,]*\s?(?:€|euros?\b|eur\b)|(?:€|\beur)\s?\d", re.IGNORECASE)


class ExtractedFieldsOutput(BaseModel):
    who: str = "à vérifier"
    machine: str = "à vérifier"
    fault: str = "à vérifier"
    availability_or_result: str = "à vérifier"
    part_ref: str = ""
    minutes: int = 60
    urgency: str = "P2"


class DraftMessageOutput(BaseModel):
    subject_fr: str
    draft_fr: str
    tone: str = "professionnel"
    citations: list[str] = Field(default_factory=list)


class PersonaGraphState(TypedDict, total=False):
    # Shared state traveling through all 8 LangGraph steps
    request_id: str
    agency: str
    client: str
    role: str
    text: str
    part_ref: str
    duration_min: int
    job_date: str
    debtor_group: str
    fields: dict[str, Any]
    facts: dict[str, Any]
    draft: dict[str, Any]
    checks: list[str]
    approval: dict[str, Any] | None
    next_reminder_date: str | None
    audit_record: dict[str, Any]
    estimated_cost_eur: float
    latency_ms: float


class PersonaWorkflowGraph:
    """8-Step LangGraph StateGraph implementing the exact feedback specification.

    1. Route by role and task (Code)
    2. Read French text into fields — Templates 1, 2, 6 (AI)
    3. Find client, machine & contract in Unified CRM (Code · DuckDB)
    4. Apply deterministic rules: price, >6w job flag, unpaid-bill sales block, payment group (Code)
    5. Draft French message — Templates 3, 4, 5, 7 (AI; skipped for plain-code Planner/HR)
    6. Check guardrails (Code)
    7. Pause for human approval via LangGraph interrupt() (Person: Valider / Corriger / Refuser)
    8. Save approval + audit + next_reminder_date (Code · Firestore/SQLite)
    """

    def __init__(
        self,
        orm: BrevaneOntologyORM,
        prompt_cache: TransitoryPromptCacheStore,
        vertex: VertexAIGateway,
        persistence: PersistenceStore,
        checkpoint_db: str = ".local_state/persona_checkpoints.sqlite",
        activity: Any = None,
    ) -> None:
        self.orm = orm
        self.prompt_cache = prompt_cache
        self.vertex = vertex
        self.persistence = persistence
        self.activity = activity  # live feed for the CEO screen: every request prepared, every decision signed
        self.job_reader = JobReportReader(orm)
        self.followup = FollowUpSales(orm)
        db_path = Path(checkpoint_db)
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self.checkpointer = SqliteSaver(self.conn)
        self.graph = self._compile()

    def _compile(self) -> Any:
        b = StateGraph(PersonaGraphState)
        b.add_node("step1_route_role", self._step1_route_role)
        b.add_node("step2_extract_fields", self._step2_extract_fields)
        b.add_node("step3_lookup_unified_crm", self._step3_lookup_unified_crm)
        b.add_node("step4_apply_rules", self._step4_apply_rules)
        b.add_node("step5_draft_message", self._step5_draft_message)
        b.add_node("step6_check_guardrails", self._step6_check_guardrails)
        b.add_node("step7_pause_approval", self._step7_pause_approval)
        b.add_node("step8_save_and_schedule", self._step8_save_and_schedule)

        b.add_edge(START, "step1_route_role")
        b.add_edge("step1_route_role", "step2_extract_fields")
        b.add_edge("step2_extract_fields", "step3_lookup_unified_crm")
        b.add_edge("step3_lookup_unified_crm", "step4_apply_rules")
        b.add_edge("step4_apply_rules", "step5_draft_message")
        b.add_edge("step5_draft_message", "step6_check_guardrails")
        b.add_conditional_edges(
            "step6_check_guardrails",
            lambda s: (
                "step7_pause_approval"
                if PERSONA_META.get(s.get("role", "sav"), {}).get("requires_approval", True)
                else "step8_save_and_schedule"
            ),
        )
        b.add_edge("step7_pause_approval", "step8_save_and_schedule")
        b.add_edge("step8_save_and_schedule", END)
        return b.compile(checkpointer=self.checkpointer)

    def _step1_route_role(self, state: PersonaGraphState) -> dict[str, Any]:
        role = state.get("role", "sav")
        if role not in PERSONA_META:
            role = "sav"
        return {
            "role": role,
            "checks": [],
            "estimated_cost_eur": 0.0,
        }

    def _step2_extract_fields(self, state: PersonaGraphState) -> dict[str, Any]:
        role = state["role"]
        tpl_id = PERSONA_META[role]["template_extract"]
        text = state.get("text", "").strip()
        if tpl_id is None or not text:
            return {"fields": {"mode": "plain_code_no_extraction", "role": role}}

        if role == "technician":
            # Voice job report: code reads the transcript first, the AI may refine the wording.
            # If the AI is off or fails, the code reading is used as it is.
            code_read = self.job_reader.read(text)
            prompt = (
                build_prompt(tpl_id, {"agency": state.get("agency", "ALL"), "client_hint": state.get("client", "")}, text)
                + JOB_REPORT_PROMPT_SUFFIX
            )
            job_fields, cost = self.vertex.generate_structured(prompt, JobReportFields, False, code_read)
            return {
                "fields": job_fields.model_dump(),
                "estimated_cost_eur": round(state.get("estimated_cost_eur", 0.0) + cost, 5),
            }

        fallback = ExtractedFieldsOutput(
            who=state.get("client") or "à vérifier",
            machine="Équipement frigorifique (à vérifier dans parc_equipements)",
            fault=text[:140],
            availability_or_result="resolu" if role == "technician" else "créneau à confirmer",
            part_ref=state.get("part_ref", ""),
            minutes=int(state.get("duration_min") or 60),
            urgency="P1" if "P1" in text.upper() or "URGENT" in text.upper() else "P2",
        )
        prompt = build_prompt(tpl_id, {"agency": state.get("agency", "ALL"), "client_hint": state.get("client", "")}, text)
        out, cost = self.vertex.generate_structured(prompt, ExtractedFieldsOutput, False, fallback)
        return {
            "fields": out.model_dump(),
            "estimated_cost_eur": round(state.get("estimated_cost_eur", 0.0) + cost, 5),
        }

    def _step3_lookup_unified_crm(self, state: PersonaGraphState) -> dict[str, Any]:
        """Unified CRM lookup strictly through BrevaneOntologyORM (never raw files)."""
        role = state["role"]
        agency = state.get("agency", "ALL")
        client_query = (state.get("client") or "").strip()
        checks = list(state.get("checks", []))
        facts: dict[str, Any] = {"agency": agency, "role": role, "citations": []}

        lookup_branch = agency
        if role == "technician":
            # The client is the one named in the report, unless the user typed one.
            found = self.job_reader.resolve_client(
                state.get("text", ""),
                agency,
                explicit=client_query,
                ai_who=str(state.get("fields", {}).get("who") or ""),
            )
            facts["client_match"] = found
            lookup_branch = "ALL"  # the client named decides the agency, not the radio button
            if found.get("client_ref"):
                client_query = found["client_ref"]
                if found.get("also_named"):
                    checks.append(
                        f"CLIENT_TO_CONFIRM: plusieurs clients cités — {found.get('name')} retenu, aussi cité : "
                        + " / ".join(found["also_named"])
                    )
                elif found.get("match") == "proche":
                    checks.append(f"CLIENT_TO_CONFIRM: nom approchant — {found.get('name')}")
                elif found.get("similar_count"):
                    checks.append(
                        f"CLIENT_TO_CONFIRM: {found.get('name')} retenu, {found['similar_count']} autres clients ont un nom proche"
                    )
            elif not client_query:
                names = " / ".join(found.get("candidates", [])) or "aucun client reconnu dans le compte-rendu"
                checks.append(f"CLIENT_TO_CONFIRM: {names}")

        if role == "sav" and not client_query:
            # No client typed: look for a client code or an exact client name in the message itself.
            named = self.job_reader.resolve_client(state.get("text", ""), agency, explicit="", ai_who="")
            if named.get("client_ref") and named.get("match") in ("code", "nom"):
                client_query, lookup_branch = named["client_ref"], "ALL"
                facts["client_match"] = named

        if client_query:
            matches = self.orm.get_client_graph(client_query=client_query, branch=lookup_branch, limit=3)
            if not matches and lookup_branch.upper() != "ALL":
                # Some clients are filed under the other agency (e.g. a Lyon site managed from Gennevilliers).
                matches = self.orm.get_client_graph(client_query=client_query, branch="ALL", limit=3)
                if matches:
                    checks.append(f"CLIENT_OTHER_AGENCY: {matches[0].name} est rattaché à l'agence {matches[0].branch}")
            if matches:
                c = next((m for m in matches if m.client_ref == client_query), None)
                if c is None and role == "technician":
                    # A typed name: the exact name first, then the user's own agency, then the first found.
                    typed = normalize(str(client_query), keep_periods=False)
                    home = {"PARIS": "Gennevilliers", "LYON": "Vénissieux"}.get(str(agency or "").upper())
                    c = next((m for m in matches if normalize(m.name or "", keep_periods=False) == typed), None) or next(
                        (m for m in matches if getattr(m, "branch", None) == home), None
                    )
                c = c or matches[0]
                if role == "technician" and len(matches) > 1 and c.client_ref != client_query:
                    others = " / ".join(f"{m.name} ({m.client_ref})" for m in matches if m.client_ref != c.client_ref)
                    checks.append(f"CLIENT_TO_CONFIRM: {c.name} retenu, autres possibles : {others}")
                facts["client_360"] = c.model_dump()
                facts["citations"].append(c.source_ref)
                # Fetch active contract tier if present
                edges = self.orm.traverse_neighbors(c.client_ref, rel_type="CLIENT_HAS_CONTRACT", limit=3)
                facts["contract_edges"] = [e.model_dump() for e in edges]
                # Fetch equipment count
                eq_edges = self.orm.traverse_neighbors(c.client_ref, rel_type="CLIENT_HAS_EQUIPMENT", limit=5)
                facts["machines"] = [e.dst_id for e in eq_edges]
                if not eq_edges:
                    checks.append("MACHINE_NOT_FOUND: à vérifier dans parc_equipements")
            else:
                facts["client_360"] = {"status": "à vérifier", "query": client_query}
                checks.append(f"CLIENT_NOT_FOUND ({client_query}): à vérifier dans le CRM unifié")

        # Verify part existence in catalogue_pieces if provided
        part_ref = (state.get("part_ref") or state.get("fields", {}).get("part_ref") or "").strip()
        if role == "technician":
            # Every part named in the report (or typed) is checked in the catalogue.
            fields = state.get("fields", {})
            # Billed: parts said in the report or typed by the user. A reference that only the AI
            # produced (not found in the words) is never billed: it is shown for confirmation.
            parts, unknown = self.job_reader.find_parts(state.get("text", ""), [state.get("part_ref") or ""])
            billed = {normalize(p["part_ref"], keep_periods=False) for p in parts}
            ai_refs = [str(r or "").strip() for r in [fields.get("part_ref"), *(fields.get("part_refs") or [])]]
            for ref in dict.fromkeys(r for r in ai_refs if r and normalize(r, keep_periods=False) not in billed):
                checks.append(f"PART_READ_BY_AI ({ref}): non retrouvée dans le compte-rendu — non facturée, à confirmer")
            facts["parts_verified"] = parts
            if parts:
                facts["part_verified"] = parts[0]
            facts["citations"].extend(f"catalogue_pieces:{p['part_ref']}" for p in parts)
            checks.extend(f"PART_NOT_FOUND ({ref}): à vérifier dans catalogue_pieces" for ref in unknown)
            to_order = self.job_reader.parts_not_fitted(state.get("text", ""))
            facts["parts_to_order"] = [{"part_ref": p["part_ref"], "label": (p.get("label") or "").strip()} for p in to_order]
            checks.extend(f"PART_TO_ORDER ({p['part_ref']}): citée comme manquante ou à commander — non facturée" for p in to_order)
        elif part_ref:
            rows = self.orm._query_dicts(
                "SELECT part_ref, label, sell_ht_eur, stock_idf, stock_lyon FROM node_part WHERE part_ref = ?",
                [part_ref],
            )
            if rows:
                facts["part_verified"] = rows[0]
                facts["citations"].append(f"catalogue_pieces:{part_ref}")
            else:
                facts["part_verified"] = {"part_ref": part_ref, "status": "à vérifier"}
                checks.append(f"PART_NOT_FOUND ({part_ref}): à vérifier dans catalogue_pieces")

        # Role-specific live DuckDB facts (never hardcoded!)
        if role == "planner":
            facts["van_kit_and_waiting"] = self.orm.get_van_kit_and_waiting_in_stock(limit=15)
            facts["citations"].append("v_nisma_waiting_jobs_in_stock")
        elif role == "sales_admin":
            facts["sales_pipeline"] = self.orm.get_followup_sales_and_compliance(limit=10)
            facts["unsent_quotes"] = [
                q.model_dump() for q in self.orm.get_sales_quote_pipeline(branch=agency, status="a_envoyer", limit=10)
            ]
            facts["citations"].append("node_quote:a_envoyer")
        elif role == "qhse":
            facts["fgas"] = self.orm.get_followup_sales_and_compliance(limit=10)
            facts["citations"].append("v_nisma_fgas_leak_opportunities")
            # Follow-up sales: what this one client is due (late legal leak check, contract to renew) and the offer.
            offer = self.followup.build((facts.get("client_360") or {}).get("client_ref"))
            facts["followup_summary"] = self.followup.summary()
            facts["followup_offer"] = offer
            facts["citations"].extend(self.followup.citations(offer))
            checks.extend(self.followup.checks(offer))
        elif role == "collections":
            grp = state.get("debtor_group") or "GROUP_3_STRETCHED_EMI"
            facts["debtor_groups_summary"] = [g.model_dump() for g in self.orm.get_debtor_4_groups_summary(branch=agency)]
            facts["selected_group"] = grp
            facts["selected_group_debtors"] = self.orm.get_debtors_in_group(grp, limit=10)
            facts["citations"].append(f"v_nisma_debtor_4_groups:{grp}")
        elif role == "management":
            facts["hr_capacity"] = [h.model_dump() for h in self.orm.get_hr_workforce_metrics(branch=agency)]
            facts["kpis"] = self.orm.get_internal_kpis().model_dump()
            facts["citations"].append("node_employee:capacity_only")

        # Pull semantic citations from ephemeral Qdrant store
        sem = self.prompt_cache.search_context(f"{role} {state.get('text', '')[:200]}", top_k=2)
        facts["semantic_memos"] = sem
        for s in sem:
            if s.get("source_ref"):
                facts["citations"].append(s["source_ref"])

        return {"facts": facts, "checks": checks}

    def _step4_apply_rules(self, state: PersonaGraphState) -> dict[str, Any]:
        """Deterministic Tier-0 business rules (AI NEVER computes prices or compliance rules)."""
        role = state["role"]
        facts = dict(state.get("facts", {}))
        checks = list(state.get("checks", []))
        c360 = facts.get("client_360", {})

        # Guardrail 1: AI never computes a price — deterministic rate card for Technician
        if role == "technician":
            valid_parts = [p["part_ref"] for p in facts.get("parts_verified", []) if p.get("sell_ht_eur") is not None]
            # Minutes on site: typed by the user > said in the report > read by the AI > 1 hour by default (flagged).
            def _whole(value: Any) -> int:
                try:
                    return max(0, int(float(value or 0)))
                except (TypeError, ValueError, OverflowError):
                    return 0

            typed_min = _whole(state.get("duration_min"))
            said_min = parse_minutes(state.get("text", "")) or 0
            ai_min = _whole(state.get("fields", {}).get("minutes"))
            if typed_min > 0:
                minutes, minutes_source = typed_min, "saisi"
                if typed_min > 600:
                    checks.append(f"DURATION_TO_CONFIRM: {typed_min} min saisies, soit plus de 10 heures — à confirmer")
            elif said_min > 0:
                minutes, minutes_source = said_min, "dit"
            elif 5 <= ai_min <= 600:
                minutes, minutes_source = ai_min, "lu par l'IA"
                checks.append(f"DURATION_READ_BY_AI: {ai_min} min lues par l'IA, non retrouvées mot pour mot — à confirmer")
            else:
                minutes, minutes_source = 60, "par défaut"
            # Look up actual contract tier if client has one
            tier = "NONE"
            if c360.get("client_ref"):
                c_rows = self.orm._query_dicts(
                    "SELECT tier FROM node_contract WHERE client_ref = ? AND status = 'actif' LIMIT 1",
                    [c360["client_ref"]],
                )
                if c_rows:
                    tier = str(c_rows[0]["tier"]).upper()
            price = self.orm.compute_deterministic_job_price(
                branch=c360.get("branch") or state.get("agency", "PARIS"),
                duration_min=minutes,
                contract_tier=tier,
                part_refs=valid_parts,
            )
            facts["deterministic_invoice"] = price.model_dump()
            facts["citations"].append(price.pricing_rule_ref)
            report, quote, report_checks = self.job_reader.assemble(
                text=state.get("text", ""),
                fields=state.get("fields", {}),
                facts=facts,
                minutes=minutes,
                minutes_source=minutes_source,
                request_id=state.get("request_id", ""),
                job_date=state.get("job_date", ""),
            )
            facts["job_report"] = report
            if quote:
                facts["quote_request"] = quote
            checks.extend(report_checks)

        # Guardrail 2: Jobs older than 6 weeks are flagged
        job_dt_str = (state.get("job_date") or "").strip()
        if job_dt_str:
            try:
                job_dt = date.fromisoformat(job_dt_str)
                ref_dt = date(2026, 12, 1)
                if (ref_dt - job_dt).days > 42:
                    checks.append(f"OLD_JOB_OVER_6_WEEKS ({job_dt_str}): risque de contestation client — validation requise")
            except ValueError:
                pass

        # Guardrail 3: Clients with an unpaid bill get NO sales offer
        unpaid_eur = float(c360.get("unpaid_invoice_eur") or 0.0)
        if role in {"sales_admin", "qhse"} and unpaid_eur > 0:
            checks.append(
                f"UNPAID_BILL_NO_SALES_OFFER: client doit €{unpaid_eur:,.2f} HT — offre commerciale bloquée jusqu'au règlement"
            )
            if facts.get("followup_offer", {}).get("status") == "pret":
                # What is due stays visible; the message and the price are withheld.
                facts["followup_offer"] = {
                    **facts["followup_offer"], "status": "bloque_impaye", "unpaid_ht_eur": unpaid_eur, "message_fr": "", "subject_fr": ""
                }

        # Guardrail 4: Collections Group 4 -> Human call ONLY, never auto-message
        if role == "collections" and facts.get("selected_group") == "GROUP_4_STOPPED_HUMAN_CALL":
            checks.append("GROUP_4_HUMAN_CALL_ONLY: interdiction absolue d'envoi automatique (appel humain obligatoire)")

        return {"facts": facts, "checks": checks}

    def _step5_draft_message(self, state: PersonaGraphState) -> dict[str, Any]:
        t0 = time.perf_counter()
        role = state["role"]
        facts = state.get("facts", {})
        checks = state.get("checks", [])
        tpl_id = PERSONA_META[role]["template_draft"]
        citations = sorted(set(facts.get("citations", [])))

        # Planner (van kit) and Management (HR capacity) use plain code — zero LLM prompt!
        if tpl_id is None:
            if role == "planner":
                vk = facts.get("van_kit_and_waiting", {})
                n_wait = vk.get("waiting_dec1_5_jobs_with_part_in_stock_count", 0)
                draft = DraftMessageOutput(
                    subject_fr=f"Planificateur · {n_wait} interventions en attente avec pièce disponible en stock",
                    draft_fr=(
                        f"Calcul déterministe (sans LLM) : {n_wait} interventions planifiées 1–5 déc. en attente de pièce "
                        "ont leur pièce déjà disponible au magasin. Validez le nouveau kit 36 pièces pour réduire les revisites."
                    ),
                    tone="operationnel_deterministe",
                    citations=citations,
                )
            else:
                kpis = facts.get("kpis", {})
                draft = DraftMessageOutput(
                    subject_fr="Direction / RH · Synthèse de capacité objective (Sauvegarde)",
                    draft_fr=(
                        f"Lecture capacité seule (aucun jugement individuel) : {kpis.get('active_headcount', 0)} salariés actifs, "
                        f"taux de revisite {kpis.get('repeat_visit_rate_pct', 0)}%, "
                        f"taux de décroché Aircall {kpis.get('aircall_answer_rate_pct', 0)}%."
                    ),
                    tone="capacite_neutre_rh",
                    citations=citations,
                )
            return {
                "draft": draft.model_dump(),
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            }

        # Guardrail check: if sales offer blocked by unpaid bill, generate compliance block draft
        if any(c.startswith("UNPAID_BILL_NO_SALES_OFFER") for c in checks):
            blocked = DraftMessageOutput(
                subject_fr="Offre commerciale suspendue — Facture impayée détectée",
                draft_fr="Garde-fou actif : ce client présente une facture impayée dans le CRM unifié. Aucune offre commerciale ne peut être envoyée avant régularisation.",
                tone="blocage_conformite",
                citations=citations,
            )
            return {
                "draft": blocked.model_dump(),
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            }

        fallback = DraftMessageOutput(
            subject_fr=f"Proposition Brévane · {PERSONA_META[role]['agent_box']}",
            draft_fr=(
                f"Brouillon prêt pour validation ({PERSONA_META[role]['approver_default']}). "
                f"Faits vérifiés dans DuckDB ({len(citations)} sources citées)."
            ),
            tone="professionnel_fr",
            citations=citations,
        )
        if role == "technician" and facts.get("job_report"):
            rep = facts["job_report"]
            bits = [
                f"{rep['machine']} : {rep['fault']}",
                rep["work_done"],
                f"{rep['result']}, {rep['duration_min']} min sur place",
                f"Suite à donner : {rep['follow_up']}" if rep["follow_up"] else "",
            ]
            fallback = DraftMessageOutput(
                subject_fr=f"Compte-rendu d'intervention · {rep['client_name']}",
                draft_fr=" ".join(f"{b.strip().rstrip('.')}." for b in bits if b and b.strip()),
                tone="compte_rendu_terrain",
                citations=citations,
            )
        offer = facts.get("followup_offer") or {}
        if role == "qhse" and offer.get("status") == "pret":
            fallback = DraftMessageOutput(
                subject_fr=offer["subject_fr"], draft_fr=offer["message_fr"], tone=FOLLOWUP_TONE, citations=citations
            )
        prompt = build_prompt(tpl_id, {"facts": facts, "checks": checks}, state.get("text", ""))
        if role == "sav":
            fallback = self._sav_reply_fallback(state, citations)
            prompt = self._sav_reply_prompt(state)
        out, cost = self.vertex.generate_structured(prompt, DraftMessageOutput, False, fallback)
        if role == "sav" and _AMOUNT_RE.search(out.draft_fr or ""):
            # The AI never states a price: a draft with an amount is replaced by the plain-code answer.
            return {
                "draft": fallback.model_dump(),
                "checks": [*checks, "PRICE_REMOVED_FROM_DRAFT: un montant écrit par l'IA a été retiré du brouillon"],
                "estimated_cost_eur": round(state.get("estimated_cost_eur", 0.0) + cost, 5),
                "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            }
        if role == "qhse" and offer.get("status") == "pret" and not self.followup.message_is_safe(out.draft_fr, offer):
            # The AI changed an amount, left one out, or added a legal reference of its own:
            # its text is dropped and the code-made message is kept.
            out = fallback
        if not out.citations:
            out.citations = citations
        return {
            "draft": out.model_dump(),
            "estimated_cost_eur": round(state.get("estimated_cost_eur", 0.0) + cost, 5),
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
        }

    # -- customer-service answer ------------------------------------------- #
    @staticmethod
    def _sav_request(state: PersonaGraphState) -> dict[str, str]:
        fields = state.get("fields", {}) or {}
        c360 = (state.get("facts", {}) or {}).get("client_360", {}) or {}

        def known(key: str) -> str:
            value = str(fields.get(key) or "").strip()
            return "" if "à vérifier" in value.lower() or "a verifier" in value.lower() else value

        return {
            "client": str(c360.get("name") or "").strip(),
            "machine": known("machine"),
            "fault": known("fault"),
            "availability": known("availability_or_result"),
            "urgency": str(fields.get("urgency") or "P2").strip().upper()[:2],
        }

    def _sav_reply_fallback(self, state: PersonaGraphState, citations: list[str]) -> DraftMessageOutput:
        """Plain-code answer to the customer: used when the AI is off, fails, or writes a price."""
        req = self._sav_request(state)
        about = " : ".join(b.strip().rstrip(" .!?;,") for b in (req["machine"], req["fault"]) if b.strip()) or "votre équipement"
        about = about[:1].lower() + about[1:]
        priority = {
            "P1": "Nous la traitons en priorité (urgence P1).",
            "P2": "Nous la traitons dans les meilleurs délais.",
        }.get(req["urgency"], "Nous la traitons dans l'ordre des demandes.")
        return DraftMessageOutput(
            subject_fr=f"Votre demande d'intervention · {req['client'] or 'Brévane Froid & Cuisine'}",
            draft_fr=(
                f"Bonjour, nous avons bien reçu votre demande concernant {about}. {priority} "
                "Notre planification vous rappelle pour confirmer le créneau d'intervention. "
                "Cordialement, le service client Brévane Froid & Cuisine."
            ),
            tone="reponse_client",
            citations=citations,
        )

    def _sav_reply_prompt(self, state: PersonaGraphState) -> str:
        """Only this request and this client: no background notes, so the answer cannot drift."""
        req = self._sav_request(state)
        example = {
            "subject_fr": "Votre demande d'intervention · chambre froide",
            "draft_fr": "Bonjour, nous avons bien reçu votre message concernant la fuite d'eau sous votre chambre froide "
            "négative. Votre demande est traitée en priorité. Notre planification vous rappelle pour confirmer le "
            "créneau d'intervention. Cordialement, le service client Brévane Froid & Cuisine.",
            "tone": "reponse_client",
            "citations": [],
        }
        return (
            "[1. RÔLE]\nTu es le service client de Brévane Froid & Cuisine. Tu écris la réponse au client "
            "qui vient d'envoyer le message ci-dessous.\n\n"
            f"[2. FAITS FOURNIS PAR LE CODE]\n{json.dumps(req, ensure_ascii=False)}\n\n"
            f"[MESSAGE DU CLIENT]\n{str(state.get('text', ''))[:1200]}\n\n"
            "[3. RÈGLES]\n"
            "- Réponds à CE message : reprends la machine et la panne décrites par le client.\n"
            "- Écris uniquement en français, y compris les noms de pièces. Aucun mot anglais.\n"
            "- N'écris AUCUN prix, tarif, montant ou devis chiffré. Ne parle ni de factures ni d'impayés.\n"
            "- Ne promets ni date ni heure : dis que la planification rappelle pour confirmer le créneau.\n"
            "- Si l'urgence est P1, dis que la demande est traitée en priorité.\n"
            "- Si une information manque (machine, adresse, disponibilité), demande-la en une phrase.\n"
            "- 4 phrases maximum. Pas de commentaire général sur l'entreprise, ses équipes ou ses statistiques.\n\n"
            "[4. CHAMPS DE SORTIE OBLIGATOIRES]\nsubject_fr, draft_fr, tone, citations\n\n"
            f"[5. EXEMPLE]\n{json.dumps(example, ensure_ascii=False)}\n"
        )

    def _step6_check_guardrails(self, state: PersonaGraphState) -> dict[str, Any]:
        checks = list(state.get("checks", []))
        if PERSONA_META[state["role"]]["requires_approval"]:
            checks.append(f"HITL_APPROVAL_REQUIRED: décision nommée requise ({PERSONA_META[state['role']]['approver_default']})")
        return {"checks": sorted(set(checks))}

    def _step7_pause_approval(self, state: PersonaGraphState) -> dict[str, Any]:
        decision = interrupt(
            {
                "request_id": state["request_id"],
                "role": state["role"],
                "fields": state.get("fields", {}),
                "facts": state.get("facts", {}),
                "draft": state.get("draft", {}),
                "checks": state.get("checks", []),
            }
        )
        return {"approval": decision}

    def _step8_save_and_schedule(self, state: PersonaGraphState) -> dict[str, Any]:
        approval = state.get("approval") or {
            "decision": "READ_ONLY_CAPACITY",
            "approver": "Direction",
            "note": "Lecture capacité seule",
        }
        next_rem = (datetime.now(UTC).date() + timedelta(days=14)).isoformat()
        record = {
            "request_id": state["request_id"],
            "role": state["role"],
            "agency": state.get("agency"),
            "client": state.get("client"),
            "checks": state.get("checks", []),
            "approval": approval,
            "next_reminder_date": next_rem,
            "estimated_cost_eur": state.get("estimated_cost_eur", 0.0),
            "citations": state.get("draft", {}).get("citations", []),
        }
        facts = state.get("facts", {})
        for key in ("job_report", "quote_request", "followup_offer"):
            if facts.get(key):
                record[key] = facts[key]
        record["handoffs"] = compute_handoffs(record)
        saved = self.persistence.append_audit(record)
        return {"audit_record": saved, "next_reminder_date": next_rem}

    def run_persona(self, payload: dict[str, Any]) -> dict[str, Any]:
        cfg = {"configurable": {"thread_id": payload["request_id"]}}
        text = payload.get("text")
        payload = {**payload, "text": text if isinstance(text, str) else ("" if text is None else str(text))}
        result = self.graph.invoke(payload, config=cfg)
        snap = self.graph.get_state(cfg)
        out = {
            "status": "WAITING_HUMAN_APPROVAL" if snap.next else "COMPLETED",
            "thread_id": payload["request_id"],
            "state": result,
        }
        if self.activity is not None:
            try:
                self.activity.record_run(str(result.get("role") or payload.get("role") or ""), payload["request_id"], out)
            except Exception:  # noqa: BLE001 - the feed is a display, it must never stop a request
                pass
        return out

    def decide_persona(self, thread_id: str, decision: str, approver: str, note: str = "") -> dict[str, Any]:
        cfg = {"configurable": {"thread_id": thread_id}}
        if not self.graph.get_state(cfg).values:
            raise LookupError(f"unknown request: {thread_id}")
        payload = {"decision": decision, "approver": approver, "note": note}
        result = self.graph.invoke(Command(resume=payload), config=cfg)
        if self.activity is not None:
            try:
                client = str(((result.get("facts") or {}).get("client_360") or {}).get("name") or result.get("client") or "")
                self.activity.record_decision(str(result.get("role") or ""), thread_id, decision, approver, client)
            except Exception:  # noqa: BLE001
                pass
        return {"status": "COMPLETED", "thread_id": thread_id, "state": result}
