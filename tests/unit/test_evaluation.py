"""Evaluation layer: cases, perturbation operators and metrics (no pipeline runs)."""

import json
from types import SimpleNamespace

import pytest

from tests.conftest import DATA_DIR, REFERENCE_CASES, REPO_ROOT
from vericlaim.evaluation import perturbations as p
from vericlaim.evaluation.cases import dev_bases, expand, held_out_bases
from vericlaim.evaluation.metrics import fraud_metrics, percentile, prf
from vericlaim.evaluation.runner import materialise
from vericlaim.evaluation.spec import CaseSpec, Expected

TEST_CASES = REPO_ROOT / "eval" / "test-cases.json"


@pytest.fixture(scope="module")
def dev():
    return {c.case_id: c for c in dev_bases(DATA_DIR)}


@pytest.fixture(scope="module")
def held_out():
    return {c.case_id: c for c in held_out_bases(TEST_CASES)}


# ------------------------------------------------------------------------ cases


def test_dev_bases_mirror_the_reference_claims(dev):
    assert list(dev) == list(REFERENCE_CASES)
    first = dev["CLM-SYN-001"]
    assert first.expected == Expected("covered", "automatic", ("C-01", "C-05"), False)
    assert set(first.claim["attachments"]) == set(first.files)
    assert first.ground_truth["estimate_amount"] == 1850.0


def test_held_out_cases_have_generated_files(held_out):
    assert len(held_out) == 6
    for case in held_out.values():
        assert case.split == "test"
        for attachment in case.claim.get("attachments", []):
            assert attachment in case.files, (case.case_id, attachment)


def test_held_out_labels_are_frozen():
    """Changing a label must be a visible diff of this file, not a silent edit."""
    labels = {c["case_id"]: c["expected"]["decision"] for c in json.loads(TEST_CASES.read_text())}
    assert labels == {
        "TST-001": "covered",
        "TST-002": "not_covered",
        "TST-003": "covered",
        "TST-004": "undetermined",
        "TST-005": "covered",
        "TST-006": "not_covered",
    }


def test_derive_copies_deeply(dev):
    base = dev["CLM-SYN-001"]
    new = base.derive("x")
    new.claim["incident"]["date"] = "1999-01-01"
    new.files.clear()
    assert base.claim["incident"]["date"] != "1999-01-01"
    assert base.files
    assert new.case_id == "CLM-SYN-001~x"
    assert new.claim_id == "CLM-SYN-001-x"
    assert new.origin == "CLM-SYN-001"


def test_materialise_writes_a_runnable_folder(dev, tmp_path):
    folder = materialise(dev["CLM-SYN-001"], tmp_path)
    claims = json.loads((folder / "claims.json").read_text())
    assert claims[0]["claim_id"] == "CLM-SYN-001"
    assert json.loads((folder / "policies.json").read_text())[0]["policy_id"]
    for name in claims[0]["attachments"]:
        assert (folder / name).exists()


# -------------------------------------------------------------------- operators


def test_drop_estimate_needs_an_estimate_and_forgets_its_truth(dev):
    op = p.DropEstimate()
    assert op.apply(dev["CLM-SYN-002"]) is None  # 002 has no estimate
    new = op.apply(dev["CLM-SYN-001"])
    assert new.estimate_file() is None
    assert "estimate_amount" not in new.ground_truth
    assert new.expected == Expected("undetermined", "human_review", ("C-03",), None)


def test_declines_win_but_keep_the_new_fraud_label(dev):
    declined = dev["CLM-SYN-004"]
    new = p.EstimateBeforeIncident().apply(declined)
    assert (new.expected.decision, new.expected.route) == ("not_covered", "automatic")
    assert new.expected.fraud is True


def test_shift_date_declines_with_c01(dev):
    new = p.ShiftDateOutsidePolicy().apply(dev["CLM-SYN-001"])
    assert new.claim["incident"]["date"] > new.policy["effective_to"]
    assert new.expected == Expected("not_covered", "automatic", ("C-01",), None)


def test_estimate_before_incident_rewrites_the_estimate(dev):
    new = p.EstimateBeforeIncident().apply(dev["CLM-SYN-001"])
    text = new.files[new.estimate_file()].decode()
    assert new.ground_truth["estimate_date"] in text
    assert new.ground_truth["estimate_date"] < new.claim["incident"]["date"]
    assert new.expected.route == "fraud_review"


def test_malformed_json_replaces_the_file(dev):
    new = p.MalformedJson().apply(dev["CLM-SYN-001"])
    with pytest.raises(json.JSONDecodeError):
        json.loads(new.raw_claims)
    assert new.ground_truth == {}


def test_mechanical_failure_does_not_override_an_out_of_period_decline(held_out):
    before_start = held_out["TST-006"]
    assert p.TypeToMechanicalFailure().apply(before_start).expected == before_start.expected


def test_swap_image_needs_declared_zone_words(dev):
    assert p.SwapImageToUndamaged().apply(dev["CLM-SYN-003"]) is None
    new = p.SwapImageToUndamaged().apply(dev["CLM-SYN-001"])
    assert new.image_files() == ["swapped-undamaged.svg"]
    assert b"laterale" in new.files["swapped-undamaged.svg"]


def test_expand_keeps_bases_first_and_unique_ids(dev):
    cases = expand(list(dev.values()))
    ids = [c.case_id for c in cases]
    assert len(ids) == len(set(ids))
    assert ids[0] == "CLM-SYN-001"
    assert {c.operator for c in cases} >= {op.name for op in p.default_operators()}


# ---------------------------------------------------------------------- metrics


def test_prf():
    assert prf(2, 1, 1) == {"precision": 0.6667, "recall": 0.6667, "f1": 0.6667}
    assert prf(0, 0, 0) == {"precision": None, "recall": None, "f1": None}
    assert prf(0, 1, 1)["f1"] == 0.0


def test_percentile_nearest_rank():
    assert percentile([], 95) is None
    assert percentile([5.0, 1.0, 3.0], 50) == 3.0
    assert percentile(list(map(float, range(1, 101))), 95) == 95.0


def _outcome(case_id, score, fraud):
    spec = CaseSpec(case_id, "dev", {}, {}, Expected("covered", "automatic", (), fraud))
    decision = SimpleNamespace(
        fraud_score=score, fraud_signals=(), route=SimpleNamespace(value="automatic")
    )
    return SimpleNamespace(spec=spec, decision=decision)


def test_fraud_metrics_ignore_unlabelled_cases():
    outcomes = [
        _outcome("a", 0.8, True),
        _outcome("b", 0.4, False),
        _outcome("c", 0.1, True),
        _outcome("d", 0.9, None),
    ]
    m = fraud_metrics(outcomes)
    assert m["labelled_cases"] == 3
    assert m["at_threshold"]["0.30"]["confusion"] == {"tp": 1, "fp": 1, "fn": 1, "tn": 0}
    assert m["at_threshold"]["0.60"]["confusion"] == {"tp": 1, "fp": 0, "fn": 1, "tn": 1}
    assert [x["case"] for x in m["false_positives"]] == ["b"]
    assert [x["case"] for x in m["false_negatives"]] == ["c"]
    assert sum(m["score_histogram"].values()) == 4
