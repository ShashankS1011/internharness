from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import pytest

from cloud import download_shards


SHARD_URL = "https://test-bucket.s3.us-east-2.amazonaws.com/workday/run/workday-0.json"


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


@pytest.mark.parametrize(("board", "delta", "result_ok", "accepted"), [
    ("workday:acme", {}, True, True),
    ("workday:other", {}, True, False),
    ("workday:acme", {}, False, False),
    ("workday:acme", {"outcome": "gone"}, True, False),
    ("workday:acme", {"start_date": "2026-02-30"}, True, False),
    ("workday:acme", {"text": "x" * 20_001}, True, False),
    ("workday:acme", {"listing_hash": "unknown"}, True, False),
    ("workday:acme", {"text": "\ud800"}, True, False),
])
def test_download_validates_optional_workday_details(tmp_path, monkeypatch, board, delta, result_ok, accepted):
    monkeypatch.setenv("IH_SHARD_BUCKET", "test-bucket")
    detail = {"outcome": "ok", "listing_hash": "a" * 64, "text": "Requires Python", "start_date": None}
    detail.update(delta)
    payload = {
        "schema_version": 1, "observed_at": datetime.now(timezone.utc).isoformat(),
        "results": [{
            "ats": "workday", "board": board, "ok": result_ok, "requests": 1, "postings": [],
            "workday_details": {"workday:acme:R1": detail},
        }],
    }

    def fake_curl(command, **kwargs):
        Path(command[command.index("--output") + 1]).write_text(json.dumps(payload), encoding="utf-8")

    monkeypatch.setattr(download_shards.subprocess, "run", fake_curl)
    download_shards.download_shards(json.dumps([SHARD_URL]), tmp_path)
    assert (tmp_path / "workday-0.json").exists() is accepted
