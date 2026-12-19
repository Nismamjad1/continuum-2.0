"""CEO screen: computed answers by year, document search, live activity feed, charts.

Every figure asserted here is first re-computed from the database inside the test, so the
tests check that the screen says what the data says, not that it says a number typed by hand.
"""

from __future__ import annotations

import os

os.environ["VERTEX_MOCK_MODE"] = "true"
os.environ["PERSISTENCE_BACKEND"] = "sqlite"

from fastapi.testclient import TestClient
from src.app import ui, ui_ceo
from src.app.api import ACTIVITY, CEO_RAG, ORM, PROMPT_CACHE, app
from src.memory.prompt_cache_vector import chunk_document
from src.observability.activity import ActivityFeed
from src.orchestrator import ceo_insights

client = TestClient(app)


def _digits(text: str) -> str:
    """'439 483 €' with any kind of space -> '439483 €' (French thousands use narrow spaces)."""
    return "".join(ch for ch in text if not ch.isspace())


# ── figures ───────────────────────────────────────────────────────────────────
def test_unpaid_invoices_of_2025_match_the_database() -> None:
    row = ORM._query_dicts(
        "SELECT COUNT(*) AS n, SUM(amount_ht_eur) AS ht FROM node_invoice "
        "WHERE paid_date IS NULL AND YEAR(invoice_date) = 2025"
    )[0]
    assert row["n"] > 0

    # The exact question that got "no data" during the demo.
    result = CEO_RAG.answer("whats the current invoice that are not recovered till now in 2025.")
    assert result["mode"] == "figures"
    card = result["cards"][0]
    assert card["topic"] == "impayes"
    assert "2025" in card["title"]
    answer = _digits(card["answer"])
    assert f"{int(row['n'])}factures" in answer
    assert str(round(float(row["ht"]))) in answer

    chart = card["chart"]
    assert chart["highlight"] == "2025"
    position = chart["categories"].index("2025")
    drawn = sum(float(series["values"][position]) for series in chart["series"])
    assert abs(drawn - float(row["ht"])) < 1.0
    assert card["definitions"] and all(d["term"] and d["meaning"] for d in card["definitions"])


def test_a_year_without_data_is_said_plainly() -> None:
    card = CEO_RAG.answer("unpaid invoices in 2019")["cards"][0]
    assert "2019" in card["answer"]
    assert "aucune" in card["answer"].lower() or "pas de" in card["answer"].lower()


def test_questions_reach_the_right_topic_in_french_and_english() -> None:
    expected = {
        "What is the current burn rate?": "comptes",
        "Combien perdons-nous par mois ?": "comptes",
        "How many jobs were never invoiced?": "non_facture",
        "Où en sont les devis ?": "devis",
        "Combien de contrats n'ont pas été renouvelés ?": "contrats",
        "taux d'encaissement à Lyon": "encaissement",
    }
    for question, topic in expected.items():
        scored = ceo_insights.score_topics(question)
        assert scored and scored[0][0] == topic, (question, scored)
    assert ceo_insights.score_topics("hello") == []


def test_every_suggested_question_gets_a_computed_answer() -> None:
    for question in ceo_insights.SUGGESTED_QUESTIONS:
        result = CEO_RAG.answer(question)
        assert result["mode"] == "figures", question
        assert not result["note"], question
        assert result["cards"][0]["chart"]["categories"], question


def test_branch_and_year_are_read_from_the_question() -> None:
    assert ceo_insights.detect_year("unpaid invoices from 2025") == 2025
    assert ceo_insights.detect_year("how are we doing") is None
    paris_branch = ceo_insights.detect_branch("factures en retard à Paris")
    lyon_branch = ceo_insights.detect_branch("factures en retard à Lyon")
    assert paris_branch and lyon_branch and paris_branch != lyon_branch
    assert ceo_insights.detect_branch("Paris et Lyon") is None  # both named: the whole company
    paris = ceo_insights.unpaid_invoices(ORM, None, paris_branch)
    lyon = ceo_insights.unpaid_invoices(ORM, None, lyon_branch)
    both = ceo_insights.unpaid_invoices(ORM, None, None)
    total = lambda card: sum(sum(float(v) for v in s["values"]) for s in card["chart"]["series"])  # noqa: E731
    assert abs(total(paris) + total(lyon) - total(both)) < 1.0


# ── documents ─────────────────────────────────────────────────────────────────
def test_documents_are_cut_into_titled_chunks() -> None:
    text = "# Note de la direction\n\n## Trésorerie\n\n" + ("Le découvert est tendu. " * 60) + "\n\n## Flotte\n\nDeux camions."
    chunks = chunk_document(text, "note.md", max_chars=400)  # [(heading, text)]
    assert len(chunks) >= 3
    assert all(len(body) <= 700 for _heading, body in chunks)
    # Every piece carries its document title and section, so a search hit reads on its own.
    assert any("Trésorerie" in body[:120] for _heading, body in chunks)
    assert any("Flotte" in body[:120] for _heading, body in chunks)


