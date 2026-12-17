from dataclasses import dataclass, field

import pytest

from internharness.agent.demand import build_index
from internharness.agent.matching import effective_date, match
from internharness.enrich import sha256_text
from test_agent_snapshot import posting


@dataclass
class CachedFixture:
    rows: list
    texts: dict = field(default_factory=dict)
    as_of: str = "2026-12-17T19:00:00Z"

    def feed(self):
        return {"postings": self.rows}

    def index(self):
        return build_index(self.feed(), {
            posting_id: {"id": posting_id, "text": value, "sha256": sha256_text(value)}
            for posting_id, value in self.texts.items()
        })

    def descriptions(self, ids):
        return ((key, value) for key, value in self.texts.items() if key in ids)


def row(posting_id, **changes):
    return {**posting(posting_id), **changes}


def tagged(posting_id, key, value, quote, **changes):
    return row(posting_id, tag_status="rules",
               tags={key: {"v": value, "ev": quote, "src": "rules"}}, **changes)


def story(*skills, status="confirmed", level="demonstrated"):
    return {
        "status": status, "level": level, "skill_ids": skills,
        "claims": [{"claim_id": "c", "text": "An applicant-confirmed claim."}],
    }


@pytest.mark.parametrize("gate,value,key,pass_value,conflict_value,quote", [
    ("citizenship", "non_us_citizen", "citizenship", "not_required", "required", "US citizenship required."),
    ("needs_sponsorship", True, "sponsorship", "offered", "not_offered", "No sponsorship is available."),
    ("class_year", 2027, "class_years", [2027, 2028], [2028], "Graduation year 2028."),
    ("degree", "bachelors", "degree", ["bachelors", "masters"], ["phd"], "PhD Intern."),
])
def test_explicit_conflicts_rank_last(gate, value, key, pass_value, conflict_value, quote):
    conflict = tagged("a_conflict", key, conflict_value, quote)
    passing = tagged("z_pass", key, pass_value, "Pass evidence.")
    unknown = row("pending", tags=conflict["tags"])
    text = "Requirements:\nPython experience.\n"
    snapshot = CachedFixture([unknown, conflict, passing], {"a_conflict": text, "pending": text})
    profile = {"target_family": "swe", "eligibility": {gate: value}}

    result = match(snapshot, profile, [story("python")])
    passing, unknown, conflict = result["queue"]
    assert passing["eligibility_status"] == "passes_selected_checks"
    assert passing["score"] is None
    assert unknown["eligibility_status"] == "check_eligibility"
    assert unknown["score"] == 100
    assert conflict["eligibility_status"] == "excluded"
    assert conflict["score"] == 100
    assert conflict["eligibility_quotes"][0]["quote"] == quote
    assert conflict["eligibility_quotes"][0]["outcome"] == "conflict"
    assert result["excluded_count"] == 1
    assert match(snapshot, profile, [story("python")], limit=1)["excluded_count"] == 1


def test_only_confirmed_demonstrated_facts_cover_alternatives():
    text = "Minimum qualifications:\nPython or Java experience.\nSQL experience.\n"
    snapshot = CachedFixture([row("example")], {"example": text})
    profile = {"target_family": "swe"}
    pending = story("sql", status="pending")
    studied = story("sql", level="studied")
    revoked = story("sql", status="revoked")

    (unfounded,) = match(snapshot, profile, [pending, studied, revoked])["queue"]
    assert unfounded["eligibility_status"] == "eligibility_unchecked"
    assert unfounded["covered_core"] == 0
    assert unfounded["total_core"] == 2
    assert unfounded["score"] == 0
    assert set(unfounded["missing_skills"]) == {"java", "python", "sql"}

    (partial,) = match(snapshot, profile, [story("java", "python"), pending, studied, revoked])["queue"]
    assert partial["covered_core"] == 1
    assert partial["total_core"] == 2
    assert partial["score"] == 50
    assert partial["matched_skills"] == ["java", "python"]
    assert partial["missing_skills"] == ["sql"]


def test_unclear_enrollment_mixed_location_and_unknown_applicant():
    gate = "needs_sponsorship"
    rows = [
        tagged("mixed", "sponsorship", "not_offered", "No sponsorship.",
               us_flag="Mixed", location="Seattle; London"),
        tagged("enrollment", "sponsorship", "offered", "Sponsorship available."),
        tagged("clear", "sponsorship", "offered", "Sponsorship available."),
    ]
    snapshot = CachedFixture(rows, {
        "enrollment": "Qualifications:\nMust be enrolled full time after the internship.",
    })
    result = match(snapshot, {"eligibility": {gate: True}}, [], family="swe")
    by_id = {item["posting_id"]: item for item in result["queue"]}
    assert by_id["clear"]["eligibility_status"] == "passes_selected_checks"
    assert by_id["enrollment"]["eligibility_status"] == "check_eligibility"
    assert by_id["enrollment"]["eligibility_quotes"][-1]["gate"] == "enrollment"
    assert by_id["mixed"]["eligibility_status"] == "check_eligibility"
    assert result["excluded_count"] == 0

    result = match(snapshot, {"eligibility": {gate: None}}, [], family="swe")
    assert all(item["eligibility_status"] == "check_eligibility" for item in result["queue"])


def test_freshness_known_dates_and_deterministic_ties():
    before = "2026-11-17T18:59:59Z"
    boundary = "2026-11-17T19:00:00Z"
    undated = row("undated", ats_published_at=None, first_seen_exact=False)
    recent_ats = row("recent", ats_published_at="2026-12-16",
                     first_seen_at="2026-12-16T23:15:00Z")
    old = row("old", ats_published_at=before)
    last = row("last_scored", ats_published_at=None, first_seen_at=boundary)
    assert effective_date(recent_ats) == ("2026-12-16T23:15:00Z", "ats")
    assert effective_date(last) == (boundary, "first_seen_exact")
    assert effective_date(undated) == (None, "unknown")
    assert effective_date(old) == (before, "ats")

    rows = [row("c_tie"), row("b_tie"), last, old, undated, recent_ats,
            row("a_preferred", ats_published_at="2026-12-15"), row("other", role_family="Data")]
    core = "Minimum qualifications:\nPython experience.\n"
    descriptions = {
        "b_tie": core, "c_tie": core, "last_scored": core,
        "a_preferred": core + "Preferred qualifications:\nSQL experience.\n",
    }
    result = match(CachedFixture(rows, descriptions), {}, [story("python", "sql")], family="swe")
    assert [item["posting_id"] for item in result["queue"]] == [
        "a_preferred", "b_tie", "c_tie", "last_scored", "recent", "undated",
    ]
    assert result["queue"][-1]["score"] is None
    assert result == match(CachedFixture(rows[::-1], descriptions), {}, [story("python", "sql")], family="swe")
