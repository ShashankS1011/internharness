import asyncio
import json

from internharness.cli import main as cli_main
from internharness.enrich import enrich_state
from internharness.site_feed import build_site_feed, validate_site_feed
from internharness.state import apply_poll, empty_state


def _make_feed_row(**overrides):
    row = {
        "id": "ashby:acme:1",
        "company": "Acme",
        "title": "Software Engineering Intern",
        "location": "San Francisco, CA",
        "url": "https://jobs.ashbyhq.com/acme/1",
        "ats": "ashby",
        "first_seen_at": "2026-12-18T08:00:00Z",
        "first_seen_exact": True,
        "ats_published_at": "2026-12-18",
        "term_guess": "summer 2027",
        "role_family": "CS",
        "us_flag": "US",
        "tags": {},
        "tag_status": "pending",
    }
    row.update(overrides)
    return row


def _term_tag(value, evidence):
    return {"term": {"v": value, "src": "rules", "ev": evidence}}


def _make_feed(postings, generated_at="2026-12-18T08:46:20Z"):
    return {
        "meta": {
            "generated_at": generated_at,
            "boards_ok": {"ashby": 1, "workday": 1},
            "boards_total": {"ashby": 1, "workday": 1},
        },
        "postings": postings,
    }


def test_build_site_feed_filters_foreign_unknown_and_non_tech():
    full_feed = _make_feed([
        _make_feed_row(id="ashby:acme:us-swe", title="Software Engineering Intern", location="Austin, TX"),
        _make_feed_row(
            id="ashby:acme:mixed-ml",
            title="Machine Learning Intern",
            role_family="AI/ML",
            location="Toronto, ON; Pittsburgh, PA; San Francisco, CA",
            us_flag="Mixed",
        ),
        _make_feed_row(id="ashby:acme:uk-swe", title="Software Engineering Intern", location="London, UK", us_flag="Non-US"),
        _make_feed_row(id="ashby:acme:remote-unk", title="Software Engineering Intern", location="Remote", us_flag="Unknown"),
        _make_feed_row(id="ashby:acme:us-mkt", title="Marketing Intern", role_family="Other", location="New York, NY"),
        _make_feed_row(id="ashby:acme:us-ee", title="Electrical Engineering Intern", role_family="Other", location="Scotts Valley"),
        _make_feed_row(id="workday:co/wd5/jobs:2loc", ats="workday", title="Data Engineer Intern", role_family="Data", location="2 Locations", us_flag="Unknown"),
    ])

    slim = build_site_feed(full_feed)
    assert validate_site_feed(slim)
    by_id = {row["id"]: row for row in slim["postings"]}
    assert set(by_id) == {"ashby:acme:us-swe", "ashby:acme:mixed-ml", "ashby:acme:us-ee"}
    assert by_id["ashby:acme:mixed-ml"]["location"] == "Pittsburgh, PA; San Francisco, CA"
    assert by_id["ashby:acme:mixed-ml"]["states"] == ["CA", "PA"]
    assert by_id["ashby:acme:mixed-ml"]["category"] == "AI/ML"
    assert by_id["ashby:acme:us-ee"]["category"] == "Hardware & Embedded"
    assert by_id["ashby:acme:us-ee"]["states"] == ["CA"]
    assert "ats" not in by_id["ashby:acme:us-swe"]
    assert "role_family" not in by_id["ashby:acme:us-swe"]


