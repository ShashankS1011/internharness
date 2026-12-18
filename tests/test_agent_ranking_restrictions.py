"""Tests for shared canonical vocabulary, eligibility restrictions, and shrinkage/fallback ranking."""

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import pytest

from internharness.agent.cli import main as cli_main
from internharness.agent.demand import ALL_SKILLS, VOCABULARIES, build_index, evidenced_skills
from internharness.agent.eligibility import validate_eligibility
from internharness.agent.matching import match
from internharness.agent.restrictions import evaluate_restrictions, extract_restrictions
from internharness.agent.server import PRIVATE_TOOLS, PUBLIC_TOOLS, ToolContext, match_result, profile_result
from internharness.agent.snapshot import sync
from internharness.agent.store import Store
from internharness.enrich import sha256_text
from test_agent_snapshot import PublicFixture, posting


@dataclass
class MiniSnapshot:
    rows: list
    texts: dict = field(default_factory=dict)
    as_of: str = "2026-12-17T19:00:00Z"

    @property
    def stale(self):
        return False

    def feed(self):
        return {"postings": self.rows}

    def index(self):
        return build_index(self.feed(), {
            pid: {"id": pid, "text": txt, "sha256": sha256_text(txt)}
            for pid, txt in self.texts.items()
        })

    def descriptions(self, ids):
        return ((k, v) for k, v in self.texts.items() if k in ids)


def make_row(pid, family="CS", **changes):
    return {**posting(pid), "role_family": family, **changes}


def make_story(*skills, status="confirmed", level="demonstrated"):
    names = {"aws": "AWS", "cpp": "C++", "go": "Go", "react": "React", "sql": "SQL"}
    return {
        "status": status, "level": level, "skill_ids": list(skills),
        "claims": [{"claim_id": f"c{index}", "text": f"I built a project with {names.get(skill, skill.replace('_', ' '))}."}
                   for index, skill in enumerate(skills)],
    }


# --- 1. Shared canonical vocabulary & alias precision ---

def test_shared_vocabulary_cross_family_and_evidenced_skills():
    assert len(ALL_SKILLS) >= 40
    assert [len(v) for v in VOCABULARIES.values()] == [12, 10, 10]
    # Data posting requiring Java and Kubernetes must count both
    row = make_row("data-java", family="Data")
    text = "Minimum Qualifications\nProficiency in Java, Kubernetes, and machine learning.\n"
    idx = build_index({"postings": [row]}, {"data-java": {"id": "data-java", "text": text, "sha256": sha256_text(text)}})
    got = {e["skill"] for e in idx["requirements"]["data-java"] if e["kind"] == "core"}
    assert {"java", "kubernetes", "machine_learning"} <= got
    # Demand reporting still uses family-specific VOCABULARIES
    assert [s["skill"] for s in idx["families"]["data"]["skills"]] == list(VOCABULARIES["data"])
    # Story tagging uses the shared vocabulary
    tagged = evidenced_skills([
        "Built a Go microservice deployed on AWS and Kubernetes with Rust bindings.",
        "Trained a computer vision model with ROS 2 and C++.",
    ])
    assert {"go", "distributed_systems", "aws", "kubernetes", "rust", "computer_vision", "ros", "cpp"} <= tagged


def test_precise_aliases_avoid_false_positives():
    text = (
        "Qualifications\n"
        "- Ready to go above and beyond and go-to-market quickly.\n"
        "- Grade C or higher in Section C; USB-C and C-suite communication.\n"
        "- Work with our R&D team in the Spark Program.\n"
        "- Attend networking events and pass drug testing and security clearance.\n"
        "- Strong word choice and communication skills.\n"
        "- 500 ML flask capacity.\n"
    )
    row = make_row("neg-aliases")
    idx = build_index({"postings": [row]}, {"neg-aliases": {"id": "neg-aliases", "text": text, "sha256": sha256_text(text)}})
    assert "neg-aliases" not in idx["requirements"]
    assert idx.get("mentions", {}).get("neg-aliases", []) == []


def test_recall_prose_headings_and_alternative_groups():
    text = (
        "Responsibilities\nUse Docker for deployments.\n"
        "The Ideal Candidate\n"
        "Basic SQL and Python knowledge.\n"
        "Proficiency in one or more programming languages: C, C++, Go, Rust, or C#.\n"
        "Experience with data processing frameworks such as Pandas, Apache Spark, or similar.\n"
        "Nice If You Have:\n"
        "Experience with Kubernetes or Terraform.\n"
    )
    row = make_row("prose")
    idx = build_index({"postings": [row]}, {"prose": {"id": "prose", "text": text, "sha256": sha256_text(text)}})
    core = {e["skill"] for e in idx["requirements"]["prose"] if e["kind"] == "core"}
    pref = {e["skill"] for e in idx["requirements"]["prose"] if e["kind"] == "preferred"}
    assert {"sql", "python", "c", "cpp", "go", "rust", "csharp", "pandas", "spark"} <= core
    assert "kubernetes" in pref and "kubernetes" not in core
    assert "docker" not in core


