import asyncio
import io
import json
from threading import Barrier, Event
import traceback
from types import SimpleNamespace

from botocore.exceptions import ClientError, NoCredentialsError
import httpx
import pytest

from cloud import coordinator, worker
from internharness import poll
from internharness.registry import Board, shard_index

LAMBDA_CONTEXT = SimpleNamespace(get_remaining_time_in_millis=lambda: 900_000)


@pytest.mark.parametrize("state_status", [200, 404, 503, "bad JSON", "bad state"])
def test_worker_polls_with_cursors_and_writes_shard(monkeypatch, caplog, state_status):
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
        if state_status == "bad JSON":
            return httpx.Response(200, content=b"<html>", request=httpx.Request("GET", url))
        if state_status == "bad state":
            return httpx.Response(200, json={"boards": []}, request=httpx.Request("GET", url))
        return httpx.Response(state_status, json=state, request=httpx.Request("GET", url))

    async def poll(boards, *, deep_cursors, remaining_poll_seconds):
        assert boards == [board]
        assert deep_cursors == ({board.key: {"intern": 100}} if state_status == 200 else {})
        assert remaining_poll_seconds() == 555
        return rows

    async def fetch_backlog(client):
        return []

    def aws_client(service):
        assert service == "s3"
        return SimpleNamespace(put_object=lambda **kwargs: writes.append(kwargs))

    monkeypatch.setattr(worker, "load_registry", lambda: [board, SimpleNamespace(ats="lever")])
    monkeypatch.setattr(worker, "poll_boards", poll)
    monkeypatch.setattr(worker, "fetch_backlog", fetch_backlog)
    monkeypatch.setattr(worker.httpx, "get", get)
    monkeypatch.setattr(worker.boto3, "client", aws_client)
    monkeypatch.setattr(worker, "now", lambda: "2026-12-17T07:00:00Z")

    context = SimpleNamespace(get_remaining_time_in_millis=lambda: 600_000)
    assert worker.handler(event, context) == f"Shard {shard}/8: workday: 1/1 boards OK, 0 postings, 2 requests"
    assert ("Polling with empty cursors" in caplog.text) == (state_status != 200)
    assert len(writes) == 1
    write = writes[0]
    assert write["Bucket"] == event["bucket"]
    assert write["Key"] == event["key"]
    assert write["ContentType"] == "application/json"
    assert json.loads(write["Body"]) == {
        "schema_version": 1, "observed_at": "2026-12-17T07:00:00Z", "results": rows,
    }


def test_budgeted_poll_keeps_finished_boards_and_omits_unfinished_ones(monkeypatch):
    started = []
    budget = 0.01

    async def poll_board(network, board, **kwargs):
        nonlocal budget
        started.append(board)
        if board.key == "slow":
            await asyncio.Event().wait()
        budget = 0
        return {"board": board.key, "ok": True}

    monkeypatch.setattr(poll, "poll_board", poll_board)
    boards = [SimpleNamespace(key=key) for key in ("slow", "fast", "late")]
    results = asyncio.run(poll.poll_boards(
        boards, transport=httpx.MockTransport(lambda request: None),
        remaining_poll_seconds=lambda: budget,
    ))

    assert started == boards[:2]
    assert results == [{"board": "fast", "ok": True}]


