from __future__ import annotations

from typing import Any

from src.contracts import Client360
from src.crm.adapter import UnifiedCRMAdapter
from src.memory.semantic import SemanticMemoryStore


class CRMToolSuite:
    """Narrow, typed CRM interaction layer (Read-Only lookups + Tier-0 deterministic rules)."""

    def __init__(self, crm: UnifiedCRMAdapter, memory: SemanticMemoryStore, config: dict[str, Any]) -> None:
        self.crm = crm
        self.memory = memory
        self.rules = config.get("selling_strategy_rules", [])

    def fetch_client_360(self, client_query: str, branch: str = "ALL") -> Client360:
        return self.crm.lookup_client_360(client_query, branch=branch)

    def fetch_semantic_history(self, client_name: str, transcript: str) -> list[dict[str, Any]]:
        return self.memory.search(f"{client_name} {transcript}", top_k=4)

    def evaluate_deterministic_rules(
        self, client: Client360, workflow_id: str
    ) -> tuple[list[dict[str, Any]], list[str]]:
        """Tier-0 Python rule evaluation (0 EUR LLM cost, 100% auditable)."""
        triggered: list[dict[str, Any]] = []
        flags: list[str] = []

        if client.unbilled_jobs_count > 0:
            flags.append("UNBILLED_JOBS_DETECTED")
            if workflow_id == "field_capture_discovery":
                flags.append("CONTRADICTION_DETECTED")
        if len(client.branches) > 1:
            flags.append("CROSS_BRANCH_DUPLICATE")
        if not client.has_maintenance_contract and client.repeat_visits_90d >= 2:
            flags.append("REPEAT_BREAKDOWN_NO_CONTRACT")

        ctx = client.model_dump()
        for rule in self.rules:
            try:
                if eval(rule["condition"], {"__builtins__": {"len": len}}, ctx):
                    triggered.append(rule)
            except Exception:
                continue
        return triggered, flags