# --- 2. Eligibility restrictions & new optional profile fields ---

def test_major_closed_list_vs_lenient_and_relatedness():
    closed = "Qualifications\nCurrently pursuing a bachelor's degree in Fintech or Finance.\n"
    lenient = "Qualifications\nCurrently pursuing a bachelor's degree in Finance or a related field.\n"
    cs_closed = "Qualifications\nPursuing a bachelor's degree in Computer Science or Software Engineering.\n"
    snap = MiniSnapshot(
        [make_row("closed"), make_row("lenient"), make_row("cs_closed")],
        {"closed": closed, "lenient": lenient, "cs_closed": cs_closed},
    )
    # Data Science conflicts with closed Fintech/Finance, does NOT conflict with lenient or CS (related)
    res = match(snap, {"target_family": "swe", "eligibility": {"major": "Data Science", "degree": "bachelors"}}, [])
    by_id = {r["posting_id"]: r for r in res["queue"]}
    assert by_id["closed"]["eligibility_status"] == "excluded"
    assert by_id["lenient"]["eligibility_status"] == "check_eligibility"
    assert by_id["cs_closed"]["eligibility_status"] == "passes_selected_checks"

    # Missing major never conflicts
    res_missing = match(snap, {"target_family": "swe", "eligibility": {"major": None}}, [])
    assert all(r["eligibility_status"] != "excluded" for r in res_missing["queue"])


def test_location_residency_country_and_remote_us():
    rows = [
        make_row("remote_us", us_flag="US", location="Remote - US"),
        make_row("non_us", us_flag="Non-US", location="Toronto, ON"),
        make_row("belarus", us_flag="Unknown", location="Minsk"),
        make_row("onsite_ca", us_flag="US", location="San Jose, CA"),
    ]
    texts = {
        "remote_us": "This is a fully remote US internship.\nQualifications\nPython experience.",
        "non_us": "Location: This role is on-site in Toronto, ON.\nQualifications\nPython experience.",
        "belarus": "Living in Belarus and ready to visit our Minsk office.\nQualifications\nPython experience.",
        "onsite_ca": "This role is on-site in San Jose, CA.\nQualifications\nPython experience.",
    }
    snap = MiniSnapshot(rows, texts)

    # US student willing to relocate within US: remote_us & onsite_ca pass; non_us & belarus conflict
    prof_us = {"target_family": "swe", "eligibility": {"location": {"country": "US", "state": "NY"}, "relocate": "us"}}
    by_id = {r["posting_id"]: r for r in match(snap, prof_us, [])["queue"]}
    assert by_id["remote_us"]["eligibility_status"] == "passes_selected_checks"
    assert by_id["onsite_ca"]["eligibility_status"] == "passes_selected_checks"
    # Roles with no US location never reach the queue (same rule as the public site).
    assert "non_us" not in by_id and "belarus" not in by_id

    # US student willing to relocate only within state (NY): onsite_ca conflicts, remote_us NEVER conflicts
    prof_state = {"target_family": "swe", "eligibility": {"location": {"country": "US", "state": "NY"}, "relocate": "state"}}
    by_id_state = {r["posting_id"]: r for r in match(snap, prof_state, [])["queue"]}
    assert by_id_state["remote_us"]["eligibility_status"] == "passes_selected_checks"
    assert by_id_state["onsite_ca"]["eligibility_status"] == "excluded"


