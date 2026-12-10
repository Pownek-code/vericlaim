"""Each perception agent on real inputs and on broken ones."""

from pathlib import Path

import pytest

from tests.conftest import DATA_DIR
from vericlaim.agents import (
    DocumentAgent,
    FormAgent,
    ImageAgent,
    PolicyAgent,
    SvgMetadataAnalyzer,
)
from vericlaim.agents.document import parse_amount, parse_day
from vericlaim.agents.images import UnreadableImageError
from vericlaim.ingestion import (
    ClaimLoader,
    PolicyRegister,
    SampleClaimAdapter,
    SyntheticClaimAdapter,
)
from vericlaim.schemas import AgentStatus, Attachment, AttachmentKind, Fact, Severity, Zone

LOADER = ClaimLoader([SyntheticClaimAdapter(), SampleClaimAdapter()])
SYNTHETIC = {
    r.claim_id: r.claim for r in LOADER.load(DATA_DIR / "synthetic-dataset" / "claims.json")
}
DEMO = LOADER.load(DATA_DIR / "sample-claim" / "claim.json")[0].claim
REGISTER = PolicyRegister.from_file(DATA_DIR / "synthetic-dataset" / "policies.json")


def _ids(result):
    return [fact.evidence_id for fact in result.facts]


class TestFormAgent:
    def test_declared_fields(self):
        result = FormAgent().run(SYNTHETIC["CLM-SYN-003"])
        assert result.status == AgentStatus.OK
        description = result.facts[2]
        assert description.attributes["severity_declared"] == "severe"
        assert Fact.FORM_DECLARED_AT not in _ids(result)

    def test_inferred_type_and_declaration_delay(self):
        facts = {f.evidence_id: f for f in FormAgent().run(DEMO).facts}
        assert facts[Fact.FORM_INCIDENT_TYPE].attributes == {"type": "collision", "inferred": True}
        assert facts[Fact.FORM_INCIDENT_TYPE].confidence == 0.7
        assert facts[Fact.FORM_DECLARED_AT].attributes == {"date": "2026-11-18", "delay_days": 1}

    def test_missing_fields_are_reported(self):
        claim = SYNTHETIC["CLM-SYN-001"].model_copy(
            update={"incident": SYNTHETIC["CLM-SYN-001"].incident.model_copy(update={"date": None})}
        )
        result = FormAgent().run(claim)
        assert result.status == AgentStatus.LOW_QUALITY
        assert Fact.FORM_INCIDENT_DATE not in _ids(result)


class TestPolicyAgent:
    def test_register_policy(self):
        result = PolicyAgent(REGISTER).run(SYNTHETIC["CLM-SYN-004"])
        assert _ids(result) == [Fact.POLICY_PERIOD, Fact.POLICY_COVERAGE, Fact.POLICY_DEDUCTIBLE]
        assert result.facts[0].source_ref == "policies.json#POL-SYN-AUTO-004"

    def test_embedded_policy_without_dates(self):
        result = PolicyAgent(REGISTER).run(DEMO)
        assert result.status == AgentStatus.LOW_QUALITY
        assert Fact.POLICY_PERIOD not in _ids(result)
        assert result.facts[0].attributes["coverage"] == ["collision_damage"]

    def test_unknown_policy(self):
        claim = SYNTHETIC["CLM-SYN-001"].model_copy(update={"policy_id": "POL-NOPE"})
        result = PolicyAgent(REGISTER).run(claim)
        assert result.status == AgentStatus.EXTRACTION_FAILED
        assert result.facts == ()


class TestDocumentAgent:
    def test_estimate_fields(self):
        result = DocumentAgent().run(SYNTHETIC["CLM-SYN-001"])
        facts = {f.evidence_id: f for f in result.facts}
        assert facts[Fact.ESTIMATE_AMOUNT].attributes == {"amount_eur": 1850.0}
        assert facts[Fact.ESTIMATE_AMOUNT].source_ref == "repair-estimate.txt#Montant total TTC"
        assert facts[Fact.ESTIMATE_ZONE].attributes["zones"] == ["left", "front"]

    def test_no_document_is_skipped(self):
        assert DocumentAgent().run(SYNTHETIC["CLM-SYN-002"]).status == AgentStatus.SKIPPED

    def test_missing_file_fails_without_crashing(self):
        claim = SYNTHETIC["CLM-SYN-001"].model_copy(
            update={
                "attachments": (
                    Attachment(
                        kind=AttachmentKind.DOCUMENT, reference="x.txt", path=Path("/nope/x.txt")
                    ),
                )
            }
        )
        result = DocumentAgent().run(claim)
        assert result.status == AgentStatus.EXTRACTION_FAILED
        assert "x.txt" in result.errors[0]

    def test_document_without_fields(self, tmp_path):
        path = tmp_path / "note.txt"
        path.write_text("Hello, nothing useful here")
        claim = SYNTHETIC["CLM-SYN-001"].model_copy(
            update={
                "attachments": (
                    Attachment(kind=AttachmentKind.DOCUMENT, reference="note.txt", path=path),
                )
            }
        )
        assert DocumentAgent().run(claim).status == AgentStatus.EXTRACTION_FAILED

    @pytest.mark.parametrize(
        ("raw", "value"),
        [("1850 EUR", 1850.0), ("1 850,50 €", 1850.5), ("2.300,00 EUR", 2300.0), ("n/a", None)],
    )
    def test_parse_amount(self, raw, value):
        assert parse_amount(raw) == value

    def test_parse_day(self):
        assert parse_day("18/11/2026").isoformat() == "2026-11-18"
        assert parse_day("2026-13-01") is None


class TestImages:
    def test_svg_baseline(self):
        finding = SvgMetadataAnalyzer().analyze(DATA_DIR / "sample-claim" / "damage-left-side.svg")
        assert finding.zones == (Zone.LEFT, Zone.FRONT)
        assert finding.damaged is True
        assert finding.severity == Severity.UNKNOWN
        assert finding.confidence == 0.6

    def test_undamaged_view(self):
        finding = SvgMetadataAnalyzer().analyze(DATA_DIR / "sample-claim" / "damage-rear-view.svg")
        assert (finding.zones, finding.damaged, finding.severity) == (
            (Zone.REAR,),
            False,
            Severity.NONE,
        )

    def test_non_svg_is_unreadable(self, tmp_path):
        with pytest.raises(UnreadableImageError):
            SvgMetadataAnalyzer().analyze(tmp_path / "photo.jpg")

    def test_agent_keeps_going_after_a_bad_image(self, tmp_path):
        broken = tmp_path / "broken.svg"
        broken.write_text("<svg")
        claim = DEMO.model_copy(
            update={
                "attachments": (
                    *DEMO.attachments_of(AttachmentKind.IMAGE)[:1],
                    Attachment(kind=AttachmentKind.IMAGE, reference="broken.svg", path=broken),
                )
            }
        )
        result = ImageAgent(SvgMetadataAnalyzer()).run(claim)
        assert result.status == AgentStatus.LOW_QUALITY
        assert _ids(result) == ["ev-image-left-side"]
