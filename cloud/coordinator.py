"""Fan out Workday polling and dispatch the GitHub workflow with fresh shard URLs."""

from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import closing
import json
import logging
import os
import re
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
import httpx

from internharness.workday_details import WORKDAY_SHARDS

WORKFLOW_URL = "https://api.github.com/repos/arnoldokoye/internharness/actions/workflows/poll.yml"
SHARD_COUNT = WORKDAY_SHARDS
DISPATCH_RESERVE_MS = 45_000
LOG = logging.getLogger(__name__)


def invoke_worker(client, worker, bucket, run_id, shard):
    key = f"workday/{run_id}/workday-{shard}.json"
    event = {"shard": shard, "of": SHARD_COUNT, "bucket": bucket, "key": key}
    try:
        response = client.invoke(
            FunctionName=worker,
            InvocationType="RequestResponse",
            Payload=json.dumps(event).encode(),
        )
        with closing(response["Payload"]) as payload:
            if response["StatusCode"] == 200 and not response.get("FunctionError"):
                summary = json.load(payload)
                if isinstance(summary, str) and summary:
                    return key
        LOG.warning("Workday shard %d returned a worker error", shard)
    except (BotoCoreError, ClientError, ValueError) as error:
        LOG.warning("Workday shard %d invocation failed (%s)", shard, type(error).__name__)
    return None


SHARD_REGION = "us-east-2"


def shard_s3_client():
    """Sign on the regional virtual-hosted endpoint; the workflow only accepts that host."""
    return boto3.client(
        "s3",
        region_name=SHARD_REGION,
        endpoint_url=f"https://s3.{SHARD_REGION}.amazonaws.com",
        config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
    )


def workday_urls(context):
    worker = os.environ["WORKER_FUNCTION_NAME"]
    bucket = os.environ["SHARD_BUCKET"]
    run_id = uuid4().hex
    client = boto3.client(
        "lambda", config=Config(connect_timeout=5, read_timeout=630, retries={"total_max_attempts": 1})
    )
    # Workday rate-limits concurrent shards from Lambda (one shard alone: 167/187 boards OK; all eight at
    # once: 39/187), so shards run one at a time by default.
    concurrency = min(SHARD_COUNT, max(1, int(os.environ.get("WORKER_CONCURRENCY", "1"))))
    pool = ThreadPoolExecutor(max_workers=concurrency)
    try:
        tasks = [pool.submit(invoke_worker, client, worker, bucket, run_id, shard)
                 for shard in range(SHARD_COUNT)]
        timeout = max(0, (context.get_remaining_time_in_millis() - DISPATCH_RESERVE_MS) / 1000)
        done, pending = wait(tasks, timeout=timeout)
        if pending:
            LOG.warning("Workday dispatch deadline reached with %d pending shards", len(pending))
        keys = [key for task in tasks if task in done and (key := task.result())]
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    if not keys:
        return []

    s3 = shard_s3_client()
    urls = []
    for key in keys:
        try:
            urls.append(s3.generate_presigned_url(
                "get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=3600
            ))
        except (BotoCoreError, ClientError) as error:
            LOG.warning("Workday object %s could not be presigned (%s)", key, type(error).__name__)
    return urls


def github_request(request, endpoint, token, operation, **kwargs):
    try:
        response = request(
            f"{WORKFLOW_URL}/{endpoint}",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2026-03-10",
            },
            timeout=20,
            **kwargs,
        )
    except Exception:
        # HTTP client errors can include the Authorization header.
        raise RuntimeError(f"GitHub workflow {operation} transport failed") from None
    if not response.is_success:
        raise RuntimeError(f"GitHub workflow {operation} failed with HTTP {response.status_code}")
    return response


def fast_poll_pending(token):
    for status in ("queued", "in_progress"):
        response = github_request(
            httpx.get, "runs", token, "run lookup", params={"status": status, "per_page": 1},
        )
        try:
            runs = response.json()["workflow_runs"]
            if not isinstance(runs, list):
                raise TypeError("expected a run list")
        except (ValueError, KeyError, TypeError):
            raise RuntimeError("GitHub workflow run lookup returned invalid data") from None
        if runs:
            return True
    return False


def dispatch(token, urls):
    payload = {"ref": os.environ.get("GITHUB_REF", "main")}
    if urls:
        payload["inputs"] = {"workday_urls": json.dumps(urls, separators=(",", ":"))}
    github_request(httpx.post, "dispatches", token, "dispatch", json=payload)


def handler(event, context):
    with_workday = event["workday"]
    if type(with_workday) is not bool:
        raise ValueError("workday must be a boolean")
    token = boto3.client("ssm").get_parameter(
        Name=os.environ.get("GITHUB_TOKEN_PARAMETER", "/internharness/github_token"),
        WithDecryption=True,
    )["Parameter"]["Value"].strip()
    if not re.fullmatch(r"(?:github_pat_|ghp_)[!-~]+", token):
        raise ValueError("Invalid GitHub token")
    if not with_workday and fast_poll_pending(token):
        summary = "Skipped fast dispatch because poll.yml is queued or in progress"
        print(summary)
        return summary
    urls = workday_urls(context) if with_workday else []
    if with_workday:
        if urls:
            print(f"Workday tick produced {len(urls)} successful shards")
        else:
            LOG.error("Workday tick produced 0 successful shards")
    dispatch(token, urls)
    summary = f"Dispatched poll.yml with {len(urls)} Workday shards"
    print(summary)
    return summary
