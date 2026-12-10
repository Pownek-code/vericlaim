"""Query expansion: map everyday claim wording to the contract's vocabulary.

A lexical index only matches shared words: "my engine broke down" shares none with
"mechanical failure". The expander appends the contract terms for the everyday words
it recognises, then delegates to any searcher (decorator pattern), so it composes with
BM25 or with a future dense searcher.

The thesaurus was written from the *dev* question set only; the held-out set in the
tests measures how well it generalises.
"""

import re
from collections.abc import Mapping

from vericlaim.retrieval.chunking import Clause
from vericlaim.retrieval.search import ClauseSearcher, RankedClause

DEFAULT_THESAURUS: Mapping[str, str] = {
    # mechanical failure
    "engine": "mechanical failure",
    "motor": "mechanical failure",
    "breakdown": "mechanical failure",
    "broke down": "mechanical failure",
    "mechanical": "mechanical failure",
    # collision
    "accident": "collision",
    "crash": "collision",
    "hit": "collision",
    "impact": "collision",
    "vehicle": "collision",
    # policy period
    "started": "policy effective dates",
    "expired": "policy effective dates",
    "contract": "policy effective dates",
    # evidence
    "proof": "evidence provide",
    "photo": "evidence of the damage",
    "photos": "evidence of the damage",
    "picture": "evidence of the damage",
    "missing": "missing evidence",
    "send": "provide evidence",
    # fraud and contradictions
    "suspicious": "fraud review",
    "conflicting": "material contradictions",
    "contradict": "material contradictions",
    "invoice": "repair estimate",
    "bill": "repair estimate",
    # deductible
    "taken off": "deductible subtracted",
    "out of pocket": "deductible",
    "pays": "deductible",
}


class ExpandingSearcher(ClauseSearcher):
    """Add contract terms for recognised everyday words, then search."""

    def __init__(self, inner: ClauseSearcher, thesaurus: Mapping[str, str] | None = None):
        self.inner = inner
        self.thesaurus = dict(DEFAULT_THESAURUS if thesaurus is None else thesaurus)
        self._patterns = [
            (re.compile(rf"\b{re.escape(key)}\b", re.I), value)
            for key, value in self.thesaurus.items()
        ]

    @property
    def clauses(self) -> tuple[Clause, ...]:
        return self.inner.clauses

    @property
    def max_score(self) -> float | None:
        return self.inner.max_score

    def expand(self, query: str) -> str:
        additions = dict.fromkeys(
            value for pattern, value in self._patterns if pattern.search(query)
        )
        return " ".join([query, *additions]) if additions else query

    def search(self, query: str, top_k: int = 3) -> list[RankedClause]:
        return self.inner.search(self.expand(query), top_k)
