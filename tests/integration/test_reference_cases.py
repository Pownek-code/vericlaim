"""The four reference claims against the organisers' expected results, plus perturbations.

Input: the fixture stores (what perception should produce) with the clauses retrieval
should find. A later feature replaces both with the real pipeline.
"""

import json

import pytest

from tests.conftest import DATA_DIR, REFERENCE_CASES, load_fixture_store
from tests.support import add_clauses, analyze, build_arbiter, decide
from vericlaim.schemas import EvidenceStore, Fact, Outcome, RiskLevel, Route

EXPECTED = {
    case["claim_id"]: case
    for case in json.loads((DATA_DIR / "synthetic-dataset" / "expected-results.json").read_text())
}


@pytest.mark.parametrize("claim_id", REFERENCE_CASES)
def test_decision_route_and_citations_match_expected(claim_id):
    expected = EXPECTED[claim_id]
    decision = decide(claim_id)
    assert decision.decision == expected["coverage_decision"]
    assert decision.route == expected["route"]
    assert set(expected["required_citations"]) <= set(decision.citations)


@pytest.mark.parametrize("claim_id", ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003"])
def test_fraud_risk_matches_expected(claim_id):
    assert decide(claim_id).fraud_risk == EXPECTED[claim_id]["fraud_risk"]


def test_004_fraud_risk_reflects_the_shared_estimate():
    """Known data quirk (docs/JOURNAL.md): 004 reuses an estimate dated before the
    incident, so its signals fire and the risk reads high, where the organisers expect
    low. The decision is unaffected: the exclusion (R2) is checked first."""
    decision = decide("CLM-SYN-004")
    assert decision.fraud_risk == RiskLevel.HIGH
    assert decision.rule_fired == "R2"
    assert decision.route == Route.AUTOMATIC


def test_001_pays_estimate_minus_deductible():
    assert decide("CLM-SYN-001").eligible_amount_eur == 1550


def test_003_is_flagged_without_accusation():
    decision = decide("CLM-SYN-003")
    assert decision.needs_human_review
    assert "not, by itself, proof of fraud" in decision.explanation


# Perturbations: change one fact of a clean claim, check the outcome moves as it should.


def _perturbed(fact_id: str, **attributes) -> EvidenceStore:
    store = load_fixture_store("CLM-SYN-001")
    old = store.get(fact_id)
    new = old.model_copy(update={"attributes": {**old.attributes, **attributes}})
    evidences = tuple(new if e is old else e for e in store.evidences)
    return analyze(add_clauses(EvidenceStore(claim_id=store.claim_id, evidences=evidences)))


@pytest.mark.parametrize(
    ("fact_id", "attributes", "route", "signal"),
    [
        (Fact.FORM_DECLARED_AMOUNT, {"amount_eur": 6000.0}, Route.FRAUD_REVIEW, "amount_mismatch"),
        (
            Fact.ESTIMATE_DATE,
            {"date": "2026-11-01"},
            Route.FRAUD_REVIEW,
            "estimate_before_incident",
        ),
        (
            "ev-image-left-side",
            {"damaged": False, "severity": "none"},
            Route.HUMAN_REVIEW,
            "declared_zone_not_damaged",
        ),
    ],
)
def test_perturbation_changes_the_route(fact_id, attributes, route, signal):
    decision = build_arbiter().decide(_perturbed(fact_id, **attributes))
    assert decision.route == route
    assert decision.decision == Outcome.UNDETERMINED
    assert signal in [s.name for s in decision.fraud_signals]


def test_removing_the_estimate_sends_001_to_human_review():
    store = load_fixture_store("CLM-SYN-001")
    kept = tuple(e for e in store.evidences if not e.evidence_id.startswith("ev-pdf-"))
    store = analyze(add_clauses(EvidenceStore(claim_id=store.claim_id, evidences=kept)))
    decision = build_arbiter().decide(store)
    assert decision.rule_fired == "R3"
    assert "C-03" in decision.citations
