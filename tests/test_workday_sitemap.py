"""Tests for Workday siteMap.xml discovery, parser safety, merge semantics, fallback, and metrics."""

import asyncio
import gzip
import json
from datetime import datetime, timezone

import httpx
import pytest

from cloud import worker
from internharness import cli
from internharness.enrich import build_workday_backlog, enrich_state
from internharness.feed import build_feeds, validate_feed
from internharness.poll import MAX_RETRY_WAIT, canonical_url, normalize, poll_boards
from internharness.registry import Board
from internharness.state import (
    apply_poll,
    empty_state,
    extract_active_posting_ids,
    extract_open_boards,
)
from internharness.workday_details import HostTokenBucket, build_poll_metrics, valid_workday_details
from internharness.workday_sitemap import (
    SITEMAP_MAX_BYTES,
    SitemapParseError,
    parse_sitemap_xml,
    provisional_posting_from_sitemap_url,
    slug_to_provisional_text,
)

INMAR_BOARD = Board("Inmar Intelligence", "workday", "inmar", "wd1", "inmarcareers")
CVS_BOARD = Board("CVS Health", "workday", "cvshealth", "wd1", "CVS_Health_Careers")


def _wrap_sitemap(locs: list[str]) -> bytes:
    items = "".join(
        f'<url><loc>{loc}</loc>'
        f'<xhtml:link rel="alternate" hreflang="en-US" href="{loc}"/></url>'
        for loc in locs
    )
    return (
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" '
        'xmlns:xhtml="http://www.w3.org/TR/xhtml11/xhtml11_schema.html">'
        f"{items}</urlset>"
    ).encode("utf-8")


# --- 1. Parser safety (billion laughs, XXE, non-XML, oversized streams, URL cap) ---


def test_sitemap_parser_rejects_billion_laughs_and_external_entities():
    billion_laughs = b"""<?xml version="1.0"?>
<!DOCTYPE lolz [
  <!ENTITY lol "lol">
  <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">
  <!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">
  <!ENTITY lol4 "&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;&lol3;">
]>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
  <url><loc>https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/NC/&lol4;</loc></url>
</urlset>"""
    with pytest.raises(SitemapParseError, match="DOCTYPE"):
        parse_sitemap_xml(billion_laughs)

    xxe_payload = b"""<?xml version="1.0"?>
<!DOCTYPE foo [
  <!ENTITY xxe SYSTEM "file:///etc/passwd">
]>
<urlset><url><loc>&xxe;</loc></url></urlset>"""
    with pytest.raises(SitemapParseError, match="DOCTYPE"):
        parse_sitemap_xml(xxe_payload)


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b'{"total": 1, "jobPostings": []}',
        b"<html><body>Not Found</body></html>",
        b"<sitemapindex><sitemap><loc>https://example.com/s1.xml</loc></sitemap></sitemapindex>",
        b"<urlset><url><loc>https://example.com/unclosed",
        b"plain text garbage",
    ],
)
def test_sitemap_parser_rejects_non_xml_and_wrong_root(payload):
    with pytest.raises(SitemapParseError):
        parse_sitemap_xml(payload)


def test_sitemap_parser_streams_chunks_and_enforces_byte_and_url_caps():
    urls = [
        f"https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/NC/Software-Intern_R{i}"
        for i in range(10)
    ]
    raw = _wrap_sitemap(urls)
    # Chunked across arbitrary 17-byte tag boundaries parses identically.
    chunks = [raw[i : i + 17] for i in range(0, len(raw), 17)]
    assert parse_sitemap_xml(chunks) == urls

    # Byte cap stops immediately without reading further chunks.
    with pytest.raises(SitemapParseError, match="byte limit"):
        parse_sitemap_xml(chunks, max_bytes=200)

    # URL cap stops immediately when exceeded.
    with pytest.raises(SitemapParseError, match="URL limit"):
        parse_sitemap_xml(chunks, max_urls=5)

    # Oversized single <loc> is rejected.
    huge_loc = b"<urlset><url><loc>https://inmar.wd1.myworkdayjobs.com/" + (b"a" * 5000) + b"</loc></url></urlset>"
    with pytest.raises(SitemapParseError, match="exceeded"):
        parse_sitemap_xml(huge_loc)