def test_language_gpa_clearance_citizenship_pr_and_grad_window():
    rows = [
        make_row("french_req", us_flag="US"),
        make_row("french_plus", us_flag="US"),
        make_row("gpa_req", us_flag="US"),
        make_row("gpa_100", us_flag="US"),
        make_row("clearance", us_flag="US"),
        make_row("us_pr_ok", us_flag="US", tag_status="rules", tags={"citizenship": {"v": "required", "src": "rules", "ev": "Must be a U.S. citizen or permanent resident."}}),
        make_row("us_cit_only", us_flag="US", tag_status="rules", tags={"citizenship": {"v": "required", "src": "rules", "ev": "U.S. citizenship is required."}}),
        make_row("grad_win", us_flag="US", title="SWE Intern Summer 2027"),
        make_row("return_school", us_flag="US", title="SWE Intern Summer 2027"),
    ]
    texts = {
        "french_req": "Requirements\nFluent in French.\nPython experience.",
        "french_plus": "Requirements\nFluent in English (French is a plus).\nPython experience.",
        "gpa_req": "Requirements\nMinimum GPA of 3.2.\nPython experience.",
        "gpa_100": "Requirements\nMinimum GPA of 85 or higher.\nPython experience.",
        "clearance": "Requirements\nAbility to obtain and maintain a U.S. Security Clearance.\nPython experience.",
        "us_pr_ok": "Requirements\nApplicant must be a U.S. Citizen or lawful permanent resident.\nPython experience.",
        "us_cit_only": "Requirements\nU.S. citizenship is required.\nPython experience.",
        "grad_win": "Requirements\nExpected graduation date between December 2027 and June 2028.\nPython experience.",
        "return_school": "Requirements\nMust be returning to school after the internship.\nPython experience.",
    }
    snap = MiniSnapshot(rows, texts)

    # Permanent resident, English-only, GPA 3.0, graduating May 2027
    prof = {
        "target_family": "swe",
        "eligibility": {
            "citizenship": "us_permanent_resident",
            "languages": ["english"],
            "gpa": 3.0,
            "graduation": "2027-05",
        },
    }
    by_id = {r["posting_id"]: r for r in match(snap, prof, [])["queue"]}
    assert by_id["french_req"]["eligibility_status"] == "excluded"
    assert by_id["french_plus"]["eligibility_status"] != "excluded"
    assert by_id["gpa_req"]["eligibility_status"] == "excluded"
    assert by_id["gpa_100"]["eligibility_status"] != "excluded"  # different scale -> unknown, never false conflict
    assert by_id["clearance"]["eligibility_status"] == "check_eligibility"
    assert by_id["us_pr_ok"]["eligibility_status"] == "passes_selected_checks"  # PR accepted!
    assert by_id["us_cit_only"]["eligibility_status"] == "excluded"  # US citizen only
    assert by_id["grad_win"]["eligibility_status"] == "excluded"  # 2027-05 < 2027-12
    assert by_id["return_school"]["eligibility_status"] == "check_eligibility"  # only a generic summer term is stated

    # Missing optional fields -> never conflict on language/gpa/grad_window
    prof_min = {"target_family": "swe", "eligibility": {"citizenship": "us_citizen"}}
    by_id_min = {r["posting_id"]: r for r in match(snap, prof_min, [])["queue"]}
    assert by_id_min["gpa_req"]["eligibility_status"] != "excluded"
    assert by_id_min["grad_win"]["eligibility_status"] != "excluded"
    assert by_id_min["clearance"]["eligibility_status"] != "excluded"
    assert by_id_min["us_cit_only"]["eligibility_status"] == "passes_selected_checks"


# --- 3. Ranking: shrinkage, fallback, and all required edge cases ---

def test_shrinkage_beats_one_of_one_and_ties_by_covered_and_preferred():
    rows = [
        make_row("one_of_one"),
        make_row("two_of_three"),
        make_row("two_of_two"),
        make_row("two_of_three_pref"),
    ]
    texts = {
        "one_of_one": "Requirements\nPython experience.\n",
        "two_of_three": "Requirements\nPython, SQL, and Rust experience.\n",
        "two_of_two": "Requirements\nPython and SQL experience.\n",
        "two_of_three_pref": "Requirements\nPython, SQL, and Rust experience.\nPreferred\nDocker experience.\n",
    }
    snap = MiniSnapshot(rows, texts)
    stories = [make_story("python", "sql", "docker")]
    queue = match(snap, {"target_family": "swe"}, stories)["queue"]
    assert [item["posting_id"] for item in queue] == [
        "two_of_two", "two_of_three_pref", "two_of_three", "one_of_one",
    ]
    assert queue[0]["score_basis"] == "core_shrinkage"
    assert "core 2/2" in queue[0]["fit_basis"]
    assert "core 2/3" in queue[1]["fit_basis"]


