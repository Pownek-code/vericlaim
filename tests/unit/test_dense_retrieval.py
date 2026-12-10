"""Dense retrieval (optional extra). Slow: downloads and runs an embedding model."""

import pytest

pytest.importorskip("sentence_transformers")

from tests.unit.test_retrieval import CONTRACT, DEV, HELD_OUT, recall_at_1
from vericlaim.retrieval import ClauseChunker
from vericlaim.retrieval.dense import DenseSearcher, SentenceTransformerEmbedder

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def dense():
    clauses = ClauseChunker().chunk(CONTRACT.read_text())
    return DenseSearcher(clauses, SentenceTransformerEmbedder())


def test_dense_generalises_to_unseen_wording(dense):
    # Measured with intfloat/e5-small-v2: 0.7 dev, 0.9 held-out.
    assert recall_at_1(dense, DEV) >= 0.6
    assert recall_at_1(dense, HELD_OUT) >= 0.8


def test_dense_ranks_every_clause(dense):
    hits = dense.search("deductible", top_k=5)
    assert len(hits) == 5
    assert hits[0].clause.clause_id == "C-05"
