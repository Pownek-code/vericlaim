"""The document agent: the repair estimate.

Reads labelled lines ("Montant total TTC: 1850 EUR", "Date du devis: 2026-11-18",
"Zone: ...") from text documents, French or English. PDFs are read when ``pypdf`` is
installed; otherwise they are reported as unreadable, never guessed.
"""

import datetime as dt
import re
from collections.abc import Callable
from pathlib import Path

from vericlaim.agents.base import AgentResult, PerceptionAgent
from vericlaim.agents.text import extract_zones, fold
from vericlaim.schemas import AttachmentKind, Claim, EvidenceItem, Fact, SourceType

_LINE = re.compile(r"^\s*([^:\n]{2,60}?)\s*:\s*(.+?)\s*$", re.M)
_AMOUNT_LABELS = ("montant total", "total", "amount", "montant")
_DATE_LABELS = ("date du devis", "date", "estimate date")
_ZONE_LABELS = ("zone", "zones", "damaged area", "partie")


def read_text(path: Path) -> str:
    """Return a document's text; raises ``ValueError`` when it cannot be read."""
    if path.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as error:
            raise ValueError("PDF reading needs the optional pypdf package") from error
        return "\n".join(page.extract_text() or "" for page in PdfReader(path).pages)
    return path.read_text(encoding="utf-8", errors="replace")


def parse_amount(value: str) -> float | None:
    match = re.search(r"(\d[\d\s.,]*)", value)
    if not match:
        return None
    raw = match.group(1).strip().replace(" ", "").replace("\u202f", "")
    if "," in raw and "." in raw:
        raw = raw.replace(".", "").replace(",", ".")
    elif "," in raw:
        whole, _, decimals = raw.rpartition(",")
        raw = f"{whole}.{decimals}" if len(decimals) <= 2 else raw.replace(",", "")
    try:
        return float(raw)
    except ValueError:
        return None


def parse_day(value: str) -> dt.date | None:
    if match := re.search(r"\d{4}-\d{2}-\d{2}", value):
        try:
            return dt.date.fromisoformat(match.group())
        except ValueError:
            return None
    if match := re.search(r"(\d{1,2})[/.](\d{1,2})[/.](\d{4})", value):
        try:
            return dt.date(int(match[3]), int(match[2]), int(match[1]))
        except ValueError:
            return None
    return None


class DocumentAgent(PerceptionAgent):
    """Amount, date and damaged zone of the repair estimate."""

    name = "document"

    def __init__(self, reader: Callable[[Path], str] = read_text) -> None:
        self.reader = reader

    def run(self, claim: Claim) -> AgentResult:
        documents = claim.attachments_of(AttachmentKind.DOCUMENT)
        if not documents:
            return self.result([], [], expected=False)
        errors: list[str] = []
        for attachment in documents:
            try:
                text = self.reader(attachment.path)
            except (OSError, ValueError) as error:
                errors.append(f"{attachment.reference}: {error}")
                continue
            facts = self.extract(text, attachment.path.name)
            if facts:
                if len(documents) > 1:
                    errors += [
                        f"{a.reference}: ignored, one estimate per claim"
                        for a in documents
                        if a is not attachment
                    ]
                return self.result(facts, errors)
            errors.append(f"{attachment.reference}: no estimate fields found")
        return self.result([], errors)

    def extract(self, text: str, file_name: str) -> list[EvidenceItem]:
        fields = {fold(label): (label, value) for label, value in _LINE.findall(text)}
        facts: list[EvidenceItem] = []

        def find(labels: tuple[str, ...]) -> tuple[str, str] | None:
            for wanted in labels:
                for key, pair in fields.items():
                    if key == wanted or key.startswith(wanted):
                        return pair
            return None

        def add(fact_id: str, label: str, claim: str, confidence: float, **attrs) -> None:
            facts.append(
                EvidenceItem(
                    evidence_id=fact_id,
                    source_type=SourceType.PDF,
                    source_ref=f"{file_name}#{label}",
                    claim=claim,
                    confidence=confidence,
                    attributes=attrs,
                )
            )

        if (pair := find(_AMOUNT_LABELS)) and (amount := parse_amount(pair[1])) is not None:
            tax = " incl. tax" if "ttc" in fold(pair[0]) else ""
            add(
                Fact.ESTIMATE_AMOUNT,
                pair[0],
                f"The repair estimate states a total of {amount:g} EUR{tax}.",
                0.99,
                amount_eur=amount,
            )
        if (pair := find(_DATE_LABELS)) and (day := parse_day(pair[1])) is not None:
            add(
                Fact.ESTIMATE_DATE,
                pair[0],
                f"The repair estimate is dated {day.isoformat()}.",
                0.99,
                date=day.isoformat(),
            )
        if pair := find(_ZONE_LABELS):
            add(
                Fact.ESTIMATE_ZONE,
                pair[0],
                f"The repair estimate concerns: {pair[1]}.",
                0.95,
                text=pair[1],
                zones=[zone.value for zone in extract_zones(pair[1])],
            )
        return facts
