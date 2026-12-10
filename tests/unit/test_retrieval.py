"""Contract retrieval: chunking, tokenizing, BM25, fusion and topic facts."""

import pytest

from tests.conftest import DATA_DIR, REFERENCE_CASES, load_fixture_store
from vericlaim.retrieval import (
    BM25Searcher,
    ClauseChunker,
    ContractRetriever,
    ExpandingSearcher,
    FusionSearcher,
    StemmingTokenizer,
    TopicQueryBuilder,
    build_lexical_searcher,
)
from vericlaim.schemas import ClauseTopic, Prefix

CONTRACT = DATA_DIR / "synthetic-dataset" / "contracts" / "auto-policy-synthetic.md"

#: Paraphrased questions, none copied from the contract, with the clause that answers.
#: DEV was used to write the expansion thesaurus; HELD_OUT was written before any run
#: and never used for tuning, so it measures generalisation.
DEV = [
    ("Is my car repaired if I hit another vehicle during my contract?", "C-01"),
    ("The accident happened before the insurance started", "C-01"),
    ("My engine broke down on its own", "C-02"),
    ("Is a breakdown of the motor paid?", "C-02"),
    ("What proof must the customer send?", "C-03"),
    ("The photos are missing from the file", "C-03"),
    ("The dates on the invoice contradict the declaration", "C-04"),
    ("Suspicious claim with conflicting information", "C-04"),
    ("How much is taken off the repair bill?", "C-05"),
    ("Amount the policyholder pays out of pocket on an accepted claim", "C-05"),
]
HELD_OUT = [
    ("Rear-ended at a red light, will the policy pay for the bodywork?", "C-01"),
    ("The damage happened after my policy expired", "C-01"),
    ("My gearbox failed while driving", "C-02"),
    ("Clutch failure with no accident involved", "C-02"),
    ("Do I need to attach pictures of the dents?", "C-03"),
    ("I have no documents to support my claim", "C-03"),
    ("The garage quote is dated before the crash", "C-04"),
    ("The amount claimed is far higher than the garage estimate", "C-04"),
    ("What is the excess on my policy?", "C-05"),
    ("Will the insurer reduce my payout by a fixed sum?", "C-05"),
]


def recall_at_1(searcher, questions) -> float:
    correct = 0
    for question, clause_id in questions:
        hits = searcher.search(question, top_k=1)
        correct += bool(hits) and hits[0].clause.clause_id == clause_id
    return correct / len(questions)


@pytest.fixture(scope="module")
def clauses():
    return ClauseChunker().chunk(CONTRACT.read_text())


@pytest.fixture(scope="module")
def searcher(clauses):
    return build_lexical_searcher(clauses)


class TestChunker:
    def test_one_chunk_per_clause(self, clauses):
        assert [c.clause_id for c in clauses] == ["C-01", "C-02", "C-03", "C-04", "C-05"]
        assert clauses[4].title == "Deductible"
        assert clauses[2].text.startswith("The claimant must provide")

    def test_duplicate_clause_ids_rejected(self):
        with pytest.raises(ValueError):
            ClauseChunker().chunk("## Clause C-01 - A\nx\n## Clause C-01 - B\ny")

    def test_no_heading_gives_no_clause(self):
        assert ClauseChunker().chunk("Just text.") == ()


class TestTokenizer:
    def test_stems_and_splits_identifiers(self):
        terms = StemmingTokenizer().tokenize("Collision_damage is covered")
        assert {"collision_damag", "collis", "damag", "cover"} <= set(terms)
        assert "is" not in terms

    def test_keeps_stop_words_when_nothing_else(self):
        assert StemmingTokenizer().tokenize("the") == ["the"]


class TestSearch:
    def test_bm25_ranks_the_matching_clause_first(self, clauses):
        hits = BM25Searcher(clauses, StemmingTokenizer()).search("deductible", top_k=2)
        assert hits[0].clause.clause_id == "C-05"
        assert all(hit.score > 0 for hit in hits)

    def test_unknown_words_return_nothing(self, clauses):
        assert BM25Searcher(clauses, StemmingTokenizer()).search("zebra") == []

    def test_fusion_score_is_bounded_by_max_score(self, searcher):
        best = searcher.search("deductible repair amount", top_k=1)[0]
        assert best.score == pytest.approx(searcher.max_score)

    def test_fusion_refuses_mismatched_indexes(self, clauses):
        tokenizer = StemmingTokenizer()
        with pytest.raises(ValueError):
            FusionSearcher([BM25Searcher(clauses, tokenizer), BM25Searcher(clauses[:2], tokenizer)])

    def test_recall_at_1(self, searcher):
        expanded = ExpandingSearcher(searcher)
        scores = {
            "lexical/dev": recall_at_1(searcher, DEV),
            "expanded/dev": recall_at_1(expanded, DEV),
            "lexical/held_out": recall_at_1(searcher, HELD_OUT),
            "expanded/held_out": recall_at_1(expanded, HELD_OUT),
        }
        print("Recall@1", scores)
        # Measured: lexical 0.4 dev / 0.3 held-out; expanded 1.0 dev / 0.2 held-out.
        # The thesaurus fits the questions it was written from and does not generalise,
        # so it stays opt-in (docs/JOURNAL.md). These floors only catch regressions.
        assert scores["expanded/dev"] >= 0.9
        assert scores["lexical/held_out"] >= 0.3

    def test_expansion_adds_contract_terms(self, searcher):
        expanded = ExpandingSearcher(searcher).expand("My engine broke down")
        assert "mechanical failure" in expanded
        assert ExpandingSearcher(searcher).expand("deductible") == "deductible"


class TestRetriever:
    def _retriever(self, searcher):
        return ContractRetriever(searcher, source="auto-policy-synthetic.md")

    @pytest.mark.parametrize("claim_id", REFERENCE_CASES)
    def test_one_clause_fact_per_topic(self, searcher, claim_id):
        store = load_fixture_store(claim_id)
        self._retriever(searcher).analyze(store)
        facts = store.by_prefix(Prefix.CLAUSE)
        assert [f.attributes["topic"] for f in facts] == [t.value for t in ClauseTopic]
        assert all(0 < f.confidence <= 1 for f in facts)
        assert all(f.source_ref.startswith("auto-policy-synthetic.md#C-") for f in facts)

    @pytest.mark.parametrize(
        ("topic", "expected"),
        [
            (ClauseTopic.COVERAGE, "C-01"),
            (ClauseTopic.EVIDENCE, "C-03"),
            (ClauseTopic.FRAUD, "C-04"),
            (ClauseTopic.DEDUCTIBLE, "C-05"),
        ],
    )
    def test_topics_find_their_clause(self, searcher, topic, expected):
        store = load_fixture_store("CLM-SYN-001")
        self._retriever(searcher).analyze(store)
        assert store.clause_for(topic).attributes["clause_id"] == expected

    def test_exclusion_query_uses_the_incident_type(self, searcher):
        store = load_fixture_store("CLM-SYN-004")
        self._retriever(searcher).analyze(store)
        fact = store.clause_for(ClauseTopic.EXCLUSION)
        assert fact.attributes["clause_id"] == "C-02"
        assert "mechanical failure" in fact.attributes["query"]

    def test_query_builder_needs_every_topic(self):
        with pytest.raises(ValueError):
            TopicQueryBuilder({ClauseTopic.FRAUD: "fraud"})
