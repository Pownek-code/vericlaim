"""Run evaluation cases through the real pipeline, one folder per case."""

import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from vericlaim.decision import CitationReport, CitationValidator
from vericlaim.evaluation.spec import CaseSpec
from vericlaim.pipeline import Container, Settings
from vericlaim.schemas import Decision, EvidenceStore

ContainerFactory = Callable[[Settings], Container]


@dataclass(frozen=True)
class CaseOutcome:
    """What the system did on one case, with the checks needed for the metrics."""

    spec: CaseSpec
    decision: Decision
    store: EvidenceStore
    latency_ms: float
    citations: CitationReport  # existence and provenance of the decision's citations
    explanation: CitationReport  # every level, explanation included

    @property
    def correct(self) -> bool:
        """Decision, route and required clauses all as expected."""
        e = self.spec.expected
        return (
            self.decision.decision == e.decision
            and self.decision.route == e.route
            and set(e.citations) <= set(self.decision.citations)
        )


def materialise(spec: CaseSpec, root: Path) -> Path:
    """Write a case's claims file, policy register and attachments into its own folder."""
    folder = root / spec.split / spec.case_id.replace("~", "--")
    folder.mkdir(parents=True, exist_ok=True)
    claims = spec.raw_claims if spec.raw_claims is not None else json.dumps([spec.claim], indent=2)
    (folder / "claims.json").write_text(claims)
    (folder / "policies.json").write_text(json.dumps([spec.policy], indent=2))
    for name, content in spec.files.items():
        (folder / name).write_bytes(content)
    return folder


class EvaluationRunner:
    """Runs cases; ``factory`` builds the container (ablations pass a different one)."""

    def __init__(self, settings: Settings, factory: ContainerFactory = Container) -> None:
        self.settings = settings
        self.factory = factory
        self.validator = CitationValidator()

    def run(self, cases: Sequence[CaseSpec], workdir: Path) -> list[CaseOutcome]:
        return [self.run_case(case, workdir) for case in cases]

    def run_case(self, spec: CaseSpec, workdir: Path) -> CaseOutcome:
        folder = materialise(spec, workdir)
        container = self.factory(replace(self.settings, policies_path=folder / "policies.json"))
        start = time.perf_counter()
        record = container.loader.load(folder / "claims.json")[0]
        if record.claim is not None:
            result = container.pipeline.process(record.claim)
        else:
            result = container.pipeline.process_invalid(record.claim_id, record.error)
        latency = (time.perf_counter() - start) * 1000
        decision = result.decision
        existence = CitationReport(
            tuple(self.validator.check_citations(decision.citations, result.store))
        )
        full = self.validator.validate(decision.explanation, decision.citations, result.store)
        return CaseOutcome(spec, decision, result.store, round(latency, 2), existence, full)