def test_worker_details_only_fetch_its_successful_boards_and_stop_repeated_429():
    limited, healthy, outside, failed = [
        Board(token, "workday", token, "wd5", "careers")
        for token in ("limited", "healthy", "outside", "failed")
    ]
    results = [
        {"board": board.key, "ok": board is not failed} for board in (limited, healthy, failed)
    ]
    backlog = [
        {"id": f"{board.key}:{key}", "url": f"{board.cxs}/job/{key}", "listing_hash": "a" * 64}
        for board, key in (
            (limited, "first"), (limited, "skipped"), (outside, "foreign"),
            (failed, "skipped"), (healthy, "open"), (healthy, "gone"), (healthy, "expired"),
            (healthy, "closure-message"), (healthy, "empty"),
        )
    ]
    backlog[:0] = [
        dict(backlog[4], url="https://example.test/job/injected"),
        dict(backlog[4], url=f"{healthy.cxs}/job/" + "x" * worker.MAX_BACKLOG_ENTRY_BYTES),
    ]
    requested = []

    def respond(request):
        url = str(request.url)
        if url == worker.BACKLOG_URL:
            return httpx.Response(200, json=backlog)
        requested.append(url)
        if request.url.host == limited.host:
            return httpx.Response(429, headers={"Retry-After": "0"})
        if url.endswith("/gone"):
            return httpx.Response(404)
        if url.endswith("/expired"):
            return httpx.Response(410)
        if url.endswith("/closure-message"):
            return httpx.Response(200, json={"message": "This job is no longer available."})
        if url.endswith("/empty"):
            return httpx.Response(200, json={"jobPostingInfo": {}})
        return httpx.Response(200, json={
            "jobPostingInfo": {"jobDescription": "<p>Requires Python</p>", "startDate": "2026-12-17"},
        })

    from internharness.workday_details import HostTokenBucket

    now_t = [0.0]

    async def fast_sleep(sec):
        now_t[0] += sec

    bucket = HostTokenBucket(clock=lambda: now_t[0], sleeper=fast_sleep)
    asyncio.run(worker.fetch_details(
        [limited, healthy, failed], results, lambda: 30, transport=httpx.MockTransport(respond), bucket=bucket,
    ))
    # Limited host gets 2 CXS 429s and stops (never hits job page or skipped item).
    assert [u for u in requested if limited.host in u] == [f"{limited.cxs}/job/first"] * 2
    assert not any(outside.host in u or failed.host in u for u in requested)
    # Healthy host fetches CXS first, and tries job page once only on non-429 non-explicit-gone failures.
    healthy_reqs = [u for u in requested if healthy.host in u]
    assert healthy_reqs == [
        f"{healthy.cxs}/job/open",
        f"{healthy.cxs}/job/gone",
        f"https://{healthy.host}/careers/job/gone",
        f"{healthy.cxs}/job/expired",
        f"https://{healthy.host}/careers/job/expired",
        f"{healthy.cxs}/job/closure-message",
        f"{healthy.cxs}/job/empty",
        f"https://{healthy.host}/careers/job/empty",
    ]
    assert results[0]["workday_details"] == {
        f"{limited.key}:first": {"outcome": "failed", "listing_hash": "a" * 64},
    }
    assert "workday_details" not in results[2]
    assert results[1]["workday_details"] == {
        f"{healthy.key}:open": {
            "outcome": "ok", "listing_hash": "a" * 64, "text": "Requires Python", "source": "cxs",
        },
        f"{healthy.key}:gone": {"outcome": "failed", "listing_hash": "a" * 64},
        f"{healthy.key}:expired": {"outcome": "failed", "listing_hash": "a" * 64},
        f"{healthy.key}:closure-message": {"outcome": "failed", "listing_hash": "a" * 64},
        f"{healthy.key}:empty": {"outcome": "failed", "listing_hash": "a" * 64},
    }


@pytest.mark.parametrize("backlog_status", [200, 404, 503])
def test_worker_details_cancel_at_budget_and_skip_at_write_reserve(backlog_status):
    board = Board("acme", "workday", "acme", "wd5", "careers")
    results = [{"board": board.key, "ok": True}]
    requested = []
    cancelled = []

    async def respond(request):
        requested.append(str(request.url))
        if str(request.url) == worker.BACKLOG_URL:
            return httpx.Response(backlog_status, json=[
                {"id": f"{board.key}:{key}", "url": f"{board.cxs}/job/{key}", "listing_hash": "a" * 64}
                for key in ("slow", "skipped")
            ])
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(True)

    transport = httpx.MockTransport(respond)
    asyncio.run(worker.fetch_details([board], results, lambda: 0, transport=transport))
    assert requested == []
    asyncio.run(worker.fetch_details([board], results, lambda: 0.05, transport=transport))
    assert requested == [worker.BACKLOG_URL] + ([f"{board.cxs}/job/slow"] if backlog_status == 200 else [])
    assert bool(cancelled) == (backlog_status == 200)
    assert results[0].get("workday_details", {}) == (
        {f"{board.key}:slow": {"outcome": "failed", "listing_hash": "a" * 64}}
        if backlog_status == 200 else {}
    )


def mock_dispatch(monkeypatch, clients, *, token=" ghp_fake-test-token\n", pending=None):
    requests = []
    lookups = []

    def get_parameter(**kwargs):
        assert kwargs == {"Name": "/test/github_token", "WithDecryption": True}
        return {"Parameter": {"Value": token}}

    def post(url, **kwargs):
        requests.append((url, kwargs))
        return httpx.Response(204)

    def get(url, *, headers, timeout, params):
        assert url == "https://api.github.com/repos/arnoldokoye/internharness/actions/workflows/poll.yml/runs"
        assert headers["Authorization"] == "Bearer ghp_fake-test-token"
        assert params["per_page"] == 1
        lookups.append(params["status"])
        return httpx.Response(200, json={"workflow_runs": [{}] if params["status"] == pending else []})

    monkeypatch.setenv("GITHUB_TOKEN_PARAMETER", "/test/github_token")
    monkeypatch.setenv("GITHUB_REF", "test-ref")
    monkeypatch.setattr(coordinator.boto3, "client", lambda service, **kwargs: clients[service])
    monkeypatch.setattr(coordinator.httpx, "post", post)
    monkeypatch.setattr(coordinator.httpx, "get", get)
    clients["ssm"] = SimpleNamespace(get_parameter=get_parameter)
    return requests, lookups


