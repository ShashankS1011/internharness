"""Sync and read immutable snapshots of the public feed and description cache."""

from __future__ import annotations

import gzip
import io
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from ..enrich import sha256_text
from ..feed import validate_feed
from .demand import build_index
from .local import atomic_write, json_bytes, writer_lock

REF_URL = "https://api.github.com/repos/arnoldokoye/internharness/git/ref/heads/data"
RAW = "https://raw.githubusercontent.com/arnoldokoye/internharness"
FEED_FILE = "v1.json"
DESCRIPTIONS_FILE = "descriptions.jsonl.gz"
INDEX_FILE = "index.json"
SHA = re.compile(r"[0-9a-f]{40}")
ETAG = re.compile(r'(?:W/)?"[0-9a-f]{32,128}"')
CACHE_TTL = timedelta(minutes=10)
STALE_AFTER = timedelta(hours=24)
MAX_REF = 64 * 1024
MAX_FEED = 32 * 1024 * 1024
MAX_GZIP = 32 * 1024 * 1024
MAX_INFLATED = 128 * 1024 * 1024
MAX_LINE = 128 * 1024


def utcnow():
    return datetime.now(timezone.utc)


def parse_time(value):
    timestamp = datetime.fromisoformat(value)
    if timestamp.utcoffset() is None:
        raise ValueError("Expected a timezone-aware timestamp.")
    return timestamp


