"""Cross-source consistency: do the form, the estimate and the photos tell one story?

The fraud scorer measures *risk*; the auditor describes *disagreement*. They overlap on
purpose and the arbiter reads both.

Status: ``inconsistent`` if any hard issue (a factual contradiction on dates or
amounts); ``ambiguous`` if only soft issues, or if a core source (estimate, photos) is
missing; ``consistent`` otherwise.
"""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from typing import ClassVar

from vericlaim.analysis.base import StoreAnalyzer
from vericlaim.analysis.facts import (
    damaged_zones,
    fmt_number,
    read_date,
    read_images,
    read_number,
    read_zones,
    zones_overlap,
)
from vericlaim.schemas import (
    ConsistencyAssessment,
    ConsistencyIssue,
    ConsistencyStatus,
    EvidenceStore,
    Fact,
    IncidentType,
    IssueSeverity,
    Prefix,
)


@dataclass(frozen=True)
class CheckOutcome:
    """Issues found by one check; ``evaluable`` is false when its facts were missing."""

    issues: tuple[ConsistencyIssue, ...] = ()
    evaluable: bool = True


class ConsistencyCheck(ABC):
    """One pairwise comparison between sources."""

    name: str

    @abstractmethod
    def run(self, store: EvidenceStore) -> CheckOutcome:
        """Compare the sources and return the issues found."""

    def issue(self, severity: IssueSeverity, message: str, *cites: str) -> CheckOutcome:
        """Return an outcome with a single issue."""
        return CheckOutcome(
            issues=(
                ConsistencyIssue(check=self.name, severity=severity, message=message, cites=cites),
            )
        )


class DateOrderCheck(ConsistencyCheck):
    """The repair estimate cannot predate the incident."""

    name = "date_order"

    def run(self, store: EvidenceStore) -> CheckOutcome:
        incident = read_date(store, Fact.FORM_INCIDENT_DATE)
        estimate = read_date(store, Fact.ESTIMATE_DATE)
        if incident is None or estimate is None:
            return CheckOutcome(evaluable=False)
        if estimate >= incident:
            return CheckOutcome()
        return self.issue(
            IssueSeverity.HARD,
            f"The repair estimate ({estimate.isoformat()}) predates the declared incident "
            f"({incident.isoformat()}).",
            Fact.ESTIMATE_DATE,
            Fact.FORM_INCIDENT_DATE,
        )


class AmountAgreementCheck(ConsistencyCheck):
    """The declared amount and the estimate should be of the same order."""

    name = "amount_agreement"

    def __init__(self, max_ratio: float = 1.5) -> None:
        self.max_ratio = max_ratio

    def run(self, store: EvidenceStore) -> CheckOutcome:
        declared = read_number(store, Fact.FORM_DECLARED_AMOUNT, "amount_eur")
        estimate = read_number(store, Fact.ESTIMATE_AMOUNT, "amount_eur")
        if declared is None or estimate is None or declared <= 0 or estimate <= 0:
            return CheckOutcome(evaluable=False)
        ratio = max(declared, estimate) / min(declared, estimate)
        if ratio <= self.max_ratio:
            return CheckOutcome()
        return self.issue(
            IssueSeverity.HARD,
            f"The declared amount ({fmt_number(declared)} EUR) and the repair estimate "
            f"({fmt_number(estimate)} EUR) differ by a factor of {ratio:.1f}.",
            Fact.FORM_DECLARED_AMOUNT,
            Fact.ESTIMATE_AMOUNT,
        )


class ZoneAgreementCheck(ConsistencyCheck):
    """Declared zone, estimate zone and damaged zones on photos should overlap."""

    name = "zone_agreement"

    def run(self, store: EvidenceStore) -> CheckOutcome:
        images = read_images(store)
        sources = {
            Fact.FORM_INCIDENT_DESCRIPTION: read_zones(store, Fact.FORM_INCIDENT_DESCRIPTION),
            Fact.ESTIMATE_ZONE: read_zones(store, Fact.ESTIMATE_ZONE),
        }
        damaged = damaged_zones(images)
        named = {fid: zones for fid, zones in sources.items() if zones}
        if damaged:
            named["photos"] = damaged
        if len(named) < 2:
            return CheckOutcome(evaluable=False)
        keys = list(named)
        issues = []
        for i, a in enumerate(keys):
            for b in keys[i + 1 :]:
                if zones_overlap(named[a], named[b]):
                    continue
                cites = tuple(
                    fid
                    for key in (a, b)
                    for fid in (
                        [img.evidence_id for img in images if img.damaged]
                        if key == "photos"
                        else [key]
                    )
                )
                issues.append(
                    ConsistencyIssue(
                        check=self.name,
                        severity=IssueSeverity.SOFT,
                        message=(
                            f"Damage zones disagree: {', '.join(sorted(named[a]))} versus "
                            f"{', '.join(sorted(named[b]))}."
                        ),
                        cites=cites,
                    )
                )
        return CheckOutcome(issues=tuple(issues))


