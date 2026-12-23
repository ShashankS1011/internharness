"""Tests for description fetching, caching, host budgets, and incomplete-board detail closures."""

import asyncio

import httpx

from internharness.enrich import DETAIL_BUDGET_PER_HOST, build_workday_backlog, enrich_state, load_cache, save_cache, sha256_text
from internharness.state import apply_poll, empty_state


def _posting(board: str, ats: str, suffix: str, title: str, url: str, updated: str | None = None):
    return {
        "id": f"{board}:{suffix}",
        "company": "ExampleCo",
        "title": title,
        "location": "San Francisco, CA",
        "url": url,
        "ats": ats,
        "ats_published_at": "2026-12-10T00:00:00Z",
        "ats_updated_at": updated,
        "term_guess": None,
        "role_family": "CS",
        "us_flag": "US",
    }


def _poll_result(board: str, ats: str, postings: list[dict], *, complete: bool = True):
    return {
        "board": board,
        "ats": ats,
        "ok": True,
        "complete": complete,
        "postings": postings,
        "requests": 1,
    }


def test_cheapest_endpoints_and_incremental_caching_across_all_six_ats(tmp_path):
    gh_board = "greenhouse:acme"
    lv_board = "lever:beta"
    ab_board = "ashby:gamma"
    sr_board = "smartrecruiters:DeltaCorp"
    wk_board = "workable:epsilon"
    wd_board = "workday:nvidia/wd5/nvidiaexternalcareersite"

    gh1 = _posting(gh_board, "greenhouse", "101", "Summer 2027 SWE Intern", "https://boards.greenhouse.io/acme/jobs/101")
    gh2 = _posting(gh_board, "greenhouse", "102", "Summer 2027 Data Intern", "https://boards.greenhouse.io/acme/jobs/102")
    lv1 = _posting(lv_board, "lever", "abc", "ML Intern", "https://jobs.lever.co/beta/abc")
    ab1 = _posting(ab_board, "ashby", "def", "Systems Intern", "https://jobs.ashbyhq.com/gamma/def")
    sr1 = _posting(sr_board.lower(), "smartrecruiters", "uuid-1", "Embedded Intern", "https://jobs.smartrecruiters.com/DeltaCorp/7440001")
    wk1 = _posting(wk_board, "workable", "SHORT1", "Security Intern", "https://apply.workable.com/epsilon/j/SHORT1")
    wd1 = _posting(
        wd_board,
        "workday",
        "JR100",
        "AI Research Intern",
        "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite/job/Santa-Clara/AI-Intern_JR100",
    )

    state = apply_poll(
        empty_state(),
        [
            _poll_result(gh_board, "greenhouse", [gh1, gh2]),
            _poll_result(lv_board, "lever", [lv1]),
            _poll_result(ab_board, "ashby", [ab1]),
            _poll_result(sr_board.lower(), "smartrecruiters", [sr1]),
            _poll_result(wk_board, "workable", [wk1]),
            _poll_result(wd_board, "workday", [wd1], complete=False),
        ],
        observed_at="2026-12-16T10:00:00Z",
    )

    urls_hit = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        urls_hit.append(url)
        if url == "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true":
            return httpx.Response(200, json={
                "jobs": [
                    {"id": 101, "content": "&lt;p&gt;US citizenship required. Pursuing a Bachelor's degree.&lt;/p&gt;"},
                    {"id": 102, "content": "<p>Work visa sponsorship is not available for this role.</p>"},
                ]
            })
        if url == "https://api.lever.co/v0/postings/beta?mode=json":
            return httpx.Response(200, json=[
                {
                    "id": "abc",
                    "descriptionPlain": "Join our Summer 2027 internship.",
                    "lists": [{"text": "Qualifications", "content": "<li>Currently pursuing a Master's or PhD degree.</li>"}],
                    "additionalPlain": "This is a hybrid role.",
                }
            ])
        if url == "https://api.ashbyhq.com/posting-api/job-board/gamma":
            return httpx.Response(200, json={
                "jobs": [
                    {
                        "id": "def",
                        "jobUrl": "https://jobs.ashbyhq.com/gamma/def",
                        "descriptionPlain": "Visa sponsorship is available for this position. Graduating in 2027 or 2028.",
                    }
                ]
            })
        if url == "https://api.smartrecruiters.com/v1/companies/DeltaCorp/postings/7440001":
            return httpx.Response(200, json={
                "active": True,
                "jobAd": {
                    "sections": {
                        "qualifications": {"title": "Qualifications", "text": "<p>Unrestricted permanent US work authorization.</p>"}
                    }
                },
            })
        if url == "https://apply.workable.com/api/v2/accounts/epsilon/jobs/SHORT1":
            return httpx.Response(200, json={
                "description": "<p>This is a fully remote internship.</p>",
                "requirements": "<p>Pursuing a Bachelor's degree in Computer Science.</p>",
            })
        if url == "https://nvidia.wd5.myworkdayjobs.com/wday/cxs/nvidia/NVIDIAExternalCareerSite/job/Santa-Clara/AI-Intern_JR100":
            return httpx.Response(200, json={
                "jobPostingInfo": {
                    "jobDescription": "<p>Spring 2027 internship. We will not sponsor visas.</p>",
                    "canApply": True,
                }
            })
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    state, cache, summary = asyncio.run(
        enrich_state(state, {}, observed_at="2026-12-16T10:05:00Z", transport=transport)
    )

    # 2 Greenhouse postings fetched with ONE ?content=true board request -> 6 total requests for 7 postings!
    assert summary["requests"] == 6
    assert summary["fetched"] == 7
    assert summary["tagged"] == 7
    assert summary["errors"] == 0
    assert "https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true" in urls_hit
    assert "https://nvidia.wd5.myworkdayjobs.com/wday/cxs/nvidia/NVIDIAExternalCareerSite/job/Santa-Clara/AI-Intern_JR100" in urls_hit

    assert state["postings"][gh1["id"]]["tags"]["citizenship"]["v"] == "required"
    assert state["postings"][gh1["id"]]["tags"]["degree"]["v"] == ["bachelors"]
    assert state["postings"][gh2["id"]]["tags"]["sponsorship"]["v"] == "not_offered"
    assert state["postings"][lv1["id"]]["tags"]["degree"]["v"] == ["masters", "phd"]
    assert state["postings"][lv1["id"]]["tags"]["work_mode"]["v"] == "hybrid"
    assert state["postings"][ab1["id"]]["tags"]["sponsorship"]["v"] == "offered"
    assert state["postings"][ab1["id"]]["tags"]["class_years"]["v"] == [2027, 2028]
    assert state["postings"][sr1["id"]]["tags"]["sponsorship"]["v"] == "not_offered"
    assert state["postings"][wk1["id"]]["tags"]["work_mode"]["v"] == "remote"
    assert state["postings"][wd1["id"]]["tags"]["term"]["v"] == "spring_2027"
    assert state["postings"][wd1["id"]]["tags"]["sponsorship"]["v"] == "not_offered"
    assert all(rec["tag_status"] == "rules" for rec in state["postings"].values())

    # Round-trip cache persistence (.jsonl.gz) with deterministic output bytes.
    cache_path = tmp_path / "state" / "descriptions.jsonl.gz"
    save_cache(cache_path, cache)
    first_bytes = cache_path.read_bytes()
    reloaded = load_cache(cache_path)
    assert reloaded == cache
    save_cache(cache_path, reloaded)
    assert cache_path.read_bytes() == first_bytes

    # Re-running enrich with unchanged listings makes ZERO HTTP requests!
    urls_hit.clear()
    state2, cache2, summary2 = asyncio.run(
        enrich_state(state, reloaded, observed_at="2026-12-16T10:15:00Z", transport=transport)
    )
    assert summary2["requests"] == 0
    assert urls_hit == []

    # Changing one listing's updated_at triggers fetching ONLY that board/posting.
    gh1_updated = gh1 | {"ats_updated_at": "2026-12-16T11:00:00Z"}
    state3 = apply_poll(
        state2,
        [_poll_result(gh_board, "greenhouse", [gh1_updated, gh2])],
        observed_at="2026-12-16T11:00:00Z",
    )
    urls_hit.clear()
    _, _, summary3 = asyncio.run(
        enrich_state(state3, cache2, observed_at="2026-12-16T11:05:00Z", transport=transport)
    )
    assert summary3["requests"] == 1
    assert urls_hit == ["https://boards-api.greenhouse.io/v1/boards/acme/jobs?content=true"]


