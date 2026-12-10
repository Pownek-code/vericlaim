"""The rule table: order, edge cases, clause resolution and the decision record."""

import pytest

from tests.conftest import load_fixture_store
from tests.support import add_clauses, analyze, build_arbiter, decide, prepared_store
from vericlaim.decision import CitationValidator
from vericlaim.decision.rules import default_rules
from vericlaim.schemas import (
    AgentRun,
    AgentStatus,
    ClauseTopic,
    EvidenceItem,
    EvidenceStore,
    Fact,
    IncompleteStoreError,
    Outcome,
    Route,
    SourceType,
)


def _replace(store: EvidenceStore, fact_id: str, **attributes) -> EvidenceStore:
    """Return a copy of ``store`` where one fact has new attributes (tests only)."""
    old = store.get(fact_id)
    new = old.model_copy(update={"attributes": {**old.attributes, **attributes}})
    evidences = tuple(new if e.evidence_id == fact_id else e for e in store.evidences)
    return EvidenceStore(claim_id=store.claim_id, evidences=evidences)


def _decide_variant(claim_id: str, fact_id: str, **attributes):
    store = _replace(load_fixture_store(claim_id), fact_id, **attributes)
    return build_arbiter().decide(analyze(add_clauses(store)))


class TestRuleTable:
    def test_order_is_r0_to_r6(self):
        assert [r.rule_id for r in default_rules()] == [f"R{i}" for i in range(7)]

    def test_trail_records_every_rule_until_the_one_that_fired(self):
        assert decide("CLM-SYN-003").rule_trail == (
            "R0:pass",
            "R1:pass",
            "R2:pass",
            "R3:pass",
            "R4:fired",
        )

    def test_r0_invalid_input(self):
        store = prepared_store("CLM-SYN-001")
        store.record_run(AgentRun(agent="form", status=AgentStatus.INVALID_INPUT))
        decision = build_arbiter().decide(store)
        assert decision.rule_fired == "R0"
        assert decision.route == Route.HUMAN_REVIEW

    def test_r1_out_of_policy_period(self):
        decision = _decide_variant("CLM-SYN-001", Fact.FORM_INCIDENT_DATE, date="2027-02-01")
        assert (decision.rule_fired, decision.decision) == ("R1", Outcome.NOT_COVERED)
        assert "C-01" in decision.citations

    def test_r2_type_not_in_policy(self):
        decision = _decide_variant(
            "CLM-SYN-001", Fact.POLICY_COVERAGE, coverage=["third_party_liability"]
        )
        assert (decision.rule_fired, decision.decision) == ("R2", Outcome.NOT_COVERED)

    def test_r5_low_confidence_key_fact(self):
        store = load_fixture_store("CLM-SYN-001")
        old = store.get(Fact.ESTIMATE_AMOUNT)
        weak = old.model_copy(update={"confidence": 0.5})
        evidences = tuple(weak if e is old else e for e in store.evidences)
        store = EvidenceStore(claim_id=store.claim_id, evidences=evidences)
        decision = build_arbiter().decide(analyze(add_clauses(store)))
        assert decision.rule_fired == "R5"
        assert decision.needs_human_review

    def test_r6_deductible_larger_than_estimate_pays_zero(self):
        decision = _decide_variant("CLM-SYN-001", Fact.POLICY_DEDUCTIBLE, deductible_eur=5000)
        assert decision.eligible_amount_eur == 0
        assert "citation_invalid" not in decision.status_trail


class TestClauses:
    def test_missing_clause_never_allows_an_automatic_outcome(self):
        store = analyze(
            add_clauses(load_fixture_store("CLM-SYN-001"), skip=(ClauseTopic.DEDUCTIBLE,))
        )
        decision = build_arbiter().decide(store)
        assert decision.decision == Outcome.UNDETERMINED
        assert decision.route == Route.HUMAN_REVIEW
        assert "clause_not_retrieved:deductible" in decision.status_trail
        assert "C-05" not in decision.citations

    def test_clause_ids_come_from_retrieval_not_from_the_rules(self):
        store = load_fixture_store("CLM-SYN-004")
        store.add(
            EvidenceItem(
                evidence_id="ev-clause-exclusion",
                source_type=SourceType.CONTRACT,
                claim="x",
                confidence=0.8,
                attributes={"clause_id": "C-09", "topic": "exclusion"},
            )
        )
        decision = build_arbiter().decide(analyze(store))
        assert "C-09" in decision.citations


class TestDecisionRecord:
    @pytest.mark.parametrize(
        "claim_id", ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"]
    )
    def test_citations_and_explanation_are_valid(self, claim_id):
        store = prepared_store(claim_id)
        decision = build_arbiter().decide(store)
        assert CitationValidator().validate(decision.explanation, decision.citations, store).valid
        assert "citation_invalid" not in decision.status_trail

    def test_confidence_is_the_weakest_cited_fact(self):
        assert decide("CLM-SYN-001").confidence == pytest.approx(0.99)
        assert decide("CLM-SYN-002").confidence == pytest.approx(0.6)

    def test_needs_complete_store(self):
        with pytest.raises(IncompleteStoreError):
            build_arbiter().decide(load_fixture_store("CLM-SYN-001"))
