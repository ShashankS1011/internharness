"""Supported opt-in applicant eligibility gates."""

GATES = {
    "citizenship": "citizenship",
    "needs_sponsorship": "sponsorship",
    "class_year": "class_years",
    "degree": "degree",
}


def validate_eligibility(eligibility):
    if not isinstance(eligibility, dict):
        raise ValueError("INVALID_INPUT: Profile eligibility must be an object.")
    if eligibility.keys() - GATES.keys():
        raise ValueError("INVALID_INPUT: Unknown eligibility gate in profile.json.")
    return eligibility
