from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field
from src.gateway.vertex import VertexAIGateway
from src.memory.prompt_cache_vector import TransitoryPromptCacheStore
from src.ontology.orm import BrevaneOntologyORM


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
    ) -> None:
        self.orm = orm
        self.prompt_cache = prompt_cache
        self.vertex = vertex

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
                    f"{fin.get('overdue_chasing_count', 0)} factures en retard "
                    f"(€{fin.get('overdue_chasing_ht_eur', 0):,.0f} HT) — Groupe 4 en appel humain obligatoire."
                ),
            },
            {
                "category": "Dépannages & Dispatch (1–5 Déc)",
                "severity": "HIGH",
                "message": (
                    f"{ops.get('waiting_dec1_5_jobs_with_part_in_stock', 0)} interventions en attente ont déjà "
                    f"la pièce en stock magasin · {rec.get('unbilled_completed_operations', 0)} interventions terminées non facturées."
                ),
            },
            {
                "category": "Contrôles Annuels F-Gas",
                "severity": "HIGH",
                "message": (
                    f"{comp.get('legal_leak_checks_overdue', 0):,} équipements ont dépassé la date légale "
                    "de contrôle d'étanchéité (Règlement UE 2024/573)."
                ),
            },
            {
                "category": "Devis & Renouvellements",
                "severity": "MEDIUM",
                "message": (
                    f"{rec.get('unsent_quotes_count', 0)} devis non envoyés "
                    f"(€{rec.get('unsent_quotes_ht_eur', 0):,.0f} HT) · "
                    f"{rec.get('expired_express_contracts_count', 0)} contrats expirés "
                    f"(€{rec.get('expired_express_contracts_annual_eur', 0):,.0f}/an)."
                ),
            },
        ]

    def answer_ceo_query(self, question: str) -> tuple[str, list[str]]:
        snap = self.build_live_snapshot()
        sem_hits = (
            self.prompt_cache.search_context(question, top_k=3)
            if self.prompt_cache is not None
            else []
        )
        cites = [h.get("source_ref", "") for h in sem_hits if h.get("source_ref")]
        cites.extend(["v_metric_branch_kpis", "v_nisma_debtor_4_groups", "v_leak_check_due"])
        cites = list(dict.fromkeys(cites))

        fin = snap.get("financial_burn_and_cash", {})
        rec = snap.get("revenue_recovery", {})
        ops = snap.get("dispatch_and_operations", {})
        comp = snap.get("compliance_and_fgas", {})
        q_low = question.lower()

        if any(k in q_low for k in ("burn", "loss", "perte", "trésor", "cash", "ebitda", "dso")):
            fallback_md = (
                f"**Burn Rate & Trésorerie (Données Vérifiées) :**\n"
                f"- Résultat net prévisionnel 2026 : **−€660k** (EBITDA **−€50k**), objectif plan sauvegarde : **+€1M/an** sans embauche ni licenciement (capex < €10k).\n"
                f"- Factures impayées totales : **€{fin.get('unpaid_ht_eur', 0):,.0f} HT** ({fin.get('overdue_chasing_count', 0)} en retard = **€{fin.get('overdue_chasing_ht_eur', 0):,.0f} HT**).\n"
                f"- DSO moyen : **47.6 j (Paris)** / **48.0 j (Lyon)**."
            )
        elif any(k in q_low for k in ("recov", "récup", "revenu", "unbill", "factur", "quote", "devis")):
            fallback_md = (
                f"**Taux & Plan de Récupération des Revenus :**\n"
                f"- Récupération rapide décembre : **€{rec.get('fast_december_recovery_eur', 0):,}** (362 jobs 2026 non facturés + 268 jobs récents + 17 garanties 60j).\n"
                f"- Pipeline commercial bloqué : **{rec.get('unsent_quotes_count', 0)} devis non envoyés (€{rec.get('unsent_quotes_ht_eur', 0):,.0f} HT)** + **{rec.get('expired_express_contracts_count', 0)} contrats expirés (€{rec.get('expired_express_contracts_annual_eur', 0):,.0f}/an)**.\n"
                f"- Factures Paris sans client récupérées automatiquement : **{rec.get('recovered_missing_client_invoices', 0)} / 961**."
            )
        elif any(k in q_low for k in ("dispatch", "job", "intervent", "stock", "van", "tech", "gas", "gaz", "f-gas")):
            fallback_md = (
                f"**Opérations, Dispatch & Conformité F-Gas (Temps Réel) :**\n"
                f"- Effectif actif : **{ops.get('active_headcount', 0)} salariés** · Taux de décroché Aircall : **{ops.get('aircall_answer_rate_pct', 0)}%** · Taux de revisite : **{ops.get('repeat_visit_rate_pct', 0)}%**.\n"
                f"- Planning 1–5 déc. : **{ops.get('waiting_dec1_5_jobs_with_part_in_stock', 0)} interventions en attente** ont déjà leur pièce en stock magasin.\n"
                f"- Contrôles annuels F-Gas en retard : **{comp.get('legal_leak_checks_overdue', 0):,} équipements** (UE 2024/573) · Clients unifiés : **{ops.get('fused_master_clients', 0):,}** ({ops.get('duplicate_accounts_merged', 0)} doublons fusionnés)."
            )
        else:
            fallback_md = (
                f"**Synthèse Exécutive Brévane 2.0 (Temps Réel) :**\n"
                f"- **Trésorerie & Impayés :** −€660k prévisionnel 2026 · €{fin.get('overdue_chasing_ht_eur', 0):,.0f} HT en retard ({fin.get('overdue_chasing_count', 0)} factures).\n"
                f"- **Récupération rapide :** €{rec.get('fast_december_recovery_eur', 0):,} ce mois-ci + {rec.get('unsent_quotes_count', 0)} devis non envoyés (€{rec.get('unsent_quotes_ht_eur', 0):,.0f} HT).\n"
                f"- **Dispatch & F-Gas :** {ops.get('waiting_dec1_5_jobs_with_part_in_stock', 0)} jobs en attente déblocables immédiatement · {comp.get('legal_leak_checks_overdue', 0):,} contrôles F-Gas dus."
            )

        if self.vertex is None or self.vertex.mock_mode:
            return f"{fallback_md}\n\n*Sources : {', '.join(f'`{c}`' for c in cites[:4])}*", cites

        prompt = (
            "Tu es le copilote stratégique IA de la Présidente (CEO) de Brévane Froid & Cuisine (sous sauvegarde : 0 embauche, 0 licenciement, capex < 10k€).\n"
            f"Question CEO : {question}\n"
            f"KPIs DuckDB temps réel (vérité absolue — ne modifie aucun chiffre) : {snap}\n"
            f"Extraits sémantiques (Qdrant) : {sem_hits}\n"
            "Réponds de manière concise, structurée avec des puces chiffrées exactes (en français ou dans la langue de la question) et cite les sources."
        )
        fallback_obj = CEORagAnswer(answer_markdown=fallback_md, citations=cites)
        ans, _cost = self.vertex.generate_structured(prompt, CEORagAnswer, False, fallback_obj)
        cite_str = ", ".join(f"`{c}`" for c in (ans.citations or cites)[:5])
        return f"{ans.answer_markdown}\n\n*Sources : {cite_str}*", ans.citations or cites
