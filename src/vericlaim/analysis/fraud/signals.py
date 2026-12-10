"""The signal-rule interface and the three outcomes a rule can have."""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar

from vericlaim.analysis.facts import min_confidence
from vericlaim.schemas import EvidenceStore, FraudSignal


class EvaluationStatus(StrEnum):
    """``NOT_EVALUABLE`` is not ``CLEAN``: the facts needed to check were missing."""

    FIRED = "fired"
    CLEAN = "clean"
    NOT_EVALUABLE = "not_evaluable"


@dataclass(frozen=True)
class SignalEvaluation:
    """The result of one rule on one store."""

    rule: str
    status: EvaluationStatus
    signal: FraudSignal | None = None
    reason: str = ""


class SignalRule(ABC):
    """One red-flag rule: a pure function of the store.

    Subclasses set ``name`` and ``default_weight`` and implement ``evaluate``. The
    weight can be overridden at construction, so tuning never edits the rule itself.
    """

    name: ClassVar[str]
    default_weight: ClassVar[float]

    def __init__(self, weight: float | None = None) -> None:
        self.weight = self.default_weight if weight is None else weight
        if not 0 <= self.weight <= 1:
            raise ValueError(f"{self.name}: weight must be in [0, 1]")

    @abstractmethod
    def evaluate(self, store: EvidenceStore) -> SignalEvaluation:
        """Check the rule against the facts of ``store``."""

    # Helpers for subclasses -------------------------------------------------------

    def fired(self, store: EvidenceStore, cites: Sequence[str], message: str) -> SignalEvaluation:
        """Build a fired evaluation; its confidence is the weakest cited fact's."""
        signal = FraudSignal.create(
            name=self.name,
            weight=self.weight,
            confidence=min_confidence(store, cites),
            cites=tuple(cites),
            message=message,
        )
        return SignalEvaluation(self.name, EvaluationStatus.FIRED, signal=signal)

    def clean(self) -> SignalEvaluation:
        """Build an evaluation for a rule that was checked and did not fire."""
        return SignalEvaluation(self.name, EvaluationStatus.CLEAN)

    def not_evaluable(self, reason: str) -> SignalEvaluation:
        """Build an evaluation for a rule whose facts are missing."""
        return SignalEvaluation(self.name, EvaluationStatus.NOT_EVALUABLE, reason=reason)
