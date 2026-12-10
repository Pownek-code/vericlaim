"""The form agent: what the policyholder declared."""

from vericlaim.agents.base import AgentResult, PerceptionAgent
from vericlaim.agents.text import extract_severity, extract_zones, infer_incident_type
from vericlaim.schemas import Claim, EvidenceItem, Fact, IncidentType, SourceType

#: Confidence of an incident type guessed from the description, not declared.
INFERRED_TYPE_CONFIDENCE = 0.7


def _fact(fact_id: str, ref: str, claim: str, confidence: float = 1.0, **attrs) -> EvidenceItem:
    return EvidenceItem(
        evidence_id=fact_id,
        source_type=SourceType.FORM,
        source_ref=ref,
        claim=claim,
        confidence=confidence,
        attributes=attrs,
    )


class FormAgent(PerceptionAgent):
    """Declared date, type, description (with zones and severity), amount, declaration date."""

    name = "form"

    def run(self, claim: Claim) -> AgentResult:
        facts: list[EvidenceItem] = []
        errors: list[str] = []
        incident = claim.incident

        if incident.date is not None:
            day = incident.date.isoformat()
            facts.append(
                _fact(
                    Fact.FORM_INCIDENT_DATE,
                    claim.ref("incident.date"),
                    f"The declared incident date is {day}.",
                    date=day,
                )
            )
        else:
            errors.append("no incident date")

        if incident.type:
            facts.append(
                _fact(
                    Fact.FORM_INCIDENT_TYPE,
                    claim.ref("incident.type"),
                    f"The declared incident type is {incident.type}.",
                    type=incident.type,
                )
            )
        elif (guess := infer_incident_type(incident.description)) is not None:
            facts.append(self._inferred_type(claim, guess))

        description = incident.description.strip()
        if description:
            severity = extract_severity(description)
            facts.append(
                _fact(
                    Fact.FORM_INCIDENT_DESCRIPTION,
                    claim.ref("incident.description"),
                    description,
                    text=description,
                    zones=[zone.value for zone in extract_zones(description)],
                    severity_declared=severity.value if severity else None,
                )
            )
        else:
            errors.append("no incident description")

        if claim.declared_amount_eur is not None:
            amount = float(claim.declared_amount_eur)
            facts.append(
                _fact(
                    Fact.FORM_DECLARED_AMOUNT,
                    claim.ref("declared_amount_eur"),
                    f"The policyholder declares an amount of {amount:g} EUR.",
                    amount_eur=amount,
                )
            )

        if claim.declared_at is not None:
            declared = claim.declared_at.date()
            attrs: dict = {"date": declared.isoformat()}
            text = f"The claim was declared on {declared.isoformat()}"
            if incident.date is not None:
                delay = (declared - incident.date).days
                attrs["delay_days"] = delay
                text += f", {delay} day{'s' if abs(delay) != 1 else ''} after the incident"
            facts.append(
                _fact(Fact.FORM_DECLARED_AT, claim.ref("declared_at"), text + ".", **attrs)
            )

        return self.result(facts, errors)

    @staticmethod
    def _inferred_type(claim: Claim, guess: IncidentType) -> EvidenceItem:
        return _fact(
            Fact.FORM_INCIDENT_TYPE,
            claim.ref("incident.description"),
            f"The incident type is inferred as {guess.value} from the description.",
            confidence=INFERRED_TYPE_CONFIDENCE,
            type=guess.value,
            inferred=True,
        )
