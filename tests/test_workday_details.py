import asyncio
from datetime import datetime, timezone

import pytest

from internharness.registry import Board
from internharness.workday_details import (
    HostTokenBucket,
    build_poll_metrics,
    classify_failure_reason,
    normalize_workday_title,
    parse_retry_after,
    parse_workday_job_page_jsonld,
    valid_description_source,
    valid_workday_details,
    workday_group_key,
    workday_job_page_url,
)

# Trimmed from a real Workday public job page (Inmar Intelligence Summer 2027 SWE Intern).
TRIMMED_WORKDAY_JOB_PAGE = """<!DOCTYPE html>
<html lang="en-US">
<head>
    <meta property="og:title" content="Software Engineering Internships, Summer 2027">
    <script type="application/ld+json">
    {
      "@context": "http://schema.org",
      "@type": "JobPosting",
      "datePosted": "2026-09-15",
      "title": "Software Engineering Internships, Summer 2027",
      "description": "<p>Currently pursuing a Bachelor&#8217;s or Master&#8217;s degree in Computer Science.</p><p>This position is not eligible for student visa sponsorship, including F-1 OPT or CPT.</p>"
    }
    </script>
    <script type="text/javascript">
        window.workday = { tenant: "inmar", siteId: "inmarcareers", postingAvailable: true };
    </script>
</head>
<body><div id="root"></div></body>
</html>
"""


def test_title_normalization_and_group_isolation():
    assert normalize_workday_title("(USA) Pharmacy Pre-Grad Intern - WM #4387") == "pharmacy pre grad intern wm"
    assert normalize_workday_title("Pharmacy Pre-Grad Intern - WM") == "pharmacy pre grad intern wm"
    assert normalize_workday_title("(USA) Pharmacy Grad Intern (Hrly)") == "pharmacy grad intern"
    assert normalize_workday_title("Pharmacy Grad Intern (hourly)") == "pharmacy grad intern"
    assert (
        normalize_workday_title("Store Executive Intern (Store Leadership Intern) - Denver, CO (Starting Summer 2027)")
        == normalize_workday_title("Store Executive Intern (Store Leadership Intern) - Boston, MA (Starting Summer 2027)")
    )
    assert normalize_workday_title("Pharmacy Intern - Store 1042") == "pharmacy intern"
    assert normalize_workday_title("Digital Design Engineering\u200b Intern") == "digital design engineering intern"
    assert normalize_workday_title("Intern - C++ Developer") != normalize_workday_title("Intern - C# Developer")
    assert normalize_workday_title("Software Engineering Intern") != normalize_workday_title("Data Science Intern")

    # Different tenants/boards never share a group key even with identical titles.
    k1 = workday_group_key("workday:cvshealth/wd1/cvs_health_careers", "Pharmacy Intern")
    k2 = workday_group_key("workday:walmart/wd504/walmartexternal", "Pharmacy Intern")
    assert k1 != k2

    # Different titles on the same tenant never share a group key.
    k3 = workday_group_key("workday:cvshealth/wd1/cvs_health_careers", "Software Engineering Intern")
    assert k1 != k3


def test_workday_job_page_url_derivation():
    board = Board("Inmar", "workday", "inmar", "wd1", "inmarcareers")
    cxs = f"{board.cxs}/job/Headquarters-Winston-Salem-NC/Software-Engineering-Internships_JY2627638"
    assert workday_job_page_url(board, cxs) == (
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/"
        "Headquarters-Winston-Salem-NC/Software-Engineering-Internships_JY2627638"
    )
    assert workday_job_page_url(board, "https://evil.example/job/123") is None


def test_parse_workday_job_page_jsonld_real_fixture_and_edge_cases():
    outcome, text = parse_workday_job_page_jsonld(200, TRIMMED_WORKDAY_JOB_PAGE)
    assert outcome == "ok"
    assert "Bachelor’s or Master’s degree in Computer Science." in text
    assert "not eligible for student visa sponsorship" in text
    assert "<p>" not in text

    # @graph and list @type
    graph_html = (
        '<script type="application/ld+json; charset=utf-8">'
        '{"@graph":[{"@type":["JobPosting"],"description":"Requires Python &amp; SQL."}]}'
        "</script>"
    )
    assert parse_workday_job_page_jsonld(200, graph_html) == ("ok", "Requires Python & SQL.")

    # Closed page via postingAvailable: false or HTTP 404/410
    closed_html = "<html><script>window.workday = { postingAvailable: false };</script></html>"
    assert parse_workday_job_page_jsonld(200, closed_html) == ("gone", "")
    assert parse_workday_job_page_jsonld(404, "Not Found") == ("gone", "")
    assert parse_workday_job_page_jsonld(410, "") == ("gone", "")

    # Garbage / malformed HTML never crashes
    for garbage in (
        "",
        "<html><<<>>>not valid html",
        '<script type="application/ld+json">{broken json</script>',
        '<script type="application/ld+json">{"@type": "Organization", "name": "Acme"}</script>',
        '<script type="application/ld+json">[1, 2, null, "str"]</script>',
    ):
        status, _ = parse_workday_job_page_jsonld(200, garbage)
        assert status == "error"

    assert parse_workday_job_page_jsonld(500, "Server error")[0] == "error"


