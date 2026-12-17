"""Poll one Workday shard and save it for the current workflow dispatch."""

import asyncio
import json
import logging

import boto3
import httpx

from internharness.cli import now, summarize
from internharness.poll import poll_boards
from internharness.registry import load_registry, select_boards
from internharness.state import extract_deep_cursors

STATE_URL = "https://raw.githubusercontent.com/arnoldokoye/internharness/data/state.json"
WRITE_RESERVE_MS = 45_000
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

    results = asyncio.run(poll_boards(
        boards, deep_cursors=cursors, remaining_poll_seconds=remaining_poll_seconds,
    ))
    payload = {"schema_version": 1, "observed_at": now(), "results": results}
    boto3.client("s3").put_object(
        Bucket=event["bucket"],
        Key=event["key"],
        Body=json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode() + b"\n",
        ContentType="application/json",
    )
    summary = f"Shard {shard}/{total}: " + ", ".join(summarize(results))
    print(summary)
    return summary if results else None
