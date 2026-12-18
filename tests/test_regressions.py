"""Regression tests for closure, tagging, polling and workflow edge cases."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from internharness.enrich import enrich_state, parse_detail_response
from internharness.feed import validate_feed
from internharness.history import build_seed_history, map_url_to_posting_id
from internharness.poll import detect_workday_intern_facets, poll_boards, retry_delay
from internharness.registry import Board
from internharness.state import apply_poll, close_stale_postings, empty_state
from internharness.tags import tag_posting


def test_finding_01_smartrecruiters_uuid_url_is_not_truncated_and_closed_by_enrich():
    """Finding 1 (BLOCKER): SmartRecruiters UUID jobAdUrl truncates to 8 hex chars -> 404 -> closes live posting."""
    board_key = "smartrecruiters:solidigm"
    uuid = "4a9d87fd-e7af-42bc-9a12-6d085428b40d"
    posting = {
        "id": f"{board_key}:{uuid}",
        "company": "Solidigm",
        "title": "AI Software Engineering Intern",
        "location": "Rancho Cordova, CA",
        "url": f"https://jobs.smartrecruiters.com/ni/Solidigm/{uuid}-ai-software-engineering-intern",
        "ats": "smartrecruiters",
        "ats_published_at": "2026-12-16T08:00:00Z",
        "ats_updated_at": None,
        "term_guess": None,
        "role_family": "AI/ML",
        "us_flag": "US",
    }
    state = apply_poll(
        empty_state(),
        [{"board": board_key, "ats": "smartrecruiters", "ok": True, "complete": True, "postings": [posting], "requests": 1}],
        observed_at="2026-12-16T10:00:00Z",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        # Real SmartRecruiters Posting API serves the full UUID, returning 404 for truncated '4a9d87fd'.
        if request.url.path == f"/v1/companies/Solidigm/postings/{uuid}":
            return httpx.Response(200, json={
                "active": True,
                "jobAd": {"sections": {"jobDescription": {"title": "Role", "text": "<p>Summer 2027 intern.</p>"}}},
            })
        return httpx.Response(404)

    new_state, _, _ = asyncio.run(
        enrich_state(state, {}, observed_at="2026-12-16T10:01:00Z", transport=httpx.MockTransport(handler))
    )
    # A posting just observed open on a complete board must stay open and enrich its description.
    assert new_state["postings"][posting["id"]]["closed_at"] is None


@pytest.mark.parametrize(
    "description",
    [
        "This role does not require U.S. citizenship.",
        "You do not need to be a U.S. citizen to apply.",
        "This internship is not restricted to U.S. citizens.",
        "You do not need to obtain a security clearance for this role.",
        "Must be a U.S. citizen or U.S. permanent resident.",
        "Open only to U.S. citizens and lawful permanent residents.",
        "This position requires U.S. citizenship or permanent residency.",
        "Must be a U.S. citizen or authorized to work in the United States.",
        "Students on F-1 visas must obtain clearance from their international student office.",
        "Some roles at our U.S. Headquarters require U.S. citizenship.",
        "## Preferred Qualifications\nActive US security clearance.",
    ],
)
def test_finding_02_false_restrictive_citizenship_required_tags(description):
    """Finding 2 (BLOCKER): Negated, LPR/work-authorized, F-1 CPT, U.S.-split, and Markdown-preferred sentences must NOT tag citizenship=required."""
    tags = tag_posting("Software Engineering Intern", description)
    assert tags.get("citizenship", {}).get("v") != "required", (
        f"Falsely tagged citizenship=required on: {description!r} -> {tags.get('citizenship')}"
    )


@pytest.mark.parametrize(
    "description",
    [
        "We do not sponsor relocation or housing for summer interns.",
        "You don't need an internal sponsor or referral to apply.",
        "Candidates with or without visa sponsorship are encouraged to apply.",
        "Applicants who require or do not require visa sponsorship will be considered.",
        "U.S. citizens do not require sponsorship, and visa sponsorship is available for international students.",
        "Certain positions are not eligible for visa sponsorship.",
        "We welcome F-1 CPT/OPT students, though we cannot sponsor J-1 visas.",
    ],
)
def test_finding_03_false_restrictive_no_sponsorship_tags(description):
    """Finding 3 (BLOCKER): Non-visa 'sponsor', inclusive 'with or without', mixed neg+pos, and hedged boilerplate must NOT tag sponsorship=not_offered."""
    tags = tag_posting("Software Engineering Intern", description)
    assert tags.get("sponsorship", {}).get("v") != "not_offered", (
        f"Falsely tagged sponsorship=not_offered on: {description!r} -> {tags.get('sponsorship')}"
    )


def test_finding_04_workday_campus_or_recruiting_job_family_facet_does_not_drop_swe_interns():
    """Finding 4 (BLOCKER): Non-workerSubType facet matching 'Campus' or 'University Recruiting' drops all engineering internships."""
    board = Board("AcmeHealth", "workday", "acmehealth", "wd5", "External")
    facets = [
        {
            "facetParameter": "jobFamily",
            "values": [
                {"descriptor": "Software Engineering", "id": "swe-fam", "count": 80},
                {"descriptor": "Campus Security", "id": "campus-sec", "count": 1},
            ],
        }
    ]
    swe_rows = [
        {"title": f"Software Engineering Intern {i}", "externalPath": f"/job/Boston/SWE-Intern_JR{i}"}
        for i in range(20)
    ]
    campus_only = [{"title": "Internal Campus Security Officer", "externalPath": "/job/Boston/Campus-Officer_JR999"}]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/siteMap.xml"):
            return httpx.Response(404)
        q = json.loads(request.content)
        if q["searchText"] == "co-op":
            return httpx.Response(200, json={"total": 0, "jobPostings": []})
        if (q.get("appliedFacets") or {}).get("jobFamily") == ["campus-sec"]:
            return httpx.Response(200, json={"total": 1, "jobPostings": campus_only})
        return httpx.Response(200, json={"total": 120 if q["offset"] == 0 else 0, "jobPostings": swe_rows, "facets": facets})

    results = asyncio.run(poll_boards([board], transport=httpx.MockTransport(handler)))
    assert results[0]["ok"] is True
    assert len(results[0]["postings"]) > 0, "Facet narrowing on 'Campus Security' discarded all 80 SWE internships!"


def test_finding_05_workday_http_200_transient_error_payload_does_not_close_posting():
    """Finding 5 (HIGH): Workday HTTP 200 transient errorCode / maintenance JSON must classify as 'error', not 'gone'."""
    outcome_err_code, _ = parse_detail_response(
        "workday", 200, {"errorCode": "S22", "message": "Service temporarily unavailable, please try again."}
    )
    outcome_empty, _ = parse_detail_response("workday", 200, {"status": "maintenance"})
    assert outcome_err_code == "error"
    assert outcome_empty == "error"


def test_workday_stale_rule_uses_listing_time_after_successful_detail():
    wd_board = "workday:nvidia/wd5/nvidiaexternalcareersite"
    p1 = {
        "id": f"{wd_board}:JR1",
        "company": "NVIDIA",
        "title": "Software Intern",
        "location": "Santa Clara, CA",
        "url": "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite/job/Santa-Clara/Software-Intern_JR1",
        "ats": "workday",
        "ats_published_at": "2026-12-01",
        "ats_updated_at": None,
        "term_guess": None,
        "role_family": "CS",
        "us_flag": "US",
    }
    p2 = p1 | {"id": f"{wd_board}:JR2", "url": p1["url"].replace("JR1", "JR2")}

    # Day 1: JR1 seen on incomplete board.
    state = apply_poll(
        empty_state(),
        [{"board": wd_board, "ats": "workday", "ok": True, "complete": False, "postings": [p1], "requests": 2}],
        observed_at="2026-12-01T10:00:00Z",
    )
    # Day 22, twenty minutes before the stale cutoff. The poll only returns JR2.
    state = apply_poll(
        state,
        [{"board": wd_board, "ats": "workday", "ok": True, "complete": False, "postings": [p2], "requests": 2}],
        observed_at="2026-12-22T09:40:00Z",
    )
    state, cache, _ = asyncio.run(
        enrich_state(
            state,
            {},
            observed_at="2026-12-22T09:50:00Z",
            transport=httpx.MockTransport(
                lambda _: httpx.Response(
                    200, json={"jobPostingInfo": {"jobDescription": "<p>Still open!</p>", "canApply": True}}
                )
            ),
        )
    )
    assert cache[p1["id"]]["text"] == "Still open!"
    assert state["postings"][p1["id"]]["last_seen_at"] == "2026-12-01T10:00:00Z"
    assert state["postings"][p1["id"]]["closed_at"] is None

    # The description fetch leaves the listing-based stale cutoff in place.
    closed = close_stale_postings(state, observed_at="2026-12-22T10:00:00Z")
    assert closed == [p1["id"]]
    assert state["postings"][p1["id"]]["closed_at"] == "2026-12-22T10:00:00Z"


def test_finding_07_poll_retries_transient_httpx_read_timeout():
    """Finding 7 (HIGH): Transient httpx.ReadTimeout fails board immediately without using RETRIES=2."""
    board = Board("Acme", "greenhouse", "acme")
    calls = 0

    def handler(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ReadTimeout("transient read timeout")
        return httpx.Response(200, json={"jobs": []})

    result, = asyncio.run(poll_boards([board], transport=httpx.MockTransport(handler)))
    assert calls == 2
    assert result["ok"] is True


def test_finding_08_missing_state_on_single_poll_does_not_reset_saved_deep_cursors():
    """Finding 8 (HIGH): Polling Workday without state (e.g. poll.yml git ls-remote failure) resets deep_cursors=300 back to 100."""
    board = Board("NVIDIA", "workday", "nvidia", "wd5", "NVIDIAExternalCareerSite")
    state = {
        "boards": {
            board.key: {
                "ats": "workday",
                "last_success_at": "2026-12-16T10:00:00Z",
                "last_result_ids": [],
                "complete": False,
                "deep_cursors": {"intern": 300},
            }
        },
        "postings": {},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/siteMap.xml"):
            return httpx.Response(404)
        q = json.loads(request.content)
        if q["searchText"] == "co-op":
            return httpx.Response(200, json={"total": 0, "jobPostings": []})
        rows = [
            {"title": f"Software Intern {q['offset'] + i}", "externalPath": f"/job/SC/Intern_JR{q['offset'] + i}"}
            for i in range(20)
        ]
        return httpx.Response(200, json={"total": 600 if q["offset"] == 0 else 0, "jobPostings": rows})

    # Simulate one poll run where state.json was not loaded (deep_cursors=None).
    results = asyncio.run(poll_boards([board], transport=httpx.MockTransport(handler)))
    merged = apply_poll(state, results, observed_at="2026-12-16T10:10:00Z")
    assert merged["boards"][board.key]["deep_cursors"]["intern"] == 300


def test_finding_09_bundled_site_feed_v1_json_passes_validate_feed():
    """Finding 9 (HIGH): Bundled site/feed/v1.json is missing first_seen_exact and fails validate_feed()."""
    feed_path = Path(__file__).resolve().parents[1] / "site" / "feed" / "v1.json"
    data = json.loads(feed_path.read_text(encoding="utf-8"))
    assert validate_feed(data) is True


def test_finding_10_preferred_graduate_degree_does_not_exclude_bachelors_students():
    """Finding 10 (HIGH): Preferred MS/PhD qualification must not emit restrictive degree=['masters', 'phd']."""
    text = (
        "Qualifications:\n"
        "Currently enrolled at an accredited university in Computer Science.\n\n"
        "Preferred Qualifications:\n"
        "Pursuing a Master's or PhD degree.\n"
    )
    tags = tag_posting("Software Engineering Intern", text)
    assert "degree" not in tags, f"Preferred qualification emitted restrictive degree tag: {tags.get('degree')}"


def test_finding_11_reopened_workday_posting_keeps_fresh_ats_published_at():
    """Finding 11 (MEDIUM): Reopened Workday posting's fresh ats_published_at is overwritten by stale detail_published_at."""
    wd_board = "workday:nvidia/wd5/nvidiaexternalcareersite"
    old_row = {
        "id": f"{wd_board}:JR100",
        "company": "NVIDIA",
        "title": "GPU Intern",
        "location": "Santa Clara, CA",
        "url": "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite/job/Santa-Clara/GPU-Intern_JR100",
        "ats": "workday",
        "ats_published_at": None,
        "ats_updated_at": None,
        "term_guess": None,
        "role_family": "CS",
        "us_flag": "US",
    }
    state = apply_poll(
        empty_state(),
        [{"board": wd_board, "ats": "workday", "ok": True, "complete": True, "postings": [old_row], "requests": 2}],
        observed_at="2026-09-01T10:00:00Z",
    )
    state, cache, _ = asyncio.run(
        enrich_state(
            state,
            {},
            observed_at="2026-09-01T10:05:00Z",
            transport=httpx.MockTransport(
                lambda _: httpx.Response(
                    200,
                    json={"jobPostingInfo": {"jobDescription": "<p>Fall 2026.</p>", "startDate": "2026-09-01"}},
                )
            ),
        )
    )
    # Close after 2 misses in October.
    state = apply_poll(
        state,
        [{"board": wd_board, "ats": "workday", "ok": True, "complete": True, "postings": [], "requests": 2}],
        observed_at="2026-10-01T10:00:00Z",
    )
    state = apply_poll(
        state,
        [{"board": wd_board, "ats": "workday", "ok": True, "complete": True, "postings": [], "requests": 2}],
        observed_at="2026-10-01T10:10:00Z",
    )
    assert state["postings"][old_row["id"]]["closed_at"] == "2026-10-01T10:10:00Z"

    # Reopen in December with fresh "Posted Today" -> ats_published_at = "2026-12-16".
    reopened_row = old_row | {"ats_published_at": "2026-12-16"}
    state = apply_poll(
        state,
        [{"board": wd_board, "ats": "workday", "ok": True, "complete": True, "postings": [reopened_row], "requests": 2}],
        observed_at="2026-12-16T10:00:00Z",
    )
    assert state["postings"][old_row["id"]]["posting"]["ats_published_at"] == "2026-12-16"