def test_network_sitemap_stops_streaming_oversized_and_gzip_bomb_early():
    class CountingStream(httpx.AsyncByteStream):
        def __init__(self, chunk: bytes, total_chunks: int):
            self.chunk = chunk
            self.total_chunks = total_chunks
            self.yielded = 0

        async def __aiter__(self):
            yield b"<urlset>"
            for _ in range(self.total_chunks):
                self.yielded += 1
                yield self.chunk
            yield b"</urlset>"

    # 1. Oversized uncompressed stream (> 25 MiB) stops reading early and falls back to list POST.
    big_chunk = b"<!--" + (b"x" * (1024 * 1024)) + b"-->"
    stream = CountingStream(big_chunk, 100)  # 100 MiB if fully read
    list_called = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/siteMap.xml"):
            return httpx.Response(200, stream=stream, headers={"Content-Type": "application/xml"})
        list_called.append(json.loads(request.content)["searchText"])
        return httpx.Response(200, json={"total": 0, "jobPostings": []})

    result, = asyncio.run(poll_boards([INMAR_BOARD], transport=httpx.MockTransport(handler)))
    assert result["ok"] is True
    assert result["discovery_path"] == "list"
    assert list_called == ["intern", "co-op"]
    assert stream.yielded <= (SITEMAP_MAX_BYTES // len(big_chunk)) + 2

    # 2. Gzip bomb (small compressed payload, > 25 MiB uncompressed) also trips byte limit and falls back.
    raw_bomb = b"<urlset>" + (b" " * (SITEMAP_MAX_BYTES + 2 * 1024 * 1024)) + b"</urlset>"
    gz_bomb = gzip.compress(raw_bomb)
    assert len(gz_bomb) < 100_000
    list_called.clear()

    def gz_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path.endswith("/siteMap.xml"):
            return httpx.Response(
                200,
                content=gz_bomb,
                headers={"Content-Encoding": "gzip", "Content-Type": "application/xml"},
            )
        list_called.append(json.loads(request.content)["searchText"])
        return httpx.Response(200, json={"total": 0, "jobPostings": []})

    result2, = asyncio.run(poll_boards([INMAR_BOARD], transport=httpx.MockTransport(gz_handler)))
    assert result2["ok"] is True
    assert result2["discovery_path"] == "list"
    assert list_called == ["intern", "co-op"]


# --- 2. ID equality with list path, host/site filtering, and intern filter ---


@pytest.mark.parametrize(
    ("external_path", "list_title", "expected_req_key"),
    [
        (
            "/job/Headquarters-Winston-Salem-NC/Software-Engineering-Internships--Summer-2027_JY2627638",
            "Software Engineering Internships, Summer 2027",
            "JY2627638",
        ),
        (
            "/job/07952---Maryland-CVS-Pharmacy-LLC/Pharmacy-Intern---Grad_R1134305-1",
            "Pharmacy Intern - Grad",
            "R1134305-1",
        ),
        (
            "/job/Austin-TX/SWE-Intern_JR100_1",
            "SWE Intern",
            "JR100_1",
        ),
        (
            "/job/Innovation---Technology-Internship---Technology---Security---Summer-2027--Undergraduate-_R1081237",
            "Innovation & Technology Internship - Technology & Security - Summer 2027 (Undergraduate)",
            "R1081237",
        ),
        (
            "/job/Boston-MA/Production-Co-Op_JR15359",
            "Production Co-Op",
            "JR15359",
        ),
        (
            "/job/Santa-Clara/Software-Engineering-Intern",
            "Software Engineering Intern",
            "Santa-Clara/Software-Engineering-Intern",
        ),
    ],
)
def test_sitemap_and_list_path_derive_identical_posting_ids_and_urls(external_path, list_title, expected_req_key):
    board = INMAR_BOARD
    list_posting = normalize(
        board,
        {
            "title": list_title,
            "locationsText": "Headquarters, Winston Salem, NC",
            "externalPath": external_path,
            "postedOn": "Posted Today",
        },
        observed_at=datetime(2026, 12, 18, 0, 0, tzinfo=timezone.utc),
    )
    loc_url = f"https://{board.host}/{board.site}{external_path}"
    is_job, sitemap_posting = provisional_posting_from_sitemap_url(
        board, loc_url, canonicalize_url=canonical_url
    )
    assert is_job is True
    assert list_posting is not None and sitemap_posting is not None
    assert sitemap_posting["id"] == list_posting["id"] == f"{board.key}:{expected_req_key}"
    assert sitemap_posting["url"] == list_posting["url"]
    assert sitemap_posting["role_family"] == list_posting["role_family"]
    assert sitemap_posting["term_guess"] == list_posting["term_guess"]


def test_sitemap_filters_host_site_and_intern_word_boundaries():
    locs = [
        # Valid internships (keep)
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/Headquarters-Winston-Salem-NC/Software-Engineering-Internships--Summer-2027_JY2627638",
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/Headquarters-Winston-Salem-NC/Finance-Internships--Summer-2027_JY2627634",
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/Boston-MA/Data-Science-Co-Op_JY2627900",
        "https://inmar.wd1.myworkdayjobs.com/en-US/inmarcareers/job/CO---Loveland/Foreign-Pharmacy-Grad---International-Pharmacy-Intern_R1134808",
        # Substring traps (exclude)
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/Warehouse-Monterrey-Mexico/Billing---AR-International_JY2627797",
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/1040---Guadalupe-Xochimilco/Information-Technology--International_JY2627647",
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/Headquarters-Winston-Salem-NC/Internal-Audit-Manager_JY2627999",
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/Headquarters-Winston-Salem-NC/Internship-Program-Manager_JY2627998",
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/Headquarters-Winston-Salem-NC/Clinical-Intern_JY2627997",
        # Wrong host / wrong site / non-job / traversal (ignore)
        "https://evil.wd1.myworkdayjobs.com/inmarcareers/job/NC/Software-Intern_EVIL1",
        "https://inmar.wd1.myworkdayjobs.com/other_site/job/NC/Software-Intern_OTHER1",
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/login",
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/../other/Software-Intern_TRAV1",
    ]
    xml = _wrap_sitemap(locs)
    requests_seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests_seen.append((request.method, str(request.url)))
        assert request.method == "GET"
        assert str(request.url) == INMAR_BOARD.sitemap_url
        return httpx.Response(200, content=xml, headers={"Content-Type": "application/xml"})

    result, = asyncio.run(poll_boards([INMAR_BOARD], transport=httpx.MockTransport(handler)))
    assert result["ok"] is True
    assert result["complete"] is True
    assert result["discovery_path"] == "sitemap"
    assert result["sitemap_urls"] == len(locs)
    assert result["sitemap_candidates"] == 4
    assert len(requests_seen) == 1  # Never fired list POST!

    by_id = {p["id"]: p for p in result["postings"]}
    assert set(by_id) == {
        f"{INMAR_BOARD.key}:JY2627638",
        f"{INMAR_BOARD.key}:JY2627634",
        f"{INMAR_BOARD.key}:JY2627900",
        f"{INMAR_BOARD.key}:R1134808",
    }
    swe = by_id[f"{INMAR_BOARD.key}:JY2627638"]
    assert swe["title"] == "Software Engineering Internships - Summer 2027"
    assert swe["location"] == "Headquarters Winston Salem NC"
    assert swe["role_family"] == "CS"
    assert swe["term_guess"] == "summer 2027"
    assert swe["ats_published_at"] is None
    # Locale prefix normalized away from canonical URL
    assert by_id[f"{INMAR_BOARD.key}:R1134808"]["url"] == (
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/"
        "CO---Loveland/Foreign-Pharmacy-Grad---International-Pharmacy-Intern_R1134808"
    )
    assert slug_to_provisional_text("Business---Operations-Internships--Summer-2027") == (
        "Business - Operations Internships - Summer 2027"
    )


# --- 3. Merge semantics (new / existing / missing) and provisional detail replacement ---


def test_sitemap_merge_preserves_existing_and_never_closes_on_sitemap_absence(tmp_path):
    registry = tmp_path / "registry.csv"
    registry.write_text(
        "company,ats,token/tenant+site,source,verified_ok\n"
        "Inmar Intelligence,workday,inmar/wd1/inmarcareers,curated,true\n"
    )
    existing_row = {
        "id": f"{INMAR_BOARD.key}:JY2627634",
        "company": INMAR_BOARD.company,
        "title": "Finance Internships, Summer 2027",
        "location": "Headquarters, Winston Salem, NC",
        "url": "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/Headquarters-Winston-Salem-NC/Finance-Internships--Summer-2027_JY2627634",
        "ats": "workday",
        "ats_published_at": "2026-09-15",
        "ats_updated_at": None,
        "term_guess": "summer 2027",
        "role_family": "Other",
        "us_flag": "US",
    }
    disappearing_row = existing_row | {
        "id": f"{INMAR_BOARD.key}:JY2627636",
        "title": "Marketing Internships, Summer 2027",
        "url": "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/Headquarters-Winston-Salem-NC/Marketing-Internships--Summer-2027_JY2627636",
    }
    # Seed state from an earlier list poll with real titles, dates, and a non-provisional pending item.
    state = apply_poll(
        empty_state(),
        [{
            "board": INMAR_BOARD.key,
            "ats": "workday",
            "ok": True,
            "complete": True,
            "discovery_path": "list",
            "postings": [existing_row, disappearing_row],
            "requests": 2,
        }],
        observed_at="2026-12-17T10:00:00Z",
    )
    # Mark existing_row as already enriched in cache; leave disappearing_row un-enriched to test backlog priority.
    existing_lhash = state["postings"][existing_row["id"]]["listing_hash"]
    state["postings"][existing_row["id"]]["enriched_listing_hash"] = existing_lhash
    state["postings"][existing_row["id"]]["description_source"] = "cxs"
    state["postings"][existing_row["id"]]["tags"] = {
        "term": {"v": "summer_2027", "src": "rules", "ev": "Summer 2027"}
    }
    state["postings"][existing_row["id"]]["tag_status"] = "rules"
    cache = {
        existing_row["id"]: {
            "id": existing_row["id"],
            "sha256": "abc",
            "fetched_at": "2026-12-17T10:05:00Z",
            "text": "Existing description",
        }
    }

    # Sitemap poll sees existing_row (provisional slug) + NEW JY2627638; disappearing_row is missing.
    sitemap_xml = _wrap_sitemap([
        existing_row["url"],
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/Headquarters-Winston-Salem-NC/Software-Engineering-Internships--Summer-2027_JY2627638",
    ])
    results = asyncio.run(
        poll_boards(
            [INMAR_BOARD],
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, content=sitemap_xml, headers={"Content-Type": "application/xml"})
            ),
        )
    )
    state = apply_poll(state, results, observed_at="2026-12-18T00:00:00Z")

    # 1. Existing posting stayed 100% unchanged (real title, location, posted date, tags, hash).
    rec_existing = state["postings"][existing_row["id"]]
    assert rec_existing["posting"]["title"] == "Finance Internships, Summer 2027"
    assert rec_existing["posting"]["location"] == "Headquarters, Winston Salem, NC"
    assert rec_existing["posting"]["ats_published_at"] == "2026-09-15"
    assert rec_existing["listing_hash"] == existing_lhash
    assert rec_existing["enriched_listing_hash"] == existing_lhash
    assert rec_existing["last_seen_at"] == "2026-12-18T00:00:00Z"
    assert "title_source" not in rec_existing

    # 2. New posting added with provisional title/location and title_source="sitemap".
    new_pid = f"{INMAR_BOARD.key}:JY2627638"
    rec_new = state["postings"][new_pid]
    assert rec_new["title_source"] == "sitemap"
    assert rec_new["posting"]["title"] == "Software Engineering Internships - Summer 2027"
    assert rec_new["posting"]["location"] == "Headquarters Winston Salem NC"
    assert rec_new["first_seen_at"] == "2026-12-18T00:00:00Z"
    assert rec_new["first_seen_exact"] is True
    assert state["boards"][INMAR_BOARD.key]["discovery_path"] == "sitemap"

    # Public feed emits title_source="sitemap" and validates strictly.
    main_feed, _ = build_feeds(state, results, generated_at="2026-12-18T00:00:00Z")
    feed_by_id = {row["id"]: row for row in main_feed["postings"]}
    assert feed_by_id[new_pid]["title_source"] == "sitemap"
    assert "title_source" not in feed_by_id[existing_row["id"]]
    with pytest.raises(ValueError, match="title_source"):
        validate_feed(main_feed | {"postings": [feed_by_id[new_pid] | {"title_source": "invalid"}]})

    # 3. A sitemap can list only part of a board, so absence from it is not a miss.
    rec_missing = state["postings"][disappearing_row["id"]]
    assert rec_missing["missing_count"] == 0
    assert rec_missing["closed_at"] is None

    # 4. Backlog puts provisional new_pid at the FRONT ahead of non-provisional disappearing_row!
    backlog = build_workday_backlog(state, cache, registry_path=registry)
    assert [entry["id"] for entry in backlog] == [new_pid, disappearing_row["id"]]
    assert backlog[0]["provisional"] is True
    assert "provisional" not in backlog[1]

    # 5. A second sitemap pass without the posting still leaves it open. Only a list
    # pass or the stale rule can close it.
    state = apply_poll(state, results, observed_at="2026-12-18T01:00:00Z")
    assert state["postings"][disappearing_row["id"]]["missing_count"] == 0
    assert state["postings"][disappearing_row["id"]]["closed_at"] is None
    assert state["boards"][results[0]["board"]]["complete"] is False


