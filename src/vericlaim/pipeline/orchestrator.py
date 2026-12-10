"""The orchestrator: a fixed graph of stages around one EvidenceStore.

    perception (form, policy, document, image; in parallel)
        -> retrieval -> fraud, consistency -> arbiter -> letter

Facts are written in agent order, whatever order the agents finish in, so the same
claim always produces the same store.
"""

import uuid
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from vericlaim.agents import AgentResult, PerceptionAgent
from vericlaim.analysis import StoreAnalyzer
from vericlaim.decision import Arbiter, LetterWriter
from vericlaim.pipeline.runner import StageRunner
from vericlaim.schemas import (
    AgentRun,
    AgentStatus,
    AttachmentKind,
    Claim,
    ConsistencyAssessment,
    ConsistencyStatus,
    Decision,
    EvidenceStore,
    FraudAssessment,
    RiskLevel,
)


@dataclass(frozen=True)
class PipelineResult:
    """Everything produced for one claim."""

    store: EvidenceStore
    decision: Decision
    letter: str


class ClaimPipeline:
    """Run every stage for a claim and return the store, the decision and the letter."""

    def __init__(
        self,
        agents: Sequence[PerceptionAgent],
        analyzers: Sequence[StoreAnalyzer],
        arbiter: Arbiter,
        letters: LetterWriter,
        runner: StageRunner | None = None,
        trace_ids: Callable[[], str] = lambda: uuid.uuid4().hex,
        parallel: bool = True,
    ) -> None:
        names = [agent.name for agent in agents]
        if len(set(names)) != len(names):
            raise ValueError(f"Agent names must be unique: {names}")
        self.agents = tuple(agents)
        self.analyzers = tuple(analyzers)
        self.arbiter = arbiter
        self.letters = letters
        self.runner = runner or StageRunner()
        self.trace_ids = trace_ids
        self.parallel = parallel

    # ---------------------------------------------------------------- entry points

    def process(self, claim: Claim) -> PipelineResult:
        store = EvidenceStore(claim_id=claim.claim_id, trace_id=self.trace_ids())
        store.record_run(self.intake(claim))
        self.perceive(claim, store)
        return self.finish(store)

    def process_invalid(self, claim_id: str, error: str) -> PipelineResult:
        """A record that could not be read still gets a store, a decision and a letter."""
        store = EvidenceStore(claim_id=claim_id, trace_id=self.trace_ids())
        store.record_run(
            AgentRun(agent="intake", status=AgentStatus.INVALID_INPUT, errors=(error,))
        )
        return self.finish(store)

    # ---------------------------------------------------------------- stages

    @staticmethod
    def intake(claim: Claim) -> AgentRun:
        """Log attachments no agent can use, so they are visible instead of ignored."""
        problems = [
            f"{a.reference}: unsupported file type"
            for a in claim.attachments
            if a.kind == AttachmentKind.UNKNOWN
        ]
        problems += [
            f"{a.reference}: file not found" for a in claim.attachments if not a.path.exists()
        ]
        status = AgentStatus.LOW_QUALITY if problems else AgentStatus.OK
        return AgentRun(agent="intake", status=status, errors=tuple(problems))

    def perceive(self, claim: Claim, store: EvidenceStore) -> None:
        """Run the perception agents and write their facts, in agent order."""
        if self.parallel and len(self.agents) > 1:
            with ThreadPoolExecutor(max_workers=len(self.agents)) as pool:
                outcomes = list(
                    pool.map(
                        lambda agent: self.runner.run(agent.name, lambda: agent.run(claim)),
                        self.agents,
                    )
                )
        else:
            outcomes = [self.runner.run(a.name, lambda a=a: a.run(claim)) for a in self.agents]

        for outcome in outcomes:
            result: AgentResult | None = outcome.value
            run = outcome.run
            if result is not None:
                store.add(*result.facts)
                run = run.model_copy(
                    update={
                        "status": result.status,
                        "evidence_count": len(result.facts),
                        "errors": (*run.errors, *result.errors),
                    }
                )
            store.record_run(run)

    def finish(self, store: EvidenceStore) -> PipelineResult:
        """Analyse, decide and write the letter."""
        for analyzer in self.analyzers:
            before = len(store.evidences)
            outcome = self.runner.run(analyzer.name, lambda a=analyzer: a.analyze(store))
            run = outcome.run.model_copy(update={"evidence_count": len(store.evidences) - before})
            store.record_run(run)
        self._ensure_judgements(store)
        decision = self.arbiter.decide(store)
        return PipelineResult(store, decision, self.letters.write(decision, store))

    @staticmethod
    def _ensure_judgements(store: EvidenceStore) -> None:
        """If an analysis stage failed, record an explicit 'unknown' judgement so the
        arbiter routes the claim to a human instead of crashing."""
        if store.fraud is None:
            store.fraud = FraudAssessment(
                score=0.0, signals=[], risk=RiskLevel.UNKNOWN, not_evaluable=("fraud_stage_failed",)
            )
        if store.consistency is None:
            store.consistency = ConsistencyAssessment(
                status=ConsistencyStatus.AMBIGUOUS,
                issues=["The consistency stage did not run."],
                not_evaluable=("consistency_stage_failed",),
            )
