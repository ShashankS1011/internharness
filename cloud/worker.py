"""Poll one Workday shard and save it for the current workflow dispatch."""

import asyncio
from collections import Counter, defaultdict
import inspect
import json
import logging
import time
from urllib.parse import unquote, urlsplit

import boto3
import httpx

from internharness.cli import now, summarize
from internharness.enrich import extract_workday_detail_fields, parse_detail_response
from internharness.poll import make_http_client, poll_boards
from internharness.registry import load_registry, select_boards
from internharness.state import extract_active_posting_ids, extract_deep_cursors, extract_open_boards
from internharness.workday_details import (
    HostTokenBucket,
    MAX_BACKLOG_BYTES,
    MAX_BACKLOG_ENTRIES,
    MAX_BACKLOG_ENTRY_BYTES,
    MAX_DETAILS_PER_SHARD,
    MAX_SHARD_BYTES,
    build_poll_metrics,
    classify_failure_reason,
    parse_workday_job_page_jsonld_detail,
    valid_listing_hash,
    valid_workday_details,
    workday_job_page_url,
)

STATE_URL = "https://raw.githubusercontent.com/arnoldokoye/internharness/data/state.json"
BACKLOG_URL = "https://raw.githubusercontent.com/arnoldokoye/internharness/data/state/workday_backlog.json"
WRITE_RESERVE_MS = 45_000
DETAIL_SECONDS = 35
BACKLOG_SECONDS = 3
DETAIL_REQUEST_SECONDS = 6
HOST_429_LIMIT = 2
MAX_CONCURRENT_DETAIL_HOSTS = 8
LOG = logging.getLogger(__name__)


def fetch_state():
    response = httpx.get(STATE_URL, timeout=30)
    response.raise_for_status()
    state = response.json()
    if not (
        isinstance(state, dict) and isinstance(state.get("boards"), dict)
        and isinstance(state.get("postings"), dict)
    ):
        raise ValueError("invalid state")
    return state


async def fetch_backlog(client):
    async with client.stream("GET", BACKLOG_URL) as response:
        if response.status_code == 404:
            return []
        response.raise_for_status()
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body.extend(chunk)
            if len(body) > MAX_BACKLOG_BYTES:
                raise ValueError("oversized Workday backlog")
    backlog = json.loads(body)
    if not isinstance(backlog, list) or len(backlog) > MAX_BACKLOG_ENTRIES:
        raise ValueError("invalid Workday backlog")
    return backlog


def backlog_target(item, boards):
    if not isinstance(item, dict):
        return None
    required = {"id", "url", "listing_hash"}
    if not required.issubset(item) or not (set(item) - required).issubset({"sibling_count", "provisional"}):
        return None
    if not valid_listing_hash(item["listing_hash"]):
        return None
    if "sibling_count" in item:
        sibs = item["sibling_count"]
        if type(sibs) is not int or sibs < 0:
            return None
    if "provisional" in item and type(item["provisional"]) is not bool:
        return None
    pid, url = item.get("id"), item.get("url")
    if (
        not isinstance(pid, str) or len(pid) > 1024 or not isinstance(url, str)
        or any(char.isspace() or ord(char) < 32 for char in url)
    ):
        return None
    ats, _, suffix = pid.partition(":")
    board_name, _, posting_key = suffix.partition(":")
    board = boards.get(f"{ats}:{board_name}")
    if not board or not posting_key or not url.startswith(f"{board.cxs}/job/"):
        return None
    try:
        if len(json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode()) > MAX_BACKLOG_ENTRY_BYTES:
            return None
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.query or parsed.fragment or {".", ".."}.intersection(unquote(parsed.path).split("/")):
        return None
    return board


def _empty_detail_stats():
    return {
        "attempted": 0,
        "ok": 0,
        "sibling_filled": 0,
        "jsonld_fallback": 0,
        "failures": {},
        "host_429": {},
    }