def test_provisional_fields_replaced_by_cxs_detail_direct_and_lambda_handoff(tmp_path):
    registry = tmp_path / "registry.csv"
    registry.write_text(
        "company,ats,token/tenant+site,source,verified_ok\n"
        "Inmar Intelligence,workday,inmar/wd1/inmarcareers,curated,true\n"
    )
    job_url = (
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/"
        "Headquarters-Winston-Salem-NC/Software-Engineering-Internships--Summer-2027_JY2627638"
    )
    sitemap_xml = _wrap_sitemap([job_url])
    cxs_detail = {
        "jobPostingInfo": {
            "title": "Software Engineering Internships, Summer 2027",
            "jobDescription": (
                "<p>Currently pursuing a Bachelor's or Master's degree in Computer Science. "
                "This position is not eligible for student visa sponsorship.</p>"
            ),
            "location": "Headquarters, Winston Salem, NC",
            "postedOn": "Posted 30+ Days Ago",
            "startDate": "2026-09-15",
            "canApply": True,
            "jobRequisitionLocation": {
                "descriptor": "Headquarters, Winston Salem, NC",
                "country": {"descriptor": "United States of America", "alpha2Code": "US"},
            },
        }
    }

    # --- Path A: Direct enrich_state ---
    results = asyncio.run(
        poll_boards(
            [INMAR_BOARD],
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, content=sitemap_xml, headers={"Content-Type": "application/xml"})
            ),
        )
    )
    state = apply_poll(empty_state(), results, observed_at="2026-12-18T00:00:00Z")
    pid = f"{INMAR_BOARD.key}:JY2627638"
    assert state["postings"][pid]["title_source"] == "sitemap"
    assert state["postings"][pid]["posting"]["location"] == "Headquarters Winston Salem NC"

    state_direct, cache_direct, summary_direct = asyncio.run(
        enrich_state(
            state,
            {},
            observed_at="2026-12-18T00:05:00Z",
            registry_path=registry,
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=cxs_detail)),
        )
    )
    assert summary_direct["fetched"] == 1
    rec_d = state_direct["postings"][pid]
    assert "title_source" not in rec_d
    assert rec_d["posting"]["title"] == "Software Engineering Internships, Summer 2027"
    assert rec_d["posting"]["location"] == "Headquarters, Winston Salem, NC"
    assert rec_d["posting"]["ats_published_at"] == "2026-09-15"
    assert rec_d["posting"]["us_flag"] == "US"
    assert rec_d["posting"]["role_family"] == "CS"
    assert rec_d["posting"]["term_guess"] == "summer 2027"
    assert rec_d["tags"]["sponsorship"]["v"] == "not_offered"
    assert rec_d["tags"]["degree"]["v"] == ["bachelors", "masters"]
    assert build_workday_backlog(state_direct, cache_direct, registry_path=registry) == []

    # Subsequent sitemap poll keeps real fields untouched and queues 0 detail requests!
    state_direct = apply_poll(state_direct, results, observed_at="2026-12-18T01:00:00Z")
    assert state_direct["postings"][pid]["posting"]["title"] == "Software Engineering Internships, Summer 2027"
    assert "title_source" not in state_direct["postings"][pid]
    assert build_workday_backlog(state_direct, cache_direct, registry_path=registry) == []

    # --- Path B: Lambda worker -> shard validation -> merge -> enrich handoff ---
    backlog = build_workday_backlog(state, {}, registry_path=registry)
    assert len(backlog) == 1 and backlog[0]["provisional"] is True

    run2_results = asyncio.run(
        poll_boards(
            [INMAR_BOARD],
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, content=sitemap_xml, headers={"Content-Type": "application/xml"})
            ),
        )
    )
    now_t = [0.0]

    async def fast_sleep(sec):
        now_t[0] += sec

    def worker_respond(request: httpx.Request) -> httpx.Response:
        if str(request.url) == worker.BACKLOG_URL:
            return httpx.Response(200, json=backlog)
        assert request.url.path.endswith("/Software-Engineering-Internships--Summer-2027_JY2627638")
        return httpx.Response(200, json=cxs_detail)

    bucket = HostTokenBucket(clock=lambda: now_t[0], sleeper=fast_sleep)
    asyncio.run(
        worker.fetch_details(
            [INMAR_BOARD],
            run2_results,
            lambda: 30,
            transport=httpx.MockTransport(worker_respond),
            bucket=bucket,
        )
    )
    wd_detail = run2_results[0]["workday_details"][pid]
    assert valid_workday_details({pid: wd_detail}, INMAR_BOARD.key)
    assert wd_detail["title"] == "Software Engineering Internships, Summer 2027"
    assert wd_detail["location"] == "Headquarters, Winston Salem, NC"
    assert wd_detail["start_date"] == "2026-09-15"
    assert wd_detail["country"] == "US"

    # Merge + enrich via CLI
    shard_path = tmp_path / "shard.json"
    state_path = tmp_path / "state.json"
    cache_path = tmp_path / "cache.jsonl.gz"
    feed_dir = tmp_path / "feed"
    adv_path = tmp_path / "advanced.json"
    det_path = tmp_path / "details.json"
    bl_path = tmp_path / "backlog.json"
    cli.write_json(state_path, state)
    cli.write_json(
        shard_path,
        {"schema_version": 1, "observed_at": "2026-12-18T00:30:00.000000Z", "results": run2_results},
    )
    assert (
        cli.main([
            "merge", str(shard_path), "--state", str(state_path), "--feed-dir", str(feed_dir),
            "--workday-boards", str(adv_path), "--workday-details", str(det_path),
        ])
        == 0
    )
    assert (
        cli.main([
            "enrich", "--state", str(state_path), "--cache", str(cache_path),
            "--feed-dir", str(feed_dir), "--registry", str(registry),
            "--workday-boards", str(adv_path), "--workday-details", str(det_path),
            "--workday-backlog", str(bl_path),
        ])
        == 0
    )
    final_state = json.loads(state_path.read_text())
    final_rec = final_state["postings"][pid]
    assert "title_source" not in final_rec
    assert final_rec["posting"]["title"] == "Software Engineering Internships, Summer 2027"
    assert final_rec["posting"]["location"] == "Headquarters, Winston Salem, NC"
    assert final_rec["posting"]["ats_published_at"] == "2026-09-15"
    assert final_rec["posting"]["us_flag"] == "US"
    assert json.loads(bl_path.read_text()) == []

    v1 = json.loads((feed_dir / "v1.json").read_text())
    assert validate_feed(v1) is True
    assert "title_source" not in v1["postings"][0]
    assert v1["postings"][0]["title"] == "Software Engineering Internships, Summer 2027"


