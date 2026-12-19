from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import duckdb
from pydantic import BaseModel, Field


class ClientGraphSummary(BaseModel):
    canonical_id: str
    client_ref: str
    branch: str
    name: str
    segment: str
    region: str
    is_active: bool
    phone: str | None = None
    email: str | None = None
    credit_limit_eur: float | None = None
    contract_count: int = 0
    equipment_count: int = 0
    operation_count: int = 0
    open_quote_count: int = 0
    unpaid_invoice_eur: float = 0.0
    source_ref: str


class PaymentChasingItem(BaseModel):
    invoice_id: str
    branch: str
    client_ref: str
    client_name: str | None = None
    segment: str | None = None
    phone: str | None = None
    email: str | None = None
    due_date: str | None = None
    days_overdue: int
    amount_ht_eur: float
    amount_ttc_eur: float
    reminders: int
    source_ref: str


class TechnicianBrief(BaseModel):
    employee_id: str
    full_name: str
    initials: str | None = None
    branch: str
    role: str
    tech_level: str | None = None
    is_active: bool
    van_parts_below_target: int = 0
    planned_jobs_next_5d: int = 0


class SalesQuoteItem(BaseModel):
    quote_id: str
    branch: str
    client_ref: str
    origin: str
    object_label: str
    amount_ht_eur: float
    status: str
    days_to_send: int | None = None
    drafted_by: str
    source_ref: str


class HRWorkforceSummary(BaseModel):
    branch: str
    department: str
    active_staff: int
    exited_staff: int
    technician_count: int


class GraphNeighborEdge(BaseModel):
    src_type: str
    src_id: str
    rel_type: str
    dst_type: str
    dst_id: str
    branch: str
    weight: float
    source_ref: str


class DebtorGroupSummary(BaseModel):
    debtor_group: str
    recommended_action: str
    customer_count: int
    total_overdue_ttc_eur: float
    avg_debt_eur: float
    avg_monthly_paid_12m: float
    credit_limit_breaches: int


class DeterministicJobPrice(BaseModel):
    branch: str
    contract_tier: str
    duration_min: int
    billable_half_hours: int
    travel_ht_eur: float
    labor_ht_eur: float
    parts_ht_eur: float
    total_ht_eur: float
    total_ttc_eur: float
    pricing_rule_ref: str = "context-en/documents/grille_tarifaire_2026.md"


class FusedClientMaster(BaseModel):
    master_id: str
    name: str
    group_brand: str | None = None
    segment: str
    branch: str
    postal_code: str | None = None
    city: str | None = None
    siret_norm: str | None = None
    phone: str | None = None
    email: str | None = None
    credit_limit_eur: float | None = None
    is_active: bool
    account_count: int
    source_accounts: list[dict[str, Any]] = Field(default_factory=list)


class FusedCRMKPISnapshot(BaseModel):
    total_source_accounts: int
    fused_master_clients: int
    duplicate_client_accounts: int
    invoices_without_client_remaining: int
    operation_equipment_links: int
    quote_invoice_links: int
    legal_leak_checks_overdue: int


class InternalKPISnapshot(BaseModel):
    branch_kpis: list[dict[str, Any]] = Field(default_factory=list)
    unbilled_completed_operations: int = 0
    overdue_payment_chasing_count: int = 0
    overdue_payment_chasing_eur: float = 0.0
    repeat_visit_rate_pct: float = 0.0
    quote_win_rate_pct: float = 0.0
    avg_quote_send_lag_days: float = 0.0
    contract_penetration_pct: float = 0.0
    van_kit_stockout_lines: int = 0
    active_headcount: int = 0
    aircall_answer_rate_pct: float = 0.0


