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


# --------------------------------------------------------------------------- #
# Cases found by the end-to-end sweep
# --------------------------------------------------------------------------- #


def test_two_clients_named_in_one_report_are_flagged() -> None:
    state = _run(
        agency="ALL",
        text="Passage chez Café des Amis Bis 73 puis chez Pizzeria Fratelli Paris-15e. Armoire en panne. Durée 1 heure. Résolu.",
    )["state"]
    assert any(c.startswith("CLIENT_TO_CONFIRM: plusieurs clients cités") for c in state["checks"])


def test_a_reference_said_but_unknown_is_reported() -> None:
    state = _run(text=BASE + "Remplacé SONDE-UNI-100 et XXX-ZZZ-000. Durée 1 heure. Panne résolue.")["state"]
    assert [p["part_ref"] for p in state["facts"]["job_report"]["parts"]] == ["SONDE-UNI-100"]
    assert any(c.startswith("PART_NOT_FOUND") and "XXX-ZZZ-000" in c for c in state["checks"])


def test_a_typed_duration_over_ten_hours_is_flagged() -> None:
    state = _run(text=BASE + "Panne résolue.", duration_min=100000)["state"]
    assert state["facts"]["job_report"]["duration_source"] == "saisi"
    assert any(c.startswith("DURATION_TO_CONFIRM") for c in state["checks"])


@pytest.mark.parametrize("text", [None, 12345, ["a", "b"], ""])
def test_a_text_that_is_not_text_does_not_crash(text: object) -> None:
    assert client.post("/persona/run", json={"role": "technician", "agency": "LYON", "text": text}).status_code == 200


def test_a_decision_on_an_unknown_request_is_a_clean_404() -> None:
    resp = client.post("/persona/decide/BG-DOES-NOT-EXIST", params={"decision": "VALIDE", "approver": "Test"})
    assert resp.status_code == 404


# --------------------------------------------------------------------------- #
# Cases found by the second review (regressions of the first fix, and gaps)
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Dégivrage forcé 20 minutes. Sur place 1 heure 30.", 90),  # the other sentence must not win
        ("Intervention de 9 h 30 à 11 h", None),
        ("Présent entre 8 h et 10 h", None),
        ("coupe au bout de 2 heures", None),
        ("coupe au bout d'une heure", None),
        ("Après 2 heures sur place, panne résolue", 120),
        ("Deux heures à 2 techniciens", 120),
        ("Durée 1,5 heure", 90),
        ("Durée : 1 h 15.", 75),
        ("Durée une heure quinze, panne résolue", 75),
    ],
)
def test_durations_from_the_second_review(text: str, expected: int | None) -> None:
    assert parse_minutes(text) == expected


@pytest.mark.parametrize(
    "follow",
    [
        "Je n'ai pas pu réparer, devis à prévoir pour le compresseur.",
        "Pièce pas en stock, devis à prévoir.",
        "Compresseur en fin de vie, il ne passera pas l'hiver. Devis de remplacement à prévoir.",
    ],
)
def test_a_quote_that_was_asked_for_is_not_dropped(follow: str) -> None:
    facts = _run(text=BASE + "Durée 1 heure. " + follow)["state"]["facts"]
    assert "quote_request" in facts
    assert "devis" in facts["job_report"]["follow_up"].lower()


@pytest.mark.parametrize(
    "text",
    ["Compresseur pas réparé, à revoir avec la pièce.", "Panne pas encore résolue, pièce en commande."],
)
def test_not_repaired_is_not_shown_as_solved(text: str) -> None:
    report = _run(text=BASE + "Durée 1 heure. " + text)["state"]["facts"]["job_report"]
    assert report["result"] == "Non résolu — à revoir"


def test_a_part_fitted_without_reference_is_always_flagged() -> None:
    seen = _run(text=BASE + "J'ai constaté que la sonde était hors service et je l'ai remplacée. Durée 1 heure.")["state"]
    assert any(c.startswith("PART_REF_MISSING") for c in seen["checks"])
    assert "remplacée" in seen["facts"]["job_report"]["work_done"]
    mixed = _run(text=BASE + "Durée 1 heure. Ventilateur remplacé, panne résolue, prévoir un devis pour le compresseur.")["state"]
    assert any(c.startswith("PART_REF_MISSING") for c in mixed["checks"])