def assert_dispatch(requests, payload):
    [(url, kwargs)] = requests
    assert url == "https://api.github.com/repos/arnoldokoye/internharness/actions/workflows/poll.yml/dispatches"
    assert kwargs["json"] == {"ref": "test-ref", **payload}
    assert kwargs["headers"]["Authorization"] == "Bearer ghp_fake-test-token"


@pytest.mark.parametrize("workday", [False, True])
def test_dispatch_without_workday_urls(monkeypatch, caplog, workday):
    clients = {}
    if workday:
        def invoke(**kwargs):
            return {"StatusCode": 200, "FunctionError": "Unhandled", "Payload": io.BytesIO(b"{}")}
        clients["lambda"] = SimpleNamespace(invoke=invoke)
        monkeypatch.setenv("WORKER_FUNCTION_NAME", "worker")
        monkeypatch.setenv("SHARD_BUCKET", "bucket")
    requests, lookups = mock_dispatch(monkeypatch, clients, pending="queued" if workday else None)

    assert coordinator.handler({"workday": workday}, LAMBDA_CONTEXT) == "Dispatched poll.yml with 0 Workday shards"
    assert_dispatch(requests, {})
    assert lookups == ([] if workday else ["queued", "in_progress"])
    logged_zero_shards = any(
        record.levelname == "ERROR" and record.message == "Workday tick produced 0 successful shards"
        for record in caplog.records
    )
    assert logged_zero_shards == workday


@pytest.mark.parametrize("status, lookups_expected", [
    ("queued", ["queued"]), ("in_progress", ["queued", "in_progress"]),
])
def test_fast_tick_skips_dispatch_when_poll_pending(monkeypatch, status, lookups_expected):
    requests, lookups = mock_dispatch(monkeypatch, {}, pending=status)

    assert coordinator.handler({"workday": False}, LAMBDA_CONTEXT).startswith("Skipped fast dispatch")
    assert lookups == lookups_expected
    assert not requests


def test_malformed_token_is_omitted_from_error_and_traceback(monkeypatch):
    token = "github_pat_fake secret"
    requests, lookups = mock_dispatch(monkeypatch, {}, token=token)

    with pytest.raises(ValueError, match="Invalid GitHub token") as failure:
        coordinator.handler({"workday": False}, LAMBDA_CONTEXT)

    assert not requests and not lookups
    assert token not in str(failure.value)
    assert token not in "".join(traceback.format_exception(failure.value))


def test_dispatch_transport_error_suppresses_token_and_exception_chain(monkeypatch):
    token = "github_pat_fake_secret"
    mock_dispatch(monkeypatch, {}, token=token)

    def post(*args, **kwargs):
        raise httpx.LocalProtocolError(f"Malformed header: {kwargs['headers']['Authorization']}")

    monkeypatch.setattr(coordinator.httpx, "post", post)

    with pytest.raises(RuntimeError, match="GitHub workflow dispatch transport failed") as failure:
        coordinator.dispatch(token, [])

    assert token not in str(failure.value)
    assert token not in "".join(traceback.format_exception(failure.value))
    assert failure.value.__suppress_context__


def test_coordinator_invokes_in_parallel_and_presigns_only_successful_shards(monkeypatch, caplog):
    monkeypatch.setenv("WORKER_CONCURRENCY", "8")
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

    requests, lookups = mock_dispatch(monkeypatch, {
        "lambda": SimpleNamespace(invoke=invoke),
        "s3": SimpleNamespace(generate_presigned_url=sign),
    })

    assert coordinator.handler({"workday": True}, LAMBDA_CONTEXT) == "Dispatched poll.yml with 5 Workday shards"
    assert not lookups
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


