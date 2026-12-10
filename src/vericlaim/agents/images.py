"""The image agent and the pluggable image analyzers.

``SvgMetadataAnalyzer`` is a *baseline*, stated honestly: the sample pictures are SVG
drawings whose accessibility text (``<title>``, ``<desc>``) describes the damage, and
the baseline reads that text. It is not a vision model, so its confidence is capped at
0.6. A real model (a damage detector or CLIP) implements the same ``ImageAnalyzer``
interface and replaces it in the wiring, with no other change.
"""

import xml.etree.ElementTree as ET
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from vericlaim.agents.base import AgentResult, PerceptionAgent
from vericlaim.agents.text import damage_state, extract_severity, extract_zones
from vericlaim.schemas import (
    AttachmentKind,
    Claim,
    EvidenceItem,
    Severity,
    SourceType,
    Zone,
    image_fact_id,
)


@dataclass(frozen=True)
class ImageFinding:
    """What an analyzer saw on one image."""

    zones: tuple[Zone, ...]
    damaged: bool | None
    severity: Severity | None
    confidence: float
    source_ref: str


class UnreadableImageError(ValueError):
    """The analyzer cannot read this image (format, corruption, missing file)."""


class ImageAnalyzer(ABC):
    """Looks at one image."""

    name: str

    @abstractmethod
    def analyze(self, path: Path) -> ImageFinding:
        """Raise ``UnreadableImageError`` when the image cannot be analysed."""


class SvgMetadataAnalyzer(ImageAnalyzer):
    """Baseline: read the SVG's ``<title>`` and ``<desc>`` accessibility text."""

    name = "svg-metadata"
    CONFIDENCE = 0.6

    def analyze(self, path: Path) -> ImageFinding:
        if path.suffix.lower() != ".svg":
            raise UnreadableImageError(f"{path.name}: only SVG is supported by this baseline")
        try:
            root = ET.parse(path).getroot()
        except (OSError, ET.ParseError) as error:
            raise UnreadableImageError(f"{path.name}: {error}") from error
        texts = {
            tag: " ".join((el.text or "").strip() for el in root.iter() if el.tag.endswith(tag))
            for tag in ("title", "desc")
        }
        text = f"{texts['title']}. {texts['desc']}".strip(". ")
        if not text:
            raise UnreadableImageError(f"{path.name}: no title or description to read")
        damaged = damage_state(text)
        if damaged is False:
            severity: Severity | None = Severity.NONE
        elif damaged:
            severity = extract_severity(text) or Severity.UNKNOWN
        else:
            severity = None
        return ImageFinding(
            zones=tuple(extract_zones(text)),
            damaged=damaged,
            severity=severity,
            confidence=self.CONFIDENCE,
            source_ref=f"{path.name}#desc",
        )


class ImageAgent(PerceptionAgent):
    """One fact per readable image."""

    name = "image"

    def __init__(self, analyzer: ImageAnalyzer) -> None:
        self.analyzer = analyzer

    def run(self, claim: Claim) -> AgentResult:
        images = claim.attachments_of(AttachmentKind.IMAGE)
        if not images:
            return self.result([], [], expected=False)
        facts: list[EvidenceItem] = []
        errors: list[str] = []
        seen: set[str] = set()
        for attachment in images:
            fact_id = image_fact_id(attachment.path.stem)
            if fact_id in seen:
                errors.append(f"{attachment.reference}: duplicate image ignored")
                continue
            try:
                finding = self.analyzer.analyze(attachment.path)
            except UnreadableImageError as error:
                errors.append(str(error))
                continue
            seen.add(fact_id)
            facts.append(self.to_fact(fact_id, attachment.path.name, finding))
        return self.result(facts, errors)

    @staticmethod
    def to_fact(fact_id: str, file_name: str, finding: ImageFinding) -> EvidenceItem:
        zones = ", ".join(zone.value for zone in finding.zones) or "unknown zone"
        if finding.damaged:
            text = f"Image {file_name} shows damage on: {zones}."
        elif finding.damaged is False:
            text = f"Image {file_name} shows no notable damage ({zones})."
        else:
            text = f"Image {file_name} does not say whether there is damage ({zones})."
        return EvidenceItem(
            evidence_id=fact_id,
            source_type=SourceType.IMAGE,
            source_ref=finding.source_ref,
            claim=text,
            confidence=finding.confidence,
            attributes={
                "file": file_name,
                "zones": [zone.value for zone in finding.zones],
                "damaged": finding.damaged,
                "severity": finding.severity.value if finding.severity else None,
            },
        )