def test_host_token_bucket_aimd_retry_after_and_429_stop():
    now = [100.0]
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    bucket = HostTokenBucket(
        initial_rate=0.5,
        min_rate=0.05,
        max_rate=1.0,
        increase_step=0.1,
        max_429_streak=2,
        clock=lambda: now[0],
        sleeper=fake_sleep,
    )
    host = "acme.wd5.myworkdayjobs.com"

    # First acquire fires immediately using initial 1.0 burst token.
    assert asyncio.run(bucket.acquire(host)) is True
    assert sleeps == []

    # 200 raises rate slowly (0.5 -> 0.6).
    bucket.record_success(host)
    assert bucket.rate(host) == pytest.approx(0.6)

    # Next acquire waits ~1/0.6 s.
    assert asyncio.run(bucket.acquire(host)) is True
    assert sleeps[-1] == pytest.approx(1.0 / 0.6)

    # 5xx halves rate (0.6 -> 0.3) without counting as 429.
    bucket.record_throttle(host, 503)
    assert bucket.rate(host) == pytest.approx(0.3)
    assert bucket.count_429(host) == 0
    assert not bucket.is_stopped(host)

    # First 429 halves rate (0.3 -> 0.15) and honors Retry-After=12.
    bucket.record_throttle(host, 429, retry_after="12")
    assert bucket.rate(host) == pytest.approx(0.15)
    assert bucket.count_429(host) == 1
    assert not bucket.is_stopped(host)
    assert bucket.wait_seconds(host) == pytest.approx(12.0)

    # Acquire with a deadline shorter than Retry-After aborts cleanly without sleeping past deadline.
    assert asyncio.run(bucket.acquire(host, deadline=now[0] + 5.0)) is False

    # Acquire without tight deadline sleeps the full 12s Retry-After.
    assert asyncio.run(bucket.acquire(host)) is True
    assert sleeps[-1] == pytest.approx(12.0)

    # A 404 resets 429 streak without changing rate.
    bucket.record_client_error(host)
    bucket.record_throttle(host, 429, retry_after="0")
    assert not bucket.is_stopped(host)

    # Consecutive second 429 hits max_429_streak=2 and stops the host.
    bucket.record_throttle(host, 429, retry_after="0")
    assert bucket.is_stopped(host)
    assert bucket.count_429(host) == 3
    assert asyncio.run(bucket.acquire(host)) is False


def test_parse_retry_after_numeric_and_http_date():
    ref = datetime(2026, 12, 18, 4, 0, 0, tzinfo=timezone.utc)
    assert parse_retry_after("7.5", now_utc=ref) == 7.5
    assert parse_retry_after("Fri, 18 Dec 2026 04:00:30 GMT", now_utc=ref) == pytest.approx(30.0)
    assert parse_retry_after("Fri, 18 Dec 2026 03:59:00 GMT", now_utc=ref) == 0.0
    assert parse_retry_after("-5", now_utc=ref) is None
    assert parse_retry_after("not-a-date", now_utc=ref) is None


def test_valid_description_source_and_workday_details_with_source():
    board = "workday:acme/wd5/careers"
    lhash = "a" * 64
    assert valid_description_source("cxs", board=board)
    assert valid_description_source("jsonld", board=board)
    assert valid_description_source(f"sibling:{board}:R1", board=board)
    assert not valid_description_source("sibling:workday:other/wd5/careers:R1", board=board)
    assert not valid_description_source("unknown", board=board)

    assert valid_workday_details(
        {f"{board}:R1": {"outcome": "ok", "listing_hash": lhash, "text": "Hi", "source": "jsonld"}},
        board,
    )
    assert not valid_workday_details(
        {f"{board}:R1": {"outcome": "ok", "listing_hash": lhash, "text": "Hi", "source": "bogus"}},
        board,
    )


def test_classify_failure_reason_and_build_poll_metrics():
    assert classify_failure_reason("HTTP 429, retry budget exhausted", [429, 429]) == "http_429"
    assert classify_failure_reason("ReadTimeout, retry budget exhausted", [0]) == "timeout"
    assert classify_failure_reason("invalid JSON (HTTP 200)", [200]) == "parse"
    assert classify_failure_reason("HTTP 503", [503]) == "http_5xx"
    assert classify_failure_reason("HTTP 404", [404]) == "http_4xx"
    assert classify_failure_reason("ConnectError", [0]) == "network"

    results = [
        {"board": "workday:a/wd1/s", "ok": True, "statuses": [200]},
        {"board": "workday:b/wd1/s", "ok": False, "error": "HTTP 429", "statuses": [429, 429]},
        {"board": "workday:c/wd1/s", "ok": False, "error": "ReadTimeout", "statuses": [0]},
        {"board": "workday:d/wd1/s", "ok": False, "error": "invalid JSON (HTTP 200)", "statuses": [200]},
    ]
    metrics = build_poll_metrics(
        results,
        elapsed_seconds=12.3456,
        shard=2,
        total=8,
        detail_stats={
            "attempted": 10,
            "ok": 8,
            "sibling_filled": 45,
            "jsonld_fallback": 2,
            "failures": {"http_429": 1, "parse": 1},
            "host_429": {"b.wd1.myworkdayjobs.com": 3, "z.wd5.myworkdayjobs.com": 1},
        },
    )
    assert metrics["event"] == "shard_summary"
    assert metrics["shard"] == 2
    assert metrics["of"] == 8
    assert metrics["boards_attempted"] == 4
    assert metrics["boards_ok"] == 1
    assert metrics["board_failures"] == {"http_429": 1, "parse": 1, "timeout": 1}
    assert metrics["details_attempted"] == 10
    assert metrics["details_ok"] == 8
    assert metrics["details_sibling_filled"] == 45
    assert metrics["details_jsonld_fallback"] == 2
    assert metrics["top_429_hosts"] == [
        {"host": "b.wd1.myworkdayjobs.com", "count": 5},
        {"host": "z.wd5.myworkdayjobs.com", "count": 1},
    ]
    assert metrics["elapsed_seconds"] == 12.346
