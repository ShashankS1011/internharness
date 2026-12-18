"""Rank local snapshot postings against confirmed applicant evidence."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from fractions import Fraction
import re
import unicodedata

from ..site_feed import resolve_posting_geography
from .demand import FAMILIES, evidenced_skills, safe_url
from .eligibility import GATES, validate_eligibility
from .restrictions import evaluate_restrictions, extract_restrictions
from .skill_graph import skill_coverage
from .snapshot import parse_time

OUTCOME_ORDER = {
    "passes_selected_checks": 0,
    "eligibility_unchecked": 1,
    "check_eligibility": 2,
    "excluded": 3,
}
NOT_STATED = "No restriction stated in the posting."
TAG_GATES = {gate: {gate} for gate in GATES} | {"class_year": {"class_year", "grad_window"}}
SOFT_FEED_TAG_VALUES = {"unknown", "offered", "not_required"}
SELECTED_GATES = {
    "citizenship": ("citizenship",), "needs_sponsorship": ("needs_sponsorship",),
    "class_year": ("class_year", "graduation"), "degree": ("degree",), "major": ("major",),
    "location": ("location", "relocate"), "language": ("languages",), "gpa": ("gpa",),
    "clearance": ("clearance",),
}


def effective_date(row):
    published = row["ats_published_at"]
    seen = row["first_seen_at"] if row["first_seen_exact"] else None
    if published:
        if len(published) == 10 and seen:
            if parse_time(seen).astimezone(timezone.utc).date().isoformat() == published:
                published = seen
        return published, "ats"
    return (seen, "first_seen_exact") if seen else (None, "unknown")


def is_us_role(row):
    """Same rule as the public site: the role must have at least one US work location."""
    place = resolve_posting_geography(row)
    return place.flag in {"US", "Mixed"} and bool(place.us_locations)


def demonstrated_skills(stories):
    return {
        skill for story in stories
        if story["status"] == "confirmed" and story["level"] == "demonstrated" and story.get("claims")
        for skill in set(story["skill_ids"]) & evidenced_skills(claim["text"] for claim in story["claims"])
    }


def _feed_checks(row, eligibility, covered):
    """Interpret cached tag evidence through the same clause rules as full descriptions."""
    if row["tag_status"] == "pending":
        return []
    source = {**row, "title": "", "location": "", "us_flag": ""}
    evidence = []
    for gate, field in GATES.items():
        gates = TAG_GATES[gate]
        tag = row["tags"].get(field)
        if not tag or not tag["ev"] or covered & gates:
            continue
        quote = tag["ev"]
        restrictions = extract_restrictions(source, quote)
        parsed = [
            check for check in evaluate_restrictions(source, restrictions, eligibility)
            if check["gate"] in gates
        ]
        if parsed:
            if row["us_flag"].casefold() == "mixed" and gate in ("needs_sponsorship", "citizenship"):
                parsed = [
                    {**check, "outcome": "unknown", "reason": "Verify which location this restriction applies to."}
                    for check in parsed if check["outcome"] != "not_stated"
                ]
            evidence.extend(parsed)
        elif gate in eligibility and (
            isinstance(tag["v"], list) or tag["v"] not in SOFT_FEED_TAG_VALUES
        ):
            evidence.append({
                "gate": gate, "outcome": "unknown", "quote": quote,
                "reason": "Verify the feed's eligibility quote against the employer's requirements.",
            })
    return evidence


def _eligibility(row, eligibility, restrictions, has_text):
    evidence = evaluate_restrictions(row, restrictions, eligibility)
    covered = {check["gate"] for check in evidence}
    if not has_text:
        evidence.extend(_feed_checks(row, eligibility, covered))
        covered.update(check["gate"] for check in evidence)
    for gate, fields in SELECTED_GATES.items():
        if not any(field in eligibility for field in fields) or covered & TAG_GATES.get(gate, {gate}):
            continue
        outcome = "not_stated"
        reason = NOT_STATED
        if gate == "needs_sponsorship" and eligibility[gate] is True:
            outcome = "unknown"
            reason = "No sponsorship policy stated in the posting. Verify sponsorship with the employer."
        evidence.append({"gate": gate, "outcome": outcome, "quote": None, "reason": reason})
        covered.add(gate)

    if not has_text and eligibility and not any(check["outcome"] == "conflict" for check in evidence):
        evidence.append({
            "gate": "description", "outcome": "unknown", "quote": None,
            "reason": "No description is available to check for additional requirements.",
        })
    if row["us_flag"].casefold() == "mixed" and evidence and "location" not in covered:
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


@dataclass
class Coverage:
    total: int
    covered: int
    partial: Fraction
    matched: set[str]
    missing: set[str]
    notes: list[str]

    @property
    def credit(self):
        return self.covered + self.partial


def _coverage(evidence, skills, kind):
    grouped = defaultdict(set)
    minimums = {}
    for item in evidence:
        if item["kind"] == kind:
            group_id = item["group_id"]
            grouped[group_id].add(item["skill"])
            minimums[group_id] = item.get("minimum", 1)
    result = Coverage(len(grouped), 0, Fraction(0), set(), set(), [])
    for group_id, group in grouped.items():
        hits = {skill: skills[skill] for skill in sorted(group) if skill in skills}
        if not hits:
            result.missing.update(group)
            continue
        minimum = minimums[group_id]
        if minimum > 1:
            # Multiple skills derived from one demonstrated skill count as one slot.
            sources = {}
            for skill, hit in sorted(hits.items(), key=lambda pair: pair[1][0], reverse=True):
                sources.setdefault(hit[2], (skill, hit))
            hits = dict(list(sources.values())[:minimum])
            if len(hits) < minimum:
                result.missing.update(group - hits.keys())
                continue
        best = sum(credit for credit, _, _ in hits.values()) / minimum if minimum > 1 else max(
            credit for credit, _, _ in hits.values()
        )
        if best == 1:
            result.covered += 1
        else:
            result.partial += best
            result.missing.update(group)
        for skill, (credit, method, source) in hits.items():
            if minimum == 1 and credit != best:
                continue
            if credit == 1:
                result.matched.add(skill)
            if method == "implied":
                result.notes.append(f"{skill} covered via {source}")
            elif method == "related":
                result.notes.append(f"{skill} partial credit via {source}")
                if minimum == 1:
                    break
    return result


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
        return fit, "core_shrinkage", f"core {float(covered):g}/{total} (shrunk {float(fit):.2f})"
    if fb_matched_count or fb_missing_count:
        net = fb_matched_count - fb_missing_count
        fit = Fraction(1, 2) * Fraction(net, abs(net) + 4) + Fraction(1, 5)
        return (
            fit,
            "fallback_mentions",
            f"fallback {net:+d} (matched {fb_matched_count} - missing {fb_missing_count})",
        )
    return Fraction(3, 25), "insufficient_text", "insufficient text (0/0)"


@dataclass
class Candidate:
    item: dict
    fit: Fraction
    core: Coverage
    preferred_rate: Fraction
    fallback_net: int
    fallback_matched_count: int
    timestamp: float


def rank_prefix(candidate):
    quotes = candidate.item["eligibility_quotes"]
    conflicts = sum(q["outcome"] == "conflict" for q in quotes)
    hard_bars = sum(q["outcome"] == "conflict" and q["gate"] != "location" for q in quotes)
    return OUTCOME_ORDER[candidate.item["eligibility_status"]], conflicts, hard_bars


def hand_rank_key(candidate):
    tie_covered = candidate.core.credit if candidate.core.total else candidate.fallback_matched_count
    return (
        *rank_prefix(candidate),
        -candidate.fit,
        -tie_covered,
        -candidate.preferred_rate,
        -candidate.fallback_net,
        -candidate.timestamp,
        candidate.item["posting_id"],
    )


def match(snapshot, profile, stories, family=None, days=30, limit=10):
    if snapshot is None:
        raise ValueError("NO_SNAPSHOT: Run ih sync to download a public snapshot.")
    family = family if family is not None else profile.get("target_family")
    if not isinstance(family, str) or family not in FAMILIES:
        raise ValueError("INVALID_INPUT: Choose a target family in intake or with the match family option.")
    if type(days) is not int or days < 1 or type(limit) is not int or limit < 1:
        raise ValueError("INVALID_INPUT: Match days and limit must be positive integers.")

    candidates = rank_candidates(snapshot, profile, stories, family, days)
    candidates.sort(key=hand_rank_key)
    return {
        "queue": [candidate.item for candidate in candidates[:limit]],
        "excluded_count": sum(candidate.item["eligibility_status"] == "excluded" for candidate in candidates),
    }


def rank_candidates(snapshot, profile, stories, family, days):
    """Build ranking and eligibility evidence for the local queue."""
    skills = demonstrated_skills(stories)
    demonstrated = skill_coverage(skills)
    as_of = parse_time(snapshot.as_of)
    eligibility = validate_eligibility(profile.get("eligibility", {}))
    index = snapshot.index()
    requirements = index["requirements"]
    mentions_map = index.get("mentions", {})
    restrictions_map = index.get("restrictions", {})
    available_text = set(index.get("restriction_text_available", ()))
    candidates = []
    identities = defaultdict(list)
    for row in snapshot.feed()["postings"]:
        if row["role_family"] != FAMILIES[family] or not is_us_role(row):
            continue
        effective, basis = effective_date(row)
        date = _date_value(effective)
        if date is not None and (as_of - date).total_seconds() / 86400 > days:
            continue

        posting_restrictions = restrictions_map.get(row["id"], ())
        status, quotes = _eligibility(row, eligibility, posting_restrictions, row["id"] in available_text)
        evidence = requirements.get(row["id"], [])
        core = _coverage(evidence, demonstrated, "core")
        preferred = _coverage(evidence, demonstrated, "preferred")
        preferred_rate = preferred.credit / preferred.total if preferred.total else Fraction(0)
        mentioned = set(mentions_map.get(row["id"], ())) | {e["skill"] for e in evidence}
        fb_matched = sorted(skills & mentioned)
        fb_missing = sorted(mentioned - skills)
        fit, score_basis, fit_basis = _fit_score(core.credit, core.total, len(fb_matched), len(fb_missing))
        notes = list(dict.fromkeys(core.notes + [f"preferred {note}" for note in preferred.notes]))
        if notes:
            fit_basis += " | " + ", ".join(notes)
        score = round(100 * core.credit / core.total) if core.total else None
        item = {
            "posting_id": row["id"], "title": row["title"], "company": row["company"],
            "url": safe_url(row["url"]), "eligibility_status": status, "eligibility_quotes": quotes,
            "effective_date": effective, "date_basis": basis, "covered_core": core.covered,
            "total_core": core.total, "score": score, "score_basis": score_basis, "fit_basis": fit_basis,
            "matched_skills": sorted(core.matched), "missing_skills": sorted(core.missing),
            "fallback_matched": fb_matched if not core.total else [],
            "fallback_missing": fb_missing if not core.total else [],
        }
        candidates.append(Candidate(
            item, fit, core, preferred_rate, len(fb_matched) - len(fb_missing), len(fb_matched),
            date.timestamp() if date is not None else float("-inf"),
        ))

        if row["id"] in available_text:
            identity = tuple(_identity_text(row[field]) for field in ("company", "title"))
            identities[identity].append((candidates[-1], row))

    return _collapse_duplicates(snapshot, candidates, identities)


def _identity_text(text):
    normalized = unicodedata.normalize("NFKC", text).casefold()
    return " ".join(re.findall(r"[^\W_]+[+#]*", normalized))


def _shingles(words):
    return set(zip(words, words[1:], words[2:]))


def _near_identical(left, right, threshold):
    return bool(left and right and len(left & right) >= threshold * len(left | right))


def _same_worksite_outcomes(left, right):
    def location_outcomes(item):
        return {check["outcome"] for check in item["eligibility_quotes"] if check["gate"] == "location"}

    return (left["eligibility_status"] == right["eligibility_status"]
            and location_outcomes(left) == location_outcomes(right))


def _collapse_duplicates(snapshot, candidates, identities):
    repeated = [members for members in identities.values() if len(members) > 1]
    selected = {candidate.item["posting_id"] for members in repeated for candidate, _ in members}
    descriptions = {
        posting_id: _identity_text(description)
        for posting_id, description in snapshot.descriptions(selected)
    } if selected else {}
    duplicates = set()
    for members in repeated:
        ranked = sorted(members, key=lambda pair: (
            -(_date_value(pair[1]["ats_published_at"]).timestamp() if pair[1]["ats_published_at"] else pair[0].timestamp),
            -parse_time(pair[1]["first_seen_at"]).timestamp(), pair[0].item["posting_id"],
        ))
        retained = []
        for candidate, row in ranked:
            posting_id = candidate.item["posting_id"]
            text = descriptions.get(posting_id)
            if not text:
                continue
            worksite = _identity_text(row.get("location") or "")
            published = (row["ats_published_at"] or "")[:10]
            shingles = _shingles(text.split()) if len(text) >= 200 else set()
            for previous, primary, similar_text, similar_shingles, worksites, same_day in retained:
                if worksite in worksites and (
                    text == similar_text or _near_identical(shingles, similar_shingles, 0.9)
                ):
                    duplicates.add(posting_id)
                    break
                if not (
                    worksite and all(worksites) and published and published == same_day
                    and len(text) >= 1000 and len(similar_text) >= 1000
                    and _near_identical(shingles, similar_shingles, 0.98)
                    and _same_worksite_outcomes(previous, candidate.item)
                ):
                    continue
                duplicates.add(posting_id)
                worksites.add(worksite)
                previous.setdefault("worksites", [primary]).append({
                    "posting_id": posting_id, "location": row["location"], "url": candidate.item["url"],
                })
                break
            else:
                primary = {"posting_id": posting_id, "location": row["location"], "url": candidate.item["url"]}
                retained.append((candidate.item, primary, text, shingles, {worksite}, published))
    return [candidate for candidate in candidates if candidate.item["posting_id"] not in duplicates]
