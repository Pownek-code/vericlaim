"""Wiring: the only place that knows which concrete class implements each interface.

Every other module depends on interfaces (``PerceptionAgent``, ``StoreAnalyzer``,
``ClauseSearcher``, ``ImageAnalyzer``, ``Explainer``...). ``Container`` builds each
component once, on first use, from ``Settings``. Any component can be replaced by
passing it by name, e.g. ``Container(settings, image_analyzer=MyVisionModel())``:
that is how tests inject fakes and how a better model is swapped in.
"""

import os
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, TypeVar

from vericlaim.agents import (
    DocumentAgent,
    FormAgent,
    ImageAgent,
    ImageAnalyzer,
    PerceptionAgent,
    PolicyAgent,
    SvgMetadataAnalyzer,
)
from vericlaim.analysis import (
    ConsistencyAuditor,
    FraudScorer,
    RiskThresholds,
    StoreAnalyzer,
    default_checks,
    default_signal_rules,
)
from vericlaim.decision import (
    Arbiter,
    ArbiterConfig,
    CitationValidator,
    ExplanationService,
    LetterWriter,
    TemplateExplainer,
    default_rules,
)
from vericlaim.ingestion import (
    ClaimLoader,
    PolicyRegister,
    SampleClaimAdapter,
    SyntheticClaimAdapter,
)
from vericlaim.pipeline.orchestrator import ClaimPipeline
from vericlaim.pipeline.runner import StageRunner
from vericlaim.retrieval import (
    BM25Searcher,
    ClauseChunker,
    ClauseSearcher,
    ContractRetriever,
    ExpandingSearcher,
    FusionSearcher,
    StemmingTokenizer,
    build_lexical_searcher,
)

T = TypeVar("T")

RETRIEVAL_MODES = ("lexical", "dense", "hybrid")


@dataclass(frozen=True)
class Settings:
    """Everything configurable, with defaults that reproduce the reference results."""

    contract_path: Path = Path("data/synthetic-dataset/contracts/auto-policy-synthetic.md")
    policies_path: Path = Path("data/synthetic-dataset/policies.json")
    retrieval: str = "lexical"
    query_expansion: bool = False
    stage_timeout_s: float = 30.0
    stage_attempts: int = 2
    parallel_agents: bool = True
    risk: RiskThresholds = field(default_factory=RiskThresholds)
    arbiter: ArbiterConfig = field(default_factory=ArbiterConfig)

    def __post_init__(self) -> None:
        if self.retrieval not in RETRIEVAL_MODES:
            raise ValueError(f"retrieval must be one of {RETRIEVAL_MODES}")

    @classmethod
    def from_env(cls, **overrides: Any) -> "Settings":
        """Read ``VERICLAIM_*`` environment variables, then apply ``overrides``."""
        env = os.environ
        values: dict[str, Any] = {}
        if "VERICLAIM_CONTRACT" in env:
            values["contract_path"] = Path(env["VERICLAIM_CONTRACT"])
        if "VERICLAIM_POLICIES" in env:
            values["policies_path"] = Path(env["VERICLAIM_POLICIES"])
        if "VERICLAIM_RETRIEVAL" in env:
            values["retrieval"] = env["VERICLAIM_RETRIEVAL"]
        if "VERICLAIM_QUERY_EXPANSION" in env:
            values["query_expansion"] = env["VERICLAIM_QUERY_EXPANSION"].lower() in {
                "1",
                "on",
                "true",
            }
        return replace(cls(**values), **overrides)