# --- 4. Fallback triggers & never firing both paths at full size ---


@pytest.mark.parametrize(
    "sitemap_response",
    [
        pytest.param(lambda: httpx.Response(404), id="http-404"),
        pytest.param(lambda: httpx.Response(403), id="http-403"),
        pytest.param(lambda: httpx.Response(503), id="http-503"),
        pytest.param(lambda: httpx.Response(429, headers={"Retry-After": "0"}), id="http-429-short"),
        pytest.param(
            lambda: httpx.Response(200, content=b"<html>err</html>", headers={"Content-Type": "text/html"}),
            id="non-xml-html",
        ),
        pytest.param(
            lambda: httpx.Response(200, json={"error": "not xml"}),
            id="non-xml-json",
        ),
        pytest.param(
            lambda: httpx.Response(200, content=b"<urlset><broken", headers={"Content-Type": "application/xml"}),
            id="malformed-xml",
        ),
        pytest.param(
            lambda: httpx.Response(
                200,
                content=b'<!DOCTYPE x [<!ENTITY a "b">]><urlset><url><loc>&a;</loc></url></urlset>',
                headers={"Content-Type": "application/xml"},
            ),
            id="doctype-bomb",
        ),
    ],
)
def test_sitemap_failures_fall_back_to_list_post(sitemap_response):
    cxs_row = {
        "title": "Software Engineering Internships, Summer 2027",
        "locationsText": "Headquarters, Winston Salem, NC",
        "externalPath": "/job/Headquarters-Winston-Salem-NC/Software-Engineering-Internships--Summer-2027_JY2627638",
        "postedOn": "Posted Today",
    }
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.method == "GET" and request.url.path.endswith("/siteMap.xml"):
            return sitemap_response()
        q = json.loads(request.content)
        if q["searchText"] == "intern":
            return httpx.Response(200, json={"total": 1, "jobPostings": [cxs_row]})
        return httpx.Response(200, json={"total": 0, "jobPostings": []})

    result, = asyncio.run(poll_boards([INMAR_BOARD], transport=httpx.MockTransport(handler)))
    assert result["ok"] is True
    assert result["discovery_path"] == "list"
    assert len(result["postings"]) == 1
    assert result["postings"][0]["id"] == f"{INMAR_BOARD.key}:JY2627638"
    assert calls[0] == ("GET", "/inmarcareers/siteMap.xml")
    assert len(calls) == 3  # 1 failed sitemap GET + 2 fallback list POSTs


