import json
import threading
import time

import httpx
import pytest

from internharness.agent import cli as agent_cli
from internharness.agent.demand import build_index
from internharness.agent.fetch_details import (
    GENERIC_USER_AGENT,
    MAX_AGENT_REQUESTS,
    ON_DEMAND_FILE,
    load_local_description,
    match_with_details,
    validate_workday_posting_urls,
)
from internharness.agent.server import ToolContext, match_result, role_result
from internharness.agent.snapshot import sync
from internharness.agent.store import Store
from internharness.enrich import sha256_text
from test_agent_matching import CachedFixture, story
from test_agent_snapshot import PublicFixture, encoded_descriptions, posting


def _wd_posting(tenant: str, wd: str, site: str, req_key: str, *, title="Software Engineering Intern", published="2026-12-17"):
    board_key = f"workday:{tenant.lower()}/{wd.lower()}/{site.lower()}"
    slug = f"Software-Engineering-Intern_{req_key}"
    return {
        **posting(f"{board_key}:{req_key}"),
        "company": tenant.title(),
        "title": title,
        "ats": "workday",
        "url": f"https://{tenant.lower()}.{wd.lower()}.myworkdayjobs.com/{site}/job/US/{slug}",
        "ats_published_at": published,
        "role_family": "CS",
        "tag_status": "pending",
        "tags": {},
    }


def test_validate_workday_posting_urls_ssrf_safety():
    good = _wd_posting("inmar", "wd1", "inmarcareers", "JY2627638")
    cxs, page = validate_workday_posting_urls(good)
    assert cxs == (
        "https://inmar.wd1.myworkdayjobs.com/wday/cxs/inmar/inmarcareers/"
        "job/US/Software-Engineering-Intern_JY2627638"
    )
    assert page == (
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/"
        "job/US/Software-Engineering-Intern_JY2627638"
    )

    # Locale segment in path is also accepted cleanly.
    with_locale = {
        **good,
        "url": "https://inmar.wd1.myworkdayjobs.com/en-US/inmarcareers/job/US/Software-Engineering-Intern_JY2627638",
    }
    assert validate_workday_posting_urls(with_locale) == (cxs, page)

    bad_cases = [
        # Non-Workday ATS
        {**posting("greenhouse:acme:123"), "ats": "greenhouse", "url": "https://boards.greenhouse.io/acme/jobs/123"},
        # Arbitrary host / SSRF targets
        {**good, "url": "https://127.0.0.1/inmarcareers/job/US/Software-Engineering-Intern_JY2627638"},
        {**good, "url": "https://169.254.169.254/latest/meta-data/"},
        {**good, "url": "https://inmar.wd1.myworkdayjobs.com.evil.test/inmarcareers/job/US/Software-Engineering-Intern_JY2627638"},
        # HTTP instead of HTTPS
        {**good, "url": "http://inmar.wd1.myworkdayjobs.com/inmarcareers/job/US/Software-Engineering-Intern_JY2627638"},
        # Port / userinfo / query / fragment
        {**good, "url": "https://inmar.wd1.myworkdayjobs.com:8443/inmarcareers/job/US/Software-Engineering-Intern_JY2627638"},
        {**good, "url": "https://user@inmar.wd1.myworkdayjobs.com/inmarcareers/job/US/Software-Engineering-Intern_JY2627638"},
        {**good, "url": f"{good['url']}?redirect=https://evil.test"},
        {**good, "url": f"{good['url']}#frag"},
        # Path traversal
        {**good, "url": "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/../admin/Software-Engineering-Intern_JY2627638"},
        # Mismatched tenant / wd / site / req_key
        {**good, "url": "https://other.wd1.myworkdayjobs.com/inmarcareers/job/US/Software-Engineering-Intern_JY2627638"},
        {**good, "url": "https://inmar.wd5.myworkdayjobs.com/inmarcareers/job/US/Software-Engineering-Intern_JY2627638"},
        {**good, "url": "https://inmar.wd1.myworkdayjobs.com/wrongsite/job/US/Software-Engineering-Intern_JY2627638"},
        {**good, "url": "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/US/Software-Engineering-Intern_WRONG"},
    ]
    for bad in bad_cases:
        assert validate_workday_posting_urls(bad) is None, f"Should reject: {bad['url']}"


