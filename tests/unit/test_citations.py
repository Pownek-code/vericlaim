"""The three levels of the citation validator, and the explanation loop."""

from tests.conftest import load_fixture_store
from tests.support import add_clauses, prepared_store
from vericlaim.decision import (
    CitationValidator,
    Explainer,
    ExplanationService,
    Statement,
    TemplateExplainer,
)
from vericlaim.decision.citations import parse_explanation
from vericlaim.schemas import ClauseTopic

VALIDATOR = CitationValidator()


def _store():
    return add_clauses(load_fixture_store("CLM-SYN-001"), skip=(ClauseTopic.FRAUD,))


class TestLevels:
    def test_existence(self):
        errors = VALIDATOR.check_citations(["ev-pdf-made-up"], _store())
        assert errors == ["ev-pdf-made-up is not in the evidence store"]

    def test_provenance_blocks_a_clause_not_retrieved(self):
        errors = VALIDATOR.check_citations(["C-04"], _store())
        assert errors == ["clause C-04 was not retrieved for this claim"]

    def test_supported_numbers_and_derivations(self):
        text = (
            "The deductible of 300 EUR leaves 1550 EUR to pay "
            "[ev-pdf-estimate-amount, ev-policy-deductible, C-05]."
        )
        cites = ["ev-pdf-estimate-amount", "ev-policy-deductible", "C-05"]
        assert VALIDATOR.validate(text, cites, _store()).valid

    def test_unsupported_number_is_caught(self):
        text = "The eligible amount is 1700 EUR [ev-pdf-estimate-amount]."
        report = VALIDATOR.validate(text, ["ev-pdf-estimate-amount"], _store())
        assert not report.valid
        assert "number 1700" in report.errors[0]

    def test_number_must_come_from_facts_cited_in_the_same_sentence(self):
        text = "The deductible is 300 EUR [ev-pdf-estimate-amount]."
        assert not VALIDATOR.validate(text, ["ev-pdf-estimate-amount"], _store()).valid

    def test_unsupported_date_is_caught(self):
        text = "The incident happened on 2026-11-19 [ev-form-incident-date]."
        assert not VALIDATOR.validate(text, ["ev-form-incident-date"], _store()).valid

    def test_uncited_text_is_caught(self):
        text = "Covered [C-01]. And we pay quickly."
        report = VALIDATOR.validate(text, ["C-01"], _store())
        assert any("without citation" in e for e in report.errors)

    def test_explanation_cannot_cite_beyond_the_decision(self):
        text = "Covered [C-01, C-05]."
        assert not VALIDATOR.validate(text, ["C-01"], _store()).valid

    def test_parse(self):
        pairs, rest = parse_explanation("A [x, y]. B [z].")
        assert pairs == [("A", ("x", "y")), ("B", ("z",))]
        assert rest == ""


class _Liar(Explainer):
    name = "liar"

    def __init__(self, good_after: int | None = None):
        self.calls = 0
        self.good_after = good_after

    def explain(self, statements, feedback=None):
        self.calls += 1
        if self.good_after is not None and self.calls > self.good_after:
            return TemplateExplainer().explain(statements)
        return "Pay 99999 EUR now [ev-pdf-estimate-amount]."


class TestExplanationLoop:
    STATEMENTS = (Statement("The repair estimate states 1850 EUR", ("ev-pdf-estimate-amount",)),)
    CITES = ("ev-pdf-estimate-amount",)

    def test_template_passes(self):
        service = ExplanationService(VALIDATOR, TemplateExplainer())
        result = service.explain(self.STATEMENTS, self.CITES, prepared_store("CLM-SYN-001"))
        assert result.status == ()
        assert result.text == "The repair estimate states 1850 EUR [ev-pdf-estimate-amount]."

    def test_retry_with_feedback_then_success(self):
        liar = _Liar(good_after=1)
        service = ExplanationService(VALIDATOR, TemplateExplainer(), primary=liar)
        result = service.explain(self.STATEMENTS, self.CITES, prepared_store("CLM-SYN-001"))
        assert result.attempts == 2
        assert result.status == ("explanation_regenerated",)

    def test_persistent_failure_falls_back_and_is_recorded(self):
        service = ExplanationService(VALIDATOR, TemplateExplainer(), primary=_Liar())
        result = service.explain(self.STATEMENTS, self.CITES, prepared_store("CLM-SYN-001"))
        assert result.status == ("citation_invalid",)
        assert "99999" not in result.text
        assert result.attempts == 3