def test_sitemap_long_retry_after_defers_fallback_on_same_host():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        return httpx.Response(429, headers={"Retry-After": str(MAX_RETRY_WAIT + 60)})

    result, = asyncio.run(poll_boards([INMAR_BOARD], transport=httpx.MockTransport(handler)))
    assert result["ok"] is False
    assert result["discovery_path"] == "failed"
    assert result["statuses"] == [429]
    assert "deferred" in result["error"]
    # Fallback honored host cooldown and sent ZERO extra HTTP requests!
    assert calls == [("GET", "/inmarcareers/siteMap.xml")]


def test_empty_sitemap_falls_back_only_when_state_has_open_postings():
    empty_xml = _wrap_sitemap([])
    cxs_row = {
        "title": "Software Engineering Intern",
        "locationsText": "Austin, TX",
        "externalPath": "/job/Austin-TX/Software-Engineering-Intern_R1",
        "postedOn": "Posted Today",
    }
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.method)
        if request.method == "GET":
            return httpx.Response(200, content=empty_xml, headers={"Content-Type": "application/xml"})
        q = json.loads(request.content)
        if q["searchText"] == "intern":
            return httpx.Response(200, json={"total": 1, "jobPostings": [cxs_row]})
        return httpx.Response(200, json={"total": 0, "jobPostings": []})

    # Without open postings in state: empty sitemap succeeds without fallback.
    res_fresh, = asyncio.run(poll_boards([INMAR_BOARD], transport=httpx.MockTransport(handler)))
    assert res_fresh["ok"] is True
    assert res_fresh["discovery_path"] == "sitemap"
    assert res_fresh["postings"] == []
    assert calls == ["GET"]

    # With open postings in state: empty sitemap falls back to list POST!
    calls.clear()
    res_open, = asyncio.run(
        poll_boards([INMAR_BOARD], transport=httpx.MockTransport(handler), open_boards={INMAR_BOARD.key})
    )
    assert res_open["ok"] is True
    assert res_open["discovery_path"] == "list"
    assert len(res_open["postings"]) == 1
    assert calls == ["GET", "POST", "POST"]