def test_build_site_feed_drops_past_terms_and_keeps_spring_2027():
    rows = [
        _make_feed_row(id="ashby:acme:summer-2026", term_guess="summer 2026"),
        _make_feed_row(id="ashby:acme:fall-2026", term_guess="fall 2026"),
        _make_feed_row(id="ashby:acme:winter-2026", term_guess="winter 2026"),
        _make_feed_row(
            id="ashby:acme:tagged-fall-2026",
            term_guess="summer 2027",
            tags=_term_tag("fall_2026", "Fall 2026"),
            tag_status="rules",
        ),
        _make_feed_row(
            id="ashby:acme:unknown-tag-fall-guess",
            term_guess="fall 2026",
            tags=_term_tag("unknown", "Term not stated"),
            tag_status="rules",
        ),
        _make_feed_row(id="ashby:acme:spring-2027", term_guess="spring 2027"),
        _make_feed_row(id="ashby:acme:winter-2027", term_guess="winter_2027"),
        _make_feed_row(
            id="ashby:acme:tagged-spring-2027",
            term_guess="fall 2026",
            tags=_term_tag("spring_2027", "Spring 2027"),
            tag_status="rules",
        ),
        _make_feed_row(id="ashby:acme:no-term", term_guess=None),
        _make_feed_row(
            id="ashby:acme:unknown-term",
            term_guess=None,
            tags=_term_tag("unknown", "Term not stated"),
            tag_status="rules",
        ),
    ]

    slim = build_site_feed(_make_feed(rows, generated_at="2026-12-01T12:00:00Z"))

    assert {row["id"] for row in slim["postings"]} == {
        "ashby:acme:spring-2027",
        "ashby:acme:winter-2027",
        "ashby:acme:tagged-spring-2027",
        "ashby:acme:no-term",
        "ashby:acme:unknown-term",
    }


def test_build_site_feed_term_boundaries_use_eastern_generated_date():
    rows = [
        _make_feed_row(id="ashby:acme:fall-2026", term_guess="fall 2026"),
        _make_feed_row(id="ashby:acme:winter-2027", term_guess="winter 2027"),
        _make_feed_row(id="ashby:acme:spring-2027", term_guess="spring 2027"),
    ]

    def kept_ids(generated_at):
        slim = build_site_feed(_make_feed(rows, generated_at=generated_at))
        return {row["id"] for row in slim["postings"]}

    # 04:30 UTC on 1 December is still 30 November in Eastern time.
    assert kept_ids("2026-12-01T04:30:00Z") == {
        "ashby:acme:fall-2026",
        "ashby:acme:winter-2027",
        "ashby:acme:spring-2027",
    }
    assert kept_ids("2026-12-01T05:30:00Z") == {
        "ashby:acme:winter-2027",
        "ashby:acme:spring-2027",
    }
    # Winter 2027 ends before Spring 2027, so March drops only winter.
    assert kept_ids("2027-03-01T04:30:00Z") == {
        "ashby:acme:winter-2027",
        "ashby:acme:spring-2027",
    }
    assert kept_ids("2027-03-01T05:30:00Z") == {"ashby:acme:spring-2027"}


