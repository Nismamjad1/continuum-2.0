"""Follow-up sales: what one client is due becomes one priced offer and one ready message."""

from __future__ import annotations

import os

os.environ["VERTEX_MOCK_MODE"] = "true"
os.environ["PERSISTENCE_BACKEND"] = "sqlite"

from fastapi.testclient import TestClient
from src.app.api import app
from src.app.ui_followup import followup_html
from src.orchestrator.followup_sales import FOLLOWUP_TONE, FollowUpSales, check_every_months

client = TestClient(app)


def _run(client_ref: str) -> dict:
    resp = client.post(
        "/persona/run",
        json={"role": "qhse", "agency": "ALL", "client": client_ref, "text": "Prépare l'offre de suivi pour ce client."},
    )
    assert resp.status_code == 200
    return resp.json()


def test_legal_frequency_by_gas_load() -> None:
    assert check_every_months(5.0) == 12
    assert check_every_months(49.9) == 12
    assert check_every_months(50.0) == 6
    assert check_every_months(500.0) == 3


def test_one_client_gets_one_priced_offer_and_a_ready_message() -> None:
    body = _run("CLI-19491")
    assert body["status"] == "WAITING_HUMAN_APPROVAL"
    state = body["state"]
    offer = state["facts"]["followup_offer"]
    assert offer["status"] == "pret"
    assert [m["equipement_id"] for m in offer["leak_checks"]] == ["EQ-215327", "EQ-215314"]
    assert all(m["months_late"] > 0 for m in offer["leak_checks"])

    # Rate card: a flat fee per machine (145 € in Paris), the same amount as on the real invoices.
    visit = offer["visit"]
    assert visit["flat_fee_ht_eur"] == 145.0
    assert visit["invoices_at_this_fee"] == visit["invoices_checked"] > 0
    assert visit["total_ht_eur"] == 290.0
    assert visit["total_ttc_eur"] == 348.0

    # The renewal price is the ended contract's own price.
    assert offer["renewal"]["tier"] == "Confort"
    assert offer["renewal"]["annual_ht_eur"] == 1320.0

    draft = state["draft"]
    assert draft["tone"] == FOLLOWUP_TONE
    assert "1 320 € HT par an" in draft["draft_fr"]
    assert "290 € HT" in draft["draft_fr"] and "145 € HT par machine" in draft["draft_fr"]
    assert any(c.startswith("LEAK_CHECK_OVERDUE") for c in state["checks"])
    assert any(c.startswith("CONTRACT_RENEWAL_DUE") for c in state["checks"])

    card = followup_html(offer, state["facts"]["followup_summary"], draft)
    assert "Ce qui est dû chez ce client" in card and "Message prêt à envoyer" in card

    done = client.post(
        f"/persona/decide/{body['thread_id']}", params={"decision": "VALIDE", "approver": "Test", "note": ""}
    ).json()
    assert done["state"]["audit_record"]["followup_offer"]["client_ref"] == "CLI-19491"


def test_unpaid_bill_holds_the_offer_back() -> None:
    state = _run("411LY1350")["state"]
    offer = state["facts"]["followup_offer"]
    assert offer["status"] == "bloque_impaye"
    assert offer["message_fr"] == ""
    assert any(c.startswith("UNPAID_BILL_NO_SALES_OFFER") for c in state["checks"])
    card = followup_html(offer, None, state["draft"])
    assert "Offre retenue" in card and "Message prêt" not in card


def test_lyon_client_gets_the_lyon_flat_fee() -> None:
    offer = _run("411LY0326")["state"]["facts"]["followup_offer"]
    assert offer["status"] == "pret"
    assert offer["visit"]["flat_fee_ht_eur"] == 135.0
    assert offer["visit"]["total_ht_eur"] == 135.0 * len(offer["leak_checks"])


def test_nothing_due_means_no_offer() -> None:
    state = _run("411LY2346")["state"]
    assert state["facts"]["followup_offer"]["status"] == "rien_a_proposer"
    assert any(c.startswith("FOLLOWUP_NOTHING_DUE") for c in state["checks"])


def test_summary_counts_what_is_waiting() -> None:
    summary = _run("")["state"]["facts"]["followup_summary"]
    assert summary["leak_machines"] > 0 and summary["leak_clients"] > 0
    assert summary["renewals"] > 0 and summary["renewals_annual_ht_eur"] > 0


def test_an_amount_the_ai_made_up_is_refused() -> None:
    offer = {
        "visit": {"flat_fee_ht_eur": 145.0, "total_ht_eur": 290.0, "total_ttc_eur": 348.0},
        "renewal": {"annual_ht_eur": 1320.0},
    }
    guard = FollowUpSales(orm=None)
    assert guard.amounts_are_ours("Passage à 290 € HT, soit 348,00 € TTC. Contrat à 1 320 € par an.", offer)
    assert guard.amounts_are_ours("Forfait de 145,00 euros par machine. Contrat à 1.320 € par an.", offer)
    assert guard.amounts_are_ours("Aucun montant dans ce texte.", offer)
    assert not guard.amounts_are_ours("Passage à 199 € HT seulement.", offer)
    assert not guard.amounts_are_ours("Contrat à 1 320 € et remise de 10 €.", offer)


def test_ai_wording_is_dropped_when_it_adds_law_or_forgets_the_price() -> None:
    offer = {
        "visit": {"flat_fee_ht_eur": 145.0, "total_ht_eur": 290.0, "total_ttc_eur": 348.0},
        "renewal": {"annual_ht_eur": 1320.0},
    }
    guard = FollowUpSales(orm=None)
    good = "Contrôle du 08/07/2025 à refaire : 290 € HT pour les 2 machines. Contrat renouvelable à 1 320 € HT par an."
    assert guard.message_is_safe(good, offer)
    # What the real AI wrote on staging: a regulation number and a threat, and no price.
    assert not guard.message_is_safe(good + " Conformément au règlement F-Gas (UE) n° 517/2014.", offer)
    assert not guard.message_is_safe(good + " Le non-respect peut entraîner des sanctions.", offer)
    assert not guard.message_is_safe("Cher client, vos équipements doivent être contrôlés tous les 12 mois.", offer)


def test_the_code_message_itself_passes_the_guard() -> None:
    state = _run("CLI-19491")["state"]
    offer = state["facts"]["followup_offer"]
    assert FollowUpSales(orm=None).message_is_safe(offer["message_fr"], offer)
