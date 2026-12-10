"""The whole pipeline, from raw files to decisions and letters."""

import json

import pytest

from tests.conftest import DATA_DIR, REFERENCE_CASES, load_fixture_store
from tests.support import make_container
from vericlaim.agents import ImageAnalyzer, PerceptionAgent
from vericlaim.cli import main
from vericlaim.decision import CitationValidator
from vericlaim.schemas import AgentStatus, EvidenceStore, Outcome, Prefix, Route

CLAIMS = DATA_DIR / "synthetic-dataset" / "claims.json"
DEMO = DATA_DIR / "sample-claim" / "claim.json"
EXPECTED = {
    c["claim_id"]: c
    for c in json.loads((DATA_DIR / "synthetic-dataset" / "expected-results.json").read_text())
}


@pytest.fixture(scope="module")
def results():
    container = make_container()
    records = container.loader.load(CLAIMS)
    return {r.claim_id: container.pipeline.process(r.claim) for r in records}


@pytest.mark.parametrize("claim_id", REFERENCE_CASES)
def test_perception_produces_exactly_the_fixture_stores(results, claim_id):
    """The contract between the two halves: what the agents write is what reasoning was
    tested on."""
    real = [
        e for e in results[claim_id].store.evidences if not e.evidence_id.startswith(Prefix.CLAUSE)
    ]
    assert real == list(load_fixture_store(claim_id).evidences)


@pytest.mark.parametrize("claim_id", REFERENCE_CASES)
def test_end_to_end_matches_expected_results(results, claim_id):
    decision = results[claim_id].decision
    expected = EXPECTED[claim_id]
    assert decision.decision == expected["coverage_decision"]
    assert decision.route == expected["route"]
    assert set(expected["required_citations"]) <= set(decision.citations)


@pytest.mark.parametrize("claim_id", REFERENCE_CASES)
def test_store_and_decision_are_auditable(results, claim_id, official_schema):
    import jsonschema

    result = results[claim_id]
    jsonschema.validate(json.loads(result.store.to_json()), official_schema)
    assert [run.agent for run in result.store.agent_runs] == [
        "intake",
        "form",
        "policy",
        "document",
        "image",
        "retrieval",
        "fraud",
        "consistency",
    ]
    assert result.store.trace_id
    report = CitationValidator().validate(
        result.decision.explanation, result.decision.citations, result.store
    )
    assert report.valid


def test_demo_claim_without_policy_dates_goes_to_review():
    container = make_container()
    [record] = container.loader.load(DEMO)
    result = container.pipeline.process(record.claim)
    assert result.decision.rule_fired == "R3"
    assert "policy period" in result.decision.explanation
    assert len(result.store.by_prefix(Prefix.IMAGE)) == 3


def test_invalid_record_still_gets_a_decision():
    result = make_container().pipeline.process_invalid("CLM-BROKEN", "incident.date: bad date")
    assert result.decision.rule_fired == "R0"
    assert result.decision.route == Route.HUMAN_REVIEW
    assert "C-03" in result.decision.citations
    assert result.store.agent_runs[0].status == AgentStatus.INVALID_INPUT


class _Crashing(PerceptionAgent):
    name = "document"

    def run(self, claim):
        raise RuntimeError("parser exploded")


def test_a_crashing_agent_does_not_crash_the_claim():
    container = make_container()
    agents = tuple(_Crashing() if a.name == "document" else a for a in container.agents)
    container = make_container(agents=agents)
    [record] = [r for r in container.loader.load(CLAIMS) if r.claim_id == "CLM-SYN-001"]
    result = container.pipeline.process(record.claim)
    run = result.store.runs_of("document")[0]
    assert run.status == AgentStatus.ERROR and "parser exploded" in run.errors[-1]
    assert result.decision.decision == Outcome.UNDETERMINED
    assert result.decision.rule_fired == "R3"


class _BlindAnalyzer(ImageAnalyzer):
    name = "fake"

    def analyze(self, path):
        from vericlaim.agents.images import UnreadableImageError

        raise UnreadableImageError("cannot see")


def test_image_analyzer_is_swappable_through_wiring():
    container = make_container(image_analyzer=_BlindAnalyzer())
    [record] = [r for r in container.loader.load(CLAIMS) if r.claim_id == "CLM-SYN-001"]
    result = container.pipeline.process(record.claim)
    assert not result.store.by_prefix(Prefix.IMAGE)
    assert result.store.runs_of("image")[0].status == AgentStatus.EXTRACTION_FAILED


def test_sequential_and_parallel_give_the_same_store():
    from dataclasses import replace

    parallel = make_container()
    sequential = make_container()
    sequential.settings = replace(sequential.settings, parallel_agents=False)
    [record] = [r for r in parallel.loader.load(CLAIMS) if r.claim_id == "CLM-SYN-003"]
    a = parallel.pipeline.process(record.claim).store
    b = sequential.pipeline.process(record.claim).store
    assert a.evidences == b.evidences


def test_cli_writes_every_output(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(DATA_DIR.parent)
    out = tmp_path / "results"
    assert main(["run", str(CLAIMS), "--out", str(out)]) == 0
    summary = json.loads((out / "results.json").read_text())
    assert [d["claim_id"] for d in summary] == list(REFERENCE_CASES)
    assert summary[0]["eligible_amount_eur"] == 1550
    store = EvidenceStore.from_json((out / "stores" / "CLM-SYN-003.json").read_text())
    assert store.fraud.risk == "high"
    assert "Madame, Monsieur" in (out / "letters" / "CLM-SYN-001.txt").read_text()
    assert "CLM-SYN-004" in capsys.readouterr().out


def test_cli_missing_file(capsys):
    assert main(["run", "no-such-file.json"]) == 2
