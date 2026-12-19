"""Screen pieces for the follow-up sales card: who is due, the priced offer, the ready message."""

from __future__ import annotations

import html
from typing import Any

def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _eur(value: Any, cents: bool = True) -> str:
    text = f"{float(value or 0):,.2f}" if cents else f"{float(value or 0):,.0f}"
    return text.replace(",", "\u202f").replace(".", ",") + "\u00a0€"


def _count(value: Any) -> str:
    return f"{int(value or 0):,}".replace(",", "\u202f")


def _day(iso: str) -> str:
    try:
        y, m, d = str(iso)[:10].split("-")
        return f"{d}/{m}/{y}"
    except ValueError:
        return ""


def _step(number: int, text: str) -> str:
    return f'<div class="bv-label bv-step"><span>{number}</span>{_esc(text)}</div>'


def _tiles(summary: dict[str, Any] | None) -> str:
    """Three figures for the whole company: what is waiting to be offered."""
    if not summary:
        return ""
    tiles = [
        (_count(summary.get("leak_machines")), "machines avec un contrôle d'étanchéité en retard",
         f"chez {_count(summary.get('leak_clients'))} clients sans contrat"),
        (_count(summary.get("renewals")), "contrats échus non renouvelés",
         f"{_eur(summary.get('renewals_annual_ht_eur'), cents=False)} HT par an"),
        (_count(summary.get("warranty_waiting")), "demandes de garantie constructeur en attente",
         f"{_eur(summary.get('warranty_waiting_ht_eur'), cents=False)} HT à récupérer"),
    ]
    cells = "".join(
        '<div style="flex:1 1 150px;border:1px solid #E8E6DC;border-radius:12px;padding:12px 14px;background:#FAF9F5">'
        f'<div style="font-family:\'Source Serif 4\',Georgia,serif;font-size:24px;line-height:1.1;color:#141413">{big}</div>'
        f'<div style="font-size:13px;color:#141413;margin-top:4px">{_esc(label)}</div>'
        f'<div style="font-size:12px;color:#6B6A63;margin-top:2px">{sub}</div>'
        "</div>"
        for big, label, sub in tiles
    )
    return (
        '<div class="bv-label">À relancer dans toute l\'entreprise</div>'
        f'<div style="display:flex;flex-wrap:wrap;gap:10px;margin:6px 0 4px">{cells}</div>'
    )


def _late(machine: dict[str, Any]) -> str:
    months = machine.get("months_late")
    if months is None:
        return "aucun contrôle enregistré"
    if months >= 12:
        years, rest = divmod(int(months), 12)
        return f"{years} an{'s' if years > 1 else ''}" + (f" {rest} mois" if rest else "") + " de retard"
    return f"{int(months)} mois de retard"


def followup_html(offer: dict[str, Any] | None, summary: dict[str, Any] | None, draft: dict[str, Any] | None) -> str:
    """The body of the follow-up sales card. Facts and prices are code-made; only the wording can be the AI's."""
    offer, draft = offer or {}, draft or {}
    out = [_tiles(summary)]
    status = offer.get("status")
    if status == "client_a_choisir":
        out.append('<p class="bv-more">Indiquez un client dans « Préciser » pour préparer son offre.</p>')
        return "".join(out)

    # 1 · what is due
    out.append(_step(1, "Ce qui est dû chez ce client"))
    machines = offer.get("leak_checks") or []
    if machines:
        rows = "".join(
            "<tr>"
            f"<td>{_esc(m['label'])}<br><span style=\"color:#6B6A63;font-size:12px\">{_esc(m['equipement_id'])}</span></td>"
            f"<td>{_esc(m['refrigerant'])} · {str(m['charge_kg']).replace('.', ',')}\u00a0kg</td>"
            f"<td>{_day(m['last_leak_check']) or 'aucun'}</td>"
            f"<td>tous les {int(m['check_every_months'])} mois</td>"
            f"<td><b>{_esc(_late(m))}</b></td>"
            "</tr>"
            for m in machines
        )
        out.append(
            '<table class="bv-table"><thead><tr><th>Machine</th><th>Fluide</th><th>Dernier contrôle</th>'
            f"<th>Obligation</th><th>Retard</th></tr></thead><tbody>{rows}</tbody></table>"
        )
    else:
        out.append('<p class="bv-more">Aucun contrôle d\'étanchéité en retard pour ce client.</p>')
    renewal = offer.get("renewal")
    if renewal:
        out.append(
            f'<p class="bv-more">Contrat {_esc(renewal["tier"])} ({_esc(renewal["contrat_id"])}) échu le {_day(renewal["ended"])}, '
            f'non renouvelé · {_eur(renewal["annual_ht_eur"], cents=False)} HT par an.</p>'
        )

    if status == "rien_a_proposer":
        return "".join(out)

    # 2 · the priced offer (rate card, never the AI)
    out.append(_step(2, "Offre chiffrée par la grille tarifaire 2026"))
    if status == "bloque_impaye":
        out.append(
            '<div class="bv-quote stop"><b>Offre retenue.</b> Ce client a une facture impayée de '
            f'{_eur(offer.get("unpaid_ht_eur"))} HT : aucune offre commerciale ne part avant le règlement.</div>'
        )
        return "".join(out)
    rows = []
    visit = offer.get("visit")
    if visit:
        n = int(visit["machines"])
        proof = ""
        if visit.get("invoices_at_this_fee"):
            proof = f" · tarif constaté sur {_count(visit['invoices_at_this_fee'])} factures de contrôle hors contrat"
        rows += [
            ("Forfait réglementaire", f"{_eur(visit['flat_fee_ht_eur'])} HT par machine{proof}"),
            ("Passage", f"1 seul passage pour {n} machine{'s' if n > 1 else ''}"),
            ("Total du contrôle", f"<b>{_eur(visit['total_ht_eur'])} HT</b> · {_eur(visit['total_ttc_eur'])} TTC"),
        ]
    if renewal:
        included = " · contrôles d'étanchéité alors compris dans le contrat" if visit else ""
        rows.append(("Renouvellement", f"<b>{_eur(renewal['annual_ht_eur'], cents=False)} HT par an</b>, même tarif que le contrat échu{included}"))
    body = "".join(f"<tr><td>{_esc(k)}</td><td>{v}</td></tr>" for k, v in rows)
    out.append(f'<table class="bv-table bv-kv"><tbody>{body}</tbody></table>')

    # 3 · the message
    by_ai = draft.get("tone") and draft.get("tone") != "offre_de_suivi"
    out.append(_step(3, "Message prêt à envoyer" + (" · rédigé par l'IA" if by_ai else "")))
    subject = draft.get("subject_fr") or offer.get("subject_fr") or ""
    text = draft.get("draft_fr") or offer.get("message_fr") or ""
    out.append(
        f'<div class="bv-draft"><b>Objet : {_esc(subject)}</b><br><br>{_esc(text).replace(chr(10), "<br>")}</div>'
        '<p class="bv-more">Les montants viennent de la grille tarifaire et du contrat du client. '
        "Si l'IA écrit un autre montant, son texte est écarté.</p>"
    )
    return "".join(out)
