"""The citation validator: no decision may cite something absent or unsupported.

Three levels, all deterministic:

1. **Existence**: every cited fact id is in the store.
2. **Provenance**: every cited clause id was retrieved for this claim (``ev-clause-*``),
   so a clause cannot be cited "from memory".
3. **Support**: every number and date in an explanation sentence appears in the facts
   that sentence cites, or is a simple derivation of them (difference, ratio, sum, or
   days between two dates).

It also checks the explanation's shape: every sentence ends with a ``[...]`` citation
list, and cites only what the decision itself cites.
"""

import contextlib
import datetime as dt
import itertools
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from vericlaim.schemas import EvidenceStore
from vericlaim.schemas.catalogue import CLAUSE_ID_PATTERN, EVIDENCE_ID_PATTERN

_SEGMENT = re.compile(r"([^\[\]]*?)\[([^\[\]]+)\]\.?", re.S)
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_CLAUSE_MENTION = re.compile(r"\bC-\d{2}\b")
_NUMBER = re.compile(r"(?<![\w.])\d+(?:\.\d+)?")
_TOLERANCE = 0.051


@dataclass(frozen=True)
class CitationReport:
    """The validator's verdict. ``feedback`` is what a generator is told on a retry."""

    errors: tuple[str, ...] = ()

    @property
    def valid(self) -> bool:
        return not self.errors

    def feedback(self) -> str:
        return "Fix these citation problems: " + "; ".join(self.errors)


def parse_explanation(text: str) -> tuple[list[tuple[str, tuple[str, ...]]], str]:
    """Split an explanation into ``(sentence, cited ids)`` pairs and leftover text."""
    pairs = []
    end = 0
    for match in _SEGMENT.finditer(text):
        cites = tuple(part.strip() for part in match.group(2).split(",") if part.strip())
        pairs.append((match.group(1).strip(), cites))
        end = match.end()
    return pairs, text[end:].strip()


class CitationValidator:
    """Check a decision's citations and explanation against one store."""

    def check_citations(self, citations: Iterable[str], store: EvidenceStore) -> list[str]:
        """Levels 1 and 2 for a list of citations."""
        errors = []
        evidence = store.evidence_ids()
        clauses = store.clause_ids()
        for citation in citations:
            if re.match(EVIDENCE_ID_PATTERN, citation):
                if citation not in evidence:
                    errors.append(f"{citation} is not in the evidence store")
            elif re.match(CLAUSE_ID_PATTERN, citation):
                if citation not in clauses:
                    errors.append(f"clause {citation} was not retrieved for this claim")
            else:
                errors.append(f"{citation!r} is not a fact id or a clause id")
        return errors

    def check_explanation(
        self, text: str, citations: Sequence[str], store: EvidenceStore
    ) -> list[str]:
        """Shape and level 3 for an explanation."""
        pairs, leftover = parse_explanation(text)
        errors = []
        if not pairs:
            errors.append("the explanation has no citations")
        if leftover:
            errors.append(f"text without citation: {leftover[:60]!r}")
        allowed = set(citations)
        for sentence, cites in pairs:
            if not sentence:
                errors.append("a citation list follows no sentence")
            outside = [c for c in cites if c not in allowed]
            if outside:
                errors.append(f"cites {', '.join(outside)} which the decision does not cite")
            errors += self.check_citations(cites, store)
            errors += self._check_support(sentence, cites, store)
        return errors

    def validate(self, text: str, citations: Sequence[str], store: EvidenceStore) -> CitationReport:
        """Run every level on a decision's citations and explanation."""
        errors = self.check_citations(citations, store)
        errors += self.check_explanation(text, citations, store)
        return CitationReport(tuple(dict.fromkeys(errors)))

    # Level 3 --------------------------------------------------------------------

    def _check_support(
        self, sentence: str, cites: Sequence[str], store: EvidenceStore
    ) -> list[str]:
        numbers: set[float] = {0.0}
        dates: set[dt.date] = set()
        for cite in cites:
            item = store.get(cite)
            if item is not None:
                _collect(item.attributes, numbers, dates)
        numbers |= _derivations(numbers)
        numbers |= {float(abs((a - b).days)) for a, b in itertools.combinations(dates, 2)}

        errors = []
        body = _CLAUSE_MENTION.sub(" ", sentence)
        for token in _DATE.findall(body):
            if dt.date.fromisoformat(token) not in dates:
                errors.append(f"date {token} is not supported by {', '.join(cites)}")
        body = _DATE.sub(" ", body)
        for token in _NUMBER.findall(body):
            value = float(token)
            if not any(abs(value - known) <= _TOLERANCE for known in numbers):
                errors.append(f"number {token} is not supported by {', '.join(cites)}")
        return errors


def _collect(value: Any, numbers: set[float], dates: set[dt.date]) -> None:
    if isinstance(value, bool):
        return
    if isinstance(value, int | float):
        numbers.add(float(value))
    elif isinstance(value, str) and _DATE.fullmatch(value):
        with contextlib.suppress(ValueError):
            dates.add(dt.date.fromisoformat(value))
    elif isinstance(value, dict):
        for item in value.values():
            _collect(item, numbers, dates)
    elif isinstance(value, list | tuple):
        for item in value:
            _collect(item, numbers, dates)


def _derivations(numbers: set[float]) -> set[float]:
    derived: set[float] = set()
    for a, b in itertools.permutations(numbers, 2):
        derived.update({a - b, a + b})
        if b:
            derived.add(round(a / b, 1))
    return derived
