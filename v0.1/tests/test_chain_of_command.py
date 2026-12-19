"""Tests for the Unified Memory Brain & Cross-Profile Chain of Command."""

from __future__ import annotations

import os

os.environ["VERTEX_MOCK_MODE"] = "true"
os.environ["PERSISTENCE_BACKEND"] = "sqlite"

from fastapi.testclient import TestClient
from src.app.api import app

client = TestClient(app)


def test_unified_chain_demo_and_cross_role_inboxes() -> None:
    resp = client.post("/brain/demo-chain")
    assert resp.status_code == 200
    body = resp.json()
    steps = body["chain_steps"]
    assert [s["role"] for s in steps] == ["technician", "sales_admin", "qhse", "collections", "management"]

    # Technician emitted a handoff to sales_admin (quote request) and management
    tech_targets = {h["to_role"] for h in steps[0]["handoffs"]}
    assert "sales_admin" in tech_targets
    assert "management" in tech_targets

    # QHSE / Legal hit unpaid bill guardrail on 411LY1350 -> routed to collections
    qhse_targets = {h["to_role"] for h in steps[2]["handoffs"]}
    assert "collections" in qhse_targets

    # Collections Group 4 -> escalated to management
    coll_targets = {h["to_role"] for h in steps[3]["handoffs"]}
    assert "management" in coll_targets

    # Live chain overview reflects all 7 roles and persisted handoffs
    ov = client.get("/brain/chain").json()
    assert len(ov["nodes"]) == 7
    assert ov["total_handoffs"] >= 4

    # Downstream inboxes actually contain the routed items
    for target in ("sales_admin", "collections", "management"):
        inbox = client.get(f"/brain/inbox/{target}").json()
        assert inbox["role"] == target
        assert len(inbox["handoffs"]) >= 1

    # Client unified memory dossier includes DuckDB 360 + cross-role timeline
    dossier = client.get("/brain/client/411LY2346").json()
    assert dossier["client_ref"] == "411LY2346"
    assert dossier["client_360"] is not None
    assert dossier["total_events"] >= 1