def test_workday_n_locations_uses_cached_detail_location_and_persists_across_repoll():
    board = "workday:acme/wd5/jobs"
    pid_us = f"{board}:R1"
    pid_eu = f"{board}:R2"
    obs1 = "2026-12-18T08:00:00Z"
    obs2 = "2026-12-18T09:00:00Z"

    raw_rows = [
        {
            "id": pid_us,
            "company": "Acme",
            "title": "Software Engineering Intern",
            "location": "2 Locations",
            "url": "https://acme.wd5.myworkdayjobs.com/jobs/job/R1",
            "ats": "workday",
            "ats_published_at": "2026-12-18",
            "ats_updated_at": None,
            "term_guess": None,
            "role_family": "CS",
            "us_flag": "Unknown",
        },
        {
            "id": pid_eu,
            "company": "Acme",
            "title": "Software Engineering Intern",
            "location": "3 Locations",
            "url": "https://acme.wd5.myworkdayjobs.com/jobs/job/R2",
            "ats": "workday",
            "ats_published_at": "2026-12-18",
            "ats_updated_at": None,
            "term_guess": None,
            "role_family": "CS",
            "us_flag": "Unknown",
        },
    ]
    poll_result = [{"board": board, "ats": "workday", "ok": True, "complete": True, "postings": raw_rows}]
    state = apply_poll(empty_state(), poll_result, observed_at=obs1)

    details = {
        pid_us: {
            "outcome": "ok",
            "listing_hash": state["postings"][pid_us]["listing_hash"],
            "text": "Build distributed systems.",
            "source": "cxs",
            "location": "Seattle, WA; Austin, TX",
            "country": "US",
            "observed_at": obs1,
        },
        pid_eu: {
            "outcome": "ok",
            "listing_hash": state["postings"][pid_eu]["listing_hash"],
            "text": "Build distributed systems.",
            "source": "jsonld",
            "location": "Berlin; Munich",
            "country": "DE",
            "observed_at": obs1,
        },
    }
    enriched_state, _, _ = asyncio.run(
        enrich_state(state, {}, observed_at=obs1, workday_details=details)
    )
    assert enriched_state["postings"][pid_us]["posting"]["location"] == "Seattle, WA; Austin, TX"
    assert enriched_state["postings"][pid_us]["posting"]["us_flag"] == "US"
    assert enriched_state["postings"][pid_eu]["posting"]["us_flag"] == "Non-US"

    # Re-polling with placeholder "2 Locations" preserves the resolved detail location.
    repolled = apply_poll(enriched_state, poll_result, observed_at=obs2)
    assert repolled["postings"][pid_us]["posting"]["location"] == "Seattle, WA; Austin, TX"
    assert repolled["postings"][pid_us]["posting"]["us_flag"] == "US"

    # Even if a full feed still carried "2 Locations", build_site_feed reads state detail_location.
    slim = build_site_feed(
        _make_feed([
            _make_feed_row(id=pid_us, ats="workday", location="2 Locations", us_flag="Unknown"),
            _make_feed_row(id=pid_eu, ats="workday", location="3 Locations", us_flag="Unknown"),
        ]),
        repolled,
    )
    assert [row["id"] for row in slim["postings"]] == [pid_us]
    assert slim["postings"][0]["states"] == ["TX", "WA"]


def test_cli_merge_publishes_site_v1_alongside_v1(tmp_path):
    shard = tmp_path / "shard.json"
    shard.write_text(json.dumps({
        "schema_version": 1,
        "observed_at": "2026-12-18T08:00:00Z",
        "results": [{
            "board": "ashby:acme",
            "ats": "ashby",
            "ok": True,
            "complete": True,
            "requests": 1,
            "postings": [
                {
                    "id": "ashby:acme:1",
                    "company": "Acme",
                    "title": "Software Engineering Intern",
                    "location": "New York, NY",
                    "url": "https://jobs.ashbyhq.com/acme/1",
                    "ats": "ashby",
                    "ats_published_at": "2026-12-18",
                    "ats_updated_at": None,
                    "term_guess": "summer 2027",
                    "role_family": "CS",
                    "us_flag": "US",
                },
                {
                    "id": "ashby:acme:2",
                    "company": "Acme",
                    "title": "Marketing Intern",
                    "location": "New York, NY",
                    "url": "https://jobs.ashbyhq.com/acme/2",
                    "ats": "ashby",
                    "ats_published_at": "2026-12-18",
                    "ats_updated_at": None,
                    "term_guess": None,
                    "role_family": "Other",
                    "us_flag": "US",
                },
            ],
        }],
    }), encoding="utf-8")
    state_path = tmp_path / "state.json"
    feed_dir = tmp_path / "feed"
    rc = cli_main(["merge", str(shard), "--state", str(state_path), "--feed-dir", str(feed_dir)])
    assert rc == 0
    full = json.loads((feed_dir / "v1.json").read_text(encoding="utf-8"))
    slim = json.loads((feed_dir / "site_v1.json").read_text(encoding="utf-8"))
    assert len(full["postings"]) == 2
    assert len(slim["postings"]) == 1
    assert slim["postings"][0]["id"] == "ashby:acme:1"
    assert slim["postings"][0]["category"] == "Software"
