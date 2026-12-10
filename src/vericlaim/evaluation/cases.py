"""Build the evaluation splits.

* ``dev``: the 4 reference claims and their perturbations. Used while building.
* ``test``: claims written for evaluation (``eval/test-cases.json``) and their
  perturbations. They were written after the rules were frozen, but by the same author,
  so they are *held-out*, not *blind*: the report says so.
"""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from vericlaim.evaluation.perturbations import Perturbation, default_operators
from vericlaim.evaluation.spec import CaseSpec, Expected, render_estimate, render_svg

#: Fraud labels of the reference claims (``expected-results.json`` has none):
#: 003 has planted contradictions, 002 cannot be judged, 001 and 004 are honest.
DEV_FRAUD_LABELS = {
    "CLM-SYN-001": False,
    "CLM-SYN-002": None,
    "CLM-SYN-003": True,
    "CLM-SYN-004": False,
}
DEV_ZONE_WORDS = {"CLM-SYN-001": "laterale", "CLM-SYN-002": "avant"}
REFERENCE_ESTIMATE = {
    "amount": 1850.0,
    "date": "2026-11-18",
    "zone": "aile avant gauche et portiere avant gauche",
}


def dev_bases(data_dir: Path) -> list[CaseSpec]:
    """The 4 reference claims, with their files copied in and their expected results."""
    synthetic = data_dir / "synthetic-dataset"
    claims = json.loads((synthetic / "claims.json").read_text())
    policies = {p["policy_id"]: p for p in json.loads((synthetic / "policies.json").read_text())}
    expected = {
        e["claim_id"]: e for e in json.loads((synthetic / "expected-results.json").read_text())
    }
    cases = []
    for record in claims:
        files = {}
        attachments = []
        for ref in record.get("attachments", []):
            path = (synthetic / ref).resolve()
            files[path.name] = path.read_bytes()
            attachments.append(path.name)
        claim = {**record, "attachments": attachments}
        e = expected[record["claim_id"]]
        truth = _truth(claim, policies[record["policy_id"]])
        if "repair-estimate.txt" in attachments:
            truth.update(_estimate_truth(REFERENCE_ESTIMATE))
        if record["claim_id"] in DEV_ZONE_WORDS:
            truth["declared_zone_words"] = DEV_ZONE_WORDS[record["claim_id"]]
        cases.append(
            CaseSpec(
                case_id=record["claim_id"],
                split="dev",
                claim=claim,
                policy=policies[record["policy_id"]],
                files=files,
                expected=Expected(
                    e["coverage_decision"],
                    e["route"],
                    tuple(e["required_citations"]),
                    DEV_FRAUD_LABELS[record["claim_id"]],
                ),
                ground_truth=truth,
            )
        )
    return cases


def held_out_bases(path: Path) -> list[CaseSpec]:
    """The held-out claims of ``eval/test-cases.json``, with generated files."""
    cases = []
    for item in json.loads(path.read_text()):
        files: dict[str, bytes] = {}
        truth = _truth(item["claim"], item["policy"])
        if item.get("estimate"):
            est = item["estimate"]
            files["estimate.txt"] = render_estimate(
                item["case_id"], est["zone"], est["amount"], est["date"]
            )
            truth.update(_estimate_truth(est))
        for image in item.get("images", []):
            files[image["file"]] = render_svg(image["title"], image["desc"])
        if item.get("declared_zone_words"):
            truth["declared_zone_words"] = item["declared_zone_words"]
        e = item["expected"]
        cases.append(
            CaseSpec(
                case_id=item["case_id"],
                split="test",
                claim=item["claim"],
                policy=item["policy"],
                files=files,
                expected=Expected(e["decision"], e["route"], tuple(e["citations"]), e["fraud"]),
                ground_truth=truth,
            )
        )
    return cases


def expand(
    bases: Sequence[CaseSpec], operators: Sequence[Perturbation] | None = None
) -> list[CaseSpec]:
    """Each base case, followed by every perturbation that applies to it."""
    operators = default_operators() if operators is None else operators
    cases: list[CaseSpec] = []
    for base in bases:
        cases.append(base)
        cases.extend(p for op in operators if (p := op.apply(base)) is not None)
    return cases


def _truth(claim: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    return {
        "incident_date": claim["incident"]["date"],
        "declared_amount": float(claim["estimated_amount_eur"]),
        "deductible": float(policy["deductible_eur"]),
    }


def _estimate_truth(estimate: dict[str, Any]) -> dict[str, Any]:
    return {
        "estimate_amount": float(estimate["amount"]),
        "estimate_date": estimate["date"],
        "estimate_zone": estimate["zone"],
    }
