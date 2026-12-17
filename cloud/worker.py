"""Poll one Workday shard and save it for the current workflow dispatch."""

import asyncio
import json
import logging
from collections import defaultdict
from urllib.parse import unquote, urlsplit

import boto3
import httpx

from internharness.cli import now, summarize
from internharness.enrich import parse_detail_response
from internharness.poll import CookieFreeTransport, Network, poll_boards
from internharness.registry import load_registry, select_boards
from internharness.state import extract_deep_cursors
from internharness.workday_details import (
    BACKLOG_PER_SHARD, MAX_BACKLOG_BYTES, MAX_BACKLOG_ENTRY_BYTES, MAX_DETAILS_PER_SHARD, MAX_SHARD_BYTES,
    WORKDAY_SHARDS, valid_listing_hash, valid_workday_details,
)

STATE_URL = "https://raw.githubusercontent.com/arnoldokoye/internharness/data/state.json"
BACKLOG_URL = "https://raw.githubusercontent.com/arnoldokoye/internharness/data/state/workday_backlog.json"
WRITE_RESERVE_MS = 45_000
DETAIL_SECONDS = 25
BACKLOG_SECONDS = 3
DETAIL_REQUEST_SECONDS = 6
HOST_429_LIMIT = 2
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
    if not isinstance(backlog, list) or len(backlog) > WORKDAY_SHARDS * BACKLOG_PER_SHARD:
        raise ValueError("invalid Workday backlog")
    return backlog


def backlog_target(item, boards):
    if (
        not isinstance(item, dict) or set(item) != {"id", "url", "listing_hash"}
        or not valid_listing_hash(item["listing_hash"])
    ):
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


async def fetch_details(boards, results, remaining_seconds, *, transport=None):
    budget = min(DETAIL_SECONDS, remaining_seconds())
    if budget <= 0 or not results:
        return
    loop = asyncio.get_running_loop()
    deadline = loop.time() + budget

    def time_left():
        return min(deadline - loop.time(), remaining_seconds())

    successful = {row["board"]: row for row in results if row["ok"]}
    if not successful:
        return
    boards = {board.key: board for board in boards if board.key in successful}
    async with httpx.AsyncClient(
        transport=transport if transport is not None else CookieFreeTransport(trust_env=False),
        headers={"User-Agent": "InternHarness/0.1", "Accept": "application/json, text/plain;q=0.9"},
        timeout=httpx.Timeout(18, connect=8),
        trust_env=False,
    ) as client:
        try:
            backlog = await asyncio.wait_for(fetch_backlog(client), min(BACKLOG_SECONDS, time_left()))
        except (TimeoutError, httpx.HTTPError, ValueError, RecursionError) as error:
            LOG.warning("Could not load Workday detail backlog (%s).", type(error).__name__)
            return

        network = Network(client)
        limited: dict[str, int] = defaultdict(int)
        timed_out = set()
        attempted = set()
        for item in backlog:
            remaining = time_left()
            if remaining <= 0 or len(attempted) >= MAX_DETAILS_PER_SHARD:
                break
            board = backlog_target(item, boards)
            if board is None or board.host in timed_out or limited[board.host] >= HOST_429_LIMIT:
                continue
            pid = item["id"]
            if pid in attempted:
                continue
            attempted.add(pid)
            statuses: list[int] = []
            detail = {"outcome": "failed", "listing_hash": item["listing_hash"]}
            try:
                response = await asyncio.wait_for(
                    network.request_response(
                        "GET", item["url"], None, statuses=statuses, max_429=HOST_429_LIMIT - limited[board.host],
                    ),
                    min(DETAIL_REQUEST_SECONDS, remaining),
                )
                status = response.status_code
                payload = response.json() if status == 200 else None
                outcome, description = parse_detail_response("workday", status, payload)
                if outcome == "ok" and description:
                    enriched = dict(detail, outcome="ok", text=description)
                    if valid_workday_details({pid: enriched}, board.key):
                        detail = enriched
            except TimeoutError:
                timed_out.add(board.host)
            except (httpx.HTTPError, httpx.InvalidURL, ValueError, RecursionError):
                pass
            finally:
                limited[board.host] += statuses.count(429)
            if valid_workday_details({pid: detail}, board.key):
                successful[board.key].setdefault("workday_details", {})[pid] = detail


def encode_shard(payload):
    return json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode() + b"\n"


def handler(event, context):
    shard, total = event["shard"], event["of"]
    boards = select_boards(load_registry(), providers=["workday"], shard=shard, total=total)
    try:
        cursors = extract_deep_cursors(fetch_state())
    except Exception as error:
        LOG.warning("Could not load Workday cursors (%s). Polling with empty cursors.", type(error).__name__)
        cursors = {}

    def remaining_poll_seconds():
        return (context.get_remaining_time_in_millis() - WRITE_RESERVE_MS) / 1000

    async def poll_with_details():
        results = await poll_boards(
            boards, deep_cursors=cursors, remaining_poll_seconds=remaining_poll_seconds,
        )
        await fetch_details(boards, results, remaining_poll_seconds)
        return results

    results = asyncio.run(poll_with_details())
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
    summary = f"Shard {shard}/{total}: " + ", ".join(summarize(results))
    print(summary)
    return summary if results else None
