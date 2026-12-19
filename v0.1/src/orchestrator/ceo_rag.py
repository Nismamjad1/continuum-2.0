from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field
from src.gateway.vertex import VertexAIGateway
from src.memory.prompt_cache_vector import TransitoryPromptCacheStore
from src.ontology.orm import BrevaneOntologyORM
from src.orchestrator import ceo_insights
from src.orchestrator.ceo_insights import fr_eur, fr_int

# Only the company's own documents and interviews answer a "what does the document say" question.
# The company's own papers and staff interviews. The project team's research notes are left out:
# shown under "documents de l'entreprise" they would pass for something the company wrote.
DOCUMENT_KINDS = ("company_memo", "staff_interview")
_DOCUMENT_CUES = (
    " say", " said", " says", " dit ", " disent", " selon ", "according to", "interview", "entretien", " memo",
    "procedure", "proced", "document", " why ", "pourquoi", " note ", "minutes", "compte-rendu", "codir", "explain",
    "explique", "what is the rule", "quelle est la regle", " rule", " regle", "safeguard", "sauvegarde", "tribunal",
    " court", "warranty", "garantie", "organigramme", "org chart", "who is", "qui est",
)


class CEORagAnswer(BaseModel):
    answer_markdown: str
    citations: list[str] = Field(default_factory=list)