# --- 5. Observability (poll_summary / shard_summary counts) ---


def test_poll_and_shard_summary_report_discovery_paths_and_new_postings():
    b1 = INMAR_BOARD
    b2 = CVS_BOARD
    b3 = Board("Acme", "workday", "acme", "wd5", "careers")

    results = [
        {
            "board": b1.key,
            "ats": "workday",
            "ok": True,
            "discovery_path": "sitemap",
            "sitemap_urls": 45,
            "sitemap_candidates": 5,
            "postings": [
                {"id": f"{b1.key}:OLD1"},
                {"id": f"{b1.key}:NEW1"},
                {"id": f"{b1.key}:NEW2"},
            ],
            "statuses": [200],
        },
        {
            "board": b2.key,
            "ats": "workday",
            "ok": True,
            "discovery_path": "list",
            "postings": [
                {"id": f"{b2.key}:OLD2"},
                {"id": f"{b2.key}:NEW3"},
            ],
            "statuses": [404, 200, 200],
        },
        {
            "board": b3.key,
            "ats": "workday",
            "ok": False,
            "discovery_path": "failed",
            "error": "HTTP 429, retry budget exhausted",
            "postings": [],
            "statuses": [429, 429],
        },
    ]
    known_ids = {f"{b1.key}:OLD1", f"{b2.key}:OLD2"}
    metrics = build_poll_metrics(
        results,
        elapsed_seconds=1.25,
        shard=0,
        total=8,
        known_posting_ids=known_ids,
    )
    assert metrics["event"] == "shard_summary"
    assert metrics["discovery_paths"] == {
        "sitemap_ok": 1,
        "fallback_list_ok": 1,
        "failed": 1,
    }
    assert metrics["sitemap_urls_seen"] == 45
    assert metrics["sitemap_intern_candidates"] == 5
    assert metrics["new_postings_queued"] == 3  # NEW1, NEW2, NEW3