def test_fallback_mentions_and_edge_cases():
    rows = [
        make_row("fb_good", ats_published_at="2026-12-01"),
        make_row("fb_bad", ats_published_at="2026-12-17"),
        make_row("insuff", ats_published_at=None, first_seen_exact=False),
        make_row("non_en", ats_published_at="2026-12-17"),
        make_row("alt_group", ats_published_at="2026-12-10"),
        make_row("pending_tag", tag_status="pending", tags={"degree": {"v": ["phd"], "src": "rules", "ev": "PhD"}}),
    ]
    texts = {
        # No qualification headings/cues -> total_core == 0, ranked via fallback mentions (not date alone!)
        "fb_good": "About Us\nWe build web tools using Python, React, and JavaScript.\n",
        "fb_bad": "About Us\nWe build robotics hardware using C++, Rust, CUDA, and ROS 2.\n",
        "insuff": "",
        "non_en": "Requisitos: experiencia en el desarrollo de software con Python y SQL para nuestra empresa.",
        "alt_group": "Minimum Qualifications\nExperience with Python or Java.\n",
        "pending_tag": "Minimum Qualifications\nPython experience.\n",
    }
    snap = MiniSnapshot(rows, texts)
    stories = [make_story("python", "react", "javascript")]
    res = match(snap, {"target_family": "swe"}, stories)
    by_id = {r["posting_id"]: r for r in res["queue"]}
    ids = [r["posting_id"] for r in res["queue"]]

    # Alternative "X or Y" group is covered by Python alone -> 1/1
    assert by_id["alt_group"]["covered_core"] == 1 and by_id["alt_group"]["total_core"] == 1
    # Fallback positive (older date) beats insufficient text and fallback negative (newer date)
    assert by_id["fb_good"]["score_basis"] == "fallback_mentions"
    assert by_id["fb_good"]["fallback_matched"] == ["javascript", "python", "react"]
    assert by_id["fb_bad"]["score_basis"] == "fallback_mentions"
    assert by_id["insuff"]["score_basis"] == "insufficient_text"
    assert by_id["insuff"]["effective_date"] is None
    assert ids.index("fb_good") < ids.index("insuff") < ids.index("fb_bad")

    # Deterministic ties regardless of feed order
    rev = match(MiniSnapshot(rows[::-1], texts), {"target_family": "swe"}, stories)
    assert [r["posting_id"] for r in rev["queue"]] == ids

    # Posting language alone is not an eligibility requirement.
    res_en = match(snap, {"target_family": "swe", "eligibility": {"languages": ["english"], "degree": "bachelors"}}, stories)
    by_id_en = {r["posting_id"]: r for r in res_en["queue"]}
    assert by_id_en["non_en"]["eligibility_status"] == "passes_selected_checks"
    # Available descriptions take precedence over pending tags.
    assert by_id_en["pending_tag"]["eligibility_status"] == "passes_selected_checks"


def test_stale_snapshot_still_matches_and_flags_stale(tmp_path):
    fixture = PublicFixture()
    old_time = (datetime.now(timezone.utc) - timedelta(hours=48)).isoformat()
    fixture.feed["meta"]["generated_at"] = old_time
    snap = sync(tmp_path, transport=fixture.transport)
    assert snap.stale is True
    store = Store(tmp_path)
    store.update("profile", {"target_family": "swe"})
    data, text = match_result(ToolContext(tmp_path, snap), detail=True)
    assert len(data["queue"]) == 1
    assert data["queue"][0]["score_basis"] == "core_shrinkage"


def test_cli_intake_and_mcp_profile_write_new_fields(tmp_path, capsys):
    assert cli_main([
        "--root", str(tmp_path), "intake",
        "--family", "data",
        "--citizenship", "us_permanent_resident",
        "--major", "Data Science",
        "--graduation", "2028-05",
        "--country", "US",
        "--state", "PA",
        "--city", "Philadelphia",
        "--relocate", "us",
        "--language", "english",
        "--language", "spanish",
        "--gpa", "3.75",
    ]) == 0
    out = json.loads(capsys.readouterr().out)
    elig = out["profile"]["eligibility"]
    assert elig["citizenship"] == "us_permanent_resident"
    assert elig["major"] == "Data Science"
    assert elig["graduation"] == "2028-05"
    assert elig["location"] == {"country": "US", "state": "PA", "city": "Philadelphia"}
    assert elig["relocate"] == "us"
    assert elig["languages"] == ["english", "spanish"]
    assert elig["gpa"] == 3.75

    # Invalid graduation or relocate rejected
    with pytest.raises(ValueError, match="INVALID_INPUT"):
        validate_eligibility({"graduation": "2028-13"})
    with pytest.raises(ValueError, match="INVALID_INPUT"):
        validate_eligibility({"relocate": "global"})
    with pytest.raises(ValueError, match="INVALID_INPUT"):
        validate_eligibility({"location": {"planet": "Earth"}})

    # MCP profile_result round-trip with new fields + tools/list budget check
    data, _ = profile_result(
        ToolContext(tmp_path, None),
        eligibility={"gpa": 3.8, "relocate": "state"},
    )
    assert data["profile"]["eligibility"]["gpa"] == 3.8
    assert data["profile"]["eligibility"]["relocate"] == "state"
    listed = {"tools": [t.definition().model_dump(by_alias=True, exclude_none=True) for t in PUBLIC_TOOLS + PRIVATE_TOOLS]}
    assert len(json.dumps(listed, ensure_ascii=False, separators=(",", ":")).encode()) < 8192


