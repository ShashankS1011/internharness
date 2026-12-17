import io
import json
from threading import Barrier
from types import SimpleNamespace

from botocore.exceptions import ClientError, NoCredentialsError
import httpx
import pytest

from cloud import coordinator, worker
from internharness.registry import shard_index


@pytest.mark.parametrize("state_status", [200, 404])
def test_worker_polls_with_cursors_and_writes_shard(monkeypatch, state_status):
    board = SimpleNamespace(ats="workday", token="acme", key="workday:acme")
    shard = shard_index(board, 8)
    state = {
        "boards": {board.key: {"ats": "workday", "complete": False, "deep_cursors": {"intern": 100}}},
        "postings": {},
    }
    rows = [{"board": board.key, "ats": "workday", "ok": True, "requests": 2, "postings": []}]
    event = {"shard": shard, "of": 8, "bucket": "bucket", "key": f"workday/current/workday-{shard}.json"}
    writes = []

    def get(url, *, timeout):
        assert url == "https://raw.githubusercontent.com/arnoldokoye/internharness/data/state.json"
        return httpx.Response(state_status, json=state, request=httpx.Request("GET", url))

    async def poll(boards, *, deep_cursors):
        assert boards == [board]
        assert deep_cursors == ({board.key: {"intern": 100}} if state_status == 200 else {})
        return rows

    def aws_client(service):
        assert service == "s3"
        return SimpleNamespace(put_object=lambda **kwargs: writes.append(kwargs))

    monkeypatch.setattr(worker, "load_registry", lambda: [board, SimpleNamespace(ats="lever")])
    monkeypatch.setattr(worker, "poll_boards", poll)
    monkeypatch.setattr(worker.httpx, "get", get)
    monkeypatch.setattr(worker.boto3, "client", aws_client)
    monkeypatch.setattr(worker, "now", lambda: "2026-12-17T07:00:00Z")

    assert worker.handler(event, None) == f"Shard {shard}/8: workday: 1/1 boards OK, 0 postings, 2 requests"
    assert len(writes) == 1
    write = writes[0]
    assert write["Bucket"] == event["bucket"]
    assert write["Key"] == event["key"]
    assert write["ContentType"] == "application/json"
    assert json.loads(write["Body"]) == {
        "schema_version": 1, "observed_at": "2026-12-17T07:00:00Z", "results": rows,
    }


def mock_dispatch(monkeypatch, clients):
    requests = []

    def get_parameter(**kwargs):
        assert kwargs == {"Name": "/test/github_token", "WithDecryption": True}
        return {"Parameter": {"Value": "fake-test-token"}}

    def post(url, **kwargs):
        requests.append((url, kwargs))
        return httpx.Response(204)

    monkeypatch.setenv("GITHUB_TOKEN_PARAMETER", "/test/github_token")
    monkeypatch.setenv("GITHUB_REF", "test-ref")
    monkeypatch.setattr(coordinator.boto3, "client", lambda service, **kwargs: clients[service])
    monkeypatch.setattr(coordinator.httpx, "post", post)
    clients["ssm"] = SimpleNamespace(get_parameter=get_parameter)
    return requests


def assert_dispatch(requests, payload):
    [(url, kwargs)] = requests
    assert url == "https://api.github.com/repos/arnoldokoye/internharness/actions/workflows/poll.yml/dispatches"
    assert kwargs["json"] == {"ref": "test-ref", **payload}
    assert kwargs["headers"]["Authorization"] == "Bearer fake-test-token"


@pytest.mark.parametrize("workday", [False, True])
def test_dispatch_without_workday_urls(monkeypatch, workday):
    clients = {}
    if workday:
        def invoke(**kwargs):
            return {"StatusCode": 200, "FunctionError": "Unhandled", "Payload": io.BytesIO(b"{}")}
        clients["lambda"] = SimpleNamespace(invoke=invoke)
        monkeypatch.setenv("WORKER_FUNCTION_NAME", "worker")
        monkeypatch.setenv("SHARD_BUCKET", "bucket")
    requests = mock_dispatch(monkeypatch, clients)

    assert coordinator.handler({"workday": workday}, None) == "Dispatched poll.yml with 0 Workday shards"
    assert_dispatch(requests, {})


def test_coordinator_invokes_in_parallel_and_presigns_only_successful_shards(monkeypatch, caplog):
    monkeypatch.setenv("WORKER_FUNCTION_NAME", "worker")
    monkeypatch.setenv("SHARD_BUCKET", "bucket")
    invocations = []
    signed = []
    barrier = Barrier(8, timeout=5)

    def invoke(*, FunctionName, InvocationType, Payload):
        assert FunctionName == "worker"
        assert InvocationType == "RequestResponse"
        event = json.loads(Payload)
        invocations.append(event)
        barrier.wait()
        if event["shard"] == 1:
            raise ClientError({"Error": {"Code": "TooManyRequestsException", "Message": "hidden"}}, "Invoke")
        response = {"StatusCode": 200, "Payload": io.BytesIO(b'"workday: 1/1 boards OK"')}
        if event["shard"] == 6:
            response["FunctionError"] = "Unhandled"
        return response

    def sign(operation, *, Params, ExpiresIn):
        key = Params["Key"]
        signed.append(key)
        assert operation == "get_object"
        assert Params["Bucket"] == "bucket"
        assert ExpiresIn == 3600
        if key.endswith("-3.json"):
            raise NoCredentialsError()
        return f"https://bucket.s3.us-east-2.amazonaws.com/{key}?fake-signature"

    requests = mock_dispatch(monkeypatch, {
        "lambda": SimpleNamespace(invoke=invoke),
        "s3": SimpleNamespace(generate_presigned_url=sign),
    })

    assert coordinator.handler({"workday": True}, None) == "Dispatched poll.yml with 5 Workday shards"
    assert sorted(event["shard"] for event in invocations) == list(range(8))
    run_ids = {event["key"].split("/")[1] for event in invocations}
    [run_id] = run_ids
    assert all(event == {
        "of": 8, "bucket": "bucket", "shard": event["shard"],
        "key": f"workday/{run_id}/workday-{event['shard']}.json",
    } for event in invocations)
    assert signed == [f"workday/{run_id}/workday-{shard}.json" for shard in [0, 2, 3, 4, 5, 7]]
    urls = [f"https://bucket.s3.us-east-2.amazonaws.com/{key}?fake-signature"
            for key in signed if not key.endswith("-3.json")]
    assert_dispatch(requests, {"inputs": {"workday_urls": json.dumps(urls, separators=(",", ":"))}})
    assert "hidden" not in caplog.text
    assert "fake-signature" not in caplog.text
    assert "fake-test-token" not in caplog.text
