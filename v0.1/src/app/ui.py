from __future__ import annotations

import json
import uuid
from typing import Any

import gradio as gr
import pandas as pd
from src.contracts import MemoryCorrection
from src.orchestrator.persona_graph import PERSONA_META
from src.prompts.templates import PROMPT_TEMPLATES

# Strictly coherent presets: Agency + Client ID + Transcript ALWAYS belong to the same branch & customer
PERSONA_DEFAULTS: dict[str, dict[str, Any]] = {
    "sav": {
        "agency": "PARIS",
        "client": "CLI-10644",
        "part_ref": "COMP-KAL-114",
        "duration_min": 60,
        "job_date": "2026-12-01",
        "debtor_group": "GROUP_1_SMALL_AUTO_REMIND",
        "text": (
            "[Appel SAV IDF · 01/12/2026 08:15] Bonjour, Pizzeria Fratelli Paris-15e (CLI-10644). "
            "Notre chambre froide positive est à +11°C avec toute la marchandise du midi. "
            "Il manquait le compresseur COMP-KAL-114 lors de la dernière visite. Besoin d'un passage urgent P1."
        ),
        "task_hint": "**Tâche SAV (Agent 1) :** Analyser la demande client (transcript), identifier client/machine/contrat dans le CRM unifié, puis proposer le créneau au Planificateur.",
    },
    "planner": {
        "agency": "ALL",
        "client": "",
        "part_ref": "",
        "duration_min": 60,
        "job_date": "2026-12-01",
        "debtor_group": "GROUP_1_SMALL_AUTO_REMIND",
        "text": "Vérification déterministe des pièces en stock magasin pour les interventions en attente et mise à jour du kit camion.",
        "task_hint": "**Tâche Planificateur (Agents 1 & 2 · Code pur sans LLM) :** Approuver le nouveau kit camion basé sur les consommations réelles et débloquer les visites en attente dont la pièce est en stock.",
    },
    "technician": {
        "agency": "LYON",
        "client": "411LY0304",
        "part_ref": "SONDE-UNI-100",
        "duration_min": 75,
        "job_date": "2026-11-30",
        "debtor_group": "GROUP_1_SMALL_AUTO_REMIND",
        "text": (
            "[Transcript Technicien Lyon · 30/11/2026 · Bon LY26-6004] "
            "Chez Du Port Sud 55 (411LY0304, Vénissieux). Remplacement sonde NTC SONDE-UNI-100 sur armoire positive, "
            "dégivrage complet et test +3°C, durée 75 minutes, résolu."
        ),
        "task_hint": "**Tâche Technicien (Agent 3) :** Convertir le transcript terrain en compte-rendu + brouillon de facture calculé par la grille tarifaire 2026 (jamais par l'IA).",
    },
    "sales_admin": {
        "agency": "PARIS",
        "client": "CLI-21562",
        "part_ref": "",
        "duration_min": 60,
        "job_date": "2026-10-02",
        "debtor_group": "GROUP_1_SMALL_AUTO_REMIND",
        "text": (
            "[Devis DV26-01439 · 02/10/2026 · Agence Gennevilliers] "
            "Restaurant d'entreprise Campus Nord (CLI-21562) : demande de remplacement armoire réfrigérée non encore envoyée."
        ),
        "task_hint": "**Tâche Assistante ADV Devis (Agent 4) :** Rédiger les devis non envoyés (tarifs catalogue uniquement) et relancer les contrats expirés — blocage automatique si facture impayée.",
    },
    "qhse": {
        "agency": "ALL",
        "client": "CLI-10000",
        "part_ref": "",
        "duration_min": 60,
        "job_date": "2026-12-01",
        "debtor_group": "GROUP_1_SMALL_AUTO_REMIND",
        "text": "Rappel réglementaire F-Gas pour les équipements dépassant le seuil de 5 tonnes éq. CO₂ sans contrôle sur les 12 derniers mois.",
        "task_hint": "**Tâche Responsable QHSE (Agent 6) :** Valider les rappels réglementaires de contrôle d'étanchéité (≥ 5t CO₂ éq.) avec bloc transition fluide si R404A.",
    },
    "collections": {
        "agency": "ALL",
        "client": "CLI-14292",
        "part_ref": "",
        "duration_min": 60,
        "job_date": "2026-12-01",
        "debtor_group": "GROUP_3_STRETCHED_EMI",
        "text": "Relance recouvrement adaptée à la capacité de paiement 12 mois du client (échéancier EMI pour Groupe 3 ; appel humain uniquement pour Groupe 4).",
        "task_hint": "**Tâche Chargée de Recouvrement (Agent 5) :** Approuver les relances par groupe débiteur (Groupes 1–3) et traiter le Groupe 4 uniquement par appel humain.",
    },
    "management": {
        "agency": "ALL",
        "client": "",
        "part_ref": "",
        "duration_min": 60,
        "job_date": "2026-12-01",
        "debtor_group": "GROUP_1_SMALL_AUTO_REMIND",
        "text": "Lecture seule des indicateurs de capacité par agence et service (procédure de sauvegarde : zéro embauche, zéro licenciement).",
        "task_hint": "**Tâche Direction / RH (Code pur · Lecture seule) :** Consulter la capacité objective par agence/service sans aucun jugement sur les personnes.",
    },
}

