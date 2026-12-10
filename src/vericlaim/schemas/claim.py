"""The internal shape of a claim, whatever format it arrived in.

Input adapters convert each external format into a ``Claim``; nothing after them knows
the external formats exist.
"""

import datetime as dt
from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class AttachmentKind(StrEnum):
    """What kind of specialist an attachment is for, decided from its content type."""

    IMAGE = "image"
    DOCUMENT = "document"
    UNKNOWN = "unknown"


class Attachment(BaseModel):
    """One file joined to a claim.

    ``reference`` is the path exactly as the claim wrote it; ``path`` is where it
    resolves on disk. The file may not exist: validation reports that.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: AttachmentKind
    reference: str = Field(min_length=1)
    path: Path


class Incident(BaseModel):
    """What the policyholder declares happened."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    date: dt.date | None = None
    type: str | None = None
    description: str = ""


class Policy(BaseModel):
    """An insurance policy, as found in the policy register or embedded in a claim."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    policy_id: str = Field(min_length=1)
    product: str | None = None
    effective_from: dt.date | None = None
    effective_to: dt.date | None = None
    coverage: tuple[str, ...] = ()
    deductible_eur: float | None = Field(default=None, ge=0)


class Claim(BaseModel):
    """A claim in the internal shape every stage works with.

    Missing information stays ``None`` rather than being invented: a missing value is
    itself evidence for later stages.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    claim_id: str = Field(min_length=1)
    domain: Literal["auto"] = "auto"
    source: str = Field(min_length=1, description="Where the record came from.")
    policy_id: str | None = None
    embedded_policy: Policy | None = None
    incident: Incident = Incident()
    declared_amount_eur: float | None = None
    declared_at: dt.datetime | None = None
    reported_by: str | None = None
    attachments: tuple[Attachment, ...] = ()
    refs: dict[str, str] = Field(
        default_factory=dict,
        description="Where each field was read in the source record, e.g. "
        "``{'incident.date': 'claims.json#CLM-SYN-001/incident/date'}``.",
    )

    def ref(self, field: str) -> str:
        """Return the source reference of a field (empty if unknown)."""
        return self.refs.get(field, "")

    def attachments_of(self, kind: AttachmentKind) -> tuple[Attachment, ...]:
        """Return the attachments of one kind, in the order the claim lists them."""
        return tuple(item for item in self.attachments if item.kind == kind)
