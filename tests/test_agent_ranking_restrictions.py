"""Tests for shared canonical vocabulary, eligibility restrictions, and shrinkage/fallback ranking."""

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import pytest

from internharness.agent.cli import main as cli_main
from internharness.agent.demand import ALL_SKILLS, VOCABULARIES, build_index, evidenced_skills
from internharness.agent.eligibility import validate_eligibility
from internharness.agent.matching import match
from internharness.agent.restrictions import extract_restrictions
from internharness.agent.server import PRIVATE_TOOLS, PUBLIC_TOOLS, ToolContext, match_result, profile_result
from internharness.agent.snapshot import Snapshot, sync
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
    return {
        "status": status, "level": level, "skill_ids": list(skills),
        "claims": [{"claim_id": "c1", "text": "Applicant-confirmed claim."}],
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
    res = match(snap, {"target_family": "swe", "eligibility": {"major": "Data Science"}}, [])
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
    assert by_id["non_us"]["eligibility_status"] == "excluded"
    assert by_id["belarus"]["eligibility_status"] == "excluded"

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
    assert by_id["clearance"]["eligibility_status"] == "excluded"  # PR cannot hold US clearance
    assert by_id["us_pr_ok"]["eligibility_status"] == "passes_selected_checks"  # PR accepted!
    assert by_id["us_cit_only"]["eligibility_status"] == "excluded"  # US citizen only
    assert by_id["grad_win"]["eligibility_status"] == "excluded"  # 2027-05 < 2027-12
    assert by_id["return_school"]["eligibility_status"] == "excluded"  # 2027-05 <= Summer 2027 end (2027-08)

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

    # Non-English posting causes language conflict when student only speaks English
    res_en = match(snap, {"target_family": "swe", "eligibility": {"languages": ["english"], "degree": "bachelors"}}, stories)
    by_id_en = {r["posting_id"]: r for r in res_en["queue"]}
    assert by_id_en["non_en"]["eligibility_status"] == "excluded"
    # Pending tag never excludes on feed tag alone
    assert by_id_en["pending_tag"]["eligibility_status"] == "check_eligibility"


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
