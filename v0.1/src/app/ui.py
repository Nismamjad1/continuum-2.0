from __future__ import annotations

import json
import uuid
from typing import Any

import gradio as gr
import pandas as pd
from src.contracts import MemoryCorrection

# Real late-Nov / Dec 1-5 2026 Brévane transcript presets (zero audio upload needed)
CLIENT_REQUEST_PRESETS: dict[str, dict[str, str]] = {
    "Dec 01 · P1 Paris — Pizzeria Fratelli Paris-15e (Compresseur)": {
        "client": "CLI-10644",
        "branch": "PARIS",
        "transcript": (
            "[Appel SAV IDF · 01/12/2026 08:15] Bonjour, c'est Pizzeria Fratelli Paris-15e (CLI-10644). "
            "Notre chambre froide positive est à +11°C depuis ce matin, on a toute la marchandise du service de midi dedans ! "
            "Un technicien est déjà passé il y a 3 jours, il manquait le compresseur COMP-KAL-114. Pouvez-vous passer en urgence P1 ?"
        ),
    },
    "Dec 01 · P1 Lyon — BAR DE LA MAIRIE BIS 63 (Fluide + Revisite)": {
        "client": "411LY0450",
        "branch": "LYON",
        "transcript": (
            "[Appel SAV Lyon · 01/12/2026 09:05] Allô Vénissieux, Bar de la Mairie Bis 63 (411LY0450). "
            "La vitrine réfrigérée ne refroidit plus, le technicien avait dit qu'il fallait une recharge fluide FLUID-UNI-170. "
            "On ne sait même pas si on a encore un contrat actif chez vous, on peut avoir un créneau aujourd'hui ?"
        ),
    },
    "Nov 30 · Multi-Site — Pausa Café (Paris + Lyon Doublon)": {
        "client": "Pausa Café",
        "branch": "ALL",
        "transcript": (
            "[Email sav-idf@ · 30/11/2026 14:22] Bonjour, groupe Pausa Café (sites Rungis et Lyon-5e). "
            "Panne récurrente sur armoire réfrigérée. Nous avons reçu deux factures différentes Paris et Lyon alors que nous attendons un devis groupé."
        ),
    },
}

FIELD_REPORT_PRESETS: dict[str, dict[str, Any]] = {
    "Nov 30 · Lyon Bon Papier Non Facturé — CHEZ DU PORT SUD 55 (LY26-6004)": {
        "client": "411LY0304",
        "branch": "LYON",
        "duration_min": 75,
        "contract_tier": "NONE",
        "part_ref": "SONDE-UNI-100",
        "transcript": (
            "[Transcript Technicien Lyon · 30/11/2026 · Bon LY26-6004] "
            "Intervention terminée chez Chez Du Port Sud 55 (411LY0304). Remplacement sonde NTC SONDE-UNI-100 sur armoire positive, "
            "dégivrage complet et test 1h15 sur site. Machine repartie à +3°C. Pas de contrat actif, à facturer."
        ),
    },
    "Nov 30 · Lyon Cantine Parc Tertiaire Bis 40 (LY26-5660 · P1)": {
        "client": "411LY1490",
        "branch": "LYON",
        "duration_min": 90,
        "contract_tier": "CONFORT",
        "part_ref": "CONTA-UNI-100",
        "transcript": (
            "[Transcript Technicien Lyon · 30/11/2026 · Bon LY26-5660] "
            "P1 Cantine Parc Tertiaire Bis 40 (411LY1490). Contacteur HS remplacé (CONTA-UNI-100), durée 1h30. "
            "Client en contrat Confort : déplacement et main-d'œuvre inclus, seule la pièce est facturable !"
        ),
    },
    "Nov 30 · Paris IDF — Maison Événements (INT-IDF-2026-18300)": {
        "client": "CLI-11256",
        "branch": "PARIS",
        "duration_min": 60,
        "contract_tier": "ESSENTIEL",
        "part_ref": "JOINT-UNI-100",
        "transcript": (
            "[Transcript Technicien IDF · 30/11/2026 · INT-IDF-2026-18300] "
            "Maison Événements (CLI-11256), remplacement joint de porte magnétique JOINT-UNI-100, 1h00 sur site. "
            "Contrat Essentiel : dépannage hors préventif, donc déplacement + main-d'œuvre + pièce à facturer."
        ),
    },
}