def test_direct_workday_detail_failures_leave_postings_open():
    wd_board = "workday:adobe/wd5/external_experienced"
    p_gone_404 = _posting(
        wd_board, "workday", "R404", "Intern 404",
        "https://adobe.wd5.myworkdayjobs.com/external_experienced/job/SJ/Intern_R404",
    )
    p_gone_msg = _posting(
        wd_board, "workday", "RMSG", "Intern Unavailable",
        "https://adobe.wd5.myworkdayjobs.com/external_experienced/job/SJ/Intern_RMSG",
    )
    p_still_open = _posting(
        wd_board, "workday", "ROPEN", "Intern Open",
        "https://adobe.wd5.myworkdayjobs.com/external_experienced/job/SJ/Intern_ROPEN",
    )
    p_transient = _posting(
        wd_board, "workday", "R503", "Intern Transient",
        "https://adobe.wd5.myworkdayjobs.com/external_experienced/job/SJ/Intern_R503",
    )
    p_seen = _posting(
        wd_board, "workday", "RSEEN", "Intern Seen",
        "https://adobe.wd5.myworkdayjobs.com/external_experienced/job/SJ/Intern_RSEEN",
    )

    state = apply_poll(
        empty_state(),
        [_poll_result(wd_board, "workday", [p_gone_404, p_gone_msg, p_still_open, p_transient, p_seen], complete=False)],
        observed_at="2026-12-16T10:00:00Z",
    )
    # Next incomplete poll only sees p_seen; none of the unseen postings get missing_count incremented.
    state = apply_poll(
        state,
        [_poll_result(wd_board, "workday", [p_seen], complete=False)],
        observed_at="2026-12-16T10:10:00Z",
    )
    assert all(rec["missing_count"] == 0 and rec["closed_at"] is None for rec in state["postings"].values())

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("R404"):
            return httpx.Response(404)
        if path.endswith("RMSG"):
            return httpx.Response(200, json={"errorCode": "JOB_NOT_FOUND", "message": "This job is no longer available."})
        if path.endswith("R503"):
            return httpx.Response(503, headers={"Retry-After": "0"})
        return httpx.Response(200, json={"jobPostingInfo": {"jobDescription": "<p>Summer 2027 intern.</p>", "canApply": True}})

    state, _, summary = asyncio.run(
        enrich_state(state, {}, observed_at="2026-12-16T10:15:00Z", transport=httpx.MockTransport(handler))
    )
    assert summary["closed_by_detail"] == 0
    assert all(rec["closed_at"] is None for rec in state["postings"].values())


