"""The policy register: policies looked up by id."""

import json
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from vericlaim.schemas import Policy


class PolicyRegister:
    """An in-memory register of policies, usually read from ``policies.json``."""

    def __init__(self, policies: list[Policy] | None = None, source: str = "policies.json"):
        self.source = source
        self._by_id = {policy.policy_id: policy for policy in policies or []}

    @classmethod
    def from_file(cls, path: Path) -> "PolicyRegister":
        records: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
        policies = []
        for record in records:
            try:
                policies.append(Policy.model_validate(_normalise(record)))
            except ValidationError:
                continue  # an unreadable policy is absent; claims citing it get no policy facts
        return cls(policies, source=path.name)

    def get(self, policy_id: str | None) -> Policy | None:
        return self._by_id.get(policy_id) if policy_id else None

    def ref(self, policy_id: str) -> str:
        return f"{self.source}#{policy_id}"

    def __len__(self) -> int:
        return len(self._by_id)


def _normalise(record: dict[str, Any]) -> dict[str, Any]:
    coverage = record.get("coverage", ())
    if isinstance(coverage, str):
        coverage = (coverage,)
    return {
        "policy_id": record.get("policy_id"),
        "product": record.get("product"),
        "effective_from": record.get("effective_from"),
        "effective_to": record.get("effective_to"),
        "coverage": tuple(coverage),
        "deductible_eur": record.get("deductible_eur"),
    }
