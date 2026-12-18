from dataclasses import dataclass, field

import pytest

from internharness.agent.demand import build_index
from internharness.agent.matching import effective_date, match
from internharness.agent.server import _compact_match_entry, _format_compact_match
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
        "claims": [{"claim_id": skill, "text": f"I built a project using {skill}."} for skill in skills]
        or [{"claim_id": "notes", "text": "I wrote notes by hand."}],
    }


@pytest.mark.parametrize("gate,value,quote,accepted", [
    ("citizenship", "non_us_citizen", "US citizenship required.", "US citizenship is not required."),
    ("needs_sponsorship", True, "No sponsorship is available.", "Visa sponsorship is available."),
    ("class_year", 2027, "Applicants must be graduating in 2028.", "Applicants must be graduating in 2027."),
    ("degree", "bachelors", "Applicants must be enrolled in a PhD program.",
     "Applicants must be pursuing a Bachelor's or Master's degree."),
])
def test_explicit_conflicts_rank_last(gate, value, quote, accepted):
    snapshot = CachedFixture([row("pending"), row("a_conflict"), row("z_pass")], {
        "a_conflict": f"{quote}\nRequirements:\nPython experience.",
        "z_pass": accepted,
    })
    profile = {"target_family": "swe", "eligibility": {gate: value}}

    result = match(snapshot, profile, [story("python")])
    passing, unknown, conflict = result["queue"]
    assert passing["eligibility_status"] == "passes_selected_checks"
    assert passing["score"] is None
    assert unknown["eligibility_status"] == "check_eligibility"
    assert unknown["score"] is None
    assert conflict["eligibility_status"] == "excluded"
    assert conflict["score"] == 100
    deciding = next(check for check in conflict["eligibility_quotes"] if check["outcome"] == "conflict")
    assert deciding["quote"] == quote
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
        row("enrollment"),
        row("clear"),
    ]
    snapshot = CachedFixture(rows, {
        "enrollment": "Qualifications:\nYou must return to school after the internship. Visa sponsorship is available.",
        "clear": "Visa sponsorship is available.",
    })
    result = match(snapshot, {"eligibility": {gate: True}}, [], family="swe")
    by_id = {item["posting_id"]: item for item in result["queue"]}
    assert by_id["clear"]["eligibility_status"] == "passes_selected_checks"
    assert by_id["enrollment"]["eligibility_status"] == "check_eligibility"
    assert any(check["gate"] == "enrollment" for check in by_id["enrollment"]["eligibility_quotes"])
    assert by_id["mixed"]["eligibility_status"] == "check_eligibility"
    assert result["excluded_count"] == 0

    result = match(snapshot, {"eligibility": {gate: None}}, [], family="swe")
    by_id = {item["posting_id"]: item for item in result["queue"]}
    assert by_id["mixed"]["eligibility_status"] == "check_eligibility"
    assert by_id["enrollment"]["eligibility_status"] == "check_eligibility"


def test_enrollment_quote_is_reported_alongside_another_unknown_and_bounded():
    phrase = f"Required to be currently enrolled full-time during the internship {'A' * 500}."
    snapshot = CachedFixture([row("enrollment")], {"enrollment": phrase})
    profile = {"eligibility": {"degree": "bachelors", "needs_sponsorship": True}}

    (item,) = match(snapshot, profile, [], family="swe")["queue"]
    assert item["eligibility_status"] == "check_eligibility"
    checks = {quote["gate"]: quote for quote in item["eligibility_quotes"]}
    assert checks["needs_sponsorship"]["outcome"] == "unknown"
    assert checks["degree"]["outcome"] == "not_stated"
    assert checks["enrollment"]["outcome"] == "unknown"
    assert phrase.startswith(checks["enrollment"]["quote"])
    assert len(checks["enrollment"]["quote"]) <= 320


def test_missing_description_marks_reading_coverage_unknown():
    rows = [row("missing"), row("other")]
    profile = {"eligibility": {"degree": "bachelors"}}
    result = match(CachedFixture(rows, {"other": "Welcome to our team."}), profile, [], family="swe")
    by_id = {item["posting_id"]: item for item in result["queue"]}
    assert by_id["missing"]["eligibility_status"] == "check_eligibility"
    assert by_id["missing"]["eligibility_quotes"][-1] == {
        "gate": "description", "outcome": "unknown", "quote": None,
        "reason": "No description is available to check for additional requirements.",
    }
    assert by_id["other"]["eligibility_status"] == "passes_selected_checks"