def scoped_checks(text, profile, *, title="Internship", location="", us_flag=""):
    row = {"title": title, "location": location, "us_flag": us_flag}
    return evaluate_restrictions(row, extract_restrictions(row, text), profile)


@pytest.mark.parametrize("text", [
    "Applicants must be enrolled in a doctoral program.",
    "Graduate students only.",
    "School Year: Postgraduate Students",
    "Education level: final year of a master's program",
    "Students in the last year of a Master of Science are eligible.",
])
def test_degree_level_detects_enrollment_and_eligibility_fields(text):
    checks = scoped_checks(text, {"degree": "bachelors"})
    assert any(check["gate"] == "degree" and check["outcome"] == "conflict"
               and check["quote"] in text for check in checks)


@pytest.mark.parametrize(("text", "expected"), [
    ("Preferred Qualifications\nGraduate-level degree program enrollment.", None),
    ("Doctoral program enrollment is not required.", None),
    ("A master's degree is not required to apply.", None),
    ("A doctoral degree (preferred).", None),
    ("Master's students are also encouraged to apply.", None),
    ("Must be enrolled in a health science program or pursue a master's degree.", "unknown"),
    ("Must be pursuing a doctorate or a bachelor's degree.", "passes"),
    ("Currently pursuing or recently completing a master's degree in Physics.", "conflict"),
    ("Currently pursuing a PhD in Physics or a related field and returning to the program after the placement.",
     "conflict"),
    ("A doctorate or equivalent professional experience is required.", "unknown"),
    ("For candidates graduating before May 2027, enrollment in a doctoral program is required.", "unknown"),
])
def test_degree_level_is_scoped_to_affirmative_qualification(text, expected):
    checks = scoped_checks(text, {"degree": "bachelors", "graduation": "2027-01"})
    assert next((c["outcome"] for c in checks if c["gate"] == "degree"), None) == expected


@pytest.mark.parametrize(("text", "major", "expected"), [
    ("Must pursue a bachelor's degree in a STEM discipline.", "Finance", "conflict"),
    ("A degree in a technology, engineering or math field is required.", "Finance", "conflict"),
    ("Required: a degree in business, accounting or marketing.", "Finance", "passes"),
    ("A degree in any business discipline is required.", "Physics", "conflict"),
    ("Candidates need a degree in a quantitative discipline.", "Mathematics", "passes"),
    ("Applicants must be earning a degree in a quantitative field.", "Medieval Studies", "unknown"),
    ("Bachelor's degree in Computer Science only.", "Statistics", "conflict"),
    ("Requirements\nPursuing a degree in physics or engineering. Other majors will be considered.", "Finance", "unknown"),
    ("Preferred Qualifications\nMust be studying for a degree in a technical discipline.", "Finance", None),
    ("A degree in Finance is not necessary.", "Mathematics", None),
])
def test_field_category_and_open_major_routes(text, major, expected):
    checks = scoped_checks(text, {"degree": "bachelors", "major": major})
    assert next((c["outcome"] for c in checks if c["gate"] == "major"), None) == expected


@pytest.mark.parametrize("text", [
    "Candidates are required to already live in California.",
    "An applicant must be a permanent resident of California.",
    "Prospective interns must already be based within commuting distance of Fresno, CA.",
    "You must live within driving distance of Fresno, CA.",
])
def test_existing_residence_cannot_be_satisfied_by_relocating(text):
    profile = {"location": {"country": "US", "state": "VA", "city": "Richmond"}, "relocate": "us"}
    checks = scoped_checks(text, profile)
    assert any(c["gate"] == "location" and c["outcome"] == "conflict" and c["quote"] == text for c in checks)


@pytest.mark.parametrize("text", [
    "Local residency is preferred. You need not live in California.",
    "You may be required to reside in Boise, ID for a future assignment.",
    "Our offices are currently located in Fresno, CA.",
    "Candidates have the option of working from home. You are not required to work onsite in Boston, MA.",
])
def test_preferred_conditional_or_waived_residence_does_not_exclude(text):
    profile = {"location": {"country": "US", "state": "VA"}, "relocate": "none"}
    assert all(c["outcome"] != "conflict" for c in scoped_checks(text, profile))