async def fetch_details(
    boards,
    results,
    remaining_seconds,
    *,
    transport=None,
    client=None,
    bucket=None,
):
    stats = _empty_detail_stats()
    budget = min(DETAIL_SECONDS, remaining_seconds())
    if budget <= 0 or not results:
        return stats
    loop = asyncio.get_running_loop()
    deadline = loop.time() + budget

    def time_left():
        return min(deadline - loop.time(), remaining_seconds())

    successful = {row["board"]: row for row in results if row["ok"]}
    if not successful:
        return stats
    boards_by_key = {board.key: board for board in boards if board.key in successful}

    active_bucket = bucket if bucket is not None else HostTokenBucket(
        initial_rate=0.5,
        min_rate=0.05,
        max_rate=1.0,
        increase_step=0.05,
        max_429_streak=HOST_429_LIMIT,
        clock=loop.time,
    )
    bucket_deadline = active_bucket._clock() + budget

    async def _run(active_client):
        try:
            backlog = await asyncio.wait_for(fetch_backlog(active_client), min(BACKLOG_SECONDS, time_left()))
        except (TimeoutError, httpx.HTTPError, ValueError, RecursionError) as error:
            LOG.warning("Could not load Workday detail backlog (%s).", type(error).__name__)
            return stats

        by_host = defaultdict(list)
        seen_pids = set()
        for item in backlog:
            board = backlog_target(item, boards_by_key)
            if board is None:
                continue
            pid = item["id"]
            if pid in seen_pids:
                continue
            seen_pids.add(pid)
            by_host[board.host].append((item, board))

        if not by_host:
            return stats

        attempted = set()
        failures = Counter()
        host_sem = asyncio.Semaphore(MAX_CONCURRENT_DETAIL_HOSTS)

        async def _fetch_one(host, item, board):
            pid = item["id"]
            detail = {"outcome": "failed", "listing_hash": item["listing_hash"]}
            statuses = []
            cxs_error = None
            cxs_gone_explicit = False
            saw_429 = False

            # Step 1: CXS detail endpoint (retry once on 429 if host not stopped).
            for cxs_try in range(2):
                if cxs_try > 0:
                    if active_bucket.is_stopped(host):
                        break
                    acquired = await active_bucket.acquire(host, deadline=bucket_deadline)
                    if not acquired:
                        break
                remaining = time_left()
                if remaining <= 0:
                    cxs_error = "TimeoutError"
                    break
                try:
                    response = await asyncio.wait_for(
                        active_client.get(item["url"]),
                        min(DETAIL_REQUEST_SECONDS, remaining),
                    )
                except TimeoutError:
                    active_bucket.stop_host(host)
                    statuses.append(0)
                    cxs_error = "TimeoutError"
                    break
                except (httpx.HTTPError, httpx.InvalidURL, ValueError, RecursionError) as error:
                    statuses.append(0)
                    cxs_error = type(error).__name__
                    break

                status = response.status_code
                statuses.append(status)
                if status == 429:
                    saw_429 = True
                    active_bucket.record_throttle(host, 429, retry_after=response.headers.get("Retry-After"))
                    cxs_error = "HTTP 429"
                    continue
                if 500 <= status < 600:
                    active_bucket.record_throttle(host, status, retry_after=response.headers.get("Retry-After"))
                    cxs_error = f"HTTP {status}"
                    break
                if status != 200:
                    active_bucket.record_client_error(host)
                    cxs_error = f"HTTP {status}"
                    break

                try:
                    payload = response.json()
                except (ValueError, RecursionError):
                    cxs_error = "invalid JSON"
                    break
                outcome, description = parse_detail_response("workday", status, payload)
                if outcome == "ok" and description:
                    enriched = dict(detail, outcome="ok", text=description, source="cxs")
                    extracted = extract_workday_detail_fields(payload)
                    extra = extracted if item.get("provisional") else {
                        k: v for k, v in extracted.items() if k in ("location", "country")
                    }
                    if extra:
                        candidate = dict(enriched, **extra)
                        if valid_workday_details({pid: candidate}, board.key):
                            enriched = candidate
                    if valid_workday_details({pid: enriched}, board.key):
                        active_bucket.record_success(host)
                        detail = enriched
                        stats["ok"] += 1
                        stats["sibling_filled"] += item.get("sibling_count", 0)
                        return detail
                    cxs_error = "invalid detail payload"
                    break
                if outcome == "gone":
                    active_bucket.record_client_error(host)
                    cxs_gone_explicit = True
                    cxs_error = "HTTP 410"
                    break
                cxs_error = description or "empty Workday description"
                break

            # Step 2: Public job page JSON-LD fallback ONLY for non-429 errors.
            if (
                detail["outcome"] != "ok"
                and not saw_429
                and not cxs_gone_explicit
                and not active_bucket.is_stopped(host)
                and time_left() > 0
            ):
                page_url = workday_job_page_url(board, item["url"])
                if page_url and await active_bucket.acquire(host, deadline=bucket_deadline):
                    remaining = time_left()
                    if remaining > 0:
                        try:
                            page_resp = await asyncio.wait_for(
                                active_client.get(
                                    page_url,
                                    headers={"Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8"},
                                    follow_redirects=False,
                                ),
                                min(DETAIL_REQUEST_SECONDS, remaining),
                            )
                            p_status = page_resp.status_code
                            statuses.append(p_status)
                            if p_status == 429:
                                active_bucket.record_throttle(
                                    host, 429, retry_after=page_resp.headers.get("Retry-After"),
                                )
                                cxs_error = "HTTP 429"
                            elif 500 <= p_status < 600:
                                active_bucket.record_throttle(
                                    host, p_status, retry_after=page_resp.headers.get("Retry-After"),
                                )
                                cxs_error = f"HTTP {p_status}"
                            else:
                                p_outcome, p_text, p_fields = parse_workday_job_page_jsonld_detail(p_status, page_resp.text)
                                if p_outcome == "ok" and p_text:
                                    enriched = dict(detail, outcome="ok", text=p_text, source="jsonld")
                                    extra = p_fields if item.get("provisional") else {
                                        k: v for k, v in (p_fields or {}).items() if k in ("location", "country")
                                    }
                                    if extra:
                                        candidate = dict(enriched, **extra)
                                        if valid_workday_details({pid: candidate}, board.key):
                                            enriched = candidate
                                    if valid_workday_details({pid: enriched}, board.key):
                                        active_bucket.record_success(host)
                                        detail = enriched
                                        stats["ok"] += 1
                                        stats["jsonld_fallback"] += 1
                                        stats["sibling_filled"] += item.get("sibling_count", 0)
                                        return detail
                                else:
                                    active_bucket.record_client_error(host)
                                    if p_outcome == "gone":
                                        cxs_error = "HTTP 404"
                                    elif p_text:
                                        cxs_error = p_text
                        except TimeoutError:
                            active_bucket.stop_host(host)
                            statuses.append(0)
                            cxs_error = "TimeoutError"
                        except (httpx.HTTPError, httpx.InvalidURL, ValueError, RecursionError) as error:
                            statuses.append(0)
                            cxs_error = type(error).__name__

            failures[classify_failure_reason(cxs_error, statuses)] += 1
            return detail

        async def _drain_host(host, items):
            async with host_sem:
                for item, board in items:
                    if time_left() <= 0 or active_bucket.is_stopped(host):
                        break
                    if len(attempted) >= MAX_DETAILS_PER_SHARD:
                        break
                    if not await active_bucket.acquire(host, deadline=bucket_deadline):
                        break
                    if len(attempted) >= MAX_DETAILS_PER_SHARD:
                        break
                    pid = item["id"]
                    attempted.add(pid)
                    detail = await _fetch_one(host, item, board)
                    if valid_workday_details({pid: detail}, board.key):
                        successful[board.key].setdefault("workday_details", {})[pid] = detail

        await asyncio.gather(*(_drain_host(host, items) for host, items in by_host.items()))
        stats["attempted"] = len(attempted)
        stats["failures"] = dict(sorted(failures.items()))
        stats["host_429"] = active_bucket.counts_429()
        return stats

    if client is not None:
        return await _run(client)
    async with make_http_client(transport=transport) as owned_client:
        return await _run(owned_client)