def read_feed(raw: bytes) -> dict:
    feed = json.loads(raw)
    validate_feed(feed)
    ids = [row["id"] for row in feed["postings"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate posting ID in the public feed.")
    return feed


def read_descriptions(raw: bytes, open_ids: set[str]) -> dict:
    descriptions = {}
    seen = set()
    size = 0
    with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
        while line := stream.readline(MAX_LINE + 1):
            size += len(line)
            if size > MAX_INFLATED or len(line) > MAX_LINE:
                raise ValueError("Inflated description cache exceeds size limit.")
            row = json.loads(line)
            if (
                not isinstance(row, dict) or set(row) != {"id", "sha256", "fetched_at", "text"}
                or any(not isinstance(v, str) for v in row.values()) or not row["id"].strip()
            ):
                raise ValueError("Invalid description cache record.")
            if row["id"] in seen:
                raise ValueError("Duplicate ID in the description cache.")
            seen.add(row["id"])
            parse_time(row["fetched_at"])
            if sha256_text(row["text"]) != row["sha256"]:
                raise ValueError("Description digest mismatch.")
            if row["id"] in open_ids:
                descriptions[row["id"]] = row
    return descriptions


@dataclass(frozen=True)
class Snapshot:
    directory: Path
    sha: str
    as_of: str
    checked_at: str
    descriptions_available: bool
    etag: str | None

    @property
    def stale(self) -> bool:
        return utcnow() - parse_time(self.as_of) >= STALE_AFTER

    @property
    def age_seconds(self) -> int:
        return max(0, int((utcnow() - parse_time(self.as_of)).total_seconds()))

    def description(self, posting_id: str) -> str | None:
        if not self.descriptions_available:
            return None
        with gzip.open(self.directory / DESCRIPTIONS_FILE, "rt", encoding="utf-8") as stream:
            for line in stream:
                row = json.loads(line)
                if row["id"] == posting_id:
                    return row["text"] or None
        return None


def read_index(directory: Path) -> dict:
    index = json.loads((directory / INDEX_FILE).read_bytes())
    if index["schema_version"] != 1:
        raise ValueError("Unsupported public evidence index version. Run ih sync to refresh.")
    return index


def read_local_feed(directory: Path) -> dict:
    return json.loads((directory / FEED_FILE).read_bytes())


def active_snapshot(root: Path) -> Snapshot | None:
    cache = root / "public-cache"
    try:
        pointer = json.loads((cache / "current.json").read_bytes())
    except FileNotFoundError:
        return None
    sha = pointer["sha"]
    complete = pointer["descriptions_available"]
    if pointer["schema_version"] != 1 or not SHA.fullmatch(sha) or type(complete) is not bool:
        raise ValueError("Invalid public cache pointer.")
    directory = cache / (sha if complete else f"{sha}.feed-only")
    manifest = json.loads((directory / "manifest.json").read_bytes())
    if (
        manifest["schema_version"] != 1 or manifest["sha"] != sha
        or manifest["descriptions_available"] is not complete
    ):
        raise ValueError("Invalid public cache manifest.")
    etag = pointer["etag"]
    return Snapshot(
        directory, sha, manifest["as_of"], pointer["checked_at"], complete,
        etag if isinstance(etag, str) and ETAG.fullmatch(etag) else None,
    )


def _get(client, url, limit, *, etag=None, expected=()):
    headers = {"If-None-Match": etag} if etag else {}
    for attempt in range(2):
        deadline = time.monotonic() + 8
        with client.stream("GET", url, headers=headers) as response:
            if response.status_code in expected:
                return None, response.headers.get("ETag")
            if response.status_code != 429:
                response.raise_for_status()
                if response.status_code != 200:
                    raise ValueError("Unexpected status from public feed host.")
                if response.headers.get("Content-Encoding", "identity") != "identity":
                    raise ValueError("Unexpected encoding from public feed host.")
                data = bytearray()
                for chunk in response.iter_bytes():
                    if len(data) + len(chunk) > limit or time.monotonic() > deadline:
                        raise ValueError("Public download exceeded its size or time limit.")
                    data.extend(chunk)
                return bytes(data), response.headers.get("ETag")
            delay = response.headers.get("Retry-After", "")
            if attempt or (delay.isdecimal() and int(delay) > 2):
                response.raise_for_status()
        time.sleep(max(1, int(delay)) if delay.isdecimal() else 1)


def _write_pointer(cache, sha, complete, checked_at, etag):
    atomic_write(cache / "current.json", json_bytes({
        "schema_version": 1, "sha": sha, "descriptions_available": complete,
        "checked_at": checked_at, "etag": etag,
    }))


def _publish(cache, sha, feed_raw, descriptions_raw, feed, descriptions):
    complete = descriptions_raw is not None
    directory = cache / (sha if complete else f"{sha}.feed-only")
    if directory.exists():
        return
    with TemporaryDirectory(dir=cache, prefix=".incoming-") as parent:
        stage = Path(parent) / "snapshot"
        stage.mkdir(mode=0o700)
        atomic_write(stage / FEED_FILE, feed_raw)
        if complete:
            atomic_write(stage / DESCRIPTIONS_FILE, descriptions_raw)
        atomic_write(stage / INDEX_FILE, json_bytes({
            "schema_version": 1, **build_index(feed, descriptions),
        }))
        atomic_write(stage / "manifest.json", json_bytes({
            "schema_version": 1, "sha": sha, "descriptions_available": complete,
            "as_of": feed["meta"]["generated_at"],
        }))
        stage.rename(directory)


def _refresh(root, client, previous):
    cache = root / "public-cache"
    etag = previous.etag if previous and previous.descriptions_available else None
    ref_raw, new_etag = _get(client, REF_URL, MAX_REF, etag=etag, expected=(304,) if etag else ())
    checked_at = utcnow().isoformat()
    if ref_raw is None:
        _write_pointer(cache, previous.sha, True, checked_at, new_etag or etag)
        return active_snapshot(root)

    ref = json.loads(ref_raw)
    target = ref.get("object") if isinstance(ref, dict) else None
    if (
        not isinstance(target, dict) or ref.get("ref") != "refs/heads/data"
        or target.get("type") != "commit"
    ):
        raise ValueError("Public data ref did not identify a commit.")
    sha = target.get("sha")
    if not isinstance(sha, str) or not SHA.fullmatch(sha):
        raise ValueError("Invalid public data commit SHA.")
    if previous and previous.descriptions_available and sha == previous.sha:
        _write_pointer(cache, sha, True, checked_at, new_etag)
        return active_snapshot(root)

    feed_raw, _ = _get(client, f"{RAW}/{sha}/site/feed/v1.json", MAX_FEED)
    feed = read_feed(feed_raw)
    allow_feed_only = previous is None or not previous.descriptions_available
    descriptions_raw = _download_descriptions(client, sha, allow_feed_only=allow_feed_only)
    descriptions = (
        read_descriptions(descriptions_raw, {row["id"] for row in feed["postings"]})
        if descriptions_raw is not None else {}
    )
    _publish(cache, sha, feed_raw, descriptions_raw, feed, descriptions)
    _write_pointer(cache, sha, descriptions_raw is not None, checked_at, new_etag)
    return active_snapshot(root)


def _download_descriptions(client, sha, *, allow_feed_only):
    try:
        raw, _ = _get(client, f"{RAW}/{sha}/state/descriptions.jsonl.gz", MAX_GZIP)
    except (httpx.NetworkError, httpx.TimeoutException):
        if allow_feed_only:
            return None
        raise
    except httpx.HTTPStatusError as exc:
        status = exc.response.status_code
        if allow_feed_only and (status in {404, 410, 429} or 500 <= status < 600):
            return None
        raise
    return raw


def sync(root: Path, *, offline: bool = False, transport=None) -> Snapshot | None:
    """Read locally in offline mode, or refresh using anonymous fixed-path GETs."""
    if offline:
        return active_snapshot(root)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    cache = root / "public-cache"
    if cache.is_symlink():
        raise ValueError("Public cache directory must not be a symbolic link.")
    cache.mkdir(mode=0o700, exist_ok=True)
    with writer_lock(cache, ".sync.lock"):
        previous = active_snapshot(root)
        if previous:
            age = utcnow() - parse_time(previous.checked_at)
            if timedelta(0) <= age < CACHE_TTL:
                return previous
        # No cookie jar state, credentials, proxy, or redirects are passed between requests.
        headers = {"Accept-Encoding": "identity", "User-Agent": "InternHarness/0.1"}
        with httpx.Client(
            transport=transport, headers=headers, trust_env=False, timeout=5,
            follow_redirects=False, event_hooks={"request": [_remove_cookie]},
        ) as client:
            return _refresh(root, client, previous)


def _remove_cookie(request):
    request.headers.pop("Cookie", None)
