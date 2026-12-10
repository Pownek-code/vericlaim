"""Data shapes shared by every stage. This package holds no logic and imports nothing
from the rest of the project, so every other layer can depend on it."""

from vericlaim.schemas.assessment import (
    ConsistencyAssessment,
    ConsistencyIssue,
    ConsistencyStatus,
    FraudAssessment,
    FraudSignal,
    IssueSeverity,
    RiskLevel,
)
from vericlaim.schemas.catalogue import ClauseTopic, Fact, Prefix, clause_fact_id, image_fact_id
from vericlaim.schemas.claim import Attachment, AttachmentKind, Claim, Incident, Policy
from vericlaim.schemas.decision import Decision, Outcome, Route
from vericlaim.schemas.evidence import (
    AgentRun,
    AgentStatus,
    DuplicateEvidenceError,
    EvidenceItem,
    EvidenceStore,
    IncompleteStoreError,
    SourceType,
)
from vericlaim.schemas.vocabulary import Coverage, IncidentType, Severity, Zone

__all__ = [
    "AgentRun",
    "AgentStatus",
    "Attachment",
    "AttachmentKind",
    "Claim",
    "ClauseTopic",
    "ConsistencyAssessment",
    "ConsistencyIssue",
    "ConsistencyStatus",
    "Coverage",
    "Decision",
    "DuplicateEvidenceError",
    "EvidenceItem",
    "EvidenceStore",
    "Fact",
    "FraudAssessment",
    "FraudSignal",
    "Incident",
    "IncidentType",
    "IncompleteStoreError",
    "IssueSeverity",
    "Outcome",
    "Policy",
    "Prefix",
    "RiskLevel",
    "Route",
    "Severity",
    "SourceType",
    "Zone",
    "clause_fact_id",
    "image_fact_id",
]
