"""Poll one Workday shard and save it for the current workflow dispatch."""

import asyncio
import json

import boto3
import httpx

from internharness.cli import now, summarize
from internharness.poll import poll_boards
from internharness.registry import load_registry, select_boards
from internharness.state import empty_state, extract_deep_cursors

STATE_URL = "https://raw.githubusercontent.com/arnoldokoye/internharness/data/state.json"


def fetch_state():
    response = httpx.get(STATE_URL, timeout=30)
    if response.status_code == 404:
        return empty_state()
    response.raise_for_status()
    return response.json()


def handler(event, _context):
    shard, total = event["shard"], event["of"]
    boards = select_boards(load_registry(), providers=["workday"], shard=shard, total=total)
    cursors = extract_deep_cursors(fetch_state())
    results = asyncio.run(poll_boards(boards, deep_cursors=cursors))
    payload = {"schema_version": 1, "observed_at": now(), "results": results}
    boto3.client("s3").put_object(
        Bucket=event["bucket"],
        Key=event["key"],
        Body=json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode() + b"\n",
        ContentType="application/json",
    )
    summary = f"Shard {shard}/{total}: " + ", ".join(summarize(results))
    print(summary)
    return summary