def test_coordinator_dispatches_completed_shards_when_deadline_expires(monkeypatch):
    monkeypatch.setenv("WORKER_FUNCTION_NAME", "worker")
    monkeypatch.setenv("SHARD_BUCKET", "bucket")
    release = Event()

    def invoke(**kwargs):
        if json.loads(kwargs["Payload"])["shard"] != 0:
            assert release.wait(timeout=5)
        return {"StatusCode": 200, "Payload": io.BytesIO(b'"finished"')}

    def wait(tasks, *, timeout):
        assert timeout == 1.25
        tasks[0].result(timeout=5)
        return {tasks[0]}, set(tasks[1:])

    monkeypatch.setattr(coordinator, "wait", wait)
    requests, _ = mock_dispatch(monkeypatch, {
        "lambda": SimpleNamespace(invoke=invoke),
        "s3": SimpleNamespace(generate_presigned_url=lambda _, *, Params, ExpiresIn: Params["Key"]),
    })
    context = SimpleNamespace(get_remaining_time_in_millis=lambda: 46_250)
    try:
        assert coordinator.handler({"workday": True}, context) == "Dispatched poll.yml with 1 Workday shards"
        assert not release.is_set()
        [key] = json.loads(requests[0][1]["json"]["inputs"]["workday_urls"])
        assert key.endswith("/workday-0.json")
    finally:
        release.set()


def test_real_presigned_url_passes_download_host_check(monkeypatch):
    from urllib.parse import urlsplit

    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "AKIAEXAMPLEEXAMPLE")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "example-secret")
    monkeypatch.delenv("AWS_SESSION_TOKEN", raising=False)
    url = coordinator.shard_s3_client().generate_presigned_url(
        "get_object", Params={"Bucket": "ih-shards", "Key": "workday/run/workday-3.json"}, ExpiresIn=60
    )
    parts = urlsplit(url)
    assert parts.scheme == "https"
    assert parts.hostname == "ih-shards.s3.us-east-2.amazonaws.com"
    assert parts.path == "/workday/run/workday-3.json"


def test_coordinator_runs_shards_one_at_a_time_by_default(monkeypatch):
    monkeypatch.delenv("WORKER_CONCURRENCY", raising=False)
    monkeypatch.setenv("WORKER_FUNCTION_NAME", "worker")
    monkeypatch.setenv("SHARD_BUCKET", "bucket")
    active = {"now": 0, "max": 0}
    from threading import Lock
    lock = Lock()

    def fake_invoke(_client, _worker, _bucket, run_id, shard):
        with lock:
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
        __import__("time").sleep(0.05)
        with lock:
            active["now"] -= 1
        return None

    monkeypatch.setattr(coordinator, "invoke_worker", fake_invoke)
    monkeypatch.setattr(coordinator.boto3, "client", lambda *a, **k: SimpleNamespace())
    assert coordinator.workday_urls(LAMBDA_CONTEXT) == []
    assert active["max"] == 1


def test_worker_details_jsonld_fallback_non_429_only_and_sibling_metrics():
    from internharness.workday_details import HostTokenBucket

    b_fallback = Board("Inmar", "workday", "inmar", "wd1", "inmarcareers")
    b_limited = Board("Limited", "workday", "limited", "wd5", "careers")
    results = [
        {"board": b_fallback.key, "ok": True},
        {"board": b_limited.key, "ok": True},
    ]
    backlog = [
        {
            "id": f"{b_fallback.key}:R404",
            "url": f"{b_fallback.cxs}/job/R404",
            "listing_hash": "b" * 64,
            "sibling_count": 14,
        },
        {
            "id": f"{b_fallback.key}:R400",
            "url": f"{b_fallback.cxs}/job/R400",
            "listing_hash": "c" * 64,
        },
        {
            "id": f"{b_limited.key}:R429",
            "url": f"{b_limited.cxs}/job/R429",
            "listing_hash": "d" * 64,
        },
    ]
    seen_urls = []
    seen_accept_encoding = []

    job_page_html = (
        '<html><head><script type="application/ld+json">'
        '{"@type":"JobPosting","description":"<p>Build distributed systems in Python.</p>"}'
        "</script></head></html>"
    )

    def respond(request):
        url = str(request.url)
        seen_accept_encoding.append(request.headers.get("accept-encoding"))
        if url == worker.BACKLOG_URL:
            return httpx.Response(200, json=backlog)
        seen_urls.append(url)
        if request.url.host == b_limited.host:
            return httpx.Response(429, headers={"Retry-After": "0"})
        if url.endswith("/wday/cxs/inmar/inmarcareers/job/R404"):
            return httpx.Response(404)
        if url.endswith("/wday/cxs/inmar/inmarcareers/job/R400"):
            return httpx.Response(400)
        if url.startswith(f"https://{b_fallback.host}/inmarcareers/job/"):
            return httpx.Response(200, text=job_page_html)
        raise AssertionError(f"Unexpected URL: {url}")

    now_t = [0.0]

    async def fast_sleep(sec):
        now_t[0] += sec

    bucket = HostTokenBucket(clock=lambda: now_t[0], sleeper=fast_sleep)
    stats = asyncio.run(worker.fetch_details(
        [b_fallback, b_limited],
        results,
        lambda: 30,
        transport=httpx.MockTransport(respond),
        bucket=bucket,
    ))
    assert all("gzip" in (enc or "") for enc in seen_accept_encoding)
    # 429 host MUST NEVER hit the public job page fallback.
    assert not any(f"https://{b_limited.host}/careers/job/" in u for u in seen_urls)
    assert [u for u in seen_urls if b_limited.host in u] == [f"{b_limited.cxs}/job/R429"] * 2

    # Non-429 CXS errors (404 and 400) fell back once to the public job page and parsed JSON-LD.
    assert results[0]["workday_details"][f"{b_fallback.key}:R404"] == {
        "outcome": "ok",
        "listing_hash": "b" * 64,
        "text": "Build distributed systems in Python.",
        "source": "jsonld",
    }
    assert results[0]["workday_details"][f"{b_fallback.key}:R400"]["source"] == "jsonld"
    assert stats["attempted"] == 3
    assert stats["ok"] == 2
    assert stats["jsonld_fallback"] == 2
    assert stats["sibling_filled"] == 14
    assert stats["host_429"] == {b_limited.host: 2}
    assert stats["failures"] == {"http_429": 1}