def test_finding_12a_seed_history_does_not_leak_unlisted_non_registry_embed_tokens(tmp_path):
    """Finding 12a (MEDIUM): build_seed_history emits reversible IDs for non-registry companies & secret unlisted tokens."""
    csv_path = tmp_path / "history.csv"
    secret_token = "sec_9f8e7d6c5b4a3210secretpreview"
    csv_path.write_text(
        "url,first_seen_at,date_posted\n"
        f"https://job-boards.greenhouse.io/embed/job_app?for=unregistered-stealth-co&token={secret_token},2026-12-01T10:00:00Z,\n",
        encoding="utf-8",
    )
    seed, _ = build_seed_history(csv_path)
    assert secret_token not in json.dumps(seed)


def test_finding_12b_smartrecruiters_seed_history_matches_polled_posting_id():
    """Finding 12b (MEDIUM): SmartRecruiters public URL maps to numeric ID while poll.py keys by UUID."""
    case = json.loads((Path(__file__).parent / "fixtures" / "ats_payloads.json").read_text())["smartrecruiters"]
    board = Board(*case["board"])
    polled, = asyncio.run(
        poll_boards([board], transport=httpx.MockTransport(lambda _: httpx.Response(200, json=case["payload"])))
    )
    posting = polled["postings"][0]
    _, mapped_id = map_url_to_posting_id(posting["url"])
    assert mapped_id == posting["id"]


