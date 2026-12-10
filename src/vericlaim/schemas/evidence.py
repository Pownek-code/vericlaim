"""The EvidenceStore: the single record of what the system believes about a claim.

Rules enforced here:

* **Typed facts.** Every fact matches the official schema (identifier pattern, source
  type, confidence in [0, 1]).
* **Unique identifiers.** Two facts can never share an id, so a citation always points
  to exactly one fact.
* **Add only.** Facts are frozen and the fact list is a tuple: the only way to change
  the store is ``add``, which re-validates it. Nobody edits a fact once written.
* **Absence is visible.** A fact that could not be produced is simply not there; the
  run log (``agent_runs``) says whether a stage ran and how it ended.

``confidence`` measures how sure a stage is that it *read* a value correctly, not
whether the value is true. Judging truth is the job of the fraud and consistency stages.
"""

import re
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from vericlaim.schemas.assessment import ConsistencyAssessment, FraudAssessment
from vericlaim.schemas.catalogue import (
    CLAUSE_ID_PATTERN,
    EVIDENCE_ID_PATTERN,
    ClauseTopic,
    Prefix,
    clause_fact_id,
)


class SourceType(StrEnum):
    """Where a fact came from (official schema values)."""

    FORM = "form"
    IMAGE = "image"
    PDF = "pdf"
    AUDIO = "audio"
    CONTRACT = "contract"


class EvidenceItem(BaseModel):
    """One fact, with its provenance and the confidence it was read with."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    evidence_id: str = Field(pattern=EVIDENCE_ID_PATTERN)
    source_type: SourceType
    source_ref: str = ""
    claim: str = Field(min_length=1)
    confidence: float = Field(ge=0, le=1)
    attributes: dict[str, Any] = Field(default_factory=dict)


class AgentStatus(StrEnum):
    """How a stage ended. Every value but ``OK`` is a named failure, never a crash."""

    OK = "ok"
    LOW_QUALITY = "low_quality"
    EXTRACTION_FAILED = "extraction_failed"
    INVALID_INPUT = "invalid_input"
    SKIPPED = "skipped"
    ERROR = "error"


class AgentRun(BaseModel):
    """One entry of the run log: which stage ran, how it ended, how long it took."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    agent: str = Field(min_length=1)
    status: AgentStatus
    evidence_count: int = Field(default=0, ge=0)
    latency_ms: float = Field(default=0.0, ge=0)
    attempts: int = Field(default=1, ge=1)
    errors: tuple[str, ...] = ()


class DuplicateEvidenceError(ValueError):
    """Raised when a fact id is already in the store."""


class IncompleteStoreError(ValueError):
    """Raised when a stage needs a part of the store that has not been computed yet."""


class EvidenceStore(BaseModel):
    """All facts and judgements about one claim.

    ``fraud`` and ``consistency`` start empty and are filled by the analysis stages;
    ``ensure_complete`` checks they exist before the store is decided on or exported.
    """

    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    claim_id: str = Field(min_length=1)
    domain: Literal["auto"] = "auto"
    evidences: tuple[EvidenceItem, ...] = ()
    fraud: FraudAssessment | None = None
    consistency: ConsistencyAssessment | None = None
    agent_runs: tuple[AgentRun, ...] = ()
    trace_id: str | None = None

    @model_validator(mode="after")
    def _unique_evidence_ids(self) -> "EvidenceStore":
        seen: set[str] = set()
        for item in self.evidences:
            if item.evidence_id in seen:
                raise DuplicateEvidenceError(f"Duplicate evidence_id: {item.evidence_id}")
            seen.add(item.evidence_id)
        return self

    # ------------------------------------------------------------------ writing

    def add(self, *items: EvidenceItem) -> None:
        """Append facts. Raises ``DuplicateEvidenceError`` if an id already exists."""
        existing = self.evidence_ids()
        for item in items:
            if item.evidence_id in existing:
                raise DuplicateEvidenceError(f"Duplicate evidence_id: {item.evidence_id}")
            existing.add(item.evidence_id)
        self.evidences = (*self.evidences, *items)

    def record_run(self, run: AgentRun) -> None:
        """Append an entry to the run log."""
        self.agent_runs = (*self.agent_runs, run)

    # ------------------------------------------------------------------ reading

    def get(self, evidence_id: str) -> EvidenceItem | None:
        """Return the fact with this id, or ``None`` if it is absent."""
        return next((e for e in self.evidences if e.evidence_id == evidence_id), None)

    def has(self, evidence_id: str) -> bool:
        """Tell whether a fact with this id exists."""
        return self.get(evidence_id) is not None

    def by_prefix(self, prefix: str) -> tuple[EvidenceItem, ...]:
        """Return every fact of a family, e.g. all image facts, in insertion order."""
        return tuple(e for e in self.evidences if e.evidence_id.startswith(prefix))

    def value(self, evidence_id: str, key: str, default: Any = None) -> Any:
        """Return one attribute of a fact, or ``default`` if the fact or key is absent."""
        item = self.get(evidence_id)
        return item.attributes.get(key, default) if item else default

    def clause_for(self, topic: ClauseTopic) -> EvidenceItem | None:
        """Return the contract clause retrieved for a decision topic."""
        return self.get(clause_fact_id(topic))

    def evidence_ids(self) -> set[str]:
        """Return the ids of every fact in the store."""
        return {e.evidence_id for e in self.evidences}

    def clause_ids(self) -> set[str]:
        """Return the contract clause ids (``C-01``…) that retrieval put in the store.

        Only these clauses may be cited: a clause that exists in the contract but was
        never retrieved for this claim is not citable.
        """
        clauses: set[str] = set()
        for item in self.by_prefix(Prefix.CLAUSE):
            clause_id = item.attributes.get("clause_id")
            if isinstance(clause_id, str) and re.match(CLAUSE_ID_PATTERN, clause_id):
                clauses.add(clause_id)
        return clauses

    def runs_of(self, agent: str) -> tuple[AgentRun, ...]:
        """Return the run-log entries of one stage."""
        return tuple(run for run in self.agent_runs if run.agent == agent)

    # ------------------------------------------------------------------ lifecycle

    @property
    def is_complete(self) -> bool:
        """Tell whether the analysis stages have filled their parts."""
        return self.fraud is not None and self.consistency is not None

    def ensure_complete(self) -> None:
        """Raise ``IncompleteStoreError`` unless fraud and consistency are computed."""
        missing = [name for name in ("fraud", "consistency") if getattr(self, name) is None]
        if missing:
            raise IncompleteStoreError(f"Store {self.claim_id} lacks: {', '.join(missing)}")

    def to_json(self) -> str:
        """Serialize the store; ``from_json`` reads it back with full validation."""
        return self.model_dump_json(indent=2)

    @classmethod
    def from_json(cls, text: str) -> "EvidenceStore":
        """Load and validate a store serialized with ``to_json`` (or by hand)."""
        return cls.model_validate_json(text)
