"""Rank local snapshot postings against confirmed applicant evidence."""

from collections import defaultdict
from datetime import datetime, timezone
from fractions import Fraction
import re

from ..tags import DEGREE_VALUES, MAX_EV_CHARS
from .demand import FAMILIES, safe_url
from .eligibility import GATES, validate_eligibility
from .snapshot import parse_time

OUTCOME_ORDER = {
    "passes_selected_checks": 0,
    "eligibility_unchecked": 1,
    "check_eligibility": 2,
    "excluded": 3,
}
# Year and degree tags do not cover these narrower enrollment conditions.
ENROLLMENT_RULE = re.compile(
    r"\b(?:must|required to|need to)\s{1,8}(?:be\s{1,8})?(?:currently\s{1,8})?"
    r"(?:enrolled\b[^.\n]{0,120}\b(?:full[- ]time|part[- ]time|during|through|after|"
    r"fall|summer|spring|winter)|"
    r"(?:return(?:ing)?\s{1,8}to|remain(?:ing)?\s{1,8}(?:in|enrolled in))\s{1,8}(?:school|"
    r"(?:a\s{1,8})?(?:college|university|degree program)))\b"
    r"|\b(?:enrolled|returning to school)\b[^.\n]{0,120}\b(?:after|following)\s{1,8}"
    r"(?:the\s{1,8})?(?:internship|program)\b",
    re.I,
)


def effective_date(row):
    published = row["ats_published_at"]
    seen = row["first_seen_at"] if row["first_seen_exact"] else None
    if published:
        if len(published) == 10 and seen:
            if parse_time(seen).astimezone(timezone.utc).date().isoformat() == published:
                published = seen
        return published, "ats"
    return (seen, "first_seen_exact") if seen else (None, "unknown")


def demonstrated_skills(stories):
    return {
        skill for story in stories
        if story["status"] == "confirmed" and story["level"] == "demonstrated" and story.get("claims")
        for skill in story["skill_ids"]
    }


def _valid_value(gate, value):
    if gate == "citizenship":
        return value in ("us_citizen", "non_us_citizen")
    if gate == "needs_sponsorship":
        return type(value) is bool
    if gate == "class_year":
        return type(value) is int and 1900 <= value <= 2200
    return isinstance(value, str) and value in DEGREE_VALUES


def _gate_conflicts(gate, applicant, required):
    if gate == "citizenship":
        return required == "required" and applicant == "non_us_citizen"
    if gate == "needs_sponsorship":
        return required == "not_offered" and applicant
    return applicant not in required


def _eligibility(row, eligibility):
    evidence = []
    mixed = row["us_flag"].casefold() == "mixed"
    for gate, field in GATES.items():
        if gate not in eligibility:
            continue
        applicant = eligibility[gate]
        tag = row["tags"].get(field)
        quote = tag["ev"] if tag else None
        if row["tag_status"] == "pending":
            outcome, reason = "unknown", "Feed tags are pending."
        elif not _valid_value(gate, applicant):
            outcome, reason = "unknown", "Applicant information is missing or unclear."
        elif mixed and gate in {"citizenship", "needs_sponsorship"}:
            outcome, reason = "unknown", "Check which location the employer's rule applies to."
        elif not tag or tag["v"] == "unknown":
            outcome, reason = "unknown", "No explicit requirement available in the feed."
        elif _gate_conflicts(gate, applicant, tag["v"]):
            outcome, reason = "conflict", "Applicant information conflicts with the quoted requirement."
        else:
            outcome, reason = "passes", "Applicant information satisfies the quoted feed tag."
        evidence.append({"gate": gate, "outcome": outcome, "quote": quote, "reason": reason})

    if mixed and evidence:
        evidence.append({
            "gate": "location", "outcome": "unknown", "quote": row["location"] or None,
            "reason": "The posting lists more than one country.",
        })
    if not evidence:
        return "eligibility_unchecked", evidence
    outcomes = {item["outcome"] for item in evidence}
    if "conflict" in outcomes:
        return "excluded", evidence
    if "unknown" in outcomes:
        return "check_eligibility", evidence
    return "passes_selected_checks", evidence