def test_workday_detail_ingests_before_enrich_stale_sweep_and_ignores_closed_postings():
    board = "workday:acme"
    open_job, closed_job = [
        _posting(board, "workday", suffix, "Intern", f"https://example.test/jobs/{suffix}")
        for suffix in ("open", "closed")
    ]
    state = apply_poll(
        empty_state(), [_poll_result(board, "workday", [open_job, closed_job], complete=False)],
        observed_at="2026-11-26T08:00:00Z",
    )
    observation = "2026-12-17T07:59:00Z"
    state = apply_poll(
        state, [_poll_result(board, "workday", [], complete=False)], observed_at=observation,
    )
    closed_id = closed_job["id"]
    state["postings"][closed_id]["closed_at"] = observation
    details = {
        pid: {"outcome": "ok", "text": "Requires Python", "observed_at": observation,
              "listing_hash": rec["listing_hash"]}
        for pid, rec in state["postings"].items()
    }
    cutoff = "2026-12-17T08:00:00Z"
    state, cache, summary = asyncio.run(
        enrich_state(state, {}, observed_at=cutoff, workday_details=details)
    )
    assert set(cache) == {open_job["id"]}
    assert state["postings"][open_job["id"]]["closed_at"] == cutoff
    assert state["postings"][closed_id]["closed_at"] == observation
    assert summary["closed_stale"] == summary["fetched"] == 1
    assert summary["closed_by_detail"] == 0


def test_workday_backlog_rotates_failures_and_stops_after_five(tmp_path):
    registry = tmp_path / "registry.csv"
    registry.write_text(
        "company,ats,token/tenant+site,source,verified_ok\nAcme,workday,acme/wd5/Careers,curated,true\n"
    )
    board = "workday:acme/wd5/careers"
    jobs = [
        _posting(board, "workday", f"{i:02}", f"Engineering Role {i:02} Intern", f"https://acme.wd5.myworkdayjobs.com/Careers/job/{i}")
        for i in range(4)
    ]
    winner = jobs[-1]["id"]
    row = _poll_result(board, "workday", jobs, complete=False)
    state = apply_poll(empty_state(), [row], observed_at="2026-12-17T07:00:00Z")
    cache = {}
    for tick in range(5):
        backlog = build_workday_backlog(state, cache, registry_path=registry)
        observed = f"2026-12-17T07:{tick + 1:02}:00Z"
        state = apply_poll(state, [row], observed_at=observed)
        details = {
            item["id"]: {"outcome": "failed", "observed_at": observed, "listing_hash": item["listing_hash"]}
            for item in backlog
        }
        if tick == 1 and winner in details:
            details[winner].update(outcome="ok", text="Requires Python")
        state, cache, _ = asyncio.run(
            enrich_state(state, cache, observed_at=observed, workday_details=details)
        )
        if tick == 0:
            replayed, _, _ = asyncio.run(
                enrich_state(state, cache, observed_at=observed, workday_details=details)
            )
            assert replayed["postings"] == state["postings"]
    assert set(cache) == {winner}
    for job in jobs[:-1]:
        rec = state["postings"][job["id"]]
        assert rec["detail_attempts"] == 5 and rec["closed_at"] is None
    assert build_workday_backlog(state, cache, registry_path=registry) == []


