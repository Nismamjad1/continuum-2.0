from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, Field
from src.ontology.orm import BrevaneOntologyORM


class ClientGraphArgs(BaseModel):
    client_query: str = Field(..., description="Client name or ID (CLI-xxxxx or 411LYxxxx)")
    branch: str = Field(default="ALL", description="Filter branch: ALL, PARIS, or LYON")
    limit: int = Field(default=5, ge=1, le=20)


class PaymentChasingArgs(BaseModel):
    branch: str = Field(default="ALL", description="Filter branch: ALL, PARIS, or LYON")
    min_days_overdue: int = Field(default=30, ge=0)
    limit: int = Field(default=10, ge=1, le=50)


class TechnicianBriefArgs(BaseModel):
    branch: str = Field(default="ALL", description="Filter branch: ALL, PARIS, or LYON")
    only_with_stock_gaps: bool = Field(default=False, description="Only technicians with van-kit stockouts")
    limit: int = Field(default=10, ge=1, le=50)


class SalesPipelineArgs(BaseModel):
    branch: str = Field(default="ALL", description="Filter branch: ALL, PARIS, or LYON")
    status: str = Field(default="sans_reponse", description="Quote status: sans_reponse, a_envoyer, en_attente, accepte, refuse")
    limit: int = Field(default=10, ge=1, le=50)


class HRWorkforceArgs(BaseModel):
    branch: str = Field(default="ALL", description="Filter branch: ALL, PARIS, or LYON")


class DebtorGroupsArgs(BaseModel):
    branch: str = Field(default="ALL", description="Filter branch: ALL, PARIS, or LYON")


class DeterministicPriceArgs(BaseModel):
    branch: str = Field(default="PARIS", description="PARIS or LYON")
    duration_min: int = Field(default=60, ge=1, le=600)
    contract_tier: str = Field(default="NONE", description="NONE, ESSENTIEL, CONFORT, or PREMIUM")
    part_refs: list[str] = Field(default_factory=list, description="Part catalog refs from catalogue_pieces")


class GraphTraverseArgs(BaseModel):
    node_id: str = Field(..., description="Canonical node ID (e.g. CLI-10000, CT-IDF-0001, INT-IDF-...)")
    rel_type: str | None = Field(default=None, description="Optional edge type filter")
    limit: int = Field(default=20, ge=1, le=100)


