"""On-demand Workday description fetching and local public-cache overlay for matching."""

from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import threading
from urllib.parse import unquote, urlsplit

import httpx

from ..enrich import parse_detail_response, sha256_text
from ..registry import BOARD_TOKEN, WORKDAY_CLUSTER, WORKDAY_TENANT, extract_workday_req_key
from ..tags import MAX_DESCRIPTION_CHARS, tag_posting
from ..workday_details import parse_workday_job_page_jsonld
from .demand import _extract, mentioned_skills
from .local import (
    json_bytes,
    open_absolute_directory,
    open_directory,
    read_regular,
    replace_regular,
    writer_lock,
)
from .matching import match
from .restrictions import extract_restrictions

ON_DEMAND_FILE = "on_demand_descriptions.json"
ON_DEMAND_LOCK = ".on_demand.lock"
MAX_ON_DEMAND_BYTES = 32 * 1024 * 1024
AGENT_FETCH_TIMEOUT = 10.0
MAX_AGENT_REQUESTS = 30
MAX_FETCH_TOP_N = 30
MAX_RERANK_REPEATS = 2
GENERIC_USER_AGENT = "Mozilla/5.0 (compatible; InternHarness/0.1)"

_WORKDAY_HOST_RE = re.compile(r"^([a-z0-9][a-z0-9-]*)\.(wd[0-9]+)\.myworkdayjobs\.com$", re.I)
_LOCALE_SEG_RE = re.compile(r"^[a-z]{2}(?:-[a-z]{2,4})?$", re.I)


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def validate_workday_posting_urls(row: dict) -> tuple[str, str] | None:
    """Validate a snapshot Workday posting URL and return (cxs_url, job_page_url), or None.

    SSRF safety: only allows HTTPS URLs whose host matches <tenant>.wd<digits>.myworkdayjobs.com
    for the posting's own tenant/cluster and whose path matches the posting's site and req key.
    """
    if not isinstance(row, dict) or row.get("ats") != "workday":
        return None
    pid = row.get("id")
    url = row.get("url")
    if not isinstance(pid, str) or not isinstance(url, str) or not pid or not url:
        return None
    if any(ord(ch) < 33 or ch.isspace() for ch in url):
        return None

    ats, sep1, rest = pid.partition(":")
    board_part, sep2, req_key = rest.partition(":")
    if ats != "workday" or not sep1 or not sep2 or not req_key:
        return None
    parts = board_part.split("/")
    if len(parts) != 3:
        return None
    pid_tenant, pid_wd, pid_site = parts
    if (
        not WORKDAY_TENANT.fullmatch(pid_tenant)
        or not WORKDAY_CLUSTER.fullmatch(pid_wd)
        or not BOARD_TOKEN.fullmatch(pid_site)
    ):
        return None

    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or port is not None
        or parsed.query
        or parsed.fragment
    ):
        return None

    host = parsed.hostname.lower()
    m_host = _WORKDAY_HOST_RE.fullmatch(host)
    if not m_host:
        return None
    host_tenant, host_wd = m_host.group(1).lower(), m_host.group(2).lower()
    if host_tenant != pid_tenant.lower() or host_wd != pid_wd.lower():
        return None

    unquoted_path = unquote(parsed.path)
    if "\\" in unquoted_path or {".", ".."}.intersection(unquoted_path.split("/")):
        return None

    segs = [seg for seg in parsed.path.split("/") if seg]
    if len(segs) < 3:
        return None
    if segs[0].lower() == pid_site.lower():
        site = segs[0]
        job_idx = 1
    elif len(segs) >= 4 and _LOCALE_SEG_RE.fullmatch(segs[0]) and segs[1].lower() == pid_site.lower():
        site = segs[1]
        job_idx = 2
    else:
        return None

    if segs[job_idx] != "job" or len(segs) <= job_idx + 1:
        return None

    external_path = "/" + "/".join(segs[job_idx:])
    slug = segs[-1]
    fallback = external_path.removeprefix("/job/")
    extracted = extract_workday_req_key(slug, fallback)
    if extracted != req_key and slug != req_key and fallback != req_key:
        return None

    cxs_url = f"https://{host}/wday/cxs/{host_tenant}/{site}{external_path}"
    page_url = f"https://{host}/{site}{external_path}"
    return cxs_url, page_url