def test_host_budget_and_oldest_first_backlog_carryover():
    assert DETAIL_BUDGET_PER_HOST == 150
    wd_board = "workday:nvidia/wd5/nvidiaexternalcareersite"
    rows = [
        _posting(
            wd_board, "workday", f"R{i}", f"Intern {i}",
            f"https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite/job/SC/Intern_R{i}",
        )
        for i in range(5)
    ]
    state = empty_state()
    for i, row in enumerate(rows):
        state = apply_poll(
            state,
            [_poll_result(wd_board, "workday", rows[: i + 1], complete=False)],
            observed_at=f"2026-12-16T10:0{i}:00Z",
        )

    fetched_order = []

    def handler(request: httpx.Request) -> httpx.Response:
        fetched_order.append(request.url.path.rsplit("_", 1)[-1])
        return httpx.Response(200, json={"jobPostingInfo": {"jobDescription": "<p>Summer 2027.</p>"}})

    transport = httpx.MockTransport(handler)
    # Run 1 with budget=2 fetches oldest 2 (R0, R1), leaves 3 in backlog.
    state, cache, s1 = asyncio.run(
        enrich_state(state, {}, observed_at="2026-12-16T10:10:00Z", budget_per_host=2, transport=transport)
    )
    assert s1["requests"] == 2
    assert s1["backlog_remaining"] == 3
    assert set(fetched_order) == {"R0", "R1"}

    # Run 2 with budget=2 fetches next oldest 2 (R2, R3), leaves 1 in backlog.
    fetched_order.clear()
    state, cache, s2 = asyncio.run(
        enrich_state(state, cache, observed_at="2026-12-16T10:20:00Z", budget_per_host=2, transport=transport)
    )
    assert s2["requests"] == 2
    assert s2["backlog_remaining"] == 1
    assert set(fetched_order) == {"R2", "R3"}

    # Run 3 finishes R4.
    fetched_order.clear()
    state, cache, s3 = asyncio.run(
        enrich_state(state, cache, observed_at="2026-12-16T10:30:00Z", budget_per_host=2, transport=transport)
    )
    assert s3["requests"] == 1
    assert s3["backlog_remaining"] == 0
    assert fetched_order == ["R4"]


def test_workday_detail_start_date_sets_ats_published_at_and_survives_repolls():
    wd_board = "workday:nvidia/wd5/nvidiaexternalcareersite"
    wd_row = _posting(
        wd_board,
        "workday",
        "JR2027176",
        "DFT Intern - 2027",
        "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite/job/China-Shanghai/DFT-Intern---2027_JR2027176",
    ) | {"ats_published_at": None}

    state = apply_poll(
        empty_state(),
        [_poll_result(wd_board, "workday", [wd_row], complete=False)],
        observed_at="2026-12-16T10:00:00Z",
    )
    assert state["postings"][wd_row["id"]]["posting"]["ats_published_at"] is None

    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "jobPostingInfo": {
                "title": "DFT Intern - 2027",
                "jobDescription": "<p>Pursuing MS/PhD in EE.</p>",
                "postedOn": "Posted 30+ Days Ago",
                "startDate": "2026-10-13",
                "canApply": True,
            }
        })

    transport = httpx.MockTransport(handler)
    state, cache, s1 = asyncio.run(
        enrich_state(state, {}, observed_at="2026-12-16T10:05:00Z", transport=transport)
    )
    assert s1["requests"] == 1
    assert state["postings"][wd_row["id"]]["posting"]["ats_published_at"] == "2026-10-13"
    assert state["postings"][wd_row["id"]]["detail_published_at"] == "2026-10-13"

    # Re-polling the list with "Posted 30+ Days Ago" (ats_published_at=None) preserves startDate
    # and does NOT trigger redundant detail re-fetches!
    state = apply_poll(
        state,
        [_poll_result(wd_board, "workday", [wd_row], complete=False)],
        observed_at="2026-12-16T10:15:00Z",
    )
    assert state["postings"][wd_row["id"]]["posting"]["ats_published_at"] == "2026-10-13"

    _, _, s2 = asyncio.run(
        enrich_state(state, cache, observed_at="2026-12-16T10:20:00Z", transport=transport)
    )
    assert s2["requests"] == 0


