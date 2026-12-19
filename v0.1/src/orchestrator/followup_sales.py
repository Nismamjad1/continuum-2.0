"""Follow-up sales: who is due, and one ready offer for one client.

Two things are looked for, both in the company data:
1. a legal leak check that is late on a machine with no maintenance contract;
2. a maintenance contract that ended and was not renewed.

Every figure comes from the data or from the 2026 rate card (leak check = a flat fee per machine). The AI may reword the
message; it never sets an amount. If its text carries an amount that is not in the
offer, the text is thrown away and the code-made message is kept.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

REF_DATE = date(2026, 12, 1)
FOLLOWUP_TONE = "offre_de_suivi"
DUE_VIEW = "v_nisma_fgas_leak_opportunities"
# grille_tarifaire_2026: "Regulatory leak inspection (flat fee)", excl. VAT, per inspection. Paris / Lyon.
LEAK_CHECK_FLAT_FEE_HT = {"paris": 145.0, "lyon": 135.0}
VAT_RATE = 0.20


def check_every_months(tonnes_co2_eq: float) -> int:
    """F-gas rule: 5 t CO2-eq and more = every 12 months, 50 t = every 6, 500 t = every 3."""
    if tonnes_co2_eq >= 500:
        return 3
    return 6 if tonnes_co2_eq >= 50 else 12


def _fr_date(value: Any) -> str:
    if not value:
        return ""
    d = value if isinstance(value, date) else date.fromisoformat(str(value)[:10])
    return d.strftime("%d/%m/%Y")


def _fr_eur(value: float) -> str:
    whole = float(value) == int(value)
    text = f"{float(value):,.0f}" if whole else f"{float(value):,.2f}"
    return text.replace(",", " ").replace(".", ",") + " €"


def _fr_kg(value: float) -> str:
    return f"{float(value):g}".replace(".", ",") + " kg"


def _months_between(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + (end.month - start.month) - (1 if end.day < start.day else 0)


class FollowUpSales:
    """Reads who is due from the ontology and builds one offer. Plain code, no AI."""

    def __init__(self, orm: Any) -> None:
        self.orm = orm
        self._fee_proof: dict[str, tuple[int, int]] = {}

    # -- the whole company: how much is waiting ------------------------------ #
    def summary(self) -> dict[str, Any]:
        leak = self.orm._query_dicts(f"SELECT COUNT(*) AS machines, COUNT(DISTINCT client_ref) AS clients FROM {DUE_VIEW}")[0]
        renew = self.orm._query_dicts(
            "SELECT COUNT(*) AS n, COALESCE(ROUND(SUM(annual_ht_eur), 0), 0) AS eur FROM node_contract "
            "WHERE status = 'échu non renouvelé'"
        )[0]
        warranty = self.orm._query_dicts(
            "SELECT COUNT(*) AS n, COALESCE(ROUND(SUM(claimed_ht_eur), 0), 0) AS eur FROM node_warranty WHERE status = 'en attente'"
        )[0]
        return {
            "leak_machines": int(leak["machines"]),
            "leak_clients": int(leak["clients"]),
            "renewals": int(renew["n"]),
            "renewals_annual_ht_eur": float(renew["eur"]),
            "warranty_waiting": int(warranty["n"]),
            "warranty_waiting_ht_eur": float(warranty["eur"]),
        }

    def leak_check_fee(self, branch: str) -> dict[str, Any]:
        """The rate-card flat fee for this agency, and how many real out-of-contract invoices carry exactly it."""
        lyon = str(branch or "").upper() in {"LYON", "VENISSIEUX", "VÉNISSIEUX"}
        fee = LEAK_CHECK_FLAT_FEE_HT["lyon" if lyon else "paris"]
        if branch not in self._fee_proof:
            row = self.orm._query_dicts(
                "SELECT COUNT(*) AS n, COALESCE(SUM(CASE WHEN ROUND(i.amount_ht_eur, 2) = ? THEN 1 ELSE 0 END), 0) AS same "
                "FROM node_operation o JOIN node_invoice i ON i.operation_id = o.operation_id "
                "WHERE o.op_type = 'controle_etancheite' AND o.contrat_id IS NULL AND o.branch = ?",
                [fee, branch],
            )[0]
            self._fee_proof[branch] = (int(row["n"] or 0), int(row["same"] or 0))
        invoices, at_fee = self._fee_proof[branch]
        return {"flat_fee_ht_eur": fee, "invoices_checked": invoices, "invoices_at_this_fee": at_fee}

    # -- one client: what is due and the offer -------------------------------- #
    def build(self, client_ref: str | None) -> dict[str, Any]:
        if not client_ref:
            return {"status": "client_a_choisir", "leak_checks": [], "renewal": None}
        client = self.orm._query_dicts(
            "SELECT client_ref, name, branch, city, contact_name FROM node_client WHERE client_ref = ? LIMIT 1", [client_ref]
        )
        if not client:
            return {"status": "client_a_choisir", "leak_checks": [], "renewal": None}
        who = client[0]

        machines = []
        for row in self.orm._query_dicts(
            f"SELECT equipement_id, equipment_type, brand, refrigerant, charge_kg, tonnes_co2_eq, last_leak_check "
            f"FROM {DUE_VIEW} WHERE client_ref = ? ORDER BY tonnes_co2_eq DESC",
            [client_ref],
        ):
            last = row.get("last_leak_check")
            last_day = last if isinstance(last, date) else (date.fromisoformat(str(last)[:10]) if last else None)
            every = check_every_months(float(row["tonnes_co2_eq"] or 0))
            since = _months_between(last_day, REF_DATE) if last_day else None
            machines.append(
                {
                    "equipement_id": row["equipement_id"],
                    "label": f"{row['equipment_type']} {row['brand'] or ''}".strip(),
                    "refrigerant": row["refrigerant"],
                    "charge_kg": float(row["charge_kg"] or 0),
                    "tonnes_co2_eq": float(row["tonnes_co2_eq"] or 0),
                    "last_leak_check": last_day.isoformat() if last_day else "",
                    "check_every_months": every,
                    "months_late": max(0, since - every) if since is not None else None,
                    "source_ref": f"parc_equipements:{row['equipement_id']}",
                }
            )

        ended = self.orm._query_dicts(
            "SELECT contrat_id, tier, annual_ht_eur, end_date, renewal_clause, source_ref FROM node_contract "
            "WHERE client_ref = ? AND status = 'échu non renouvelé' ORDER BY end_date DESC LIMIT 1",
            [client_ref],
        )
        active = self.orm._query_dicts("SELECT tier FROM node_contract WHERE client_ref = ? AND status = 'actif' LIMIT 1", [client_ref])
        renewal = None
        if ended and not active:
            renewal = {
                "contrat_id": ended[0]["contrat_id"],
                "tier": ended[0]["tier"],
                "annual_ht_eur": float(ended[0]["annual_ht_eur"] or 0),
                "ended": str(ended[0]["end_date"] or "")[:10],
                "source_ref": ended[0].get("source_ref") or f"contrats_maintenance:{ended[0]['contrat_id']}",
            }

        offer: dict[str, Any] = {
            "client_ref": who["client_ref"],
            "client_name": who["name"],
            "branch": who["branch"],
            "city": who.get("city") or "",
            "contact_name": who.get("contact_name") or "",
            "leak_checks": machines,
            "renewal": renewal,
            "visit": None,
            "status": "pret" if (machines or renewal) else "rien_a_proposer",
        }
        if machines:
            fee = self.leak_check_fee(who["branch"])
            total = round(fee["flat_fee_ht_eur"] * len(machines), 2)
            offer["visit"] = {
                **fee,
                "machines": len(machines),
                "total_ht_eur": total,
                "total_ttc_eur": round(total * (1 + VAT_RATE), 2),
                "pricing_rule_ref": "grille_tarifaire_2026: contrôle d'étanchéité réglementaire (forfait)",
            }
        if offer["status"] == "pret":
            offer["subject_fr"], offer["message_fr"] = self._message(offer)
        return offer

    def checks(self, offer: dict[str, Any]) -> list[str]:
        out = []
        n = len(offer.get("leak_checks") or [])
        if n:
            out.append(f"LEAK_CHECK_OVERDUE: {n} machine{'s' if n > 1 else ''} sans contrôle d'étanchéité à jour")
        if offer.get("renewal"):
            r = offer["renewal"]
            out.append(f"CONTRACT_RENEWAL_DUE: contrat {r['tier']} échu le {_fr_date(r['ended'])}, non renouvelé")
        if offer.get("status") == "rien_a_proposer":
            out.append("FOLLOWUP_NOTHING_DUE: rien à proposer à ce client aujourd'hui")
        return out

    def citations(self, offer: dict[str, Any]) -> list[str]:
        refs = [m["source_ref"] for m in offer.get("leak_checks") or []]
        if offer.get("renewal"):
            refs.append(offer["renewal"]["source_ref"])
        if offer.get("visit"):
            refs.extend(["factures:controle_etancheite", "grille_tarifaire_2026", "memo_fluides_frigorigenes_2026"])
        return refs

    # -- the message, written by code from the facts above -------------------- #
    def _message(self, offer: dict[str, Any]) -> tuple[str, str]:
        machines, renewal, visit = offer["leak_checks"], offer["renewal"], offer["visit"]
        hello = f"Bonjour {offer['contact_name']}," if offer.get("contact_name") else "Bonjour,"
        lines = [hello, ""]
        if machines:
            n = len(machines)
            lines.append(
                ("Une de vos installations frigorifiques est soumise" if n == 1 else f"{n} de vos installations frigorifiques sont soumises")
                + " à un contrôle d'étanchéité périodique obligatoire (réglementation F-Gas). D'après notre suivi, ce contrôle est à refaire :"
            )
            for m in machines:
                last = f"dernier contrôle le {_fr_date(m['last_leak_check'])}" if m["last_leak_check"] else "aucun contrôle enregistré"
                lines.append(
                    f"• {m['label']} ({m['refrigerant']}, {_fr_kg(m['charge_kg'])}) : {last}, "
                    f"contrôle au moins tous les {m['check_every_months']} mois"
                )
            lines += [
                "",
                ("Nous vous proposons ce contrôle" if n == 1 else f"Nous vous proposons un seul passage pour les {n} machines")
                + f" : {_fr_eur(visit['total_ht_eur'])} HT"
                + ("" if n == 1 else f", soit le forfait réglementaire de {_fr_eur(visit['flat_fee_ht_eur'])} HT par machine")
                + ".",
            ]
        if renewal:
            lines += [
                "",
                f"Votre contrat {renewal['tier']} est arrivé à échéance le {_fr_date(renewal['ended'])}. "
                f"Nous pouvons le renouveler au même tarif, {_fr_eur(renewal['annual_ht_eur'])} HT par an"
                + (" : ces contrôles d'étanchéité seraient alors compris dans votre contrat." if machines else "."),
            ]
        agency = "Vénissieux" if str(offer.get("branch", "")).lower().startswith("v") else "Gennevilliers"
        lines += [
            "",
            "Souhaitez-vous que nous planifiions cela ? Il suffit de répondre à ce message.",
            "",
            "Cordialement,",
            f"Brévane Froid & Cuisine, agence de {agency}",
        ]
        if machines:
            subject = f"Contrôle d'étanchéité obligatoire de vos installations · {offer['client_name']}"
        else:
            subject = f"Renouvellement de votre contrat {renewal['tier']} · {offer['client_name']}"
        return subject, "\n".join(lines)

    # -- guardrail on the AI's wording ---------------------------------------- #
    def message_is_safe(self, text: str, offer: dict[str, Any]) -> bool:
        """The AI's wording is kept only if it states the offer's own amounts, no other amount,
        and no legal reference or threat of its own (on staging it cited a regulation number by itself)."""
        if not self.amounts_are_ours(text, offer):
            return False
        if re.search(r"\(UE\)|\bn[°o]\s?\d{2,4}/\d{4}|\b517/2014\b|\b2024/573\b|sanction|amende|p[ée]nalit", text or "", flags=re.IGNORECASE):
            return False
        flat = re.sub(r"[\s\u00a0\u202f.]", "", text or "")
        needed = []
        if offer.get("visit"):
            needed.append(offer["visit"]["total_ht_eur"])
        if offer.get("renewal"):
            needed.append(offer["renewal"]["annual_ht_eur"])
        return all(f"{float(v):.0f}" in flat for v in needed)

    def amounts_are_ours(self, text: str, offer: dict[str, Any]) -> bool:
        """True when every euro amount written in `text` is one of the offer's own amounts."""
        allowed: set[float] = set()
        visit, renewal = offer.get("visit") or {}, offer.get("renewal") or {}
        for key in ("flat_fee_ht_eur", "total_ht_eur", "total_ttc_eur"):
            if visit.get(key) is not None:
                allowed.add(round(float(visit[key]), 2))
        if renewal.get("annual_ht_eur") is not None:
            allowed.add(round(float(renewal["annual_ht_eur"]), 2))
        for raw in re.findall(r"(\d[\d\s\u00a0\u202f.,]*)\s*(?:€|euros?\b|eur\b)", text or "", flags=re.IGNORECASE):
            digits = re.sub(r"[\s\u00a0\u202f]", "", raw).rstrip(".,")
            if re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", digits):  # 1.320 or 1,320 = thousands
                digits = re.sub(r"[.,]", "", digits)
            try:
                amount = round(float(digits.replace(",", ".")), 2)
            except ValueError:
                return False
            if amount not in allowed:
                return False
        return True