def _cache_dir_for(snapshot, cache_root: Path | None) -> Path | None:
    if cache_root is not None:
        return Path(cache_root).resolve() / "public-cache"
    directory = getattr(snapshot, "directory", None)
    if isinstance(directory, Path):
        return directory.parent
    return None


def _load_overlay_store(cache_dir: Path | None) -> tuple[dict[str, dict], dict[str, dict]]:
    if cache_dir is None:
        return {}, {}
    try:
        with open_absolute_directory(cache_dir.parent) as parent:
            with open_directory(parent, (cache_dir.name,)) as cache_fd:
                raw = read_regular(cache_fd, ON_DEMAND_FILE, limit=MAX_ON_DEMAND_BYTES)
        data = json.loads(raw)
    except (FileNotFoundError, OSError, ValueError, RecursionError):
        return {}, {}
    if not isinstance(data, dict) or data.get("schema_version") != 1:
        return {}, {}

    descriptions: dict[str, dict] = {}
    raw_descs = data.get("descriptions")
    if isinstance(raw_descs, dict):
        for pid, entry in raw_descs.items():
            if (
                isinstance(pid, str)
                and isinstance(entry, dict)
                and entry.get("id") == pid
                and isinstance(entry.get("text"), str)
                and entry["text"].strip()
                and len(entry["text"]) <= MAX_DESCRIPTION_CHARS
                and isinstance(entry.get("sha256"), str)
                and sha256_text(entry["text"]) == entry["sha256"]
            ):
                descriptions[pid] = {
                    "id": pid,
                    "sha256": entry["sha256"],
                    "fetched_at": entry.get("fetched_at") if isinstance(entry.get("fetched_at"), str) else "",
                    "text": entry["text"],
                    "source": entry.get("source") if isinstance(entry.get("source"), str) else "cxs",
                }

    closed: dict[str, dict] = {}
    raw_closed = data.get("closed")
    if isinstance(raw_closed, dict):
        for pid, entry in raw_closed.items():
            if isinstance(pid, str) and isinstance(entry, dict) and isinstance(entry.get("closed_at"), str):
                closed[pid] = {
                    "closed_at": entry["closed_at"],
                    "reason": entry.get("reason") if isinstance(entry.get("reason"), str) else "closed",
                }
    return descriptions, closed


def _save_overlay_store(cache_dir: Path | None, descriptions: dict[str, dict], closed: dict[str, dict]) -> None:
    if cache_dir is None:
        return
    try:
        with open_absolute_directory(cache_dir.parent, create=True) as parent:
            with open_directory(parent, (cache_dir.name,), create=True) as cache_fd:
                with writer_lock(cache_fd, ON_DEMAND_LOCK):
                    # Merge with any concurrent local updates before replacing.
                    existing_descs: dict[str, dict] = {}
                    existing_closed: dict[str, dict] = {}
                    try:
                        raw = read_regular(cache_fd, ON_DEMAND_FILE, limit=MAX_ON_DEMAND_BYTES)
                        current = json.loads(raw)
                        if isinstance(current, dict) and current.get("schema_version") == 1:
                            if isinstance(current.get("descriptions"), dict):
                                existing_descs.update(current["descriptions"])
                            if isinstance(current.get("closed"), dict):
                                existing_closed.update(current["closed"])
                    except (FileNotFoundError, OSError, ValueError, RecursionError):
                        pass
                    merged_descs = {**existing_descs, **descriptions}
                    merged_closed = {**existing_closed, **closed}
                    payload = {
                        "schema_version": 1,
                        "descriptions": dict(sorted(merged_descs.items())),
                        "closed": dict(sorted(merged_closed.items())),
                    }
                    encoded = json_bytes(payload)
                    if len(encoded) <= MAX_ON_DEMAND_BYTES:
                        replace_regular(cache_fd, ON_DEMAND_FILE, encoded)
    except (OSError, ValueError):
        return


