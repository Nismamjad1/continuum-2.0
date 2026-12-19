from __future__ import annotations

from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field

WorkflowCategory = Literal[
    "field_capture_discovery",
    "living_company_memory",
    "autonomous_ops_call_assist",
]


class OrchestratorEvent(BaseModel):
    request_id: str = ""
    workflow_id: WorkflowCategory = "autonomous_ops_call_assist"
    branch: Literal["PARIS", "LYON", "ALL"] = "ALL"
    employee_role: Literal["DISPATCHER", "SALES", "TECHNICIAN", "CEO"] = "DISPATCHER"
    client_query: str = Field(..., description="Client name, CLI-xxxxx, 411LYxxxx, or keyword")
    notes_or_transcript: str = ""
    audio_file_path: str | None = None


class Client360(BaseModel):
    canonical_id: str
    display_name: str
    branches: list[str]
    sellsy_ids: list[str] = Field(default_factory=list)
    ebp_ids: list[str] = Field(default_factory=list)
    has_maintenance_contract: bool = False
    equipment_count: int = 0
    historical_visits_count: int = 0
    repeat_visits_90d: int = 0
    unbilled_jobs_count: int = 0
    open_quotes_count: int = 0
    upcoming_dec1_5_jobs: list[dict[str, Any]] = Field(default_factory=list)
    source_refs: list[str] = Field(default_factory=list)
    data_backend: str = "duckdb"


class StrategyRecommendation(BaseModel):
    urgency: Literal["LOW", "MEDIUM", "HIGH", "CRITICAL"]
    employee_notification_fr: str = Field(..., description="2-line live banner for employee")
    selling_strategy_fr: str = Field(..., description="Concrete operational or commercial action")
    proposed_action_type: Literal[
        "NONE", "DRAFT_QUOTE", "FLAG_UNBILLED", "LOG_FIELD_REPORT", "UPDATE_CRM_MEMORY"
    ]
    proposed_action_payload: dict[str, Any] = Field(default_factory=dict)
    estimated_euro_impact: float = 0.0
    citations: list[str] = Field(default_factory=list)


class MemoryCorrection(BaseModel):
    canonical_id: str
    field: str
    corrected_value: Any
    corrected_by: str
    reason: str


class AgentGraphState(TypedDict, total=False):
    request_id: str
    workflow_id: str
    branch: str
    employee_role: str
    client_query: str
    transcript: str
    audio_file_path: str | None
    client_360: dict[str, Any]
    semantic_context: list[dict[str, Any]]
    triggered_rules: list[dict[str, Any]]
    risk_flags: list[str]
    recommendation: dict[str, Any]
    requires_hitl: bool
    human_decision: dict[str, Any] | None
    audit_record: dict[str, Any]
    latency_ms: float
    estimated_cost_eur: float