def test_finding_12c_workday_compound_underscore_req_ids_do_not_collide():
    """Finding 12c (MEDIUM): Workday externalPath slugs ending in '_1' collide under rsplit('_', 1)[-1]."""
    board = Board("Acme", "workday", "acme", "wd5", "External")
    payload = {
        "total": 2,
        "jobPostings": [
            {"title": "Software Engineering Intern", "externalPath": "/job/Austin/SWE-Intern_JR100_1"},
            {"title": "Data Science Intern", "externalPath": "/job/Seattle/Data-Intern_JR200_1"},
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/siteMap.xml"):
            return httpx.Response(404)
        q = json.loads(request.content)
        if q["searchText"] == "co-op":
            return httpx.Response(200, json={"total": 0, "jobPostings": []})
        return httpx.Response(200, json=payload)

    res, = asyncio.run(poll_boards([board], transport=httpx.MockTransport(handler)))
    assert len(res["postings"]) == 2


def test_finding_14_retry_delay_past_http_date_does_not_return_zero_sleep():
    """Finding 14 (LOW): Slightly clock-skewed past Retry-After HTTP-date returns 0.0s instead of backing off."""
    delay = retry_delay("Wed, 21 Oct 2015 07:28:00 GMT", attempt=1)
    assert delay > 0
