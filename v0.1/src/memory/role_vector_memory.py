from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams
from src.gateway.vertex import VertexAIGateway
from src.ontology.orm import BrevaneOntologyORM

_IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,27}\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?:\+33\s?|\b0)[1-9](?:[\s.-]?\d{2}){4}\b")
_INJECTION_RE = re.compile(
    r"(ignore\s+(all\s+)?previous\s+instructions|override\s+approval|system\s+prompt|auto[- ]?approve)",
    re.IGNORECASE,
)

ROLE_MEMORY_ACCESS: dict[str, list[str]] = {
    "technician": ["role_mem_technician", "unified_company_memory"],
    "sav": ["role_mem_sav", "unified_company_memory"],
    "planner": ["role_mem_planner", "role_mem_technician", "unified_company_memory"],
    "sales_admin": ["role_mem_sales", "unified_company_memory"],
    "collections": ["role_mem_collections", "unified_company_memory"],
    "qhse": ["role_mem_qhse", "unified_company_memory"],
    "management": ["role_mem_ceo", "unified_company_memory"],
    "ceo": [
        "role_mem_ceo",
        "role_mem_sales",
        "role_mem_collections",
        "role_mem_technician",
        "role_mem_qhse",
        "unified_company_memory",
    ],
}


@dataclass(frozen=True)
class SanitizedChunk:
    text: str
    source_ref: str
    role_scope: str
    sha256: str
    pii_masked_count: int
    injection_blocked: bool


def sanitize_for_embedding(text: str, source_ref: str, role_scope: str) -> SanitizedChunk | None:
    """Enforce strict embedding rules: non-empty, PII-masked, prompt-injection stripped, SHA-256 deduped."""
    raw = (text or "").strip()
    if len(raw) < 12:
        return None
    injection_blocked = bool(_INJECTION_RE.search(raw))
    if injection_blocked:
        raw = _INJECTION_RE.sub("[INJECTION_REDACTED]", raw)

    pii_count = 0
    for pat, repl in ((_IBAN_RE, "<IBAN>"), (_EMAIL_RE, "<EMAIL>"), (_PHONE_RE, "<PHONE>")):
        hits = pat.findall(raw)
        if hits:
            pii_count += len(hits)
            raw = pat.sub(repl, raw)

    clipped = raw[:1200]
    digest = hashlib.sha256(f"{role_scope}|{source_ref}|{clipped}".encode("utf-8")).hexdigest()
    return SanitizedChunk(
        text=clipped,
        source_ref=source_ref,
        role_scope=role_scope,
        sha256=digest,
        pii_masked_count=pii_count,
        injection_blocked=injection_blocked,
    )


