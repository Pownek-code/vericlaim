"""Explanations: phrased by an explainer, checked by the validator, never trusted blindly.

The arbiter decides; an explainer only *phrases* the decision's statements. Any
explainer (a template today, a language model later) goes through the same loop:

    generate -> validate -> retry with the validator's feedback (bounded)
             -> on failure, fall back to the template and record ``citation_invalid``
"""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass

from vericlaim.decision.citations import CitationValidator
from vericlaim.decision.rules import Statement
from vericlaim.schemas import EvidenceStore


class Explainer(ABC):
    """Turns resolved statements (cites are fact or clause ids) into explanation text."""

    name: str

    @abstractmethod
    def explain(self, statements: Sequence[Statement], feedback: str | None = None) -> str:
        """Return the explanation; ``feedback`` holds the validator's errors on a retry."""


class TemplateExplainer(Explainer):
    """Deterministic: one sentence per statement, each ending with its citations."""

    name = "template"

    def explain(self, statements: Sequence[Statement], feedback: str | None = None) -> str:
        sentences = []
        for statement in statements:
            body = statement.text.strip().rstrip(".")
            sentences.append(f"{body} [{', '.join(str(c) for c in statement.cites)}].")
        return " ".join(sentences)


@dataclass(frozen=True)
class ExplanationResult:
    """The accepted text, how many generations it took, and states to record."""

    text: str
    attempts: int
    status: tuple[str, ...] = ()


class ExplanationService:
    """Run the generate-validate-retry-fallback loop."""

    def __init__(
        self,
        validator: CitationValidator,
        fallback: Explainer,
        primary: Explainer | None = None,
        max_attempts: int = 2,
    ) -> None:
        self.validator = validator
        self.fallback = fallback
        self.primary = primary
        self.max_attempts = max(1, max_attempts)

    def explain(
        self, statements: Sequence[Statement], citations: Sequence[str], store: EvidenceStore
    ) -> ExplanationResult:
        attempts = 0
        status: list[str] = []
        if self.primary is not None:
            feedback = None
            for _ in range(self.max_attempts):
                attempts += 1
                text = self.primary.explain(statements, feedback)
                report = self.validator.validate(text, citations, store)
                if report.valid:
                    extra = ("explanation_regenerated",) if attempts > 1 else ()
                    return ExplanationResult(text, attempts, extra)
                feedback = report.feedback()
            status.append("citation_invalid")
        attempts += 1
        text = self.fallback.explain(statements)
        report = self.validator.validate(text, citations, store)
        if not report.valid and "citation_invalid" not in status:
            status.append("citation_invalid")
        return ExplanationResult(text, attempts, tuple(status))