def test_enrich_skips_workday_rechecks_and_prunes_old_closed_cache():
    wd_board = "workday:nvidia/wd5/nvidiaexternalcareersite"
    p1 = _posting(
        wd_board, "workday", "JR1", "Software Intern",
        "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite/job/SC/Intern_JR1",
    )
    p2 = _posting(
        wd_board, "workday", "JR2", "Data Intern",
        "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite/job/SC/Intern_JR2",
    )
    state = apply_poll(
        empty_state(),
        [_poll_result(wd_board, "workday", [p1], complete=False)],
        observed_at="2026-12-16T08:00:00Z",
    )
    # Seed a >90d closed posting in state + cache to verify cache pruning.
    state["postings"]["greenhouse:old:1"] = {
        "board": "greenhouse:old",
        "posting": _posting("greenhouse:old", "greenhouse", "1", "Old Intern", "https://boards.greenhouse.io/old/jobs/1"),
        "first_seen_at": "2026-01-01T00:00:00Z",
        "first_seen_exact": True,
        "last_seen_at": "2026-01-01T00:00:00Z",
        "missing_count": 2,
        "closed_at": "2026-06-01T00:00:00Z",
        "tags": {},
        "tag_status": "rules",
    }
    cache = {
        "greenhouse:old:1": {"id": "greenhouse:old:1", "sha256": "abc", "fetched_at": "2026-01-01T00:00:00Z", "text": "old"},
        "greenhouse:orphan:2": {"id": "greenhouse:orphan:2", "sha256": "def", "fetched_at": "2026-01-01T00:00:00Z", "text": "orphan"},
    }
    transport = httpx.MockTransport(
        lambda _: httpx.Response(200, json={"jobPostingInfo": {"jobDescription": "<p>Open.</p>", "canApply": True}})
    )
    state, cache, s1 = asyncio.run(
        enrich_state(state, cache, observed_at="2026-12-16T08:05:00Z", transport=transport)
    )
    assert s1["requests"] == 1
    assert "greenhouse:old:1" not in cache
    assert "greenhouse:orphan:2" not in cache
    assert p1["id"] in cache

    # The next incomplete poll only sees p2.
    state = apply_poll(
        state,
        [_poll_result(wd_board, "workday", [p2], complete=False)],
        observed_at="2026-12-16T08:15:00Z",
    )
    state, cache, s2 = asyncio.run(
        enrich_state(state, cache, observed_at="2026-12-16T08:20:00Z", transport=transport)
    )
    assert s2["requests"] == 1

    # Neither cached Workday description needs a recheck after another poll.
    state = apply_poll(
        state,
        [_poll_result(wd_board, "workday", [p2], complete=False)],
        observed_at="2026-12-16T15:00:00Z",
    )
    state, cache, s3 = asyncio.run(
        enrich_state(state, cache, observed_at="2026-12-16T15:05:00Z", transport=transport)
    )
    assert s3["requests"] == 0


def test_fast_only_enrichment_leaves_stale_and_pending_workday_postings_untouched():
    wd = _posting("workday:acme", "workday", "1", "Software Intern", "https://example.com/wd/1")
    gh = _posting("greenhouse:acme", "greenhouse", "2", "Software Intern", "https://example.com/gh/2")
    state = apply_poll(
        empty_state(),
        [_poll_result("workday:acme", "workday", [wd]), _poll_result("greenhouse:acme", "greenhouse", [gh])],
        observed_at="2026-11-01T00:00:00Z",
    )
    fresh = _posting("workday:other", "workday", "3", "Data Intern", "https://example.com/wd/3")
    state = apply_poll(
        state, [_poll_result("workday:other", "workday", [fresh])], observed_at="2026-12-17T06:00:00Z",
    )

    def unexpected_request(request):
        raise AssertionError(f"Unexpected request: {request.url}")

    output, _, summary = asyncio.run(enrich_state(
        state, {}, observed_at="2026-12-17T07:00:00Z", skip_workday=True,
        transport=httpx.MockTransport(unexpected_request),
    ))
    assert output["postings"][wd["id"]] == state["postings"][wd["id"]]
    assert output["postings"][fresh["id"]] == state["postings"][fresh["id"]]
    assert output["postings"][gh["id"]]["closed_at"] == "2026-12-17T07:00:00Z"
    assert summary["closed_stale"] == 1
    assert summary["requests"] == 0


