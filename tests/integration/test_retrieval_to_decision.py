"""Real retrieval feeding the reasoning layer: expected results still hold."""

import json

import pytest

from tests.conftest import DATA_DIR, REFERENCE_CASES, load_fixture_store
from tests.support import analyze, build_arbiter
from vericlaim.decision import CitationValidator
from vericlaim.retrieval import ClauseChunker, ContractRetriever, build_lexical_searcher

CONTRACT = DATA_DIR / "synthetic-dataset" / "contracts" / "auto-policy-synthetic.md"
EXPECTED = {
    case["claim_id"]: case
    for case in json.loads((DATA_DIR / "synthetic-dataset" / "expected-results.json").read_text())
}


@pytest.fixture(scope="module")
def retriever():
    clauses = ClauseChunker().chunk(CONTRACT.read_text())
    return ContractRetriever(build_lexical_searcher(clauses), source=CONTRACT.name)


@pytest.mark.parametrize("claim_id", REFERENCE_CASES)
def test_expected_results_with_real_retrieval(retriever, claim_id):
    store = load_fixture_store(claim_id)
    retriever.analyze(store)
    decision = build_arbiter().decide(analyze(store))
    expected = EXPECTED[claim_id]
    assert decision.decision == expected["coverage_decision"]
    assert decision.route == expected["route"]
    assert set(expected["required_citations"]) <= set(decision.citations)
    assert not any(s.startswith("clause_not_retrieved") for s in decision.status_trail)
    assert CitationValidator().validate(decision.explanation, decision.citations, store).valid
