"""Closed vocabularies shared by every stage.

Sources describe the same thing in different words and languages ("portiere avant
gauche", "lateral impact", a red zone on a picture). Every stage converts what it reads
into these small vocabularies before writing a fact, so later stages compare values,
never free text.
"""

from enum import StrEnum


class Zone(StrEnum):
    """Where on the vehicle something happened.

    ``SIDE`` means "a side, unspecified": a lateral impact without left or right.
    It matches both ``LEFT`` and ``RIGHT`` when zones are compared.
    """

    LEFT = "left"
    RIGHT = "right"
    FRONT = "front"
    REAR = "rear"
    SIDE = "side"


class Severity(StrEnum):
    """How bad the damage is. ``UNKNOWN`` means damage is present but not graded."""

    NONE = "none"
    MINOR = "minor"
    MODERATE = "moderate"
    SEVERE = "severe"
    UNKNOWN = "unknown"


class IncidentType(StrEnum):
    """Declared kind of event. Unknown types stay as their raw text in the fact."""

    COLLISION = "collision"
    MECHANICAL_FAILURE = "mechanical_failure"
    THEFT = "theft"
    GLASS = "glass"


class Coverage(StrEnum):
    """Guarantees a policy can contain."""

    COLLISION_DAMAGE = "collision_damage"
    THEFT = "theft"
    GLASS = "glass"
    THIRD_PARTY_LIABILITY = "third_party_liability"


# The guarantee an incident type needs to be covered.
REQUIRED_COVERAGE: dict[IncidentType, Coverage] = {
    IncidentType.COLLISION: Coverage.COLLISION_DAMAGE,
    IncidentType.THEFT: Coverage.THEFT,
    IncidentType.GLASS: Coverage.GLASS,
}
