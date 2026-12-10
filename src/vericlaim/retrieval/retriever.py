"""Retrieve, for each decision topic, the contract clause that governs it.

The arbiter needs a clause for five questions (coverage, exclusion, evidence, fraud,
deductible). For each topic, a query is built from a fixed intent plus the claim's own
facts (its incident type and description), the contract is searched, and the best
clause is written to the store as ``ev-clause-<topic>``. Only clauses written this way
may be cited later (the validator's provenance check).
"""

from collections.abc import Mapping

from vericlaim.analysis.base import StoreAnalyzer
from vericlaim.retrieval.search import ClauseSearcher
from vericlaim.schemas import (
    ClauseTopic,
    EvidenceItem,
    EvidenceStore,
    Fact,
    SourceType,
    clause_fact_id,
)

DEFAULT_INTENTS: Mapping[ClauseTopic, str] = {
    ClauseTopic.COVERAGE: (
        "collision damage covered when the incident occurs between the policy effective dates"
    ),
    ClauseTopic.EXCLUSION: "excluded from coverage, exclusion of the declared event",
    ClauseTopic.EVIDENCE: "evidence requirement: incident description and evidence of the damage",
    ClauseTopic.FRAUD: "fraud review for material contradictions between date, damage and estimate",
    ClauseTopic.DEDUCTIBLE: "deductible subtracted from the eligible repair amount",
}


class TopicQueryBuilder:
    """Build a search query for a topic, adding the claim's own words where they help."""

    #: Topics whose query includes the declared incident type.
    TYPED_TOPICS = (ClauseTopic.COVERAGE, ClauseTopic.EXCLUSION)

    def __init__(self, intents: Mapping[ClauseTopic, str] | None = None) -> None:
        self.intents = dict(intents or DEFAULT_INTENTS)
        missing = set(ClauseTopic) - set(self.intents)
        if missing:
            raise ValueError(f"No query intent for topics: {sorted(missing)}")

    def build(self, topic: ClauseTopic, store: EvidenceStore) -> str:
        parts = [self.intents[topic]]
        incident_type = store.value(Fact.FORM_INCIDENT_TYPE, "type")
        if topic in self.TYPED_TOPICS and isinstance(incident_type, str):
            parts.append(incident_type.replace("_", " "))
        return ". ".join(parts)


class ContractRetriever(StoreAnalyzer):
    """Write one clause fact per decision topic into the store."""

    name = "retrieval"

    def __init__(
        self,
        searcher: ClauseSearcher,
        queries: TopicQueryBuilder | None = None,
        source: str = "contract",
        min_confidence: float = 0.0,
    ) -> None:
        self.searcher = searcher
        self.queries = queries or TopicQueryBuilder()
        self.source = source
        self.min_confidence = min_confidence

    def analyze(self, store: EvidenceStore) -> None:
        store.add(*self.retrieve(store))

    def retrieve(self, store: EvidenceStore) -> list[EvidenceItem]:
        """Return the clause facts for every topic (a topic with no hit gets none)."""
        facts = []
        for topic in ClauseTopic:
            query = self.queries.build(topic, store)
            hits = self.searcher.search(query, top_k=1)
            if not hits:
                continue
            best = hits[0]
            bound = self.searcher.max_score
            confidence = round(min(1.0, best.score / bound), 4) if bound else 1.0 / best.rank
            if confidence < self.min_confidence:
                continue
            clause = best.clause
            facts.append(
                EvidenceItem(
                    evidence_id=clause_fact_id(topic),
                    source_type=SourceType.CONTRACT,
                    source_ref=f"{self.source}#{clause.clause_id}",
                    claim=clause.text,
                    confidence=confidence,
                    attributes={
                        "clause_id": clause.clause_id,
                        "title": clause.title,
                        "topic": topic.value,
                        "query": query,
                        "rank": best.rank,
                        "score": round(best.score, 6),
                    },
                )
            )
        return facts