def test_fast_non_workday_shard_untouched_and_state_helpers():
    gh = Board("Acme", "greenhouse", "acme")
    urls_hit = []

    def handler(request: httpx.Request) -> httpx.Response:
        urls_hit.append(str(request.url))
        return httpx.Response(200, json={"jobs": []})

    result, = asyncio.run(poll_boards([gh], transport=httpx.MockTransport(handler)))
    assert result["ok"] is True
    assert "discovery_path" not in result
    assert "sitemap_urls" not in result
    assert urls_hit == ["https://boards-api.greenhouse.io/v1/boards/acme/jobs"]

    st = {
        "boards": {},
        "postings": {
            f"{INMAR_BOARD.key}:1": {"board": INMAR_BOARD.key, "closed_at": None},
            f"{CVS_BOARD.key}:2": {"board": CVS_BOARD.key, "closed_at": "2026-12-17T00:00:00Z"},
        },
    }
    assert extract_open_boards(st) == {INMAR_BOARD.key}
    assert extract_active_posting_ids(st) == {f"{INMAR_BOARD.key}:1"}


def test_jsonld_fallback_replaces_provisional_fields(tmp_path):
    registry = tmp_path / "registry.csv"
    registry.write_text(
        "company,ats,token/tenant+site,source,verified_ok\n"
        "Inmar Intelligence,workday,inmar/wd1/inmarcareers,curated,true\n"
    )
    job_url = (
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/"
        "Headquarters-Winston-Salem-NC/Software-Engineering-Internships--Summer-2027_JY2627638"
    )
    sitemap_xml = _wrap_sitemap([job_url])
    results = asyncio.run(
        poll_boards(
            [INMAR_BOARD],
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, content=sitemap_xml, headers={"Content-Type": "application/xml"})
            ),
        )
    )
    state = apply_poll(empty_state(), results, observed_at="2026-12-18T00:00:00Z")
    backlog = build_workday_backlog(state, {}, registry_path=registry)
    pid = f"{INMAR_BOARD.key}:JY2627638"

    jsonld_html = """<!DOCTYPE html><html><head><script type="application/ld+json">
    {
      "@type": "JobPosting",
      "title": "Software Engineering Internships, Summer 2027",
      "datePosted": "2026-09-15",
      "jobLocation": {"@type": "Place", "address": {"addressLocality": "Winston-Salem", "addressRegion": "NC", "addressCountry": "US"}},
      "description": "<p>Build cloud APIs in Python.</p>"
    }
    </script></head></html>"""

    run2_results = [dict(results[0])]
    now_t = [0.0]

    async def fast_sleep(sec):
        now_t[0] += sec

    def respond(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == worker.BACKLOG_URL:
            return httpx.Response(200, json=backlog)
        if "/wday/cxs/" in url:
            return httpx.Response(404)
        return httpx.Response(200, text=jsonld_html)

    bucket = HostTokenBucket(clock=lambda: now_t[0], sleeper=fast_sleep)
    asyncio.run(
        worker.fetch_details(
            [INMAR_BOARD], run2_results, lambda: 30, transport=httpx.MockTransport(respond), bucket=bucket
        )
    )
    det = run2_results[0]["workday_details"][pid]
    assert det["source"] == "jsonld"
    assert det["title"] == "Software Engineering Internships, Summer 2027"
    assert det["location"] == "Winston-Salem, NC"
    assert det["start_date"] == "2026-09-15"
    assert det["country"] == "US"

    obs2 = "2026-12-18T00:30:00Z"
    state = apply_poll(state, run2_results, observed_at=obs2)
    details_map = {pid: dict(det, observed_at=obs2)}
    state, _, _ = asyncio.run(
        enrich_state(state, {}, observed_at=obs2, workday_details=details_map, registry_path=registry)
    )
    rec = state["postings"][pid]
    assert "title_source" not in rec
    assert rec["posting"]["title"] == "Software Engineering Internships, Summer 2027"
    assert rec["posting"]["location"] == "Winston-Salem, NC"
    assert rec["posting"]["ats_published_at"] == "2026-09-15"
    assert rec["posting"]["us_flag"] == "US"


def test_list_fallback_supersedes_provisional_sitemap_title():
    job_url = (
        "https://inmar.wd1.myworkdayjobs.com/inmarcareers/job/"
        "Headquarters-Winston-Salem-NC/Software-Engineering-Internships--Summer-2027_JY2627638"
    )
    sitemap_xml = _wrap_sitemap([job_url])
    r1 = asyncio.run(
        poll_boards(
            [INMAR_BOARD],
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, content=sitemap_xml, headers={"Content-Type": "application/xml"})
            ),
        )
    )
    state = apply_poll(empty_state(), r1, observed_at="2026-12-18T00:00:00Z")
    pid = f"{INMAR_BOARD.key}:JY2627638"
    assert state["postings"][pid]["title_source"] == "sitemap"

    # Next poll falls back to list POST with real title/location/postedOn.
    list_result = {
        "board": INMAR_BOARD.key,
        "ats": "workday",
        "ok": True,
        "complete": True,
        "discovery_path": "list",
        "requests": 3,
        "postings": [{
            "id": pid,
            "company": INMAR_BOARD.company,
            "title": "Software Engineering Internships, Summer 2027",
            "location": "Headquarters, Winston Salem, NC",
            "url": job_url,
            "ats": "workday",
            "ats_published_at": "2026-12-10",
            "ats_updated_at": None,
            "term_guess": "summer 2027",
            "role_family": "CS",
            "us_flag": "US",
        }],
    }
    state = apply_poll(state, [list_result], observed_at="2026-12-18T01:00:00Z")
    rec = state["postings"][pid]
    assert "title_source" not in rec
    assert rec["posting"]["title"] == "Software Engineering Internships, Summer 2027"
    assert rec["posting"]["location"] == "Headquarters, Winston Salem, NC"
    assert rec["posting"]["ats_published_at"] == "2026-12-10"
    assert state["boards"][INMAR_BOARD.key]["discovery_path"] == "list"


