"""Fraud signals and the noisy-OR scorer."""

import pytest

from tests.conftest import load_fixture_store
from vericlaim.analysis.fraud import (
    AmountMismatch,
    DeclaredZoneNotDamaged,
    EstimateBeforeIncident,
    EvaluationStatus,
    FraudScorer,
    IncidentNearPolicyStart,
    LateDeclaration,
    RiskThresholds,
    SeverityMismatch,
    default_signal_rules,
)
from vericlaim.schemas import EvidenceItem, Fact, RiskLevel, SourceType

FIRED, CLEAN, NE = EvaluationStatus.FIRED, EvaluationStatus.CLEAN, EvaluationStatus.NOT_EVALUABLE


def _status(rule, claim_id):
    return rule.evaluate(load_fixture_store(claim_id)).status


def _form(evidence_id, confidence=1.0, **attributes):
    return EvidenceItem(
        evidence_id=evidence_id,
        source_type=SourceType.FORM,
        claim="x",
        confidence=confidence,
        attributes=attributes,
    )


class TestSignals:
    @pytest.mark.parametrize(
        ("claim_id", "expected"),
        [("CLM-SYN-001", CLEAN), ("CLM-SYN-002", NE), ("CLM-SYN-003", FIRED)],
    )
    def test_estimate_before_incident(self, claim_id, expected):
        assert _status(EstimateBeforeIncident(), claim_id) == expected

    @pytest.mark.parametrize(
        ("claim_id", "expected"),
        [("CLM-SYN-001", CLEAN), ("CLM-SYN-002", NE), ("CLM-SYN-003", FIRED)],
    )
    def test_amount_mismatch(self, claim_id, expected):
        assert _status(AmountMismatch(), claim_id) == expected

    @pytest.mark.parametrize(
        ("claim_id", "expected"),
        [
            ("CLM-SYN-001", CLEAN),  # declared "side" matches the damaged left side
            ("CLM-SYN-002", FIRED),  # front declared, front photo shows no damage
            ("CLM-SYN-003", NE),  # no declared zone
        ],
    )
    def test_declared_zone_not_damaged(self, claim_id, expected):
        assert _status(DeclaredZoneNotDamaged(), claim_id) == expected

    def test_severity_mismatch_needs_a_graded_photo(self):
        # 003 declares severe damage, but the baseline image reader cannot grade severity.
        assert _status(SeverityMismatch(), "CLM-SYN-003") == NE

    def test_near_policy_start_and_late_declaration(self):
        assert _status(IncidentNearPolicyStart(), "CLM-SYN-001") == CLEAN
        assert _status(LateDeclaration(), "CLM-SYN-001") == NE
        store = load_fixture_store("CLM-SYN-001")
        store.add(_form(Fact.FORM_DECLARED_AT, date="2027-01-30", delay_days=74))
        assert LateDeclaration().evaluate(store).status == FIRED

    def test_fired_signal_cites_and_uses_weakest_confidence(self):
        evaluation = AmountMismatch().evaluate(load_fixture_store("CLM-SYN-003"))
        signal = evaluation.signal
        assert signal.cites == (Fact.FORM_DECLARED_AMOUNT, Fact.ESTIMATE_AMOUNT)
        assert signal.confidence == pytest.approx(0.99)
        assert signal.contribution == pytest.approx(0.495)
        assert "5.3 times" in signal.message

    def test_weight_override_and_bounds(self):
        assert AmountMismatch(weight=0.2).weight == 0.2
        with pytest.raises(ValueError):
            AmountMismatch(weight=1.5)


class TestScorer:
    def test_noisy_or(self):
        assert FraudScorer.combine([]) == 0
        assert FraudScorer.combine([0.594, 0.495]) == pytest.approx(1 - 0.406 * 0.505)

    def test_reference_scores(self):
        scorer = FraudScorer(default_signal_rules())
        assert scorer.assess(load_fixture_store("CLM-SYN-001")).risk == RiskLevel.LOW
        high = scorer.assess(load_fixture_store("CLM-SYN-003"))
        assert high.score == pytest.approx(0.795, abs=1e-3)
        assert high.risk == RiskLevel.HIGH
        assert high.signals == ["estimate_before_incident", "amount_mismatch"]

    def test_low_score_on_little_evidence_is_unknown(self):
        assessment = FraudScorer(default_signal_rules()).assess(load_fixture_store("CLM-SYN-002"))
        assert assessment.score == pytest.approx(0.21)
        assert assessment.risk == RiskLevel.UNKNOWN
        assert "amount_mismatch" in assessment.not_evaluable

    def test_thresholds_are_configurable(self):
        scorer = FraudScorer(default_signal_rules(), RiskThresholds(medium=0.1, high=0.9))
        assert scorer.assess(load_fixture_store("CLM-SYN-003")).risk == RiskLevel.MEDIUM

    def test_rule_names_must_be_unique(self):
        with pytest.raises(ValueError):
            FraudScorer([AmountMismatch(), AmountMismatch()])

    def test_analyze_writes_into_the_store(self):
        store = load_fixture_store("CLM-SYN-001")
        FraudScorer(default_signal_rules()).analyze(store)
        assert store.fraud is not None
