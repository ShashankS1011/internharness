import asyncio
import json
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import pytest

import internharness.poll as poll_mod
from internharness.poll import (
    MAX_RETRY_WAIT,
    RETRIES,
    WORKDAY_429_BACKOFF_BASE,
    WORKDAY_429_RETRIES,
    WORKDAY_CLUSTER_CONCURRENCY,
    WORKDAY_DEEP_PAGES_PER_RUN,
    WORKDAY_MAX_PAGES,
    detect_workday_intern_facets,
    parse_workday_posted_on,
    poll_boards,
    retry_delay,
)
from internharness.registry import Board
from internharness.state import apply_poll, empty_state, extract_deep_cursors


CASES = json.loads((Path(__file__).parent / "fixtures" / "ats_payloads.json").read_text())
POSTING_FIELDS = {
    "id", "company", "title", "location", "url", "ats", "ats_published_at",
    "ats_updated_at", "term_guess", "role_family", "us_flag",
}


def run_poll(boards, handler, **kwargs):
    return asyncio.run(poll_boards(boards, transport=httpx.MockTransport(handler), **kwargs))


@pytest.mark.parametrize("ats", CASES)
def test_parser_with_spike_posting(ats):
    case = CASES[ats]
    board = Board(*case["board"])
    obs = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
    result, = run_poll([board], lambda _: httpx.Response(200, json=case["payload"]), observed_at=obs)
    posting, = result["postings"]
    assert result["ok"]
    assert result["complete"] is True
    assert set(posting) == POSTING_FIELDS
    assert posting["id"].startswith(board.key + ":")
    assert posting["company"] == board.company
    assert posting["ats"] == ats
    for field, value in case["expected"].items():
        assert posting[field] == value
    assert result["requests"] == (2 if ats == "workday" else 1)
    if ats == "workday":
        # Fixture has "Posted 22 Days Ago" relative to 2026-12-16 -> 2026-11-24.
        assert posting["ats_published_at"] == "2026-11-24"
        assert date.fromisoformat(posting["ats_published_at"])
    else:
        assert posting["ats_published_at"].endswith("Z")


def test_ashby_filters_unlisted_and_non_student_rows_and_strips_tracking():
    case = CASES["ashby"]
    original = case["payload"]["jobs"][0]
    rows = [
        {**original, "jobUrl": original["jobUrl"] + "/apply?utm_medium=example#details"},
        {**original, "title": "Clinical Intern", "jobUrl": "https://jobs.ashbyhq.com/example/other"},
        {**original, "isListed": False},
        {**original, "title": "Internal Auditor", "employmentType": "FullTime"},
    ]
    result, = run_poll([Board(*case["board"])], lambda _: httpx.Response(200, json={"jobs": rows}))
    posting, = result["postings"]
    assert posting["url"] == original["jobUrl"]
    assert posting["id"].endswith(original["jobUrl"].rsplit("/", 1)[-1])


def test_workday_fetches_second_page_of_both_queries_and_unions_results():
    board = Board(*CASES["workday"]["board"])
    requests = []
    shared = {"title": "Software Intern", "externalPath": "/job/Seattle/Software-Intern_R1"}
    co_op = {"title": "Data Science Co-op", "externalPath": "/job/Seattle/Data-Science-Co-op_R2"}
    filler = {"title": "Manager for Campus Programs"}

    def response(request):
        data = json.loads(request.content)
        assert data["limit"] == 20
        search, offset = data["searchText"], data["offset"]
        requests.append((search, offset))
        page = [shared, *([filler] * 19)] if offset == 0 else [co_op if search == "co-op" else filler]
        return httpx.Response(200, json={"total": 21, "jobPostings": page})

    result, = run_poll([board], response)
    assert result["ok"]
    assert requests == [("intern", 0), ("intern", 20), ("co-op", 0), ("co-op", 20)]
    assert [posting["id"] for posting in result["postings"]] == [f"{board.key}:R1", f"{board.key}:R2"]


def test_failed_workday_query_discards_partial_board_result():
    case = CASES["workday"]

    def response(request):
        if json.loads(request.content)["searchText"] == "co-op":
            return httpx.Response(403)
        return httpx.Response(200, json=case["payload"])

    result, = run_poll([Board(*case["board"])], response)
    assert not result["ok"]
    assert result["complete"] is False
    assert result["postings"] == []
    assert result["statuses"] == [200, 403]


