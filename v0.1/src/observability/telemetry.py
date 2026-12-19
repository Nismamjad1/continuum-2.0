from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field


class AgentTraceEvent(BaseModel):
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    request_id: str
    role: str
    workflow: str
    latency_ms: float = 0.0
    cost_eur: float = 0.0
    citations_count: int = 0
    guardrails_triggered: list[str] = Field(default_factory=list)
    hitl_status: str = "COMPLETED"
    cache_hit: bool = False


class ObservabilityLedger:
    """Structured JSON observability + live SLA / FinOps metrics for every agent execution."""

    def __init__(self, max_events: int = 500) -> None:
        self._events: list[AgentTraceEvent] = []
        self._max_events = max_events
        self._logger = logging.getLogger("brevane.observability")
        if not self._logger.handlers:
            h = logging.StreamHandler()
            h.setFormatter(logging.Formatter("%(message)s"))
            self._logger.addHandler(h)
            self._logger.setLevel(logging.INFO)

    def record(self, event: AgentTraceEvent) -> AgentTraceEvent:
        self._events.append(event)
        if len(self._events) > self._max_events:
            self._events = self._events[-self._max_events :]
        self._logger.info(json.dumps(event.model_dump(), ensure_ascii=False))
        return event

    def summary(self) -> dict[str, Any]:
        total = len(self._events)
        if total == 0:
            return {
                "total_runs": 0,
                "avg_latency_ms": 0.0,
                "p95_latency_ms": 0.0,
                "total_cost_eur": 0.0,
                "avg_cost_eur": 0.0,
                "guardrail_trigger_rate_pct": 0.0,
                "citation_coverage_pct": 100.0,
                "recent_events": [],
            }
        latencies = sorted(e.latency_ms for e in self._events)
        p95_idx = min(total - 1, int(0.95 * total))
        total_cost = round(sum(e.cost_eur for e in self._events), 5)
        guarded = sum(1 for e in self._events if e.guardrails_triggered)
        cited = sum(1 for e in self._events if e.citations_count > 0)
        return {
            "total_runs": total,
            "avg_latency_ms": round(sum(latencies) / total, 1),
            "p95_latency_ms": round(latencies[p95_idx], 1),
            "total_cost_eur": total_cost,
            "avg_cost_eur": round(total_cost / total, 5),
            "guardrail_trigger_rate_pct": round(100.0 * guarded / total, 1),
            "citation_coverage_pct": round(100.0 * cited / total, 1),
            "recent_events": [e.model_dump() for e in self._events[-10:]],
        }