def encode_shard(payload):
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode() + b"\n"


def handler(event, context):
    started = time.monotonic()
    shard, total = event["shard"], event["of"]
    boards = select_boards(load_registry(), providers=["workday"], shard=shard, total=total)
    try:
        remote_state = fetch_state()
        cursors = extract_deep_cursors(remote_state)
        open_boards = extract_open_boards(remote_state)
        known_ids = extract_active_posting_ids(remote_state)
    except Exception as error:
        LOG.warning("Could not load Workday cursors (%s). Polling with empty cursors.", type(error).__name__)
        remote_state = None
        cursors = {}
        open_boards = set()
        known_ids = None

    def remaining_poll_seconds():
        return (context.get_remaining_time_in_millis() - WRITE_RESERVE_MS) / 1000

    async def poll_with_details():
        async with make_http_client() as client:
            poll_kwargs = {
                "deep_cursors": cursors,
                "remaining_poll_seconds": remaining_poll_seconds,
            }
            poll_params = inspect.signature(poll_boards).parameters
            if "client" in poll_params:
                poll_kwargs["client"] = client
            if "open_boards" in poll_params and open_boards:
                poll_kwargs["open_boards"] = open_boards
            results = await poll_boards(boards, **poll_kwargs)
            detail_stats = await fetch_details(boards, results, remaining_poll_seconds, client=client)
            return results, detail_stats

    results, detail_stats = asyncio.run(poll_with_details())
    payload = {"schema_version": 1, "observed_at": now(), "results": results}
    body = encode_shard(payload)
    if len(body) > MAX_SHARD_BYTES and any("workday_details" in row for row in results):
        LOG.warning("Workday details would put the shard over the download limit. Saving listings only.")
        for row in results:
            row.pop("workday_details", None)
        body = encode_shard(payload)
    boto3.client("s3").put_object(
        Bucket=event["bucket"],
        Key=event["key"],
        Body=body,
        ContentType="application/json",
    )
    elapsed = time.monotonic() - started
    board_hosts = {board.key: getattr(board, "host", "") for board in boards}
    metrics = build_poll_metrics(
        results,
        board_hosts=board_hosts,
        elapsed_seconds=elapsed,
        shard=shard,
        total=total,
        detail_stats=detail_stats,
        known_posting_ids=known_ids,
    )
    print(json.dumps(metrics, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
    summary = f"Shard {shard}/{total}: " + ", ".join(summarize(results))
    print(summary)
    return summary if results else None
