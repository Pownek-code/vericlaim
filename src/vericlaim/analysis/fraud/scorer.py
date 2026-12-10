"""Combine signal rules into one fraud assessment.

Noisy-OR: ``score = 1 - prod(1 - weight_i * confidence_i)`` over the fired signals.
The score stays in [0, 1], every extra signal raises it with diminishing returns, and
each signal's contribution can be stated on its own.
"""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from vericlaim.analysis.base import StoreAnalyzer
from vericlaim.analysis.fraud.signals import EvaluationStatus, SignalEvaluation, SignalRule
from vericlaim.schemas import EvidenceStore, FraudAssessment, RiskLevel


@dataclass(frozen=True)
class RiskThresholds:
    """Where the score bands start.

    ``min_evaluable_share``: if the rules that could be checked carry less than this
    share of the total weight, a low score means "not enough was checked", so the risk
    is ``unknown`` rather than ``low``.
    """

    medium: float = 0.30
    high: float = 0.60
    min_evaluable_share: float = 0.5


class FraudScorer(StoreAnalyzer):
    """Run every signal rule on a store and write the combined assessment."""

    name = "fraud"

    def __init__(
        self, rules: Sequence[SignalRule], thresholds: RiskThresholds | None = None
    ) -> None:
        names = [rule.name for rule in rules]
        if len(set(names)) != len(names):
            raise ValueError("Signal rule names must be unique")
        self.rules = tuple(rules)
        self.thresholds = thresholds or RiskThresholds()

    def analyze(self, store: EvidenceStore) -> None:
        store.fraud = self.assess(store)

    def evaluate(self, store: EvidenceStore) -> tuple[SignalEvaluation, ...]:
        """Return every rule's evaluation, in rule order."""
        return tuple(rule.evaluate(store) for rule in self.rules)

    def assess(self, store: EvidenceStore) -> FraudAssessment:
        """Compute the assessment without writing it."""
        evaluations = self.evaluate(store)
        fired = [e.signal for e in evaluations if e.signal is not None]
        score = round(self.combine(s.contribution for s in fired), 4)
        return FraudAssessment(
            score=score,
            signals=[signal.name for signal in fired],
            risk=self.risk_level(score, self.evaluable_share(evaluations)),
            signal_details=tuple(fired),
            not_evaluable=tuple(
                e.rule for e in evaluations if e.status == EvaluationStatus.NOT_EVALUABLE
            ),
        )

    @staticmethod
    def combine(contributions: Iterable[float]) -> float:
        """Noisy-OR of independent contributions."""
        return 1.0 - math.prod(1.0 - c for c in contributions)

    def evaluable_share(self, evaluations: Sequence[SignalEvaluation]) -> float:
        """Return the share of total weight carried by the rules that could be checked."""
        weights = {rule.name: rule.weight for rule in self.rules}
        total = sum(weights.values())
        if total == 0:
            return 0.0
        checked = sum(
            weights[e.rule] for e in evaluations if e.status != EvaluationStatus.NOT_EVALUABLE
        )
        return checked / total

    def risk_level(self, score: float, evaluable_share: float) -> RiskLevel:
        """Map a score to a band; a low score on too little evidence is ``unknown``."""
        if score >= self.thresholds.high:
            return RiskLevel.HIGH
        if score >= self.thresholds.medium:
            return RiskLevel.MEDIUM
        if evaluable_share < self.thresholds.min_evaluable_share:
            return RiskLevel.UNKNOWN
        return RiskLevel.LOW