def test_workday_accepts_changed_reported_total_for_a_complete_second_page():
    case = CASES["workday"]
    board = Board(*case["board"])
    posting = case["payload"]["jobPostings"][0]
    filler = {"title": "Business Manager"}
    requests = []

    def response(request):
        query = json.loads(request.content)
        requests.append((query["searchText"], query["offset"]))
        if query["offset"] == 0:
            return httpx.Response(200, json={"total": 57, "jobPostings": [filler] * 20})
        return httpx.Response(200, json={"total": 19, "jobPostings": [posting, *([filler] * 19)]})

    result, = run_poll([board], response)
    assert result["ok"]
    assert result["complete"] is False
    assert len(result["postings"]) == 1
    assert requests == [("intern", 0), ("intern", 20), ("co-op", 0), ("co-op", 20)]


def test_workday_caps_at_five_pages_and_marks_truncated_board_incomplete():
    board = Board("NVIDIA", "workday", "nvidia", "wd5", "NVIDIAExternalCareerSite")
    requests = []

    def response(request):
        query = json.loads(request.content)
        search, offset = query["searchText"], query["offset"]
        requests.append((search, offset))
        if search == "intern":
            rows = [
                {"title": f"Software Intern {offset + i}", "externalPath": f"/job/Santa-Clara/Intern_R{offset + i}"}
                for i in range(20)
            ]
            # Real Workday CXS often omits total (returns 0) on offset > 0.
            return httpx.Response(200, json={"total": 145 if offset == 0 else 0, "jobPostings": rows})
        return httpx.Response(200, json={"total": 0, "jobPostings": []})

    result, = run_poll([board], response)
    assert result["ok"]
    assert result["complete"] is False
    assert WORKDAY_MAX_PAGES == 5
    assert [off for s, off in requests if s == "intern"] == [0, 20, 40, 60, 80]
    assert len(result["postings"]) == 100


def test_workday_within_five_pages_with_consistent_counts_is_complete():
    board = Board("NVIDIA", "workday", "nvidia", "wd5", "NVIDIAExternalCareerSite")

    def response(request):
        query = json.loads(request.content)
        search, offset = query["searchText"], query["offset"]
        if search == "intern":
            remaining = max(0, 45 - offset)
            count = min(20, remaining)
            rows = [
                {"title": f"Software Intern {offset + i}", "externalPath": f"/job/Santa-Clara/Intern_R{offset + i}"}
                for i in range(count)
            ]
            return httpx.Response(200, json={"total": 45 if offset == 0 else 0, "jobPostings": rows})
        return httpx.Response(200, json={"total": 0, "jobPostings": []})

    result, = run_poll([board], response)
    assert result["ok"]
    assert result["complete"] is True
    assert len(result["postings"]) == 45


def test_smartrecruiters_fetches_all_pages():
    case = CASES["smartrecruiters"]
    offsets = []

    def response(request):
        offset = int(request.url.params["offset"])
        offsets.append(offset)
        rows = [{"name": "Business Manager"}] * 100 if offset == 0 else case["payload"]["content"]
        return httpx.Response(200, json={"totalFound": 101, "content": rows})

    result, = run_poll([Board(*case["board"])], response)
    assert result["ok"]
    assert len(result["postings"]) == 1
    assert offsets == [0, 100]


def test_workable_fetches_cursor():
    case = CASES["workable"]
    cursors = []

    def response(request):
        cursor = json.loads(request.content).get("token")
        cursors.append(cursor)
        if cursor is None:
            return httpx.Response(200, json={"total": 2, "nextPage": "opaque", "results": [{"title": "Manager"}]})
        return httpx.Response(200, json=case["payload"])

    result, = run_poll([Board(*case["board"])], response)
    assert result["ok"]
    assert len(result["postings"]) == 1
    assert cursors == [None, "opaque"]