def load_local_description(root: Path, posting_id: str) -> str | None:
    """Read a locally cached on-demand description from <root>/public-cache, if present."""
    cache_dir = Path(root).resolve() / "public-cache"
    descriptions, closed = _load_overlay_store(cache_dir)
    if posting_id in closed:
        return None
    entry = descriptions.get(posting_id)
    return entry["text"] if entry else None


class _CookieFreeSyncTransport(httpx.HTTPTransport):
    def handle_request(self, request):
        response = super().handle_request(request)
        response.headers.pop("set-cookie", None)
        return response


def _remove_cookie(request):
    request.headers.pop("Cookie", None)


class OverlaySnapshot:
    """Snapshot adapter layering locally fetched descriptions and closures over an immutable snapshot."""

    def __init__(self, base, extra_descriptions: dict[str, dict], closed_ids: set[str]):
        self._base = base
        self._extra = extra_descriptions
        self._closed = set(closed_ids)
        self._feed_cache: dict | None = None
        self._index_cache: dict | None = None

    def __getattr__(self, name):
        return getattr(self._base, name)

    def feed(self) -> dict:
        if self._feed_cache is not None:
            return self._feed_cache
        base_feed = self._base.feed()
        postings = []
        for row in base_feed["postings"]:
            pid = row["id"]
            if pid in self._closed:
                continue
            extra = self._extra.get(pid)
            if extra is not None:
                updated = dict(row)
                if updated.get("tag_status") != "reviewed":
                    recomputed = tag_posting(
                        updated.get("title", ""), extra["text"], updated.get("location", "")
                    )
                    merged_tags = dict(updated.get("tags") or {})
                    merged_tags.update(recomputed)
                    updated["tags"] = merged_tags
                    updated["tag_status"] = "rules"
                postings.append(updated)
            else:
                postings.append(row)
        self._feed_cache = {**base_feed, "postings": postings}
        return self._feed_cache

    def index(self) -> dict:
        if self._index_cache is not None:
            return self._index_cache
        base_index = self._base.index()
        if not self._extra and not self._closed:
            self._index_cache = base_index
            return base_index

        requirements = dict(base_index.get("requirements", {}))
        review = dict(base_index.get("review", {}))
        mentions = dict(base_index.get("mentions", {}))
        restrictions = dict(base_index.get("restrictions", {}))

        for pid in self._closed:
            requirements.pop(pid, None)
            review.pop(pid, None)
            mentions.pop(pid, None)
            restrictions.pop(pid, None)

        rows_by_id = {row["id"]: row for row in self.feed()["postings"]}
        for pid, desc in self._extra.items():
            if pid in self._closed or pid not in rows_by_id:
                continue
            row = rows_by_id[pid]
            text = desc["text"]
            found_restrictions = extract_restrictions(row, text)
            if found_restrictions:
                restrictions[pid] = found_restrictions
            else:
                restrictions.pop(pid, None)
            evidence, manual = _extract(row, desc)
            if evidence:
                requirements[pid] = evidence
            else:
                requirements.pop(pid, None)
            if manual:
                review[pid] = manual
            else:
                review.pop(pid, None)
            found_mentions = mentioned_skills(text)
            if found_mentions:
                mentions[pid] = found_mentions
            else:
                mentions.pop(pid, None)

        self._index_cache = {
            **base_index,
            "requirements": requirements,
            "review": review,
            "mentions": mentions,
            "restrictions": restrictions,
        }
        return self._index_cache

    def descriptions(self, posting_ids):
        remaining = set(posting_ids) - self._closed
        if not remaining:
            return
        for pid in list(remaining):
            extra = self._extra.get(pid)
            if extra is not None and extra.get("text"):
                remaining.remove(pid)
                yield pid, extra["text"]
        if remaining:
            yield from self._base.descriptions(remaining)

    def description(self, posting_id: str) -> str | None:
        if posting_id in self._closed:
            return None
        extra = self._extra.get(posting_id)
        if extra is not None and extra.get("text"):
            return extra["text"]
        return next((text for _, text in self._base.descriptions({posting_id})), None)


