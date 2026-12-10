"""Decision layer (layer 3): the blind arbiter, its rule table, citations and letters.

Nothing here reads a file or imports perception code: the store is the only input.
"""

from vericlaim.decision.arbiter import Arbiter
from vericlaim.decision.citations import CitationReport, CitationValidator
from vericlaim.decision.explain import (
    Explainer,
    ExplanationResult,
    ExplanationService,
    TemplateExplainer,
)
from vericlaim.decision.letter import LetterWriter
from vericlaim.decision.rules import (
    ArbiterConfig,
    DecisionRule,
    RuleContext,
    Statement,
    Verdict,
    default_rules,
)

__all__ = [
    "Arbiter",
    "ArbiterConfig",
    "CitationReport",
    "CitationValidator",
    "DecisionRule",
    "Explainer",
    "ExplanationResult",
    "ExplanationService",
    "LetterWriter",
    "RuleContext",
    "Statement",
    "TemplateExplainer",
    "Verdict",
    "default_rules",
]
