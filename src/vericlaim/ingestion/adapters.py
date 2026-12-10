"""One adapter per external claim format.

* ``SyntheticClaimAdapter``: ``synthetic-dataset/claims.json`` records (policy by id,
  attachments as bare paths, amount at top level, incident type given).
* ``SampleClaimAdapter``: ``sample-claim/claim.json`` (embedded policy without dates,
  typed attachments, amount inside the incident, no incident type, declaration time).

Each adapter records, in ``Claim.refs``, where every field was read, so facts can
point back to the exact spot in the source record.
"""

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from vericlaim.schemas import Attachment, AttachmentKind, Claim, Policy

IMAGE_SUFFIXES = {".svg", ".png", ".jpg", ".jpeg", ".webp", ".bmp"}
DOCUMENT_SUFFIXES = {".txt", ".pdf", ".md"}
TYPE_NAMES = {
    "image": AttachmentKind.IMAGE,
    "pdf": AttachmentKind.DOCUMENT,
    "document": AttachmentKind.DOCUMENT,
    "text": AttachmentKind.DOCUMENT,
}


class InvalidClaimError(ValueError):
    """The record cannot be turned into a claim. ``claim_id`` is kept when readable."""

    def __init__(self, message: str, claim_id: str | None = None) -> None:
        super().__init__(message)
        self.claim_id = claim_id


def kind_from_suffix(path: str) -> AttachmentKind:
    suffix = Path(path).suffix.lower()
    if suffix in IMAGE_SUFFIXES:
        return AttachmentKind.IMAGE
    if suffix in DOCUMENT_SUFFIXES:
        return AttachmentKind.DOCUMENT
    return AttachmentKind.UNKNOWN


class ClaimAdapter(ABC):
    """Converts one external record format into a ``Claim``."""

    name: str

    @abstractmethod
    def accepts(self, record: dict[str, Any]) -> bool:
        """Tell whether the record is in this adapter's format."""

    @abstractmethod
    def convert(self, record: dict[str, Any], base_dir: Path, source: str) -> Claim:
        """Build the claim. Raises ``InvalidClaimError`` on an unusable record."""

    @staticmethod
    def _build(claim_id: str | None, **fields: Any) -> Claim:
        if not isinstance(claim_id, str) or not claim_id.strip():
            raise InvalidClaimError("The record has no claim_id")
        try:
            return Claim(claim_id=claim_id, **fields)
        except ValidationError as error:
            problems = "; ".join(
                f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()
            )
            raise InvalidClaimError(problems, claim_id=claim_id) from error


class SyntheticClaimAdapter(ClaimAdapter):
    name = "synthetic"

    def accepts(self, record: dict[str, Any]) -> bool:
        return "policy_id" in record and "policy" not in record

    def convert(self, record: dict[str, Any], base_dir: Path, source: str) -> Claim:
        claim_id = record.get("claim_id")
        incident = record.get("incident") or {}
        prefix = f"{source}#{claim_id}"
        attachments = tuple(
            Attachment(kind=kind_from_suffix(ref), reference=ref, path=(base_dir / ref).resolve())
            for ref in record.get("attachments", [])
            if isinstance(ref, str) and ref
        )
        return self._build(
            claim_id,
            source=prefix,
            policy_id=record.get("policy_id"),
            incident=_incident(incident),
            declared_amount_eur=record.get("estimated_amount_eur"),
            declared_at=record.get("declared_at"),
            reported_by=record.get("reported_by"),
            attachments=attachments,
            refs={
                "incident.date": f"{prefix}/incident/date",
                "incident.type": f"{prefix}/incident/type",
                "incident.description": f"{prefix}/incident/description",
                "declared_amount_eur": f"{prefix}/estimated_amount_eur",
                "declared_at": f"{prefix}/declared_at",
            },
        )


class SampleClaimAdapter(ClaimAdapter):
    name = "sample"

    def accepts(self, record: dict[str, Any]) -> bool:
        return isinstance(record.get("policy"), dict)

    def convert(self, record: dict[str, Any], base_dir: Path, source: str) -> Claim:
        claim_id = record.get("claim_id")
        incident = record.get("incident") or {}
        policy = record.get("policy") or {}
        coverage = policy.get("coverage", ())
        attachments = []
        for item in record.get("attachments", []):
            if not isinstance(item, dict) or not item.get("path"):
                continue
            ref = str(item["path"])
            kind = TYPE_NAMES.get(str(item.get("type", "")).lower(), kind_from_suffix(ref))
            attachments.append(
                Attachment(kind=kind, reference=ref, path=(base_dir / ref).resolve())
            )
        try:
            embedded = Policy(
                policy_id=policy.get("policy_id") or "embedded",
                product=policy.get("product"),
                effective_from=policy.get("effective_from"),
                effective_to=policy.get("effective_to"),
                coverage=(coverage,) if isinstance(coverage, str) else tuple(coverage),
                deductible_eur=policy.get("deductible_eur"),
            )
        except ValidationError as error:
            raise InvalidClaimError(f"policy: {error}", claim_id=claim_id) from error
        return self._build(
            claim_id,
            source=f"{source}#",
            policy_id=embedded.policy_id,
            embedded_policy=embedded,
            incident=_incident(incident),
            declared_amount_eur=incident.get("estimated_amount_eur"),
            declared_at=record.get("declared_at"),
            reported_by=record.get("reported_by"),
            attachments=tuple(attachments),
            refs={
                "incident.date": f"{source}#/incident/date",
                "incident.type": f"{source}#/incident/type",
                "incident.description": f"{source}#/incident/description",
                "declared_amount_eur": f"{source}#/incident/estimated_amount_eur",
                "declared_at": f"{source}#/declared_at",
                "policy": f"{source}#/policy",
            },
        )


def _incident(raw: Any) -> dict[str, Any]:
    """Incident fields as a dict: ``Claim`` validates them, so a bad value becomes an
    ``InvalidClaimError`` instead of escaping as a raw validation error."""
    if not isinstance(raw, dict):
        return {}
    return {
        "date": raw.get("date"),
        "type": raw.get("type"),
        "description": raw.get("description") or "",
    }
