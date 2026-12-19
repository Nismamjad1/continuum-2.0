"""Voice job report: one spoken French report becomes the job report, the invoice draft and the quote request."""

from __future__ import annotations

import os

os.environ["VERTEX_MOCK_MODE"] = "true"
os.environ["PERSISTENCE_BACKEND"] = "sqlite"

import pytest
from fastapi.testclient import TestClient
from src.app.api import app
from src.orchestrator.voice_report import normalize, parse_minutes

client = TestClient(app)

SPOKEN = (
    "Intervention chez Café des Amis Bis soixante-treize, à Tassin. Armoire réfrigérée Polarys qui ne tenait plus "
    "la température : sonde hors service. J'ai remplacé la sonde, référence sonde uni cent, dégivrage complet, "
    "test à plus trois degrés. Durée une heure quinze, panne résolue. Compresseur bruyant, en fin de vie : "
    "prévoir un devis de remplacement de l'armoire."
)


def _run(**payload: object) -> dict:
    resp = client.post("/persona/run", json={"role": "technician", "agency": "LYON", **payload})
    assert resp.status_code == 200
    return resp.json()


def test_number_words_become_digits() -> None:
    assert normalize("Café des Amis Bis soixante-treize") == "cafe des amis bis 73"
    assert normalize("sonde uni cent") == "sonde uni 100"
    assert normalize("quatre-vingt-dix-sept") == "97"
    assert normalize("soixante et onze") == "71"
    assert normalize("cent quatorze") == "114"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Durée une heure quinze, panne résolue", 75),
        ("durée 1h15", 75),
        ("75 minutes sur place", 75),
        ("une heure et demie sur place", 90),
        ("trois quarts d'heure", 45),
        ("une demi-heure", 30),
        ("deux heures", 120),
        ("test à plus trois degrés", None),
        ("rendez-vous à 9 h 30 demain", None),
    ],
)
def test_minutes_said_by_the_technician(text: str, expected: int | None) -> None:
    assert parse_minutes(text) == expected


def test_spoken_report_gives_report_invoice_and_quote_request() -> None:
    body = _run(text=SPOKEN)
    assert body["status"] == "WAITING_HUMAN_APPROVAL"
    facts = body["state"]["facts"]

    # 1. the report: client, machine and part come from the spoken words, checked in the data
    report = facts["job_report"]
    assert report["client_ref"] == "411LY2346"
    assert report["equipment_id"] == "EQ-283923"
    assert [p["part_ref"] for p in report["parts"]] == ["SONDE-UNI-100"]
    assert report["duration_min"] == 75 and report["duration_source"] == "dit"
    assert report["result"] == "Panne résolue"

    # 2. the invoice draft: Lyon, no contract -> 69 travel + 3 half hours at 86/h + 15.39 part
    invoice = facts["deterministic_invoice"]
    assert invoice["total_ht_eur"] == pytest.approx(213.39)
    assert invoice["total_ttc_eur"] == pytest.approx(256.07)

    # 3. the quote request: asked for by the technician, never priced by the AI
    quote = facts["quote_request"]
    assert quote["object_label"] == "Remplacement armoire réfrigérée"
    assert quote["status"] == "a_chiffrer"
    assert "amount_ht_eur" not in quote
    assert any(c.startswith("QUOTE_REQUEST_READY") for c in body["state"]["checks"])

    # once validated, the quote request is saved with the decision
    done = client.post(
        f"/persona/decide/{body['thread_id']}", params={"decision": "VALIDE", "approver": "Test", "note": ""}
    ).json()
    assert done["state"]["audit_record"]["quote_request"]["client_ref"] == "411LY2346"


def test_no_follow_up_means_no_quote_request() -> None:
    body = _run(text="Chez Café des Amis Bis 73. Vitrine : joint de porte décollé, je l'ai recollé. 30 minutes, résolu.")
    facts = body["state"]["facts"]
    assert "quote_request" not in facts
    assert facts["job_report"]["duration_min"] == 30


def test_unknown_client_is_never_guessed() -> None:
    body = _run(text="Intervention chez Restaurant Qui N'existe Pas 999. Armoire en panne, sonde remplacée, 45 minutes.")
    facts = body["state"]["facts"]
    assert facts["job_report"]["client_ref"] == ""
    assert any(c.startswith("CLIENT_TO_CONFIRM") for c in body["state"]["checks"])


def test_duration_not_said_is_flagged_not_invented() -> None:
    body = _run(text="Chez Café des Amis Bis 73. Armoire : dégivrage complet, remis en service.")
    assert body["state"]["facts"]["job_report"]["duration_source"] == "par défaut"
    assert any(c.startswith("DURATION_DEFAULT_USED") for c in body["state"]["checks"])


def test_what_the_user_types_wins_over_the_spoken_words() -> None:
    body = _run(text=SPOKEN, client="411LY0304", duration_min=30)
    facts = body["state"]["facts"]
    assert facts["job_report"]["client_ref"] == "411LY0304"
    assert facts["job_report"]["duration_min"] == 30 and facts["job_report"]["duration_source"] == "saisi"
    # this client has unpaid bills: the quote request is kept back, not sent to sales
    assert facts["quote_request"]["status"] == "retenue_impaye"


def test_a_name_shared_by_several_clients_is_flagged() -> None:
    body = _run(agency="ALL", text="Intervention chez Café des Amis. Vitrine : ventilateur bloqué, nettoyé. Une heure, résolu.")
    assert body["state"]["facts"]["job_report"]["client_ref"] == "CLI-12481"
    assert any(c.startswith("CLIENT_TO_CONFIRM") for c in body["state"]["checks"])


def test_job_under_premium_contract_costs_nothing() -> None:
    body = _run(agency="ALL", text="Passage chez Pausa Café Rungis. Chambre froide positive : réglage du thermostat. 45 minutes. Résolu.")
    assert body["state"]["facts"]["deterministic_invoice"]["total_ht_eur"] == 0