def test_scoped_workday_enrichment_prunes_and_retags_only_advanced_boards():
    advanced = "workday:advanced"
    untouched = "workday:untouched"
    fresh = _posting(advanced, "workday", "1", "Data Intern", "https://example.com/wd/1")
    stale = _posting(advanced, "workday", "2", "Data Intern", "https://example.com/wd/2")
    skipped = _posting(untouched, "workday", "3", "Data Intern", "https://example.com/wd/3")
    old = "2026-11-25T00:00:00Z"
    current = "2026-12-17T07:00:00Z"
    state = apply_poll(empty_state(), [
        _poll_result(advanced, "workday", [stale], complete=False),
        _poll_result(untouched, "workday", [skipped], complete=False),
    ], observed_at=old)
    state = apply_poll(
        state, [_poll_result(advanced, "workday", [fresh], complete=False)], observed_at="2026-12-15T00:00:00Z",
    )
    fresh_record = state["postings"][fresh["id"]]
    fresh_record["enriched_listing_hash"] = fresh_record["listing_hash"]
    text = "Build data pipelines."
    orphan_ids = [f"{advanced}:orphan", f"{untouched}:orphan"]
    cache = {pid: {"text": text, "sha256": sha256_text(text)} for pid in [fresh["id"], *orphan_ids]}

    output, new_cache, summary = asyncio.run(
        enrich_state(state, cache, observed_at=current, workday_boards={advanced}, max_requests=0)
    )
    assert output["postings"][fresh["id"]]["tag_status"] == "rules"
    assert "detail_checked_at" not in output["postings"][fresh["id"]]
    assert output["postings"][skipped["id"]] == state["postings"][skipped["id"]]
    assert output["postings"][stale["id"]]["closed_at"] == current
    assert set(new_cache) == {fresh["id"], orphan_ids[1]}
    assert summary["closed_stale"] == summary["tagged_from_cache"] == 1


def test_workday_backlog_priority_order_newest_first_and_grouping(tmp_path):
    registry = tmp_path / "registry.csv"
    registry.write_text(
        "company,ats,token/tenant+site,source,verified_ok\n"
        "CVS,workday,cvshealth/wd1/cvs_health_careers,curated,true\n"
        "Walmart,workday,walmart/wd504/walmartexternal,curated,true\n"
    )
    cvs = "workday:cvshealth/wd1/cvs_health_careers"
    wm = "workday:walmart/wd504/walmartexternal"

    other_new = {
        **_posting(cvs, "workday", "P1", "Pharmacy Intern", "https://cvshealth.wd1.myworkdayjobs.com/cvs_health_careers/job/P1"),
        "role_family": "Other",
        "ats_published_at": "2026-12-17",
    }
    other_dup = {
        **_posting(cvs, "workday", "P2", "Pharmacy Intern - Store 1042", "https://cvshealth.wd1.myworkdayjobs.com/cvs_health_careers/job/P2"),
        "role_family": "Other",
        "ats_published_at": "2026-12-15",
    }
    cs_old = {
        **_posting(cvs, "workday", "S1", "Software Engineering Intern", "https://cvshealth.wd1.myworkdayjobs.com/cvs_health_careers/job/S1"),
        "role_family": "CS",
        "ats_published_at": "2026-12-10",
    }
    ai_new = {
        **_posting(wm, "workday", "A1", "Machine Learning Intern", "https://walmart.wd504.myworkdayjobs.com/walmartexternal/job/A1"),
        "role_family": "AI/ML",
        "ats_published_at": "2026-12-16",
    }
    wm_pharm = {
        **_posting(wm, "workday", "WP1", "Pharmacy Intern", "https://walmart.wd504.myworkdayjobs.com/walmartexternal/job/WP1"),
        "role_family": "Other",
        "ats_published_at": "2026-12-16",
    }

    state = apply_poll(
        empty_state(),
        [
            _poll_result(cvs, "workday", [other_new, other_dup, cs_old], complete=False),
            _poll_result(wm, "workday", [ai_new, wm_pharm], complete=False),
        ],
        observed_at="2026-12-17T10:00:00Z",
    )
    backlog = build_workday_backlog(state, {}, registry_path=registry)
    ids = [item["id"] for item in backlog]

    # Target families first, newest first (AI/ML 12-16, CS 12-10), then Other newest first (CVS 12-17, WM 12-16).
    # CVS Pharmacy Intern + Store 1042 collapse to 1 entry with sibling_count=1; Walmart Pharmacy Intern stays separate.
    assert ids == [ai_new["id"], cs_old["id"], other_new["id"], wm_pharm["id"]]
    assert backlog[2]["sibling_count"] == 1
    assert "sibling_count" not in backlog[3]