class ImageDamageCheck(ConsistencyCheck):
    """A photo of the declared zone should show damage."""

    name = "image_damage"

    def run(self, store: EvidenceStore) -> CheckOutcome:
        declared = read_zones(store, Fact.FORM_INCIDENT_DESCRIPTION)
        images = read_images(store)
        if not declared or not images:
            return CheckOutcome(evaluable=False)
        if zones_overlap(declared, damaged_zones(images)):
            return CheckOutcome()
        undamaged = [
            img.evidence_id
            for img in images
            if img.damaged is False and zones_overlap(declared, img.zones)
        ]
        if not undamaged:
            return CheckOutcome(evaluable=False)
        return self.issue(
            IssueSeverity.SOFT,
            "The photo of the declared impact zone shows no damage.",
            Fact.FORM_INCIDENT_DESCRIPTION,
            *undamaged,
        )


class IncidentDamageTypeCheck(ConsistencyCheck):
    """A mechanical failure should not come with body damage."""

    name = "incident_damage_type"

    def run(self, store: EvidenceStore) -> CheckOutcome:
        incident_type = store.value(Fact.FORM_INCIDENT_TYPE, "type")
        if incident_type is None:
            return CheckOutcome(evaluable=False)
        if incident_type != IncidentType.MECHANICAL_FAILURE:
            return CheckOutcome()
        body = [Fact.ESTIMATE_ZONE] if read_zones(store, Fact.ESTIMATE_ZONE) else []
        body += [img.evidence_id for img in read_images(store) if img.damaged]
        if not body:
            return CheckOutcome()
        return self.issue(
            IssueSeverity.SOFT,
            "A mechanical failure is declared, but the documents describe body damage.",
            Fact.FORM_INCIDENT_TYPE,
            *body,
        )


def default_checks() -> tuple[ConsistencyCheck, ...]:
    """Return the standard set of checks."""
    return (
        DateOrderCheck(),
        AmountAgreementCheck(),
        ZoneAgreementCheck(),
        ImageDamageCheck(),
        IncidentDamageTypeCheck(),
    )


class ConsistencyAuditor(StoreAnalyzer):
    """Run every check and write the combined consistency assessment."""

    name = "consistency"

    #: Source families whose absence makes the picture ambiguous.
    CORE_SOURCES: ClassVar[dict[str, str]] = {"estimate": Prefix.ESTIMATE, "image": Prefix.IMAGE}

    def __init__(self, checks: Sequence[ConsistencyCheck]) -> None:
        self.checks = tuple(checks)

    def analyze(self, store: EvidenceStore) -> None:
        store.consistency = self.assess(store)

    def assess(self, store: EvidenceStore) -> ConsistencyAssessment:
        """Compute the assessment without writing it."""
        issues: list[ConsistencyIssue] = []
        not_evaluable: list[str] = []
        for check in self.checks:
            outcome = check.run(store)
            issues.extend(outcome.issues)
            if not outcome.evaluable:
                not_evaluable.append(check.name)
        missing = [
            f"missing_source:{name}"
            for name, prefix in self.CORE_SOURCES.items()
            if not store.by_prefix(prefix)
        ]
        if any(issue.severity == IssueSeverity.HARD for issue in issues):
            status = ConsistencyStatus.INCONSISTENT
        elif issues or missing:
            status = ConsistencyStatus.AMBIGUOUS
        else:
            status = ConsistencyStatus.CONSISTENT
        return ConsistencyAssessment(
            status=status,
            issues=[issue.message for issue in issues],
            issue_details=tuple(issues),
            not_evaluable=(*not_evaluable, *missing),
        )
