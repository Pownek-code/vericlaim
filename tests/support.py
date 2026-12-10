"""Test helpers for the reasoning layer.

``add_clauses`` stands in for contract retrieval (a later feature): it writes the clause
facts retrieval is expected to produce, so reasoning can be tested on fixture stores.
"""

from tests.conftest import load_fixture_store
from vericlaim.analysis import ConsistencyAuditor, FraudScorer, default_checks, default_signal_rules
from vericlaim.decision import (
    Arbiter,
    CitationValidator,
    ExplanationService,
    TemplateExplainer,
    default_rules,
)
from vericlaim.schemas import (
    ClauseTopic,
    Decision,
    EvidenceItem,
    EvidenceStore,
    SourceType,
    clause_fact_id,
)

#: The clause each topic should retrieve from the synthetic contract.
EXPECTED_CLAUSES = {
    ClauseTopic.COVERAGE: "C-01",
    ClauseTopic.EXCLUSION: "C-02",
    ClauseTopic.EVIDENCE: "C-03",
    ClauseTopic.FRAUD: "C-04",
    ClauseTopic.DEDUCTIBLE: "C-05",
}


def clause_fact(topic: ClauseTopic, clause_id: str, confidence: float = 0.9) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=clause_fact_id(topic),
        source_type=SourceType.CONTRACT,
        source_ref=f"auto-policy-synthetic.md#{clause_id}",
        claim=f"Clause {clause_id} text.",
        confidence=confidence,
        attributes={"clause_id": clause_id, "topic": topic.value, "query": topic.value, "rank": 1},
    )


def add_clauses(store: EvidenceStore, skip: tuple[ClauseTopic, ...] = ()) -> EvidenceStore:
    store.add(*(clause_fact(t, c) for t, c in EXPECTED_CLAUSES.items() if t not in skip))
    return store


def analyze(store: EvidenceStore) -> EvidenceStore:
    FraudScorer(default_signal_rules()).analyze(store)
    ConsistencyAuditor(default_checks()).analyze(store)
    return store


def build_arbiter(explanations: ExplanationService | None = None) -> Arbiter:
    explanations = explanations or ExplanationService(CitationValidator(), TemplateExplainer())
    return Arbiter(default_rules(), explanations)


def prepared_store(claim_id: str) -> EvidenceStore:
    """A fixture store with clauses retrieved and both analyses done."""
    return analyze(add_clauses(load_fixture_store(claim_id)))


def decide(claim_id: str) -> Decision:
    return build_arbiter().decide(prepared_store(claim_id))


def make_container(**overrides):
    """A wiring container pointed at the repository's data, with optional overrides."""
    from tests.conftest import DATA_DIR
    from vericlaim.pipeline import Container, Settings

    settings = Settings(
        contract_path=DATA_DIR / "synthetic-dataset" / "contracts" / "auto-policy-synthetic.md",
        policies_path=DATA_DIR / "synthetic-dataset" / "policies.json",
    )
    return Container(settings, **overrides)
