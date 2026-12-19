from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams
from src.gateway.vertex import VertexAIGateway


class SemanticMemoryStore:
    """Embedded Qdrant + Vertex AI Embeddings over context-en/ memos, interviews & comms."""

    def __init__(self, vertex: VertexAIGateway, config: dict[str, Any], data_dir: str | None = None) -> None:
        default_data = "../../data" if Path("../../data/raw").exists() else "data"
        self.vertex = vertex
        self.enabled = bool(config["models"].get("enable_vector_memory", True))
        self.raw_dir = Path(data_dir or os.getenv("DATA_DIR", default_data)) / "raw"
        self.collection = "brevane_memory_v01"
        self.qdrant = QdrantClient(":memory:")
        self._indexed = False
        if self.enabled:
            try:
                self._build_initial_index()
            except Exception:
                self._indexed = False

    def _collect_seed_chunks(self, max_comms: int = 100) -> list[dict[str, Any]]:
        chunks: list[dict[str, Any]] = []
        for folder in ("context-en/documents", "context-en/entretiens"):
            p = self.raw_dir / folder
            if p.exists():
                for fp in sorted(p.glob("*.md"))[:20]:
                    text = fp.read_text(encoding="utf-8", errors="ignore")[:1200]
                    chunks.append({"text": text, "source_ref": f"{folder}/{fp.name}", "kind": "context"})
        for rel, kind in (("messagerie/courriels.jsonl", "email"), ("messagerie/teams.jsonl", "teams")):
            fp = self.raw_dir / rel
            if fp.exists():
                with fp.open(encoding="utf-8", errors="ignore") as f:
                    for idx, line in enumerate(f):
                        if idx >= max_comms // 2:
                            break
                        try:
                            obj = json.loads(line)
                            snippet = " | ".join(f"{k}: {v}" for k, v in list(obj.items())[:5])[:800]
                            chunks.append({"text": snippet, "source_ref": f"{rel}:L{idx + 1}", "kind": kind})
                        except json.JSONDecodeError:
                            continue
        if not chunks:
            chunks = [
                {
                    "text": "Court safeguard rule: zero hiring, zero firing, max €10k capex. Target ~€1M/yr EBITDA recovery.",
                    "source_ref": "context-en/documents/procedure_sauvegarde_2026-10.md",
                    "kind": "policy",
                },
                {
                    "text": "CEO interview claims all work orders are billed, contradicting unbilled Lyon paper job slips.",
                    "source_ref": "context-en/entretiens/01_presidente.md",
                    "kind": "interview",
                },
            ]
        return chunks

    def _build_initial_index(self) -> None:
        docs = self._collect_seed_chunks()
        vectors = self.vertex.embed_texts([d["text"] for d in docs])
        if not vectors:
            return
        dim = len(vectors[0])
        self.qdrant.recreate_collection(
            collection_name=self.collection,
            vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
        )
        points = [PointStruct(id=i + 1, vector=vectors[i], payload=docs[i]) for i in range(len(docs))]
        self.qdrant.upsert(collection_name=self.collection, points=points)
        self._indexed = True

    def search(self, query: str, top_k: int = 4) -> list[dict[str, Any]]:
        if not self.enabled or not self._indexed:
            return []
        q_vec = self.vertex.embed_texts([query])[0]
        hits = self.qdrant.query_points(collection_name=self.collection, query=q_vec, limit=top_k).points
        return [{"score": round(float(h.score), 3), **(h.payload or {})} for h in hits]