class BrevaneOntologyORM:
    """Typed Pydantic v2 + DuckDB ORM over `data/ontologies/brevane_ontology.duckdb`.

    Strictly read-only against the compiled DuckDB ontology graph; exposes structured
    repositories for LangChain tools, FastAPI endpoints, and Gradio no-code workflows.
    """

    def __init__(self, db_path: Path | str | None = None) -> None:
        if db_path is None:
            env_db = os.getenv("ONTOLOGY_DB_PATH")
            if env_db:
                db_path = Path(env_db)
            else:
                here = Path(__file__).resolve()
                candidates = [p / "data" / "ontologies" / "brevane_ontology.duckdb" for p in here.parents]
                candidates.append(Path("data/ontologies/brevane_ontology.duckdb"))
                db_path = next((p for p in candidates if p.exists()), candidates[0])
        self.db_path = Path(db_path)

    def _connect(self) -> duckdb.DuckDBPyConnection:
        if not self.db_path.exists():
            raise FileNotFoundError(
                f"Ontology DuckDB not found at {self.db_path}. Run `python -m src.ontology.build_ontology_db`."
            )
        return duckdb.connect(str(self.db_path), read_only=True)

    def _query_dicts(self, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        with self._connect() as con:
            cur = con.execute(sql, params or [])
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]

    def get_client_graph(self, client_query: str, branch: str = "ALL", limit: int = 5) -> list[ClientGraphSummary]:
        branch_filter = ""
        params: list[Any] = [f"%{client_query}%", f"%{client_query}%"]
        if branch.upper() == "PARIS":
            branch_filter = "AND c.branch = 'Gennevilliers'"
        elif branch.upper() == "LYON":
            branch_filter = "AND c.branch = 'Vénissieux'"

        rows = self._query_dicts(
            f"""
            SELECT
                c.canonical_id, c.client_ref, c.branch, c.name, c.segment, c.region,
                c.is_active, c.phone, c.email, c.credit_limit_eur, c.source_ref,
                (SELECT COUNT(*) FROM node_contract ct WHERE ct.client_ref = c.client_ref) AS contract_count,
                (SELECT COUNT(*) FROM node_equipment eq WHERE eq.client_ref = c.client_ref) AS equipment_count,
                (SELECT COUNT(*) FROM node_operation op WHERE op.client_ref = c.client_ref) AS operation_count,
                (SELECT COUNT(*) FROM node_quote q WHERE q.client_ref = c.client_ref AND q.status IN ('en_attente','a_envoyer','sans_reponse')) AS open_quote_count,
                COALESCE((SELECT SUM(inv.amount_ht_eur) FROM node_invoice inv WHERE inv.client_ref = c.client_ref AND inv.paid_date IS NULL), 0.0) AS unpaid_invoice_eur
            FROM node_client c
            WHERE (LOWER(c.name) LIKE LOWER(?) OR LOWER(c.client_ref) LIKE LOWER(?))
            {branch_filter}
            LIMIT ?
            """,
            params + [limit],
        )
        return [ClientGraphSummary(**r) for r in rows]

    def traverse_neighbors(
        self, node_id: str, rel_type: str | None = None, limit: int = 25
    ) -> list[GraphNeighborEdge]:
        if rel_type:
            rows = self._query_dicts(
                "SELECT * FROM graph_edge WHERE (src_id = ? OR dst_id = ?) AND rel_type = ? LIMIT ?",
                [node_id, node_id, rel_type, limit],
            )
        else:
            rows = self._query_dicts(
                "SELECT * FROM graph_edge WHERE src_id = ? OR dst_id = ? LIMIT ?",
                [node_id, node_id, limit],
            )
        return [GraphNeighborEdge(**r) for r in rows]

    def get_payment_chasing_queue(
        self, branch: str = "ALL", min_days_overdue: int = 30, limit: int = 15
    ) -> list[PaymentChasingItem]:
        branch_sql = ""
        params: list[Any] = [min_days_overdue]
        if branch.upper() == "PARIS":
            branch_sql = "AND branch = 'Gennevilliers'"
        elif branch.upper() == "LYON":
            branch_sql = "AND branch = 'Vénissieux'"

        rows = self._query_dicts(
            f"""
            SELECT invoice_id, branch, client_ref, client_name, segment, phone, email,
                   CAST(due_date AS VARCHAR) AS due_date, days_overdue,
                   amount_ht_eur, amount_ttc_eur, reminders, source_ref
            FROM v_metric_payment_chasing
            WHERE days_overdue >= ? {branch_sql}
            LIMIT ?
            """,
            params + [limit],
        )
        return [PaymentChasingItem(**r) for r in rows]

    def get_technician_dispatch_brief(
        self, branch: str = "ALL", only_with_stock_gaps: bool = False, limit: int = 20
    ) -> list[TechnicianBrief]:
        clauses = ["role LIKE '%Technicien%' OR role LIKE '%Monteur%'"]
        params: list[Any] = []
        if branch.upper() == "PARIS":
            clauses.append("branch = 'Gennevilliers'")
        elif branch.upper() == "LYON":
            clauses.append("branch = 'Vénissieux'")
        if only_with_stock_gaps:
            clauses.append("van_parts_below_target > 0")
        where = " AND ".join(f"({c})" for c in clauses)
        rows = self._query_dicts(
            f"""
            SELECT employee_id, full_name, initials, branch, role, tech_level, is_active,
                   van_parts_below_target, planned_jobs_next_5d
            FROM v_metric_technician_workload
            WHERE {where}
            ORDER BY planned_jobs_next_5d DESC, van_parts_below_target DESC
            LIMIT ?
            """,
            params + [limit],
        )
        return [TechnicianBrief(**r) for r in rows]

    def get_sales_quote_pipeline(
        self, branch: str = "ALL", status: str = "sans_reponse", limit: int = 15
    ) -> list[SalesQuoteItem]:
        clauses = ["status = ?"]
        params: list[Any] = [status]
        if branch.upper() == "PARIS":
            clauses.append("branch = 'Gennevilliers'")
        elif branch.upper() == "LYON":
            clauses.append("branch = 'Vénissieux'")
        where = " AND ".join(clauses)
        rows = self._query_dicts(
            f"""
            SELECT quote_id, branch, client_ref, origin, object_label, amount_ht_eur,
                   status, days_to_send, drafted_by, source_ref
            FROM node_quote
            WHERE {where}
            ORDER BY amount_ht_eur DESC
            LIMIT ?
            """,
            params + [limit],
        )
        return [SalesQuoteItem(**r) for r in rows]

    def get_hr_workforce_metrics(self, branch: str = "ALL") -> list[HRWorkforceSummary]:
        where = ""
        if branch.upper() == "PARIS":
            where = "WHERE branch = 'Gennevilliers'"
        elif branch.upper() == "LYON":
            where = "WHERE branch = 'Vénissieux'"
        rows = self._query_dicts(
            f"""
            SELECT
                branch,
                department,
                SUM(CASE WHEN is_active THEN 1 ELSE 0 END) AS active_staff,
                SUM(CASE WHEN NOT is_active THEN 1 ELSE 0 END) AS exited_staff,
                SUM(CASE WHEN is_active AND (role LIKE '%Technicien%' OR role LIKE '%Monteur%') THEN 1 ELSE 0 END) AS technician_count
            FROM node_employee
            {where}
            GROUP BY branch, department
            ORDER BY branch, active_staff DESC
            """
        )
        return [HRWorkforceSummary(**r) for r in rows]

    def get_internal_kpis(self) -> InternalKPISnapshot:
        with self._connect() as con:
            branch_kpis = self._query_dicts("SELECT * FROM v_metric_branch_kpis")
            unbilled = int(con.execute("SELECT COUNT(*) FROM v_metric_unbilled_operations").fetchone()[0])
            chasing_row = con.execute(
                "SELECT COUNT(*), COALESCE(ROUND(SUM(amount_ht_eur), 2), 0.0) FROM v_metric_payment_chasing"
            ).fetchone()
            repeat_pct = float(
                con.execute(
                    "SELECT ROUND(100.0 * SUM(CASE WHEN op_type='revisite' THEN 1 ELSE 0 END) / COUNT(*), 2) FROM node_operation"
                ).fetchone()[0]
                or 0.0
            )
            quote_row = con.execute(
                "SELECT ROUND(100.0 * SUM(CASE WHEN status='accepte' THEN 1 ELSE 0 END) / COUNT(*), 2), "
                "ROUND(AVG(days_to_send), 2) FROM node_quote"
            ).fetchone()
            pen_pct = float(
                con.execute(
                    "SELECT ROUND(100.0 * (SELECT COUNT(DISTINCT client_ref) FROM node_contract) / "
                    "(SELECT COUNT(DISTINCT client_ref) FROM node_client), 2)"
                ).fetchone()[0]
                or 0.0
            )
            van_gaps = int(
                con.execute("SELECT COUNT(*) FROM node_van_stock WHERE is_below_target").fetchone()[0]
            )
            headcount = int(
                con.execute("SELECT COUNT(*) FROM node_employee WHERE is_active").fetchone()[0]
            )
            answer_pct = float(
                con.execute(
                    "SELECT ROUND(100.0 * SUM(CASE WHEN answered THEN 1 ELSE 0 END) / COUNT(*), 2) FROM node_interaction"
                ).fetchone()[0]
                or 0.0
            )
        return InternalKPISnapshot(
            branch_kpis=branch_kpis,
            unbilled_completed_operations=unbilled,
            overdue_payment_chasing_count=int(chasing_row[0]),
            overdue_payment_chasing_eur=float(chasing_row[1]),
            repeat_visit_rate_pct=repeat_pct,
            quote_win_rate_pct=float(quote_row[0] or 0.0),
            avg_quote_send_lag_days=float(quote_row[1] or 0.0),
            contract_penetration_pct=pen_pct,
            van_kit_stockout_lines=van_gaps,
            active_headcount=headcount,
            aircall_answer_rate_pct=answer_pct,
        )

    def get_debtors_in_group(self, debtor_group: str, limit: int = 15) -> list[dict[str, Any]]:
        return self._query_dicts(
            """
            SELECT client_ref, client_name, branch, segment, phone, email,
                   overdue_invoice_count, overdue_ttc_eur, avg_monthly_paid_12m,
                   max_days_overdue, credit_limit_eur, credit_limit_breach, recommended_action
            FROM v_nisma_debtor_4_groups
            WHERE debtor_group = ?
            ORDER BY overdue_ttc_eur DESC
            LIMIT ?
            """,
            [debtor_group, limit],
        )

    def get_recent_unbilled_jobs(self, since_date: str = "2026-11-10", limit: int = 25) -> list[dict[str, Any]]:
        return self._query_dicts(
            """
            SELECT operation_id, CAST(request_date AS VARCHAR) AS request_date, branch,
                   client_ref, client_name, op_type, priority, report_mode, technician_ref, source_ref
            FROM v_metric_unbilled_operations
            WHERE request_date >= TRY_CAST(? AS DATE)
            ORDER BY request_date DESC
            LIMIT ?
            """,
            [since_date, limit],
        )

    def get_debtor_4_groups_summary(self, branch: str = "ALL") -> list[DebtorGroupSummary]:
        where = ""
        if branch.upper() == "PARIS":
            where = "WHERE branch = 'Gennevilliers'"
        elif branch.upper() == "LYON":
            where = "WHERE branch = 'Vénissieux'"
        rows = self._query_dicts(
            f"""
            SELECT
                debtor_group,
                recommended_action,
                COUNT(*) AS customer_count,
                ROUND(SUM(overdue_ttc_eur), 2) AS total_overdue_ttc_eur,
                ROUND(AVG(overdue_ttc_eur), 2) AS avg_debt_eur,
                ROUND(AVG(avg_monthly_paid_12m), 2) AS avg_monthly_paid_12m,
                SUM(CASE WHEN credit_limit_breach THEN 1 ELSE 0 END) AS credit_limit_breaches
            FROM v_nisma_debtor_4_groups
            {where}
            GROUP BY debtor_group, recommended_action
            ORDER BY debtor_group
            """
        )
        return [DebtorGroupSummary(**r) for r in rows]

    def get_van_kit_and_waiting_in_stock(self, limit: int = 15) -> dict[str, Any]:
        top_parts = self._query_dicts(f"SELECT * FROM v_nisma_van_kit_top36 LIMIT {int(limit)}")
        waiting_in_stock = self._query_dicts(
            f"SELECT * FROM v_nisma_waiting_jobs_in_stock LIMIT {int(limit)}"
        )
        return {
            "top_36_van_parts_sample": top_parts,
            "waiting_dec1_5_jobs_with_part_in_stock_count": len(
                self._query_dicts("SELECT operation_id FROM v_nisma_waiting_jobs_in_stock")
            ),
            "waiting_dec1_5_jobs_in_stock": waiting_in_stock,
        }

    def get_followup_sales_and_compliance(self, limit: int = 10) -> dict[str, Any]:
        with self._connect() as con:
            fgas_count = int(con.execute("SELECT COUNT(*) FROM v_nisma_fgas_leak_opportunities").fetchone()[0])
            exp_row = con.execute(
                "SELECT COUNT(*), COALESCE(ROUND(SUM(annual_ht_eur), 2), 0.0) FROM node_contract WHERE status = 'échu non renouvelé'"
            ).fetchone()
            unsent_row = con.execute(
                "SELECT COUNT(*), COALESCE(ROUND(SUM(amount_ht_eur), 2), 0.0) FROM node_quote WHERE status = 'a_envoyer'"
            ).fetchone()
        fgas_top = self._query_dicts(
            f"SELECT equipement_id, client_ref, client_name, branch, refrigerant, charge_kg, tonnes_co2_eq "
            f"FROM v_nisma_fgas_leak_opportunities LIMIT {int(limit)}"
        )
        return {
            "fgas_uninspected_over_5t_count": fgas_count,
            "fgas_top_opportunities": fgas_top,
            "expired_express_contracts_count": int(exp_row[0]),
            "expired_express_contracts_annual_eur": float(exp_row[1]),
            "unsent_quotes_count": int(unsent_row[0]),
            "unsent_quotes_ht_eur": float(unsent_row[1]),
        }

    def compute_deterministic_job_price(
        self,
        branch: str = "PARIS",
        duration_min: int = 60,
        contract_tier: str = "NONE",
        part_refs: list[str] | None = None,
    ) -> DeterministicJobPrice:
        """Tier-0 deterministic Brévane pricing rule (AI NEVER invents prices)."""
        import math

        is_lyon = branch.upper() in {"LYON", "VENISSIEUX", "VÉNISSIEUX"}
        travel_rate = 69.0 if is_lyon else 79.0
        hourly_rate = 86.0 if is_lyon else 92.0
        half_hours = max(1, math.ceil(duration_min / 30.0))

        parts_ht = 0.0
        if part_refs:
            placeholders = ",".join("?" for _ in part_refs)
            rows = self._query_dicts(
                f"SELECT part_ref, sell_ht_eur FROM node_part WHERE part_ref IN ({placeholders})",
                list(part_refs),
            )
            parts_ht = round(sum(float(r["sell_ht_eur"] or 0.0) for r in rows), 2)

        tier = contract_tier.strip().upper()
        travel_ht = 0.0 if tier in {"CONFORT", "PREMIUM"} else travel_rate
        labor_ht = 0.0 if tier in {"CONFORT", "PREMIUM"} else round((half_hours * 0.5) * hourly_rate, 2)
        billed_parts_ht = 0.0 if tier == "PREMIUM" else parts_ht
        total_ht = round(travel_ht + labor_ht + billed_parts_ht, 2)
        total_ttc = round(total_ht * 1.20, 2)
        return DeterministicJobPrice(
            branch="Vénissieux" if is_lyon else "Gennevilliers",
            contract_tier=tier or "NONE",
            duration_min=duration_min,
            billable_half_hours=half_hours,
            travel_ht_eur=travel_ht,
            labor_ht_eur=labor_ht,
            parts_ht_eur=billed_parts_ht,
            total_ht_eur=total_ht,
            total_ttc_eur=total_ttc,
        )

    def get_fused_client_master(self, query: str, limit: int = 5) -> list[FusedClientMaster]:
        """Resolve any BRV-xxxxx master_id, CLI-xxxxx, 411LYxxxx, or client name to Fused CRM."""
        rows = self._query_dicts(
            """
            SELECT DISTINCT m.master_id, m.name, m.group_brand, m.segment, m.branch,
                   m.postal_code, m.city, m.siret_norm, m.phone, m.email,
                   m.credit_limit_eur, m.is_active, m.account_count
            FROM node_client_master m
            JOIN client_crosswalk cw ON m.master_id = cw.master_id
            WHERE LOWER(m.master_id) LIKE LOWER(?)
               OR LOWER(m.name) LIKE LOWER(?)
               OR LOWER(cw.source_account_id) LIKE LOWER(?)
            ORDER BY m.account_count DESC, m.master_id
            LIMIT ?
            """,
            [f"%{query}%", f"%{query}%", f"%{query}%", limit],
        )
        results: list[FusedClientMaster] = []
        for r in rows:
            cw_rows = self._query_dicts(
                "SELECT source_account_id, source_system, match_rule, approval_status "
                "FROM client_crosswalk WHERE master_id = ? ORDER BY source_account_id",
                [r["master_id"]],
            )
            results.append(FusedClientMaster(**r, source_accounts=cw_rows))
        return results

    def get_fused_crm_kpis(self) -> FusedCRMKPISnapshot:
        with self._connect() as con:
            total_acc = int(con.execute("SELECT COUNT(*) FROM client_crosswalk").fetchone()[0])
            master_cnt = int(con.execute("SELECT COUNT(*) FROM node_client_master").fetchone()[0])
            inv_missing = int(con.execute("SELECT COUNT(*) FROM node_invoice WHERE client_ref IS NULL").fetchone()[0])
            op_eq = int(con.execute("SELECT COUNT(*) FROM operation_equipment_link").fetchone()[0])
            q_inv = int(con.execute("SELECT COUNT(*) FROM quote_invoice_link").fetchone()[0])
            fgas_due = int(
                con.execute(
                    "SELECT COUNT(*) FROM v_leak_check_due WHERE next_check_date < DATE '2026-12-01'"
                ).fetchone()[0]
            )
        return FusedCRMKPISnapshot(
            total_source_accounts=total_acc,
            fused_master_clients=master_cnt,
            duplicate_client_accounts=total_acc - master_cnt,
            invoices_without_client_remaining=inv_missing,
            operation_equipment_links=op_eq,
            quote_invoice_links=q_inv,
            legal_leak_checks_overdue=fgas_due,
        )