@pytest.mark.parametrize(("title", "text", "expected_gate", "expected_outcome"), [
    ("Backend internship – Rising Senior", "Develop our APIs.", "year_in_school", "unknown"),
    ("Product intern", "School Year: Rising sophomores and juniors", "year_in_school", "unknown"),
    ("Security Intern", "This program is designed for students entering their final year of university.",
     "year_in_school", "unknown"),
    ("Research Internship (PhD)", "This position supports the lab.", "degree", "conflict"),
    ("Doctoral Student Intern", "Collaborate on an applied research project.", "degree", "conflict"),
    ("Engineering internship", "Nice to have\nRising juniors and seniors.", "year_in_school", None),
])
def test_standing_in_titles_and_descriptions(title, text, expected_gate, expected_outcome):
    checks = scoped_checks(text, {"degree": "bachelors", "graduation": "2028-05"}, title=title)
    assert next((c["outcome"] for c in checks if c["gate"] == expected_gate), None) == expected_outcome


@pytest.mark.parametrize(("text", "expected"), [
    ("You must have three years of full-time software development experience.", "unknown"),
    ("Requirements\nAt least two years of professional work experience in systems engineering.", "unknown"),
    ("Minimum qualifications\nA bachelor's degree with two years of industry experience; or\n"
     "A master's degree with 0 years of work experience.", "unknown"),
    ("Preferred Qualifications\nTwo years of full-time industry experience.", None),
    ("Two years of full-time employment experience is not necessary.", None),
])
def test_prior_experience_must_be_verified(text, expected):
    checks = scoped_checks(text, {"degree": "bachelors"})
    assert next((c["outcome"] for c in checks if c["gate"] == "experience"), None) == expected


def test_degree_route_with_no_work_experience_satisfies_experience_check():
    checks = scoped_checks(
        "Minimum qualifications\nA bachelor's degree with two years of industry experience; or\n"
        "A master's degree with 0 years of work experience.", {"degree": "masters"},
    )
    assert any(c["gate"] == "experience" and c["outcome"] == "passes" for c in checks)


@pytest.mark.parametrize(("location", "expected"), [
    ("Dublin, OH / Hybrid", "passes"),
    ("Paris, TX / Onsite", "passes"),
    ("Eindhoven", "conflict"),
    ("Linz", "conflict"),
    ("Porto; pt", "conflict"),
    ("Valencia, ES", "conflict"),
    ("Ontario, California", "passes"),
])
def test_worksite_country_resolves_city_and_region_qualifiers(location, expected):
    applicant = {"location": {"country": "US", "state": "WA"}, "relocate": "us"}
    checks = scoped_checks("Interns will join an engineering team.", applicant, location=location)
    assert next(c["outcome"] for c in checks if c["gate"] == "location") == expected


@pytest.mark.parametrize(("text", "gate", "profile", "expected"), [
    ("Visa sponsorship is available with or without a prior visa.", "needs_sponsorship", {"needs_sponsorship": True}, "passes"),
    ("We cannot sponsor F-1 work visas. J-1 applicants may get sponsorship.", "needs_sponsorship", {"needs_sponsorship": True}, "unknown"),
    ("Sponsorship is not provided for this specific role.", "needs_sponsorship", {"needs_sponsorship": True}, "unknown"),
    ("Sponsorship is not provided to applicants.", "needs_sponsorship", {"needs_sponsorship": True}, "conflict"),
    ("Candidates must not graduate in May 2028.", "grad_window", {"graduation": "2028-06"}, "passes"),
    ("Candidates must not graduate in May 2028.", "grad_window", {"graduation": "2028-05"}, "conflict"),
    ("Applicants must graduate in April 2027 or October 2028.", "grad_window", {"graduation": "2028-05"}, "conflict"),
    ("Applicants must be fluent in Spanish or Italian.", "language", {"languages": ["italian"]}, "passes"),
    ("Fluency in Spanish and English or German and Italian is required.", "language",
     {"languages": ["english", "spanish"]}, "passes"),
    ("Fluency in English and either German or Italian is required.", "language",
     {"languages": ["english", "italian"]}, "passes"),
    ("Fluency in English (Dutch is a plus) is mandatory.", "language", {"languages": ["english"]}, "passes"),
    ("Applicants must graduate in May or December 2028.", "grad_window", {"graduation": "2028-05"}, "passes"),
    ("Applicants must graduate in winter 2027 or spring 2028.", "grad_window", {"graduation": "2027-12"}, "passes"),
    ("Conversational Spanish is not needed.", "language", {"languages": ["english"]}, None),
    ("Vous devez parler anglais. La maîtrise du français n'est pas requise.", "language", {"languages": ["english"]}, "passes"),
    ("You must be a US citizen; a green card is not sufficient.", "citizenship", {"citizenship": "us_permanent_resident"}, "conflict"),
    ("You must be a US citizen or a green card holder.", "citizenship", {"citizenship": "us_permanent_resident"}, "passes"),
    ("Some positions require US citizenship.", "citizenship", {"citizenship": "non_us_citizen"}, "unknown"),
    ("This employer may require US citizenship for a contract.", "citizenship", {"citizenship": "us_citizen"}, "unknown"),
    ("You must have active Secret clearance.", "clearance", {"citizenship": "us_citizen"}, "unknown"),
    ("You must have active Secret clearance.", "clearance", {"clearance": "secret"}, "passes"),
    ("Applicants must have active TS/SCI clearance.", "clearance", {"clearance": "top_secret"}, "unknown"),
])
def test_conflicts_require_an_applicable_affirmative_requirement(text, gate, profile, expected):
    checks = scoped_checks(text, profile)
    assert next((c["outcome"] for c in checks if c["gate"] == gate), None) == expected


