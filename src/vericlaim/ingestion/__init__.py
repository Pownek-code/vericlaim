"""Ingestion (layer 1): turn every external claim format into the internal ``Claim``.

Nothing after this package knows the external formats exist.
"""

from vericlaim.ingestion.adapters import (
    ClaimAdapter,
    InvalidClaimError,
    SampleClaimAdapter,
    SyntheticClaimAdapter,
)
from vericlaim.ingestion.loader import ClaimLoader, LoadedRecord
from vericlaim.ingestion.policies import PolicyRegister

__all__ = [
    "ClaimAdapter",
    "ClaimLoader",
    "InvalidClaimError",
    "LoadedRecord",
    "PolicyRegister",
    "SampleClaimAdapter",
    "SyntheticClaimAdapter",
]
