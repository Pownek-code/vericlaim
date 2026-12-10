"""Letters are filled from the decision and never accuse the policyholder."""

import pytest

from tests.support import decide, prepared_store
from vericlaim.decision import LetterWriter


def _letter(claim_id):
    return LetterWriter().write(decide(claim_id), prepared_store(claim_id))


def test_covered_letter_states_amount_and_deductible():
    letter = _letter("CLM-SYN-001")
    assert "pris en charge" in letter
    assert "1550 EUR" in letter
    assert "300 EUR" in letter


def test_declined_letter_cites_the_clause():
    assert "clause C-02" in _letter("CLM-SYN-004")


@pytest.mark.parametrize("claim_id", ["CLM-SYN-002", "CLM-SYN-003"])
def test_review_letter_is_neutral(claim_id):
    letter = _letter(claim_id).lower()
    assert "examen complémentaire" in letter
    assert "fraud" not in letter
    assert "suspic" not in letter