ROLE_CHOICES = [(meta["label"], key) for key, meta in PERSONA_META.items()]


def build_gradio_app(
    crm: Any,
    orchestrator: Any,
    persistence: Any,
    config: dict[str, Any],
    orm: Any = None,
    vertex: Any = None,
    persona_graph: Any = None,
) -> gr.Blocks:
    """Human-first 'Je suis…' One-Screen-Per-Person UI + Jury Workflow Tab (zero login, zero HF token)."""

    def _live_role_table(role_key: str, agency: str, debtor_group: str) -> pd.DataFrame:
        if orm is None:
            return pd.DataFrame()
        if role_key == "planner":
            return pd.DataFrame(orm.get_van_kit_and_waiting_in_stock(limit=15)["waiting_dec1_5_jobs_in_stock"])
        if role_key == "technician":
            return pd.DataFrame(orm.get_recent_unbilled_jobs(since_date="2026-11-10", limit=15))
        if role_key == "sales_admin":
            return pd.DataFrame([q.model_dump() for q in orm.get_sales_quote_pipeline(branch=agency, status="a_envoyer", limit=15)])
        if role_key == "qhse":
            return pd.DataFrame(orm.get_followup_sales_and_compliance(limit=15)["fgas_top_opportunities"])
        if role_key == "collections":
            return pd.DataFrame(orm.get_debtors_in_group(debtor_group, limit=15))
        if role_key == "management":
            return pd.DataFrame([h.model_dump() for h in orm.get_hr_workforce_metrics(branch=agency)])
        # SAV default: show client matches
        return pd.DataFrame([c.model_dump() for c in orm.get_client_graph(client_query="CLI-10644", branch="PARIS", limit=5)])

    def on_persona_change(role_key: str) -> tuple[str, str, str, str, int, str, str, str, str, pd.DataFrame]:
        d = PERSONA_DEFAULTS[role_key]
        meta = PERSONA_META[role_key]
        tbl = _live_role_table(role_key, d["agency"], d["debtor_group"])
        return (
            d["task_hint"],
            d["agency"],
            d["client"],
            d["part_ref"],
            d["duration_min"],
            d["job_date"],
            d["debtor_group"],
            d["text"],
            meta["approver_default"],
            tbl,
        )

    def run_for_persona(
        role_key: str,
        agency: str,
        client_id: str,
        part_ref: str,
        duration_min: int,
        job_date: str,
        debtor_group: str,
        transcript_text: str,
    ) -> tuple[str, str, str, str, pd.DataFrame]:
        tid = f"BG-{role_key.upper()[:4]}-{str(uuid.uuid4())[:5].upper()}"
        res = persona_graph.run_persona(
            {
                "request_id": tid,
                "role": role_key,
                "agency": agency,
                "client": client_id,
                "part_ref": part_ref,
                "duration_min": int(duration_min or 60),
                "job_date": job_date,
                "debtor_group": debtor_group,
                "text": transcript_text,
            }
        )
        st = res["state"]
        draft = st.get("draft", {})
        checks = st.get("checks", [])
        citations = draft.get("citations", [])
        inv = st.get("facts", {}).get("deterministic_invoice")

        price_line = ""
        if inv:
            price_line = (
                f"\n**Facture Déterministe (Grille 2026 — 0€ LLM math) :** "
                f"Déplacement €{inv['travel_ht_eur']:.2f} + MO €{inv['labor_ht_eur']:.2f} + "
                f"Pièces €{inv['parts_ht_eur']:.2f} = **€{inv['total_ht_eur']:.2f} HT (€{inv['total_ttc_eur']:.2f} TTC)** "
                f"*(Contrat `{inv['contract_tier']}`)*\n"
            )

        checks_md = "\n".join(f"- `{c}`" for c in checks) if checks else "- Aucun blocage détecté"
        cites_md = ", ".join(f"`{c}`" for c in citations) if citations else "`à vérifier`"

        card_md = (
            f"### {draft.get('subject_fr', 'Résultat Agent')} · Statut : `{res['status']}`\n"
            f"{price_line}\n"
            f"**Brouillon proposé (FR) :**\n> {draft.get('draft_fr', '')}\n\n"
            f"**Garde-fous vérifiés par le code :**\n{checks_md}\n\n"
            f"**Sources citées (provenance) :** {cites_md}\n\n"
            f"*Coût Vertex AI EU : €{st.get('estimated_cost_eur', 0):.4f} · Latence : {st.get('latency_ms', 0)} ms*"
        )
        tbl = _live_role_table(role_key, agency, debtor_group)
        return (
            tid,
            card_md,
            json.dumps(st.get("fields", {}), indent=2, ensure_ascii=False),
            json.dumps(st.get("facts", {}), indent=2, ensure_ascii=False, default=str),
            tbl,
        )

    def submit_decision(tid: str, decision: str, approver: str, note: str) -> str:
        if not tid.strip():
            return "Exécutez d'abord une action ci-dessus pour obtenir un Thread ID en attente."
        if not approver.strip():
            return "Garde-fou : une approbation nommée est obligatoire avant tout enregistrement."
        res = persona_graph.decide_persona(tid.strip(), decision=decision, approver=approver.strip(), note=note)
        return json.dumps(res["state"].get("audit_record", {}), indent=2, ensure_ascii=False)

    def load_audits() -> str:
        return json.dumps(persistence.list_audits(limit=25), indent=2, ensure_ascii=False)

    def apply_override(cid: str, field: str, val: str, who: str, reason: str) -> str:
        parsed: Any = val
        if val.lower() in ("true", "false"):
            parsed = val.lower() == "true"
        elif val.isdigit():
            parsed = int(val)
        return json.dumps(
            crm.apply_memory_correction(
                MemoryCorrection(canonical_id=cid, field=field, corrected_value=parsed, corrected_by=who, reason=reason)
            ),
            indent=2,
            ensure_ascii=False,
        )

    def do_reset() -> str:
        crm.reset_demo_state()
        return "État démo et overrides Firestore réinitialisés."

    init_d = PERSONA_DEFAULTS["sav"]
    init_tbl = _live_role_table("sav", init_d["agency"], init_d["debtor_group"])
    templates_df = pd.DataFrame(
        [
            {"#": t.template_id, "Template": t.name, "Fixed Output Fields": ", ".join(t.output_fields)}
            for t in PROMPT_TEMPLATES.values()
        ]
    )

    with gr.Blocks(title="Brévane 2.0 — Un Écran Par Métier (Je suis…)") as demo:
        gr.Markdown(
            "# Brévane 2.0 — Assistant Métier Unifié (Paris + Lyon · Sans Connexion)\n"
            "Choisissez votre rôle (**Je suis…**) pour exécuter votre tâche unique sur les données réelles DuckDB + Vertex AI EU (Gemini 2.5), "
            "puis **Validez / Corrigez / Refusez**."
        )

        # ── TAB 1: ONE SCREEN PER PERSON ("Je suis…") ─────────────────────────
        with gr.Tab("1. Je suis… (Espace Métier)"):
            # TOP: Role Picker
            role_picker = gr.Dropdown(
                choices=ROLE_CHOICES,
                value="sav",
                label="Je suis… (sélectionner un persona — aucun login requis)",
            )
            task_hint_md = gr.Markdown(init_d["task_hint"])

            # MIDDLE: The ONE task for the selected persona
            with gr.Row():
                agency_in = gr.Radio(["PARIS", "LYON", "ALL"], value=init_d["agency"], label="Agence")
                client_in = gr.Textbox(value=init_d["client"], label="Client ID (CRM Unifié)")
                part_in = gr.Textbox(value=init_d["part_ref"], label="Réf. Pièce (si applicable)")
                dur_in = gr.Number(value=init_d["duration_min"], label="Durée (min)")
                date_in = gr.Textbox(value=init_d["job_date"], label="Date intervention (YYYY-MM-DD)")
                grp_in = gr.Dropdown(
                    choices=[
                        "GROUP_1_SMALL_AUTO_REMIND",
                        "GROUP_2_BIGGER_PERSONAL_CALL",
                        "GROUP_3_STRETCHED_EMI",
                        "GROUP_4_STOPPED_HUMAN_CALL",
                    ],
                    value=init_d["debtor_group"],
                    label="Groupe Débiteur (Recouvrement)",
                )

            text_in = gr.Textbox(
                lines=3,
                value=init_d["text"],
                label="Transcript / Demande en français (données réelles fin nov. – 5 déc. 2026)",
            )
            run_btn = gr.Button("Exécuter l'agent (LangGraph 8 étapes · DuckDB + Vertex AI EU)", variant="primary")

            # RESULT CARD: Fields + Draft + Citations + Live DuckDB Queue
            active_tid = gr.Textbox(label="Thread LangGraph en pause (HITL interrupt)", interactive=False)
            result_card = gr.Markdown()
            with gr.Accordion("Détails techniques · Champs extraits & Faits DuckDB vérifiés", open=False):
                with gr.Row():
                    fields_json = gr.Code(label="Champs extraits (Templates 1–7)", language="json")
                    facts_json = gr.Code(label="Faits CRM Unifié & Garde-fous (DuckDB)", language="json")

            role_table = gr.Dataframe(
                value=init_tbl,
                label="File opérationnelle en direct (calculée en temps réel depuis DuckDB — zéro chiffre codé en dur)",
                interactive=False,
            )

            # BOTTOM: Named Approval Bar (Valider / Corriger / Refuser)
            gr.Markdown("### Décision Humaine (Approbation nommée obligatoire avant tout envoi)")
            with gr.Row():
                approver_in = gr.Textbox(
                    value=PERSONA_META["sav"]["approver_default"],
                    label="Nom / Rôle de l'approbateur",
                )
                note_in = gr.Textbox(
                    placeholder="Commentaire ou correction avant enregistrement Firestore...",
                    label="Note / Correction",
                )
            with gr.Row():
                btn_approve = gr.Button("✅ Valider", variant="primary")
                btn_edit = gr.Button("✏️ Corriger")
                btn_reject = gr.Button("❌ Refuser", variant="stop")
            approval_out = gr.Code(label="Preuve d'approbation & prochaine date de relance (Firestore)", language="json")

            role_picker.change(
                on_persona_change,
                [role_picker],
                [task_hint_md, agency_in, client_in, part_in, dur_in, date_in, grp_in, text_in, approver_in, role_table],
            )
            run_btn.click(
                run_for_persona,
                [role_picker, agency_in, client_in, part_in, dur_in, date_in, grp_in, text_in],
                [active_tid, result_card, fields_json, facts_json, role_table],
            )
            btn_approve.click(
                lambda t, a, n: submit_decision(t, "VALIDE", a, n),
                [active_tid, approver_in, note_in],
                approval_out,
            )
            btn_edit.click(
                lambda t, a, n: submit_decision(t, "CORRIGE", a, n),
                [active_tid, approver_in, note_in],
                approval_out,
            )
            btn_reject.click(
                lambda t, a, n: submit_decision(t, "REFUSE", a, n),
                [active_tid, approver_in, note_in],
                approval_out,
            )

        # ── TAB 2: WORKFLOW CANVAS & JURY PROOF ───────────────────────────────
        with gr.Tab("2. Workflow IA & Preuve Architecture (Jury)"):
            gr.Markdown(
                "### Canvas No-Code 17 Nœuds (Preuve visuelle pour les 10 pts Architecture)\n"
                "👉 **[Ouvrir le Canvas No-Code Interactif en plein écran (`/workflow`)](/workflow)** "
                "*(Vue graphe à nœuds Gradio `gr.Workflow`, thème clair, zéro chiffre codé en dur)*\n\n"
                "### Chemin LangGraph en 8 Étapes\n"
                "`1. Route by Role (Code)` → `2. Extract Fields (Vertex AI Gemini 2.5)` → "
                "`3. Lookup Unified CRM (DuckDB)` → `4. Apply Rules: Price / >6w / Unpaid Block / 4 Groups (Code)` → "
                "`5. Draft FR Message (Vertex AI)` → `6. Check Guardrails (Code)` → "
                "`7. Pause HITL interrupt() (Person)` → `8. Save Approval + Next Reminder Date (Firestore)`"
            )
            gr.Dataframe(value=templates_df, label="7 Templates de Prompt Structurés (Rôle · Faits Code · Règles · Sortie Fixe · Exemple)", interactive=False)

            gr.Markdown("### Mémoire Vivante & Journal d'Audit (Firestore)")
            with gr.Row():
                ov_cid = gr.Textbox(value="CAN-411LY0304", label="Canonical Client ID")
                ov_fld = gr.Dropdown(["has_maintenance_contract", "unbilled_jobs_count"], value="has_maintenance_contract", label="Champ")
                ov_val = gr.Textbox(value="true", label="Nouvelle valeur")
                ov_who = gr.Textbox(value="Dispatch Lyon", label="Par")
                ov_why = gr.Textbox(value="Contrat confirmé ce matin", label="Raison")
            ov_btn = gr.Button("Enregistrer Correction Mémoire Vivante")
            ov_out = gr.Code(label="Override Firestore", language="json")
            ov_btn.click(apply_override, [ov_cid, ov_fld, ov_val, ov_who, ov_why], ov_out)

            with gr.Row():
                aud_btn = gr.Button("Actualiser Journal d'Audit Firestore")
                rst_btn = gr.Button("Réinitialiser Démo", variant="stop")
            aud_out = gr.Code(label="Journal d'Audit", language="json")
            rst_out = gr.Textbox(label="Statut")
            aud_btn.click(load_audits, outputs=aud_out)
            rst_btn.click(do_reset, outputs=rst_out)

    return demo
