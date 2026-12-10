"""Fraud risk: independent, named signal rules combined by a noisy-OR scorer."""

from vericlaim.analysis.fraud.rules import (
    AmountMismatch,
    DeclaredZoneNotDamaged,
    EstimateBeforeIncident,
    IncidentNearPolicyStart,
    LateDeclaration,
    SeverityMismatch,
    default_signal_rules,
)
from vericlaim.analysis.fraud.scorer import FraudScorer, RiskThresholds
from vericlaim.analysis.fraud.signals import EvaluationStatus, SignalEvaluation, SignalRule

__all__ = [
    "AmountMismatch",
    "DeclaredZoneNotDamaged",
    "EstimateBeforeIncident",
    "EvaluationStatus",
    "FraudScorer",
    "IncidentNearPolicyStart",
    "LateDeclaration",
    "RiskThresholds",
    "SeverityMismatch",
    "SignalEvaluation",
    "SignalRule",
    "default_signal_rules",
]