def build_ontology_langchain_tools(orm: BrevaneOntologyORM) -> list[BaseTool]:
    """Build narrow, read-only LangChain @tools backed by the DuckDB Ontology ORM."""

    @tool("ontology_client_360", args_schema=ClientGraphArgs)
    def ontology_client_360(client_query: str, branch: str = "ALL", limit: int = 5) -> str:
        """Look up unified Paris+Lyon Client 360 nodes with contract, equipment, operation, quote, and unpaid invoice counts."""
        res = orm.get_client_graph(client_query=client_query, branch=branch, limit=limit)
        return json.dumps([r.model_dump() for r in res], ensure_ascii=False)

    @tool("ontology_payment_chasing_queue", args_schema=PaymentChasingArgs)
    def ontology_payment_chasing_queue(
        branch: str = "ALL", min_days_overdue: int = 30, limit: int = 10
    ) -> str:
        """Retrieve prioritized overdue unpaid invoices for Collections & Payment Chasing with client contact details."""
        res = orm.get_payment_chasing_queue(branch=branch, min_days_overdue=min_days_overdue, limit=limit)
        return json.dumps([r.model_dump() for r in res], ensure_ascii=False)

    @tool("ontology_technician_dispatch_brief", args_schema=TechnicianBriefArgs)
    def ontology_technician_dispatch_brief(
        branch: str = "ALL", only_with_stock_gaps: bool = False, limit: int = 10
    ) -> str:
        """Query technician workload, Dec 1-5 scheduled jobs, and van-kit stockout counts across Paris and Lyon."""
        res = orm.get_technician_dispatch_brief(
            branch=branch, only_with_stock_gaps=only_with_stock_gaps, limit=limit
        )
        return json.dumps([r.model_dump() for r in res], ensure_ascii=False)

    @tool("ontology_sales_quote_pipeline", args_schema=SalesPipelineArgs)
    def ontology_sales_quote_pipeline(
        branch: str = "ALL", status: str = "sans_reponse", limit: int = 10
    ) -> str:
        """Retrieve highest-value commercial quotes by status (e.g. sans_reponse, a_envoyer) with send-lag days."""
        res = orm.get_sales_quote_pipeline(branch=branch, status=status, limit=limit)
        return json.dumps([r.model_dump() for r in res], ensure_ascii=False)

    @tool("ontology_hr_workforce_summary", args_schema=HRWorkforceArgs)
    def ontology_hr_workforce_summary(branch: str = "ALL") -> str:
        """Query HR headcount, active vs exited staff, and technician capacity by branch and department (Safeguard zero-hire check)."""
        res = orm.get_hr_workforce_metrics(branch=branch)
        return json.dumps([r.model_dump() for r in res], ensure_ascii=False)

    @tool("ontology_traverse_graph", args_schema=GraphTraverseArgs)
    def ontology_traverse_graph(node_id: str, rel_type: str | None = None, limit: int = 20) -> str:
        """Traverse 1-hop typed edges in the DuckDB Company Brain graph_edge table for lineage and provenance."""
        res = orm.traverse_neighbors(node_id=node_id, rel_type=rel_type, limit=limit)
        return json.dumps([r.model_dump() for r in res], ensure_ascii=False)

    @tool("ontology_internal_kpis")
    def ontology_internal_kpis() -> str:
        """Compute deterministic Tier-0 internal metadata KPIs across Finance, Operations, Contracts, Inventory, HR, and Aircall."""
        return orm.get_internal_kpis().model_dump_json()

    @tool("ontology_payment_chasing_4_groups", args_schema=DebtorGroupsArgs)
    def ontology_payment_chasing_4_groups(branch: str = "ALL") -> str:
        """Segment overdue customers into Nisma's 4 Debtor Groups (Group 1 Auto-Remind, Group 2 Personal Call, Group 3 EMI Plan, Group 4 Human-Only Call) + Lyon credit limit breaches."""
        res = orm.get_debtor_4_groups_summary(branch=branch)
        return json.dumps([r.model_dump() for r in res], ensure_ascii=False)

    @tool("ontology_van_kit_and_stock_alerts")
    def ontology_van_kit_and_stock_alerts() -> str:
        """Return the data-driven Top-36 van parts kit and Dec 1-5 waiting jobs whose required part is already in warehouse stock."""
        return json.dumps(orm.get_van_kit_and_waiting_in_stock(), ensure_ascii=False, default=str)

    @tool("ontology_followup_sales_compliance")
    def ontology_followup_sales_compliance() -> str:
        """Surface F-gas legal leak-check opportunities (>5t CO2 eq), expired express contracts, and unsent quotes."""
        return json.dumps(orm.get_followup_sales_and_compliance(), ensure_ascii=False, default=str)

    @tool("ontology_price_job_deterministic", args_schema=DeterministicPriceArgs)
    def ontology_price_job_deterministic(
        branch: str = "PARIS",
        duration_min: int = 60,
        contract_tier: str = "NONE",
        part_refs: list[str] | None = None,
    ) -> str:
        """Compute exact Brévane invoice pricing from the 2026 rate card, contract coverage tier, and parts catalog (AI never invents prices)."""
        return orm.compute_deterministic_job_price(
            branch=branch,
            duration_min=duration_min,
            contract_tier=contract_tier,
            part_refs=part_refs or [],
        ).model_dump_json()

    @tool("ontology_fused_client_master", args_schema=ClientGraphArgs)
    def ontology_fused_client_master(client_query: str, branch: str = "ALL", limit: int = 5) -> str:
        """Resolve any Paris (CLI-), Lyon (411LY), BRV- master ID, or client name to the deduplicated Fused CRM Master + crosswalk."""
        res = orm.get_fused_client_master(query=client_query, limit=limit)
        return json.dumps([r.model_dump() for r in res], ensure_ascii=False)

    return [
        ontology_client_360,
        ontology_fused_client_master,
        ontology_payment_chasing_queue,
        ontology_payment_chasing_4_groups,
        ontology_technician_dispatch_brief,
        ontology_van_kit_and_stock_alerts,
        ontology_sales_quote_pipeline,
        ontology_followup_sales_compliance,
        ontology_hr_workforce_summary,
        ontology_traverse_graph,
        ontology_price_job_deterministic,
        ontology_internal_kpis,
    ]


def export_tool_descriptions_json(tools: list[BaseTool], out_path: Path | str) -> list[dict[str, Any]]:
    """Export machine-readable JSON Schema tool descriptions for LangChain / Vertex AI / MCP registration."""
    catalog: list[dict[str, Any]] = []
    for t in tools:
        schema = t.args_schema.model_json_schema() if t.args_schema is not None else {"type": "object", "properties": {}}
        catalog.append(
            {
                "name": t.name,
                "description": t.description,
                "read_only": True,
                "tier": "tier_0_duckdb_ontology",
                "parameters_json_schema": schema,
            }
        )
    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(catalog, indent=2, ensure_ascii=False), encoding="utf-8")
    return catalog