@pytest.mark.parametrize("retry_status", [429, 503])
def test_retries_http_errors_and_honors_retry_after(retry_status):
    board = Board(*CASES["greenhouse"]["board"])
    codes = iter([retry_status, 200])

    def response(_):
        status = next(codes)
        return httpx.Response(status, headers={"Retry-After": "0"}, json={"jobs": []})

    result, = run_poll([board], response)
    assert result["ok"]
    assert result["statuses"] == [retry_status, 200]


def test_long_retry_after_defers_other_requests_to_same_host():
    boards = [Board(str(index), "greenhouse", str(index)) for index in range(2)]
    header = {"Retry-After": str(MAX_RETRY_WAIT + 60)}
    results = run_poll(boards, lambda _: httpx.Response(429, headers=header))
    assert not any(result["ok"] for result in results)
    assert [result["statuses"] for result in results] == [[429], []]
    assert "deferred" in results[1]["error"]


def test_network_enforces_four_calls_per_host():
    active = 0
    peak = 0

    async def response(_):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.001)
        active -= 1
        return httpx.Response(200, json={"jobs": []})

    boards = [Board(str(index), "greenhouse", str(index)) for index in range(12)]
    results = run_poll(boards, response)
    assert all(result["ok"] for result in results)
    assert [result["board"] for result in results] == [board.key for board in boards]
    assert peak == 4


def test_workday_posted_on_relative_dates_and_null_for_30_plus():
    obs = datetime(2026, 12, 16, 9, 0, tzinfo=timezone.utc)
    assert parse_workday_posted_on("Posted Today", observed_at=obs) == "2026-12-16"
    assert parse_workday_posted_on("Posted Yesterday", observed_at=obs) == "2026-12-15"
    assert parse_workday_posted_on("Posted 1 Day Ago", observed_at=obs) == "2026-12-15"
    assert parse_workday_posted_on("Posted 23 Days Ago", observed_at=obs) == "2026-11-23"
    assert parse_workday_posted_on("Posted 30+ Days Ago", observed_at=obs) is None
    assert parse_workday_posted_on("", observed_at=obs) is None
    assert parse_workday_posted_on(None, observed_at=obs) is None

    board = Board("NVIDIA", "workday", "nvidia", "wd5", "NVIDIAExternalCareerSite")
    payload = {
        "total": 2,
        "jobPostings": [
            {
                "title": "Software Intern",
                "externalPath": "/job/Santa-Clara/Software-Intern_JR1",
                "locationsText": "Santa Clara, CA",
                "postedOn": "Posted 30+ Days Ago",
            },
            {
                "title": "AI Intern",
                "externalPath": "/job/Santa-Clara/AI-Intern_JR2",
                "locationsText": "Santa Clara, CA",
                "postedOn": "Posted Yesterday",
            },
        ],
    }

    def handler(request):
        q = json.loads(request.content)
        if q["searchText"] == "intern":
            return httpx.Response(200, json=payload)
        return httpx.Response(200, json={"total": 0, "jobPostings": []})

    result, = run_poll([board], handler, observed_at=obs)
    by_id = {p["id"]: p for p in result["postings"]}
    assert by_id[f"{board.key}:JR1"]["ats_published_at"] is None
    assert by_id[f"{board.key}:JR2"]["ats_published_at"] == "2026-12-15"


