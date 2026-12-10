"""Both claim formats become the same internal Claim; bad records are reported."""

import datetime as dt
import json

from tests.conftest import DATA_DIR
from vericlaim.ingestion import (
    ClaimLoader,
    PolicyRegister,
    SampleClaimAdapter,
    SyntheticClaimAdapter,
)
from vericlaim.schemas import AttachmentKind

LOADER = ClaimLoader([SyntheticClaimAdapter(), SampleClaimAdapter()])


def test_synthetic_format():
    records = LOADER.load(DATA_DIR / "synthetic-dataset" / "claims.json")
    assert [r.claim_id for r in records] == [
        "CLM-SYN-001",
        "CLM-SYN-002",
        "CLM-SYN-003",
        "CLM-SYN-004",
    ]
    claim = records[0].claim
    assert claim.policy_id == "POL-SYN-AUTO-001"
    assert claim.incident.date == dt.date(2026, 11, 17)
    assert claim.declared_amount_eur == 1850
    assert [a.kind for a in claim.attachments] == [AttachmentKind.IMAGE, AttachmentKind.DOCUMENT]
    assert all(a.path.exists() for a in claim.attachments)
    assert claim.ref("incident.date") == "claims.json#CLM-SYN-001/incident/date"


def test_sample_format():
    [record] = LOADER.load(DATA_DIR / "sample-claim" / "claim.json")
    claim = record.claim
    assert claim.embedded_policy.deductible_eur == 300
    assert claim.embedded_policy.effective_from is None
    assert claim.declared_amount_eur == 1850
    assert claim.incident.type is None
    assert claim.declared_at.date() == dt.date(2026, 11, 18)
    assert len(claim.attachments_of(AttachmentKind.IMAGE)) == 3
    assert claim.ref("declared_amount_eur") == "claim.json#/incident/estimated_amount_eur"


def test_invalid_records_are_reported_not_dropped(tmp_path):
    path = tmp_path / "claims.json"
    path.write_text(
        json.dumps(
            [
                {"claim_id": "BAD-DATE", "policy_id": "P", "incident": {"date": "17/13/2026"}},
                {"policy_id": "P"},
                {"claim_id": "ODD", "something": "else"},
                "not an object",
            ]
        )
    )
    records = LOADER.load(path)
    assert [r.ok for r in records] == [False] * 4
    assert records[0].claim_id == "BAD-DATE"
    assert "incident" in records[0].error
    assert records[2].error == "Unknown claim format"


def test_unreadable_file(tmp_path):
    path = tmp_path / "broken.json"
    path.write_text("{not json")
    [record] = LOADER.load(path)
    assert not record.ok and "Cannot read" in record.error


def test_policy_register():
    register = PolicyRegister.from_file(DATA_DIR / "synthetic-dataset" / "policies.json")
    assert len(register) == 4
    assert register.get("POL-SYN-AUTO-003").coverage == ("collision_damage",)
    assert register.get("missing") is None
    assert register.ref("POL-SYN-AUTO-003") == "policies.json#POL-SYN-AUTO-003"
