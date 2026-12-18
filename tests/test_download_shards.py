from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import pytest

from cloud import download_shards


SHARD_URL = "https://test-bucket.s3.us-east-2.amazonaws.com/workday/run/workday-0.json"
DETAIL = {"outcome": "ok", "listing_hash": "a" * 64, "text": "Requires Python"}
FAILED = {"outcome": "failed", "listing_hash": "a" * 64}


@pytest.mark.parametrize(("bucket", "url"), [
    (None, SHARD_URL),
    ("other-bucket", SHARD_URL),
    ("test-bucket", SHARD_URL.replace("us-east-2", "us-east-1")),
    ("test-bucket", SHARD_URL.replace(".com/", ".com.example.net/")),
    ("test-bucket", SHARD_URL.replace(".com/", ".com@host.example/")),
    ("test-bucket", SHARD_URL.replace("/workday/", "/other/")),
    ("test-bucket", SHARD_URL.replace("/workday/", "/workday/../")),
])
def test_download_requires_the_configured_workday_s3_prefix(tmp_path, monkeypatch, bucket, url):
    if bucket is None:
        monkeypatch.delenv("IH_SHARD_BUCKET", raising=False)
    else:
        monkeypatch.setenv("IH_SHARD_BUCKET", bucket)

    def unexpected_download(*args, **kwargs):
        pytest.fail("Rejected Workday URLs must not be fetched")

    monkeypatch.setattr(download_shards.subprocess, "run", unexpected_download)
    download_shards.download_shards(json.dumps([url]), tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(("skew_minutes", "accepted"), [(4, True), (6, False)])
def test_download_checks_workday_observation_time(tmp_path, monkeypatch, skew_minutes, accepted):
    monkeypatch.setenv("IH_SHARD_BUCKET", "test-bucket")
    observed_at = datetime.now(timezone.utc) + timedelta(minutes=skew_minutes)
    payload = {
        "schema_version": 1,
        "observed_at": observed_at.isoformat(),
        "results": [{"ats": "workday", "board": "workday:acme", "ok": True, "requests": 1, "postings": []}],
    }

    def fake_curl(command, **kwargs):
        assert command[-2:] == ["--", SHARD_URL + "?X-Amz-Signature=fake"]
        Path(command[command.index("--output") + 1]).write_text(json.dumps(payload), encoding="utf-8")

    monkeypatch.setattr(download_shards.subprocess, "run", fake_curl)
    download_shards.download_shards(json.dumps([SHARD_URL + "?X-Amz-Signature=fake"]), tmp_path)
    assert (tmp_path / "workday-0.json").exists() is accepted


def test_download_checks_byte_limit_before_parsing(tmp_path, monkeypatch):
    monkeypatch.setenv("IH_SHARD_BUCKET", "test-bucket")

    def fake_curl(command, **kwargs):
        assert command[command.index("--max-filesize") + 1] == "20000000"
        output = Path(command[command.index("--output") + 1])
        with output.open("wb") as stream:
            stream.truncate(20_000_001)

    def unexpected_parse(*args, **kwargs):
        pytest.fail("Oversized Workday shards must not be parsed")

    monkeypatch.setattr(download_shards.subprocess, "run", fake_curl)
    monkeypatch.setattr(download_shards, "read_shard", unexpected_parse)
    download_shards.download_shards(json.dumps([SHARD_URL]), tmp_path)
    assert not list(tmp_path.iterdir())


def _workday_result(board, details, *, ok=True):
    posting = {
        "id": f"{board}:listed", "ats": "workday", "company": "Acme", "title": "Software Intern",
        "location": "", "url": "https://acme.wd5.myworkdayjobs.com/Careers/job/Intern",
        "ats_published_at": None, "ats_updated_at": None, "term_guess": None,
        "role_family": "Other", "us_flag": "Unknown",
    }
    return {
        "ats": "workday", "board": board, "ok": ok, "requests": 1,
        "postings": [posting] if ok else [], "workday_details": details,
    }


def _download_results(tmp_path, monkeypatch, results):
    monkeypatch.setenv("IH_SHARD_BUCKET", "test-bucket")
    payload = {
        "schema_version": 1, "observed_at": datetime.now(timezone.utc).isoformat(),
        "results": results,
    }

    def fake_curl(command, **kwargs):
        Path(command[command.index("--output") + 1]).write_text(json.dumps(payload), encoding="utf-8")

    monkeypatch.setattr(download_shards.subprocess, "run", fake_curl)
    download_shards.download_shards(json.dumps([SHARD_URL]), tmp_path)
    return json.loads((tmp_path / "workday-0.json").read_text())["results"]


@pytest.mark.parametrize(("details", "result_ok", "kept"), [
    pytest.param({"workday:acme:R1": DETAIL}, True, True, id="same-board-unlisted-posting"),
    pytest.param({"workday:acme:R1": FAILED}, True, True, id="failed-attempt"),
    pytest.param({"workday:other:R1": DETAIL}, True, False, id="foreign-board"),
    pytest.param({"workday:acme:R1": DETAIL}, False, False, id="failed-listing"),
    pytest.param({"workday:acme:R1": dict(FAILED, outcome="gone")}, True, False, id="legacy-gone"),
    pytest.param({"workday:acme:R1": dict(DETAIL, start_date="2026-02-30")}, True, False, id="invalid-date"),
    pytest.param(
        {"workday:acme:R1": dict(DETAIL, start_date="9999-12-31T23:59:59-23:59")},
        True, False, id="overflowing-date",
    ),
    pytest.param({"workday:acme:R1": dict(DETAIL, text="x" * 20_001)}, True, False, id="oversized-text"),
    pytest.param({"workday:acme:R1": dict(DETAIL, listing_hash="unknown")}, True, False, id="invalid-hash"),
    pytest.param({"workday:acme:R1": dict(DETAIL, text="\ud800")}, True, False, id="surrogate"),
    pytest.param({"workday:acme:R1": dict(DETAIL, text=[])}, True, False, id="wrong-text-type"),
    pytest.param([], True, False, id="wrong-details-type"),
])
def test_download_validates_optional_workday_details(tmp_path, monkeypatch, details, result_ok, kept):
    row = _workday_result("workday:acme", details, ok=result_ok)
    expected = row.copy()
    if not kept:
        expected.pop("workday_details")
    assert _download_results(tmp_path, monkeypatch, [row]) == [expected]


def test_download_keeps_valid_details_from_other_boards_and_drops_legacy_gone(tmp_path, monkeypatch):
    bad = _workday_result("workday:acme", {"workday:other:R1": DETAIL})
    good = _workday_result("workday:other", {
        "workday:other:R1": DETAIL,
        "workday:other:R2": dict(FAILED, outcome="gone"),
    })
    downloaded = _download_results(tmp_path, monkeypatch, [bad, good])
    bad.pop("workday_details")
    good["workday_details"].pop("workday:other:R2")
    assert downloaded == [bad, good]


@pytest.mark.parametrize("over_limit", [False, True])
def test_download_enforces_shard_detail_count_without_losing_listings(tmp_path, monkeypatch, over_limit):
    from internharness.workday_details import MAX_DETAILS_PER_SHARD

    half = MAX_DETAILS_PER_SHARD // 2
    second_count = MAX_DETAILS_PER_SHARD - half + (1 if over_limit else 0)
    rows = [
        _workday_result(board, {f"{board}:R{i}": DETAIL for i in range(count)})
        for board, count in (("workday:acme", half), ("workday:other", second_count))
    ]
    downloaded = _download_results(tmp_path, monkeypatch, rows)
    if not over_limit:
        assert downloaded == rows
    else:
        for row in rows:
            row.pop("workday_details")
        assert downloaded == rows
