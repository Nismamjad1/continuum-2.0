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


# --------------------------------------------------------------------------- #
# Cases found by the code review: each one used to give a wrong result
# --------------------------------------------------------------------------- #

BASE = "Intervention chez Café des Amis Bis 73. Armoire réfrigérée en panne. "


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Durée une heure, une sonde changée", 60),  # the comma used to give 61
        ("Durée 1 heure, 2 joints", 60),
        ("référence sonde uni cent, deux heures sur place", 120),  # used to read "102 heures"
        ("une heure vingt, deux joints", 80),
        ("Intervention de 9 h à 11 h", None),  # a time slot is not a duration
        ("en panne depuis 3 heures", None),
        ("coupe au bout de 10 minutes. 45 minutes sur place", 45),
        ("Durée 1 heure 15 minutes", 75),
    ],
)
def test_durations_the_review_found_wrong(text: str, expected: int | None) -> None:
    assert parse_minutes(text) == expected


def test_no_quote_when_the_technician_says_no_quote() -> None:
    facts = _run(text=BASE + "Sonde remplacée, référence SONDE-UNI-100. Durée 1 heure. Panne résolue, pas de devis à prévoir.")["state"]["facts"]
    assert "quote_request" not in facts
    assert facts["job_report"]["result"] == "Panne résolue"


def test_a_note_for_the_next_visit_does_not_undo_resolved() -> None:
    facts = _run(text=BASE + "Durée 1 heure. Panne résolue. Joint de porte à revoir à la prochaine visite.")["state"]["facts"]
    assert facts["job_report"]["result"] == "Panne résolue"
    assert "à revoir" in facts["job_report"]["follow_up"]
    assert "quote_request" not in facts


def test_a_worn_part_is_not_a_whole_machine_to_replace() -> None:
    part = _run(text=BASE + "Durée 1 heure. Panne résolue. Ventilateur en fin de vie, à changer.")["state"]
    assert part["facts"]["quote_request"]["object_label"] == "Réparation lourde"
    machine = _run(text=BASE + "Durée 1 heure. Panne résolue. Armoire vétuste, à remplacer.")["state"]
    assert machine["facts"]["quote_request"]["object_label"] == "Remplacement armoire réfrigérée"
    # "à remplacer" is a follow-up, not a part fitted today
    assert not any(c.startswith("PART_REF_MISSING") for c in machine["checks"])
    article = _run(text=BASE + "Durée 1 heure. Panne résolue. Prévoir le remplacement d'une armoire.")["state"]
    assert article["facts"]["quote_request"]["object_label"] == "Remplacement armoire réfrigérée"


def test_what_was_seen_is_a_fault_not_work() -> None:
    report = _run(
        text="Intervention chez Café des Amis Bis 73. J'ai constaté une fuite sur l'évaporateur de l'armoire. "
        "J'ai resserré le raccord. Durée 45 minutes. Panne résolue."
    )["state"]["facts"]["job_report"]
    assert "fuite" in report["fault"] and "resserré" in report["work_done"]
    assert "fuite" not in report["work_done"]


def test_typed_name_matching_several_clients_is_flagged() -> None:
    state = _run(text="Armoire en panne. Durée 1 heure. Panne résolue.", client="Café des Amis")["state"]
    assert any(c.startswith("CLIENT_TO_CONFIRM") for c in state["checks"])


def test_typed_paris_code_is_found_even_with_lyon_selected() -> None:
    state = _run(text="Armoire en panne. Durée 1 heure. Panne résolue.", client="CLI-12481")["state"]
    assert state["facts"]["job_report"]["client_ref"] == "CLI-12481"
    assert not any(c.startswith("CLIENT_NOT_FOUND") for c in state["checks"])


def test_a_short_everyday_name_is_kept_but_flagged() -> None:
    state = _run(text="Intervention chez La Mamma. Four en panne. Durée 1 heure. Panne résolue.")["state"]
    assert any(c.startswith("CLIENT_TO_CONFIRM") for c in state["checks"])


def test_what_only_the_ai_says_is_never_billed(monkeypatch: pytest.MonkeyPatch) -> None:
    """The AI answers with a part, a duration, a result and a quote that nobody said."""
    from src.gateway.vertex import VertexAIGateway
    from src.orchestrator.voice_report import JobReportFields

    def invented(self, prompt, schema, use_strategy_model=False, fallback_obj=None):  # noqa: ANN001, ANN202, ARG001
        if schema is JobReportFields:
            return (
                JobReportFields(
                    who="Café des Amis Bis 73",
                    machine="armoire",
                    fault="sonde hors service",
                    work_done="sonde remplacée",
                    availability_or_result="Résolu",
                    part_ref="SONDE-UNI-100",
                    part_refs=["SONDE-UNI-100"],
                    minutes=75,
                    urgency="P2",
                    follow_up="prévoir un devis",
                    quote_needed=True,
                ),
                0.0,
            )
        return fallback_obj, 0.0

    monkeypatch.setattr(VertexAIGateway, "generate_structured", invented)
    state = _run(text="Intervention chez Café des Amis Bis 73. Armoire en panne, j'ai remplacé la sonde.")["state"]
    facts, checks = state["facts"], state["checks"]
    assert facts["job_report"]["parts"] == []  # the part the AI invented is not billed
    assert any(c.startswith("PART_READ_BY_AI") for c in checks)
    assert facts["job_report"]["duration_source"] == "lu par l'IA"
    assert any(c.startswith("DURATION_READ_BY_AI") for c in checks)
    assert facts["job_report"]["result"] == "Panne résolue"  # "Résolu" from the AI is read, not shown as "à confirmer"
    assert "quote_request" not in facts  # no quote without the technician's own words
