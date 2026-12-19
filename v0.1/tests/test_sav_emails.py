"""Customer-service role: cases from real incoming emails run on staging with the real AI."""

from __future__ import annotations

import os

os.environ["VERTEX_MOCK_MODE"] = "true"
os.environ["PERSISTENCE_BACKEND"] = "sqlite"

import pytest
from fastapi.testclient import TestClient
from src.app.api import app

client = TestClient(app)


def _sav(**payload: object) -> dict:
    resp = client.post("/persona/run", json={"role": "sav", **payload})
    assert resp.status_code == 200
    return resp.json()["state"]


@pytest.mark.parametrize("ref", ["CLI-30118", "CLI-30089"])
def test_client_filed_under_the_other_agency_is_found(ref: str) -> None:
    state = _sav(agency="LYON", client=ref, text="Fuite d'eau sous la chambre froide négative, urgent.")
    assert state["facts"]["client_360"]["client_ref"] == ref
    assert any(c.startswith("CLIENT_OTHER_AGENCY") for c in state["checks"])
    assert not any(c.startswith("CLIENT_NOT_FOUND") for c in state["checks"])


def test_client_code_written_in_the_email_is_used() -> None:
    state = _sav(agency="LYON", text="Bonjour, client CLI-11025 : plus rien sur le groupe froid, écran éteint.")
    assert state["facts"]["client_360"]["client_ref"] == "CLI-11025"


def test_customer_answer_is_about_the_request_with_no_price() -> None:
    state = _sav(agency="ALL", text="Le joint de porte de la chambre froide est arraché, urgent.")
    draft = state["draft"]
    assert draft["tone"] == "reponse_client" and "bien reçu votre demande" in draft["draft_fr"]
    assert "€" not in draft["draft_fr"] and "priorité" in draft["draft_fr"]


def test_a_price_written_by_the_ai_is_removed(monkeypatch: pytest.MonkeyPatch) -> None:
    from src.gateway.vertex import VertexAIGateway
    from src.orchestrator.persona_graph import DraftMessageOutput

    def priced(self, prompt, schema, use_strategy_model=False, fallback_obj=None):  # noqa: ANN001, ANN202, ARG001
        if schema is DraftMessageOutput:
            return DraftMessageOutput(subject_fr="x", draft_fr="Le contrôle d'étanchéité coûte 135 € HT."), 0.0
        return fallback_obj, 0.0

    monkeypatch.setattr(VertexAIGateway, "generate_structured", priced)
    state = _sav(agency="ALL", text="Fuite d'eau sous la chambre froide négative.")
    assert "135" not in state["draft"]["draft_fr"]
    assert any(c.startswith("PRICE_REMOVED_FROM_DRAFT") for c in state["checks"])