def _fetch_batch_sync(
    targets: list[tuple[str, str, str, str]],
    *,
    throttled_hosts: set[str],
    requests_budget: list[int],
    transport=None,
) -> tuple[dict[str, tuple[str, str]], dict[str, str]]:
    """Fetch Workday descriptions politely: CXS first, non-429 JSON-LD second.

    targets: list of (posting_id, host, cxs_url, page_url)
    Returns (fetched_by_id: {pid: (source, text)}, closed_by_id: {pid: reason}).
    """
    fetched: dict[str, tuple[str, str]] = {}
    closed: dict[str, str] = {}
    state_lock = threading.Lock()
    host_locks: dict[str, threading.Lock] = defaultdict(threading.Lock)

    def take_budget(host: str) -> bool:
        with state_lock:
            if host in throttled_hosts or requests_budget[0] <= 0:
                return False
            requests_budget[0] -= 1
            return True

    def mark_throttled(host: str) -> None:
        with state_lock:
            throttled_hosts.add(host)

    active_transport = transport if transport is not None else _CookieFreeSyncTransport(trust_env=False)
    headers = {
        "User-Agent": GENERIC_USER_AGENT,
        "Accept": "application/json, text/plain;q=0.9",
        "Accept-Encoding": "gzip",
    }

    with httpx.Client(
        transport=active_transport,
        headers=headers,
        timeout=httpx.Timeout(AGENT_FETCH_TIMEOUT),
        trust_env=False,
        follow_redirects=False,
        event_hooks={"request": [_remove_cookie]},
    ) as client:

        def fetch_host(host: str, items: list[tuple[str, str, str]]) -> None:
            with host_locks[host]:
                for pid, cxs_url, page_url in items:
                    if not take_budget(host):
                        break
                    cxs_status = None
                    cxs_saw_429 = False
                    cxs_gone = False
                    try:
                        resp = client.get(cxs_url)
                        cxs_status = resp.status_code
                        if cxs_status == 429:
                            cxs_saw_429 = True
                            mark_throttled(host)
                            break
                        if cxs_status == 200:
                            try:
                                payload = resp.json()
                            except (ValueError, RecursionError):
                                payload = None
                            outcome, text = parse_detail_response("workday", cxs_status, payload)
                            if outcome == "ok" and text:
                                with state_lock:
                                    fetched[pid] = ("cxs", text)
                                continue
                            if outcome == "gone":
                                cxs_gone = True
                                with state_lock:
                                    closed[pid] = "cxs_gone"
                                continue
                    except (httpx.HTTPError, ValueError, RecursionError):
                        pass

                    if cxs_saw_429 or cxs_gone:
                        continue

                    # Non-429 fallback: try public job page JSON-LD once.
                    if not take_budget(host):
                        break
                    try:
                        page_resp = client.get(
                            page_url,
                            headers={"Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8"},
                        )
                        p_status = page_resp.status_code
                        if p_status == 429:
                            mark_throttled(host)
                            break
                        p_outcome, p_text = parse_workday_job_page_jsonld(p_status, page_resp.text)
                        if p_outcome == "ok" and p_text:
                            with state_lock:
                                fetched[pid] = ("jsonld", p_text)
                        elif p_outcome == "gone":
                            with state_lock:
                                closed[pid] = f"http_{p_status}" if p_status in (404, 410) else "page_gone"
                        elif cxs_status in (404, 410) and p_status in (404, 410):
                            with state_lock:
                                closed[pid] = f"http_{cxs_status}"
                    except (httpx.HTTPError, ValueError, RecursionError):
                        pass

        by_host: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
        for pid, host, cxs_url, page_url in targets:
            by_host[host].append((pid, cxs_url, page_url))

        max_workers = min(6, max(1, len(by_host)))
        if max_workers == 1:
            for host, items in by_host.items():
                fetch_host(host, items)
        else:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = [pool.submit(fetch_host, host, items) for host, items in by_host.items()]
                for fut in futures:
                    fut.result()

    return fetched, closed