def test_silence_does_not_block_selected_checks_except_needed_sponsorship():
    snapshot = CachedFixture([row("silent")], {"silent": "Build and test tools alongside our engineering team."})
    eligibility = {"citizenship": "us_citizen", "degree": "bachelors", "class_year": 2027,
                   "needs_sponsorship": False, "languages": ["English"]}
    (applicant,) = match(snapshot, {"eligibility": eligibility}, [], family="swe")["queue"]
    assert applicant["eligibility_status"] == "passes_selected_checks"
    assert {check["outcome"] for check in applicant["eligibility_quotes"]} == {"not_stated"}
    assert {check["reason"] for check in applicant["eligibility_quotes"]} == {"No restriction stated in the posting."}

    eligibility["needs_sponsorship"] = True
    (applicant,) = match(snapshot, {"eligibility": eligibility}, [], family="swe")["queue"]
    assert applicant["eligibility_status"] == "check_eligibility"
    assert [check["gate"] for check in applicant["eligibility_quotes"] if check["outcome"] == "unknown"] == [
        "needs_sponsorship",
    ]


def test_scoped_text_overrides_stale_feed_tag():
    course = tagged("co-op", "class_years", [2027], "Graduating in 2027.")
    snapshot = CachedFixture([course], {"co-op": "You must not be graduating in 2027."})
    (item,) = match(snapshot, {"eligibility": {"class_year": 2028}}, [], family="swe")["queue"]
    assert item["eligibility_status"] == "passes_selected_checks"
    assert item["eligibility_quotes"][0]["outcome"] == "passes"
    assert item["eligibility_quotes"][0]["quote"] == "You must not be graduating in 2027."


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

    rows = [row("c_tie", company="Company C"), row("b_tie", company="Company B"),
            {**last, "company": "Company L"}, old, undated, recent_ats,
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


def test_queue_collapses_near_identical_cross_board_postings():
    rows = [
        row("old", company="Example, Inc.", title="Data Intern", location="Boston, MA",
            ats_published_at="2026-12-14"),
        row("new", company=" example inc ", title="DATA intern", location="Boston MA",
            ats_published_at="2026-12-16"),
        row("different", company="Example Inc", title="Data Intern", location="Boston, MA"),
        row("duplicate", company="Example Inc", title="Data Intern", location="Boston, MA",
            ats_published_at="2026-12-12"),
        row("missing", company="Example Inc", title="Data Intern", location="Boston, MA"),
    ]
    details = " ".join(f"The team builds and tests component {i} for internal users." for i in range(18))
    snapshot = CachedFixture(rows, {
        "old": details,
        "duplicate": details,
        "new": details.replace("component 15", "module 15"),
        "different": details.replace("builds and tests component", "researches complex models"),
    })
    queue = match(snapshot, {}, [], family="swe")["queue"]
    assert {job["posting_id"] for job in queue} == {"new", "different", "missing"}


def test_same_day_worksite_variants_keep_both_application_links():
    boston = row("boston", location="Boston, MA", url="https://example.com/boston",
                 first_seen_at="2026-12-17T17:00:00Z")
    providence = row("providence", location="Providence, RI", url="https://example.com/providence")
    desc = " ".join(f"The intern will modify system {i}, report on performance and validate its output."
                    for i in range(70))
    snapshot = CachedFixture([boston, providence], {"boston": desc, "providence": desc + " Apply this week."})
    applicant = {"location": {"country": "US", "state": "MA", "city": "Boston"}, "relocate": "us"}
    (job,) = match(snapshot, {"eligibility": applicant}, [], family="swe")["queue"]
    assert job["posting_id"] == "boston"
    assert job["worksites"] == [
        {"posting_id": "boston", "location": "Boston, MA", "url": "https://example.com/boston"},
        {"posting_id": "providence", "location": "Providence, RI", "url": "https://example.com/providence"},
    ]
    assert _compact_match_entry(job)["worksites"] == job["worksites"]
    applicant["relocate"] = "none"
    queue = match(snapshot, {"eligibility": applicant}, [], family="swe")["queue"]
    assert [entry["eligibility_status"] for entry in queue] == ["passes_selected_checks", "excluded"]


def test_match_lists_only_roles_with_a_us_location():
    rows = [
        row("athens", location="Athens, Greece", us_flag="Non-US"),
        row("zipf", location="Zipf, Austria", us_flag="Unknown"),
        row("placeholder", location="3 Locations", us_flag="Unknown"),
        row("nyc", location="New York, NY", us_flag="US"),
        row("mixed", location="Seattle, WA; London, UK", us_flag="Mixed"),
    ]
    result = match(CachedFixture(rows), {}, [], family="swe")
    assert sorted(item["posting_id"] for item in result["queue"]) == ["mixed", "nyc"]
