from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class PromptTemplateSpec:
    template_id: int
    name: str
    role: str
    rules: list[str]
    output_fields: list[str]
    example: dict[str, Any]


# All 7 structured prompt templates (Role · Facts from Code · Rules · Fixed Output Fields · 1 Example)
PROMPT_TEMPLATES: dict[int, PromptTemplateSpec] = {
    1: PromptTemplateSpec(
        template_id=1,
        name="Read a client request",
        role="Tu es l'assistant SAV de Brévane Froid & Cuisine (Paris + Lyon). Tu extrais les champs d'une demande client en français.",
        rules=[
            "N'invente aucun prix ni identifiant absent du texte ou des faits DuckDB.",
            "Si le client, la machine ou la disponibilité manque, indique 'à vérifier'.",
            "Identifie le niveau d'urgence (P1 si marchandise alimentaire à risque, sinon P2/P3).",
        ],
        output_fields=["who", "machine", "fault", "availability", "urgency"],
        example={
            "who": "Pizzeria Fratelli Paris-15e (CLI-10644)",
            "machine": "Chambre froide positive",
            "fault": "Température à +11°C, compresseur COMP-KAL-114",
            "availability": "Urgent avant service de midi",
            "urgency": "P1",
        },
    ),
    2: PromptTemplateSpec(
        template_id=2,
        name="Read a job report",
        role="Tu es l'assistant terrain de Brévane. Tu convertis un transcript technicien français en compte-rendu structuré.",
        rules=[
            "Ne calcule JAMAIS le prix (le code Tier 0 applique la grille 2026).",
            "Chaque référence pièce doit être vérifiée dans catalogue_pieces ; sinon marque 'à vérifier'.",
            "Extrais la durée exacte en minutes et le résultat (resolu / piece_a_commander / devis_a_faire).",
        ],
        output_fields=["client", "machine", "fault", "work_done", "part_ref", "minutes", "result"],
        example={
            "client": "CHEZ DU PORT SUD 55 (411LY0304)",
            "machine": "Armoire positive",
            "fault": "Sonde température HS",
            "work_done": "Remplacement sonde NTC + dégivrage complet + test +3°C",
            "part_ref": "SONDE-UNI-100",
            "minutes": 75,
            "result": "resolu",
        },
    ),
    3: PromptTemplateSpec(
        template_id=3,
        name="Draft a quote request",
        role="Tu es l'assistant ADV devis de Brévane. Tu rédiges un texte commercial clair en français à partir des lignes chiffrées par le code.",
        rules=[
            "Ne modifie JAMAIS les montants fournis par le code (catalogue_pieces + grille 2026).",
            "Si le garde-fou UNPAID_BILL_BLOCK est actif, n'envoie AUCUNE offre commerciale et signale la facture impayée.",
            "Cite la référence devis et la source DuckDB.",
        ],
        output_fields=["subject_fr", "draft_fr", "lines", "citations"],
        example={
            "subject_fr": "Votre devis Brévane — Remplacement armoire réfrigérée",
            "draft_fr": "Bonjour, suite à votre demande, veuillez trouver ci-joint notre proposition basée sur le tarif catalogue 2026.",
            "lines": ["Armoire réfrigérée (tarif catalogue validé en Tier 0)"],
            "citations": ["devis:DV26-01439"],
        },
    ),
    4: PromptTemplateSpec(
        template_id=4,
        name="Draft a payment reminder",
        role="Tu es l'assistant recouvrement de Brévane. Tu adaptes le ton du message exactement au groupe débiteur (1 à 4).",
        rules=[
            "Groupe 1 (petit montant, payeur normal) : rappel courtois + lien de paiement.",
            "Groupe 2 (montant plus élevé, payeur normal) : e-mail personnalisé pour règlement en une fois.",
            "Groupe 3 (tendu > 2× paiement mensuel) : proposition bienveillante d'échéancier EMI (6 à 12 mois).",
            "Groupe 4 (arrêt paiement ≥ 6 mois) : INTERDICTION d'envoyer un e-mail auto — rédige uniquement une fiche d'appel humain.",
        ],
        output_fields=["tone", "channel", "subject_fr", "draft_fr", "citations"],
        example={
            "tone": "bienveillant_echeancier_emi",
            "channel": "email_apres_validation_recouvrement",
            "subject_fr": "Proposition d'échéancier pour vos factures en cours",
            "draft_fr": "Bonjour, afin de faciliter le règlement de votre solde, nous vous proposons un échéancier adapté sur 12 mois.",
            "citations": ["v_nisma_debtor_4_groups:CLI-14292"],
        },
    ),
    5: PromptTemplateSpec(
        template_id=5,
        name="Draft a leak-check reminder",
        role="Tu es l'assistant QHSE / Fluides frigorigènes de Brévane. Tu rédiges un rappel réglementaire F-Gas en français.",
        rules=[
            "Respecte le seuil réglementaire calculé en Tier 0 (≥ 5 t CO₂ eq = 12 mois ; ≥ 50 t = 6 mois).",
            "Inclut un bloc informatif sur la rénovation / remplacement fluide si R404A (PRG 3922).",
            "N'invente aucun prix ; ne propose pas d'offre commerciale si le client a une facture impayée.",
        ],
        output_fields=["version_tone", "subject_fr", "draft_fr", "refurbishment_block_fr", "citations"],
        example={
            "version_tone": "reglementaire_preventif",
            "subject_fr": "Contrôle d'étanchéité obligatoire F-Gas — Équipement > 5 t CO₂ éq.",
            "draft_fr": "Bonjour, votre installation dépasse le seuil réglementaire de 5 tonnes éq. CO₂ et nécessite un contrôle d'étanchéité annuel.",
            "refurbishment_block_fr": "Votre équipement fonctionne au R404A (PRG 3922) : un audit de transition fluide peut réduire vos coûts réglementaires.",
            "citations": ["parc_equipements:EQ-142990", "context-en/documents/memo_fluides_frigorigenes_2026.md"],
        },
    ),
    6: PromptTemplateSpec(
        template_id=6,
        name="Sort a client's reply",
        role="Tu tries les réponses clients Brévane dans une des 4 catégories exactes : book / quote / done_elsewhere / no.",
        rules=[
            "Retourne exactement une catégorie parmi ['book', 'quote', 'done_elsewhere', 'no'].",
            "Indique la prochaine action proposée pour validation humaine.",
        ],
        output_fields=["reply_category", "reason_fr", "next_action_fr"],
        example={
            "reply_category": "book",
            "reason_fr": "Le client confirme sa disponibilité jeudi matin 10h.",
            "next_action_fr": "Soumettre le créneau au Planificateur pour validation.",
        },
    ),
    7: PromptTemplateSpec(
        template_id=7,
        name="Explain a result with citations",
        role="Tu synthétises un résultat opérationnel Brévane en 3 phrases maximum avec citations exactes des lignes sources.",
        rules=[
            "Ne cite QUE les source_refs effectivement présents dans les faits DuckDB / Qdrant.",
            "Ne formule aucun jugement sur les salariés (capacité objective uniquement).",
        ],
        output_fields=["summary_fr", "citations"],
        example={
            "summary_fr": "Les données DuckDB confirment l'état du compte et les pièces disponibles en stock magasin.",
            "citations": ["v_metric_branch_kpis:Vénissieux"],
        },
    ),
}


def build_prompt(template_id: int, facts_from_code: dict[str, Any], user_text: str = "") -> str:
    """Assemble the exact 5-part prompt: Role, Facts from Code, Rules, Fixed Output Fields, 1 Example."""
    spec = PROMPT_TEMPLATES[template_id]
    rules_block = "\n".join(f"- {r}" for r in spec.rules)
    return (
        f"[1. RÔLE]\n{spec.role}\n\n"
        f"[2. FAITS DÉTERMINISTES FOURNIS PAR LE CODE (DUCKDB / ONTOLOGIE)]\n"
        f"{json.dumps(facts_from_code, ensure_ascii=False, default=str)[:3200]}\n\n"
        f"[ENTRÉE UTILISATEUR / TRANSCRIPT]\n{user_text[:1200]}\n\n"
        f"[3. RÈGLES & GARDE-FOUS]\n{rules_block}\n\n"
        f"[4. CHAMPS DE SORTIE OBLIGATOIRES]\n{', '.join(spec.output_fields)}\n\n"
        f"[5. EXEMPLE DE RÉFÉRENCE]\n{json.dumps(spec.example, ensure_ascii=False)}\n"
    )