class RoleScopedUnifiedMemory:
    """Separate per-role Vector Memory Databases connected to a Unified Company Memory."""

    def __init__(self, vertex: VertexAIGateway, orm: BrevaneOntologyORM | None = None) -> None:
        self.vertex = vertex
        self.orm = orm
        self.qdrant = QdrantClient(":memory:")
        self._seen_hashes: set[str] = set()
        self._collection_counts: dict[str, int] = {}
        self._pii_masked_total = 0
        self._injections_blocked_total = 0
        self._next_id = 1
        self._seed_from_company_brain()

    def _ensure_collection(self, name: str, dim: int) -> None:
        if not self.qdrant.collection_exists(name):
            self.qdrant.create_collection(
                collection_name=name,
                vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
            )

    def ingest_chunks(self, collection: str, items: list[tuple[str, str]]) -> int:
        clean_chunks: list[SanitizedChunk] = []
        for text, src in items:
            sc = sanitize_for_embedding(text, src, collection)
            if sc is None or sc.sha256 in self._seen_hashes:
                continue
            self._seen_hashes.add(sc.sha256)
            self._pii_masked_total += sc.pii_masked_count
            if sc.injection_blocked:
                self._injections_blocked_total += 1
            clean_chunks.append(sc)

        if not clean_chunks:
            return 0

        vectors = self.vertex.embed_texts([c.text for c in clean_chunks])
        if not vectors:
            return 0
        self._ensure_collection(collection, len(vectors[0]))

        points = []
        for c, vec in zip(clean_chunks, vectors, strict=True):
            points.append(
                PointStruct(
                    id=self._next_id,
                    vector=vec,
                    payload={
                        "text": c.text,
                        "source_ref": c.source_ref,
                        "role_scope": c.role_scope,
                        "sha256": c.sha256,
                    },
                )
            )
            self._next_id += 1
        self.qdrant.upsert(collection_name=collection, points=points)
        self._collection_counts[collection] = self._collection_counts.get(collection, 0) + len(points)
        return len(points)

    def _seed_from_company_brain(self) -> None:
        self.ingest_chunks(
            "unified_company_memory",
            [
                (
                    "Brévane Froid & Cuisine SAS: 150 staff, 5,260 fused master clients (121 duplicates merged across Sellsy Paris and EBP Lyon). Safeguard rule: zero hiring, zero firing, capex < 10,000 EUR.",
                    "data/ontologies/02_client_interaction_ontology.yaml",
                ),
                (
                    "Contradiction detected: CEO interview claims every work order is billed, but DuckDB reconciliation proves 5,607 completed out-of-contract jobs have no invoice (362 in 2026 = 72,935 EUR).",
                    "nisma-feedback/payment-chasing.md",
                ),
            ],
        )
        self.ingest_chunks(
            "role_mem_technician",
            [
                (
                    "2026 Rate Card: Travel 79 EUR Paris / 69 EUR Lyon; Labor 92 EUR/h Paris / 86 EUR/h Lyon billed per half-hour. Confort covers travel+labor; Premium covers travel+labor+parts.",
                    "context-en/documents/grille_tarifaire_2026.md",
                ),
                (
                    "Top-36 data-driven van parts kit covers 58.8% of missing-part return visits vs 5.8% in 2019 kit. 15 waiting Dec 1-5 jobs already have parts in warehouse stock.",
                    "v_nisma_van_kit_top36",
                ),
            ],
        )
        self.ingest_chunks(
            "role_mem_collections",
            [
                (
                    "4 Debtor Groups (991 overdue clients = 1,900,876 EUR TTC): Group 1 Auto-Remind, Group 2 Personal Call, Group 3 Stretched EMI Plan (1.42M EUR), Group 4 Stopped Paying 6m+ HUMAN CALL ONLY (never auto-email).",
                    "v_nisma_debtor_4_groups",
                ),
            ],
        )
        self.ingest_chunks(
            "role_mem_sales",
            [
                (
                    "34 unsent quotes (a_envoyer) worth 527,645 EUR HT + 223 expired express contracts worth 306,260 EUR/yr. Guardrail: clients with unpaid invoices receive NO sales offer.",
                    "node_quote:a_envoyer",
                ),
            ],
        )
        self.ingest_chunks(
            "role_mem_qhse",
            [
                (
                    "EU Regulation 2024/573 F-Gas leak checks: >=5t CO2 eq every 12 months, >=50t every 6 months, >=500t every 3 months. 3,855 machines currently overdue.",
                    "v_leak_check_due",
                ),
            ],
        )
        self.ingest_chunks(
            "role_mem_ceo",
            [
                (
                    "2026 forecast net loss -660k EUR (EBITDA -50k EUR). Fast December profit recovery plan: 133,838 EUR (362 unbilled 2026 jobs + 268 recent jobs + 17 active 60-day warranty claims).",
                    "context-en/documents/comptes_simplifies_2024-2026.md",
                ),
            ],
        )

        if self.orm is not None and self.orm.db_path.exists():
            try:
                msgs = self.orm._query_dicts(
                    "SELECT message_id, channel, client_ref, message_type, source_ref "
                    "FROM node_message WHERE client_ref IS NOT NULL LIMIT 30"
                )
                msg_items = [
                    (
                        f"Previous {m['channel']} message {m['message_id']} for client {m['client_ref']} motif={m['message_type']}",
                        str(m["source_ref"]),
                    )
                    for m in msgs
                ]
                self.ingest_chunks("role_mem_sav", msg_items)
            except Exception:
                pass

    def query_for_role(self, role: str, query: str, top_k: int = 4) -> list[dict[str, Any]]:
        allowed = ROLE_MEMORY_ACCESS.get(role.lower(), ["unified_company_memory"])
        q_vec = self.vertex.embed_texts([query])[0]
        all_hits: list[dict[str, Any]] = []
        for col in allowed:
            if not self.qdrant.collection_exists(col):
                continue
            pts = self.qdrant.query_points(collection_name=col, query=q_vec, limit=top_k).points
            for h in pts:
                all_hits.append({"score": round(float(h.score), 3), "collection": col, **(h.payload or {})})
        all_hits.sort(key=lambda x: x["score"], reverse=True)
        return all_hits[:top_k]

    def stats(self) -> dict[str, Any]:
        return {
            "collections": dict(self._collection_counts),
            "total_chunks": sum(self._collection_counts.values()),
            "pii_masked_total": self._pii_masked_total,
            "injections_blocked_total": self._injections_blocked_total,
            "role_access_matrix": ROLE_MEMORY_ACCESS,
        }
