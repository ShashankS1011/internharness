"""Supported opt-in applicant eligibility gates and profile validation."""

import re

from ..tags import DEGREE_VALUES

GATES = {
    "citizenship": "citizenship",
    "needs_sponsorship": "sponsorship",
    "class_year": "class_years",
    "degree": "degree",
}

OPTIONAL_FIELDS = frozenset({
    "major",
    "graduation",
    "location",
    "relocate",
    "languages",
    "gpa",
    "clearance",
})

ALL_ELIGIBILITY_FIELDS = frozenset(GATES) | OPTIONAL_FIELDS
CITIZENSHIP_VALUES = ("us_citizen", "us_permanent_resident", "non_us_citizen")
RELOCATE_VALUES = ("us", "state", "none")
CLEARANCE_VALUES = ("confidential", "secret", "top_secret")
LOCATION_FIELDS = frozenset({"country", "state", "city"})
GRADUATION_PATTERN = re.compile(r"^\d{4}-(?:0[1-9]|1[0-2])$")


def validate_eligibility(eligibility):
    if not isinstance(eligibility, dict):
        raise ValueError("INVALID_INPUT: Profile eligibility must be an object.")
    if eligibility.keys() - ALL_ELIGIBILITY_FIELDS:
        raise ValueError("INVALID_INPUT: Unknown eligibility gate in profile.json.")
    if "citizenship" in eligibility and eligibility["citizenship"] is not None:
        if eligibility["citizenship"] not in CITIZENSHIP_VALUES:
            raise ValueError("INVALID_INPUT: Invalid citizenship value in profile.json.")
    if "needs_sponsorship" in eligibility and eligibility["needs_sponsorship"] is not None:
        if type(eligibility["needs_sponsorship"]) is not bool:
            raise ValueError("INVALID_INPUT: needs_sponsorship must be a boolean or null.")
    if "class_year" in eligibility and eligibility["class_year"] is not None:
        year = eligibility["class_year"]
        if type(year) is not int or not (1900 <= year <= 2200):
            raise ValueError("INVALID_INPUT: class_year must be an integer year or null.")
    if "degree" in eligibility and eligibility["degree"] is not None:
        if not isinstance(eligibility["degree"], str) or eligibility["degree"] not in DEGREE_VALUES:
            raise ValueError("INVALID_INPUT: Invalid degree value in profile.json.")
    if "major" in eligibility and eligibility["major"] is not None:
        if not isinstance(eligibility["major"], str):
            raise ValueError("INVALID_INPUT: major must be a string or null.")
    if "graduation" in eligibility and eligibility["graduation"] is not None:
        grad = eligibility["graduation"]
        if not isinstance(grad, str) or not GRADUATION_PATTERN.fullmatch(grad):
            raise ValueError("INVALID_INPUT: graduation must use YYYY-MM format or null.")
    if "location" in eligibility and eligibility["location"] is not None:
        loc = eligibility["location"]
        if not isinstance(loc, dict) or (loc.keys() - LOCATION_FIELDS):
            raise ValueError("INVALID_INPUT: location must be an object with country, state, or city.")
        if any(v is not None and not isinstance(v, str) for v in loc.values()):
            raise ValueError("INVALID_INPUT: location fields must be strings or null.")
    if "relocate" in eligibility and eligibility["relocate"] is not None:
        if eligibility["relocate"] not in RELOCATE_VALUES:
            raise ValueError("INVALID_INPUT: relocate must be us, state, none, or null.")
    if "languages" in eligibility and eligibility["languages"] is not None:
        langs = eligibility["languages"]
        if not isinstance(langs, list) or any(not isinstance(x, str) for x in langs):
            raise ValueError("INVALID_INPUT: languages must be a list of strings or null.")
    if "gpa" in eligibility and eligibility["gpa"] is not None:
        gpa = eligibility["gpa"]
        if type(gpa) not in (int, float) or not (0.0 <= float(gpa) <= 100.0):
            raise ValueError("INVALID_INPUT: gpa must be a number between 0 and 100 or null.")
    if eligibility.get("clearance") is not None and eligibility["clearance"] not in CLEARANCE_VALUES:
        raise ValueError("INVALID_INPUT: clearance must be confidential, secret, top_secret, or null.")
    return eligibility