def test_agent_fetch_reranks_drops_ineligible_refills_and_reuses_public_cache(tmp_path):
    p_ineligible = _wd_posting("inmar", "wd1", "inmarcareers", "R1", published="2026-12-17")
    p_good_1 = _wd_posting("acme", "wd5", "careers", "R2", published="2026-12-16")
    p_good_2 = _wd_posting("beta", "wd3", "jobs", "R3", published="2026-12-15")
    snapshot = CachedFixture([p_ineligible, p_good_1, p_good_2], texts={})
    profile = {
        "target_family": "swe",
        "eligibility": {"needs_sponsorship": True},
    }
    stories = [story("python")]
    seen_headers = []
    calls = []

    job_page_jsonld = (
        '<html><head><script type="application/ld+json">'
        '{"@type":"JobPosting","description":"Requirements: Python experience. '
        'This position is not eligible for visa sponsorship."}'
        "</script></head></html>"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        seen_headers.append(dict(request.headers))
        assert "cookie" not in {k.lower() for k in request.headers}
        assert request.headers.get("user-agent") == GENERIC_USER_AGENT
        assert "gzip" in (request.headers.get("accept-encoding") or "")
        url = str(request.url)
        # R1 fails CXS with 404, falls back to public job page JSON-LD -> turns out ineligible!
        if "/wday/cxs/inmar/" in url:
            return httpx.Response(404)
        if "/inmarcareers/job/" in url:
            return httpx.Response(200, text=job_page_jsonld, headers={"Set-Cookie": "secret=1"})
        if "/wday/cxs/acme/" in url:
            return httpx.Response(200, json={
                "jobPostingInfo": {
                    "jobDescription": "<p>Minimum qualifications: Python experience. Visa sponsorship is available.</p>",
                }
            })
        if "/wday/cxs/beta/" in url:
            return httpx.Response(200, json={
                "jobPostingInfo": {
                    "jobDescription": "<p>Minimum qualifications: Python experience. Visa sponsorship is offered.</p>",
                }
            })
        raise AssertionError(f"Unexpected URL: {url}")

    result = match_with_details(
        snapshot,
        profile,
        stories,
        family="swe",
        days=30,
        limit=2,
        fetch_missing=True,
        cache_root=tmp_path,
        transport=httpx.MockTransport(handler),
    )

    # Pass 0 fetched R1 (via JSON-LD -> excluded!) and R2 (passes); re-rank dropped R1 and brought R3 into top 2;
    # Pass 1 fetched R3 (passes) so final top 2 are [R2, R3]!
    assert [item["posting_id"] for item in result["queue"]] == [p_good_1["id"], p_good_2["id"]]
    assert result["excluded_count"] == 1
    assert result["descriptions_fetched"] == 3
    assert result["descriptions_missing"] == 0
    assert all(item["matched_skills"] == ["python"] for item in result["queue"])

    # Saved in public-cache (not private store).
    cache_file = tmp_path / "public-cache" / ON_DEMAND_FILE
    assert cache_file.is_file()
    assert not (tmp_path / "profile.json").exists()
    assert not (tmp_path / "stories.json").exists()
    assert load_local_description(tmp_path, p_good_1["id"]) is not None

    # Second call reuses the local public cache with ZERO network requests!
    def fail_if_called(request):
        raise AssertionError(f"Should not fetch cached posting again: {request.url}")

    second = match_with_details(
        snapshot,
        profile,
        stories,
        family="swe",
        days=30,
        limit=2,
        fetch_missing=True,
        cache_root=tmp_path,
        transport=httpx.MockTransport(fail_if_called),
    )
    assert [item["posting_id"] for item in second["queue"]] == [p_good_1["id"], p_good_2["id"]]
    assert second["descriptions_fetched"] == 0
    assert second["descriptions_missing"] == 0


def test_agent_fetch_caps_30_requests_per_host_concurrency_and_stops_on_first_429(tmp_path):
    # 35 postings on one host, plus 3 postings on a 429 host.
    ok_rows = [_wd_posting("acme", "wd5", "careers", f"R{i:02}", published="2026-12-16") for i in range(35)]
    limited_rows = [_wd_posting("throttled", "wd1", "jobs", f"L{i}", published="2026-12-17") for i in range(3)]
    snapshot = CachedFixture(limited_rows + ok_rows, texts={})
    profile = {"target_family": "swe"}

    calls = []
    in_flight = {}
    max_per_host = {}
    lock = threading.Lock()

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        with lock:
            calls.append(str(request.url))
            in_flight[host] = in_flight.get(host, 0) + 1
            max_per_host[host] = max(max_per_host.get(host, 0), in_flight[host])
        try:
            time.sleep(0.002)
            if host == "throttled.wd1.myworkdayjobs.com":
                return httpx.Response(429, headers={"Retry-After": "60"})
            return httpx.Response(200, json={
                "jobPostingInfo": {"jobDescription": "<p>Minimum qualifications: Python.</p>"}
            })
        finally:
            with lock:
                in_flight[host] -= 1

    result = match_with_details(
        snapshot,
        profile,
        [story("python")],
        family="swe",
        days=30,
        limit=50,
        fetch_missing=True,
        cache_root=tmp_path,
        transport=httpx.MockTransport(handler),
    )

    assert len(calls) <= MAX_AGENT_REQUESTS
    assert all(peak <= 1 for peak in max_per_host.values())
    # Throttled host stopped immediately after its first 429 and NEVER hit its public job page.
    throttled_calls = [u for u in calls if "throttled.wd1.myworkdayjobs.com" in u]
    assert len(throttled_calls) == 1
    assert "/wday/cxs/" in throttled_calls[0]
    assert result["descriptions_fetched"] <= MAX_AGENT_REQUESTS
    assert result["descriptions_missing"] > 0


def test_agent_fetch_marks_closed_404_job_locally_and_drops_from_shortlist(tmp_path):
    closed_job = _wd_posting("acme", "wd5", "careers", "GONE1", published="2026-12-17")
    open_job = _wd_posting("beta", "wd1", "careers", "OPEN1", published="2026-12-16")
    snapshot = CachedFixture([closed_job, open_job], texts={})
    profile = {"target_family": "swe"}
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        if "acme.wd5.myworkdayjobs.com" in url:
            return httpx.Response(404)
        return httpx.Response(200, json={
            "jobPostingInfo": {"jobDescription": "<p>Requirements: Python.</p>"}
        })

    result = match_with_details(
        snapshot,
        profile,
        [story("python")],
        family="swe",
        days=30,
        limit=5,
        fetch_missing=True,
        cache_root=tmp_path,
        transport=httpx.MockTransport(handler),
    )

    assert [item["posting_id"] for item in result["queue"]] == [open_job["id"]]
    assert result["descriptions_fetched"] == 1
    assert result["descriptions_missing"] == 0

    stored = json.loads((tmp_path / "public-cache" / ON_DEMAND_FILE).read_text())
    assert closed_job["id"] in stored["closed"]

    # Subsequent offline call also keeps the closed job dropped without networking.
    offline_result = match_with_details(
        snapshot,
        profile,
        [story("python")],
        family="swe",
        days=30,
        limit=5,
        fetch_missing=False,
        cache_root=tmp_path,
    )
    assert [item["posting_id"] for item in offline_result["queue"]] == [open_job["id"]]


def test_agent_fetch_offline_flag_and_no_network_graceful_fallback(tmp_path):
    job = _wd_posting("acme", "wd5", "careers", "R1", published="2026-12-17")
    snapshot = CachedFixture([job], texts={})
    profile = {"target_family": "swe"}

    def boom(request):
        raise httpx.ConnectError("offline")

    # fetch_missing=False never calls transport.
    off = match_with_details(
        snapshot,
        profile,
        [story("python")],
        family="swe",
        days=30,
        limit=10,
        fetch_missing=False,
        cache_root=tmp_path,
        transport=httpx.MockTransport(boom),
    )
    assert [item["posting_id"] for item in off["queue"]] == [job["id"]]
    assert off["descriptions_fetched"] == 0
    assert off["descriptions_missing"] == 1

    # Without network, fetch_missing=True degrades gracefully and still returns match results.
    no_net = match_with_details(
        snapshot,
        profile,
        [story("python")],
        family="swe",
        days=30,
        limit=10,
        fetch_missing=True,
        cache_root=tmp_path,
        transport=httpx.MockTransport(boom),
    )
    assert [item["posting_id"] for item in no_net["queue"]] == [job["id"]]
    assert no_net["descriptions_fetched"] == 0
    assert no_net["descriptions_missing"] == 1


def test_cli_match_offline_and_mcp_match_fetch_missing_param(tmp_path, capsys):
    wd_row = _wd_posting("inmar", "wd1", "inmarcareers", "JY1", published="2026-12-17")
    fixture = PublicFixture()
    fixture.feed["meta"]["boards_ok"] = {"workday": 1}
    fixture.feed["meta"]["boards_total"] = {"workday": 1}
    fixture.feed["postings"] = [wd_row]
    fixture.descriptions = encoded_descriptions()
    snap = sync(tmp_path, transport=fixture.transport)
    store = Store(tmp_path)
    store.update("profile", {"target_family": "swe"})

    # CLI ih match --offline succeeds with zero network requests and reports missing count.
    rc = agent_cli.main(["--root", str(tmp_path), "match", "--offline", "--limit", "5"])
    assert rc == 0
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["descriptions_fetched"] == 0
    assert cli_out["descriptions_missing"] == 1
    assert cli_out["queue"][0]["posting_id"] == wd_row["id"]

    # MCP ih_match with fetch_missing=False works and reports counts + untrusted notice.
    ctx = ToolContext(tmp_path, snap)
    data, summary = match_result(ctx, family="swe", limit=5, fetch_missing=False)
    assert data["descriptions_fetched"] == 0
    assert data["descriptions_missing"] == 1
    assert "Untrusted posting data" in summary

    # If a description is cached locally in public-cache, ih_role also reads it with untrusted notice.
    cache_path = tmp_path / "public-cache" / ON_DEMAND_FILE
    text = "Requires Python and SQL."
    cache_path.write_text(json.dumps({
        "schema_version": 1,
        "descriptions": {
            wd_row["id"]: {
                "id": wd_row["id"],
                "sha256": sha256_text(text),
                "fetched_at": "2026-12-18T00:00:00Z",
                "text": text,
                "source": "cxs",
            }
        },
        "closed": {},
    }))
    role_data, role_text = role_result(ctx, wd_row["id"], include_text=True)
    assert role_data["text_available"] is True
    assert role_data["posting_text"] and text.startswith(role_data["posting_text"])
    assert "Untrusted posting data" in role_data["untrusted_data_notice"]
    assert "Untrusted posting data" in role_text
