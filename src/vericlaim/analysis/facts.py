"""Typed reads of fact attributes, and zone comparison.

A value that is absent or malformed reads as ``None``: stages treat it as missing
evidence instead of crashing on it.
"""

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from vericlaim.schemas import EvidenceStore, Prefix, Severity, Zone

_ZONES = {zone.value: zone for zone in Zone}
_SEVERITIES = {severity.value: severity for severity in Severity}
_LATERAL = frozenset({Zone.LEFT, Zone.RIGHT})


def read_date(store: EvidenceStore, fact_id: str, key: str = "date") -> dt.date | None:
    """Return a date attribute, or ``None`` if absent or not an ISO date."""
    raw = store.value(fact_id, key)
    if isinstance(raw, dt.date):
        return raw
    if not isinstance(raw, str):
        return None
    try:
        return dt.date.fromisoformat(raw)
    except ValueError:
        return None


def read_number(store: EvidenceStore, fact_id: str, key: str) -> float | None:
    """Return a numeric attribute, or ``None`` if absent or not a number."""
    raw = store.value(fact_id, key)
    if isinstance(raw, bool) or not isinstance(raw, int | float):
        return None
    return float(raw)


def read_text(store: EvidenceStore, fact_id: str, key: str = "text") -> str | None:
    """Return a non-blank text attribute, or ``None``."""
    raw = store.value(fact_id, key)
    return raw.strip() if isinstance(raw, str) and raw.strip() else None


def parse_zones(raw: Any) -> frozenset[Zone]:
    """Keep the known zone names of a list, ignore anything else."""
    if not isinstance(raw, list | tuple):
        return frozenset()
    return frozenset(_ZONES[value] for value in raw if value in _ZONES)


def read_zones(store: EvidenceStore, fact_id: str) -> frozenset[Zone]:
    """Return the zones of a fact (empty if the fact or the attribute is absent)."""
    return parse_zones(store.value(fact_id, "zones"))


def parse_severity(raw: Any) -> Severity | None:
    """Return a severity value, or ``None`` if unknown to the vocabulary."""
    return _SEVERITIES.get(raw) if isinstance(raw, str) else None


def min_confidence(store: EvidenceStore, fact_ids: Iterable[str]) -> float:
    """Return the lowest confidence among the given facts that exist (0 if none do)."""
    values = [item.confidence for fid in fact_ids if (item := store.get(fid)) is not None]
    return min(values, default=0.0)


def zones_match(a: Zone, b: Zone) -> bool:
    """Tell whether two zones can describe the same place (``side`` matches left/right)."""
    if a == b:
        return True
    return (a == Zone.SIDE and b in _LATERAL) or (b == Zone.SIDE and a in _LATERAL)


def zones_overlap(a: Iterable[Zone], b: Iterable[Zone]) -> bool:
    """Tell whether any zone of ``a`` matches any zone of ``b``."""
    b = tuple(b)
    return any(zones_match(x, y) for x in a for y in b)


@dataclass(frozen=True)
class ImageView:
    """What one image fact says, typed."""

    evidence_id: str
    zones: frozenset[Zone]
    damaged: bool | None
    severity: Severity | None


def read_images(store: EvidenceStore) -> tuple[ImageView, ...]:
    """Return every image fact of the store, typed."""
    views = []
    for item in store.by_prefix(Prefix.IMAGE):
        damaged = item.attributes.get("damaged")
        views.append(
            ImageView(
                evidence_id=item.evidence_id,
                zones=parse_zones(item.attributes.get("zones")),
                damaged=damaged if isinstance(damaged, bool) else None,
                severity=parse_severity(item.attributes.get("severity")),
            )
        )
    return tuple(views)


def damaged_zones(images: Iterable[ImageView]) -> frozenset[Zone]:
    """Return the zones where at least one image shows damage."""
    return frozenset(zone for image in images if image.damaged for zone in image.zones)


def fmt_number(value: float) -> str:
    """Format a number the way explanations and messages print it (1850, 5.3)."""
    return f"{round(value, 2):g}"