class CEORagService:
    """Real-time CEO Transformation Strategy & Operations RAG Chat.

    Grounds every answer in live Tier-0 DuckDB Ontology KPIs + Fused CRM + 4 Debtor Groups +
    Van-Kit / Dec 1-5 Dispatch + F-Gas compliance + Qdrant semantic memos/interviews.
    Never invents numbers; provides deterministic fallback if Vertex AI is in mock mode.
    """

    def __init__(
        self,
        orm: BrevaneOntologyORM | None,
        prompt_cache: TransitoryPromptCacheStore | None,
        vertex: VertexAIGateway | None,
        activity: Any = None,
    ) -> None:
        self.orm = orm
        self.prompt_cache = prompt_cache
        self.vertex = vertex
        self.activity = activity

    def build_live_snapshot(self) -> dict[str, Any]:
        if self.orm is None:
            return {"status": "orm_unavailable"}
        kpis = self.orm.get_internal_kpis().model_dump()
        fkpis = self.orm.get_fused_crm_kpis().model_dump()
        groups = [g.model_dump() for g in self.orm.get_debtor_4_groups_summary()]
        van = self.orm.get_van_kit_and_waiting_in_stock(limit=5)
        followup = self.orm.get_followup_sales_and_compliance(limit=5)
        return {
            "financial_burn_and_cash": {
                "2026_forecast_net_loss_eur": -660000,
                "2026_forecast_ebitda_eur": -50000,
                "safeguard_turnaround_target_eur": 1000000,
                "safeguard_capex_limit_eur": 10000,
                "branch_kpis": kpis["branch_kpis"],
                "unpaid_ht_eur": sum(b["unpaid_ht_eur"] for b in kpis["branch_kpis"]),
                "overdue_chasing_count": kpis["overdue_payment_chasing_count"],
                "overdue_chasing_ht_eur": kpis["overdue_payment_chasing_eur"],
            },
            "revenue_recovery": {
                "fast_december_recovery_eur": 133838,
                "unbilled_completed_operations": kpis["unbilled_completed_operations"],
                "recovered_missing_client_invoices": 960,
                "won_quotes_not_invoiced_links": fkpis["quote_invoice_links"],
                "unsent_quotes_count": followup["unsent_quotes_count"],
                "unsent_quotes_ht_eur": followup["unsent_quotes_ht_eur"],
                "expired_express_contracts_count": followup["expired_express_contracts_count"],
                "expired_express_contracts_annual_eur": followup["expired_express_contracts_annual_eur"],
                "debtor_4_groups": groups,
            },
            "dispatch_and_operations": {
                "active_headcount": kpis["active_headcount"],
                "repeat_visit_rate_pct": kpis["repeat_visit_rate_pct"],
                "aircall_answer_rate_pct": kpis["aircall_answer_rate_pct"],
                "waiting_dec1_5_jobs_with_part_in_stock": van["waiting_dec1_5_jobs_with_part_in_stock_count"],
                "van_kit_stockout_lines": kpis["van_kit_stockout_lines"],
                "operation_equipment_links": fkpis["operation_equipment_links"],
                "fused_master_clients": fkpis["fused_master_clients"],
                "duplicate_accounts_merged": fkpis["duplicate_client_accounts"],
            },
            "compliance_and_fgas": {
                "legal_leak_checks_overdue": fkpis["legal_leak_checks_overdue"],
                "fgas_no_contract_over_5t": followup["fgas_uninspected_over_5t_count"],
            },
        }

    def get_notifications_feed(self) -> list[dict[str, str]]:
        """Structured live notifications across Payments, Repairs/Dispatch, and Annual F-Gas."""
        snap = self.build_live_snapshot()
        fin = snap.get("financial_burn_and_cash", {})
        rec = snap.get("revenue_recovery", {})
        ops = snap.get("dispatch_and_operations", {})
        comp = snap.get("compliance_and_fgas", {})
        return [
            {
                "category": "Paiements & Recouvrement",
                "severity": "CRITICAL",
                "message": (
                    f"{fr_int(fin.get('overdue_chasing_count', 0))} factures en retard "
                    f"({fr_eur(fin.get('overdue_chasing_ht_eur', 0))} HT). Groupe 4 : appel par une personne obligatoire."
                ),
            },
            {
                "category": "Dépannages & Dispatch (1–5 Déc)",
                "severity": "HIGH",
                "message": (
                    f"{ops.get('waiting_dec1_5_jobs_with_part_in_stock', 0)} interventions en attente ont déjà "
                    f"la pièce en stock magasin · {fr_int(rec.get('unbilled_completed_operations', 0))} interventions terminées non facturées."
                ),
            },
            {
                "category": "Contrôles Annuels F-Gas",
                "severity": "HIGH",
                "message": (
                    f"{fr_int(comp.get('legal_leak_checks_overdue', 0))} équipements ont dépassé la date légale "
                    "de contrôle d'étanchéité (Règlement UE 2024/573)."
                ),
            },
            {
                "category": "Devis & Renouvellements",
                "severity": "MEDIUM",
                "message": (
                    f"{rec.get('unsent_quotes_count', 0)} devis non envoyés "
                    f"({fr_eur(rec.get('unsent_quotes_ht_eur', 0))} HT) · "
                    f"{rec.get('expired_express_contracts_count', 0)} contrats expirés "
                    f"({fr_eur(rec.get('expired_express_contracts_annual_eur', 0))} par an)."
                ),
            },
        ]

    def get_activity(self, limit: int = 8) -> dict[str, Any]:
        """What the assistants did, newest first, with the counters the CEO screen shows on top."""
        if self.activity is None:
            return {"events": [], "counters": {"waiting": 0, "validated": 0, "corrected": 0, "refused": 0, "total": 0}}
        return {"events": self.activity.recent(limit), "counters": self.activity.counters()}

    # ── answering a question ─────────────────────────────────────────────────
    def _document_hits(self, question: str, top_k: int = 3) -> list[dict[str, Any]]:
        if self.prompt_cache is None:
            return []
        try:
            hits = self.prompt_cache.search_context(question, top_k=top_k, kinds=DOCUMENT_KINDS)
        except Exception:  # noqa: BLE001 - documents are a bonus, never a blocker
            return []
        # Offline the vectors are only hashes: a hit found by them alone is noise, not an answer.
        return [h for h in hits if h.get("match") != "offline"]

    @staticmethod
    def _excerpt(hit: dict[str, Any], limit: int = 460) -> dict[str, str]:
        label, _sep, body = str(hit.get("text", "")).partition("\n")
        body = re.sub(r"\s*\n\s*", " ", body).strip()
        if len(body) > limit:
            cut = max(body.rfind(". ", 0, limit), body.rfind("; ", 0, limit))
            body = body[: cut + 1 if cut > limit * 0.5 else limit].rstrip() + " …"
        return {"label": label.strip(), "text": body, "source": str(hit.get("source_file") or hit.get("source_ref") or "")}

    def _ai_reading(self, question: str, cards: list[dict[str, Any]], excerpts: list[dict[str, str]]) -> str:
        """A short reading written by the AI, kept only if every large number in it comes from the data."""
        if self.vertex is None or self.vertex.mock_mode:
            return ""
        facts = [{"title": c["title"], "answer": c["answer"], "figures": c.get("tiles", [])} for c in cards]
        digest = "" if cards else ceo_insights.facts_digest(self.orm)
        prompt = (
            "Tu aides la Présidente de Brévane Froid & Cuisine, qui n'est pas technicienne. "
            "L'entreprise est sous sauvegarde : aucune embauche, aucun licenciement, aucun investissement de plus de 10 000 €.\n"
            f"Question : {question}\n"
            f"Chiffres calculés par le code (seule vérité, à ne jamais modifier ni arrondir autrement) : {facts}\n"
            f"Autres chiffres disponibles : {digest}\n"
            f"Passages des documents de l'entreprise : {excerpts}\n"
            "Écris 2 à 4 phrases simples, dans la langue de la question, qui répondent à la question et disent quoi en retenir. "
            "N'invente aucun chiffre : n'utilise que ceux donnés ci-dessus. Si l'information manque, dis-le simplement. "
            "Pas de jargon, pas de liste, pas de titre."
        )
        try:
            ans, _cost = self.vertex.generate_structured(prompt, CEORagAnswer, False, CEORagAnswer(answer_markdown=""))
        except Exception:  # noqa: BLE001
            return ""
        text = (ans.answer_markdown or "").strip()
        allowed = re.sub(r"\D", "", f"{facts} {digest} {excerpts}")
        for number in re.findall(r"\d[\d\s\u202f\u00a0.,]*\d", text):
            digits = re.sub(r"\D", "", number)
            if len(digits) >= 4 and digits not in allowed:
                return ""  # a figure the data does not hold: drop the whole reading
        return text

    def answer(self, question: str) -> dict[str, Any]:
        """Structured answer for the CEO screen: computed cards first, document passages when asked."""
        question = (question or "").strip()
        scored = ceo_insights.score_topics(question)
        top_score = scored[0][1] if scored else 0
        asked_documents = any(cue in ceo_insights.plain(question) for cue in _DOCUMENT_CUES)
        cards = ceo_insights.insights_for(self.orm, question)
        if top_score < 3 and (asked_documents or top_score < 2):
            cards = []  # one vague word is not a reason to show a chart
        excerpts: list[dict[str, str]] = []
        if asked_documents or not cards:
            excerpts = [self._excerpt(h) for h in self._document_hits(question)]
        if asked_documents and excerpts and top_score < 5:
            cards = []  # "what does the memo say about…": the passages are the answer, not a chart
        mode = "figures" if cards else ("documents" if excerpts else "overview")
        note = ""
        if mode == "overview" and self.orm is not None:
            cards = [ceo_insights.overview(self.orm)]
            note = (
                "Je n'ai trouvé ni chiffre ni document qui réponde exactement à cette question. "
                "Voici la vue d'ensemble ; essayez aussi une des questions proposées."
            )
        reading = self._ai_reading(question, cards, excerpts)
        citations = list(dict.fromkeys([src for c in cards for src in c.get("sources", [])] + [e["source"] for e in excerpts]))
        return {
            "question": question,
            "mode": mode,
            "cards": cards,
            "excerpts": excerpts,
            "reading": reading,
            "note": note,
            "citations": citations,
        }

    def answer_ceo_query(self, question: str) -> tuple[str, list[str]]:
        """Plain-text version of `answer`, for the API."""
        result = self.answer(question)
        parts = []
        if result["note"]:
            parts.append(result["note"])
        for card in result["cards"]:
            figures = "\n".join(f"- {t['label']} : **{t['value']}** ({t['hint']})" for t in card.get("tiles", []))
            parts.append(f"**{card['title']}**\n{card['answer']}\n{figures}".strip())
        if result["excerpts"]:
            parts.append(
                "**Dans les documents de l'entreprise**\n"
                + "\n".join(f"- {e['label']} : {e['text']}" for e in result["excerpts"])
            )
        if result["reading"]:
            parts.append(f"*Lecture de l'IA :* {result['reading']}")
        cites = result["citations"] or ["v_metric_branch_kpis"]
        parts.append("*Sources : " + ", ".join(f"`{c}`" for c in cites[:5]) + "*")
        return "\n\n".join(parts), cites
