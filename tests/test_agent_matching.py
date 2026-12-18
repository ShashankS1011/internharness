from dataclasses import dataclass, field

import pytest

from internharness.agent.demand import build_index
from internharness.agent.matching import effective_date, match
from internharness.agent.server import _compact_match_entry, _format_compact_match
from internharness.enrich import sha256_text
from internharness.tags import MAX_EV_CHARS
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
        "claims": [{"claim_id": skill, "text": f"I built a project using {skill}."} for skill in skills],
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
    snapshot = CachedFixture([unknown, conflict, passing], {
        "a_conflict": text, "pending": text, "z_pass": "Welcome to our team.",
    })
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
        "clear": "Welcome to our team.",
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


def test_enrollment_quote_is_reported_alongside_another_unknown_and_bounded():
    rows = [
        tagged("enrollment", "degree", ["bachelors"], "Bachelor's degree."),
        tagged("overlong_gap", "degree", ["bachelors"], "Bachelor's degree."),
    ]
    phrase = f"Required to be currently enrolled {'A' * 112} full-time"
    snapshot = CachedFixture(rows, {
        "enrollment": phrase,
        "overlong_gap": f"Must be enrolled {'A' * 5000} full-time",
    })
    profile = {"eligibility": {"degree": "bachelors", "needs_sponsorship": True}}

    first, second = match(snapshot, profile, [], family="swe")["queue"]
    assert first["posting_id"] == "enrollment"
    assert first["eligibility_status"] == "check_eligibility"
    assert [(quote["gate"], quote["outcome"]) for quote in first["eligibility_quotes"]] == [
        ("needs_sponsorship", "unknown"), ("degree", "passes"), ("enrollment", "unknown"),
    ]
    quote = first["eligibility_quotes"][-1]["quote"]
    assert len(quote) == MAX_EV_CHARS
    assert phrase.startswith(quote)
    assert [quote["gate"] for quote in second["eligibility_quotes"]] == ["needs_sponsorship", "degree"]


@pytest.mark.parametrize("other_text", ["", "Welcome to our team."])
def test_missing_description_marks_enrollment_unknown(other_text):
    rows = [
        tagged("missing", "degree", ["bachelors"], "Bachelor's degree."),
        tagged("other", "degree", ["bachelors"], "Bachelor's degree."),
    ]
    texts = {"other": other_text} if other_text else {}
    profile = {"eligibility": {"degree": "bachelors"}}
    result = match(CachedFixture(rows, texts), profile, [], family="swe")
    by_id = {item["posting_id"]: item for item in result["queue"]}
    for posting_id in ("missing",) if other_text else ("missing", "other"):
        item = by_id[posting_id]
        assert item["eligibility_status"] == "check_eligibility"
        assert item["eligibility_quotes"][-1] == {
            "gate": "enrollment", "outcome": "unknown", "quote": None,
            "reason": "No description is available to check for additional enrollment conditions.",
        }
    if other_text:
        assert by_id["other"]["eligibility_status"] == "passes_selected_checks"


@pytest.mark.parametrize("eligibility", [{"sponsorship": True}, {"class_years": 2027}, [], None])
def test_invalid_profile_eligibility_fails_even_without_candidate_rows(eligibility):
    with pytest.raises(ValueError, match="INVALID_INPUT: .*eligibility"):
        match(CachedFixture([]), {"eligibility": eligibility}, [], family="swe")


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


def test_match_explains_implied_and_partial_skill_coverage():
    snapshot = CachedFixture([row("graph")], {
        "graph": "Qualifications\nExperience with deep learning.\n"
                 "Experience with TensorFlow or JAX.\nExperience with Docker.",
    })
    (item,) = match(snapshot, {"target_family": "swe"}, [
        story("pytorch"), story("docker", status="pending"),
    ])["queue"]
    assert item["covered_core"] == 1
    assert item["total_core"] == 3
    assert item["score"] == 50
    assert item["matched_skills"] == ["deep_learning"]
    assert item["missing_skills"] == ["docker", "jax", "tensorflow"]
    assert "deep_learning covered via pytorch" in item["fit_basis"]
    assert item["fit_basis"].count("partial credit via pytorch") == 1
    assert "covered via pytorch" in _format_compact_match([_compact_match_entry(item)], 0)


def test_match_does_not_credit_arbitrary_or_negated_claims():
    snapshot = CachedFixture([row("project")], {"project": "Qualifications\nPython is required."})
    arbitrary = story("python")
    arbitrary["claims"][0]["text"] = "I added a dozen tests to the project."
    negated = story("python")
    negated["claims"][0]["text"] = "I have never used Python."
    third_party = story("python")
    third_party["claims"][0]["text"] = "My teammate wrote the Python implementation."
    result = match(snapshot, {}, [arbitrary, negated, third_party], family="swe")["queue"][0]
    assert result["score"] == 0 and result["missing_skills"] == ["python"]


def test_minimum_skill_choices_and_compound_choice_review():
    snapshot = CachedFixture([row("counted"), row("compound")], {
        "counted": "Minimum qualifications\nExperience with at least two of Python, Java, and SQL is required.",
        "compound": "Minimum qualifications\nMust have experience with Python and SQL or Java and C++.",
    })
    one = {job["posting_id"]: job for job in match(snapshot, {}, [story("python")], family="swe")["queue"]}
    assert one["counted"]["score"] == 0
    assert one["compound"]["score"] is None
    assert snapshot.index()["review"]["compound"]
    two = match(snapshot, {}, [story("python", "java")], family="swe")["queue"][0]
    assert two["posting_id"] == "counted" and two["score"] == 100
    assert two["covered_core"] == two["total_core"] == 1
