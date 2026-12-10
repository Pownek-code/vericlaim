"""The interface every analysis stage implements."""

from abc import ABC, abstractmethod

from vericlaim.schemas import EvidenceStore


class StoreAnalyzer(ABC):
    """A stage that reads the facts of a store and writes one judgement into it.

    The orchestrator only knows this interface, so a stage can be replaced (for example
    a learned fraud model instead of the rule-based scorer) without touching it.
    """

    name: str

    @abstractmethod
    def analyze(self, store: EvidenceStore) -> None:
        """Compute the judgement and write it into ``store``."""
