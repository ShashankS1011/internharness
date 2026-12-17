"""Rank local snapshot postings against confirmed applicant evidence."""

from collections import defaultdict
from datetime import datetime, timezone
from fractions import Fraction
import re

from ..tags import DEGREE_VALUES, MAX_EV_CHARS
from .demand import FAMILIES, safe_url
from .eligibility import CITIZENSHIP_VALUES, GATES, validate_eligibility
from .restrictions import CITIZEN_OR_PR, evaluate_restrictions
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
PR_ACCEPTED_QUOTE = re.compile(
    r"\b(?:permanent\s+residen(?:t|ce)|green\s+card|u\.?s\.?\s+person|protected\s+individual)\b",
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
        return value in CITIZENSHIP_VALUES
    if gate == "needs_sponsorship":
        return type(value) is bool
    if gate == "class_year":
        return type(value) is int and 1900 <= value <= 2200
    return isinstance(value, str) and value in DEGREE_VALUES


def _citizenship_outcome(applicant, required, quote, restrictions):
    if required != "required":
        return "passes", "Applicant information satisfies the quoted feed tag."
    if applicant == "us_citizen":
        return "passes", "Applicant information satisfies the quoted feed tag."
    text_rules = [r["value"]["rule"] for r in restrictions if r["type"] == "citizenship"]
    accepts_pr = (
        "us_citizen_or_pr" in text_rules
        or (isinstance(quote, str) and bool(PR_ACCEPTED_QUOTE.search(quote) or CITIZEN_OR_PR.search(quote)))
    )
    if applicant == "us_permanent_resident":
        if accepts_pr:
            return "passes", "Permanent resident satisfies the US citizen or permanent resident requirement."
        if "us_citizen_only" in text_rules:
            return "conflict", "Applicant information conflicts with the quoted requirement."
        return "unknown", "Check whether permanent residents are accepted for this citizenship requirement."
    return "conflict", "Applicant information conflicts with the quoted requirement."


def _gate_conflicts(gate, applicant, required):
    if gate == "citizenship":
        return required == "required" and applicant == "non_us_citizen"
    if gate == "needs_sponsorship":
        return required == "not_offered" and applicant
    return applicant not in required


def _eligibility(row, eligibility, restrictions=()):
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
        elif gate == "citizenship":
            outcome, reason = _citizenship_outcome(applicant, tag["v"], quote, restrictions)
        elif _gate_conflicts(gate, applicant, tag["v"]):
            if (
                gate == "class_year"
                and isinstance(quote, str)
                and re.search(rf"\bgraduat(?:ing|ion)\b[^.\n]{{0,20}}\b{applicant}\b", quote, re.I)
            ):
                outcome, reason = "passes", "Applicant graduation year is explicitly listed in the quoted requirement."
            else:
                outcome, reason = "conflict", "Applicant information conflicts with the quoted requirement."
        else:
            outcome, reason = "passes", "Applicant information satisfies the quoted feed tag."
        evidence.append({"gate": gate, "outcome": outcome, "quote": quote, "reason": reason})

    # Merge text-extracted restriction checks (major, location, language, gpa, grad_window, enrollment, clearance, etc.)
    extra = evaluate_restrictions(row, list(restrictions), eligibility)
    by_gate_idx = {item["gate"]: idx for idx, item in enumerate(evidence)}
    for item in extra:
        gate = item["gate"]
        if gate in by_gate_idx:
            idx = by_gate_idx[gate]
            # Upgrade an unknown feed-tag result if text restriction resolved it (conflict or passes).
            if evidence[idx]["outcome"] == "unknown" and item["outcome"] in ("conflict", "passes"):
                evidence[idx] = item
        else:
            evidence.append(item)

    if mixed and evidence and not any(item["gate"] == "location" for item in evidence):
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


def _fit_score(covered, total, fb_matched_count, fb_missing_count):
    """Compute exact rational fit score with Bayesian shrinkage for core coverage and mention fallback."""
    if total > 0:
        # Beta(0.5, 2.0) posterior mean: 2/3 (5/11=0.455) > 1/1 (3/7=0.429), 0/1 (1/7) > 0/2 (1/9).
        fit = Fraction(2 * covered + 1, 2 * total + 5)
        return fit, "core_shrinkage", f"core {covered}/{total} (shrunk {float(fit):.2f})"
    if fb_matched_count or fb_missing_count:
        net = fb_matched_count - fb_missing_count
        fit = Fraction(1, 2) * Fraction(net, abs(net) + 4) + Fraction(1, 5)
        return (
            fit,
            "fallback_mentions",
            f"fallback {net:+d} (matched {fb_matched_count} - missing {fb_missing_count})",
        )
    return Fraction(3, 25), "insufficient_text", "insufficient text (0/0)"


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
    index = snapshot.index()
    requirements = index["requirements"]
    mentions_map = index.get("mentions", {})
    restrictions_map = index.get("restrictions", {})
    candidates = []
    for row in snapshot.feed()["postings"]:
        if row["role_family"] != FAMILIES[family]:
            continue
        effective, basis = effective_date(row)
        date = _date_value(effective)
        if date is not None and (as_of - date).total_seconds() / 86400 > days:
            continue

        posting_restrictions = restrictions_map.get(row["id"], ())
        status, quotes = _eligibility(row, eligibility, posting_restrictions)
        evidence = requirements.get(row["id"], [])
        covered, total, matched, missing = _coverage(evidence, skills, "core")
        preferred, total_preferred, _, _ = _coverage(evidence, skills, "preferred")
        preferred_rate = Fraction(preferred, total_preferred) if total_preferred else Fraction(0, 1)
        mentioned = set(mentions_map.get(row["id"], ())) | {e["skill"] for e in evidence}
        fb_matched = sorted(skills & mentioned)
        fb_missing = sorted(mentioned - skills)
        fb_net = len(fb_matched) - len(fb_missing)
        fit, score_basis, fit_basis = _fit_score(covered, total, len(fb_matched), len(fb_missing))
        score = round(100 * covered / total) if total else None
        tie_covered = covered if total else len(fb_matched)
        candidates.append(({
            "posting_id": row["id"], "title": row["title"], "company": row["company"],
            "url": safe_url(row["url"]), "eligibility_status": status, "eligibility_quotes": quotes,
            "effective_date": effective, "date_basis": basis, "covered_core": covered,
            "total_core": total, "score": score, "score_basis": score_basis, "fit_basis": fit_basis,
            "matched_skills": sorted(matched), "missing_skills": sorted(missing),
            "fallback_matched": fb_matched if not total else [],
            "fallback_missing": fb_missing if not total else [],
        }, fit, tie_covered, preferred_rate, fb_net, date.timestamp() if date is not None else float("-inf")))

    _check_uncovered_enrollment(snapshot, candidates)

    def rank(candidate):
        item, fit, tie_covered, preferred_rate, fb_net, timestamp = candidate
        conflicts = sum(q["outcome"] == "conflict" for q in item["eligibility_quotes"])
        hard_bars = sum(
            q["outcome"] == "conflict" and q["gate"] != "location"
            for q in item["eligibility_quotes"]
        )
        return (
            OUTCOME_ORDER[item["eligibility_status"]],
            conflicts,
            hard_bars,
            -fit,
            -tie_covered,
            -preferred_rate,
            -fb_net,
            -timestamp,
            item["posting_id"],
        )

    candidates.sort(key=rank)
    return {
        "queue": [item for item, *_ in candidates[:limit]],
        "excluded_count": sum(item["eligibility_status"] == "excluded" for item, *_ in candidates),
    }


def _check_uncovered_enrollment(snapshot, candidates):
    selected = {
        item["posting_id"]: item for item, *_ in candidates
        if item["eligibility_status"] in ("passes_selected_checks", "check_eligibility")
        and not any(q["gate"] == "enrollment" for q in item["eligibility_quotes"])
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