def build_gradio_app(
    crm: Any,
    orchestrator: Any,
    persistence: Any,
    config: dict[str, Any],
    orm: Any = None,
    vertex: Any = None,
) -> gr.Blocks:
    """Transcript-driven Brévane 2.0 Staging UI aligned 1:1 with Nisma's 6-Agent Claude Research.

    Zero live audio microphone dependency: uses real late-Nov / Dec 2026 French transcripts
    grounded in Brévane's DuckDB Graph Ontology + Vertex AI EU + Firestore HITL persistence.
    """

    def load_client_preset(preset_name: str) -> tuple[str, str, str]:
        p = CLIENT_REQUEST_PRESETS[preset_name]
        return p["client"], p["branch"], p["transcript"]

    def run_agent1_client_request(
        client_query: str, branch: str, transcript: str
    ) -> tuple[str, str, str, str]:
        tid = f"REQ-{str(uuid.uuid4())[:6].upper()}"
        res = orchestrator.run_event(
            {
                "request_id": tid,
                "workflow_id": "autonomous_ops_call_assist",
                "branch": branch,
                "employee_role": "DISPATCHER",
                "client_query": client_query,
                "transcript": transcript,
                "audio_file_path": None,
            }
        )
        st = res["state"]
        rec = st.get("recommendation", {})
        c360 = st.get("client_360", {})
        banner = (
            f"### [{rec.get('urgency', 'INFO')}] Agent 1 · Demande Client (`{res['status']}`)\n"
            f"**Notification SAV → Planning :** {rec.get('employee_notification_fr', '')}\n\n"
            f"**Action recommandée :** {rec.get('selling_strategy_fr', '')}\n\n"
            f"**Drapeaux Tier 0 :** `{', '.join(st.get('risk_flags', [])) or 'NONE'}` | "
            f"**Impact estimé :** €{rec.get('estimated_euro_impact', 0):,.0f} | "
            f"**Coût Vertex AI :** €{st.get('estimated_cost_eur', 0):.4f}"
        )
        return (
            tid,
            banner,
            json.dumps(c360, indent=2, ensure_ascii=False),
            json.dumps(rec, indent=2, ensure_ascii=False),
        )

    def load_field_preset(preset_name: str) -> tuple[str, str, int, str, str, str]:
        p = FIELD_REPORT_PRESETS[preset_name]
        return (
            p["client"],
            p["branch"],
            int(p["duration_min"]),
            p["contract_tier"],
            p["part_ref"],
            p["transcript"],
        )

    def run_agent3_field_report(
        client_query: str,
        branch: str,
        duration_min: int,
        contract_tier: str,
        part_ref: str,
        transcript: str,
    ) -> tuple[str, str, str, str]:
        tid = f"JOB-{str(uuid.uuid4())[:6].upper()}"
        price_obj = (
            orm.compute_deterministic_job_price(
                branch=branch,
                duration_min=int(duration_min),
                contract_tier=contract_tier,
                part_refs=[part_ref.strip()] if part_ref and part_ref.strip() else [],
            ).model_dump()
            if orm is not None
            else {}
        )
        res = orchestrator.run_event(
            {
                "request_id": tid,
                "workflow_id": "field_capture_discovery",
                "branch": branch,
                "employee_role": "TECHNICIAN",
                "client_query": client_query,
                "transcript": transcript,
                "audio_file_path": None,
            }
        )
        st = res["state"]
        rec = st.get("recommendation", {})
        banner = (
            f"### Agent 3 · Compte-Rendu & Facture Déterministe (`{res['status']}`)\n"
            f"**Règle tarifaire 2026 (0€ LLM math) :** "
            f"Déplacement €{price_obj.get('travel_ht_eur', 0):.2f} + "
            f"MO €{price_obj.get('labor_ht_eur', 0):.2f} + "
            f"Pièces €{price_obj.get('parts_ht_eur', 0):.2f} = "
            f"**€{price_obj.get('total_ht_eur', 0):.2f} HT (€{price_obj.get('total_ttc_eur', 0):.2f} TTC)** "
            f"*(Contrat `{price_obj.get('contract_tier', 'NONE')}`)*\n\n"
            f"**Synthèse IA :** {rec.get('employee_notification_fr', '')}"
        )
        return (
            tid,
            banner,
            json.dumps(price_obj, indent=2, ensure_ascii=False),
            json.dumps(rec, indent=2, ensure_ascii=False),
        )

    def load_unbilled_3w() -> pd.DataFrame:
        if orm is None:
            return pd.DataFrame()
        return pd.DataFrame(orm.get_recent_unbilled_jobs(since_date="2026-11-10", limit=25))

    def load_van_kit_tables() -> tuple[pd.DataFrame, pd.DataFrame]:
        if orm is None:
            return pd.DataFrame(), pd.DataFrame()
        vk = orm.get_van_kit_and_waiting_in_stock(limit=20)
        return pd.DataFrame(vk["waiting_dec1_5_jobs_in_stock"]), pd.DataFrame(vk["top_36_van_parts_sample"])

    def load_sales_and_compliance() -> tuple[str, pd.DataFrame, pd.DataFrame]:
        if orm is None:
            return "", pd.DataFrame(), pd.DataFrame()
        fs = orm.get_followup_sales_and_compliance(limit=15)
        unsent = [q.model_dump() for q in orm.get_sales_quote_pipeline(status="a_envoyer", limit=34)]
        summary = (
            f"### Plan Relances & Conformité (Tier 0 DuckDB Ontology)\n"
            f"- **Devis non envoyés (`a_envoyer`) :** **{fs['unsent_quotes_count']}** devis = **€{fs['unsent_quotes_ht_eur']:,.2f} HT**\n"
            f"- **Contrats expirés (reconduction expresse) :** **{fs['expired_express_contracts_count']}** contrats = **€{fs['expired_express_contracts_annual_eur']:,.0f}/an**\n"
            f"- **Machines F-Gas ≥ 5t CO₂ eq sans contrôle 12m (hors contrat) :** **{fs['fgas_uninspected_over_5t_count']:,}** équipements"
        )
        return summary, pd.DataFrame(unsent), pd.DataFrame(fs["fgas_top_opportunities"])

    def load_debtor_groups() -> pd.DataFrame:
        if orm is None:
            return pd.DataFrame()
        return pd.DataFrame([g.model_dump() for g in orm.get_debtor_4_groups_summary()])

    def load_debtors_for_group(group_name: str) -> tuple[pd.DataFrame, str]:
        if orm is None:
            return pd.DataFrame(), ""
        rows = orm.get_debtors_in_group(group_name, limit=15)
        if group_name == "GROUP_4_STOPPED_HUMAN_CALL":
            policy_msg = (
                "⛔ **RÈGLE HITL STRICTE (Groupe 4 — Arrêt de paiement ≥ 6 mois) :** "
                "Aucun e-mail automatique autorisé. Appel humain obligatoire par la Chargée de recouvrement."
            )
        elif group_name == "GROUP_3_STRETCHED_EMI":
            policy_msg = (
                "🟡 **Groupe 3 (Tension trésorerie > 2× paiement mensuel habituel) :** "
                "Proposer un échéancier (EMI 6 à 12 mois) validé par la Chargée de recouvrement."
            )
        else:
            policy_msg = (
                "🟢 **Groupes 1 & 2 (Payeurs normaux) :** "
                "Relance directe avec lien de paiement (Groupe 1) ou appel personnalisé (Groupe 2) après validation HITL."
            )
        return pd.DataFrame(rows), policy_msg

    def handle_approval(tid: str, decision: str, approver: str, note: str) -> str:
        if not tid.strip():
            return "Aucun Thread ID en attente."
        res = orchestrator.resume_approval(tid.strip(), status=decision, approver=approver, note=note)
        return json.dumps(res["state"].get("audit_record", {}), indent=2, ensure_ascii=False)

    def handle_correction(
        canonical_id: str, field: str, value: str, corrected_by: str, reason: str
    ) -> str:
        parsed_val: Any = value
        if value.lower() in ("true", "false"):
            parsed_val = value.lower() == "true"
        elif value.isdigit():
            parsed_val = int(value)
        corr = MemoryCorrection(
            canonical_id=canonical_id,
            field=field,
            corrected_value=parsed_val,
            corrected_by=corrected_by,
            reason=reason,
        )
        return json.dumps(crm.apply_memory_correction(corr), indent=2, ensure_ascii=False)

    def list_audits() -> str:
        return json.dumps(persistence.list_audits(limit=25), indent=2, ensure_ascii=False)

    def handle_reset() -> str:
        crm.reset_demo_state()
        return "Demo overrides & audit log reset cleanly."

    with gr.Blocks(title="Brévane 2.0 — Company Brain & 6-Agent Staging Desk") as demo:
        gr.Markdown(
            "# Brévane 2.0 — Company Brain & 6-Agent Staging Workflow (Transcript-Driven · Dec 2026)\n"
            "**Architecture :** DuckDB Graph Ontology (174k arêtes) · Vertex AI EU (Gemini 2.5) · "
            "LangGraph HITL · Firestore Persistence · "
            "[**No-Code Drag-and-Drop Canvas (`/workflows/?ui=canvas&__theme=light`)**](/workflows/?ui=canvas&__theme=light)\n\n"
            "> *Mode Production Staging :* Saisie par **transcripts réels (fin nov. / 1–5 déc. 2026)** — zéro dépendance micro/audio, "
            "règles tarifaires & recoupements 100% déterministes (Tier 0), validation humaine obligatoire avant tout envoi."
        )

        # ── TAB 1: Agent 1 — Client's Request (SAV -> Planning) ───────────────
        with gr.Tab("1. Agent 1 · Demande Client (SAV → Planning)"):
            preset1 = gr.Dropdown(
                choices=list(CLIENT_REQUEST_PRESETS.keys()),
                value=list(CLIENT_REQUEST_PRESETS.keys())[0],
                label="Preset Transcript Réel (Fin Nov / 1–5 Déc 2026)",
            )
            with gr.Row():
                c1_client = gr.Textbox(value="CLI-10644", label="Client ID / Nom")
                c1_branch = gr.Radio(["ALL", "PARIS", "LYON"], value="PARIS", label="Agence")
            c1_tx = gr.Textbox(
                lines=4,
                value=CLIENT_REQUEST_PRESETS[list(CLIENT_REQUEST_PRESETS.keys())[0]]["transcript"],
                label="Transcript Appel / E-mail Client (FR)",
            )
            preset1.change(load_client_preset, [preset1], [c1_client, c1_branch, c1_tx])
            c1_btn = gr.Button("Analyser & Préparer Fiche Planning (Envoyer au planning)", variant="primary")
            c1_tid = gr.Textbox(label="Thread ID HITL (à valider en Onglet 6)")
            c1_banner = gr.Markdown()
            with gr.Row():
                c1_c360 = gr.Code(label="Fiche Client 360 (DuckDB Ontology)", language="json")
                c1_rec = gr.Code(label="Synthèse Vertex AI & Citations", language="json")
            c1_btn.click(
                run_agent1_client_request,
                [c1_client, c1_branch, c1_tx],
                [c1_tid, c1_banner, c1_c360, c1_rec],
            )

        # ── TAB 2: Agent 3 — Field Transcript Report + Deterministic Invoice ──
        with gr.Tab("2. Agent 3 · Compte-Rendu Terrain & Facture (€100k Plan Déc.)"):
            preset3 = gr.Dropdown(
                choices=list(FIELD_REPORT_PRESETS.keys()),
                value=list(FIELD_REPORT_PRESETS.keys())[0],
                label="Preset Transcript Technicien (3 dernières semaines · Nov/Déc 2026)",
            )
            with gr.Row():
                f_client = gr.Textbox(value="411LY0304", label="Client ID")
                f_branch = gr.Radio(["PARIS", "LYON"], value="LYON", label="Agence (Tarif €79/€92 vs €69/€86)")
                f_dur = gr.Number(value=75, label="Durée (minutes)")
                f_tier = gr.Dropdown(["NONE", "ESSENTIEL", "CONFORT", "PREMIUM"], value="NONE", label="Contrat")
                f_part = gr.Textbox(value="SONDE-UNI-100", label="Réf. Pièce Catalogue")
            f_tx = gr.Textbox(
                lines=4,
                value=FIELD_REPORT_PRESETS[list(FIELD_REPORT_PRESETS.keys())[0]]["transcript"],
                label="Transcript Compte-Rendu Technicien (FR)",
            )
            preset3.change(load_field_preset, [preset3], [f_client, f_branch, f_dur, f_tier, f_part, f_tx])
            f_btn = gr.Button("Valider Compte-Rendu & Calculer Facture Déterministe", variant="primary")
            f_tid = gr.Textbox(label="Thread ID HITL (Assistante facturation)")
            f_banner = gr.Markdown()
            with gr.Row():
                f_price = gr.Code(label="Facture Déterministe (Grille 2026 + Catalogue)", language="json")
                f_rec = gr.Code(label="Extraction & Citations Vertex AI", language="json")
            f_btn.click(
                run_agent3_field_report,
                [f_client, f_branch, f_dur, f_tier, f_part, f_tx],
                [f_tid, f_banner, f_price, f_rec],
            )

            gr.Markdown("### Rattrapage Fin Nov / Déc 2026 — Interventions Terminées Non Facturées (Objectif >€100k)")
            unbilled_btn = gr.Button("Charger les interventions non facturées (depuis 10/11/2026)")
            unbilled_df = gr.Dataframe(label="Jobs à facturer (Tier 0 DuckDB)", interactive=False)
            unbilled_btn.click(load_unbilled_3w, outputs=unbilled_df)

        # ── TAB 3: Agent 2 — Van Parts Kit & Dec 1-5 Waiting Stock Alerts ─────
        with gr.Tab("3. Agent 2 · Kit Camion 36 Pièces & Alertes Stock (1–5 Déc)"):
            gr.Markdown(
                "### Optimisation Kit Camion (58.8% de couverture vs 5.8% kit 2019 · jusqu'à €89k/an) & "
                "**15 interventions en attente (1–5 Déc) dont la pièce est déjà en stock magasin**"
            )
            vk_btn = gr.Button("Actualiser Alertes Stock 1–5 Déc & Top-36 Kit Camion", variant="primary")
            vk_wait_df = gr.Dataframe(label="Interventions 1–5 Déc 'en_attente_piece' avec pièce EN STOCK", interactive=False)
            vk_top_df = gr.Dataframe(label="Top-36 Pièces Recommandées (pieces_utilisees)", interactive=False)
            vk_btn.click(load_van_kit_tables, outputs=[vk_wait_df, vk_top_df])

        # ── TAB 4: Agents 4 & 6 — Unsent Quotes, Express Renewals & F-Gas ─────
        with gr.Tab("4. Agents 4 & 6 · Devis Rapides, Renouvellements & F-Gas"):
            sc_btn = gr.Button("Charger Devis Non Envoyés (34), Contrats Expirés (223) & F-Gas", variant="primary")
            sc_md = gr.Markdown()
            sc_quotes_df = gr.Dataframe(label="34 Devis 'a_envoyer' (€527,645 HT) — Plus anciens en premier", interactive=False)
            sc_fgas_df = gr.Dataframe(label="Top Équipements F-Gas ≥ 5t CO₂ eq sans contrôle 12m (hors contrat)", interactive=False)
            sc_btn.click(load_sales_and_compliance, outputs=[sc_md, sc_quotes_df, sc_fgas_df])

        # ── TAB 5: Agent 5 — Smart Payment Chasing (4 Debtor Groups) ──────────
        with gr.Tab("5. Agent 5 · Recouvrement Intelligent (4 Groupes · €1.90M)"):
            gr.Markdown(
                "### Segmentation Débiteurs (Recherche Nisma) — 991 clients en retard (€1,900,876 TTC)\n"
                "Groupes 1 & 2 = encaissement rapide · Groupe 3 = **Plan EMI** · Groupe 4 = **Appel humain obligatoire (jamais d'e-mail auto)**."
            )
            dg_btn = gr.Button("Charger les 4 Groupes Débiteurs (DuckDB Ontology)", variant="primary")
            dg_df = gr.Dataframe(label="Synthèse 4 Groupes Débiteurs + Dépassements Encours Lyon", interactive=False)
            dg_btn.click(load_debtor_groups, outputs=dg_df)

            grp_sel = gr.Radio(
                choices=[
                    "GROUP_1_SMALL_AUTO_REMIND",
                    "GROUP_2_BIGGER_PERSONAL_CALL",
                    "GROUP_3_STRETCHED_EMI",
                    "GROUP_4_STOPPED_HUMAN_CALL",
                ],
                value="GROUP_3_STRETCHED_EMI",
                label="Inspecter un Groupe Débiteur",
            )
            grp_policy_md = gr.Markdown()
            grp_detail_df = gr.Dataframe(label="Top 15 Clients du Groupe Sélectionné", interactive=False)
            grp_sel.change(load_debtors_for_group, [grp_sel], [grp_detail_df, grp_policy_md])

        # ── TAB 6: HITL Approval Gate, Living Memory & Firestore Audit ────────
        with gr.Tab("6. Validation HITL, Mémoire Vivante & Audit Firestore"):
            with gr.Row():
                tid_in = gr.Textbox(label="Thread ID à Valider (depuis Onglet 1 ou 2)")
                dec_in = gr.Radio(["APPROVED", "EDITED", "REJECTED"], value="APPROVED", label="Décision")
                app_in = gr.Textbox(value="Marion (Présidente) / Assistante facturation", label="Approbateur")
            note_in = gr.Textbox(label="Motif / Correction humaine")
            app_btn = gr.Button("Reprendre Checkpoint LangGraph & Écrire Audit Firestore", variant="primary")
            audit_out = gr.Code(label="Enregistrement d'Audit Immuable", language="json")
            c1_tid.change(lambda x: x, c1_tid, tid_in)
            f_tid.change(lambda x: x, f_tid, tid_in)
            app_btn.click(handle_approval, [tid_in, dec_in, app_in, note_in], audit_out)

            gr.Markdown("### Mémoire Vivante (Correction Humaine Persistée en Firestore)")
            with gr.Row():
                cid_in = gr.Textbox(value="CAN-CLI-10000", label="Canonical Client ID")
                fld_in = gr.Dropdown(
                    ["has_maintenance_contract", "unbilled_jobs_count", "repeat_visits_90d"],
                    value="has_maintenance_contract",
                    label="Champ",
                )
                val_in = gr.Textbox(value="true", label="Valeur corrigée")
                who_in = gr.Textbox(value="Dispatch Lyon", label="Corrigé par")
                why_in = gr.Textbox(value="Contrat signé ce matin", label="Raison")
            corr_btn = gr.Button("Persister Correction Mémoire")
            corr_out = gr.Code(label="Override Firestore", language="json")
            corr_btn.click(handle_correction, [cid_in, fld_in, val_in, who_in, why_in], corr_out)

            with gr.Row():
                refresh_audit_btn = gr.Button("Actualiser Journal d'Audit Firestore")
                reset_btn = gr.Button("Réinitialiser État Démo", variant="stop")
            audits_view = gr.Code(label="Audit Log (25 derniers événements)", language="json")
            reset_out = gr.Textbox(label="Statut Reset")
            refresh_audit_btn.click(list_audits, outputs=audits_view)
            reset_btn.click(handle_reset, outputs=reset_out)

    return demo