def test_workday_deep_sweep_covers_1121_row_tenant_and_never_accrues_misses():
    assert WORKDAY_DEEP_PAGES_PER_RUN == 10
    board = Board("NVIDIA", "workday", "nvidia", "wd5", "NVIDIAExternalCareerSite")
    total_rows = 1121
    all_rows = [
        {
            "title": f"Software Engineering Intern #{i}",
            "externalPath": f"/job/Santa-Clara/SWE-Intern_JR{i:04d}",
            "locationsText": "Santa Clara, CA",
            "postedOn": "Posted 7 Days Ago",
        }
        for i in range(total_rows)
    ]

    offsets_per_run = []

    def make_handler(run_offsets):
        def handler(request):
            query = json.loads(request.content)
            search, offset = query["searchText"], query["offset"]
            if search == "co-op":
                return httpx.Response(200, json={"total": 0, "jobPostings": []})
            run_offsets.append(offset)
            chunk = all_rows[offset : offset + 20]
            return httpx.Response(200, json={"total": total_rows if offset == 0 else 0, "jobPostings": chunk})

        return handler

    state = empty_state()
    for run_idx in range(7):
        run_offsets = []
        cursors = extract_deep_cursors(state)
        results = run_poll([board], make_handler(run_offsets), deep_cursors=cursors)
        offsets_per_run.append(run_offsets)
        assert results[0]["ok"] is True
        assert results[0]["complete"] is False
        state = apply_poll(state, results, observed_at=f"2026-12-16T10:{run_idx:02d}:00Z")

    # Run 0 reads first 5 pages (0..80); runs 1..5 read 5 + 10 deep pages; run 6 reads 5 + 2 final pages (1100, 1120).
    assert offsets_per_run[0] == [0, 20, 40, 60, 80]
    assert offsets_per_run[1] == [0, 20, 40, 60, 80, 100, 120, 140, 160, 180, 200, 220, 240, 260, 280]
    assert offsets_per_run[6] == [0, 20, 40, 60, 80, 1100, 1120]
    assert len(state["postings"]) == total_rows
    # Cursor wraps back to 100 after reaching the end.
    assert state["boards"][board.key]["deep_cursors"] == {"intern": 100}
    # Incomplete board never accrues misses or closes any posting.
    assert all(rec["missing_count"] == 0 and rec["closed_at"] is None for rec in state["postings"].values())


def test_workday_facet_narrowing_reduces_1121_to_240_interns():
    board = Board("NVIDIA", "workday", "nvidia", "wd5", "NVIDIAExternalCareerSite")
    intern_facet_id = "0c40f6bd1d8f10adf6dae42e46d44a17"
    facets = [
        {
            "facetParameter": "jobFamilyGroup",
            "descriptor": "Job Category",
            "values": [
                {"descriptor": "Engineering", "id": "eng-id", "count": 439},
                {"descriptor": "Univ Employment", "id": "univ-id", "count": 240},
            ],
        },
        {
            "facetParameter": "workerSubType",
            "descriptor": "Job Type",
            "values": [
                {"descriptor": "Regular Employee", "id": "reg-id", "count": 772},
                {"descriptor": "Intern (Fixed Term)", "id": intern_facet_id, "count": 240},
            ],
        },
    ]
    assert detect_workday_intern_facets({"facets": facets}, 1121) == {"workerSubType": [intern_facet_id]}

    intern_rows = [
        {
            "title": f"GPU Intern {i}",
            "externalPath": f"/job/Santa-Clara/GPU-Intern_JR{i:04d}",
            "locationsText": "Santa Clara, CA",
            "postedOn": "Posted 5 Days Ago",
        }
        for i in range(240)
    ]
    applied_seen = []

    def handler(request):
        q = json.loads(request.content)
        search, offset, applied = q["searchText"], q["offset"], q.get("appliedFacets") or {}
        if search == "co-op":
            return httpx.Response(200, json={"total": 0, "jobPostings": []})
        applied_seen.append((offset, applied))
        if applied.get("workerSubType") == [intern_facet_id]:
            chunk = intern_rows[offset : offset + 20]
            return httpx.Response(200, json={"total": 240 if offset == 0 else 0, "jobPostings": chunk})
        # Unfiltered query reports 1,121 with facets.
        return httpx.Response(200, json={"total": 1121, "jobPostings": intern_rows[:20], "facets": facets})

    # Run 1 narrows 1,121 -> 240, fetches 100.
    state = empty_state()
    r1 = run_poll([board], handler, deep_cursors=extract_deep_cursors(state))
    assert r1[0]["ok"] is True
    assert r1[0]["complete"] is False
    assert len(r1[0]["postings"]) == 100
    assert any(applied == {"workerSubType": [intern_facet_id]} for _, applied in applied_seen)
    state = apply_poll(state, r1, observed_at="2026-12-16T10:00:00Z")

    # Run 2 deep-sweeps offsets 100..220 (7 pages) -> all 240 covered in 2 runs!
    r2 = run_poll([board], handler, deep_cursors=extract_deep_cursors(state))
    state = apply_poll(state, r2, observed_at="2026-12-16T10:10:00Z")
    assert len(state["postings"]) == 240
    assert state["boards"][board.key]["complete"] is False
    assert state["boards"][board.key]["deep_cursors"] == {"intern": 100}