def test_document_questions_return_passages_with_their_source() -> None:
    assert PROMPT_CACHE.stats()["indexed_context_chunks"] >= 50
    result = CEO_RAG.answer("What did the technicians say in the interviews about spare parts in the van?")
    assert result["mode"] == "documents"
    assert result["excerpts"]
    assert all(hit["source"] and hit["text"] for hit in result["excerpts"])
    # A French question finds the same kind of passages as an English one.
    assert CEO_RAG.answer("Que disent les techniciens dans les entretiens sur les pièces ?")["excerpts"]


def test_api_returns_the_structured_answer() -> None:
    body = client.post("/ceo/answer", json={"question": "Combien de factures de 2025 ne sont toujours pas payées ?"}).json()
    assert body["mode"] == "figures"
    assert body["cards"][0]["tiles"]
    # The older text route still works (it is built from the same answer).
    text = client.post("/ceo/chat", json={"question": "unpaid invoices 2025"}).json()["answer_markdown"]
    assert "2025" in text


# ── live activity ─────────────────────────────────────────────────────────────
def test_feed_shows_a_request_then_its_decision() -> None:
    ACTIVITY.reset()
    run = client.post(
        "/persona/run",
        json={"role": "collections", "agency": "ALL", "debtor_group": "GROUP_3_STRETCHED_EMI", "text": "Prépare la relance"},
    ).json()
    assert run["status"] == "WAITING_HUMAN_APPROVAL"
    thread = run["thread_id"]

    feed = client.get("/activity").json()
    assert feed["counters"]["waiting"] == 1
    first = feed["events"][0]
    assert (first["kind"], first["role"], first["request_id"]) == ("prepared", "collections", thread)

    client.post(f"/persona/decide/{thread}", params={"decision": "VALIDE", "approver": "Camille Test"})
    feed = client.get("/activity").json()
    assert feed["counters"]["waiting"] == 0
    assert feed["counters"]["validated"] >= 1
    newest = feed["events"][0]
    assert (newest["kind"], newest["decision"], newest["actor"]) == ("decided", "VALIDE", "Camille Test")


def test_feed_keeps_one_line_per_step_and_survives_a_broken_store() -> None:
    class BrokenStore:
        def list_audits(self, limit: int = 50) -> list[dict]:
            raise RuntimeError("store unreachable")

    feed = ActivityFeed(BrokenStore(), max_events=3)
    for n in range(2, 6):
        feed.record("completed", "direction", f"BG-{n}")
    assert feed.record("prepared", "technician", "BG-1", client="Café A") is not None
    assert feed.record("prepared", "technician", "BG-1", client="Café A") is None  # same step, not repeated
    assert feed.counters()["waiting"] == 1
    feed.record_decision("technician", "BG-1", "REFUSE", "Sam", "Café A")
    assert len(feed.recent(10)) == 3  # the oldest lines fall off
    counters = feed.counters()
    assert counters["refused"] == 1 and counters["waiting"] == 0


# ── drawing ───────────────────────────────────────────────────────────────────
def test_answer_card_draws_chart_table_and_definitions() -> None:
    html_text = ui_ceo.answer_html(CEO_RAG.answer("unpaid invoices 2025"))
    assert "<svg" in html_text and "<title>" in html_text  # chart with hover values
    assert "bv-table" in html_text  # the exact numbers beside the drawing
    assert "Comment lire ces chiffres" in html_text
    losses = ui_ceo.answer_html(CEO_RAG.answer("What is the current burn rate?"))
    assert "<svg" in losses and "−" in losses  # negative results are drawn below the zero line and written with a minus
    assert "<script" not in ui_ceo.answer_html(CEO_RAG.answer("<script>alert(1)</script> unpaid invoices"))


def test_activity_card_and_indicator_card_can_be_drawn_apart() -> None:
    empty = ui_ceo.activity_html({"events": [], "counters": {}}, [])
    assert "En direct" in empty and "Aucune activité" in empty and "Points d'attention" not in empty
    indicators = ui_ceo.activity_html({}, CEO_RAG.get_notifications_feed(), live=False)
    assert "Points d'attention" in indicators and "En direct" not in indicators


def test_draft_text_gets_its_spaces_and_line_breaks_back() -> None:
    glued = "Bonjour Maison Doré Nord 29,Nous revenons vers vous. Trois factures restent en attente.Afin de régulariser, merci."
    fixed = ui._draft_html(glued)
    assert "29,<br>Nous" in fixed
    assert "en attente. Afin" in fixed
    # Amounts and abbreviations are left alone.
    assert ui._draft_html("Total 1.250,50 € pour la S.A.R.L. Dupont") == "Total 1.250,50 € pour la S.A.R.L. Dupont"