def _coverage(evidence, skills, kind):
    grouped = defaultdict(set)
    for item in evidence:
        if item["kind"] == kind:
            grouped[item["group_id"]].add(item["skill"])
    supported = set()
    missing = set()
    covered = 0
    for group in grouped.values():
        hits = skills & group
        if hits:
            supported.update(hits)
            covered += 1
        else:
            missing.update(group)
    return covered, len(grouped), supported, missing


def _date_value(effective):
    if effective is None:
        return None
    if len(effective) == 10:
        return datetime.fromisoformat(effective).replace(tzinfo=timezone.utc)
    return parse_time(effective)


def match(snapshot, profile, stories, family=None, days=30, limit=10):
    if snapshot is None:
        raise ValueError("NO_SNAPSHOT: Run ih sync to download a public snapshot.")
    family = family if family is not None else profile.get("target_family")
    if not isinstance(family, str) or family not in FAMILIES:
        raise ValueError("INVALID_INPUT: Choose a target family in intake or with the match family option.")
    if type(days) is not int or days < 1 or type(limit) is not int or limit < 1:
        raise ValueError("INVALID_INPUT: Match days and limit must be positive integers.")

    skills = demonstrated_skills(stories)
    as_of = parse_time(snapshot.as_of)
    eligibility = validate_eligibility(profile.get("eligibility", {}))
    requirements = snapshot.index()["requirements"]
    candidates = []
    for row in snapshot.feed()["postings"]:
        if row["role_family"] != FAMILIES[family]:
            continue
        effective, basis = effective_date(row)
        date = _date_value(effective)
        if date is not None and (as_of - date).total_seconds() / 86400 > days:
            continue

        status, quotes = _eligibility(row, eligibility)
        evidence = requirements.get(row["id"], [])
        covered, total, matched, missing = _coverage(evidence, skills, "core")
        preferred, total_preferred, _, _ = _coverage(evidence, skills, "preferred")
        score = round(100 * covered / total) if total else None
        candidates.append(({
            "posting_id": row["id"], "title": row["title"], "company": row["company"],
            "url": safe_url(row["url"]), "eligibility_status": status, "eligibility_quotes": quotes,
            "effective_date": effective, "date_basis": basis, "covered_core": covered,
            "total_core": total, "score": score, "matched_skills": sorted(matched),
            "missing_skills": sorted(missing),
        }, Fraction(preferred, total_preferred or 1), date.timestamp() if date is not None else float("-inf")))

    _check_uncovered_enrollment(snapshot, candidates)

    def rank(candidate):
        item, preferred, timestamp = candidate
        total = item["total_core"]
        return (
            OUTCOME_ORDER[item["eligibility_status"]], total == 0,
            -Fraction(item["covered_core"], total or 1), -preferred if total else 0,
            -timestamp, item["posting_id"],
        )

    candidates.sort(key=rank)
    return {
        "queue": [item for item, _, _ in candidates[:limit]],
        "excluded_count": sum(item["eligibility_status"] == "excluded" for item, _, _ in candidates),
    }


def _check_uncovered_enrollment(snapshot, candidates):
    selected = {
        item["posting_id"]: item for item, _, _ in candidates
        if item["eligibility_status"] in ("passes_selected_checks", "check_eligibility")
    }
    if not selected:
        return
    notes = dict.fromkeys(selected)
    for posting_id, description in snapshot.descriptions(selected):
        if not description.strip():
            continue
        match = ENROLLMENT_RULE.search(description)
        if match:
            notes[posting_id] = match.group(0)[:MAX_EV_CHARS].strip()
        else:
            del notes[posting_id]
    for posting_id, quote in notes.items():
        item = selected[posting_id]
        item["eligibility_status"] = "check_eligibility"
        item["eligibility_quotes"].append({
            "gate": "enrollment", "outcome": "unknown", "quote": quote,
            "reason": ("Check the additional enrollment condition with the employer." if quote else
                       "No description is available to check for additional enrollment conditions."),
        })
