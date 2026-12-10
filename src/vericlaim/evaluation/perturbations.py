"""Perturbation operators: change one thing in a case and say what should happen.

Each operator returns the perturbed case with its new expected outcome, or ``None``
when it does not apply (e.g. "drop the estimate" on a claim that has none).

Expected outcomes follow the contract and the rule order:
an exclusion or out-of-period decline (C-01/C-02) wins over everything; missing
evidence (C-03) goes to a human before any fraud reading; planted contradictions
(C-04) go to fraud review.
"""

import datetime as dt
from abc import ABC, abstractmethod
from dataclasses import replace

from vericlaim.evaluation.spec import CaseSpec, Expected, render_estimate, render_svg

DECLINED = "not_covered"


def _declined(case: CaseSpec) -> bool:
    return case.expected.decision == DECLINED


def _review(case: CaseSpec, route: str, citations: tuple[str, ...], fraud: bool | None) -> Expected:
    """The new expectation. A decline still wins, but the fraud label is the new one:
    a contradiction planted in a declined claim is still a contradiction."""
    if _declined(case):
        return replace(case.expected, fraud=fraud)
    return Expected("undetermined", route, citations, fraud)


def _forget_estimate(case: CaseSpec) -> None:
    for key in ("estimate_amount", "estimate_date", "estimate_zone"):
        case.ground_truth.pop(key, None)


class Perturbation(ABC):
    name: str

    @abstractmethod
    def apply(self, case: CaseSpec) -> CaseSpec | None:
        """Return the perturbed case, or ``None`` if the operator does not apply."""


class DropEstimate(Perturbation):
    name = "drop_estimate"

    def apply(self, case):
        estimate = case.estimate_file()
        if estimate is None:
            return None
        new = case.derive(self.name, expected=_review(case, "human_review", ("C-03",), None))
        new.claim["attachments"] = [a for a in new.claim["attachments"] if a != estimate]
        new.files.pop(estimate, None)
        _forget_estimate(new)
        return new


class DropImage(Perturbation):
    name = "drop_image"

    def apply(self, case):
        if not case.image_files():
            return None
        if case.expected.route == "fraud_review" or _declined(case):
            expected = case.expected
        else:
            expected = Expected("undetermined", "human_review", ("C-03",), case.expected.fraud)
        new = case.derive(self.name, expected=expected)
        new.claim["attachments"] = [a for a in new.claim["attachments"] if not a.endswith(".svg")]
        return new


class CorruptDocument(Perturbation):
    """The estimate file becomes unreadable bytes: same outcome as no estimate."""

    name = "corrupt_document"

    def apply(self, case):
        estimate = case.estimate_file()
        if estimate is None:
            return None
        new = case.derive(self.name, expected=_review(case, "human_review", ("C-03",), None))
        new.files[estimate] = bytes(range(256)) * 4
        _forget_estimate(new)
        return new


class UnsupportedFile(Perturbation):
    """An executable is attached: logged by intake, ignored by agents, outcome unchanged."""

    name = "unsupported_file"

    def apply(self, case):
        new = case.derive(self.name, expected=case.expected)
        new.claim.setdefault("attachments", []).append("invoice.exe")
        new.files["invoice.exe"] = b"MZ\x90\x00"
        return new


class MalformedJson(Perturbation):
    name = "malformed_json"

    def apply(self, case):
        expected = Expected("undetermined", "human_review", ("C-03",), None)
        return case.derive(
            self.name, expected=expected, raw_claims='{"claim_id": "broken",', ground_truth={}
        )


class ShiftDateOutsidePolicy(Perturbation):
    name = "shift_date_outside_policy"

    def apply(self, case):
        end = case.policy.get("effective_to")
        if not end:
            return None
        day = (dt.date.fromisoformat(end) + dt.timedelta(days=10)).isoformat()
        # Moving the incident date also puts it after the estimate's date, a date
        # contradiction of its own: the fraud label is left open.
        new = case.derive(self.name, expected=Expected(DECLINED, "automatic", ("C-01",), None))
        new.claim["incident"]["date"] = day
        new.ground_truth["incident_date"] = day
        return new


class EstimateBeforeIncident(Perturbation):
    name = "estimate_before_incident"

    def apply(self, case):
        estimate = case.estimate_file()
        truth = case.ground_truth
        if estimate is None or "estimate_amount" not in truth:
            return None
        incident = dt.date.fromisoformat(case.claim["incident"]["date"])
        day = (incident - dt.timedelta(days=12)).isoformat()
        new = case.derive(self.name, expected=_review(case, "fraud_review", ("C-04",), True))
        new.files[estimate] = render_estimate(
            "PERTURBED", truth["estimate_zone"], truth["estimate_amount"], day
        )
        new.ground_truth["estimate_date"] = day
        return new


class InflateDeclaredAmount(Perturbation):
    name = "inflate_declared_amount"

    def __init__(self, factor: float = 3.0) -> None:
        self.factor = factor

    def apply(self, case):
        amount = case.claim.get("estimated_amount_eur")
        if amount is None or case.estimate_file() is None:
            return None
        new = case.derive(self.name, expected=_review(case, "fraud_review", ("C-04",), True))
        new.claim["estimated_amount_eur"] = round(amount * self.factor, 2)
        new.ground_truth["declared_amount"] = new.claim["estimated_amount_eur"]
        return new


class TypeToMechanicalFailure(Perturbation):
    name = "type_to_mechanical_failure"

    def apply(self, case):
        if case.claim["incident"].get("type") == "mechanical_failure":
            return None
        expected = Expected(DECLINED, "automatic", ("C-02",), case.expected.fraud)
        if case.expected.decision == DECLINED and "C-01" in case.expected.citations:
            expected = case.expected  # an out-of-period decline is checked first
        new = case.derive(self.name, expected=expected)
        new.claim["incident"]["type"] = "mechanical_failure"
        return new


class SwapImageToUndamaged(Perturbation):
    """The photo of the declared zone now shows no damage: a planted contradiction."""

    name = "swap_image_to_undamaged"

    def apply(self, case):
        images = case.image_files()
        zone_words = case.ground_truth.get("declared_zone_words")
        if not images or not zone_words:
            return None
        if case.expected.route == "fraud_review":
            expected = case.expected
        else:
            expected = _review(case, "human_review", ("C-03",), True)
        new = case.derive(self.name, expected=expected)
        file = "swapped-undamaged.svg"
        new.claim["attachments"] = [a for a in new.claim["attachments"] if not a.endswith(".svg")]
        new.claim["attachments"].append(file)
        new.files[file] = render_svg(
            f"Vue {zone_words} sans dommage notable", f"Carrosserie {zone_words} intacte."
        )
        return new


def default_operators() -> tuple[Perturbation, ...]:
    return (
        DropEstimate(),
        DropImage(),
        CorruptDocument(),
        UnsupportedFile(),
        MalformedJson(),
        ShiftDateOutsidePolicy(),
        EstimateBeforeIncident(),
        InflateDeclaredAmount(),
        TypeToMechanicalFailure(),
        SwapImageToUndamaged(),
    )
