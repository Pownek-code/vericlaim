"""The blind arbiter: decides from the EvidenceStore alone.

Its only input is a completed store. It never receives a path, a raw claim or a
contract file; the import test in ``tests/unit/test_blindness.py`` enforces that.
"""

from collections.abc import Sequence

from vericlaim.analysis.facts import min_confidence
from vericlaim.decision.explain import ExplanationService
from vericlaim.decision.rules import (
    ArbiterConfig,
    DecisionRule,
    RuleContext,
    Statement,
    Verdict,
    check_rule_order,
)
from vericlaim.schemas import (
    ClauseTopic,
    Decision,
    EvidenceStore,
    IncompleteStoreError,
    Outcome,
    Prefix,
    RiskLevel,
    Route,
)


class Arbiter:
    """Apply the ordered rule table to a store and return an auditable decision."""

    def __init__(
        self,
        rules: Sequence[DecisionRule],
        explanations: ExplanationService,
        config: ArbiterConfig | None = None,
    ) -> None:
        check_rule_order(rules)
        self.rules = tuple(rules)
        self.explanations = explanations
        self.config = config or ArbiterConfig()

    def decide(self, store: EvidenceStore) -> Decision:
        store.ensure_complete()
        assert store.fraud is not None and store.consistency is not None
        ctx = RuleContext(store, store.fraud, store.consistency, self.config)

        trail: list[str] = []
        fired: tuple[str, Verdict] | None = None
        for rule in self.rules:
            verdict = rule.apply(ctx)
            trail.append(f"{rule.rule_id}:{'fired' if verdict else 'pass'}")
            if verdict is not None:
                fired = (rule.rule_id, verdict)
                break
        if fired is None:
            raise RuntimeError("No rule fired: the rule table must end with a catch-all")
        rule_id, verdict = fired

        status = ["ok"]
        statements, missing = self._resolve(verdict.statements, store)
        if missing:
            status += [f"clause_not_retrieved:{topic}" for topic in missing]
            verdict, statements = self._downgrade(verdict, statements)

        citations = tuple(dict.fromkeys(c for s in statements for c in s.cites))
        if not citations:
            raise IncompleteStoreError(f"Store {store.claim_id} holds nothing to cite")

        explanation = self.explanations.explain(statements, citations, store)
        status += explanation.status
        needs_review = verdict.route != Route.AUTOMATIC
        if needs_review:
            status.append("needs_human_review")

        facts = [c for c in citations if c.startswith("ev-") and not c.startswith(Prefix.CLAUSE)]
        return Decision(
            claim_id=store.claim_id,
            decision=verdict.outcome,
            route=verdict.route,
            rule_fired=rule_id,
            rule_trail=tuple(trail),
            fraud_score=ctx.fraud.score,
            fraud_risk=ctx.fraud.risk or RiskLevel.UNKNOWN,
            fraud_signals=ctx.fraud.signal_details,
            consistency_status=ctx.consistency.status,
            eligible_amount_eur=verdict.eligible_amount_eur,
            citations=citations,
            confidence=round(min_confidence(store, facts), 4) if facts else 0.5,
            needs_human_review=needs_review,
            explanation=explanation.text,
            status_trail=tuple(status),
        )

    @staticmethod
    def _resolve(
        statements: Sequence[Statement], store: EvidenceStore
    ) -> tuple[list[Statement], list[str]]:
        """Replace clause topics by the clause ids retrieved for them."""
        resolved: list[Statement] = []
        missing: list[str] = []
        for statement in statements:
            cites: list[str] = []
            for cite in statement.cites:
                if isinstance(cite, ClauseTopic):
                    clause = store.clause_for(cite)
                    clause_id = clause.attributes.get("clause_id") if clause else None
                    if isinstance(clause_id, str) and clause_id in store.clause_ids():
                        cites.append(clause_id)
                    elif cite.value not in missing:
                        missing.append(cite.value)
                else:
                    cites.append(cite)
            if cites:
                resolved.append(Statement(statement.text, tuple(dict.fromkeys(cites))))
        return resolved, missing

    @staticmethod
    def _downgrade(
        verdict: Verdict, statements: list[Statement]
    ) -> tuple[Verdict, list[Statement]]:
        """Without the clause that justifies it, no automatic outcome is allowed."""
        if verdict.route != Route.AUTOMATIC:
            return verdict, statements
        facts = tuple(dict.fromkeys(c for s in statements for c in s.cites if c.startswith("ev-")))
        if facts:
            statements = [
                *statements,
                Statement(
                    "The contract clause needed to settle this automatically was not "
                    "retrieved, so a reviewer must confirm the outcome",
                    facts,
                ),
            ]
        return Verdict(Outcome.UNDETERMINED, Route.HUMAN_REVIEW, tuple(statements)), statements
