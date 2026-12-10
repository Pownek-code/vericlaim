"""Judgements computed from the EvidenceStore: fraud risk and consistency.

Both keep the official schema's plain-string lists (``signals`` and ``issues``) and add
declared extension fields with the structured details, so an exported store still
validates against ``contracts/evidence-store.schema.json``.
"""

import math
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class RiskLevel(StrEnum):
    """Fraud risk band. ``UNKNOWN`` means too little could be checked to say."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    UNKNOWN = "unknown"


class FraudSignal(BaseModel):
    """One red flag, with the facts it relied on.

    ``weight`` is how strong the flag is by design; ``confidence`` is how sure we are of
    the facts behind it; ``contribution`` is their product, the probability this flag
    alone adds to the risk.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1)
    weight: float = Field(ge=0, le=1)
    confidence: float = Field(ge=0, le=1)
    contribution: float = Field(ge=0, le=1)
    cites: tuple[str, ...] = Field(min_length=1)
    message: str = Field(min_length=1)

    @classmethod
    def create(
        cls,
        name: str,
        weight: float,
        confidence: float,
        cites: tuple[str, ...],
        message: str,
    ) -> "FraudSignal":
        """Build a signal, computing its contribution."""
        return cls(
            name=name,
            weight=weight,
            confidence=confidence,
            contribution=round(weight * confidence, 4),
            cites=cites,
            message=message,
        )

    @model_validator(mode="after")
    def _contribution_matches(self) -> "FraudSignal":
        if not math.isclose(self.contribution, self.weight * self.confidence, abs_tol=1e-3):
            raise ValueError("contribution must equal weight * confidence")
        return self


class FraudAssessment(BaseModel):
    """The fraud aggregator's result.

    ``signals`` (names only) is the official field; the extension fields default to
    empty so the organisers' example store still loads.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    score: float = Field(ge=0, le=1)
    signals: list[str]
    risk: RiskLevel | None = None
    signal_details: tuple[FraudSignal, ...] = ()
    not_evaluable: tuple[str, ...] = ()


class ConsistencyStatus(StrEnum):
    """Do the sources agree?"""

    CONSISTENT = "consistent"
    AMBIGUOUS = "ambiguous"
    INCONSISTENT = "inconsistent"


class IssueSeverity(StrEnum):
    """A hard issue is a factual contradiction; a soft one is a mismatch to look at."""

    HARD = "hard"
    SOFT = "soft"


class ConsistencyIssue(BaseModel):
    """One disagreement between sources."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    check: str = Field(min_length=1)
    severity: IssueSeverity
    message: str = Field(min_length=1)
    cites: tuple[str, ...] = Field(min_length=1)


class ConsistencyAssessment(BaseModel):
    """The consistency auditor's result. ``issues`` (messages) is the official field."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    status: ConsistencyStatus
    issues: list[str]
    issue_details: tuple[ConsistencyIssue, ...] = ()
    not_evaluable: tuple[str, ...] = ()
