"""Read a claims file (one record or a list) and convert each record."""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from vericlaim.ingestion.adapters import ClaimAdapter, InvalidClaimError
from vericlaim.schemas import Claim


@dataclass(frozen=True)
class LoadedRecord:
    """One record of a claims file: a claim, or the reason it could not be read."""

    claim: Claim | None
    claim_id: str
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.claim is not None


class ClaimLoader:
    """Pick the adapter that accepts each record. An unreadable record is reported,
    never dropped, so it can still get a decision (invalid input, human review)."""

    def __init__(self, adapters: Sequence[ClaimAdapter]) -> None:
        if not adapters:
            raise ValueError("At least one adapter is required")
        self.adapters = tuple(adapters)

    def load(self, path: Path) -> list[LoadedRecord]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            return [LoadedRecord(None, path.stem, f"Cannot read {path.name}: {error}")]
        records = data if isinstance(data, list) else [data]
        return [self.load_record(record, path, i) for i, record in enumerate(records)]

    def load_record(self, record: object, path: Path, index: int = 0) -> LoadedRecord:
        fallback_id = f"{path.stem}-{index + 1}"
        if not isinstance(record, dict):
            return LoadedRecord(None, fallback_id, "The record is not a JSON object")
        claim_id = record.get("claim_id") if isinstance(record.get("claim_id"), str) else None
        adapter = next((a for a in self.adapters if a.accepts(record)), None)
        if adapter is None:
            return LoadedRecord(None, claim_id or fallback_id, "Unknown claim format")
        try:
            claim = adapter.convert(record, path.parent, path.name)
        except InvalidClaimError as error:
            return LoadedRecord(None, error.claim_id or claim_id or fallback_id, str(error))
        return LoadedRecord(claim, claim.claim_id)