def test_workday_deep_sweep_enforces_concurrency_one_and_preserves_first_pages_on_error():
    board = Board("NVIDIA", "workday", "nvidia", "wd5", "NVIDIAExternalCareerSite")
    deep_active = 0
    deep_peak = 0

    async def handler(request):
        nonlocal deep_active, deep_peak
        q = json.loads(request.content)
        search, offset = q["searchText"], q["offset"]
        if search == "co-op":
            return httpx.Response(200, json={"total": 0, "jobPostings": []})
        if offset >= 100:
            deep_active += 1
            deep_peak = max(deep_peak, deep_active)
            await asyncio.sleep(0.001)
            deep_active -= 1
            if offset == 140:
                return httpx.Response(429, headers={"Retry-After": str(MAX_RETRY_WAIT + 60)})
        rows = [
            {
                "title": f"Software Intern {offset + i}",
                "externalPath": f"/job/Santa-Clara/Intern_JR{offset + i}",
                "postedOn": "Posted Today",
            }
            for i in range(20)
        ]
        return httpx.Response(200, json={"total": 500 if offset == 0 else 0, "jobPostings": rows})

    result, = run_poll([board], handler, deep_cursors={board.key: {"intern": 100}})
    assert result["ok"] is True
    assert result["complete"] is False
    assert deep_peak == 1
    # Kept first 100 rows + deep pages 100 and 120 (40 rows), stopped cleanly at 140 and saved cursor=140.
    assert len(result["postings"]) == 140
    assert result["deep_cursors"] == {"intern": 140}


def test_workday_cluster_cooldown_after_429_delays_other_tenants_on_same_cluster(monkeypatch):
    monkeypatch.setattr(poll_mod, "WORKDAY_CLUSTER_MIN_GAP", 0.01)
    alpha = Board("Alpha", "workday", "alpha", "wd5", "External")
    beta = Board("Beta", "workday", "beta", "wd5", "External")
    gamma = Board("Gamma", "workday", "gamma", "wd1", "External")

    events = []
    alpha_429_sent = False

    def handler(request):
        nonlocal alpha_429_sent
        loop_t = asyncio.get_running_loop().time()
        host = request.url.host
        events.append((host, loop_t))
        if host.startswith("alpha.") and not alpha_429_sent:
            alpha_429_sent = True
            return httpx.Response(429, headers={"Retry-After": "0.25"})
        return httpx.Response(200, json={"total": 0, "jobPostings": []})

    results = run_poll([alpha, beta, gamma], handler)
    assert all(r["ok"] for r in results)

    alpha_first = next(t for h, t in events if h.startswith("alpha."))
    beta_first = next(t for h, t in events if h.startswith("beta."))
    gamma_first = next(t for h, t in events if h.startswith("gamma."))
    # Beta on wd5 must wait for alpha's 0.25s cluster cooldown; gamma on wd1 is unaffected.
    assert beta_first - alpha_first >= 0.20
    assert gamma_first - alpha_first < 0.15

    # Long Retry-After on alpha.wd5 must defer beta.wd5 immediately without sending any request to beta.
    long_header = {"Retry-After": str(MAX_RETRY_WAIT + 60)}
    deferred_results = run_poll([alpha, beta], lambda _: httpx.Response(429, headers=long_header))
    assert not any(r["ok"] for r in deferred_results)
    assert deferred_results[0]["statuses"] == [429]
    assert deferred_results[1]["statuses"] == []
    assert "deferred" in deferred_results[1]["error"]


def test_workday_cluster_min_gap_and_concurrency_limit(monkeypatch):
    monkeypatch.setattr(poll_mod, "WORKDAY_CLUSTER_MIN_GAP", 0.05)
    alpha = Board("Alpha", "workday", "alpha", "wd5", "External")
    beta = Board("Beta", "workday", "beta", "wd5", "External")

    active = 0
    peak = 0
    starts = []

    async def handler(_):
        nonlocal active, peak
        starts.append(asyncio.get_running_loop().time())
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return httpx.Response(200, json={"total": 0, "jobPostings": []})

    results = run_poll([alpha, beta], handler)
    assert all(r["ok"] for r in results)
    assert peak <= WORKDAY_CLUSTER_CONCURRENCY
    assert len(starts) == 4
    for prev, nxt in zip(starts, starts[1:]):
        assert nxt - prev >= 0.04