def test_onsite_restriction_applies_to_an_applicant_abroad():
    checks = scoped_checks(
        "You must work onsite in Phoenix, AZ.",
        {"location": {"country": "Canada", "city": "Toronto"}, "relocate": "none"},
    )
    assert any(c["gate"] == "location" and c["outcome"] == "conflict" for c in checks)


def test_company_hybrid_policy_does_not_waive_posting_worksite():
    checks = scoped_checks(
        "We offer a flexible hybrid work model, with some opportunities to work from home.",
        {"location": {"country": "US"}, "relocate": "us"}, location="Berlin, Germany",
    )
    assert any(c["gate"] == "location" and c["outcome"] == "conflict" for c in checks)



def test_onsite_prose_uses_location_field_without_reading_words_as_country_codes():
    applicant = {"location": {"country": "US", "state": "WA"}, "relocate": "us"}
    checks = scoped_checks(
        "Location: Daily onsite at our San Jose headquarters in alignment with our policy.",
        applicant, location="San Jose, CA", us_flag="US",
    )
    assert any(c["gate"] == "location" and c["outcome"] == "passes" for c in checks)
    assert all(c["outcome"] != "conflict" for c in checks)


@pytest.mark.parametrize(("text", "expected"), [
    ("A PhD program is the standard route (strong bachelor's candidates with lab work may be considered).", "unknown"),
    ("A master's degree is required. Undergraduates who can show independent research can also be considered.", "unknown"),
    ("Currently pursuing a PhD. Bachelor's students are also eligible.", "passes"),
    ("Currently pursuing a PhD. If the grant is approved, bachelor's students may also apply.", "unknown"),
    ("Current enrollment in a master's program or completion of the third year of college is required.", "unknown"),
    ("Qualifications\nFourth year of college completed or first year of graduate school completed.", "unknown"),
    ("Applicants must currently be enrolled in a master's or PhD program. Undergraduates are not eligible.", "conflict"),
    ("Applicants need the first year of a master's degree or two years of doctoral study.", "conflict"),
])
def test_degree_routes_preserve_conditional_and_untyped_branches(text, expected):
    checks = scoped_checks(text, {"degree": "bachelors"})
    degree = next(c for c in checks if c["gate"] == "degree")
    assert degree["outcome"] == expected
    assert degree["quote"] in text


@pytest.mark.parametrize("heading", [
    "What are the requirements you must meet?",
    "Which qualifications must you meet?",
])
def test_required_eligibility_heading_resets_preferred_scope(heading):
    text = f"Preferred: SQL experience is a plus.\n\n{heading}\n\nGraduation date from March 2028 to July 2029."
    checks = scoped_checks(text, {"graduation": "2027-11"})
    assert any(c["gate"] == "grad_window" and c["outcome"] == "conflict" for c in checks)


@pytest.mark.parametrize(("text", "expected"), [
    ("Visa sponsorship: unavailable.", "conflict"),
    ("Employment Sponsorship: No", "conflict"),
    ("Sponsorship: Not Available", "conflict"),
    ("Sponsorship: Not available for H-1B applicants", "unknown"),
    ("Sponsorship: unavailable for this specific position.", "unknown"),
])
def test_structured_sponsorship_field_respects_denial_scope(text, expected):
    checks = scoped_checks(text, {"needs_sponsorship": True})
    assert next(c["outcome"] for c in checks if c["gate"] == "needs_sponsorship") == expected


@pytest.mark.parametrize(("state", "outcome"), [
    (None, "unknown"),
    ("OR", "passes"),
    ("NM", "conflict"),
])
def test_eligibility_requires_verified_current_state_for_residency(state, outcome):
    profile = {"location": {"country": "US", "state": state}, "relocate": "us"}
    checks = scoped_checks("Applicants must already reside in Oregon.", profile)
    assert next(c["outcome"] for c in checks if c["gate"] == "location") == outcome


