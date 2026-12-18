"""Sync and read immutable snapshots of the public feed and description cache."""

from __future__ import annotations

import gzip
import io
import json
import os
import re
import time
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
from weakref import finalize

import httpx

from ..enrich import sha256_text
from ..feed import validate_feed
from .demand import build_index
from .local import (
    fcntl, json_bytes, open_absolute_directory, open_directory, read_regular, replace_regular,
    writer_lock,
)

REF_URL = "https://api.github.com/repos/arnoldokoye/internharness/git/ref/heads/data"
RAW = "https://raw.githubusercontent.com/arnoldokoye/internharness"
FEED_FILE = "v1.json"
DESCRIPTIONS_FILE = "descriptions.jsonl.gz"
INDEX_FILE = "index.json"
INDEX_VERSION = 4
_INDEX_CACHE: dict[tuple[str, str | None], dict] = {}
SHA = re.compile(r"[0-9a-f]{40}")
GENERATION = re.compile(r"[0-9a-f]{40}(?:\.feed-only)?(?:\.repair-[0-9a-f]{32})?")
STAGING = re.compile(r"\.incoming-[0-9a-f]{32}")
GENERATION_FILES = {FEED_FILE, INDEX_FILE, DESCRIPTIONS_FILE, "manifest.json"}
STAGING_FILE = re.compile(rf"\.(?:{'|'.join(map(re.escape, sorted(GENERATION_FILES)))})\.[0-9a-f]{{32}}")
RETAINED_GENERATIONS = 2
DIGEST = re.compile(r"[0-9a-f]{64}")
ETAG = re.compile(r'(?:W/)?"[0-9a-f]{32,128}"')
CACHE_TTL = timedelta(minutes=10)
STALE_AFTER = timedelta(hours=24)
MAX_REF = 64 * 1024
MAX_FEED = 32 * 1024 * 1024
MAX_GZIP = 32 * 1024 * 1024
MAX_INFLATED = 128 * 1024 * 1024
MAX_LINE = 128 * 1024


class CacheError(ValueError):
    def __init__(self):
        super().__init__("CACHE_REPAIR_REQUIRED: Run ih sync to repair the public cache.")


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
    if not raw:
        raise ValueError("Description cache has no gzip member.")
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
    feed_digest: str
    index_digest: str
    descriptions_digest: str | None

    @property
    def stale(self) -> bool:
        return utcnow() - parse_time(self.as_of) >= STALE_AFTER

    @property
    def age_seconds(self) -> int:
        return max(0, int((utcnow() - parse_time(self.as_of)).total_seconds()))

    def description(self, posting_id: str) -> str | None:
        return next((text for _, text in self.descriptions({posting_id})), None)

    def descriptions(self, posting_ids):
        """Read selected posting descriptions in a single verified archive pass."""
        if not self.descriptions_available:
            return
        remaining = set(posting_ids)
        if not remaining:
            return
        raw = self._read(DESCRIPTIONS_FILE, self.descriptions_digest, limit=MAX_GZIP)
        # The archive matches the bytes whose records and digests sync validated.
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
            for line in stream:
                row = json.loads(line)
                posting_id = row["id"]
                if posting_id in remaining:
                    remaining.remove(posting_id)
                    if row["text"]:
                        yield posting_id, row["text"]
                    if not remaining:
                        break

    def index(self) -> dict:
        data = json.loads(self._read(INDEX_FILE, self.index_digest))
        if data.get("index_version") == INDEX_VERSION:
            return data
        key = (self.feed_digest, self.descriptions_digest)
        cached = _INDEX_CACHE.get(key)
        if cached is not None:
            return cached
        feed = self.feed()
        descriptions = {}
        if self.descriptions_available:
            descriptions_raw = self._read(DESCRIPTIONS_FILE, self.descriptions_digest, limit=MAX_GZIP)
            descriptions = read_descriptions(descriptions_raw, {row["id"] for row in feed["postings"]})
        rebuilt = {"schema_version": 1, "index_version": INDEX_VERSION, **build_index(feed, descriptions)}
        if len(_INDEX_CACHE) >= 8:
            _INDEX_CACHE.clear()
        _INDEX_CACHE[key] = rebuilt
        return rebuilt

    def feed(self) -> dict:
        return json.loads(self._read(FEED_FILE, self.feed_digest, limit=MAX_FEED))

    def _read(self, name, digest, *, limit=None):
        try:
            with open_absolute_directory(self.directory) as directory:
                return _verified_file(directory, name, digest, limit=limit)
        except (OSError, ValueError):
            raise CacheError() from None


