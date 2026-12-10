"""Semantic clause search with sentence embeddings (optional extra: ``uv sync --extra dense``).

Ported in spirit from the author's RAG project (``SentenceTransformerEmbedder``, model
``intfloat/e5-small-v2`` with its ``query:``/``passage:`` prefixes). The model loads
lazily, on the first search, so importing this module costs nothing.
"""

import math
from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import Any

from vericlaim.retrieval.chunking import Clause
from vericlaim.retrieval.search import ClauseSearcher, RankedClause


class Embedder(ABC):
    """Turns texts into unit-length vectors."""

    @abstractmethod
    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed documents."""

    @abstractmethod
    def embed_query(self, text: str) -> list[float]:
        """Embed a question (retrieval models mark questions differently)."""


class SentenceTransformerEmbedder(Embedder):
    """A small Sentence Transformers retrieval model."""

    def __init__(
        self,
        model_name: str = "intfloat/e5-small-v2",
        query_prefix: str = "query: ",
        passage_prefix: str = "passage: ",
    ) -> None:
        self.model_name = model_name
        self.query_prefix = query_prefix
        self.passage_prefix = passage_prefix
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError as error:  # pragma: no cover - depends on the extra
                raise RuntimeError("Install the dense extra: uv sync --extra dense") from error
            self._model = SentenceTransformer(self.model_name)
        return self._model

    def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = self._load().encode(
            [self.passage_prefix + text for text in texts], normalize_embeddings=True
        )
        return [list(map(float, vector)) for vector in vectors]

    def embed_query(self, text: str) -> list[float]:
        vector = self._load().encode([self.query_prefix + text], normalize_embeddings=True)[0]
        return list(map(float, vector))


class DenseSearcher(ClauseSearcher):
    """Rank clauses by cosine similarity between query and clause embeddings."""

    def __init__(self, clauses: Sequence[Clause], embedder: Embedder) -> None:
        if not clauses:
            raise ValueError("Cannot index an empty contract")
        self._clauses = tuple(clauses)
        self._embedder = embedder
        self._vectors: list[list[float]] | None = None

    @property
    def clauses(self) -> tuple[Clause, ...]:
        return self._clauses

    def _clause_vectors(self) -> list[list[float]]:
        if self._vectors is None:
            texts = [clause.indexed_text for clause in self._clauses]
            self._vectors = self._embedder.embed_passages(texts)
        return self._vectors

    def search(self, query: str, top_k: int = 3) -> list[RankedClause]:
        q = self._embedder.embed_query(query)
        scores = [_cosine(q, v) for v in self._clause_vectors()]
        order = sorted(range(len(scores)), key=lambda i: (-scores[i], i))[:top_k]
        return [
            RankedClause(self._clauses[i], scores[i], rank) for rank, i in enumerate(order, start=1)
        ]


def _cosine(a: Sequence[float], b: Sequence[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0
