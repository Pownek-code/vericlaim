"""Turn free text (French or English) into the closed vocabularies.

Every agent uses this, so "portiere avant gauche", "Lateral impact" and an SVG
description all land on the same ``Zone`` values.
"""

import re
import unicodedata

from vericlaim.schemas import Coverage, IncidentType, Severity, Zone

_ZONE_WORDS: dict[Zone, tuple[str, ...]] = {
    Zone.LEFT: ("gauche", "left"),
    Zone.RIGHT: ("droit", "droite", "right"),
    Zone.FRONT: ("avant", "face", "pare-chocs avant", "front", "bumper", "capot", "hood"),
    Zone.REAR: ("arriere", "rear", "back", "coffre", "trunk"),
    Zone.SIDE: ("lateral", "laterale", "cote", "side", "portiere", "door"),
}
_SEVERITY_WORDS: dict[Severity, tuple[str, ...]] = {
    Severity.SEVERE: ("major", "severe", "majeur", "majeurs", "grave", "important", "heavy"),
    Severity.MODERATE: ("moderate", "modere", "moyen"),
    Severity.MINOR: ("minor", "leger", "legere", "rayure", "scratch", "small"),
}
_TYPE_WORDS: dict[IncidentType, tuple[str, ...]] = {
    IncidentType.MECHANICAL_FAILURE: ("panne", "engine", "moteur", "mechanical", "breakdown"),
    IncidentType.THEFT: ("vol", "theft", "stolen", "vole"),
    IncidentType.GLASS: ("bris de glace", "pare-brise", "windshield", "windscreen", "glass"),
    IncidentType.COLLISION: ("choc", "collision", "impact", "accrochage", "crash", "accident"),
}
_COVERAGE_WORDS: dict[Coverage, tuple[str, ...]] = {
    Coverage.COLLISION_DAMAGE: ("collision_damage", "collision", "dommages"),
    Coverage.THEFT: ("theft", "vol"),
    Coverage.GLASS: ("glass", "bris de glace"),
    Coverage.THIRD_PARTY_LIABILITY: ("third_party_liability", "responsabilite civile", "rc"),
}
_NO_DAMAGE = ("sans dommage", "aucun dommage", "intact", "intacte", "no damage", "undamaged")
_DAMAGE = ("dommage", "damage", "zone rouge", "choc", "rayure", "bosse", "dent", "scratch")


def fold(text: str) -> str:
    """Lowercase and strip accents: "Portière Arrière" -> "portiere arriere"."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def _has(text: str, word: str) -> bool:
    return re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", text) is not None


def extract_zones(text: str) -> list[Zone]:
    """Return the zones a text mentions, in canonical order.

    ``side`` is dropped when ``left`` or ``right`` is present: it adds nothing then.
    """
    folded = fold(text)
    found = {zone for zone, words in _ZONE_WORDS.items() if any(_has(folded, w) for w in words)}
    if found & {Zone.LEFT, Zone.RIGHT}:
        found.discard(Zone.SIDE)
    return [zone for zone in Zone if zone in found]


def extract_severity(text: str) -> Severity | None:
    """Return the declared severity, or ``None`` if the text grades nothing."""
    folded = fold(text)
    for severity, words in _SEVERITY_WORDS.items():
        if any(_has(folded, w) for w in words):
            return severity
    return None


def infer_incident_type(text: str) -> IncidentType | None:
    """Guess the incident type from a description (mechanical first: "without a
    collision" must not read as a collision)."""
    folded = fold(text)
    for incident_type, words in _TYPE_WORDS.items():
        if any(_has(folded, w) for w in words):
            return incident_type
    return None


def normalise_coverage(values: tuple[str, ...]) -> list[str]:
    """Map coverage labels ("dommages collision", "vol") to ``Coverage`` values.

    Known values are kept as they are; unknown labels are kept raw rather than dropped.
    """
    result: list[str] = []
    for value in values:
        folded = fold(value).strip()
        if folded in {c.value for c in Coverage}:
            matches = [folded]
        else:
            matches = [
                c.value
                for c, words in _COVERAGE_WORDS.items()
                if any(_has(folded, w) for w in words)
            ] or [value]
        result.extend(m for m in matches if m not in result)
    return result


def damage_state(text: str) -> bool | None:
    """Tell whether a description says there is damage (``None`` if it doesn't say)."""
    folded = fold(text)
    if any(_has(folded, w) for w in _NO_DAMAGE):
        return False
    if any(_has(folded, w) for w in _DAMAGE):
        return True
    return None
