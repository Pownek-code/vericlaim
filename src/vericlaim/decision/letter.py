"""The letter to the policyholder, in French, filled only from the decision.

Under review, the wording stays neutral: the letter never mentions fraud, because a
fraud signal is not proof (clause C-04) and the review may clear the claim.
"""

from vericlaim.analysis.facts import fmt_number, read_number
from vericlaim.schemas import Decision, EvidenceStore, Fact, Outcome

_GREETING = "Madame, Monsieur,"
_CLOSING = (
    "Nous restons à votre disposition pour toute question.\n\n"
    "Veuillez agréer, Madame, Monsieur, nos salutations distinguées.\n\n"
    "Le service sinistres"
)


class LetterWriter:
    """Render the letter for a decision."""

    def write(self, decision: Decision, store: EvidenceStore) -> str:
        intro = f"Nous avons examiné votre déclaration de sinistre {decision.claim_id}."
        if decision.decision == Outcome.COVERED:
            body = self._covered(decision, store)
        elif decision.decision == Outcome.NOT_COVERED:
            body = self._not_covered(decision)
        else:
            body = self._under_review()
        return "\n\n".join((_GREETING, intro, body, _CLOSING))

    @staticmethod
    def _covered(decision: Decision, store: EvidenceStore) -> str:
        amount = fmt_number(decision.eligible_amount_eur or 0.0)
        deductible = read_number(store, Fact.POLICY_DEDUCTIBLE, "deductible_eur")
        text = f"Votre sinistre est pris en charge. Le montant retenu est de {amount} EUR"
        if deductible:
            text += (
                f", après déduction de la franchise de {fmt_number(deductible)} EUR prévue "
                "par votre contrat"
            )
        return text + "."

    @staticmethod
    def _not_covered(decision: Decision) -> str:
        clauses = ", ".join(decision.clause_citations)
        reference = f" (clause {clauses})" if clauses else ""
        return (
            "Après analyse, ce sinistre ne peut pas être pris en charge au titre de votre "
            f"contrat{reference}. Si vous disposez d'éléments complémentaires, vous pouvez "
            "nous les transmettre."
        )

    @staticmethod
    def _under_review() -> str:
        return (
            "Votre dossier nécessite un examen complémentaire par un gestionnaire. Cette "
            "étape est habituelle et ne préjuge pas de la décision finale. Nous pourrons "
            "vous demander des pièces complémentaires."
        )