def match_with_details(
    snapshot,
    profile,
    stories,
    *,
    family=None,
    days: int = 30,
    limit: int = 10,
    fetch_missing: bool = True,
    cache_root: Path | None = None,
    transport=None,
) -> dict:
    """Run match(), optionally fetching missing Workday descriptions on-demand and re-ranking."""
    if snapshot is None:
        raise ValueError("NO_SNAPSHOT: Run ih sync to download a public snapshot.")

    cache_dir = _cache_dir_for(snapshot, cache_root)
    overlay_descs, overlay_closed = _load_overlay_store(cache_dir)
    overlay = OverlaySnapshot(snapshot, overlay_descs, set(overlay_closed))
    result = match(overlay, profile, stories, family=family, days=days, limit=limit)

    newly_fetched = 0
    if fetch_missing:
        top_n = min(limit, MAX_FETCH_TOP_N)
        rows_by_id = {row["id"]: row for row in snapshot.feed()["postings"]}
        attempted: set[str] = set()
        throttled_hosts: set[str] = set()
        requests_budget = [MAX_AGENT_REQUESTS]

        # Initial fetch pass + up to MAX_RERANK_REPEATS (2) repeat passes to refill top N.
        for _ in range(1 + MAX_RERANK_REPEATS):
            if requests_budget[0] <= 0:
                break
            shortlist_ids = [item["posting_id"] for item in result["queue"][:top_n]]
            present = dict(overlay.descriptions(shortlist_ids))
            targets: list[tuple[str, str, str, str]] = []
            for pid in shortlist_ids:
                if pid in attempted or pid in present or pid in overlay_closed:
                    continue
                row = rows_by_id.get(pid)
                urls = validate_workday_posting_urls(row) if row is not None else None
                if urls is None:
                    continue
                cxs_url, page_url = urls
                host = (urlsplit(cxs_url).hostname or "").lower()
                if host in throttled_hosts:
                    continue
                attempted.add(pid)
                targets.append((pid, host, cxs_url, page_url))

            if not targets:
                break

            fetched_now, closed_now = _fetch_batch_sync(
                targets,
                throttled_hosts=throttled_hosts,
                requests_budget=requests_budget,
                transport=transport,
            )
            if not fetched_now and not closed_now:
                break

            now_ts = _now_utc()
            for pid, (source, text) in fetched_now.items():
                overlay_descs[pid] = {
                    "id": pid,
                    "sha256": sha256_text(text),
                    "fetched_at": now_ts,
                    "text": text,
                    "source": source,
                }
                newly_fetched += 1
            for pid, reason in closed_now.items():
                overlay_closed[pid] = {"closed_at": now_ts, "reason": reason}

            _save_overlay_store(cache_dir, overlay_descs, overlay_closed)
            overlay = OverlaySnapshot(snapshot, overlay_descs, set(overlay_closed))
            result = match(overlay, profile, stories, family=family, days=days, limit=limit)

    final_ids = [item["posting_id"] for item in result["queue"]]
    final_present = dict(overlay.descriptions(final_ids))
    descriptions_missing = sum(1 for pid in final_ids if pid not in final_present)

    return {
        **result,
        "descriptions_fetched": newly_fetched,
        "descriptions_missing": descriptions_missing,
    }
