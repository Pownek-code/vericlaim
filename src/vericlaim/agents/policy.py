"""The policy agent: the insurance contract's terms for this claim."""

from vericlaim.agents.base import AgentResult, PerceptionAgent
from vericlaim.agents.text import normalise_coverage
from vericlaim.ingestion.policies import PolicyRegister
from vericlaim.schemas import Claim, EvidenceItem, Fact, Policy, SourceType


class PolicyAgent(PerceptionAgent):
    """Period, coverage and deductible, from the register or the embedded policy."""

    name = "policy"

    def __init__(self, register: PolicyRegister) -> None:
        self.register = register

    def resolve(self, claim: Claim) -> tuple[Policy | None, str]:
        """Return the policy and where it was read."""
        if claim.embedded_policy is not None:
            return claim.embedded_policy, claim.ref("policy") or claim.source
        policy = self.register.get(claim.policy_id)
        return policy, self.register.ref(claim.policy_id or "")

    def run(self, claim: Claim) -> AgentResult:
        policy, ref = self.resolve(claim)
        if policy is None:
            return self.result([], [f"policy {claim.policy_id!r} not found"])

        facts: list[EvidenceItem] = []
        errors: list[str] = []

        def add(fact_id: str, text: str, **attrs) -> None:
            facts.append(
                EvidenceItem(
                    evidence_id=fact_id,
                    source_type=SourceType.CONTRACT,
                    source_ref=ref,
                    claim=text,
                    confidence=1.0,
                    attributes=attrs,
                )
            )

        if policy.effective_from and policy.effective_to:
            start, end = policy.effective_from.isoformat(), policy.effective_to.isoformat()
            add(
                Fact.POLICY_PERIOD,
                f"The policy is effective from {start} to {end}.",
                effective_from=start,
                effective_to=end,
            )
        else:
            errors.append("policy period unknown")

        if policy.coverage:
            coverage = normalise_coverage(policy.coverage)
            add(
                Fact.POLICY_COVERAGE,
                f"The policy covers: {', '.join(coverage)}.",
                coverage=coverage,
                product=policy.product,
            )
        else:
            errors.append("policy coverage unknown")

        if policy.deductible_eur is not None:
            deductible = float(policy.deductible_eur)
            add(
                Fact.POLICY_DEDUCTIBLE,
                f"The policy deductible is {deductible:g} EUR.",
                deductible_eur=deductible,
            )
        else:
            errors.append("policy deductible unknown")

        return self.result(facts, errors)
