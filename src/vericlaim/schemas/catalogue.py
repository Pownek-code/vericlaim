"""Every fact identifier the system writes or reads, defined once.

Writers and readers both use these names, so a typo becomes an import error instead of
a silent "fact not found" that would look exactly like missing evidence.

Attribute conventions (``attributes`` of each fact):

========================== ==========================================================
Fact                       Attributes
========================== ==========================================================
FORM_INCIDENT_DATE         ``date`` (ISO ``YYYY-MM-DD``)
FORM_INCIDENT_TYPE         ``type`` (an ``IncidentType`` value, or the raw text)
FORM_INCIDENT_DESCRIPTION  ``text``, ``zones`` (list of ``Zone``), ``severity_declared``
                           (a ``Severity`` value or ``None``)
FORM_DECLARED_AMOUNT       ``amount_eur`` (number)
FORM_DECLARED_AT           ``date`` (ISO date of declaration), ``delay_days`` (int)
POLICY_PERIOD              ``effective_from``, ``effective_to`` (ISO dates)
POLICY_COVERAGE            ``coverage`` (list of ``Coverage`` values), ``product``
POLICY_DEDUCTIBLE          ``deductible_eur`` (number)
ESTIMATE_AMOUNT            ``amount_eur`` (number)
ESTIMATE_DATE              ``date`` (ISO date)
ESTIMATE_ZONE              ``text``, ``zones`` (list of ``Zone``)
image facts                ``file``, ``zones``, ``damaged`` (bool), ``severity``
clause facts               ``clause_id`` (``C-01``…), ``topic``, ``query``, ``rank``
========================== ==========================================================
"""

import re
from enum import StrEnum

EVIDENCE_ID_PATTERN = r"^ev-[a-z0-9-]+$"
CLAUSE_ID_PATTERN = r"^C-\d{2}$"


class Fact:
    """Identifiers of the facts that exist at most once per claim."""

    FORM_INCIDENT_DATE = "ev-form-incident-date"
    FORM_INCIDENT_TYPE = "ev-form-incident-type"
    FORM_INCIDENT_DESCRIPTION = "ev-form-incident-description"
    FORM_DECLARED_AMOUNT = "ev-form-declared-amount"
    FORM_DECLARED_AT = "ev-form-declared-at"

    POLICY_PERIOD = "ev-policy-period"
    POLICY_COVERAGE = "ev-policy-coverage"
    POLICY_DEDUCTIBLE = "ev-policy-deductible"

    ESTIMATE_AMOUNT = "ev-pdf-estimate-amount"
    ESTIMATE_DATE = "ev-pdf-estimate-date"
    ESTIMATE_ZONE = "ev-pdf-estimate-zone"


class Prefix:
    """Prefixes of fact families: they also define who may write what."""

    FORM = "ev-form-"
    POLICY = "ev-policy-"
    ESTIMATE = "ev-pdf-"
    IMAGE = "ev-image-"
    CLAUSE = "ev-clause-"


class ClauseTopic(StrEnum):
    """The questions the arbiter always needs a contract clause for."""

    COVERAGE = "coverage"
    EXCLUSION = "exclusion"
    EVIDENCE = "evidence"
    FRAUD = "fraud"
    DEDUCTIBLE = "deductible"


def clause_fact_id(topic: ClauseTopic) -> str:
    """Return the identifier of the clause fact retrieved for a topic."""
    return f"{Prefix.CLAUSE}{topic.value}"


def image_fact_id(file_stem: str) -> str:
    """Return the identifier of the fact describing one image.

    ``damage-left-side`` becomes ``ev-image-left-side``: the ``damage-`` prefix the
    sample files use carries no information.
    """
    slug = re.sub(r"[^a-z0-9]+", "-", file_stem.lower()).strip("-")
    slug = re.sub(r"^damage(-|$)", "", slug) or "image"
    return f"{Prefix.IMAGE}{slug}"
