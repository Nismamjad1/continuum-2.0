"""Figures for the CEO screen: every number is computed by code from the company data.

One question -> one or two "insights". An insight is a plain sentence, a few key figures, a small
chart, and the definition of every figure used (what it means and how it is calculated).
No AI is involved here: the AI may only add a short reading on top, never a number.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

AS_OF = "2026-12-01"  # the date the company data stops at (same reference as the ontology views)
AS_OF_FR = "1er décembre 2026"
DATA_FROM_FR = "décembre 2024"
YEARS = (2024, 2025, 2026)

BRANCH_WORDS = {
    "Gennevilliers": ("paris", "gennevilliers", "idf", "ile-de-france", "ile de france"),
    "Vénissieux": ("lyon", "venissieux", "rhone"),
}
BRANCH_LABEL = {"Gennevilliers": "Paris (Gennevilliers)", "Vénissieux": "Lyon (Vénissieux)"}

DEBTOR_LABELS = {
    "GROUP_1_SMALL_AUTO_REMIND": "Groupe 1 · petit montant, rappel simple",
    "GROUP_2_BIGGER_PERSONAL_CALL": "Groupe 2 · montant plus élevé, message personnel",
    "GROUP_3_STRETCHED_EMI": "Groupe 3 · en difficulté, échéancier",
    "GROUP_4_STOPPED_HUMAN_CALL": "Groupe 4 · ne paie plus, appel par une personne",
}
QUOTE_STATUS = {
    "sans_reponse": "Envoyé, sans réponse",
    "accepte": "Accepté",
    "refuse": "Refusé",
    "en_attente": "En attente",
    "a_envoyer": "Prêt, pas envoyé",
}
OP_TYPES = {
    "depannage": "Dépannage",
    "revisite": "Revisite",
    "installation": "Installation",
    "controle_etancheite": "Contrôle d'étanchéité",
    "preventive": "Entretien préventif",
    "visite_devis": "Visite pour devis",
}


# ── small helpers ────────────────────────────────────────────────────────────
def plain(text: str) -> str:
    """Lower case, no accents, single spaces, padded: ' quelles factures impayees en 2025 '."""
    stripped = "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c))
    return " " + re.sub(r"[^a-z0-9&'-]+", " ", stripped.lower()).strip() + " "


def fr_int(value: Any) -> str:
    return f"{round(float(value or 0)):,}".replace(",", "\u202f")


def fr_eur(value: Any) -> str:
    return fr_int(value) + "\u00a0€"


def fr_keur(value_k: Any) -> str:
    """Accounts are kept in thousands of euros."""
    number = float(value_k or 0)
    sign = "−" if number < 0 else ""
    return f"{sign}{fr_int(abs(number))}\u00a0k€"


def fr_pct(value: Any, digits: int = 1) -> str:
    return f"{float(value or 0):.{digits}f}".replace(".", ",") + "\u00a0%"


def _share(part: float, whole: float) -> float:
    return 100.0 * part / whole if whole else 0.0


def detect_year(question: str) -> int | None:
    text = plain(question)
    found = re.search(r"\b(20\d{2})\b", text)
    if found:
        return int(found.group(1))
    if any(k in text for k in (" this year", " cette annee", " current year", " annee en cours")):
        return 2026
    if any(k in text for k in (" last year", " l'an dernier", " annee derniere", " l'annee passee")):
        return 2025
    return None


def detect_branch(question: str) -> str | None:
    text = plain(question)
    hits = [b for b, words in BRANCH_WORDS.items() if any(f" {w} " in text or f" {w}" in text for w in words)]
    return hits[0] if len(hits) == 1 else None


def _where_branch(branch: str | None, column: str = "branch") -> tuple[str, list[Any]]:
    return (f" AND {column} = ?", [branch]) if branch else ("", [])


def _scope(year: int | None, branch: str | None) -> str:
    bits = []
    if branch:
        bits.append(BRANCH_LABEL.get(branch, branch))
    if year:
        bits.append(str(year))
    return (" · " + " · ".join(bits)) if bits else ""


def _no_data_year(year: int | None) -> str:
    if year and year not in YEARS:
        return f"Je n'ai aucune donnée pour {year} : les données de l'entreprise vont de {DATA_FROM_FR} au {AS_OF_FR}. "
    return ""


def _insight(topic: str, title: str, answer: str, **extra: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "topic": topic,
        "title": title,
        "answer": answer,
        "tiles": [],
        "chart": None,
        "definitions": [],
        "sources": [],
        "as_of": AS_OF_FR,
    }
    base.update(extra)
    return base


DEF_HT = {
    "term": "HT et TTC",
    "meaning": "HT : sans la TVA, c'est ce qui revient à l'entreprise. TTC : avec la TVA, c'est ce que le client paie.",
    "formula": "TTC = HT + TVA",
}


# ── the company accounts (read from the CFO's document, never typed in the code) ──
def read_accounts(orm: Any) -> dict[str, dict[int, float]]:
    """{'revenue': {2024: 12210, ...}, 'ebitda': {...}, ...} in thousands of euros."""
    names = {
        "revenue": "revenue",
        "ebitda": "ebitda",
        "net income": "net_income",
        "personnel expenses": "personnel",
        "trade receivables": "receivables",
        "cash": "cash",
        "authorized overdraft": "overdraft",
        "remaining balance on lyon acquisition loan": "loan",
    }
    roots = [Path(orm.db_path).parent.parent] if orm is not None else []
    roots += [p / "data" for p in Path(__file__).resolve().parents]
    for root in roots:
        doc = root / "raw" / "context-en" / "documents" / "comptes_simplifies_2024-2026.md"
        if not doc.exists():
            continue
        out: dict[str, dict[int, float]] = {}
        for line in doc.read_text(encoding="utf-8").splitlines():
            cells = [c.strip().strip("*").strip() for c in line.strip().strip("|").split("|")]
            if len(cells) != 4:
                continue
            key = next((v for k, v in names.items() if cells[0].lower().startswith(k)), None)
            if key is None:
                continue
            values = []
            for cell in cells[1:]:
                number = re.match(r"[−-]?\d[\d,]*", cell.replace("\u2212", "-"))
                values.append(float(number.group(0).replace(",", "")) if number else None)
            if all(v is not None for v in values):
                out[key] = dict(zip(YEARS, values, strict=True))
        if out:
            return out
    return {}


ACCOUNTS_SOURCE = "documents/comptes_simplifies_2024-2026.md (DAF, novembre 2026)"


# ── topics ───────────────────────────────────────────────────────────────────
def unpaid_invoices(orm: Any, year: int | None = None, branch: str | None = None) -> dict[str, Any]:
    clause, params = _where_branch(branch)
    rows = orm._query_dicts(
        f"""
        SELECT YEAR(invoice_date) AS y,
               COUNT(*) FILTER (WHERE paid_date IS NULL) AS unpaid_n,
               COALESCE(SUM(amount_ht_eur) FILTER (WHERE paid_date IS NULL), 0) AS unpaid_ht,
               COALESCE(SUM(amount_ttc_eur) FILTER (WHERE paid_date IS NULL), 0) AS unpaid_ttc,
               COUNT(*) FILTER (WHERE paid_date IS NULL AND due_date < DATE '{AS_OF}') AS late_n,
               COALESCE(SUM(amount_ht_eur) FILTER (WHERE paid_date IS NULL AND due_date < DATE '{AS_OF}'), 0) AS late_ht
        FROM node_invoice WHERE invoice_date IS NOT NULL{clause}
        GROUP BY 1 ORDER BY 1
        """,
        params,
    )
    by_year = {int(r["y"]): r for r in rows}
    total_n = sum(int(r["unpaid_n"]) for r in rows)
    total_ht = sum(float(r["unpaid_ht"]) for r in rows)
    late_n = sum(int(r["late_n"]) for r in rows)
    late_ht = sum(float(r["late_ht"]) for r in rows)
    where = f" à {BRANCH_LABEL[branch]}" if branch else ""

    if year in by_year:
        r = by_year[year]
        n, ht, ttc = int(r["unpaid_n"]), float(r["unpaid_ht"]), float(r["unpaid_ttc"])
        if n == 0:
            answer = f"Toutes les factures émises en {year}{where} sont payées."
        else:
            late = (
                "Toutes ont dépassé leur date d'échéance."
                if int(r["late_n"]) == n
                else f"{fr_int(r['late_n'])} ont dépassé leur échéance ({fr_eur(r['late_ht'])} HT) ; les autres ne sont pas encore dues."
            )
            answer = (
                f"{fr_int(n)} factures émises en {year}{where} ne sont toujours pas payées : "
                f"{fr_eur(ht)} HT ({fr_eur(ttc)} TTC). {late}"
            )
        tiles = [
            {"label": f"Impayé sur les factures de {year}", "value": fr_eur(ht), "hint": "hors taxes"},
            {"label": "Factures concernées", "value": fr_int(n), "hint": f"émises en {year}"},
            {"label": "Part du total impayé", "value": fr_pct(_share(ht, total_ht), 0), "hint": f"sur {fr_eur(total_ht)} HT"},
        ]
    else:
        answer = _no_data_year(year) + (
            f"{fr_int(total_n)} factures{where} ne sont pas encore payées : {fr_eur(total_ht)} HT. "
            f"Parmi elles, {fr_int(late_n)} ont dépassé leur échéance : {fr_eur(late_ht)} HT à relancer."
        )
        tiles = [
            {"label": "Total impayé", "value": fr_eur(total_ht), "hint": "hors taxes"},
            {"label": "Dont en retard", "value": fr_eur(late_ht), "hint": f"{fr_int(late_n)} factures"},
            {"label": "Pas encore dû", "value": fr_eur(total_ht - late_ht), "hint": f"{fr_int(total_n - late_n)} factures"},
        ]
    return _insight(
        "impayes",
        "Factures impayées" + _scope(year if year in by_year else None, branch),
        answer,
        tiles=tiles,
        chart={
            "kind": "columns",
            "title": "Montant impayé, par année d'émission de la facture (€ HT)",
            "unit": "eur",
            "categories": [str(int(r["y"])) for r in rows],
            "series": [
                {"name": "En retard (échéance dépassée)", "values": [float(r["late_ht"]) for r in rows]},
                {"name": "Pas encore dû", "values": [float(r["unpaid_ht"]) - float(r["late_ht"]) for r in rows]},
            ],
            "highlight": str(year) if year in by_year else None,
            "note": "Les données commencent en décembre 2024 : la colonne 2024 ne couvre qu'un mois.",
        },
        definitions=[
            {
                "term": "Facture impayée",
                "meaning": f"Une facture émise qui n'a aucune date de paiement en comptabilité au {AS_OF_FR}.",
                "formula": "impayé = somme des factures sans date de paiement",
            },
            {
                "term": "En retard",
                "meaning": "Une facture impayée dont la date d'échéance est déjà passée. C'est celle qu'il faut relancer.",
                "formula": f"en retard = impayé et échéance avant le {AS_OF_FR}",
            },
            {
                "term": "Année",
                "meaning": "L'année où la facture a été émise, pas l'année où le travail a été fait.",
                "formula": "",
            },
            DEF_HT,
        ],
        sources=["node_invoice (factures Sage et EBP)", "v_metric_payment_chasing"],
        year=year,
        branch=branch,
    )


def recovery_plan(orm: Any, year: int | None = None, branch: str | None = None) -> dict[str, Any]:
    late = orm._query_dicts("SELECT COUNT(*) AS n, COALESCE(SUM(amount_ht_eur), 0) AS ht FROM v_metric_payment_chasing")[0]
    quotes = orm._query_dicts(
        "SELECT COUNT(*) AS n, COALESCE(SUM(amount_ht_eur), 0) AS ht FROM node_quote WHERE status = 'a_envoyer'"
    )[0]
    contracts = orm._query_dicts(
        "SELECT COUNT(*) AS n, COALESCE(SUM(annual_ht_eur), 0) AS ht FROM node_contract WHERE status = 'échu non renouvelé'"
    )[0]
    unbilled = orm._query_dicts("SELECT COUNT(*) AS n FROM v_metric_unbilled_operations")[0]
    paid = orm._query_dicts(
        "SELECT COALESCE(SUM(amount_ht_eur), 0) AS billed, "
        "COALESCE(SUM(amount_ht_eur) FILTER (WHERE paid_date IS NOT NULL), 0) AS paid "
        "FROM node_invoice WHERE YEAR(invoice_date) = 2026"
    )[0]
    rate = _share(float(paid["paid"]), float(paid["billed"]))
    answer = (
        f"Trois sommes sont à portée de main : {fr_eur(late['ht'])} HT de factures en retard à encaisser "
        f"({fr_int(late['n'])} factures), {fr_eur(quotes['ht'])} HT de devis prêts mais jamais envoyés "
        f"({fr_int(quotes['n'])} devis), et {fr_eur(contracts['ht'])} HT par an de contrats arrivés à échéance "
        f"sans renouvellement ({fr_int(contracts['n'])} contrats). "
        f"En plus, {fr_int(unbilled['n'])} interventions terminées n'ont aucune facture liée."
    )
    return _insight(
        "recuperation",
        "Revenus à récupérer",
        answer,
        tiles=[
            {"label": "Factures en retard", "value": fr_eur(late["ht"]), "hint": "à encaisser, HT"},
            {"label": "Devis pas envoyés", "value": fr_eur(quotes["ht"]), "hint": f"{fr_int(quotes['n'])} devis, HT"},
            {"label": "Encaissé sur 2026", "value": fr_pct(rate), "hint": "payé ÷ facturé"},
        ],
        chart={
            "kind": "bars",
            "title": "Ce qui peut être récupéré (€ HT)",
            "unit": "eur",
            "categories": ["Factures en retard", "Devis prêts, pas envoyés", "Contrats échus (par an)"],
            "series": [{"name": "Montant", "values": [float(late["ht"]), float(quotes["ht"]), float(contracts["ht"])]}],
            "highlight": None,
        },
        definitions=[
            {
                "term": "Factures en retard",
                "meaning": f"Factures impayées dont l'échéance est passée au {AS_OF_FR}. L'argent est dû, il reste à l'encaisser.",
                "formula": "somme HT des factures impayées échues",
            },
            {
                "term": "Devis prêts, pas envoyés",
                "meaning": "Devis rédigés qui attendent encore d'être envoyés au client. Ce n'est pas du chiffre d'affaires tant que le client n'a pas accepté.",
                "formula": "somme HT des devis au statut « à envoyer »",
            },
            {
                "term": "Contrats échus",
                "meaning": "Contrats d'entretien arrivés à leur date de fin et pas renouvelés. Le montant est ce qu'ils rapportaient chaque année.",
                "formula": "somme des montants annuels HT des contrats échus non renouvelés",
            },
            {
                "term": "Encaissé sur 2026",
                "meaning": "La part des factures de 2026 déjà payée par les clients.",
                "formula": "montant payé ÷ montant facturé × 100",
            },
        ],
        sources=["v_metric_payment_chasing", "node_quote", "node_contract", "v_metric_unbilled_operations"],
    )


def collection_rate(orm: Any, year: int | None = None, branch: str | None = None) -> dict[str, Any]:
    clause, params = _where_branch(branch)
    rows = orm._query_dicts(
        f"""
        SELECT YEAR(invoice_date) AS y, COALESCE(SUM(amount_ht_eur), 0) AS billed,
               COALESCE(SUM(amount_ht_eur) FILTER (WHERE paid_date IS NOT NULL), 0) AS paid
        FROM node_invoice WHERE invoice_date IS NOT NULL{clause} GROUP BY 1 ORDER BY 1
        """,
        params,
    )
    dso = orm._query_dicts("SELECT branch, avg_dso_days FROM v_metric_branch_kpis ORDER BY branch")
    rates = {int(r["y"]): _share(float(r["paid"]), float(r["billed"])) for r in rows}
    focus = year if year in rates else 2026
    row = next(r for r in rows if int(r["y"]) == focus)
    answer = _no_data_year(year) + (
        f"Sur les factures émises en {focus}, {fr_pct(rates[focus])} du montant est déjà payé : "
        f"{fr_eur(row['paid'])} HT encaissés sur {fr_eur(row['billed'])} HT facturés. "
        "Un client paie en moyenne "
        + " et ".join(f"{float(d['avg_dso_days']):.1f}".replace(".", ",") + f" jours après la facture à {BRANCH_LABEL.get(d['branch'], d['branch'])}" for d in dso)
        + "."
    )
    return _insight(
        "encaissement",
        "Taux d'encaissement" + _scope(year if year in rates else None, branch),
        answer,
        tiles=[
            {"label": f"Encaissé sur {focus}", "value": fr_pct(rates[focus]), "hint": "payé ÷ facturé"},
            {"label": "Reste à encaisser", "value": fr_eur(float(row["billed"]) - float(row["paid"])), "hint": f"factures de {focus}, HT"},
        ]
        + [
            {"label": f"Délai de paiement · {d['branch']}", "value": f"{float(d['avg_dso_days']):.1f}".replace(".", ",") + " j", "hint": "moyenne"}
            for d in dso[:1]
        ],
        chart={
            "kind": "columns",
            "title": "Part des factures déjà payée, par année d'émission (%)",
            "unit": "pct",
            "categories": [str(y) for y in rates],
            "series": [{"name": "Encaissé", "values": [round(v, 1) for v in rates.values()]}],
            "highlight": str(focus) if year in rates else None,
            "note": "2024 ne couvre que décembre. 2026 est plus bas parce que les factures récentes ne sont pas encore dues.",
        },
        definitions=[
            {
                "term": "Taux d'encaissement",
                "meaning": "Sur 100 € facturés, combien sont déjà arrivés sur le compte de l'entreprise.",
                "formula": "montant payé ÷ montant facturé × 100",
            },
            {
                "term": "Délai de paiement",
                "meaning": "Le nombre de jours, en moyenne, entre la date d'une facture et son paiement. Plus il est long, plus l'entreprise avance de l'argent.",
                "formula": "moyenne (date de paiement − date de facture), factures payées",
            },
        ],
        sources=["node_invoice", "v_metric_branch_kpis"],
        year=year,
        branch=branch,
    )


def accounts(orm: Any, year: int | None = None, branch: str | None = None) -> dict[str, Any]:
    acc = read_accounts(orm)
    if not {"net_income", "ebitda"} <= set(acc):
        return _insight("comptes", "Comptes de l'entreprise", "Le document des comptes simplifiés n'est pas disponible sur ce serveur.")
    focus = year if year in YEARS else 2026
    net, ebitda = acc["net_income"][focus], acc["ebitda"][focus]
    monthly = abs(net) / 12.0
    kind = "prévision" if focus == 2026 else "réalisé"
    answer = _no_data_year(year) + (
        f"En {focus} ({kind}), le résultat net est de {fr_keur(net)} et l'EBITDA de {fr_keur(ebitda)}. "
        f"Cela représente environ {fr_keur(monthly)} perdus chaque mois. "
    )
    if "cash" in acc and "overdraft" in acc:
        answer += (
            f"Au 30 novembre 2026, la trésorerie est de {fr_keur(acc['cash'][2026])} "
            f"et le découvert autorisé est de {fr_keur(acc['overdraft'][2026])}."
        )
    return _insight(
        "comptes",
        f"Résultat et trésorerie · {focus}",
        answer,
        tiles=[
            {"label": f"Résultat net {focus}", "value": fr_keur(net), "hint": kind},
            {"label": "Perte par mois", "value": fr_keur(monthly), "hint": "résultat net ÷ 12"},
            {"label": "Trésorerie", "value": fr_keur(acc.get("cash", {}).get(2026, 0)), "hint": "au 30/11/2026"},
        ],
        chart={
            "kind": "columns",
            "title": "Résultat net par année (milliers d'euros)",
            "unit": "keur",
            "categories": [str(y) for y in YEARS],
            "series": [{"name": "Résultat net", "values": [acc["net_income"][y] for y in YEARS]}],
            "highlight": str(focus) if year in YEARS else None,
            "note": "2026 est une prévision faite sur 11 mois réels.",
        },
        definitions=[
            {
                "term": "EBITDA",
                "meaning": "Ce que l'activité rapporte avant de compter l'usure du matériel et les intérêts des emprunts. S'il est négatif, l'activité elle-même coûte plus qu'elle ne rapporte.",
                "formula": "chiffre d'affaires − achats − salaires − autres charges − impôts et taxes",
            },
            {
                "term": "Résultat net",
                "meaning": "Ce qui reste à la fin de l'année, tout compté. Négatif : l'entreprise a perdu de l'argent.",
                "formula": "EBITDA − amortissements − frais financiers + éléments exceptionnels",
            },
            {
                "term": "Perte par mois",
                "meaning": "La perte de l'année ramenée à un mois, pour savoir à quelle vitesse l'argent part (le « burn rate »).",
                "formula": "résultat net de l'année ÷ 12",
            },
            {
                "term": "Trésorerie",
                "meaning": "L'argent réellement disponible sur les comptes de l'entreprise à une date donnée.",
                "formula": "",
            },
        ],
        sources=[ACCOUNTS_SOURCE],
        year=year,
    )


def revenue(orm: Any, year: int | None = None, branch: str | None = None) -> dict[str, Any]:
    acc = read_accounts(orm)
    billed = {
        int(r["y"]): float(r["ht"])
        for r in orm._query_dicts(
            "SELECT YEAR(invoice_date) AS y, SUM(amount_ht_eur) AS ht FROM node_invoice WHERE invoice_date IS NOT NULL GROUP BY 1"
        )
    }
    if "revenue" not in acc:
        return _insight("ca", "Chiffre d'affaires", f"Facturé en 2026 d'après les factures : {fr_eur(billed.get(2026, 0))} HT.")
    rev = acc["revenue"]
    focus = year if year in YEARS else 2026
    growth = _share(rev[2026] - rev[2025], rev[2025])
    kind = " (prévision)" if focus == 2026 else ""
    answer = _no_data_year(year) + (
        f"Le chiffre d'affaires {focus}{kind} est de {fr_keur(rev[focus])}. "
        f"Il progresse de {fr_pct(growth)} entre 2025 et 2026, mais la marge ne suit pas : "
        f"l'EBITDA passe de {fr_keur(acc['ebitda'][2024])} en 2024 à {fr_keur(acc['ebitda'][2026])} en 2026."
    )
    return _insight(
        "ca",
        f"Chiffre d'affaires · {focus}",
        answer,
        tiles=[
            {"label": f"Chiffre d'affaires {focus}", "value": fr_keur(rev[focus]), "hint": "comptes de l'entreprise"},
            {"label": "Évolution 2025 → 2026", "value": "+" + fr_pct(growth), "hint": "prévision 2026"},
            {"label": "Facturé en 2026", "value": fr_eur(billed.get(2026, 0)), "hint": f"factures émises, HT, au {AS_OF_FR}"},
        ],
        chart={
            "kind": "columns",
            "title": "Chiffre d'affaires par année (milliers d'euros)",
            "unit": "keur",
            "categories": [str(y) for y in YEARS],
            "series": [{"name": "Chiffre d'affaires", "values": [rev[y] for y in YEARS]}],
            "highlight": str(focus) if year in YEARS else None,
            "note": "2026 est une prévision faite sur 11 mois réels.",
        },
        definitions=[
            {
                "term": "Chiffre d'affaires",
                "meaning": "Tout ce que l'entreprise a vendu sur l'année, hors taxes : interventions, contrats, installations, matériel.",
                "formula": "somme des ventes HT de l'année",
            },
            {
                "term": "Évolution",
                "meaning": "De combien le chiffre d'affaires a changé d'une année à l'autre.",
                "formula": "(année 2 − année 1) ÷ année 1 × 100",
            },
            {
                "term": "Facturé",
                "meaning": "Le total des factures émises dans les logiciels de comptabilité. Il peut différer un peu du chiffre d'affaires des comptes.",
                "formula": "somme HT des factures émises dans l'année",
            },
        ],
        sources=[ACCOUNTS_SOURCE, "node_invoice"],
        year=year,
    )


def unbilled_jobs(orm: Any, year: int | None = None, branch: str | None = None) -> dict[str, Any]:
    clause, params = _where_branch(branch)
    rows = orm._query_dicts(
        f"SELECT YEAR(CAST(request_date AS DATE)) AS y, COUNT(*) AS n FROM v_metric_unbilled_operations "
        f"WHERE request_date IS NOT NULL{clause} GROUP BY 1 ORDER BY 1",
        params,
    )
    kinds = orm._query_dicts(
        f"SELECT op_type, COUNT(*) AS n FROM v_metric_unbilled_operations WHERE 1=1{clause} GROUP BY 1 ORDER BY 2 DESC", params
    )
    old = orm._query_dicts(
        f"SELECT COUNT(*) AS n FROM v_metric_unbilled_operations "
        f"WHERE CAST(request_date AS DATE) < DATE '{AS_OF}' - INTERVAL 42 DAY{clause}",
        params,
    )[0]
    by_year = {int(r["y"]): int(r["n"]) for r in rows}
    total = sum(by_year.values())
    where = f" à {BRANCH_LABEL[branch]}" if branch else ""
    detail = ", ".join(f"{fr_int(k['n'])} {OP_TYPES.get(k['op_type'], k['op_type']).lower()}s" for k in kinds)
    if year in by_year:
        answer = f"{fr_int(by_year[year])} interventions terminées en {year}{where} n'ont aucune facture liée, sur {fr_int(total)} au total."
    else:
        answer = _no_data_year(year) + (
            f"{fr_int(total)} interventions terminées hors contrat{where} n'ont aucune facture liée ({detail}). "
            f"{fr_int(old['n'])} ont plus de 6 semaines : passé ce délai, la facture demande une validation."
        )
    return _insight(
        "non_facture",
        "Interventions terminées, jamais facturées" + _scope(year if year in by_year else None, branch),
        answer,
        tiles=[
            {"label": "Sans facture", "value": fr_int(by_year.get(year, total) if year in by_year else total), "hint": "interventions terminées"},
            {"label": "Plus de 6 semaines", "value": fr_int(old["n"]), "hint": "validation requise"},
            {"label": "Dont dépannages", "value": fr_int(next((k["n"] for k in kinds if k["op_type"] == "depannage"), 0)), "hint": "le reste : revisites, installations"},
        ],
        chart={
            "kind": "columns",
            "title": "Interventions terminées sans facture, par année (nombre)",
            "unit": "count",
            "categories": [str(y) for y in by_year],
            "series": [{"name": "Sans facture", "values": list(by_year.values())}],
            "highlight": str(year) if year in by_year else None,
            "note": "2024 ne couvre que décembre.",
        },
        definitions=[
            {
                "term": "Intervention sans facture",
                "meaning": "Un dépannage, une revisite ou une installation terminé, hors contrat d'entretien, pour lequel aucune facture n'existe en comptabilité.",
                "formula": "interventions terminées hors contrat − celles qui ont une facture",
            },
            {
                "term": "Plus de 6 semaines",
                "meaning": "Interventions demandées plus de 42 jours avant la date des données. La règle de l'entreprise demande une validation avant de les facturer.",
                "formula": f"date de demande avant le {AS_OF_FR} − 42 jours",
            },
            {
                "term": "Pourquoi pas de montant",
                "meaning": "Le prix dépend de la durée et des pièces de chaque intervention : il est calculé fiche par fiche par la grille tarifaire, pas estimé en bloc.",
                "formula": "",
            },
        ],
        sources=["v_metric_unbilled_operations", "node_operation", "node_invoice"],
        year=year,
        branch=branch,
    )


def quotes(orm: Any, year: int | None = None, branch: str | None = None) -> dict[str, Any]:
    clause, params = _where_branch(branch)
    year_clause = " AND YEAR(date_demande) = ?" if year in YEARS else ""
    year_params = [year] if year in YEARS else []
    rows = orm._query_dicts(
        f"SELECT status, COUNT(*) AS n, COALESCE(SUM(amount_ht_eur), 0) AS ht FROM node_quote "
        f"WHERE 1=1{clause}{year_clause} GROUP BY 1 ORDER BY 2 DESC",
        params + year_params,
    )
    lag = orm._query_dicts(
        f"SELECT ROUND(AVG(days_to_send), 1) AS d FROM node_quote WHERE days_to_send IS NOT NULL{clause}{year_clause}",
        params + year_params,
    )[0]
    by = {r["status"]: r for r in rows}
    total = sum(int(r["n"]) for r in rows)
    won = int(by.get("accepte", {}).get("n", 0))
    unsent = by.get("a_envoyer", {"n": 0, "ht": 0.0})
    silent = by.get("sans_reponse", {"n": 0, "ht": 0.0})
    when = f" demandés en {year}" if year in YEARS else ""
    answer = _no_data_year(year) + (
        f"Sur {fr_int(total)} devis{when}, {fr_int(won)} ont été acceptés, soit {fr_pct(_share(won, total), 0)}. "
        f"{fr_int(silent['n'])} sont restés sans réponse du client. "
        f"{fr_int(unsent['n'])} devis sont prêts mais pas encore envoyés : {fr_eur(unsent['ht'])} HT."
    )
    return _insight(
        "devis",
        "Devis" + _scope(year if year in YEARS else None, branch),
        answer,
        tiles=[
            {"label": "Taux d'acceptation", "value": fr_pct(_share(won, total), 0), "hint": "acceptés ÷ tous les devis"},
            {"label": "Prêts, pas envoyés", "value": fr_eur(unsent["ht"]), "hint": f"{fr_int(unsent['n'])} devis, HT"},
            {"label": "Délai d'envoi", "value": f"{float(lag['d'] or 0):.1f}".replace(".", ",") + " j", "hint": "moyenne, de la demande à l'envoi"},
        ],
        chart={
            "kind": "bars",
            "title": "Devis par situation (nombre)",
            "unit": "count",
            "categories": [QUOTE_STATUS.get(r["status"], r["status"]) for r in rows],
            "series": [{"name": "Devis", "values": [int(r["n"]) for r in rows]}],
            "highlight": QUOTE_STATUS["a_envoyer"] if int(unsent["n"]) else None,
        },
        definitions=[
            {
                "term": "Taux d'acceptation",
                "meaning": "Sur 100 devis, combien le client a signés.",
                "formula": "devis acceptés ÷ tous les devis × 100",
            },
            {
                "term": "Sans réponse",
                "meaning": "Le devis est parti, le client n'a dit ni oui ni non. Une relance peut encore le faire signer.",
                "formula": "",
            },
            {
                "term": "Délai d'envoi",
                "meaning": "Le nombre de jours entre la demande du client et l'envoi du devis. Plus c'est long, moins le client signe.",
                "formula": "moyenne (date d'envoi − date de demande)",
            },
        ],
        sources=["node_quote (devis Sellsy et Excel Lyon)"],
        year=year,
        branch=branch,
    )


def contracts(orm: Any, year: int | None = None, branch: str | None = None) -> dict[str, Any]:
    clause, params = _where_branch(branch)
    rows = orm._query_dicts(
        f"SELECT status, COUNT(*) AS n, COALESCE(SUM(annual_ht_eur), 0) AS ht FROM node_contract WHERE 1=1{clause} GROUP BY 1",
        params,
    )
    by = {r["status"]: r for r in rows}
    active = by.get("actif", {"n": 0, "ht": 0.0})
    lapsed = by.get("échu non renouvelé", {"n": 0, "ht": 0.0})
    ended = by.get("résilié", {"n": 0, "ht": 0.0})
    total = sum(int(r["n"]) for r in rows)
    answer = (
        f"{fr_int(active['n'])} contrats d'entretien sont actifs et rapportent {fr_eur(active['ht'])} HT par an. "
        f"{fr_int(lapsed['n'])} contrats sont arrivés à échéance sans être renouvelés : {fr_eur(lapsed['ht'])} HT par an "
        f"qui ne rentrent plus. {fr_int(ended['n'])} ont été résiliés par le client."
    )
    order = [("actif", "Actifs"), ("échu non renouvelé", "Échus, pas renouvelés"), ("résilié", "Résiliés")]
    return _insight(
        "contrats",
        "Contrats d'entretien" + _scope(None, branch),
        answer,
        tiles=[
            {"label": "Contrats actifs", "value": fr_eur(active["ht"]), "hint": f"{fr_int(active['n'])} contrats, par an"},
            {"label": "Échus, pas renouvelés", "value": fr_eur(lapsed["ht"]), "hint": f"{fr_int(lapsed['n'])} contrats, par an"},
            {"label": "Part non renouvelée", "value": fr_pct(_share(int(lapsed["n"]), total), 0), "hint": "contrats échus ÷ tous les contrats"},
        ],
        chart={
            "kind": "bars",
            "title": "Valeur annuelle des contrats, par situation (€ HT par an)",
            "unit": "eur",
            "categories": [label for _key, label in order],
            "series": [{"name": "Valeur annuelle", "values": [float(by.get(key, {"ht": 0.0})["ht"]) for key, _l in order]}],
            "highlight": "Échus, pas renouvelés",
        },
        definitions=[
            {
                "term": "Valeur annuelle",
                "meaning": "Ce qu'un contrat d'entretien rapporte chaque année, hors taxes.",
                "formula": "somme des montants annuels HT des contrats",
            },
            {
                "term": "Échu, pas renouvelé",
                "meaning": "Le contrat est arrivé à sa date de fin et personne ne l'a reconduit. Le client n'a pas dit non : il suffit souvent de l'appeler.",
                "formula": "date de fin passée et aucun renouvellement",
            },
            {
                "term": "Résilié",
                "meaning": "Le client a mis fin au contrat lui-même.",
                "formula": "",
            },
        ],
        sources=["node_contract (contrats Sellsy et EBP)"],
        branch=branch,
    )


def leak_checks(orm: Any, year: int | None = None, branch: str | None = None) -> dict[str, Any]:
    rows = orm._query_dicts(
        f"SELECT branch, COUNT(*) AS tracked, COUNT(*) FILTER (WHERE next_check_date < DATE '{AS_OF}') AS overdue "
        "FROM v_leak_check_due GROUP BY 1 ORDER BY 3 DESC"
    )
    no_contract = orm._query_dicts("SELECT COUNT(*) AS n FROM v_nisma_fgas_leak_opportunities")[0]
    tracked = sum(int(r["tracked"]) for r in rows)
    overdue = sum(int(r["overdue"]) for r in rows)
    answer = (
        f"{fr_int(overdue)} machines sur {fr_int(tracked)} ont dépassé la date de leur contrôle d'étanchéité obligatoire. "
        f"{fr_int(no_contract['n'])} d'entre elles ne sont couvertes par aucun contrat : "
        "chaque contrôle est une intervention à proposer au client."
    )
    return _insight(
        "fgas",
        "Contrôles d'étanchéité obligatoires",
        answer,
        tiles=[
            {"label": "Contrôles en retard", "value": fr_int(overdue), "hint": f"sur {fr_int(tracked)} machines suivies"},
            {"label": "Part en retard", "value": fr_pct(_share(overdue, tracked), 0), "hint": "en retard ÷ machines suivies"},
            {"label": "Sans contrat", "value": fr_int(no_contract["n"]), "hint": "contrôles à proposer"},
        ],
        chart={
            "kind": "bars",
            "title": "Contrôles en retard, par agence (nombre de machines)",
            "unit": "count",
            "categories": [BRANCH_LABEL.get(r["branch"], r["branch"]) for r in rows],
            "series": [{"name": "En retard", "values": [int(r["overdue"]) for r in rows]}],
            "highlight": None,
        },
        definitions=[
            {
                "term": "Contrôle d'étanchéité",
                "meaning": "Une vérification obligatoire des machines qui contiennent du gaz réfrigérant, pour s'assurer qu'elles ne fuient pas.",
                "formula": "",
            },
            {
                "term": "En retard",
                "meaning": f"La date du prochain contrôle est passée au {AS_OF_FR}.",
                "formula": "prochain contrôle = dernier contrôle + intervalle légal (selon la quantité de gaz)",
            },
            {
                "term": "Machines suivies",
                "meaning": "Les machines assez chargées en gaz pour être soumises au contrôle.",
                "formula": "charge de gaz convertie en tonnes équivalent CO₂",
            },
        ],
        sources=["v_leak_check_due", "v_nisma_fgas_leak_opportunities", "documents/memo_fluides_frigorigenes_2026.md"],
    )


def debtor_groups(orm: Any, year: int | None = None, branch: str | None = None) -> dict[str, Any]:
    rows = orm._query_dicts(
        "SELECT debtor_group, COUNT(*) AS n, COALESCE(SUM(overdue_ttc_eur), 0) AS ttc "
        "FROM v_nisma_debtor_4_groups GROUP BY 1 ORDER BY 1"
    )
    total_n = sum(int(r["n"]) for r in rows)
    total = sum(float(r["ttc"]) for r in rows)
    biggest = max(rows, key=lambda r: float(r["ttc"]))
    last = next((r for r in rows if r["debtor_group"] == "GROUP_4_STOPPED_HUMAN_CALL"), {"n": 0, "ttc": 0.0})
    answer = (
        f"{fr_int(total_n)} clients ont des factures en retard, pour {fr_eur(total)} TTC. Ils sont rangés en 4 groupes "
        f"selon ce qu'ils doivent et ce qu'ils ont payé sur 12 mois. Le plus lourd : "
        f"{DEBTOR_LABELS.get(biggest['debtor_group'], biggest['debtor_group'])} ({fr_eur(biggest['ttc'])} TTC). "
        f"Les {fr_int(last['n'])} clients du groupe 4 ne sont jamais relancés automatiquement : une personne les appelle."
    )
    return _insight(
        "debiteurs",
        "Clients en retard de paiement",
        answer,
        tiles=[
            {"label": "Clients en retard", "value": fr_int(total_n), "hint": "au moins une facture échue"},
            {"label": "Montant dû", "value": fr_eur(total), "hint": "TTC"},
            {"label": "Groupe 4", "value": fr_int(last["n"]), "hint": "à appeler, pas de message automatique"},
        ],
        chart={
            "kind": "bars",
            "title": "Montant en retard par groupe de clients (€ TTC)",
            "unit": "eur",
            "categories": [DEBTOR_LABELS.get(r["debtor_group"], r["debtor_group"]) for r in rows],
            "series": [{"name": "Montant dû", "values": [float(r["ttc"]) for r in rows]}],
            "highlight": None,
        },
        definitions=[
            {
                "term": "Les 4 groupes",
                "meaning": "Chaque client en retard reçoit une relance adaptée : rappel simple, message personnel, échéancier, ou appel par une personne.",
                "formula": "groupe = montant dû comparé à ce que le client a payé par mois sur 12 mois",
            },
            {
                "term": "Montant dû",
                "meaning": "Le total des factures échues du client, taxes comprises : c'est la somme qu'on lui réclame.",
                "formula": "somme TTC des factures impayées échues",
            },
        ],
        sources=["v_nisma_debtor_4_groups"],
    )


def jobs(orm: Any, year: int | None = None, branch: str | None = None) -> dict[str, Any]:
    clause, params = _where_branch(branch)
    rows = orm._query_dicts(
        f"SELECT YEAR(request_date) AS y, COUNT(*) AS n, COUNT(*) FILTER (WHERE op_type = 'revisite') AS rev "
        f"FROM node_operation WHERE request_date IS NOT NULL{clause} GROUP BY 1 ORDER BY 1",
        params,
    )
    status = {
        r["status"]: int(r["n"])
        for r in orm._query_dicts(f"SELECT status, COUNT(*) AS n FROM node_operation WHERE 1=1{clause} GROUP BY 1", params)
    }
    ready = orm._query_dicts("SELECT COUNT(*) AS n FROM v_nisma_waiting_jobs_in_stock")[0]
    by_year = {int(r["y"]): r for r in rows}
    focus = by_year.get(year) if year in by_year else None
    n = int(focus["n"]) if focus else sum(int(r["n"]) for r in rows)
    rev = int(focus["rev"]) if focus else sum(int(r["rev"]) for r in rows)
    when = f"en {year}" if focus else f"depuis {DATA_FROM_FR}"
    where = f" à {BRANCH_LABEL[branch]}" if branch else ""
    answer = _no_data_year(year) + (
        f"{fr_int(n)} interventions {when}{where}. {fr_int(rev)} sont des revisites, soit {fr_pct(_share(rev, n))} : "
        "le technicien a dû revenir, souvent parce qu'il n'avait pas la pièce. "
        f"Aujourd'hui, {fr_int(status.get('en_attente_piece', 0))} interventions attendent une pièce et "
        f"{fr_int(ready['n'])} interventions en attente ont déjà leur pièce en stock au magasin."
    )
    return _insight(
        "interventions",
        "Interventions" + _scope(year if focus else None, branch),
        answer,
        tiles=[
            {"label": "Interventions", "value": fr_int(n), "hint": when},
            {"label": "Taux de revisite", "value": fr_pct(_share(rev, n)), "hint": "revisites ÷ interventions"},
            {"label": "Prêtes à partir", "value": fr_int(ready["n"]), "hint": "en attente, pièce déjà en stock"},
        ],
        chart={
            "kind": "columns",
            "title": "Interventions par année (nombre)",
            "unit": "count",
            "categories": [str(int(r["y"])) for r in rows],
            "series": [
                {"name": "Première visite et autres", "values": [int(r["n"]) - int(r["rev"]) for r in rows]},
                {"name": "Revisites", "values": [int(r["rev"]) for r in rows]},
            ],
            "highlight": str(year) if focus else None,
            "note": "2024 ne couvre que décembre.",
        },
        definitions=[
            {
                "term": "Revisite",
                "meaning": "Un deuxième passage chez le même client pour la même panne. Elle coûte un trajet et du temps, et n'est pas facturée au client.",
                "formula": "",
            },
            {
                "term": "Taux de revisite",
                "meaning": "Sur 100 interventions, combien sont des retours.",
                "formula": "revisites ÷ toutes les interventions × 100",
            },
            {
                "term": "Prête à partir",
                "meaning": "Une intervention en attente dont la pièce est déjà au magasin : elle peut être planifiée tout de suite.",
                "formula": "interventions en attente de pièce dont la pièce est en stock",
            },
        ],
        sources=["node_operation", "v_nisma_waiting_jobs_in_stock"],
        year=year,
        branch=branch,
    )


def headcount(orm: Any, year: int | None = None, branch: str | None = None) -> dict[str, Any]:
    rows = orm._query_dicts(
        "SELECT department, COUNT(*) AS n FROM node_employee WHERE is_active GROUP BY 1 ORDER BY 2 DESC"
    )
    sites = {
        r["branch"]: int(r["n"])
        for r in orm._query_dicts("SELECT branch, COUNT(*) AS n FROM node_employee WHERE is_active GROUP BY 1")
    }
    total = sum(sites.values())
    technical = next((int(r["n"]) for r in rows if r["department"] == "Technique"), 0)
    top = rows[:7]
    other = sum(int(r["n"]) for r in rows[7:])
    categories = [r["department"] for r in top] + (["Autres services"] if other else [])
    values = [int(r["n"]) for r in top] + ([other] if other else [])
    answer = (
        f"{fr_int(total)} personnes travaillent dans l'entreprise : "
        + " et ".join(f"{fr_int(n)} à {BRANCH_LABEL.get(b, b)}" for b, n in sorted(sites.items(), key=lambda kv: -kv[1]))
        + f". Le service technique compte {fr_int(technical)} personnes, soit {fr_pct(_share(technical, total), 0)} de l'effectif. "
        "La procédure de sauvegarde interdit d'embaucher comme de licencier."
    )
    return _insight(
        "effectifs",
        "Effectifs",
        answer,
        tiles=[
            {"label": "Personnes en poste", "value": fr_int(total), "hint": "contrats actifs"},
            {"label": "Service technique", "value": fr_int(technical), "hint": fr_pct(_share(technical, total), 0) + " de l'effectif"},
            {"label": "Lyon", "value": fr_int(sites.get("Vénissieux", 0)), "hint": f"Paris : {fr_int(sites.get('Gennevilliers', 0))}"},
        ],
        chart={
            "kind": "bars",
            "title": "Personnes en poste, par service (nombre)",
            "unit": "count",
            "categories": categories,
            "series": [{"name": "Personnes", "values": values}],
            "highlight": None,
        },
        definitions=[
            {
                "term": "Personne en poste",
                "meaning": "Un salarié dont le contrat est actif à la date des données. Lecture seule : aucun jugement sur les personnes.",
                "formula": "salariés sans date de sortie",
            },
        ],
        sources=["node_employee (registre du personnel)", "documents/procedure_sauvegarde_2026-10.md"],
    )


def calls(orm: Any, year: int | None = None, branch: str | None = None) -> dict[str, Any]:
    rows = orm._query_dicts(
        "SELECT queue_name, COUNT(*) AS n, 100.0 * AVG(CASE WHEN answered THEN 1 ELSE 0 END) AS rate, "
        "AVG(wait_seconds) AS wait FROM node_interaction GROUP BY 1 ORDER BY 2 DESC"
    )
    total = sum(int(r["n"]) for r in rows)
    answered = sum(int(r["n"]) * float(r["rate"]) / 100.0 for r in rows)
    wait = sum(int(r["n"]) * float(r["wait"] or 0) for r in rows) / total if total else 0.0
    rate = _share(answered, total)
    answer = (
        f"Sur {fr_int(total)} appels reçus depuis {DATA_FROM_FR}, {fr_pct(rate)} ont été décrochés. "
        f"{fr_int(total - answered)} appels sont restés sans réponse. Un client attend en moyenne {fr_int(wait)} secondes."
    )
    return _insight(
        "appels",
        "Appels téléphoniques",
        answer,
        tiles=[
            {"label": "Appels décrochés", "value": fr_pct(rate), "hint": "décrochés ÷ reçus"},
            {"label": "Appels perdus", "value": fr_int(total - answered), "hint": f"sur {fr_int(total)} reçus"},
            {"label": "Attente moyenne", "value": f"{fr_int(wait)} s", "hint": "avant de parler à quelqu'un"},
        ],
        chart={
            "kind": "bars",
            "title": "Part des appels décrochés, par file d'appels (%)",
            "unit": "pct",
            "categories": [r["queue_name"] for r in rows],
            "series": [{"name": "Décrochés", "values": [round(float(r["rate"]), 1) for r in rows]}],
            "highlight": None,
        },
        definitions=[
            {
                "term": "Taux de décroché",
                "meaning": "Sur 100 appels de clients, combien ont eu quelqu'un au bout du fil.",
                "formula": "appels décrochés ÷ appels reçus × 100",
            },
            {
                "term": "Appel perdu",
                "meaning": "Le client a raccroché avant qu'on lui réponde. Une panne non prise, c'est souvent un client qui appelle un concurrent.",
                "formula": "appels reçus − appels décrochés",
            },
        ],
        sources=["node_interaction (journal d'appels Aircall)"],
    )


# ── routing: which topic does a question ask for? ────────────────────────────
Builder = Callable[[Any, "int | None", "str | None"], dict[str, Any]]

# (topic, builder, [(keyword without accents, weight)]). A phrase counts more than a single word.
TOPICS: list[tuple[str, Builder, list[tuple[str, int]]]] = [
    ("impayes", unpaid_invoices, [
        ("not recovered", 4), ("non recouvr", 4), ("pas recouvr", 4), ("not been recovered", 4), ("not collected", 4),
        ("uncollected", 4), ("impaye", 3), ("unpaid", 3), ("not paid", 3), ("non paye", 3), ("pas paye", 3),
        ("outstanding", 3), ("receivable", 3), ("creance", 3), ("a encaisser", 3), ("reste a payer", 3),
        ("overdue", 2), ("en retard", 2), ("late invoice", 3), ("owed", 2), ("factures en retard", 3),
        ("invoice", 1), ("facture", 1), ("recover", 1),
    ]),
    ("recuperation", recovery_plan, [
        ("recovery rate", 4), ("revenue recovery", 4), ("recovery of", 3), ("a recuperer", 4), ("recuperation", 3),
        ("recuperer", 3), ("recovery", 2), ("quick win", 3), ("gains rapides", 3), ("manque a gagner", 4),
        ("money left", 3), ("where is the money", 4), ("ou est l'argent", 4), ("1m", 2), ("million", 2),
    ]),
    ("encaissement", collection_rate, [
        ("collection rate", 5), ("taux d'encaissement", 5), ("taux de recouvrement", 5), (" dso ", 5),
        ("delai de paiement", 5), ("payment delay", 5), ("days to pay", 5), ("how long", 2), ("paid on time", 4),
        ("encaisse", 2), ("how fast", 2), ("payment terms", 3),
    ]),
    ("comptes", accounts, [
        ("burn", 4), ("net income", 4), ("resultat net", 4), ("ebitda", 4), ("loss", 3), ("perte", 3), ("profit", 3),
        ("benefice", 3), ("tresorerie", 3), (" cash", 3), ("decouvert", 3), ("overdraft", 3), ("break even", 4),
        ("break-even", 4), ("equilibre", 3), ("rentab", 3), ("runway", 4), ("comptes", 2), ("bilan", 3),
        ("marge", 2), ("margin", 2), ("resultat", 2), ("losing money", 4), ("perd", 3), ("lose", 3), ("deficit", 3),
    ]),
    ("ca", revenue, [
        ("chiffre d'affaires", 5), ("chiffre d affaires", 5), ("turnover", 4), (" ca ", 3),
        ("revenu", 2), ("total sales", 4), ("ventes", 2), ("growth", 3), ("croissance", 3), ("how much did we sell", 4),
    ]),
    ("non_facture", unbilled_jobs, [
        ("unbilled", 5), ("non factur", 5), ("not invoiced", 5), ("not billed", 5), ("never invoiced", 5),
        ("never billed", 5), ("jamais factur", 5), ("pas factur", 5), ("sans facture", 5), ("missing invoice", 4),
        ("oubli", 2), ("forgot to bill", 5), ("not been invoiced", 5), ("not been billed", 5),
    ]),
    ("devis", quotes, [
        ("devis", 4), ("quote", 4), ("quotation", 4), ("win rate", 4), ("taux d'acceptation", 4), ("pipeline", 3),
        ("offre commerciale", 3), ("proposal", 2),
    ]),
    ("contrats", contracts, [
        ("contrat", 4), ("contract", 4), ("renew", 3), ("renouvel", 3), ("echu", 3), ("expired", 3), ("churn", 4),
        ("resili", 3), ("maintenance agreement", 4), ("abonnement", 3), ("recurring", 3), ("recurrent", 3),
    ]),
    ("fgas", leak_checks, [
        ("f-gas", 5), ("fgas", 5), ("f gas", 5), ("leak", 4), ("etancheite", 4), ("fluide", 3), ("refrigerant", 3),
        ("frigorigene", 3), ("compliance", 3), ("conformite", 3), ("legal check", 4), ("controle obligatoire", 4),
        ("controle annuel", 4), ("co2", 3), ("gaz", 2), (" gas ", 2), ("qhse", 3),
    ]),
    ("debiteurs", debtor_groups, [
        ("debtor", 5), ("debiteur", 5), ("4 groupes", 5), ("four groups", 5), ("groupe 4", 5), ("group 4", 5),
        ("relance", 3), ("chasing", 3), ("dunning", 4), ("mauvais payeur", 4), ("bad payer", 4), ("echeancier", 3),
        ("who owes", 5), ("qui nous doit", 5), ("clients en retard", 5), ("customers owe", 5), ("clients owe", 5),
    ]),
    ("interventions", jobs, [
        (" job", 2), ("intervention", 3), ("dispatch", 3), ("repair", 2), ("depannage", 3), ("revisite", 4),
        ("repeat visit", 5), ("return visit", 5), ("technicien", 2), ("technician", 2), ("waiting for part", 4),
        ("attente de piece", 4), ("planning", 2), (" van ", 2), (" vans ", 2), ("camion", 2), ("stock", 2),
        ("first time fix", 5), ("breakdown", 3), ("panne", 2),
    ]),
    ("effectifs", headcount, [
        ("headcount", 5), ("staff", 4), ("employee", 4), ("effectif", 5), ("salarie", 4), ("how many people", 5),
        ("combien de personnes", 5), ("workforce", 4), ("team size", 5), (" rh ", 3), (" hr ", 3), ("hiring", 3),
        ("embauche", 3), ("how many technicians", 5), ("combien de techniciens", 5),
    ]),
    ("appels", calls, [
        (" call", 3), ("appel", 3), ("phone", 3), ("telephone", 3), ("answer rate", 5), ("decroche", 5),
        ("aircall", 5), ("wait time", 4), ("missed", 3), ("standard", 2), ("hotline", 4),
    ]),
]
_BUILDERS = {name: builder for name, builder, _kw in TOPICS}


def score_topics(question: str) -> list[tuple[str, int]]:
    """[(topic, score)] for every topic the question touches, best first."""
    text = plain(question)
    scored = []
    for name, _builder, keywords in TOPICS:
        score = sum(weight for keyword, weight in keywords if keyword in text)
        if score:
            scored.append((name, score))
    return sorted(scored, key=lambda item: -item[1])


def insights_for(orm: Any, question: str, max_cards: int = 2) -> list[dict[str, Any]]:
    """The one or two computed answers for a question; [] when the question is not about a figure we hold."""
    if orm is None:
        return []
    year, branch = detect_year(question), detect_branch(question)
    scored = score_topics(question)
    picked = [name for name, _s in scored[:1]]
    # A second card only when the question clearly asks for two things ("jobs and F-Gas").
    for name, score in scored[1:max_cards]:
        if score >= 3 and score * 2 >= scored[0][1]:
            picked.append(name)
    out = []
    for name in picked:
        try:
            out.append(_BUILDERS[name](orm, year, branch))
        except Exception:  # noqa: BLE001 - one broken figure must not break the whole answer
            continue
    return out


def overview(orm: Any) -> dict[str, Any]:
    """Shown when a question matches no figure and no document: the four numbers a CEO needs first."""
    card = recovery_plan(orm)
    acc = read_accounts(orm)
    if "net_income" in acc:
        card["tiles"] = [{"label": "Résultat net 2026", "value": fr_keur(acc["net_income"][2026]), "hint": "prévision"}] + card["tiles"][:2]
        card["sources"] = [ACCOUNTS_SOURCE, *card["sources"]]
    card["topic"] = "synthese"
    card["title"] = "Vue d'ensemble"
    return card


def facts_digest(orm: Any) -> str:
    """Every topic's answer sentence, for the AI to read when a question is general. Numbers come from code."""
    lines = []
    for name, builder, _kw in TOPICS:
        try:
            card = builder(orm, None, None)
        except Exception:  # noqa: BLE001
            continue
        lines.append(f"[{name}] {card['title']} : {card['answer']}")
    return "\n".join(lines)


SUGGESTED_QUESTIONS = [
    "Combien de factures de 2025 ne sont toujours pas payées ?",
    "Combien perdons-nous par mois ?",
    "Quels revenus pouvons-nous récupérer ?",
    "Combien d'interventions ne sont pas facturées ?",
    "Où en sont les devis ?",
    "Combien de contrats n'ont pas été renouvelés ?",
]
