"""Shared test helpers: repository paths and loaders for the fixture stores."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from vericlaim.schemas import EvidenceStore

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
FIXTURE_STORES = Path(__file__).parent / "fixtures" / "stores"
OFFICIAL_SCHEMA = REPO_ROOT / "contracts" / "evidence-store.schema.json"
REFERENCE_CASES = ("CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004")


def load_fixture_store(claim_id: str) -> EvidenceStore:
    """Return a fresh copy of a hand-written fixture store (perception output only)."""
    return EvidenceStore.from_json((FIXTURE_STORES / f"{claim_id}.json").read_text())


@pytest.fixture
def fixture_store() -> Callable[[str], EvidenceStore]:
    """Factory fixture: ``fixture_store("CLM-SYN-003")`` loads a fresh store."""
    return load_fixture_store


@pytest.fixture(scope="session")
def official_schema() -> dict:
    """The organisers' EvidenceStore JSON Schema."""
    return json.loads(OFFICIAL_SCHEMA.read_text())
