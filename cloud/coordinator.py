"""Fan out Workday polling and dispatch the GitHub workflow with fresh shard URLs."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import logging
import os
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
import httpx

DISPATCH_URL = "https://api.github.com/repos/arnoldokoye/internharness/actions/workflows/poll.yml/dispatches"
SHARD_COUNT = 8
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


def workday_urls():
    worker = os.environ["WORKER_FUNCTION_NAME"]
    bucket = os.environ["SHARD_BUCKET"]
    run_id = uuid4().hex
    client = boto3.client(
        "lambda", config=Config(read_timeout=330, retries={"total_max_attempts": 1})
    )
    with ThreadPoolExecutor(max_workers=SHARD_COUNT) as pool:
        tasks = [pool.submit(invoke_worker, client, worker, bucket, run_id, shard)
                 for shard in range(SHARD_COUNT)]
        keys = [key for task in tasks if (key := task.result())]
    if not keys:
        return []

    s3 = boto3.client("s3", config=Config(signature_version="s3v4"))
    urls = []
    for key in keys:
        try:
            urls.append(s3.generate_presigned_url(
                "get_object", Params={"Bucket": bucket, "Key": key}, ExpiresIn=3600
            ))
        except (BotoCoreError, ClientError) as error:
            LOG.warning("Workday object %s could not be presigned (%s)", key, type(error).__name__)
    return urls


def dispatch(token, urls):
    payload = {"ref": os.environ.get("GITHUB_REF", "main")}
    if urls:
        payload["inputs"] = {"workday_urls": json.dumps(urls, separators=(",", ":"))}
    response = httpx.post(
        DISPATCH_URL,
        json=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2026-03-10",
        },
        timeout=20,
    )
    if not response.is_success:
        raise RuntimeError(f"GitHub workflow dispatch failed with HTTP {response.status_code}")


def handler(event, _context):
    with_workday = event["workday"]
    if type(with_workday) is not bool:
        raise ValueError("workday must be a boolean")
    token = boto3.client("ssm").get_parameter(
        Name=os.environ.get("GITHUB_TOKEN_PARAMETER", "/internharness/github_token"),
        WithDecryption=True,
    )["Parameter"]["Value"]
    urls = workday_urls() if with_workday else []
    dispatch(token, urls)
    summary = f"Dispatched poll.yml with {len(urls)} Workday shards"
    print(summary)
    return summary