def test_plain_work_sentences_are_kept() -> None:
    report = _run(text=BASE + "J'ai installé un nouveau thermostat. J'ai vidangé le bac. Durée 1 heure. Panne résolue.")["state"]["facts"]["job_report"]
    assert "thermostat" in report["work_done"] and "vidangé" in report["work_done"]


@pytest.mark.parametrize(
    "follow",
    ["Ventilateur de l'armoire en fin de vie, à changer.", "Joint de la vitrine à changer.", "Compresseur du groupe froid à remplacer."],
)
def test_a_part_of_a_machine_is_not_the_machine(follow: str) -> None:
    facts = _run(text=BASE + "Durée 1 heure. Panne résolue. " + follow)["state"]["facts"]
    assert facts["quote_request"]["object_label"] == "Réparation lourde"


def test_the_ai_cannot_turn_a_note_into_a_quote(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.gateway.vertex import VertexAIGateway
    from src.orchestrator.voice_report import JobReportFields

    def eager(self, prompt, schema, use_strategy_model=False, fallback_obj=None):  # noqa: ANN001, ANN202, ARG001
        if schema is JobReportFields:
            return (
                JobReportFields(
                    who="Café des Amis Bis 73",
                    machine="armoire",
                    fault="panne",
                    work_done="réglage",
                    availability_or_result="non_resolu",
                    part_ref="SONDE UNI 100",
                    part_refs=["sonde uni 100"],
                    minutes=0,
                    urgency="P2",
                    follow_up="Prévoir un devis de remplacement",
                    quote_needed=True,
                ),
                0.0,
            )
        return fallback_obj, 0.0

    monkeypatch.setattr(VertexAIGateway, "generate_structured", eager)
    state = _run(text=BASE + "Sonde changée, référence sonde uni cent. Durée 1 heure. Panne résolue. Joint de porte à surveiller.")["state"]
    facts, checks = state["facts"], state["checks"]
    assert "quote_request" not in facts  # "à surveiller" is a note; only the AI spoke of a quote
    assert [p["part_ref"] for p in facts["job_report"]["parts"]] == ["SONDE-UNI-100"]
    assert not any(c.startswith("PART_READ_BY_AI") for c in checks)  # same part, written another way
    assert facts["job_report"]["result"] == "À confirmer"  # words say solved, the AI says not: a person decides


def test_the_transcript_gemini_really_gave_on_staging() -> None:
    """Word for word what live speech-to-text returned for the recorded sample (brand misheard as "Polari")."""
    heard = (
        "Intervention chez Café des Amis bis 73 à Tassin. Armoire réfrigérée Polari qui ne tenait plus la température. "
        "Son d'Or Service. J'ai remplacé la sonde, référence SONDE-UNI-100. Dégivrage complet, test à +3°. Durée 1h15. "
        "Panne résolue. Compresseur bruyant en fin de vie, prévoir un devis de remplacement de l'armoire."
    )
    facts = _run(text=heard)["state"]["facts"]
    report = facts["job_report"]
    assert report["client_ref"] == "411LY2346"
    assert report["equipment_id"] == "EQ-283923"  # found despite the misheard brand
    assert [p["part_ref"] for p in report["parts"]] == ["SONDE-UNI-100"]
    assert (report["duration_min"], report["duration_source"]) == (75, "dit")
    assert report["result"] == "Panne résolue"
    assert facts["deterministic_invoice"]["total_ht_eur"] == 213.39
    assert facts["quote_request"]["object_label"] == "Remplacement armoire réfrigérée"


# --------------------------------------------------------------------------- #
# Real notes from the job file (interventions_idf.compte_rendu), word for word
# --------------------------------------------------------------------------- #

REAL = "Client CLI-12481. "


def test_real_note_part_fitted_is_billed_and_wait_time_is_not_a_duration() -> None:
    state = _run(agency="ALL", text=REAL + "ne démarre plus -> contacteur / relais défectueux. Remplacement CONTA-UNI-100. T° ok après 40 min.")["state"]
    report = state["facts"]["job_report"]
    assert [p["part_ref"] for p in report["parts"]] == ["CONTA-UNI-100"]
    assert report["duration_source"] == "par défaut"  # "après 40 min" is the wait for the temperature
    assert any(c.startswith("DURATION_DEFAULT_USED") for c in state["checks"])
    assert report["result"] == "Panne résolue"  # "T° ok"


@pytest.mark.parametrize(
    ("note", "ref"),
    [
        ("Diag électrovanne d'arrivée d'eau HS (ELECV-INO-100). Pas en stock camion. Client prévenu, cder pièce.", "ELECV-INO-100"),
        ("compresseur hermétique HS, réf COMP-POL-100 pas dans le véhicule. Pièce à commander, revisite à planifier.", "COMP-POL-100"),
        ("pas la piece (ELECV-KAL-100) dans le kit, a commander. glaçons mal formés / eau", "ELECV-KAL-100"),
        ("givre / pris en glace. Besoin régulateur électronique / carte de commande REGUL-FRI-100, non dispo.", "REGUL-FRI-100"),
    ],
)
def test_real_note_part_to_order_is_never_billed(note: str, ref: str) -> None:
    state = _run(agency="ALL", text=REAL + note)["state"]
    assert state["facts"]["job_report"]["parts"] == []
    assert state["facts"]["deterministic_invoice"]["parts_ht_eur"] == 0
    assert any(c.startswith(f"PART_TO_ORDER ({ref})") for c in state["checks"])


def test_reference_in_its_own_sentence_after_the_work_is_billed() -> None:
    """The second transcript Gemini gave on staging: the reference sits alone in its sentence."""
    state = _run(text=BASE + "J'ai remplacé la sonde. Référence SONDE-UNI-100. Dégivrage complet. Durée 1h15. Panne résolue.")["state"]
    assert [p["part_ref"] for p in state["facts"]["job_report"]["parts"]] == ["SONDE-UNI-100"]
def test_staging_case_ai_shortens_the_follow_up(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replay of the real run on staging: Gemini heard "Polarie" and kept only half of the follow-up."""
    from src.gateway.vertex import VertexAIGateway
    from src.orchestrator.voice_report import JobReportFields

    heard = (
        "Intervention chez Café des Amis Bis 73 à Tassin. Armoire réfrigérée Polarie qui ne tenait plus la température. "
        "Sonde hors service. J'ai remplacé la sonde, référence SONDE-UNI-100. Dégivrage complet. Test à +3 degrés. "
        "Durée 1h15. Panne résolue. Compresseur bruyant, en fin de vie. Prévoir un devis de remplacement de l'armoire."
    )

    def gemini(self, prompt, schema, use_strategy_model=False, fallback_obj=None):  # noqa: ANN001, ANN202, ARG001
        if schema is JobReportFields:
            return (
                JobReportFields(
                    who="Café des Amis Bis 73",
                    machine="Armoire réfrigérée",
                    fault="ne tenait plus la température. Sonde hors service.",
                    work_done="Remplacement de la sonde, dégivrage complet, test à +3 degrés.",
                    availability_or_result="resolu",
                    part_ref="SONDE-UNI-100",
                    part_refs=["SONDE-UNI-100"],
                    minutes=75,
                    urgency="P2",
                    follow_up="Compresseur bruyant, en fin de vie",
                    quote_needed=True,
                ),
                0.0,
            )
        return fallback_obj, 0.0

    monkeypatch.setattr(VertexAIGateway, "generate_structured", gemini)
    facts = _run(text=heard)["state"]["facts"]
    quote = facts["quote_request"]
    assert quote["object_label"] == "Remplacement armoire réfrigérée"  # not "Réparation lourde"
    assert "remplacement de l'armoire" in quote["reason"]
    # "Polarie" is not a brand we know: the app asks which of the two cabinets, it does not guess.
    assert any(c.startswith("MACHINE_TO_CONFIRM") for c in _run(text=heard)["state"]["checks"])
    assert facts["deterministic_invoice"]["total_ht_eur"] == 213.39
