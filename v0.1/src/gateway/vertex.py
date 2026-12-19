from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None  # type: ignore[assignment]
    types = None  # type: ignore[assignment]

T = TypeVar("T", bound=BaseModel)


class VertexAIGateway:
    """Unified GCP Vertex AI EU gateway (Gemini 2.5 Flash/Pro, Audio VSA, Embeddings).

    Automatically falls back to deterministic mock mode when VERTEX_MOCK_MODE=true
    or GCP_PROJECT_ID is unset, keeping local tests fast and reproducible.
    """

    def __init__(self, config: dict[str, Any]) -> None:
        self.project = os.getenv("VERTEX_PROJECT_ID") or os.getenv("GCP_PROJECT_ID", "")
        self.location = os.getenv("VERTEX_REGION", config["models"]["vertex_region"])
        self.fast_model = config["models"]["fast_vsa_model"]
        self.strategy_model = config["models"]["strategy_model"]
        self.embedding_model = config["models"]["embedding_model"]
        self.mock_mode = os.getenv("VERTEX_MOCK_MODE", "false").lower() == "true" or not self.project
        self._client: Any = None

        if not self.mock_mode and genai is not None:
            self._client = genai.Client(
                vertexai=True,
                project=self.project,
                location=self.location,
            )

    def transcribe_audio_fr(self, audio_path: str) -> str:
        """Native Gemini VSA French audio transcription for field technicians & calls."""
        if self.mock_mode or self._client is None:
            # Test mode has no speech-to-text. A sample file may ship with its own
            # transcript next to it (same name, .txt) so the whole chain can be tested.
            sidecar = Path(audio_path).with_suffix(".txt")
            samples = (Path(os.getenv("DATA_DIR", "data")) / "samples").resolve()
            if sidecar.exists() and sidecar.resolve().parent == samples:
                return sidecar.read_text(encoding="utf-8").strip()
            return (
                f"[VSA-MOCK] Mémo vocal ({Path(audio_path).name}) : "
                "panne chambre froide positive, demande d'intervention urgente et devis."
            )
        audio_bytes = Path(audio_path).read_bytes()
        mime = {
            ".wav": "audio/wav",
            ".mp3": "audio/mp3",
            ".m4a": "audio/mp4",
            ".mp4": "audio/mp4",
            ".aac": "audio/aac",
            ".ogg": "audio/ogg",
            ".oga": "audio/ogg",
            ".webm": "audio/webm",
            ".flac": "audio/flac",
            ".aiff": "audio/aiff",
        }.get(Path(audio_path).suffix.lower(), "audio/wav")
        resp = self._client.models.generate_content(
            model=self.fast_model,
            contents=[
                types.Part.from_bytes(data=audio_bytes, mime_type=mime),
                "Transcris fidèlement cet audio professionnel français (froid commercial Brévane). "
                "Écris les nombres en chiffres et les références de pièces en majuscules avec tirets "
                "(exemple : SONDE-UNI-100). Retourne uniquement le texte transcrit.",
            ],
        )
        return (resp.text or "").strip()

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Vertex AI Embeddings with deterministic hash fallback offline."""
        if not texts:
            return []
        if self.mock_mode or self._client is None:
            vectors: list[list[float]] = []
            for t in texts:
                digest = hashlib.sha256(t.encode("utf-8")).digest()
                vectors.append([((digest[i % len(digest)] / 255.0) - 0.5) for i in range(64)])
            return vectors

        try:
            resp = self._client.models.embed_content(model=self.embedding_model, contents=texts)
            return [list(e.values) for e in resp.embeddings]
        except Exception:
            vectors: list[list[float]] = []
            for t in texts:
                digest = hashlib.sha256(t.encode("utf-8")).digest()
                vectors.append([((digest[i % len(digest)] / 255.0) - 0.5) for i in range(64)])
            return vectors

    def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        use_strategy_model: bool = False,
        fallback_obj: T | None = None,
    ) -> tuple[T, float]:
        """Returns (validated Pydantic object, estimated_cost_eur)."""
        if self.mock_mode or self._client is None:
            if fallback_obj is not None:
                return fallback_obj, 0.0
            raise RuntimeError("VERTEX_MOCK_MODE active without fallback_obj")

        model_name = self.strategy_model if use_strategy_model else self.fast_model
        try:
            resp = self._client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.0,
                    response_mime_type="application/json",
                    response_schema=schema,
                ),
            )
            parsed = schema.model_validate_json(resp.text)
            in_tok = getattr(resp.usage_metadata, "prompt_token_count", 1500) or 1500
            out_tok = getattr(resp.usage_metadata, "candidates_token_count", 300) or 300
            rate_in, rate_out = (1.25e-6, 10.0e-6) if use_strategy_model else (0.15e-6, 0.60e-6)
            cost_eur = round((in_tok * rate_in + out_tok * rate_out) * 0.92, 5)
            return parsed, cost_eur
        except Exception:
            if fallback_obj is not None:
                return fallback_obj, 0.0
            raise