def test_cli_poll_with_state_passes_open_boards_and_emits_sitemap_metrics(tmp_path, monkeypatch, capsys):
    registry = tmp_path / "registry.csv"
    registry.write_text(
        "company,ats,token/tenant+site,source,verified_ok\n"
        "Inmar Intelligence,workday,inmar/wd1/inmarcareers,curated,true\n"
    )
    state_path = tmp_path / "state.json"
    out_path = tmp_path / "shard.json"
    existing_pid = f"{INMAR_BOARD.key}:JY2627634"
    new_pid = f"{INMAR_BOARD.key}:JY2627638"
    cli.write_json(
        state_path,
        {
            "boards": {INMAR_BOARD.key: {"ats": "workday", "complete": True, "last_success_at": "2026-12-17T00:00:00Z"}},
            "postings": {existing_pid: {"board": INMAR_BOARD.key, "closed_at": None}},
        },
    )

    seen_open_boards = []

    async def fake_poll(boards, *, open_boards=None, deep_cursors=None):
        seen_open_boards.append(open_boards)
        return [{
            "board": INMAR_BOARD.key,
            "ats": "workday",
            "ok": True,
            "complete": True,
            "discovery_path": "sitemap",
            "sitemap_urls": 45,
            "sitemap_candidates": 2,
            "requests": 1,
            "statuses": [200],
            "postings": [{"id": existing_pid}, {"id": new_pid}],
        }]

    monkeypatch.setattr(cli, "poll_boards", fake_poll)
    assert (
        cli.main([
            "poll", "--ats", "workday", "--registry", str(registry),
            "--state", str(state_path), "--out", str(out_path),
        ])
        == 0
    )
    assert seen_open_boards == [{INMAR_BOARD.key}]
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    assert len(lines) == 1
    metrics = json.loads(lines[0])
    assert metrics["event"] == "poll_summary"
    assert metrics["discovery_paths"] == {"sitemap_ok": 1, "fallback_list_ok": 0, "failed": 0}
    assert metrics["sitemap_urls_seen"] == 45
    assert metrics["sitemap_intern_candidates"] == 2
    assert metrics["new_postings_queued"] == 1


def test_partial_sitemap_never_closes_open_postings():
    """A siteMap.xml that lists only part of a board must not close the rest."""
    board = "workday:acme/wd5/careers"
    state = {"boards": {}, "postings": {}}
    rows = [
        {"id": f"{board}:R{i}", "company": "Acme", "title": f"Software Intern {i}", "location": "Austin, TX",
         "url": f"https://acme.wd5.myworkdayjobs.com/careers/job/Austin-TX/Software-Intern_R{i}", "ats": "workday",
         "first_seen_at": "2026-12-17T00:00:00Z", "ats_published_at": None}
        for i in range(5)
    ]
    full_list = [{"board": board, "ats": "workday", "ok": True, "complete": True, "discovery_path": "list", "postings": rows}]
    state = apply_poll(state, full_list, observed_at="2026-12-17T00:00:00Z")
    partial = [{"board": board, "ats": "workday", "ok": True, "complete": True, "discovery_path": "sitemap", "postings": rows[:1]}]
    for hour in ("01", "02", "03"):
        state = apply_poll(state, partial, observed_at=f"2026-12-18T{hour}:00:00Z")
    assert all(rec["closed_at"] is None for rec in state["postings"].values())
    assert all(rec["missing_count"] == 0 for rec in state["postings"].values())
