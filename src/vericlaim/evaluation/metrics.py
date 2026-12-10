"""Metrics over evaluation outcomes. Pure functions: outcomes in, numbers out."""

import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from typing import Any

from vericlaim.evaluation.runner import CaseOutcome
from vericlaim.schemas import AgentStatus, Fact

ROUTES = ("automatic", "human_review", "fraud_review")
FAILED = {AgentStatus.ERROR, AgentStatus.EXTRACTION_FAILED, AgentStatus.INVALID_INPUT}

#: Extracted field -> (fact id, attribute) to compare with the case's ground truth.
FIELDS = {
    "incident_date": (Fact.FORM_INCIDENT_DATE, "date"),
    "declared_amount": (Fact.FORM_DECLARED_AMOUNT, "amount_eur"),
    "deductible": (Fact.POLICY_DEDUCTIBLE, "deductible_eur"),
    "estimate_amount": (Fact.ESTIMATE_AMOUNT, "amount_eur"),
    "estimate_date": (Fact.ESTIMATE_DATE, "date"),
    "estimate_zone": (Fact.ESTIMATE_ZONE, "text"),
}


def _rate(numerator: float, denominator: float) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def percentile(values: Sequence[float], q: float) -> float | None:
    """Nearest-rank percentile (p95 = the value 95% of runs stay under)."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(q / 100 * len(ordered)))
    return round(ordered[rank - 1], 2)


def prf(tp: int, fp: int, fn: int) -> dict[str, float | None]:
    precision = _rate(tp, tp + fp)
    recall = _rate(tp, tp + fn)
    f1 = (
        round(2 * precision * recall / (precision + recall), 4)
        if precision and recall
        else (0.0 if precision is not None and recall is not None else None)
    )
    return {"precision": precision, "recall": recall, "f1": f1}


def decision_metrics(outcomes: Sequence[CaseOutcome]) -> dict[str, Any]:
    n = len(outcomes)
    confusion = {e: dict.fromkeys(ROUTES, 0) for e in ROUTES}
    for o in outcomes:
        confusion[o.spec.expected.route][o.decision.route.value] += 1
    per_route = {}
    for route in ROUTES:
        tp = confusion[route][route]
        fp = sum(confusion[e][route] for e in ROUTES if e != route)
        fn = sum(confusion[route][p] for p in ROUTES if p != route)
        per_route[route] = {**prf(tp, fp, fn), "support": sum(confusion[route].values())}
    return {
        "cases": n,
        "accuracy": _rate(sum(o.correct for o in outcomes), n),
        "decision_accuracy": _rate(
            sum(o.decision.decision == o.spec.expected.decision for o in outcomes), n
        ),
        "route_accuracy": _rate(
            sum(o.decision.route == o.spec.expected.route for o in outcomes), n
        ),
        "required_citation_recall": _rate(
            sum(set(o.spec.expected.citations) <= set(o.decision.citations) for o in outcomes), n
        ),
        "review_rate": _rate(sum(o.decision.needs_human_review for o in outcomes), n),
        "route_confusion": confusion,
        "per_route": per_route,
    }


def citation_metrics(outcomes: Sequence[CaseOutcome]) -> dict[str, Any]:
    n = len(outcomes)
    cited = sum(len(o.decision.citations) for o in outcomes)
    return {
        "decisions": n,
        "citations": cited,
        "existence_rate": _rate(sum(o.citations.valid for o in outcomes), n),
        "support_rate": _rate(sum(o.explanation.valid for o in outcomes), n),
        "decisions_without_valid_citation": sum(not o.citations.valid for o in outcomes),
        "citation_invalid_states": sum(
            "citation_invalid" in o.decision.status_trail for o in outcomes
        ),
        "regenerations": sum(
            "explanation_regenerated" in o.decision.status_trail for o in outcomes
        ),
    }


def fraud_metrics(outcomes: Sequence[CaseOutcome], thresholds=(0.30, 0.60)) -> dict[str, Any]:
    labelled = [o for o in outcomes if o.spec.expected.fraud is not None]
    result: dict[str, Any] = {"labelled_cases": len(labelled), "at_threshold": {}}
    for threshold in thresholds:
        tp = fp = fn = tn = 0
        for o in labelled:
            predicted = o.decision.fraud_score >= threshold
            actual = bool(o.spec.expected.fraud)
            tp += predicted and actual
            fp += predicted and not actual
            fn += actual and not predicted
            tn += not predicted and not actual
        result["at_threshold"][f"{threshold:.2f}"] = {
            **prf(tp, fp, fn),
            "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn},
        }
    bins = Counter(min(int(o.decision.fraud_score * 10), 9) for o in outcomes)
    result["score_histogram"] = {
        f"{b / 10:.1f}-{(b + 1) / 10:.1f}": bins.get(b, 0) for b in range(10)
    }
    review = thresholds[0]

    def example(o: CaseOutcome) -> dict[str, Any]:
        return {
            "case": o.spec.case_id,
            "score": o.decision.fraud_score,
            "signals": [s.name for s in o.decision.fraud_signals],
            "route": o.decision.route.value,
        }

    result["false_positives"] = [
        example(o)
        for o in labelled
        if o.decision.fraud_score >= review and not o.spec.expected.fraud
    ]
    result["false_negatives"] = [
        example(o) for o in labelled if o.decision.fraud_score < review and o.spec.expected.fraud
    ]
    return result


def extraction_metrics(outcomes: Sequence[CaseOutcome]) -> dict[str, Any]:
    per_field: dict[str, dict[str, int]] = {f: {"checked": 0, "exact": 0} for f in FIELDS}
    for o in outcomes:
        for name, (fact_id, key) in FIELDS.items():
            if name not in o.spec.ground_truth:
                continue
            per_field[name]["checked"] += 1
            got = o.store.value(fact_id, key)
            want = o.spec.ground_truth[name]
            same = (
                math.isclose(got, want)
                if isinstance(got, float) and isinstance(want, float)
                else got == want
            )
            per_field[name]["exact"] += same
    return {
        name: {**counts, "exact_match": _rate(counts["exact"], counts["checked"])}
        for name, counts in per_field.items()
    }


def operations_metrics(outcomes: Sequence[CaseOutcome]) -> dict[str, Any]:
    latencies = [o.latency_ms for o in outcomes]
    per_agent: dict[str, list] = defaultdict(list)
    for o in outcomes:
        for run in o.store.agent_runs:
            per_agent[run.agent].append(run)
    agents = {}
    for agent, runs in sorted(per_agent.items()):
        active = [r for r in runs if r.status != AgentStatus.SKIPPED]
        agents[agent] = {
            "runs": len(runs),
            "skipped": len(runs) - len(active),
            "failure_rate": _rate(sum(r.status in FAILED for r in active), len(active)),
            "latency_ms_mean": _rate(sum(r.latency_ms for r in active), len(active)),
            "latency_ms_p95": percentile([r.latency_ms for r in active], 95),
        }
    return {
        "claims": len(outcomes),
        "latency_ms_mean": _rate(sum(latencies), len(latencies)),
        "latency_ms_p95": percentile(latencies, 95),
        "compute_seconds_total": round(sum(latencies) / 1000, 3),
        "llm_tokens": 0,
        "estimated_cost_eur_per_claim": 0.0,
        "agents": agents,
    }


def per_operator(outcomes: Sequence[CaseOutcome]) -> dict[str, dict[str, Any]]:
    groups: dict[str, list[CaseOutcome]] = defaultdict(list)
    for o in outcomes:
        groups[o.spec.operator].append(o)
    return {
        op: {
            "cases": len(g),
            "accuracy": _rate(sum(o.correct for o in g), len(g)),
            "failures": [o.spec.case_id for o in g if not o.correct],
        }
        for op, g in sorted(groups.items())
    }


def summarise(outcomes: Sequence[CaseOutcome]) -> dict[str, Any]:
    return {
        "decision": decision_metrics(outcomes),
        "citations": citation_metrics(outcomes),
        "fraud": fraud_metrics(outcomes),
        "extraction": extraction_metrics(outcomes),
        "operations": operations_metrics(outcomes),
        "per_operator": per_operator(outcomes),
    }
