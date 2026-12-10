"""The perception-agent interface.

An agent reads one part of a claim (the form, the policy, documents or images) and
returns facts. It never touches the store: the orchestrator writes the facts and the
run log, so agents stay independent and can run in parallel.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from vericlaim.schemas import AgentStatus, Claim, EvidenceItem


@dataclass(frozen=True)
class AgentResult:
    """What an agent produced, and how it went."""

    status: AgentStatus
    facts: tuple[EvidenceItem, ...] = ()
    errors: tuple[str, ...] = field(default_factory=tuple)


class PerceptionAgent(ABC):
    """Reads part of a claim and returns facts."""

    name: str

    @abstractmethod
    def run(self, claim: Claim) -> AgentResult:
        """Extract facts. Expected problems are reported in the result, not raised."""

    @staticmethod
    def result(facts: list[EvidenceItem], errors: list[str], expected: bool = True) -> AgentResult:
        """Summarise: ok, low quality (some errors), failed (nothing read) or skipped."""
        if not expected:
            return AgentResult(AgentStatus.SKIPPED, tuple(facts), tuple(errors))
        if not facts:
            status = AgentStatus.EXTRACTION_FAILED if errors else AgentStatus.SKIPPED
        else:
            status = AgentStatus.LOW_QUALITY if errors else AgentStatus.OK
        return AgentResult(status, tuple(facts), tuple(errors))
