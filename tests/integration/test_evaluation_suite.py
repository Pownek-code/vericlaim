"""The evaluation suite end to end: real cases through the real pipeline."""

import json

import pytest

from tests.conftest import DATA_DIR, REPO_ROOT
from tests.support import make_container
from vericlaim.cli import main
from vericlaim.evaluation.cases import dev_bases, expand
from vericlaim.evaluation.report import render
from vericlaim.evaluation.runner import EvaluationRunner
from vericlaim.evaluation.suite import WithoutImages, build_cases, evaluate

TEST_CASES = REPO_ROOT / "eval" / "test-cases.json"


@pytest.fixture(scope="module")
def result():
    settings = make_container().settings
    return evaluate(settings, build_cases(DATA_DIR, TEST_CASES))


def test_every_case_gets_the_expected_outcome(result):
    failures = [
        (o.spec.case_id, o.decision.decision.value, o.decision.route.value, o.decision.citations)
        for o in result.outcomes
        if not o.correct
    ]
    assert failures == []


def test_every_citation_exists_and_every_explanation_is_supported(result):
    citations = result.metrics["all"]["citations"]
    assert citations["existence_rate"] == 1.0
    assert citations["support_rate"] == 1.0
    assert citations["decisions_without_valid_citation"] == 0


def test_extraction_is_exact_on_generated_files(result):
    for field, counts in result.metrics["all"]["extraction"].items():
        assert counts["checked"] > 0, field
        assert counts["exact_match"] == 1.0, field


def test_both_splits_are_reported(result):
    assert {"all", "dev", "test"} <= set(result.metrics)
    assert result.metrics["dev"]["decision"]["cases"] < result.metrics["all"]["decision"]["cases"]


def test_fraud_errors_are_the_documented_ones(result):
    """004 shares 001's estimate (a data quirk); a lone undamaged photo scores 0.21."""
    fraud = result.metrics["all"]["fraud"]
    assert {x["case"].split("~")[0] for x in fraud["false_positives"]} == {"CLM-SYN-004"}
    assert {x["case"].split("~")[1] for x in fraud["false_negatives"]} == {
        "swap_image_to_undamaged"
    }


def test_removing_the_image_agent_costs_accuracy(result):
    ablation = result.ablations["without_images"]
    assert ablation["without_images"]["accuracy"] < ablation["full"]["accuracy"]
    assert all(x["without_images"] == "human_review" for x in ablation["changed_cases"])


def test_without_images_has_no_image_agent():
    container = WithoutImages(make_container().settings)
    assert "image" not in {agent.name for agent in container.agents}


def test_intake_logs_unsupported_files(tmp_path):
    cases = [c for c in expand(dev_bases(DATA_DIR)) if c.operator == "unsupported_file"]
    outcome = EvaluationRunner(make_container().settings).run_case(cases[0], tmp_path)
    (intake,) = outcome.store.runs_of("intake")
    assert intake.status == "low_quality"
    assert any("invoice.exe" in error for error in intake.errors)


def test_report_mentions_its_caveats(result):
    text = render(result)
    assert "Held-out, not blind" in text
    assert "## Ablation: without_images" in text


def test_cli_evaluate_writes_the_report(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(REPO_ROOT)
    out = tmp_path / "results"
    assert main(["evaluate", "--out", str(out), "--no-ablation"]) == 0
    metrics = json.loads((out / "metrics.json").read_text())
    assert metrics["metrics"]["all"]["decision"]["accuracy"] == 1.0
    assert (out / "REPORT.md").read_text().startswith("# VeriClaim evaluation report")
    example = json.loads((out / "example-decision.json").read_text())
    assert example["decision"] == "covered"
    assert "accuracy=1.000" in capsys.readouterr().out