def test_workday_429_retry_count_and_non_workday_unchanged(monkeypatch):
    monkeypatch.setattr(poll_mod, "WORKDAY_CLUSTER_MIN_GAP", 0.0)
    wd_board = Board("Alpha", "workday", "alpha", "wd5", "External")
    gh_board = Board("Acme", "greenhouse", "acme")

    # Workday 429 exhausts after WORKDAY_429_RETRIES (4 retries = 5 attempts).
    r_exhaust, = run_poll([wd_board], lambda _: httpx.Response(429, headers={"Retry-After": "0"}))
    assert not r_exhaust["ok"]
    assert r_exhaust["statuses"] == [429] * (WORKDAY_429_RETRIES + 1)
    assert len(r_exhaust["statuses"]) == 5
    assert "retry budget exhausted" in r_exhaust["error"]

    # Workday 429 succeeds on the 4th retry (5th attempt).
    wd_codes = iter([429, 429, 429, 429, 200, 200])
    r_recover, = run_poll(
        [wd_board],
        lambda _: httpx.Response(next(wd_codes), headers={"Retry-After": "0"}, json={"total": 0, "jobPostings": []}),
    )
    assert r_recover["ok"]
    assert r_recover["statuses"] == [429, 429, 429, 429, 200, 200]

    # Workday 503 still uses RETRIES (2 retries = 3 attempts).
    r_503, = run_poll([wd_board], lambda _: httpx.Response(503, headers={"Retry-After": "0"}))
    assert not r_503["ok"]
    assert r_503["statuses"] == [503] * (RETRIES + 1)

    # Non-Workday 429 still uses RETRIES (2 retries = 3 attempts).
    r_gh, = run_poll([gh_board], lambda _: httpx.Response(429, headers={"Retry-After": "0"}))
    assert not r_gh["ok"]
    assert r_gh["statuses"] == [429] * (RETRIES + 1)

    # Exponential backoff without Retry-After starts around WORKDAY_429_BACKOFF_BASE and caps at MAX_RETRY_WAIT.
    d0 = retry_delay(None, 0, base=WORKDAY_429_BACKOFF_BASE, cap=MAX_RETRY_WAIT)
    d1 = retry_delay(None, 1, base=WORKDAY_429_BACKOFF_BASE, cap=MAX_RETRY_WAIT)
    d_cap = retry_delay(None, 10, base=WORKDAY_429_BACKOFF_BASE, cap=MAX_RETRY_WAIT)
    assert WORKDAY_429_BACKOFF_BASE <= d0 <= WORKDAY_429_BACKOFF_BASE + 1.0
    assert WORKDAY_429_BACKOFF_BASE * 2 <= d1 <= WORKDAY_429_BACKOFF_BASE * 2 + 1.0
    assert d_cap == MAX_RETRY_WAIT


def test_time_budget_stops_new_requests_and_fails_board_cleanly():
    import asyncio

    import httpx

    from internharness import poll as poll_module

    calls = []

    def handler(request):
        calls.append(request.url)
        return httpx.Response(429, headers={"Retry-After": "5"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            network = poll_module.Network(client, workday_min_gap=0, time_budget=0.2)
            statuses = []
            loop = asyncio.get_running_loop()
            start = loop.time()
            try:
                await network.request("GET", "https://acme.wd5.myworkdayjobs.com/x", None, statuses)
            except poll_module.PollError as error:
                return str(error), loop.time() - start, statuses
            raise AssertionError("expected PollError")

    message, elapsed, statuses = asyncio.run(run())
    assert "time budget exhausted" in message
    assert elapsed < 1.0
    assert statuses == [429]
    assert len(calls) == 1


def test_no_time_budget_keeps_previous_behavior():
    import httpx

    from internharness import poll as poll_module

    network = poll_module.Network(httpx.AsyncClient(), workday_min_gap=0)
    assert network.time_budget is None
