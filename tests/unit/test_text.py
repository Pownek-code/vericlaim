"""Free text to closed vocabularies, French and English."""

import pytest

from vericlaim.agents.text import (
    damage_state,
    extract_severity,
    extract_zones,
    fold,
    infer_incident_type,
    normalise_coverage,
)
from vericlaim.schemas import IncidentType, Severity, Zone


@pytest.mark.parametrize(
    ("text", "zones"),
    [
        ("Lateral impact while parking.", [Zone.SIDE]),
        ("Front impact at low speed.", [Zone.FRONT]),
        ("aile avant gauche et portiere avant gauche", [Zone.LEFT, Zone.FRONT]),
        ("Choc latéral GAUCHE", [Zone.LEFT]),
        ("Vehicule vu de l'arriere avec une carrosserie intacte.", [Zone.REAR]),
        ("Engine failure without a collision.", []),
    ],
)
def test_zones(text, zones):
    assert extract_zones(text) == zones


def test_words_inside_other_words_do_not_count():
    assert extract_zones("frontier backpack") == []


@pytest.mark.parametrize(
    ("text", "severity"),
    [
        ("Major damage reported", Severity.SEVERE),
        ("dommage léger", Severity.MINOR),
        ("Front impact", None),
    ],
)
def test_severity(text, severity):
    assert extract_severity(text) == severity


@pytest.mark.parametrize(
    ("text", "incident_type"),
    [
        ("Choc lateral gauche lors d'une manoeuvre", IncidentType.COLLISION),
        ("Engine failure without a collision.", IncidentType.MECHANICAL_FAILURE),
        ("Vol du vehicule", IncidentType.THEFT),
        ("Nothing to say", None),
    ],
)
def test_incident_type_inference(text, incident_type):
    assert infer_incident_type(text) == incident_type


def test_coverage_labels():
    assert normalise_coverage(("dommages collision",)) == ["collision_damage"]
    assert normalise_coverage(("collision_damage", "theft")) == ["collision_damage", "theft"]
    assert normalise_coverage(("assistance 0 km",)) == ["assistance 0 km"]


def test_damage_state():
    assert damage_state("Vue avant sans dommage notable") is False
    assert damage_state("une zone rouge sur la portiere") is True
    assert damage_state("Vue de profil") is None


def test_fold():
    assert fold("Portière Arrière") == "portiere arriere"
