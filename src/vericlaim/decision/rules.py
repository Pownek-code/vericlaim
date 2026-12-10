"""The arbiter's ordered rule table. The order is part of the logic: first match wins.

=====  ===========================================  ============  ============  =========
Rule   Condition                                    Decision      Route         Clauses
=====  ===========================================  ============  ============  =========
R0     a stage reported ``invalid_input``           undetermined  human_review  evidence
R1     incident outside the policy period           not_covered   automatic     coverage
R2     incident type excluded or not covered        not_covered   automatic     exclusion
R3     description, estimate or policy fact missing undetermined  human_review  evidence
R4     fraud risk high or sources inconsistent      undetermined  fraud_review  fraud,
                                                                                coverage
R5     medium/unknown risk, ambiguity, low          undetermined  human_review  fraud or
       confidence or unknown incident type                                      evidence
R6     otherwise: estimate minus deductible         covered       automatic     coverage,
                                                                                deductible
=====  ===========================================  ============  ============  =========

Why this order: an excluded event is declined whatever else is true (R2 before R3, so
CLM-SYN-004 needs no photo); missing evidence goes to a human before any fraud reading,
as clause C-03 says (R3 before R4); a payout always uses the estimate, never the
declared amount (R6).

Rules cite clause *topics*; the arbiter resolves them to the clause ids retrieval put
in the store, so no clause id is hard-coded here.
"""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import ClassVar

from vericlaim.analysis.facts import fmt_number, read_date, read_number, read_text
from vericlaim.schemas import (
    AgentStatus,
    ClauseTopic,
    ConsistencyAssessment,
    ConsistencyStatus,
    EvidenceStore,
    Fact,
    FraudAssessment,
    IncidentType,
    IssueSeverity,
    Outcome,
    RiskLevel,
    Route,
)
from vericlaim.schemas.vocabulary import REQUIRED_COVERAGE

Cite = str | ClauseTopic


@dataclass(frozen=True)
class Statement:
    """One sentence of the explanation and what supports it (fact ids or clause topics)."""

    text: str
    cites: tuple[Cite, ...]


@dataclass(frozen=True)
class Verdict:
    """What a rule decided, before clause ids are resolved."""

    outcome: Outcome
    route: Route
    statements: tuple[Statement, ...]
    eligible_amount_eur: float | None = None


@dataclass(frozen=True)
class ArbiterConfig:
    """Tunable thresholds of the rule table."""

    fraud_review_score: float = 0.60
    min_key_confidence: float = 0.70


@dataclass(frozen=True)
class RuleContext:
    """Everything a rule may read: the store and its two judgements. Nothing else."""

    store: EvidenceStore
    fraud: FraudAssessment
    consistency: ConsistencyAssessment
    config: ArbiterConfig = field(default_factory=ArbiterConfig)


class DecisionRule(ABC):
    """One row of the rule table."""

    rule_id: ClassVar[str]
    description: ClassVar[str]

    @abstractmethod
    def apply(self, ctx: RuleContext) -> Verdict | None:
        """Return a verdict if the rule fires, ``None`` to pass to the next rule."""


def _signal_statements(ctx: RuleContext, prefix: str = "") -> list[Statement]:
    def text(message: str) -> str:
        return prefix + (message[0].lower() + message[1:] if prefix else message)

    return [Statement(text(s.message), s.cites) for s in ctx.fraud.signal_details]


class InvalidInputRule(DecisionRule):
    rule_id = "R0"
    description = "A stage reported invalid input"

    def apply(self, ctx: RuleContext) -> Verdict | None:
        invalid = [run for run in ctx.store.agent_runs if run.status == AgentStatus.INVALID_INPUT]
        if not invalid:
            return None
        agents = ", ".join(sorted({run.agent for run in invalid}))
        form_facts = tuple(item.evidence_id for item in ctx.store.by_prefix("ev-form-"))
        return Verdict(
            Outcome.UNDETERMINED,
            Route.HUMAN_REVIEW,
            (
                Statement(
                    f"Part of the claim could not be read ({agents}), so it needs manual handling",
                    (*form_facts, ClauseTopic.EVIDENCE),
                ),
            ),
        )


class PolicyPeriodRule(DecisionRule):
    rule_id = "R1"
    description = "Incident outside the policy period"

    def apply(self, ctx: RuleContext) -> Verdict | None:
        store = ctx.store
        incident = read_date(store, Fact.FORM_INCIDENT_DATE)
        start = read_date(store, Fact.POLICY_PERIOD, "effective_from")
        end = read_date(store, Fact.POLICY_PERIOD, "effective_to")
        if incident is None or start is None or end is None or start <= incident <= end:
            return None
        return Verdict(
            Outcome.NOT_COVERED,
            Route.AUTOMATIC,
            (
                Statement(
                    f"The incident of {incident.isoformat()} falls outside the policy period, "
                    f"from {start.isoformat()} to {end.isoformat()}",
                    (Fact.FORM_INCIDENT_DATE, Fact.POLICY_PERIOD),
                ),
                Statement(
                    "The contract only covers incidents that occur between the policy "
                    "effective dates",
                    (ClauseTopic.COVERAGE,),
                ),
            ),
        )


