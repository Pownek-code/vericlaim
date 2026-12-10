"""Evaluation cases: a claim, its files, and the outcome it should get.

A case is written to its own folder (``claims.json``, ``policies.json``, estimate,
images) and run through the real pipeline, exactly like a user's file would be.

Labels come from the contract's clauses applied by hand to each case, never from
running the system. The fraud label is ``True`` when a contradiction was planted,
``False`` when the case is honest, ``None`` when the case says nothing about fraud.
"""

import copy
from dataclasses import dataclass, field, replace
from typing import Any

ESTIMATE_TEMPLATE = (
    "DOCUMENT SYNTHETIQUE - DEVIS DE REPARATION\n"
    "Reference: {reference}\n"
    "Zone: {zone}\n"
    "Montant total TTC: {amount:g} EUR\n"
    "Date du devis: {date}\n"
)

SVG_TEMPLATE = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="400" height="200" role="img" '
    'aria-labelledby="title desc">\n  <title id="title">{title}</title>\n'
    '  <desc id="desc">{desc}</desc>\n  <rect width="400" height="200" fill="#eee"/>\n</svg>\n'
)


@dataclass(frozen=True)
class Expected:
    """The outcome a case should get."""

    decision: str
    route: str
    citations: tuple[str, ...] = ()
    fraud: bool | None = None


@dataclass(frozen=True)
class CaseSpec:
    """Everything needed to write a case to disk and judge its outcome."""

    case_id: str
    split: str
    claim: dict[str, Any]
    policy: dict[str, Any]
    expected: Expected
    files: dict[str, bytes] = field(default_factory=dict)
    origin: str = ""
    operator: str = "none"
    raw_claims: str | None = None  # replaces claims.json entirely (malformed input)
    ground_truth: dict[str, Any] = field(default_factory=dict)

    @property
    def claim_id(self) -> str:
        return str(self.claim.get("claim_id", self.case_id))

    def derive(self, operator: str, **changes: Any) -> "CaseSpec":
        """A perturbed copy: new id, operator name, deep-copied claim and files."""
        base = replace(
            self,
            case_id=f"{self.case_id}~{operator}",
            operator=operator,
            origin=self.case_id,
            claim=copy.deepcopy(self.claim),
            policy=copy.deepcopy(self.policy),
            files=dict(self.files),
            ground_truth=dict(self.ground_truth),
        )
        base.claim["claim_id"] = base.case_id.replace("~", "-")
        return replace(base, **changes)

    def estimate_file(self) -> str | None:
        """The attachment that is a text estimate, if any."""
        return next((a for a in self.claim.get("attachments", []) if a.endswith(".txt")), None)

    def image_files(self) -> list[str]:
        return [a for a in self.claim.get("attachments", []) if a.endswith(".svg")]


def render_estimate(reference: str, zone: str, amount: float, date: str) -> bytes:
    text = ESTIMATE_TEMPLATE.format(reference=reference, zone=zone, amount=amount, date=date)
    return text.encode()


def render_svg(title: str, desc: str) -> bytes:
    return SVG_TEMPLATE.format(title=title, desc=desc).encode()
