from __future__ import annotations

import hashlib
import math
import re
import time
import unicodedata
from collections import Counter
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

CHUNK_CHARS = 900
EMBED_BATCH = 20  # small batches: one failed or oversized call must not take the whole index down

_STOP = set(
    "the and for with that this from are was were has have had not but what who how why when which about into over "
    "you our their them they its his her she him can will would could should did does than then there here also all any "
    "les des une que qui est sont dans pour sur avec par pas plus aux ces ses nos vos leur leurs elle ils elles nous vous "
    "mais donc car comme tout tous toute toutes quel quelle quels quelles combien quoi dont ete etre avoir fait faire dit".split()
)
# Questions are often asked in French while the company documents are in English: a few word bridges.
_BRIDGE = {
    "facture": "invoice", "impaye": "unpaid", "devis": "quote", "contrat": "contract", "technicien": "technician",
    "camion": "van", "vehicule": "van", "piece": "part", "tresorerie": "cash", "sauvegarde": "safeguard",
    "embauche": "hiring", "licenciement": "layoff", "planificateur": "planner", "planificatrice": "planner",
    "retard": "overdue", "paiement": "payment", "relance": "reminder", "recouvrement": "collection",
    "presidente": "ceo", "direction": "management", "agence": "branch", "panne": "breakdown", "depannage": "repair",
    "garantie": "warranty", "fluide": "refrigerant", "etancheite": "leak", "controle": "check", "stock": "stock",
    "magasin": "warehouse", "acheteuse": "buyer", "commercial": "sales", "banque": "bank", "decouvert": "overdraft",
    "emprunt": "loan", "tarif": "rate", "grille": "rate", "prix": "price", "papier": "paper", "appel": "call",
    "telephone": "phone", "tribunal": "court", "administrateur": "administrator", "salaire": "payroll",
}
_BRIDGE.update({v: k for k, v in list(_BRIDGE.items())})


def _tokens(text: str) -> list[str]:
    """Lower case, no accents, plural 's' dropped, short and empty words removed."""
    flat = "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c)).lower()
    out = []
    for word in re.findall(r"[a-z0-9]{3,}", flat):
        if word in _STOP:
            continue
        out.append(word[:-1] if word.endswith("s") and len(word) > 4 else word)
    return out