def _verified_file(directory, name, digest, *, limit=None):
    raw = read_regular(directory, name, limit=limit)
    if sha256(raw).hexdigest() != digest:
        raise CacheError()
    return raw


@contextmanager
def _open_cache(root, *, create=False):
    with open_absolute_directory(root, create=create) as workspace:
        with open_directory(workspace, ("public-cache",), create=create) as cache:
            yield cache


def _load_active(cache_path, cache, *, verify=False):
    try:
        pointer_raw = read_regular(cache, "current.json", limit=MAX_REF)
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise CacheError() from None
    try:
        pointer = json.loads(pointer_raw)
        sha = pointer["sha"]
        complete = pointer["descriptions_available"]
        if pointer["schema_version"] != 1 or not SHA.fullmatch(sha) or type(complete) is not bool:
            raise CacheError()
        base = sha if complete else f"{sha}.feed-only"
        generation = pointer.get("generation", base)
        if not re.fullmatch(rf"{re.escape(base)}(?:\.repair-[0-9a-f]{{32}})?", generation):
            raise CacheError()
        with open_directory(cache, (generation,)) as directory:
            fcntl.flock(directory, fcntl.LOCK_SH)
            manifest = json.loads(read_regular(directory, "manifest.json", limit=MAX_REF))
            if (
                manifest["schema_version"] != 1 or manifest["sha"] != sha
                or manifest["descriptions_available"] is not complete
            ):
                raise CacheError()
            digests = manifest["digests"]
            feed_digest, index_digest = digests[FEED_FILE], digests[INDEX_FILE]
            descriptions_digest = digests.get(DESCRIPTIONS_FILE)
            if (
                not DIGEST.fullmatch(feed_digest) or not DIGEST.fullmatch(index_digest)
                or (complete and not DIGEST.fullmatch(descriptions_digest))
                or (not complete and descriptions_digest is not None)
            ):
                raise CacheError()
            if verify:
                _verified_file(directory, FEED_FILE, feed_digest, limit=MAX_FEED)
                _verified_file(directory, INDEX_FILE, index_digest)
                if complete:
                    _verified_file(directory, DESCRIPTIONS_FILE, descriptions_digest, limit=MAX_GZIP)
            as_of = manifest["as_of"]
            checked_at = pointer["checked_at"]
            parse_time(as_of)
            parse_time(checked_at)
            etag = pointer["etag"]
            result = Snapshot(
                cache_path / generation, sha, as_of, checked_at, complete,
                etag if isinstance(etag, str) and ETAG.fullmatch(etag) else None,
                feed_digest, index_digest, descriptions_digest,
            )
            # Keep the generation pinned for every read made through this snapshot.
            finalize(result, os.close, os.dup(directory))
            return result
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        raise CacheError() from None


def active_snapshot(root: Path, *, verify=False) -> Snapshot | None:
    try:
        root = root.resolve()
        with _open_cache(root) as cache:
            # Prevent pruning between reading the pointer and pinning its generation.
            fcntl.flock(cache, fcntl.LOCK_SH)
            return _load_active(root / "public-cache", cache, verify=verify)
    except FileNotFoundError:
        return None
    except (OSError, RuntimeError):
        raise CacheError() from None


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


def _write_pointer(cache, generation, sha, complete, checked_at, etag):
    replace_regular(cache, "current.json", json_bytes({
        "schema_version": 1, "generation": generation, "sha": sha, "descriptions_available": complete,
        "checked_at": checked_at, "etag": etag,
    }))


