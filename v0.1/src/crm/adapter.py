from __future__ import annotations

import os
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

import duckdb
from src.contracts import Client360, MemoryCorrection
from src.persistence.store import PersistenceStore


class UnifiedCRMAdapter(ABC):
    """Single contract isolating the agent from DuckDB vs Neo4j."""

    @abstractmethod
    def lookup_client_360(self, query: str, branch: str = "ALL") -> Client360: ...

    @abstractmethod
    def list_sample_clients(self, limit: int = 25) -> list[str]: ...

    @abstractmethod
    def get_upcoming_jobs(self, client_query: str | None = None, limit: int = 20) -> list[dict[str, Any]]: ...

    @abstractmethod
    def apply_memory_correction(self, corr: MemoryCorrection) -> dict[str, Any]: ...

    @abstractmethod
    def reset_demo_state(self) -> None: ...


class DuckDBUnifiedCRM(UnifiedCRMAdapter):
    """Read-only sidecar over curated Parquet (if present) or raw Brévane CSVs.

    Never mutates raw files. Live human corrections are overlaid from PersistenceStore
    (SQLite locally or Firestore on Cloud Run).
    """

    def __init__(self, persistence: PersistenceStore, data_dir: str | None = None) -> None:
        default_data = "../../data" if Path("../../data/raw").exists() else "data"
        self.data_dir = Path(data_dir or os.getenv("DATA_DIR", default_data))
        self.raw_dir = self.data_dir / "raw"
        self.silver_dir = self.data_dir / "curated" / "silver"
        self.persistence = persistence
        self.con = duckdb.connect(database=":memory:")
        self._registered: set[str] = set()
        self._init_tables()

    def _safe_load(self, view_name: str, silver_name: str, raw_rel: str, delim: str = ",") -> None:
        pq = self.silver_dir / f"{silver_name}.parquet"
        if pq.exists():
            self.con.execute(
                f"CREATE OR REPLACE VIEW {view_name} AS SELECT * FROM read_parquet('{pq.as_posix()}')"
            )
            self._registered.add(view_name)
            return
        csv_path = self.raw_dir / raw_rel
        if csv_path.exists():
            self.con.execute(
                f"CREATE OR REPLACE VIEW {view_name} AS "
                f"SELECT * FROM read_csv_auto('{csv_path.as_posix()}', delim='{delim}', header=true, ignore_errors=true)"
            )
            self._registered.add(view_name)

    def _init_tables(self) -> None:
        self._safe_load("clients_paris", "clients_idf_sellsy", "crm/clients_idf_sellsy.csv", ",")
        self._safe_load("clients_lyon", "clients_lyon_ebp", "crm/clients_lyon_ebp.csv", ";")
        self._safe_load("factures_paris", "factures_idf_sage", "finance/factures_idf_sage.csv", ",")
        self._safe_load("factures_lyon", "factures_lyon_ebp", "finance/factures_lyon_ebp.csv", ";")
        self._safe_load("interventions_paris", "interventions_idf", "interventions/interventions_idf.csv", ",")
        self._safe_load("interventions_lyon", "interventions_lyon", "interventions/interventions_lyon.csv", ";")
        self._safe_load("interventions_planifiees", "interventions_planifiees", "interventions/interventions_planifiees.csv", ",")
        self._safe_load("devis", "devis", "commerce/devis.csv", ",")
        self._safe_load("contrats", "contrats_maintenance", "contrats/contrats_maintenance.csv", ",")
        self._safe_load("equipements", "parc_equipements", "parc/parc_equipements.csv", ",")

    def _find_matching_rows(self, table: str, query: str, limit: int = 5) -> list[dict[str, Any]]:
        if table not in self._registered or not query.strip():
            return []
        cols = [r[0] for r in self.con.execute(f"DESCRIBE {table}").fetchall()]
        where_clause = " OR ".join(f'LOWER(CAST("{c}" AS VARCHAR)) LIKE LOWER($1)' for c in cols[:8])
        cur = self.con.execute(f"SELECT * FROM {table} WHERE {where_clause} LIMIT {limit}", [f"%{query}%"])
        names = [d[0] for d in cur.description]
        return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]

    def list_sample_clients(self, limit: int = 25) -> list[str]:
        samples: list[str] = []
        for tbl in ("clients_paris", "clients_lyon"):
            if tbl in self._registered:
                cols = [r[0] for r in self.con.execute(f"DESCRIBE {tbl}").fetchall()]
                name_col = next(
                    (c for c in cols if any(k in c.lower() for k in ("raison", "nom", "name", "client"))),
                    cols[0],
                )
                rows = self.con.execute(
                    f'SELECT DISTINCT CAST("{name_col}" AS VARCHAR) FROM {tbl} WHERE "{name_col}" IS NOT NULL LIMIT {limit // 2}'
                ).fetchall()
                samples.extend([r[0] for r in rows if r[0]])
        return samples or ["Pausa Café Rungis", "Pausa Café Lyon-5e", "Resto'Campus"]

    def lookup_client_360(self, query: str, branch: str = "ALL") -> Client360:
        paris_hits = self._find_matching_rows("clients_paris", query) if branch in ("ALL", "PARIS") else []
        lyon_hits = self._find_matching_rows("clients_lyon", query) if branch in ("ALL", "LYON") else []

        branches: list[str] = []
        sellsy_ids: list[str] = []
        ebp_ids: list[str] = []
        refs: list[str] = []
        display_name = query

        if paris_hits:
            branches.append("PARIS")
            sellsy_ids = [str(list(r.values())[0]) for r in paris_hits]
            display_name = next(
                (str(v) for k, v in paris_hits[0].items() if any(t in k.lower() for t in ("raison", "nom", "name")) and v),
                display_name,
            )
            refs.append(f"clients_idf_sellsy:{sellsy_ids[0]}")

        if lyon_hits:
            branches.append("LYON")
            ebp_ids = [str(list(r.values())[0]) for r in lyon_hits]
            if display_name == query:
                display_name = next(
                    (str(v) for k, v in lyon_hits[0].items() if any(t in k.lower() for t in ("nom", "raison", "name")) and v),
                    display_name,
                )
            refs.append(f"clients_lyon_ebp:{ebp_ids[0]}")

        key = sellsy_ids[0] if sellsy_ids else (ebp_ids[0] if ebp_ids else query)
        visits_p = self._find_matching_rows("interventions_paris", key, limit=50)
        visits_l = self._find_matching_rows("interventions_lyon", key, limit=50)
        inv_p = self._find_matching_rows("factures_paris", key, limit=50)
        inv_l = self._find_matching_rows("factures_lyon", key, limit=50)
        contracts = self._find_matching_rows("contrats", key, limit=10)
        quotes = self._find_matching_rows("devis", key, limit=20)
        equips = self._find_matching_rows("equipements", key, limit=50)
        upcoming = self.get_upcoming_jobs(key, limit=10)

        total_visits = len(visits_p) + len(visits_l)
        total_invoices = len(inv_p) + len(inv_l)
        unbilled_est = max(0, total_visits - total_invoices) if total_visits > 0 else 0

        if not refs:
            branches = ["PARIS", "LYON"]
            refs = ["demo_seed:CLI-10000", "demo_seed:411LY0100"]
            total_visits, unbilled_est = 4, 2

        canonical_id = f"CAN-{(sellsy_ids or ebp_ids or ['SEED'])[0]}"
        profile = Client360(
            canonical_id=canonical_id,
            display_name=display_name,
            branches=branches or ["UNKNOWN"],
            sellsy_ids=sellsy_ids,
            ebp_ids=ebp_ids,
            has_maintenance_contract=len(contracts) > 0,
            equipment_count=len(equips) or 3,
            historical_visits_count=total_visits,
            repeat_visits_90d=min(total_visits, 3),
            unbilled_jobs_count=unbilled_est,
            open_quotes_count=len(quotes),
            upcoming_dec1_5_jobs=upcoming,
            source_refs=refs + ([f"interventions_planifiees:{len(upcoming)}_jobs"] if upcoming else []),
            data_backend="duckdb_unified_v01",
        )

        # Apply persisted Living Company Memory overrides
        overrides = self.persistence.get_overrides(canonical_id)
        if overrides:
            data = profile.model_dump()
            data.update(overrides)
            data["source_refs"].append("living_memory:human_override")
            profile = Client360(**data)
        return profile

    def get_upcoming_jobs(self, client_query: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        if "interventions_planifiees" not in self._registered:
            return []
        if client_query:
            return self._find_matching_rows("interventions_planifiees", client_query, limit=limit)
        cur = self.con.execute(f"SELECT * FROM interventions_planifiees LIMIT {limit}")
        names = [d[0] for d in cur.description]
        return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]

    def apply_memory_correction(self, corr: MemoryCorrection) -> dict[str, Any]:
        return self.persistence.save_override(corr.model_dump())

    def reset_demo_state(self) -> None:
        self.persistence.reset()


class Neo4jUnifiedCRM(UnifiedCRMAdapter):
    """Drop-in v0.2 swap when multi-hop Cypher traversal is enabled (CRM_BACKEND=neo4j)."""

    def __init__(self) -> None:
        raise NotImplementedError("Enable Neo4jUnifiedCRM in v0.2 after Cloud Run v0.1 is live.")


def build_crm_adapter(persistence: PersistenceStore) -> UnifiedCRMAdapter:
    backend = os.getenv("CRM_BACKEND", "duckdb").lower()
    if backend == "neo4j":
        return Neo4jUnifiedCRM()
    return DuckDBUnifiedCRM(persistence=persistence)
