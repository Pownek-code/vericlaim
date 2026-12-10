"""The data contract: the EvidenceStore and the decision obey the rules they document."""

import json

import jsonschema
import pytest
from pydantic import ValidationError

from tests.conftest import DATA_DIR, REFERENCE_CASES, load_fixture_store
from vericlaim.schemas import (
    ClauseTopic,
    ConsistencyAssessment,
    ConsistencyStatus,
    Decision,
    DuplicateEvidenceError,
    EvidenceItem,
    EvidenceStore,
    Fact,
    FraudAssessment,
    FraudSignal,
    IncompleteStoreError,
    Outcome,
    Prefix,
    RiskLevel,
    Route,
    SourceType,
    clause_fact_id,
    image_fact_id,
)


def _fact(evidence_id: str, **attributes) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=evidence_id,
        source_type=SourceType.FORM,
        claim="A statement.",
        confidence=1.0,
        attributes=attributes,
    )


class TestCompatibilityWithOfficialContract:
    def test_organisers_example_store_loads(self):
        text = (DATA_DIR / "sample-claim" / "expected-evidence-store.json").read_text()
        store = EvidenceStore.from_json(text)
        assert store.claim_id == "CLM-DEMO-001"
        assert store.is_complete

    def test_completed_store_validates_against_official_schema(self, official_schema):
        store = load_fixture_store("CLM-SYN-003")
        store.fraud = FraudAssessment(score=0.5, signals=["s"], risk=RiskLevel.MEDIUM)
        store.consistency = ConsistencyAssessment(status=ConsistencyStatus.CONSISTENT, issues=[])
        jsonschema.validate(json.loads(store.to_json()), official_schema)


class TestFixtures:
    @pytest.mark.parametrize("claim_id", REFERENCE_CASES)
    def test_fixture_loads_with_unique_ids(self, claim_id):
        store = load_fixture_store(claim_id)
        assert store.claim_id == claim_id
        assert len(store.evidence_ids()) == len(store.evidences)

    @pytest.mark.parametrize("claim_id", REFERENCE_CASES)
    def test_fixture_is_perception_output_only(self, claim_id):
        store = load_fixture_store(claim_id)
        assert not store.is_complete
        assert store.by_prefix(Prefix.CLAUSE) == ()

    def test_absences_are_visible(self):
        assert not load_fixture_store("CLM-SYN-002").by_prefix(Prefix.ESTIMATE)
        assert not load_fixture_store("CLM-SYN-004").by_prefix(Prefix.IMAGE)


class TestEvidenceStoreRules:
    def test_duplicate_ids_rejected_on_add(self):
        store = EvidenceStore(claim_id="C")
        store.add(_fact("ev-form-a"))
        with pytest.raises(DuplicateEvidenceError):
            store.add(_fact("ev-form-a"))

    def test_duplicate_ids_rejected_on_load(self):
        with pytest.raises(ValidationError):
            EvidenceStore(claim_id="C", evidences=(_fact("ev-form-a"), _fact("ev-form-a")))

    def test_facts_are_frozen(self):
        item = _fact("ev-form-a")
        with pytest.raises(ValidationError):
            item.confidence = 0.1

    def test_fact_list_cannot_be_appended_in_place(self):
        store = EvidenceStore(claim_id="C")
        with pytest.raises(AttributeError):
            store.evidences.append(_fact("ev-form-a"))

    def test_bad_identifier_rejected(self):
        with pytest.raises(ValidationError):
            _fact("Estimate Amount")

    def test_confidence_bounds(self):
        with pytest.raises(ValidationError):
            EvidenceItem(evidence_id="ev-form-a", source_type="form", claim="x", confidence=1.2)

    def test_unknown_field_rejected(self):
        with pytest.raises(ValidationError):
            EvidenceStore(claim_id="C", unexpected=True)

    def test_value_lookup_and_absence(self):
        store = EvidenceStore(claim_id="C")
        store.add(_fact(Fact.FORM_DECLARED_AMOUNT, amount_eur=10))
        assert store.value(Fact.FORM_DECLARED_AMOUNT, "amount_eur") == 10
        assert store.value(Fact.ESTIMATE_AMOUNT, "amount_eur") is None
        assert store.value(Fact.ESTIMATE_AMOUNT, "amount_eur", default=0) == 0

    def test_clause_ids_come_only_from_retrieved_clause_facts(self):
        store = EvidenceStore(claim_id="C")
        store.add(
            EvidenceItem(
                evidence_id=clause_fact_id(ClauseTopic.EXCLUSION),
                source_type=SourceType.CONTRACT,
                claim="Clause text.",
                confidence=0.9,
                attributes={"clause_id": "C-02", "topic": "exclusion"},
            ),
            _fact("ev-form-note", clause_id="C-09"),
        )
        assert store.clause_ids() == {"C-02"}
        assert store.clause_for(ClauseTopic.EXCLUSION).attributes["clause_id"] == "C-02"
        assert store.clause_for(ClauseTopic.FRAUD) is None

    def test_ensure_complete(self):
        store = EvidenceStore(claim_id="C")
        with pytest.raises(IncompleteStoreError):
            store.ensure_complete()

    def test_json_round_trip(self):
        store = load_fixture_store("CLM-SYN-001")
        assert EvidenceStore.from_json(store.to_json()) == store


class TestCatalogue:
    @pytest.mark.parametrize(
        ("stem", "expected"),
        [
            ("damage-left-side", "ev-image-left-side"),
            ("Front Bumper", "ev-image-front-bumper"),
            ("damage-", "ev-image-image"),
        ],
    )
    def test_image_fact_id(self, stem, expected):
        assert image_fact_id(stem) == expected

    def test_clause_fact_id(self):
        assert clause_fact_id(ClauseTopic.DEDUCTIBLE) == "ev-clause-deductible"


class TestAssessmentsAndDecision:
    def test_signal_contribution_is_checked(self):
        signal = FraudSignal.create("s", 0.6, 0.99, ("ev-form-a",), "m")
        assert signal.contribution == pytest.approx(0.594)
        with pytest.raises(ValidationError):
            FraudSignal(
                name="s", weight=0.6, confidence=1.0, contribution=0.1, cites=("x",), message="m"
            )

    def _decision(self, **overrides) -> Decision:
        values = {
            "claim_id": "C",
            "decision": Outcome.COVERED,
            "route": Route.AUTOMATIC,
            "rule_fired": "R6",
            "fraud_score": 0.0,
            "fraud_risk": RiskLevel.LOW,
            "consistency_status": ConsistencyStatus.CONSISTENT,
            "eligible_amount_eur": 1550.0,
            "citations": ("ev-pdf-estimate-amount", "C-05"),
            "confidence": 0.99,
            "needs_human_review": False,
            "explanation": "Covered.",
        }
        values.update(overrides)
        return Decision(**values)

    def test_valid_decision_and_results_format(self):
        decision = self._decision()
        assert decision.clause_citations == ("C-05",)
        assert decision.evidence_citations == ("ev-pdf-estimate-amount",)
        assert decision.to_results_dict()["route"] == "automatic"

    def test_review_flag_must_match_route(self):
        with pytest.raises(ValidationError):
            self._decision(route=Route.HUMAN_REVIEW)

    def test_amount_only_when_covered(self):
        with pytest.raises(ValidationError):
            self._decision(decision=Outcome.NOT_COVERED)

    def test_malformed_citation_rejected(self):
        with pytest.raises(ValidationError):
            self._decision(citations=("clause five",))

    def test_decision_needs_a_citation(self):
        with pytest.raises(ValidationError):
            self._decision(citations=())