class ExclusionRule(DecisionRule):
    rule_id = "R2"
    description = "Incident type excluded or not covered by the policy"

    def apply(self, ctx: RuleContext) -> Verdict | None:
        store = ctx.store
        incident_type = store.value(Fact.FORM_INCIDENT_TYPE, "type")
        if incident_type == IncidentType.MECHANICAL_FAILURE:
            return Verdict(
                Outcome.NOT_COVERED,
                Route.AUTOMATIC,
                (
                    Statement(
                        "The declared incident is a mechanical failure",
                        (Fact.FORM_INCIDENT_TYPE,),
                    ),
                    Statement(
                        "The contract excludes mechanical failure without an insured collision",
                        (ClauseTopic.EXCLUSION,),
                    ),
                ),
            )
        coverage = store.value(Fact.POLICY_COVERAGE, "coverage")
        if incident_type not in REQUIRED_COVERAGE or not isinstance(coverage, list):
            return None
        required = REQUIRED_COVERAGE[IncidentType(incident_type)]
        if required in coverage:
            return None
        return Verdict(
            Outcome.NOT_COVERED,
            Route.AUTOMATIC,
            (
                Statement(
                    f"The policy does not include the {required.value} guarantee that a "
                    f"{incident_type} claim requires",
                    (Fact.FORM_INCIDENT_TYPE, Fact.POLICY_COVERAGE),
                ),
                Statement(
                    "The contract only pays for the guarantees the policy includes",
                    (ClauseTopic.COVERAGE,),
                ),
            ),
        )


class MissingEvidenceRule(DecisionRule):
    rule_id = "R3"
    description = "Required evidence missing"

    REQUIRED: ClassVar[dict[str, str]] = {
        Fact.FORM_INCIDENT_DATE: "the incident date",
        Fact.FORM_INCIDENT_TYPE: "the incident type",
        Fact.FORM_INCIDENT_DESCRIPTION: "the incident description",
        Fact.POLICY_PERIOD: "the policy period",
        Fact.POLICY_COVERAGE: "the policy coverage",
        Fact.POLICY_DEDUCTIBLE: "the policy deductible",
        Fact.ESTIMATE_AMOUNT: "a repair estimate amount",
    }

    def missing(self, store: EvidenceStore) -> list[str]:
        """Return the labels of the required facts that are absent or empty."""
        labels = []
        for fact_id, label in self.REQUIRED.items():
            if fact_id == Fact.FORM_INCIDENT_DESCRIPTION:
                present = read_text(store, fact_id) is not None
            elif fact_id == Fact.ESTIMATE_AMOUNT:
                present = read_number(store, fact_id, "amount_eur") is not None
            else:
                present = store.has(fact_id)
            if not present:
                labels.append(label)
        return labels

    def apply(self, ctx: RuleContext) -> Verdict | None:
        missing = self.missing(ctx.store)
        if not missing:
            return None
        statements = [
            Statement(f"The file is missing {', '.join(missing)}", (ClauseTopic.EVIDENCE,)),
            Statement(
                "Missing evidence does not prove fraud; the claim needs a human review",
                (ClauseTopic.EVIDENCE,),
            ),
            *_signal_statements(ctx, "Also noted for the reviewer: "),
        ]
        return Verdict(Outcome.UNDETERMINED, Route.HUMAN_REVIEW, tuple(statements))


class FraudReviewRule(DecisionRule):
    rule_id = "R4"
    description = "High fraud risk or inconsistent sources"

    def apply(self, ctx: RuleContext) -> Verdict | None:
        high = ctx.fraud.risk == RiskLevel.HIGH or ctx.fraud.score >= ctx.config.fraud_review_score
        inconsistent = ctx.consistency.status == ConsistencyStatus.INCONSISTENT
        if not (high or inconsistent):
            return None
        statements = _signal_statements(ctx)
        covered = {frozenset(s.cites) for s in ctx.fraud.signal_details}
        statements += [
            Statement(issue.message, issue.cites)
            for issue in ctx.consistency.issue_details
            if issue.severity == IssueSeverity.HARD and frozenset(issue.cites) not in covered
        ]
        statements += [
            Statement(
                "Such material contradictions require a fraud review; a fraud signal is not, "
                "by itself, proof of fraud",
                (ClauseTopic.FRAUD,),
            ),
            Statement(
                "Coverage cannot be confirmed while the damage is not shown to be consistent "
                "with the declared event",
                (ClauseTopic.COVERAGE,),
            ),
        ]
        return Verdict(Outcome.UNDETERMINED, Route.FRAUD_REVIEW, tuple(statements))