def test_workday_sibling_fill_isolation_and_low_priority_upgrade_round_robin(tmp_path):
    registry = tmp_path / "registry.csv"
    registry.write_text(
        "company,ats,token/tenant+site,source,verified_ok\n"
        "Walmart,workday,walmart/wd504/walmartexternal,curated,true\n"
        "CVS,workday,cvshealth/wd1/cvs_health_careers,curated,true\n"
    )
    wm = "workday:walmart/wd504/walmartexternal"
    cvs = "workday:cvshealth/wd1/cvs_health_careers"

    # Two distinct near-duplicate groups on Walmart + same title on CVS (different tenant).
    wm_a = [
        {
            **_posting(wm, "workday", f"A{i}", title, f"https://walmart.wd504.myworkdayjobs.com/walmartexternal/job/A{i}"),
            "role_family": "Other",
            "ats_published_at": f"2026-12-{17 - i:02}",
        }
        for i, title in enumerate([
            "Pharmacy Pre-Grad Intern - WM",
            "(USA) Pharmacy Pre-Grad Intern - WM #1234",
            "(USA) Pharmacy Pre-Grad Intern - WM #5678",
        ])
    ]
    wm_b = [
        {
            **_posting(wm, "workday", f"B{i}", title, f"https://walmart.wd504.myworkdayjobs.com/walmartexternal/job/B{i}"),
            "role_family": "Other",
            "ats_published_at": f"2026-12-{16 - i:02}",
        }
        for i, title in enumerate([
            "Pharmacy Grad Intern (Hrly)",
            "(USA) Pharmacy Grad Intern (hourly)",
        ])
    ]
    cvs_same = {
        **_posting(cvs, "workday", "C0", "Pharmacy Pre-Grad Intern - WM", "https://cvshealth.wd1.myworkdayjobs.com/cvs_health_careers/job/C0"),
        "role_family": "Other",
        "ats_published_at": "2026-12-10",
    }

    obs1 = "2026-12-17T10:00:00Z"
    state = apply_poll(
        empty_state(),
        [
            _poll_result(wm, "workday", wm_a + wm_b, complete=False),
            _poll_result(cvs, "workday", [cvs_same], complete=False),
        ],
        observed_at=obs1,
    )

    # Fetch representatives A0 and B0 on Walmart; do NOT fetch CVS C0 yet.
    details = {
        wm_a[0]["id"]: {
            "outcome": "ok",
            "text": "Walmart Pre-Grad Pharmacy Intern. No sponsorship is available.",
            "source": "cxs",
            "observed_at": obs1,
            "listing_hash": state["postings"][wm_a[0]["id"]]["listing_hash"],
        },
        wm_b[0]["id"]: {
            "outcome": "ok",
            "text": "Walmart Grad Pharmacy Intern.",
            "source": "jsonld",
            "observed_at": obs1,
            "listing_hash": state["postings"][wm_b[0]["id"]]["listing_hash"],
        },
    }
    state, cache, summary = asyncio.run(
        enrich_state(state, {}, observed_at=obs1, workday_details=details, registry_path=registry)
    )
    assert summary["fetched"] == 2
    assert summary["sibling_filled"] == 3

    # A1, A2 got A0's text; B1 got B0's text; CVS C0 (different tenant!) stayed missing!
    assert state["postings"][wm_a[0]["id"]]["description_source"] == "cxs"
    assert state["postings"][wm_a[1]["id"]]["description_source"] == f"sibling:{wm_a[0]['id']}"
    assert state["postings"][wm_a[2]["id"]]["description_source"] == f"sibling:{wm_a[0]['id']}"
    assert cache[wm_a[1]["id"]]["text"] == "Walmart Pre-Grad Pharmacy Intern. No sponsorship is available."
    assert state["postings"][wm_a[1]["id"]]["tags"]["sponsorship"]["v"] == "not_offered"

    assert state["postings"][wm_b[0]["id"]]["description_source"] == "jsonld"
    assert state["postings"][wm_b[1]["id"]]["description_source"] == f"sibling:{wm_b[0]['id']}"
    assert cache[wm_b[1]["id"]]["text"] == "Walmart Grad Pharmacy Intern."

    assert cvs_same["id"] not in cache
    assert "description_source" not in state["postings"][cvs_same["id"]]

    # Next backlog puts missing CVS C0 FIRST, then low-priority upgrades on Walmart round-robin across titles (A1, B1, A2)!
    next_backlog = build_workday_backlog(state, cache, registry_path=registry)
    assert [item["id"] for item in next_backlog] == [
        cvs_same["id"],
        wm_a[1]["id"],
        wm_b[1]["id"],
        wm_a[2]["id"],
    ]

    # When A1's own text is later fetched, it replaces sibling text and leaves the upgrade queue.
    obs2 = "2026-12-17T10:30:00Z"
    state = apply_poll(
        state,
        [_poll_result(wm, "workday", wm_a + wm_b, complete=False)],
        observed_at=obs2,
    )
    upgrade_details = {
        wm_a[1]["id"]: {
            "outcome": "ok",
            "text": "Store #1234 specific pharmacy description.",
            "source": "cxs",
            "observed_at": obs2,
            "listing_hash": state["postings"][wm_a[1]["id"]]["listing_hash"],
        },
    }
    state, cache, _ = asyncio.run(
        enrich_state(state, cache, observed_at=obs2, workday_details=upgrade_details, registry_path=registry)
    )
    assert state["postings"][wm_a[1]["id"]]["description_source"] == "cxs"
    assert cache[wm_a[1]["id"]]["text"] == "Store #1234 specific pharmacy description."
    final_backlog = build_workday_backlog(state, cache, registry_path=registry)
    assert wm_a[1]["id"] not in [item["id"] for item in final_backlog]


