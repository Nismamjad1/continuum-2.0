from __future__ import annotations

import json
import os
import sqlite3
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


class PersistenceStore(ABC):
    """Cheap, swappable persistence layer for Living Memory overrides & immutable Audit logs.

    - Localhost dev: LocalSQLitePersistence (zero cost, instant reset)
    - GCP Cloud Run: FirestorePersistence (Firebase/Firestore Native Free Tier: 1 GiB, 50k reads/day)
    """

    @abstractmethod
    def save_override(self, record: dict[str, Any]) -> dict[str, Any]: ...

    @abstractmethod
    def get_overrides(self, canonical_id: str) -> dict[str, Any]: ...

    @abstractmethod
    def append_audit(self, record: dict[str, Any]) -> dict[str, Any]: ...

    @abstractmethod
    def list_audits(self, limit: int = 50) -> list[dict[str, Any]]: ...

    @abstractmethod
    def reset(self) -> None: ...


class LocalSQLitePersistence(PersistenceStore):
    def __init__(self, db_path: str = ".local_state/brevane_v01.sqlite") -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS memory_overrides (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                canonical_id TEXT NOT NULL,
                field TEXT NOT NULL,
                corrected_value_json TEXT NOT NULL,
                corrected_by TEXT NOT NULL,
                reason TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        self.conn.execute(
            """
            CREATE TABLE IF NOT EXISTS audit_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        self.conn.commit()

    def save_override(self, record: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        self.conn.execute(
            """
            INSERT INTO memory_overrides
            (canonical_id, field, corrected_value_json, corrected_by, reason, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                record["canonical_id"],
                record["field"],
                json.dumps(record["corrected_value"]),
                record["corrected_by"],
                record["reason"],
                now,
            ),
        )
        self.conn.commit()
        return {**record, "created_at": now, "persistence": "sqlite"}

    def get_overrides(self, canonical_id: str) -> dict[str, Any]:
        rows = self.conn.execute(
            "SELECT field, corrected_value_json FROM memory_overrides WHERE canonical_id = ? ORDER BY id ASC",
            (canonical_id,),
        ).fetchall()
        return {field: json.loads(val_json) for field, val_json in rows}

    def append_audit(self, record: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        enriched = {**record, "logged_at": now, "persistence": "sqlite"}
        self.conn.execute(
            "INSERT INTO audit_events (request_id, payload_json, created_at) VALUES (?, ?, ?)",
            (record.get("request_id", ""), json.dumps(enriched, ensure_ascii=False), now),
        )
        self.conn.commit()
        return enriched

    def list_audits(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT payload_json FROM audit_events ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
        return [json.loads(r[0]) for r in rows]

    def reset(self) -> None:
        self.conn.execute("DELETE FROM memory_overrides")
        self.conn.execute("DELETE FROM audit_events")
        self.conn.commit()


class FirestorePersistence(PersistenceStore):
    """Serverless Google Cloud Firestore (Firebase) persistence for Cloud Run."""

    def __init__(self, project_id: str | None = None, database_id: str | None = None) -> None:
        from google.cloud import firestore

        self.project_id = project_id or os.getenv("GCP_PROJECT_ID", "")
        self.database_id = database_id or os.getenv("FIRESTORE_DATABASE", "(default)")
        self.client = firestore.Client(project=self.project_id or None, database=self.database_id)
        self.overrides_col = self.client.collection("brevane_memory_overrides")
        self.audits_col = self.client.collection("brevane_audit_events")

    def save_override(self, record: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        payload = {**record, "created_at": now, "persistence": "firestore"}
        self.overrides_col.add(payload)
        return payload

    def get_overrides(self, canonical_id: str) -> dict[str, Any]:
        docs = self.overrides_col.where("canonical_id", "==", canonical_id).stream()
        items = sorted((d.to_dict() for d in docs), key=lambda x: x.get("created_at", ""))
        return {item["field"]: item["corrected_value"] for item in items}

    def append_audit(self, record: dict[str, Any]) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        payload = {**record, "logged_at": now, "persistence": "firestore"}
        self.audits_col.add(payload)
        return payload

    def list_audits(self, limit: int = 50) -> list[dict[str, Any]]:
        from google.cloud import firestore

        docs = (
            self.audits_col.order_by("logged_at", direction=firestore.Query.DESCENDING)
            .limit(limit)
            .stream()
        )
        return [d.to_dict() for d in docs]

    def reset(self) -> None:
        for col in (self.overrides_col, self.audits_col):
            for doc in col.stream():
                doc.reference.delete()


def build_persistence_store() -> PersistenceStore:
    backend = os.getenv("PERSISTENCE_BACKEND", "sqlite").lower()
    if backend == "firestore":
        try:
            return FirestorePersistence()
        except Exception:
            # Graceful fallback to SQLite if Firestore API isn't enabled yet
            return LocalSQLitePersistence()
    return LocalSQLitePersistence(
        db_path=os.getenv("LOCAL_SQLITE_PATH", ".local_state/brevane_v01.sqlite")
    )
