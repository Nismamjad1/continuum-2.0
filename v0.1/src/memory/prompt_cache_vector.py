from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams
from src.gateway.vertex import VertexAIGateway


@dataclass
class CachedPromptEntry:
    cache_key: str
    response_text: str
    citations: list[str]
    created_at: float
    ttl_seconds: float

    @property
    def is_expired(self) -> bool:
        return (time.time() - self.created_at) > self.ttl_seconds


class TransitoryPromptCacheStore:
    """Ephemeral / transitory vector database dedicated to agent prompt caching & semantic context.

    Kept strictly separate from the Unified DuckDB CRM/Ontology backend:
    - Holds static company memos (`context-en/`), ontology summaries (`data/ontologies/*.yaml`),
      and team research feedback (`nisma-feedback/*.md`) in an ephemeral Qdrant `:memory:` collection.
    - Provides a TTL-bounded prompt-response cache keyed by (role, workflow, query_hash) so repeated
      agent/workflow calls skip redundant Vertex AI token spend.
    """

    def __init__(
        self,
        vertex: VertexAIGateway,
        repo_root: Path | None = None,
        default_ttl_seconds: float = 900.0,
    ) -> None:
        self.vertex = vertex
        self.default_ttl = default_ttl_seconds
        here = Path(__file__).resolve()
        if repo_root is not None:
            self.repo_root = repo_root
        else:
            candidates = [p for p in here.parents if (p / "data" / "ontologies").exists()]
            self.repo_root = candidates[0] if candidates else here.parents[2]
        self.collection = "transitory_prompt_cache_v01"
        self.qdrant = QdrantClient(":memory:")
        self._cache: dict[str, CachedPromptEntry] = {}
        self._indexed_count = 0
        self._build_ephemeral_index()

    def _collect_context_docs(self) -> list[dict[str, Any]]:
        docs: list[dict[str, Any]] = []
        scan_dirs = [
            (self.repo_root / "data" / "ontologies", "*.yaml", "ontology"),
            (self.repo_root / "nisma-feedback", "*.md", "ds_research_feedback"),
            (self.repo_root / "data" / "raw" / "context-en" / "documents", "*.md", "company_memo"),
            (self.repo_root / "data" / "raw" / "context-en" / "entretiens", "*.md", "staff_interview"),
        ]
        for folder, pattern, kind in scan_dirs:
            if not folder.exists():
                continue
            for fp in sorted(folder.glob(pattern)):
                text = fp.read_text(encoding="utf-8", errors="ignore").strip()
                if not text:
                    continue
                docs.append(
                    {
                        "text": text[:1500],
                        "source_ref": str(fp.relative_to(self.repo_root)),
                        "kind": kind,
                    }
                )
        return docs

    def _build_ephemeral_index(self) -> None:
        docs = self._collect_context_docs()
        if not docs:
            return
        try:
            vectors = self.vertex.embed_texts([d["text"] for d in docs])
            if not vectors:
                return
            dim = len(vectors[0])
            if self.qdrant.collection_exists(self.collection):
                self.qdrant.delete_collection(self.collection)
            self.qdrant.create_collection(
                collection_name=self.collection,
                vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
            )
            points = [
                PointStruct(id=i + 1, vector=vectors[i], payload=docs[i])
                for i in range(len(docs))
            ]
            self.qdrant.upsert(collection_name=self.collection, points=points)
            self._indexed_count = len(points)
        except Exception:
            self._indexed_count = 0

    def search_context(self, query: str, top_k: int = 4) -> list[dict[str, Any]]:
        if self._indexed_count == 0:
            return []
        q_vec = self.vertex.embed_texts([query])[0]
        hits = self.qdrant.query_points(collection_name=self.collection, query=q_vec, limit=top_k).points
        return [{"score": round(float(h.score), 3), **(h.payload or {})} for h in hits]

    @staticmethod
    def _make_key(role: str, workflow: str, prompt_input: str) -> str:
        h = hashlib.sha256(f"{role}|{workflow}|{prompt_input.strip().lower()}".encode()).hexdigest()[:16]
        return f"{role}:{workflow}:{h}"

    def get_cached(self, role: str, workflow: str, prompt_input: str) -> CachedPromptEntry | None:
        key = self._make_key(role, workflow, prompt_input)
        entry = self._cache.get(key)
        if entry is None:
            return None
        if entry.is_expired:
            self._cache.pop(key, None)
            return None
        return entry

    def set_cached(
        self,
        role: str,
        workflow: str,
        prompt_input: str,
        response_text: str,
        citations: list[str],
    ) -> CachedPromptEntry:
        key = self._make_key(role, workflow, prompt_input)
        entry = CachedPromptEntry(
            cache_key=key,
            response_text=response_text,
            citations=citations,
            created_at=time.time(),
            ttl_seconds=self.default_ttl,
        )
        self._cache[key] = entry
        return entry

    def stats(self) -> dict[str, Any]:
        active_entries = sum(1 for e in self._cache.values() if not e.is_expired)
        return {
            "collection": self.collection,
            "indexed_context_chunks": self._indexed_count,
            "active_prompt_cache_entries": active_entries,
            "ephemeral": True,
        }
