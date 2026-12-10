"""Cross-source consistency checks."""

import pytest

from tests.conftest import load_fixture_store
from vericlaim.analysis import ConsistencyAuditor, default_checks
from vericlaim.analysis.facts import zones_match, zones_overlap
from vericlaim.schemas import ConsistencyStatus, IssueSeverity, Zone


def _assess(claim_id):
    return ConsistencyAuditor(default_checks()).assess(load_fixture_store(claim_id))


class TestZones:
    def test_side_matches_left_and_right_only(self):
        assert zones_match(Zone.SIDE, Zone.LEFT)
        assert zones_match(Zone.RIGHT, Zone.SIDE)
        assert not zones_match(Zone.SIDE, Zone.FRONT)
        assert zones_overlap({Zone.SIDE}, {Zone.LEFT, Zone.FRONT})
        assert not zones_overlap({Zone.REAR}, {Zone.LEFT, Zone.FRONT})


class TestAuditor:
    @pytest.mark.parametrize(
        ("claim_id", "status"),
        [
            ("CLM-SYN-001", ConsistencyStatus.CONSISTENT),
            ("CLM-SYN-002", ConsistencyStatus.AMBIGUOUS),
            ("CLM-SYN-003", ConsistencyStatus.INCONSISTENT),
            ("CLM-SYN-004", ConsistencyStatus.INCONSISTENT),
        ],
    )
    def test_reference_statuses(self, claim_id, status):
        assert _assess(claim_id).status == status

    def test_003_has_date_and_amount_contradictions(self):
        checks = {i.check: i.severity for i in _assess("CLM-SYN-003").issue_details}
        assert checks["date_order"] == IssueSeverity.HARD
        assert checks["amount_agreement"] == IssueSeverity.HARD

    def test_002_missing_estimate_is_reported(self):
        assessment = _assess("CLM-SYN-002")
        assert "missing_source:estimate" in assessment.not_evaluable
        assert any(i.check == "image_damage" for i in assessment.issue_details)

    def test_004_engine_failure_with_body_estimate(self):
        checks = {i.check for i in _assess("CLM-SYN-004").issue_details}
        assert "incident_damage_type" in checks

    def test_every_issue_cites_existing_facts(self):
        for claim_id in ("CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"):
            store = load_fixture_store(claim_id)
            for issue in ConsistencyAuditor(default_checks()).assess(store).issue_details:
                assert all(store.has(cite) for cite in issue.cites)