class HumanReviewRule(DecisionRule):
    rule_id = "R5"
    description = "Medium or unknown risk, ambiguity, low confidence or unknown incident type"

    KEY_FACTS: ClassVar[tuple[str, ...]] = (
        Fact.FORM_INCIDENT_DATE,
        Fact.FORM_INCIDENT_TYPE,
        Fact.POLICY_PERIOD,
        Fact.POLICY_COVERAGE,
        Fact.POLICY_DEDUCTIBLE,
        Fact.ESTIMATE_AMOUNT,
    )

    def apply(self, ctx: RuleContext) -> Verdict | None:
        store = ctx.store
        statements: list[Statement] = []
        if ctx.fraud.risk == RiskLevel.MEDIUM:
            statements += _signal_statements(ctx)
            statements.append(
                Statement(
                    "The fraud risk is moderate, so a reviewer should look at these signals "
                    "before any payment",
                    (ClauseTopic.FRAUD,),
                )
            )
        elif ctx.fraud.risk in (RiskLevel.UNKNOWN, None):
            statements.append(
                Statement(
                    "Too few fraud checks could be run on the available evidence",
                    (ClauseTopic.EVIDENCE,),
                )
            )
        if ctx.consistency.status == ConsistencyStatus.AMBIGUOUS:
            statements += [Statement(i.message, i.cites) for i in ctx.consistency.issue_details]
            statements.append(
                Statement(
                    "Some sources are missing or disagree, so the damage cannot be confirmed "
                    "automatically",
                    (ClauseTopic.EVIDENCE,),
                )
            )
        weak = [
            fid
            for fid in self.KEY_FACTS
            if (item := store.get(fid)) is not None
            and item.confidence < ctx.config.min_key_confidence
        ]
        if weak:
            statements.append(
                Statement(
                    "Some key facts were read with low confidence and must be checked",
                    (*weak, ClauseTopic.EVIDENCE),
                )
            )
        incident_type = store.value(Fact.FORM_INCIDENT_TYPE, "type")
        if incident_type not in REQUIRED_COVERAGE:
            statements.append(
                Statement(
                    "The declared incident type is not one the contract addresses",
                    (Fact.FORM_INCIDENT_TYPE, ClauseTopic.COVERAGE),
                )
            )
        if not statements:
            return None
        return Verdict(Outcome.UNDETERMINED, Route.HUMAN_REVIEW, tuple(statements))


class CoveredRule(DecisionRule):
    rule_id = "R6"
    description = "Covered: estimate minus deductible"

    def apply(self, ctx: RuleContext) -> Verdict | None:
        store = ctx.store
        estimate = read_number(store, Fact.ESTIMATE_AMOUNT, "amount_eur")
        deductible = read_number(store, Fact.POLICY_DEDUCTIBLE, "deductible_eur")
        incident = read_date(store, Fact.FORM_INCIDENT_DATE)
        if estimate is None or deductible is None or incident is None:  # guarded by R3
            return None
        amount = round(max(0.0, estimate - deductible), 2)
        incident_type = store.value(Fact.FORM_INCIDENT_TYPE, "type")
        return Verdict(
            Outcome.COVERED,
            Route.AUTOMATIC,
            (
                Statement(
                    f"The incident of {incident.isoformat()} falls within the policy period and "
                    f"the damage is consistent with the declared {incident_type}",
                    (Fact.FORM_INCIDENT_DATE, Fact.POLICY_PERIOD, ClauseTopic.COVERAGE),
                ),
                Statement(
                    f"The repair estimate states {fmt_number(estimate)} EUR",
                    (Fact.ESTIMATE_AMOUNT,),
                ),
                Statement(
                    f"After the policy deductible of {fmt_number(deductible)} EUR, the eligible "
                    f"amount is {fmt_number(amount)} EUR",
                    (Fact.ESTIMATE_AMOUNT, Fact.POLICY_DEDUCTIBLE, ClauseTopic.DEDUCTIBLE),
                ),
            ),
            eligible_amount_eur=amount,
        )


def default_rules() -> tuple[DecisionRule, ...]:
    """Return the rule table in its required order."""
    return (
        InvalidInputRule(),
        PolicyPeriodRule(),
        ExclusionRule(),
        MissingEvidenceRule(),
        FraudReviewRule(),
        HumanReviewRule(),
        CoveredRule(),
    )


def check_rule_order(rules: Sequence[DecisionRule]) -> None:
    """Refuse a table whose rule ids are duplicated."""
    ids = [rule.rule_id for rule in rules]
    if len(set(ids)) != len(ids):
        raise ValueError(f"Duplicate rule ids in {ids}")
