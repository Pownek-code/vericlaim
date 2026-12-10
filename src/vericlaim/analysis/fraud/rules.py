"""The concrete fraud signal rules.

Each rule cites the facts it relied on. Messages only print values that appear in
those facts (or simple differences and ratios of them), so explanations built from
them pass the citation validator's support check.
"""

from vericlaim.analysis.facts import (
    damaged_zones,
    fmt_number,
    parse_severity,
    read_date,
    read_images,
    read_number,
    read_zones,
    zones_overlap,
)
from vericlaim.analysis.fraud.signals import SignalEvaluation, SignalRule
from vericlaim.schemas import EvidenceStore, Fact, Severity

_SEVERITY_RANK = {Severity.NONE: 0, Severity.MINOR: 1, Severity.MODERATE: 2, Severity.SEVERE: 3}


class EstimateBeforeIncident(SignalRule):
    """The repair estimate is dated before the incident it is supposed to repair."""

    name = "estimate_before_incident"
    default_weight = 0.60

    def evaluate(self, store: EvidenceStore) -> SignalEvaluation:
        incident = read_date(store, Fact.FORM_INCIDENT_DATE)
        estimate = read_date(store, Fact.ESTIMATE_DATE)
        if incident is None or estimate is None:
            return self.not_evaluable("incident date or estimate date missing")
        if estimate >= incident:
            return self.clean()
        return self.fired(
            store,
            (Fact.ESTIMATE_DATE, Fact.FORM_INCIDENT_DATE),
            f"The repair estimate is dated {estimate.isoformat()}, before the declared "
            f"incident of {incident.isoformat()}.",
        )


class AmountMismatch(SignalRule):
    """The declared amount is far above what the repair estimate states."""

    name = "amount_mismatch"
    default_weight = 0.50

    def __init__(self, weight: float | None = None, max_ratio: float = 1.5) -> None:
        super().__init__(weight)
        self.max_ratio = max_ratio

    def evaluate(self, store: EvidenceStore) -> SignalEvaluation:
        declared = read_number(store, Fact.FORM_DECLARED_AMOUNT, "amount_eur")
        estimate = read_number(store, Fact.ESTIMATE_AMOUNT, "amount_eur")
        if declared is None or estimate is None or estimate <= 0:
            return self.not_evaluable("declared amount or estimate amount missing")
        ratio = declared / estimate
        if ratio <= self.max_ratio:
            return self.clean()
        return self.fired(
            store,
            (Fact.FORM_DECLARED_AMOUNT, Fact.ESTIMATE_AMOUNT),
            f"The declared amount ({fmt_number(declared)} EUR) is {ratio:.1f} times the "
            f"repair estimate ({fmt_number(estimate)} EUR).",
        )


class DeclaredZoneNotDamaged(SignalRule):
    """A photo of the declared impact zone shows no damage, and no photo shows any there."""

    name = "declared_zone_not_damaged"
    default_weight = 0.35

    def evaluate(self, store: EvidenceStore) -> SignalEvaluation:
        declared = read_zones(store, Fact.FORM_INCIDENT_DESCRIPTION)
        images = read_images(store)
        if not declared or not images:
            return self.not_evaluable("no declared impact zone or no image")
        if zones_overlap(declared, damaged_zones(images)):
            return self.clean()
        undamaged = [
            image
            for image in images
            if image.damaged is False and zones_overlap(declared, image.zones)
        ]
        if not undamaged:
            return self.not_evaluable("no image of the declared zone")
        cites = (Fact.FORM_INCIDENT_DESCRIPTION, *(image.evidence_id for image in undamaged))
        zones = ", ".join(sorted(declared))
        return self.fired(
            store,
            cites,
            f"The declared impact zone ({zones}) shows no damage on the submitted photo.",
        )


class SeverityMismatch(SignalRule):
    """Severe damage is declared but the photos grade it as minor at most."""

    name = "severity_mismatch"
    default_weight = 0.20

    def evaluate(self, store: EvidenceStore) -> SignalEvaluation:
        declared = parse_severity(store.value(Fact.FORM_INCIDENT_DESCRIPTION, "severity_declared"))
        graded = [
            image
            for image in read_images(store)
            if image.severity in _SEVERITY_RANK and image.severity is not None
        ]
        if declared not in _SEVERITY_RANK or not graded:
            return self.not_evaluable("no declared severity or no graded image")
        worst = max(_SEVERITY_RANK[image.severity] for image in graded)  # type: ignore[index]
        if _SEVERITY_RANK[declared] - worst < 2:
            return self.clean()
        return self.fired(
            store,
            (Fact.FORM_INCIDENT_DESCRIPTION, *(image.evidence_id for image in graded)),
            f"The declaration describes {declared.value} damage, but the photos show "
            "much lighter damage.",
        )


class IncidentNearPolicyStart(SignalRule):
    """The incident happened very soon after the policy started."""

    name = "incident_near_policy_start"
    default_weight = 0.20

    def __init__(self, weight: float | None = None, days: int = 30) -> None:
        super().__init__(weight)
        self.days = days

    def evaluate(self, store: EvidenceStore) -> SignalEvaluation:
        incident = read_date(store, Fact.FORM_INCIDENT_DATE)
        start = read_date(store, Fact.POLICY_PERIOD, "effective_from")
        if incident is None or start is None:
            return self.not_evaluable("incident date or policy start missing")
        delay = (incident - start).days
        if not 0 <= delay < self.days:
            return self.clean()
        return self.fired(
            store,
            (Fact.FORM_INCIDENT_DATE, Fact.POLICY_PERIOD),
            f"The incident of {incident.isoformat()} occurred {delay} days after the policy "
            f"started on {start.isoformat()}.",
        )


class LateDeclaration(SignalRule):
    """The claim was declared long after the incident."""

    name = "late_declaration"
    default_weight = 0.15

    def __init__(self, weight: float | None = None, days: int = 30) -> None:
        super().__init__(weight)
        self.days = days

    def evaluate(self, store: EvidenceStore) -> SignalEvaluation:
        delay = read_number(store, Fact.FORM_DECLARED_AT, "delay_days")
        if delay is None:
            incident = read_date(store, Fact.FORM_INCIDENT_DATE)
            declared_on = read_date(store, Fact.FORM_DECLARED_AT)
            if incident is None or declared_on is None:
                return self.not_evaluable("declaration date missing")
            delay = float((declared_on - incident).days)
        if delay <= self.days:
            return self.clean()
        return self.fired(
            store,
            (Fact.FORM_DECLARED_AT, Fact.FORM_INCIDENT_DATE),
            f"The claim was declared {fmt_number(delay)} days after the incident.",
        )


def default_signal_rules() -> tuple[SignalRule, ...]:
    """Return the standard rule set with its default weights."""
    return (
        EstimateBeforeIncident(),
        AmountMismatch(),
        DeclaredZoneNotDamaged(),
        SeverityMismatch(),
        IncidentNearPolicyStart(),
        LateDeclaration(),
    )
