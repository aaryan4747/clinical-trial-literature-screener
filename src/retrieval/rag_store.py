"""Local RAG knowledge base over synthetic_clinical_abstracts.json using sentence-transformers + FAISS."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Callable

import faiss
import numpy as np
from langsmith import traceable

from src.config import InvalidInputError, Settings, get_settings
from src.schemas import StudyRecord

logger = logging.getLogger(__name__)


class SyntheticRAGStore:
    """Embeds synthetic clinical abstracts and retrieves ranked matches via FAISS cosine similarity."""

    def __init__(
        self,
        data_path: Path | None = None,
        embedding_model_name: str | None = None,
        embed_fn: Callable[[list[str]], np.ndarray] | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.data_path = Path(data_path or self.settings.synthetic_data_path)
        self.embedding_model_name = embedding_model_name or self.settings.embedding_model
        self._custom_embed_fn = embed_fn

        self._model = None
        self._records: list[StudyRecord] = []
        self._index: faiss.IndexFlatIP | None = None

    def _load_records(self) -> list[StudyRecord]:
        """Load and validate synthetic records from JSON."""
        if not self.data_path.exists():
            raise InvalidInputError(
                f"Synthetic dataset not found at '{self.data_path}'."
            )
        raw = json.loads(self.data_path.read_text(encoding="utf-8"))
        items = raw.get("records", [])
        records: list[StudyRecord] = []
        for item in items:
            records.append(
                StudyRecord(
                    record_id=item["record_id"],
                    pmid=item.get("pmid"),
                    source_type="synthetic",
                    title=item["title"],
                    publication_year=item.get("publication_year"),
                    publication_types=item.get("publication_types", []),
                    abstract=item["abstract"],
                    url=None,  # Synthetic fixtures have no external URL
                )
            )
        return records

    def _embed_texts(self, texts: list[str]) -> np.ndarray:
        """Return L2-normalized float32 embeddings so inner product equals cosine similarity."""
        if self._custom_embed_fn is not None:
            vectors = np.asarray(self._custom_embed_fn(texts), dtype=np.float32)
        else:
            if self._model is None:
                from sentence_transformers import SentenceTransformer

                logger.info("Loading embedding model: %s", self.embedding_model_name)
                self._model = SentenceTransformer(self.embedding_model_name)
            vectors = np.asarray(
                self._model.encode(texts, convert_to_numpy=True, show_progress_bar=False),
                dtype=np.float32,
            )

        if vectors.ndim == 1:
            vectors = vectors.reshape(1, -1)
        faiss.normalize_L2(vectors)
        return vectors

    def build_index(self) -> int:
        """Load synthetic JSON records and build the in-memory FAISS index."""
        self._records = self._load_records()
        if not self._records:
            self._index = None
            return 0

        # Embed title + abstract while keeping metadata attached on self._records
        corpus_texts = [
            f"{rec.title}. {rec.abstract}" for rec in self._records
        ]
        embeddings = self._embed_texts(corpus_texts)
        dim = embeddings.shape[1]

        index = faiss.IndexFlatIP(dim)
        index.add(embeddings)
        self._index = index
        logger.info("Built FAISS index with %d synthetic records (dim=%d).", len(self._records), dim)
        return len(self._records)

    @traceable(name="rag_search_synthetic", run_type="retriever")
    def search(
        self,
        query: str,
        top_k: int | None = None,
        min_score: float | None = None,
    ) -> list[StudyRecord]:
        """Retrieve top-k synthetic abstracts ranked by cosine similarity."""
        cleaned = query.strip()
        if not cleaned:
            raise InvalidInputError("RAG search query cannot be empty.")

        if self._index is None:
            self.build_index()

        if not self._records or self._index is None:
            return []

        k = min(top_k or self.settings.rag_top_k, len(self._records))
        query_vec = self._embed_texts([cleaned])
        scores, indices = self._index.search(query_vec, k)

        results: list[StudyRecord] = []
        for score, idx in zip(scores[0], indices[0]):
            if idx < 0:
                continue
            score_float = round(float(score), 4)
            if min_score is not None and score_float < min_score:
                continue
            rec = self._records[idx].model_copy(update={"retrieval_score": score_float})
            results.append(rec)

        return results