def test_worker_handler_reuses_client_and_emits_structured_json_line(monkeypatch, capsys):
    board_ok = Board("Acme", "workday", "acme", "wd5", "careers")
    board_fail = Board("Blocked", "workday", "blocked", "wd1", "jobs")
    shard = shard_index(board_ok, 8)
    # Force both boards onto the same shard via monkeypatched select_boards.
    seen_clients = []

    async def fake_poll(boards, *, deep_cursors, remaining_poll_seconds, client=None):
        seen_clients.append(client)
        assert client is not None
        assert "gzip" in client.headers.get("accept-encoding", "")
        return [
            {"board": board_ok.key, "ats": "workday", "ok": True, "requests": 2, "postings": [], "statuses": [200, 200]},
            {"board": board_fail.key, "ats": "workday", "ok": False, "error": "HTTP 429, retry budget exhausted",
             "requests": 3, "postings": [], "statuses": [429, 429, 429]},
        ]

    async def fake_fetch_details(boards, results, remaining_poll_seconds, *, client=None):
        seen_clients.append(client)
        return {
            "attempted": 5, "ok": 4, "sibling_filled": 22, "jsonld_fallback": 1,
            "failures": {"parse": 1}, "host_429": {board_ok.host: 1},
        }

    monkeypatch.setattr(worker, "load_registry", lambda: [board_ok, board_fail])
    monkeypatch.setattr(worker, "select_boards", lambda boards, **kwargs: [board_ok, board_fail])
    monkeypatch.setattr(worker, "fetch_state", lambda: {"boards": {}, "postings": {}})
    monkeypatch.setattr(worker, "poll_boards", fake_poll)
    monkeypatch.setattr(worker, "fetch_details", fake_fetch_details)
    monkeypatch.setattr(worker.boto3, "client", lambda service: SimpleNamespace(put_object=lambda **k: None))
    monkeypatch.setattr(worker, "now", lambda: "2026-12-18T00:00:00Z")

    event = {"shard": shard, "of": 8, "bucket": "b", "key": f"workday/r/workday-{shard}.json"}
    context = SimpleNamespace(get_remaining_time_in_millis=lambda: 600_000)
    worker.handler(event, context)

    # Exactly one AsyncClient was created and shared between poll_boards and fetch_details.
    assert len(seen_clients) == 2 and seen_clients[0] is seen_clients[1]

    lines = [line for line in capsys.readouterr().out.splitlines() if line.strip()]
    json_lines = [json.loads(line) for line in lines if line.startswith("{")]
    assert len(json_lines) == 1
    metrics = json_lines[0]
    assert metrics["event"] == "shard_summary"
    assert metrics["shard"] == shard
    assert metrics["of"] == 8
    assert metrics["boards_attempted"] == 2
    assert metrics["boards_ok"] == 1
    assert metrics["board_failures"] == {"http_429": 1}
    assert metrics["details_attempted"] == 5
    assert metrics["details_ok"] == 4
    assert metrics["details_sibling_filled"] == 22
    assert metrics["details_jsonld_fallback"] == 1
    assert metrics["detail_failures"] == {"parse": 1}
    assert metrics["top_429_hosts"] == [
        {"host": board_fail.host, "count": 3},
        {"host": board_ok.host, "count": 1},
    ]
    assert isinstance(metrics["elapsed_seconds"], (int, float))