def _publish(cache, sha, feed_raw, descriptions_raw, feed, descriptions):
    complete = descriptions_raw is not None
    generation = sha if complete else f"{sha}.feed-only"
    try:
        os.stat(generation, dir_fd=cache, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        generation = f"{generation}.repair-{uuid4().hex}"
    files = {
        FEED_FILE: feed_raw,
        INDEX_FILE: json_bytes({
            "schema_version": 1, "index_version": INDEX_VERSION, **build_index(feed, descriptions),
        }),
    }
    if complete:
        files[DESCRIPTIONS_FILE] = descriptions_raw
    files["manifest.json"] = json_bytes({
        "schema_version": 1, "sha": sha, "descriptions_available": complete,
        "as_of": feed["meta"]["generated_at"],
        "digests": {name: sha256(raw).hexdigest() for name, raw in files.items()},
    })
    temporary = f".incoming-{uuid4().hex}"
    os.mkdir(temporary, mode=0o700, dir_fd=cache)
    with open_directory(cache, (temporary,)) as stage:
        try:
            for name, raw in files.items():
                replace_regular(stage, name, raw)
            os.rename(temporary, generation, src_dir_fd=cache, dst_dir_fd=cache)
        except BaseException:
            for name in files:
                try:
                    os.unlink(name, dir_fd=stage)
                except FileNotFoundError:
                    pass
            os.rmdir(temporary, dir_fd=cache)
            raise
    return generation


def _remove_generation(cache, generation):
    try:
        with open_directory(cache, (generation,)) as directory:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
            names = os.listdir(directory)
            if any(name not in GENERATION_FILES and not STAGING_FILE.fullmatch(name) for name in names):
                return
            for name in names:
                os.unlink(name, dir_fd=directory)
            os.rmdir(generation, dir_fd=cache)
    except OSError:
        # Live readers and filesystem errors can defer cleanup to the next sync.
        pass


def _prune_generations(cache, current):
    """Keep the active generation, one recent fallback, and any generations in use."""
    fcntl.flock(cache, fcntl.LOCK_EX)
    try:
        with os.scandir(cache) as entries:
            generations = [
                (entry.stat(follow_symlinks=False).st_mtime_ns, entry.name)
                for entry in entries
                if entry.name != current and GENERATION.fullmatch(entry.name)
                and entry.is_dir(follow_symlinks=False)
            ]
        generations.sort(reverse=True)
        for _, generation in generations[RETAINED_GENERATIONS - 1:]:
            _remove_generation(cache, generation)
        for name in os.listdir(cache):
            if STAGING.fullmatch(name):
                _remove_generation(cache, name)
    except OSError:
        # The current pointer is already valid. Retry housekeeping on the next sync.
        pass
    finally:
        fcntl.flock(cache, fcntl.LOCK_UN)


def _refresh(cache_path, cache, client, previous, *, damaged):
    etag = previous.etag if previous and previous.descriptions_available else None
    ref_raw, new_etag = _get(client, REF_URL, MAX_REF, etag=etag, expected=(304,) if etag else ())
    checked_at = utcnow().isoformat()
    if ref_raw is None:
        _write_pointer(cache, previous.directory.name, previous.sha, True, checked_at, new_etag or etag)
        return _load_active(cache_path, cache)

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
        _write_pointer(cache, previous.directory.name, sha, True, checked_at, new_etag)
        return _load_active(cache_path, cache)

    feed_raw, _ = _get(client, f"{RAW}/{sha}/site/feed/v1.json", MAX_FEED)
    feed = read_feed(feed_raw)
    allow_feed_only = not damaged and (previous is None or not previous.descriptions_available)
    descriptions_raw = _download_descriptions(client, sha, allow_feed_only=allow_feed_only)
    descriptions = (
        read_descriptions(descriptions_raw, {row["id"] for row in feed["postings"]})
        if descriptions_raw is not None else {}
    )
    generation = _publish(cache, sha, feed_raw, descriptions_raw, feed, descriptions)
    _write_pointer(cache, generation, sha, descriptions_raw is not None, checked_at, new_etag)
    return _load_active(cache_path, cache)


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
        return active_snapshot(root, verify=True)
    root = root.resolve()
    cache_path = root / "public-cache"
    with _open_cache(root, create=True) as cache, writer_lock(cache, ".sync.lock"):
        try:
            previous = _load_active(cache_path, cache, verify=True)
            damaged = False
        except CacheError:
            previous = None
            damaged = True
        if previous and timedelta(0) <= utcnow() - parse_time(previous.checked_at) < CACHE_TTL:
            result = previous
        else:
            # No cookie jar state, credentials, proxy, or redirects are passed between requests.
            headers = {"Accept-Encoding": "identity", "User-Agent": "InternHarness/0.1"}
            with httpx.Client(
                transport=transport, headers=headers, trust_env=False, timeout=5,
                follow_redirects=False, event_hooks={"request": [_remove_cookie]},
            ) as client:
                result = _refresh(cache_path, cache, client, previous, damaged=damaged)
        del previous
        _prune_generations(cache, result.directory.name)
        return result


def _remove_cookie(request):
    request.headers.pop("Cookie", None)
