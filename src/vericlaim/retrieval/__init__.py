"""Contract retrieval (layer 2): find the clause that governs each decision topic.

``build_lexical_searcher`` fuses two BM25 views of the clauses (title and full text).
A dense searcher can join the fusion through the same ``ClauseSearcher`` interface.
"""

from vericlaim.retrieval.chunking import Clause, ClauseChunker
from vericlaim.retrieval.expansion import DEFAULT_THESAURUS, ExpandingSearcher
from vericlaim.retrieval.retriever import ContractRetriever, TopicQueryBuilder
from vericlaim.retrieval.search import BM25Searcher, ClauseSearcher, FusionSearcher, RankedClause
from vericlaim.retrieval.tokenization import StemmingTokenizer, TextTokenizer


def build_lexical_searcher(
    clauses: tuple[Clause, ...], tokenizer: TextTokenizer | None = None
) -> FusionSearcher:
    """Fuse BM25 over clause titles with BM25 over full clause text."""
    tokenizer = tokenizer or StemmingTokenizer()
    return FusionSearcher(
        [
            BM25Searcher(clauses, tokenizer),
            BM25Searcher(clauses, tokenizer, field=lambda clause: clause.title),
        ]
    )


__all__ = [
    "DEFAULT_THESAURUS",
    "BM25Searcher",
    "Clause",
    "ClauseChunker",
    "ClauseSearcher",
    "ContractRetriever",
    "ExpandingSearcher",
    "FusionSearcher",
    "RankedClause",
    "StemmingTokenizer",
    "TextTokenizer",
    "TopicQueryBuilder",
    "build_lexical_searcher",
]