class Container:
    """Builds and caches the components; ``overrides`` replace any of them by name."""

    def __init__(self, settings: Settings | None = None, **overrides: Any) -> None:
        self.settings = settings or Settings()
        self._cache: dict[str, Any] = dict(overrides)

    def _get(self, name: str, factory: Callable[[], T]) -> T:
        if name not in self._cache:
            self._cache[name] = factory()
        return self._cache[name]

    # ---------------------------------------------------------------- ingestion

    @property
    def policy_register(self) -> PolicyRegister:
        return self._get(
            "policy_register", lambda: PolicyRegister.from_file(self.settings.policies_path)
        )

    @property
    def loader(self) -> ClaimLoader:
        return self._get(
            "loader", lambda: ClaimLoader([SyntheticClaimAdapter(), SampleClaimAdapter()])
        )

    # ---------------------------------------------------------------- perception

    @property
    def image_analyzer(self) -> ImageAnalyzer:
        return self._get("image_analyzer", SvgMetadataAnalyzer)

    @property
    def agents(self) -> tuple[PerceptionAgent, ...]:
        return self._get(
            "agents",
            lambda: (
                FormAgent(),
                PolicyAgent(self.policy_register),
                DocumentAgent(),
                ImageAgent(self.image_analyzer),
            ),
        )

    # ---------------------------------------------------------------- retrieval

    @property
    def tokenizer(self) -> StemmingTokenizer:
        return self._get("tokenizer", StemmingTokenizer)

    @property
    def clauses(self):
        return self._get(
            "clauses",
            lambda: ClauseChunker().chunk(self.settings.contract_path.read_text(encoding="utf-8")),
        )

    @property
    def clause_searcher(self) -> ClauseSearcher:
        return self._get("clause_searcher", self._build_searcher)

    def _build_searcher(self) -> ClauseSearcher:
        mode = self.settings.retrieval
        searcher: ClauseSearcher
        if mode == "lexical":
            searcher = build_lexical_searcher(self.clauses, self.tokenizer)
        else:
            from vericlaim.retrieval.dense import DenseSearcher, SentenceTransformerEmbedder

            dense = DenseSearcher(self.clauses, SentenceTransformerEmbedder())
            searchers: list[ClauseSearcher] = [dense]
            if mode == "hybrid":
                searchers.insert(0, BM25Searcher(self.clauses, self.tokenizer))
            searcher = FusionSearcher(searchers)
        if self.settings.query_expansion:
            searcher = ExpandingSearcher(searcher)
        return searcher

    @property
    def retriever(self) -> ContractRetriever:
        return self._get(
            "retriever",
            lambda: ContractRetriever(
                self.clause_searcher, source=self.settings.contract_path.name
            ),
        )

    # ---------------------------------------------------------------- analysis

    @property
    def fraud_scorer(self) -> FraudScorer:
        return self._get(
            "fraud_scorer", lambda: FraudScorer(default_signal_rules(), self.settings.risk)
        )

    @property
    def consistency_auditor(self) -> ConsistencyAuditor:
        return self._get("consistency_auditor", lambda: ConsistencyAuditor(default_checks()))

    @property
    def analyzers(self) -> tuple[StoreAnalyzer, ...]:
        return self._get(
            "analyzers", lambda: (self.retriever, self.fraud_scorer, self.consistency_auditor)
        )

    # ---------------------------------------------------------------- decision

    @property
    def citation_validator(self) -> CitationValidator:
        return self._get("citation_validator", CitationValidator)

    @property
    def explanations(self) -> ExplanationService:
        return self._get(
            "explanations",
            lambda: ExplanationService(self.citation_validator, TemplateExplainer()),
        )

    @property
    def arbiter(self) -> Arbiter:
        return self._get(
            "arbiter", lambda: Arbiter(default_rules(), self.explanations, self.settings.arbiter)
        )

    @property
    def letters(self) -> LetterWriter:
        return self._get("letters", LetterWriter)

    # ---------------------------------------------------------------- pipeline

    @property
    def runner(self) -> StageRunner:
        return self._get(
            "runner",
            lambda: StageRunner(self.settings.stage_timeout_s, self.settings.stage_attempts),
        )

    @property
    def pipeline(self) -> ClaimPipeline:
        return self._get(
            "pipeline",
            lambda: ClaimPipeline(
                self.agents,
                self.analyzers,
                self.arbiter,
                self.letters,
                self.runner,
                parallel=self.settings.parallel_agents,
            ),
        )
