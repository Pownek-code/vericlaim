"""Analysis stages (layer 2): read the facts of a store, write one judgement into it.

They never open a file and never see the raw claim: the store is their only input.
"""

from vericlaim.analysis.base import StoreAnalyzer
from vericlaim.analysis.consistency import ConsistencyAuditor, ConsistencyCheck, default_checks
from vericlaim.analysis.fraud import FraudScorer, RiskThresholds, SignalRule, default_signal_rules

__all__ = [
    "ConsistencyAuditor",
    "ConsistencyCheck",
    "FraudScorer",
    "RiskThresholds",
    "SignalRule",
    "StoreAnalyzer",
    "default_checks",
    "default_signal_rules",
]
