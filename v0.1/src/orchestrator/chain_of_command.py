"""Unified Memory Brain & Cross-Profile Chain of Command.

Connects the 7 Brévane role agents (SAV -> Planning -> Technicien -> Devis / Offres de suivi
-> Recouvrement -> Direction) through persisted handoff records inside the shared audit store
(Firestore on Cloud Run, SQLite locally). Zero LLM arithmetic; 100% deterministic routing.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

ROLE_ORDER = ["sav", "planner", "technician", "sales_admin", "qhse", "collections", "management"]

ROLE_LABELS: dict[str, dict[str, str]] = {
    "sav": {"fr": "Service client (SAV)", "en": "Customer Service (SAV)"},
    "planner": {"fr": "Planning / Dispatch", "en": "Dispatch / Planning"},
    "technician": {"fr": "Technicien terrain", "en": "Field Technician"},
    "sales_admin": {"fr": "Devis / ADV", "en": "Sales Admin / Quotes"},
    "qhse": {"fr": "Légal F-Gas & Suivi", "en": "Legal F-Gas & Follow-up"},
    "collections": {"fr": "Recouvrement", "en": "Collections"},
    "management": {"fr": "Direction / Sauvegarde", "en": "Management / Safeguard"},
}


def compute_handoffs(record: dict[str, Any]) -> list[dict[str, Any]]:
    """Deterministically compute downstream chain-of-command handoffs from a signed audit record."""
    role = str(record.get("role") or "")
    approval = record.get("approval") or {}
    decision = str(approval.get("decision") or "")
    approver = str(approval.get("approver") or "Opérateur")
    checks = [str(c) for c in (record.get("checks") or [])]
    req_id = str(record.get("request_id") or "")
    now = str(record.get("logged_at") or datetime.now(UTC).isoformat())

    if decision == "REFUSE":
        return [
            {
                "from_role": role,
                "to_role": "management",
                "client_ref": _extract_client_ref(record),
                "client_name": _extract_client_name(record),
                "reason_fr": f"Décision refusée par {approver} — remontée pour arbitrage Direction.",
                "reason_en": f"Rejected by {approver} — escalated to Management for review.",
                "priority": "HIGH",
                "guardrail": "HUMAN_REJECTED",
                "source_request_id": req_id,
                "created_at": now,
            }
        ]

    client_ref = _extract_client_ref(record)
    client_name = _extract_client_name(record)
    unpaid_blocked = any(c.startswith("UNPAID_BILL_NO_SALES_OFFER") for c in checks)
    group4_locked = any(c.startswith("GROUP_4_HUMAN_CALL_ONLY") for c in checks)
    quote_req = record.get("quote_request") or {}
    followup_offer = record.get("followup_offer") or {}
    handoffs: list[dict[str, Any]] = []

    def add(to_role: str, reason_fr: str, reason_en: str, priority: str = "NORMAL", guardrail: str = "") -> None:
        handoffs.append(
            {
                "from_role": role,
                "to_role": to_role,
                "client_ref": client_ref,
                "client_name": client_name,
                "reason_fr": reason_fr,
                "reason_en": reason_en,
                "priority": priority,
                "guardrail": guardrail,
                "source_request_id": req_id,
                "created_at": now,
            }
        )

    if role == "sav":
        add(
            "planner",
            f"Demande SAV qualifiée ({client_name or client_ref or 'client'}) — créneau & stock pièce à planifier.",
            f"Qualified SAV ticket ({client_name or client_ref or 'client'}) — slot & spare part to schedule.",
            priority="HIGH",
        )
    elif role == "planner":
        add(
            "technician",
            "Intervention planifiée avec pièce disponible au magasin — feuille de route transmise au technicien.",
            "Job scheduled with spare part in stock — dispatch brief handed to field technician.",
            priority="NORMAL",
        )
    elif role == "technician":
        if quote_req.get("status") == "a_chiffrer":
            obj = quote_req.get("object_label") or "Devis suite terrain"
            add(
                "sales_admin",
                f"Demande de devis terrain : {obj} ({client_name or client_ref}).",
                f"Field quote request: {obj} ({client_name or client_ref}).",
                priority="HIGH",
            )
        elif unpaid_blocked or quote_req.get("status") == "bloque_impaye":
            add(
                "collections",
                f"Devis terrain retenu pour impayé ({client_name or client_ref}) — régularisation requise avant offre.",
                f"Field quote held for unpaid bill ({client_name or client_ref}) — collections clearance required.",
                priority="HIGH",
                guardrail="UNPAID_BILL_NO_SALES_OFFER",
            )
        add(
            "management",
            f"Compte-rendu terrain validé ({client_name or client_ref or req_id}) — CA & facturation synchronisés.",
            f"Validated field report ({client_name or client_ref or req_id}) — revenue & billing synced.",
            priority="LOW",
        )
    elif role == "sales_admin":
        if unpaid_blocked:
            add(
                "collections",
                f"Offre commerciale bloquée par impayé ({client_name or client_ref}) — recouvrement prioritaire.",
                f"Sales quote blocked by unpaid bill ({client_name or client_ref}) — priority collections.",
                priority="HIGH",
                guardrail="UNPAID_BILL_NO_SALES_OFFER",
            )
        else:
            add(
                "management",
                f"Devis validé par l'ADV ({client_name or client_ref or req_id}) — pipeline commercial mis à jour.",
                f"Quote validated by Sales Admin ({client_name or client_ref or req_id}) — pipeline updated.",
                priority="NORMAL",
            )
    elif role == "qhse":
        if unpaid_blocked or followup_offer.get("status") == "bloque_impaye":
            add(
                "collections",
                f"Offre légale F-Gas / renouvellement retenue pour impayé ({client_name or client_ref}) — recouvrement requis.",
                f"Legal F-Gas / renewal offer held for unpaid bill ({client_name or client_ref}) — collections required.",
                priority="HIGH",
                guardrail="UNPAID_BILL_NO_SALES_OFFER",
            )
        else:
            add(
                "sales_admin",
                f"Offre réglementaire F-Gas & renouvellement validée ({client_name or client_ref}) — suivi devis / contrat.",
                f"Regulatory F-Gas & renewal offer validated ({client_name or client_ref}) — contract follow-up.",
                priority="NORMAL",
            )
            add(
                "management",
                f"Conformité réglementaire F-Gas tracée ({client_name or client_ref}) — suivi sauvegarde.",
                f"F-Gas legal compliance logged ({client_name or client_ref}) — executive safeguard trail.",
                priority="LOW",
            )
    elif role == "collections":
        if group4_locked:
            add(
                "management",
                f"Alerte Groupe 4 (arrêt de paiement ≥ 6 mois · {client_name or client_ref}) — appel humain & arbitrage Direction.",
                f"Group 4 alert (stopped paying ≥ 6m · {client_name or client_ref}) — human call & Management review.",
                priority="CRITICAL",
                guardrail="GROUP_4_HUMAN_CALL_ONLY",
            )
        else:
            add(
                "management",
                f"Relance / échéancier validé ({client_name or client_ref}) — suivi trésorerie Direction.",
                f"Payment plan / reminder validated ({client_name or client_ref}) — cashflow tracked by Management.",
                priority="NORMAL",
            )

    return handoffs


def _extract_client_ref(record: dict[str, Any]) -> str:
    for key in ("job_report", "quote_request", "followup_offer"):
        sub = record.get(key) or {}
        if sub.get("client_ref"):
            return str(sub["client_ref"])
    return str(record.get("client") or "")


def _extract_client_name(record: dict[str, Any]) -> str:
    for key in ("job_report", "quote_request", "followup_offer"):
        sub = record.get(key) or {}
        if sub.get("client_name"):
            return str(sub["client_name"])
    return ""


class ChainOfCommandService:
    """Unified Memory Brain: reads/orchestrates cross-profile handoffs and client timelines."""

    def __init__(self, orm: Any, persistence: Any, crm: Any = None, persona_graph: Any = None) -> None:
        self.orm = orm
        self.persistence = persistence
        self.crm = crm
        self.persona_graph = persona_graph

    def _all_audits(self, limit: int = 80) -> list[dict[str, Any]]:
        try:
            return list(self.persistence.list_audits(limit=limit) or [])
        except Exception:  # noqa: BLE001
            return []

    def _handoffs_from_audits(self, audits: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for a in audits:
            hs = a.get("handoffs")
            if hs is None:
                hs = compute_handoffs(a)
            for h in hs:
                out.append(
                    {
                        **h,
                        "approver": (a.get("approval") or {}).get("approver", ""),
                        "decision": (a.get("approval") or {}).get("decision", ""),
                        "logged_at": a.get("logged_at", h.get("created_at", "")),
                    }
                )
        return out

    def get_inbox(self, role: str, limit: int = 10) -> list[dict[str, Any]]:
        """Incoming handoffs routed to `role` from other profiles in the Unified Memory Brain."""
        audits = self._all_audits(limit=80)
        handoffs = [h for h in self._handoffs_from_audits(audits) if h.get("to_role") == role]
        seen: set[tuple[str, str]] = set()
        unique: list[dict[str, Any]] = []
        for h in handoffs:
            key = (str(h.get("source_request_id", "")), str(h.get("to_role", "")))
            if key in seen:
                continue
            seen.add(key)
            unique.append(h)
            if len(unique) >= limit:
                break
        return unique

    def get_client_memory(self, client_ref: str) -> dict[str, Any]:
        """Unified Memory Brain dossier for one client: DuckDB 360 + human overrides + cross-role trail."""
        ref = (client_ref or "").strip()
        client_360 = None
        if ref and self.orm is not None:
            matches = self.orm.get_client_graph(client_query=ref, branch="ALL", limit=1)
            if matches:
                client_360 = matches[0].model_dump()
                ref = client_360["client_ref"]

        overrides: dict[str, Any] = {}
        if ref and self.persistence is not None:
            for cand in (ref, f"CAN-{ref}"):
                ov = self.persistence.get_overrides(cand)
                if ov:
                    overrides.update(ov)

        audits = self._all_audits(limit=100)
        timeline = []
        for a in audits:
            a_ref = _extract_client_ref(a)
            if ref and a_ref and a_ref.upper() != ref.upper():
                continue
            if not ref:
                continue
            hs = a.get("handoffs") if a.get("handoffs") is not None else compute_handoffs(a)
            timeline.append(
                {
                    "request_id": a.get("request_id"),
                    "role": a.get("role"),
                    "role_label_fr": ROLE_LABELS.get(str(a.get("role")), {}).get("fr", a.get("role")),
                    "role_label_en": ROLE_LABELS.get(str(a.get("role")), {}).get("en", a.get("role")),
                    "decision": (a.get("approval") or {}).get("decision"),
                    "approver": (a.get("approval") or {}).get("approver"),
                    "logged_at": a.get("logged_at"),
                    "checks": a.get("checks", []),
                    "handoffs": hs,
                }
            )
        return {
            "client_ref": ref,
            "client_360": client_360,
            "memory_overrides": overrides,
            "cross_role_timeline": timeline,
            "total_events": len(timeline),
        }

    def get_chain_overview(self, limit: int = 30) -> dict[str, Any]:
        """Full live Chain-of-Command state across all 7 profiles."""
        audits = self._all_audits(limit=80)
        handoffs = self._handoffs_from_audits(audits)

        nodes: list[dict[str, Any]] = []
        for r in ROLE_ORDER:
            role_audits = [a for a in audits if a.get("role") == r]
            sent = [h for h in handoffs if h.get("from_role") == r]
            received = [h for h in handoffs if h.get("to_role") == r]
            blocks = sum(
                1
                for a in role_audits
                if any(
                    str(c).startswith(("UNPAID_BILL_NO_SALES_OFFER", "GROUP_4_HUMAN_CALL_ONLY"))
                    for c in (a.get("checks") or [])
                )
            )
            nodes.append(
                {
                    "role": r,
                    "label_fr": ROLE_LABELS[r]["fr"],
                    "label_en": ROLE_LABELS[r]["en"],
                    "decisions_signed": len(role_audits),
                    "handoffs_sent": len(sent),
                    "handoffs_received": len(received),
                    "guardrails_triggered": blocks,
                }
            )

        return {
            "nodes": nodes,
            "recent_handoffs": handoffs[:limit],
            "total_signed_decisions": len(audits),
            "total_handoffs": len(handoffs),
        }

    def run_unified_chain_demo(self, approver: str = "Demo Orchestrator") -> dict[str, Any]:
        """Execute a live 5-profile orchestrated chain through PERSONA_GRAPH with real HITL sign-offs.

        Demonstrates the complete Brévane Chain of Command in one cohesive run:
        1. Field Technician (voice report, 411LY2346) -> emits quote handoff to Sales Admin (Devis)
        2. Sales Admin / Devis (CLI-19491) -> prepares quote & hands off to Management
        3. Legal F-Gas & Follow-up (411LY1350, unpaid bill) -> guardrail blocks offer & routes to Collections
        4. Collections (Group 4 stopped paying) -> hard-locks human call & escalates to Management
        5. Management / Direction -> reads live capacity + unified cross-team chain
        """
        if self.persona_graph is None:
            raise RuntimeError("PersonaGraphOrchestrator is not attached.")

        steps_spec = [
            {
                "role": "technician",
                "agency": "LYON",
                "client": "411LY2346",
                "approver": "Technicien Lyon + Facturation",
                "text": (
                    "Intervention chez Café des Amis Bis 73 à Tassin. Armoire réfrigérée Polarys qui ne tenait plus la température : "
                    "sonde hors service. J'ai remplacé la sonde, référence SONDE-UNI-100, dégivrage complet, test à plus 3 degrés. "
                    "Durée 1 heure 15, panne résolue. Compresseur bruyant, en fin de vie : prévoir un devis de remplacement de l'armoire."
                ),
            },
            {
                "role": "sales_admin",
                "agency": "ALL",
                "client": "CLI-19491",
                "approver": "Assistante devis (ADV)",
                "text": "Suite au compte-rendu terrain : prépare le devis de remplacement et vérifie les conditions commerciales.",
            },
            {
                "role": "qhse",
                "agency": "ALL",
                "client": "411LY1350",
                "approver": "Responsable QHSE / Légal",
                "text": "Prépare l'offre réglementaire F-Gas et renouvellement pour ce client (vérification impayés incluse).",
            },
            {
                "role": "collections",
                "agency": "ALL",
                "client": "CLI-14292",
                "debtor_group": "GROUP_4_STOPPED_HUMAN_CALL",
                "approver": "Chargée de recouvrement",
                "text": "Client bloqué sur offre commerciale pour impayé — prépare l'escalade Groupe 4 (appel humain obligatoire).",
            },
            {
                "role": "management",
                "agency": "ALL",
                "client": "",
                "approver": "Marion (Direction)",
                "text": "Synthèse capacité et suivi sauvegarde suite aux remontées terrain, devis, légal et recouvrement.",
            },
        ]

        trace: list[dict[str, Any]] = []
        for idx, spec in enumerate(steps_spec, start=1):
            req_id = f"CHAIN-{idx}-{spec['role'].upper()[:4]}-{datetime.now(UTC).strftime('%H%M%S')}"
            res = self.persona_graph.run_persona({**spec, "request_id": req_id})
            status = res.get("status")
            if status == "WAITING_HUMAN_APPROVAL":
                res = self.persona_graph.decide_persona(
                    req_id,
                    decision="VALIDE",
                    approver=spec["approver"] or approver,
                    note="Chaîne unifiée validée",
                )
            st = res.get("state", {})
            audit = st.get("audit_record") or {}
            trace.append(
                {
                    "step": idx,
                    "request_id": req_id,
                    "role": spec["role"],
                    "label_fr": ROLE_LABELS[spec["role"]]["fr"],
                    "label_en": ROLE_LABELS[spec["role"]]["en"],
                    "client_ref": _extract_client_ref(audit) or spec.get("client", ""),
                    "decision": (audit.get("approval") or {}).get("decision", "COMPLETED"),
                    "checks": st.get("checks", []),
                    "handoffs": audit.get("handoffs", []),
                }
            )

        return {
            "chain_steps": trace,
            "overview": self.get_chain_overview(limit=25),
        }
