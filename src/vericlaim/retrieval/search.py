"""Clause search: one interface, a BM25 index, and Reciprocal Rank Fusion.

The BM25 formula (Lucene variant, k1 = 1.5, b = 0.75) and the RRF fusion are ported
from the author's RAG project. Its numpy storage and incremental updates are left out:
a contract has a handful of clauses, so plain Python is enough and easier to read.
"""

import math
from abc import ABC, abstractmethod
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from vericlaim.retrieval.chunking import Clause
from vericlaim.retrieval.tokenization import TextTokenizer


@dataclass(frozen=True)
class RankedClause:
    """A search hit: the clause, its score in that searcher, and its rank (from 1)."""

    clause: Clause
    score: float
    rank: int


class ClauseSearcher(ABC):
    """Ranks the clauses of one contract for a query."""

    @property
    @abstractmethod
    def clauses(self) -> tuple[Clause, ...]:
        """The clauses this searcher ranks."""

    @abstractmethod
    def search(self, query: str, top_k: int = 3) -> list[RankedClause]:
        """Return the best clauses, best first. Clauses scoring zero are left out."""

    @property
    def max_score(self) -> float | None:
        """The highest score a hit can reach, if bounded (used to derive a confidence)."""
        return None


class BM25Searcher(ClauseSearcher):
    """Lexical search with BM25 over one text field of each clause."""

    K1 = 1.5
    B = 0.75

    def __init__(
        self,
        clauses: Sequence[Clause],
        tokenizer: TextTokenizer,
        field: Callable[[Clause], str] = lambda clause: clause.indexed_text,
    ) -> None:
        if not clauses:
            raise ValueError("Cannot index an empty contract")
        self._clauses = tuple(clauses)
        self._tokenizer = tokenizer
        self._counts = [Counter(tokenizer.tokenize(field(c))) for c in self._clauses]
        self._lengths = [sum(counts.values()) for counts in self._counts]
        self._average_length = sum(self._lengths) / len(self._lengths) or 1.0
        self._document_frequency: Counter[str] = Counter()
        for counts in self._counts:
            self._document_frequency.update(counts.keys())

    @property
    def clauses(self) -> tuple[Clause, ...]:
        return self._clauses

    def scores(self, query: str) -> list[float]:
        """Return the BM25 score of every clause, in contract order."""
        n = len(self._clauses)
        scores = [0.0] * n
        for term in self._tokenizer.tokenize(query):
            df = self._document_frequency.get(term, 0)
            if df == 0:
                continue
            idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
            for i, counts in enumerate(self._counts):
                tf = counts.get(term, 0)
                if tf:
                    norm = self.K1 * (
                        (1 - self.B) + self.B * self._lengths[i] / self._average_length
                    )
                    scores[i] += idf * tf / (norm + tf)
        return scores

    def search(self, query: str, top_k: int = 3) -> list[RankedClause]:
        scores = self.scores(query)
        order = sorted(range(len(scores)), key=lambda i: (-scores[i], i))
        hits = [i for i in order if scores[i] > 0][:top_k]
        return [
            RankedClause(self._clauses[i], scores[i], rank) for rank, i in enumerate(hits, start=1)
        ]


class FusionSearcher(ClauseSearcher):
    """Reciprocal Rank Fusion of several searchers over the same clauses.

    A clause scores ``weight / (rank_constant + rank)`` in every ranking it appears in;
    the sum orders the result. Only ranks are used, because the searchers' scores are
    on different scales. Ties go to contract order, so results are deterministic.
    """

    RANK_CONSTANT = 60

    def __init__(
        self,
        searchers: Sequence[ClauseSearcher],
        weights: Sequence[float] | None = None,
        rank_constant: int = RANK_CONSTANT,
        depth: int = 10,
    ) -> None:
        if not searchers:
            raise ValueError("Fusion needs at least one searcher")
        ids = {tuple(c.clause_id for c in s.clauses) for s in searchers}
        if len(ids) != 1:
            raise ValueError("Fused searchers must index the same clauses")
        self._searchers = tuple(searchers)
        self._weights = tuple(weights) if weights else (1.0,) * len(searchers)
        if len(self._weights) != len(self._searchers) or min(self._weights) <= 0:
            raise ValueError("One positive weight per searcher is required")
        self._rank_constant = rank_constant
        self._depth = depth

    @property
    def clauses(self) -> tuple[Clause, ...]:
        return self._searchers[0].clauses

    @property
    def max_score(self) -> float:
        """The fused score of a clause ranked first by every searcher."""
        return sum(w / (self._rank_constant + 1) for w in self._weights)

    def search(self, query: str, top_k: int = 3) -> list[RankedClause]:
        fused: dict[str, float] = {}
        by_id = {clause.clause_id: clause for clause in self.clauses}
        for searcher, weight in zip(self._searchers, self._weights, strict=True):
            for hit in searcher.search(query, top_k=max(top_k, self._depth)):
                key = hit.clause.clause_id
                fused[key] = fused.get(key, 0.0) + weight / (self._rank_constant + hit.rank)
        order = sorted(fused, key=lambda key: (-fused[key], by_id[key].position))[:top_k]
        return [
            RankedClause(by_id[key], fused[key], rank) for rank, key in enumerate(order, start=1)
        ]