def test_new_sitemap_other_postings_never_delay_student_family_descriptions(tmp_path):
    registry = tmp_path / "registry.csv"
    registry.write_text(
        "company,ats,token/tenant+site,source,verified_ok\n"
        "CVS,workday,cvshealth/wd1/cvs_health_careers,curated,true\n"
        "Walmart,workday,walmart/wd504/walmartexternal,curated,true\n"
    )
    cvs = "workday:cvshealth/wd1/cvs_health_careers"
    wm = "workday:walmart/wd504/walmartexternal"
    pharmacy = {
        **_posting(cvs, "workday", "P9", "Pharmacy Intern", "https://cvshealth.wd1.myworkdayjobs.com/cvs_health_careers/job/P9"),
        "role_family": "Other", "ats_published_at": "2026-12-17",
    }
    data = {
        **_posting(wm, "workday", "D1", "Data Analyst Intern", "https://walmart.wd504.myworkdayjobs.com/walmartexternal/job/D1"),
        "role_family": "Data", "ats_published_at": "2026-12-01",
    }
    state = apply_poll(
        empty_state(),
        [_poll_result(cvs, "workday", [pharmacy], complete=False), _poll_result(wm, "workday", [data], complete=False)],
        observed_at="2026-12-17T10:00:00Z",
    )
    state["postings"][pharmacy["id"]]["title_source"] = "sitemap"
    ids = [item["id"] for item in build_workday_backlog(state, {}, registry_path=registry)]
    assert ids.index(data["id"]) < ids.index(pharmacy["id"])


def test_rule_changes_retag_stored_descriptions_without_new_requests():
    from internharness.tags import TAGS_VERSION

    board = "greenhouse:acme"
    posting = _posting(board, "greenhouse", "1", "Software Intern", "https://example.com/gh/1")
    now = "2026-12-18T07:00:00Z"
    state = apply_poll(empty_state(), [_poll_result(board, "greenhouse", [posting])], observed_at=now)
    record = state["postings"][posting["id"]]
    record.update(
        tag_status="rules", tags={}, enriched_listing_hash=record["listing_hash"], detail_checked_at=now,
    )
    text = "Build tools.\nSponsorship: Not Available\nApply now."
    cache = {posting["id"]: {"text": text, "sha256": sha256_text(text)}}

    def unexpected_request(request):
        raise AssertionError(f"unexpected request: {request.url}")

    def run(current_state):
        return asyncio.run(enrich_state(
            current_state, cache, observed_at=now, max_requests=0,
            transport=httpx.MockTransport(unexpected_request),
        ))

    output, _, summary = run(state)
    retagged = output["postings"][posting["id"]]
    assert retagged["tags"]["sponsorship"]["v"] == "not_offered"
    assert retagged["tags_version"] == TAGS_VERSION
    assert summary["retagged"] == 1

    _, _, again = run(output)
    assert again["retagged"] == 0


def test_remote_location_tags_work_mode_when_description_is_silent():
    board = "greenhouse:acme"
    now = "2026-12-18T07:00:00Z"
    remote = _posting(
        board, "greenhouse", "1", "Software Intern", "https://example.com/gh/1"
    ) | {"location": "Remote - US"}
    placeholder = _posting(
        board, "greenhouse", "2", "Data Intern", "https://example.com/gh/2"
    ) | {"location": "2 Locations", "us_flag": "Unknown"}
    state = apply_poll(
        empty_state(), [_poll_result(board, "greenhouse", [remote, placeholder])], observed_at=now
    )
    text = "Build tools with the team."
    cache = {}
    for posting in (remote, placeholder):
        record = state["postings"][posting["id"]]
        record.update(enriched_listing_hash=record["listing_hash"], detail_checked_at=now)
        cache[posting["id"]] = {"text": text, "sha256": sha256_text(text)}
    state["postings"][placeholder["id"]]["detail_location"] = "Remote - US"

    def unexpected_request(request):
        raise AssertionError(f"unexpected request: {request.url}")

    output, _, summary = asyncio.run(enrich_state(
        state, cache, observed_at=now, max_requests=0,
        transport=httpx.MockTransport(unexpected_request),
    ))
    assert summary["requests"] == 0
    for posting in (remote, placeholder):
        tag = output["postings"][posting["id"]]["tags"]["work_mode"]
        assert tag == {"v": "remote", "src": "rules", "ev": "Remote - US"}
