"""The arbiter's output: a decision that can be traced back to facts and clauses."""

import re
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vericlaim.schemas.assessment import ConsistencyStatus, FraudSignal, RiskLevel
from vericlaim.schemas.catalogue import CLAUSE_ID_PATTERN, EVIDENCE_ID_PATTERN


class Outcome(StrEnum):
    """Coverage determination."""

    COVERED = "covered"
    NOT_COVERED = "not_covered"
    UNDETERMINED = "undetermined"


class Route(StrEnum):
    """Who handles the claim next."""

    AUTOMATIC = "automatic"
    HUMAN_REVIEW = "human_review"
    FRAUD_REVIEW = "fraud_review"


class Decision(BaseModel):
    """A decision with everything needed to audit it.

    ``citations`` mixes fact ids (``ev-…``) and contract clause ids (``C-01``…), as the
    organisers' example does. ``rule_trail`` lists every rule evaluated, in order, and
    whether it fired; ``status_trail`` records named states such as ``citation_invalid``.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    claim_id: str = Field(min_length=1)
    decision: Outcome
    route: Route
    rule_fired: str = Field(min_length=1)
    rule_trail: tuple[str, ...] = ()
    fraud_score: float = Field(ge=0, le=1)
    fraud_risk: RiskLevel
    fraud_signals: tuple[FraudSignal, ...] = ()
    consistency_status: ConsistencyStatus
    eligible_amount_eur: float | None = None
    citations: tuple[str, ...] = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    needs_human_review: bool
    explanation: str = Field(min_length=1)
    status_trail: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _coherent(self) -> "Decision":
        if self.needs_human_review != (self.route != Route.AUTOMATIC):
            raise ValueError("needs_human_review must be true exactly when route is not automatic")
        if (self.eligible_amount_eur is not None) != (self.decision == Outcome.COVERED):
            raise ValueError("eligible_amount_eur is set exactly when the claim is covered")
        for citation in self.citations:
            is_fact = re.match(EVIDENCE_ID_PATTERN, citation)
            if not (is_fact or re.match(CLAUSE_ID_PATTERN, citation)):
                raise ValueError(f"Malformed citation: {citation!r}")
        return self

    @property
    def evidence_citations(self) -> tuple[str, ...]:
        """Return the cited fact ids."""
        return tuple(c for c in self.citations if c.startswith("ev-"))

    @property
    def clause_citations(self) -> tuple[str, ...]:
        """Return the cited contract clause ids."""
        return tuple(c for c in self.citations if re.match(CLAUSE_ID_PATTERN, c))

    def to_results_dict(self) -> dict[str, Any]:
        """Return the decision in the format of ``RESULTS_EXPECTATIONS.md``.

        Signals are reduced to their names there; the full decision keeps the details.
        """
        return {
            "claim_id": self.claim_id,
            "decision": self.decision.value,
            "route": self.route.value,
            "fraud_score": self.fraud_score,
            "fraud_signals": [signal.name for signal in self.fraud_signals],
            "eligible_amount_eur": self.eligible_amount_eur,
            "citations": list(self.citations),
            "confidence": self.confidence,
            "needs_human_review": self.needs_human_review,
            "explanation": self.explanation,
        }
