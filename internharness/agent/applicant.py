"""Private applicant details validation and normalization for form prefill."""

from __future__ import annotations

import math
import re
from pathlib import Path
from urllib.parse import urlparse

from .eligibility import GRADUATION_PATTERN

DEFAULT_HOW_DID_YOU_HEAR = "Company website"
DEFAULT_EEO_DECLINE = "Decline to self-identify"

EEO_FIELDS = frozenset({"gender", "race", "veteran", "disability"})
TEXT_FIELDS = frozenset({
    "first_name",
    "last_name",
    "preferred_name",
    "city",
    "state",
    "country",
    "school",
    "degree",
    "major",
    "start_availability",
    "how_did_you_hear",
})
URL_FIELDS = frozenset({"linkedin_url", "github_url", "portfolio_url"})
BOOL_FIELDS = frozenset({"allow_gpa", "work_authorized", "over_18"})
ALL_APPLICANT_FIELDS = (
    TEXT_FIELDS
    | URL_FIELDS
    | BOOL_FIELDS
    | frozenset({
        "email",
        "phone",
        "phone_country_code",
        "graduation",
        "gpa",
        "prior_employers",
        "eeo",
        "resume_path",
    })
)

REQUIRED_FOR_APPLY = (
    "first_name",
    "last_name",
    "email",
    "phone",
    "city",
    "state",
    "country",
    "school",
    "degree",
    "major",
    "graduation",
    "resume_path",
)

EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]{2,}$")
PHONE_CHARS = re.compile(r"^[0-9+\-().\s]+$")
COUNTRY_CODE_PATTERN = re.compile(r"^\+?\d{1,4}$")
CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def _clean_text(value: object, field: str, *, max_len: int = 200) -> str:
    if not isinstance(value, str):
        raise ValueError(f"INVALID_INPUT: applicant.{field} must be a string or null.")
    if CONTROL_CHARS.search(value):
        raise ValueError(f"INVALID_INPUT: applicant.{field} contains unsupported control characters.")
    cleaned = value.strip()
    if not cleaned or len(cleaned) > max_len:
        raise ValueError(f"INVALID_INPUT: applicant.{field} must be a nonempty string within the length limit.")
    return cleaned


def _validate_email(value: object) -> str:
    cleaned = _clean_text(value, "email", max_len=254)
    if not EMAIL_PATTERN.fullmatch(cleaned):
        raise ValueError("INVALID_INPUT: applicant.email must be a valid email address.")
    return cleaned


def _validate_phone(value: object) -> str:
    cleaned = _clean_text(value, "phone", max_len=32)
    digits = re.sub(r"\D", "", cleaned)
    if not PHONE_CHARS.fullmatch(cleaned) or not (7 <= len(digits) <= 15):
        raise ValueError("INVALID_INPUT: applicant.phone must be a valid phone number.")
    return cleaned


def _validate_country_code(value: object) -> str:
    cleaned = _clean_text(value, "phone_country_code", max_len=8)
    if not COUNTRY_CODE_PATTERN.fullmatch(cleaned):
        raise ValueError("INVALID_INPUT: applicant.phone_country_code must be a numeric calling code.")
    return cleaned if cleaned.startswith("+") else f"+{cleaned}"


def _validate_url(value: object, field: str) -> str:
    cleaned = _clean_text(value, field, max_len=500)
    if any(ch.isspace() for ch in cleaned):
        raise ValueError(f"INVALID_INPUT: applicant.{field} must be a valid http(s) URL.")
    parsed = urlparse(cleaned)
    host = parsed.hostname or ""
    if parsed.scheme not in {"http", "https"} or not host or "." not in host:
        raise ValueError(f"INVALID_INPUT: applicant.{field} must be a valid http(s) URL.")
    return cleaned


def _validate_resume_path(value: object, *, check_exists: bool = True) -> str:
    cleaned = _clean_text(value, "resume_path", max_len=1024)
    try:
        path = Path(cleaned).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        raise ValueError("INVALID_INPUT: applicant.resume_path must be a valid local PDF file path.") from None
    if path.suffix.lower() != ".pdf":
        raise ValueError("INVALID_INPUT: applicant.resume_path must point to a .pdf file.")
    if check_exists:
        try:
            exists = path.is_file()
        except OSError:
            exists = False
        if not exists:
            raise ValueError("INVALID_INPUT: applicant.resume_path must point to an existing local .pdf file.")
    return str(path)


def validate_applicant(applicant: object, *, check_resume_exists: bool = True) -> dict:
    """Strictly validate private applicant details without echoing values in errors."""
    if not isinstance(applicant, dict):
        raise ValueError("INVALID_INPUT: Profile applicant must be an object.")
    if applicant.keys() - ALL_APPLICANT_FIELDS:
        raise ValueError("INVALID_INPUT: Unknown applicant field in profile.json.")
    normalized: dict = {}
    for key, value in applicant.items():
        if value is None:
            normalized[key] = None
            continue
        if key in TEXT_FIELDS:
            normalized[key] = _clean_text(value, key)
        elif key == "email":
            normalized[key] = _validate_email(value)
        elif key == "phone":
            normalized[key] = _validate_phone(value)
        elif key == "phone_country_code":
            normalized[key] = _validate_country_code(value)
        elif key in URL_FIELDS:
            normalized[key] = _validate_url(value, key)
        elif key == "graduation":
            cleaned = _clean_text(value, "graduation", max_len=10)
            if not GRADUATION_PATTERN.fullmatch(cleaned):
                raise ValueError("INVALID_INPUT: applicant.graduation must use YYYY-MM format or null.")
            normalized[key] = cleaned
        elif key == "gpa":
            if type(value) not in (int, float) or not math.isfinite(float(value)) or not (0.0 <= float(value) <= 100.0):
                raise ValueError("INVALID_INPUT: applicant.gpa must be a number between 0 and 100 or null.")
            normalized[key] = float(value)
        elif key in BOOL_FIELDS:
            if type(value) is not bool:
                raise ValueError(f"INVALID_INPUT: applicant.{key} must be a boolean or null.")
            normalized[key] = value
        elif key == "prior_employers":
            if not isinstance(value, list):
                raise ValueError("INVALID_INPUT: applicant.prior_employers must be a list of strings or null.")
            cleaned_list = [_clean_text(item, "prior_employers", max_len=120) for item in value]
            normalized[key] = list(dict.fromkeys(cleaned_list))
        elif key == "eeo":
            if not isinstance(value, dict) or (value.keys() - EEO_FIELDS):
                raise ValueError("INVALID_INPUT: applicant.eeo must contain only gender, race, veteran, or disability.")
            eeo_norm = {}
            for eeo_key, eeo_val in value.items():
                eeo_norm[eeo_key] = None if eeo_val is None else _clean_text(eeo_val, f"eeo.{eeo_key}", max_len=120)
            normalized[key] = eeo_norm
        elif key == "resume_path":
            normalized[key] = _validate_resume_path(value, check_exists=check_resume_exists)
    return normalized


def merge_applicant(current_raw: object, updates_raw: object) -> dict:
    """Validate and merge applicant updates onto existing applicant details."""
    current = validate_applicant(current_raw, check_resume_exists=False) if current_raw else {}
    updates = validate_applicant(updates_raw, check_resume_exists=True)
    if isinstance(updates.get("eeo"), dict):
        merged_eeo = {**(current.get("eeo") or {}), **updates["eeo"]}
        merged_eeo = {k: v for k, v in merged_eeo.items() if v is not None}
        updates = {**updates, "eeo": merged_eeo or None}
    return {**current, **updates}
