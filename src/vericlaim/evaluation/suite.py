"""The evaluation suite: build the splits, run them, compute the metrics, run ablations.

This is the one place that knows which cases and which variants make up an evaluation;
the runner only runs cases and the metrics only count.
"""

import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from vericlaim.agents import PerceptionAgent
from vericlaim.evaluation.cases import dev_bases, expand, held_out_bases
from vericlaim.evaluation.metrics import summarise
from vericlaim.evaluation.runner import CaseOutcome, ContainerFactory, EvaluationRunner
from vericlaim.evaluation.spec import CaseSpec
from vericlaim.pipeline import Container, Settings


class WithoutImages(Container):
    """Ablation: the same system without the image agent."""

    @property
    def agents(self) -> tuple[PerceptionAgent, ...]:
        return tuple(agent for agent in super().agents if agent.name != "image")


#: Variants compared against the full system (name -> container factory).
ABLATIONS: dict[str, ContainerFactory] = {"without_images": WithoutImages}


@dataclass
class EvaluationResult:
    cases: list[CaseSpec]
    outcomes: list[CaseOutcome]
    metrics: dict[str, Any]
    ablations: dict[str, dict[str, Any]] = field(default_factory=dict)

    def by_split(self, split: str) -> list[CaseOutcome]:
        return [o for o in self.outcomes if o.spec.split == split]


def build_cases(data_dir: Path, test_file: Path) -> list[CaseSpec]:
    """Dev split (reference claims + perturbations), then the held-out split."""
    cases = expand(dev_bases(data_dir))
    if test_file.exists():
        cases += expand(held_out_bases(test_file))
    return cases


def _split_metrics(outcomes: Sequence[CaseOutcome]) -> dict[str, Any]:
    splits = sorted({o.spec.split for o in outcomes})
    result = {"all": summarise(outcomes)}
    for split in splits:
        result[split] = summarise([o for o in outcomes if o.spec.split == split])
    return result


def _headline(metrics: dict[str, Any]) -> dict[str, Any]:
    return {
        "accuracy": metrics["decision"]["accuracy"],
        "route_accuracy": metrics["decision"]["route_accuracy"],
        "review_rate": metrics["decision"]["review_rate"],
        "fraud_f1_at_0.30": metrics["fraud"]["at_threshold"]["0.30"]["f1"],
    }


def evaluate(
    settings: Settings,
    cases: Sequence[CaseSpec],
    workdir: Path | None = None,
    ablations: dict[str, ContainerFactory] | None = None,
) -> EvaluationResult:
    """Run every case on the full system, then on each ablation, and compare."""
    ablations = ABLATIONS if ablations is None else ablations
    with tempfile.TemporaryDirectory(prefix="vericlaim-eval-") as tmp:
        root = workdir or Path(tmp)
        outcomes = EvaluationRunner(settings).run(cases, root / "full")
        metrics = _split_metrics(outcomes)
        compared: dict[str, dict[str, Any]] = {}
        for name, factory in ablations.items():
            variant = EvaluationRunner(settings, factory).run(cases, root / name)
            compared[name] = {
                "full": _headline(metrics["all"]),
                name: _headline(summarise(variant)),
                "changed_cases": [
                    {
                        "case": a.spec.case_id,
                        "full": a.decision.route.value,
                        name: b.decision.route.value,
                        "expected": a.spec.expected.route,
                    }
                    for a, b in zip(outcomes, variant, strict=True)
                    if a.decision.route != b.decision.route
                ],
            }
    return EvaluationResult(list(cases), outcomes, metrics, compared)