def chunk_document(
    text: str, fallback_title: str, max_chars: int = CHUNK_CHARS, markdown: bool = True, prefix: str = ""
) -> list[tuple[str, str]]:
    """Cut one document into pieces that each stand on their own: [(heading, text)].

    Pieces follow the document's own structure (headings, paragraphs, whole tables) instead of a blind
    character count, and every piece starts with the document title and its section heading so a search
    hit is understandable without the rest of the file.
    """
    title = fallback_title
    heading = ""
    blocks: list[tuple[str, str]] = []  # (heading it belongs to, block text)
    current: list[str] = []

    def flush() -> None:
        if current:
            blocks.append((heading, "\n".join(current).strip()))
            current.clear()

    for line in text.splitlines():
        mark = re.match(r"^(#{1,6})\s+(.*)$", line) if markdown else None
        if mark:
            flush()
            if len(mark.group(1)) == 1 and title == fallback_title:
                title = mark.group(2).strip()
            heading = mark.group(2).strip()
            continue
        if not line.strip():
            flush()
            continue
        current.append(line.rstrip())
    flush()

    pieces: list[tuple[str, str]] = []
    for block_heading, block in blocks:
        if len(block) <= max_chars:
            pieces.append((block_heading, block))
            continue
        lines = block.splitlines()
        table_head = lines[:2] if lines[0].lstrip().startswith("|") and len(lines) > 2 else []
        part: list[str] = []
        for line in lines:
            if part and sum(len(x) + 1 for x in part) + len(line) > max_chars:
                pieces.append((block_heading, "\n".join(part)))
                part = list(table_head)
            while len(line) > max_chars:  # one very long sentence: cut at the last space
                cut = line.rfind(" ", 0, max_chars)
                cut = cut if cut > 0 else max_chars
                part.append(line[:cut])
                pieces.append((block_heading, "\n".join(part)))
                part, line = [], line[cut:].lstrip()
            part.append(line)
        if part and part != table_head:
            pieces.append((block_heading, "\n".join(part)))

    chunks: list[tuple[str, str]] = []
    for block_heading, body in pieces:
        if chunks and chunks[-1][0] == block_heading and len(chunks[-1][1]) + len(body) + 2 <= max_chars:
            chunks[-1] = (block_heading, chunks[-1][1] + "\n\n" + body)
        else:
            chunks.append((block_heading, body))
    labelled = []
    for block_heading, body in chunks:
        label = title if not block_heading or block_heading == title else f"{title} › {block_heading}"
        if prefix:
            label = f"{prefix} · {label}"
        labelled.append((block_heading, f"{label}\n{body}"))
    return labelled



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
        self._docs: list[dict[str, Any]] = []
        self._doc_tokens: list[Counter[str]] = []
        self._title_tokens: list[set[str]] = []
        self._doc_freq: Counter[str] = Counter()
        self._avg_len = 1.0
        self._vectors_ready = False  # a vector index exists (real or offline hash vectors)
        self._vectors_real = False  # the vectors come from the embedding model, so their ranking means something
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
                source = str(fp.relative_to(self.repo_root))
                stem = re.sub(r"^\d+\s+", "", fp.stem.replace("_", " ").replace("-", " "))
                pieces = chunk_document(
                    text,
                    stem,
                    markdown=fp.suffix == ".md",
                    # Interview sheets all carry the same title: say whose interview it is.
                    prefix=f"Entretien {stem}" if kind == "staff_interview" else "",
                )
                for heading, chunk in pieces:
                    docs.append(
                        {
                            "text": chunk,
                            "source_ref": f"{source} · {heading}" if heading else source,
                            "source_file": source,
                            "kind": kind,
                        }
                    )
        return docs

    def _build_ephemeral_index(self) -> None:
        docs = self._collect_context_docs()
        if not docs:
            return
        # Word index first: it needs no model, so a search always has something to stand on.
        self._docs = docs
        self._doc_tokens = [Counter(_tokens(d["text"])) for d in docs]
        # First line of a chunk = "document title › section": a question that names it should land on it.
        self._title_tokens = [set(_tokens(str(d["text"]).partition("\n")[0])) for d in docs]
        self._doc_freq = Counter(token for counts in self._doc_tokens for token in counts)
        self._avg_len = max(1.0, sum(sum(c.values()) for c in self._doc_tokens) / len(docs))
        self._indexed_count = len(docs)
        try:
            vectors: list[list[float]] = []
            for start in range(0, len(docs), EMBED_BATCH):
                batch = self.vertex.embed_texts([d["text"] for d in docs[start : start + EMBED_BATCH]])
                if len(batch) != len(docs[start : start + EMBED_BATCH]):
                    return
                vectors.extend(batch)
            dim = len(vectors[0])
            if any(len(v) != dim for v in vectors):
                return  # a batch fell back to offline vectors: keep the word index only
            if self.qdrant.collection_exists(self.collection):
                self.qdrant.delete_collection(self.collection)
            self.qdrant.create_collection(
                collection_name=self.collection,
                vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
            )
            points = [PointStruct(id=i + 1, vector=vectors[i], payload=docs[i]) for i in range(len(docs))]
            self.qdrant.upsert(collection_name=self.collection, points=points)
            self._vectors_ready = True
            live = not getattr(self.vertex, "mock_mode", True) and getattr(self.vertex, "_client", None) is not None
            self._vectors_real = live and dim != 64  # 64 = the gateway's offline hash vectors
        except Exception:
            self._vectors_ready = False
            self._vectors_real = False

    def _word_ranking(self, query: str, limit: int) -> list[tuple[int, float]]:
        """BM25 over the chunks: [(chunk index, score)], best first. French and English words are bridged."""
        terms = set(_tokens(query))
        terms |= {_BRIDGE[t] for t in terms if t in _BRIDGE}
        if not terms or not self._docs:
            return []
        total = len(self._docs)
        scored = []
        for index, counts in enumerate(self._doc_tokens):
            length = sum(counts.values())
            score = 0.0
            for term in terms:
                tf = counts.get(term, 0)
                if not tf:
                    continue
                df = self._doc_freq[term]
                idf = math.log(1.0 + (total - df + 0.5) / (df + 0.5))
                score += idf * tf * 2.5 / (tf + 1.5 * (0.25 + 0.75 * length / self._avg_len))
                if term in self._title_tokens[index]:
                    score += idf  # named in the title or the section heading
            if score > 0:
                scored.append((index, score))
        return sorted(scored, key=lambda item: -item[1])[:limit]

    def _vector_ranking(self, query: str, limit: int) -> list[tuple[int, float]]:
        if not self._vectors_ready:
            return []
        try:
            q_vec = self.vertex.embed_texts([query])[0]
            hits = self.qdrant.query_points(collection_name=self.collection, query=q_vec, limit=limit).points
            return [(int(h.id) - 1, float(h.score)) for h in hits]
        except Exception:  # noqa: BLE001 - e.g. the embedding call failed: the word index still answers
            return []

    def search_context(self, query: str, top_k: int = 4, kinds: tuple[str, ...] | None = None) -> list[dict[str, Any]]:
        """Hybrid search: exact words (always) fused with meaning (when the embedding model is live).

        Each hit says how it was found in `match`: "words", "meaning" or "both". Offline, the vectors
        are only hashes, so they are used as a last resort and flagged "offline".
        """
        if self._indexed_count == 0:
            return []
        pool = max(top_k * 3, 8) * (4 if kinds else 1)
        words = self._word_ranking(query, pool)
        meaning = self._vector_ranking(query, pool) if (self._vectors_real or not words) else []
        if kinds:  # e.g. only the company's own documents and interviews
            words = [(i, sc) for i, sc in words if self._docs[i]["kind"] in kinds]
            meaning = [(i, sc) for i, sc in meaning if self._docs[i]["kind"] in kinds]
        fused: dict[int, float] = {}
        for ranking in (words, meaning):
            for rank, (index, _score) in enumerate(ranking):
                fused[index] = fused.get(index, 0.0) + 1.0 / (60 + rank)
        word_ids = {i for i, _s in words}
        meaning_ids = {i for i, _s in meaning}
        out = []
        for index, score in sorted(fused.items(), key=lambda item: -item[1])[:top_k]:
            if index in word_ids and index in meaning_ids:
                match = "both"
            elif index in word_ids:
                match = "words"
            else:
                match = "meaning" if self._vectors_real else "offline"
            out.append({"score": round(score, 4), "match": match, **self._docs[index]})
        return out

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