@pytest.mark.parametrize("location", ["Shanghai, China", "Office - London", "Krakow, Poland"])
def test_foreign_location_field_without_description_still_conflicts(location):
    profile = {"location": {"country": "US", "state": "IL"}, "relocate": "us"}
    checks = scoped_checks("", profile, location=location)
    assert any(c["gate"] == "location" and c["outcome"] == "conflict" for c in checks)


@pytest.mark.parametrize("text", [
    "This position is ineligible for visa sponsorship.",
    "You must be authorized to work in the United States and not require sponsorship now or in the future.",
    "Candidates must be eligible to work in the US or not need employer sponsorship at any time.",
])
def test_plain_sponsorship_denials_conflict_for_students_who_need_it(text):
    checks = scoped_checks(text, {"needs_sponsorship": True})
    assert next(c["outcome"] for c in checks if c["gate"] == "needs_sponsorship") == "conflict"


@pytest.mark.parametrize("heading", ["What You Could Be Working On", "Targeted Field of Study", "Who We Are Looking For:"])
def test_neutral_heading_ends_a_preferred_section(heading):
    text = ("Nice To Have\n\nExperience with LLM evaluation.\n\n" + heading +
            "\n\nCurrently pursuing a Master's degree or PhD in Computer Science.")
    checks = scoped_checks(text, {"degree": "bachelors"})
    assert any(c["gate"] == "degree" and c["outcome"] == "conflict" for c in checks)


def test_restriction_line_in_preferred_section_is_not_a_heading():
    text = "Nice To Have\n\nGraduate Students Only\n\nGPA of 3.8 or higher."
    checks = scoped_checks(text, {"degree": "bachelors", "gpa": 3.5})
    assert not any(c["outcome"] == "conflict" for c in checks)


@pytest.mark.parametrize(("location", "country", "state"), [
    ("WI-Milwaukee", "US", "WI"), ("TX-Austin", "US", "TX"), ("CA-San Jose", "US", "CA"),
    ("CA-Toronto", "CA", None), ("Buenos Aires (Butty)", "AR", None), ("Hyderabad", "IN", None),
])
def test_field_location_reads_state_prefixes_and_world_cities(location, country, state):
    profile = {"location": {"country": "US", "state": "TX"}, "relocate": "state"}
    checks = scoped_checks("", profile, location=location)
    expected = "passes" if state == "TX" else "conflict"
    assert any(c["gate"] == "location" and c["outcome"] == expected for c in checks)


@pytest.mark.parametrize(("text", "expected"), [
    ("Unable to provide sponsorship for this position (CPT, H1B, OPT, etc.).", "conflict"),
    ("This position is not eligible for student visa sponsorship, including F-1 OPT or CPT.", "conflict"),
    ("The company cannot sponsor new H-1B visa applications, but will sponsor J-1 interns.", "unknown"),
])
def test_denials_listing_several_visa_classes_are_blanket(text, expected):
    checks = scoped_checks(text, {"needs_sponsorship": True})
    assert expected in {c["outcome"] for c in checks if c["gate"] == "needs_sponsorship"}
    if expected == "unknown":
        assert "conflict" not in {c["outcome"] for c in checks if c["gate"] == "needs_sponsorship"}


@pytest.mark.parametrize(("text", "graduation", "expected"), [
    ("Must be currently enrolled in and returning to an accredited degree program in the Fall.", "2027-05", "conflict"),
    ("Must be currently enrolled in and returning to an accredited degree program in the Fall.", "2028-05", "passes"),
    ("You must be returning to school in the fall of 2027.", "2027-12", "passes"),
    ("You must be returning to school in the fall of 2027.", "2027-06", "conflict"),
])
def test_fall_return_requirement_uses_posting_year(text, graduation, expected):
    row = {"title": "Engineering Intern", "location": "", "us_flag": "", "ats_published_at": "2026-12-10"}
    checks = evaluate_restrictions(row, extract_restrictions(row, text), {"graduation": graduation})
    assert next(c["outcome"] for c in checks if c["gate"] == "enrollment") == expected


@pytest.mark.parametrize("text", [
    "Are enrolled in or have recently completed a four-year Computer Science degree program",
    "Currently enrolled in an accredited Computer Science degree program.",
])
def test_major_named_before_degree_is_a_requirement(text):
    checks = scoped_checks(text, {"major": "Economics", "degree": "bachelors"})
    assert any(c["gate"] == "major" and c["outcome"] == "conflict" for c in checks)


@pytest.mark.parametrize("text", [
    "Must be currently enrolled in a bachelor's program or higher.",
    "Pursuing a Bachelor's degree or above.",
])
def test_degree_or_higher_accepts_advanced_students(text):
    checks = scoped_checks(text, {"degree": "masters"})
    assert next(c["outcome"] for c in checks if c["gate"] == "degree") == "passes"
