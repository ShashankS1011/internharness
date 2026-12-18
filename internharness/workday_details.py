"""Workday description grouping, token-bucket pacing, JSON-LD parsing, and validation."""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from typing import Awaitable, Callable
from urllib.parse import urlsplit

from .poll import timestamp
from .tags import MAX_DESCRIPTION_CHARS, html_to_text

WORKDAY_SHARDS = 8
MAX_BACKLOG_ENTRIES_PER_SHARD = 1_500
MAX_BACKLOG_ENTRIES = WORKDAY_SHARDS * MAX_BACKLOG_ENTRIES_PER_SHARD
BACKLOG_PER_SHARD = MAX_BACKLOG_ENTRIES_PER_SHARD
BACKLOG_PER_HOST = 20
MAX_BACKLOG_BYTES = 2_000_000
MAX_BACKLOG_ENTRY_BYTES = 2_400
MAX_DETAILS_PER_SHARD = 600
MAX_SHARD_BYTES = 20_000_000

_US_STATE_CODES = (
    "AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|"
    "MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC|PR"
)
_US_STATE_NAMES = (
    "alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|"
    "hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|"
    "michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|"
    "new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|"
    "rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|"
    "west virginia|wisconsin|wyoming|district of columbia|puerto rico"
)

_LEADING_REGION_RE = re.compile(
    r"^\s*(?:\((?:usa|us|u\.s\.a?\.|canada|can|uk|global|remote)\)|\[(?:usa|us|canada|uk)\])\s*[-–—:|]?\s*",
    re.I,
)
_NOISE_PARENS_RE = re.compile(
    r"\s*[\(\[]\s*(?:hrly|hourly|salaried|exempt|non[- ]?exempt|full[- ]?time|part[- ]?time|"
    r"temp(?:orary)?|seasonal|paid|unpaid|m/f/x|m/f/d|f/m/d|d/f/m|f/m|m/f|m/w/d|w/m/d|h/f|f/h|all genders?|"
    r"usa|us|remote|hybrid|on[- ]?site|onsite)\s*[\)\]]",
    re.I,
)
_STORE_TOKEN_RE = re.compile(
    r"(?:\s*[-–—|,/]\s*|\s+)(?:store|loc(?:ation)?|branch|site|pharmacy|facility|unit|club|dc|fc|center)\s*#?\s*\d+\b"
    r"|\s+#\d+\b",
    re.I,
)
_TRAILING_TERM_PAREN_RE = re.compile(
    r"(\s*\((?:starting\s+)?(?:summer|fall|spring|winter|20\d{2})[^()]*\))\s*$",
    re.I,
)
_TRAILING_CITY_PAREN_RE = re.compile(
    rf"\s*\([A-Za-z][A-Za-z .'/-]{{1,40}},\s*(?:{_US_STATE_CODES})\)\s*$"
)
_TRAILING_CITY_STATE_RE = re.compile(
    rf"\s*(?:[-–—|,/]|\()\s*[A-Za-z][A-Za-z0-9 .'&/]{{1,50}},\s*(?:{_US_STATE_CODES})\)?\s*$"
)
_TRAILING_STATE_CODE_RE = re.compile(rf"\s*[-–—|]\s*(?:{_US_STATE_CODES})\s*$")
_TRAILING_STATE_REGION_RE = re.compile(
    rf"\s*[-–—|]\s*(?:(?:greater|north(?:ern|east|west)?|south(?:ern|east|west)?|"
    rf"east(?:ern)?|west(?:ern)?|central|metro|upper|lower|mid)\s+)*"
    rf"(?:[A-Za-z .'&/]{{0,35}}\b(?:{_US_STATE_NAMES})\b(?:\s*(?:&|and|/)\s*[A-Za-z .'&/]{{1,35}})?)\s*$",
    re.I,
)
_TRAILING_METRO_RE = re.compile(
    r"\s*[-–—|]\s*(?:greater\s+[A-Za-z .'&/]{2,35}(?:\s+area)?|[A-Za-z .'/]{2,30}\s+metro(?:\s+area)?)\s*$",
    re.I,
)

_WORKDAY_PAGE_GONE_RE = re.compile(
    r"postingAvailable\s*:\s*false\b|"
    r"\b(?:the\s+page\s+you\s+are\s+looking\s+for\s+doesn['’]t\s+exist|"
    r"job\s+(?:is\s+)?no\s+longer\s+(?:available|open|accepting\s+applications)|"
    r"posting\s+(?:has\s+expired|is\s+closed)|"
    r"position\s+has\s+been\s+filled)\b",
    re.I,
)
_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")


def normalize_workday_title(title: str) -> str:
    """Normalize a Workday posting title for same-board near-duplicate grouping."""
    if not isinstance(title, str):
        return ""
    s = title.replace("\u200b", " ").replace("\ufeff", " ").strip()
    if not s:
        return ""
    s = re.sub(r"[–—−]", "-", s)
    s = s.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    s = _LEADING_REGION_RE.sub("", s)
    s = _NOISE_PARENS_RE.sub(" ", s)

    term_tail = ""
    m_term = _TRAILING_TERM_PAREN_RE.search(s)
    if m_term:
        term_tail = m_term.group(1)
        s = s[: m_term.start()]

    s = _STORE_TOKEN_RE.sub(" ", s)
    for _ in range(2):
        prev = s
        s = _TRAILING_CITY_PAREN_RE.sub("", s)
        s = _TRAILING_CITY_STATE_RE.sub("", s)
        s = _TRAILING_STATE_CODE_RE.sub("", s)
        s = _TRAILING_STATE_REGION_RE.sub("", s)
        s = _TRAILING_METRO_RE.sub("", s)
        if s == prev:
            break

    s = (s + term_tail).lower()
    s = s.replace("c++", "cpp").replace("c#", "csharp")
    s = re.sub(r"[^\w\s]", " ", s)
    normalized = " ".join(s.split())
    if not normalized:
        return " ".join(title.lower().split())
    return normalized


def workday_group_key(board_key: str, title: str) -> tuple[str, str]:
    """Return the (board_key, normalized_title) grouping key for a Workday posting."""
    return board_key, normalize_workday_title(title)


def workday_job_page_url(board, cxs_url: str) -> str | None:
    """Derive the public Workday job page URL from a validated CXS detail URL."""
    prefix = f"{board.cxs}/job/"
    if not isinstance(cxs_url, str) or not cxs_url.startswith(prefix):
        return None
    external_path = cxs_url[len(board.cxs):]
    return f"https://{board.host}/{board.site}{external_path}"


class _JSONLDExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=False)
        self._in_jsonld = False
        self._buf: list[str] = []
        self.blocks: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag.lower() == "script":
            script_type = ""
            for name, value in attrs:
                if name and name.lower() == "type" and isinstance(value, str):
                    script_type = value.split(";", 1)[0].strip().lower()
                    break
            if script_type == "application/ld+json":
                self._in_jsonld = True
                self._buf = []

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._in_jsonld:
            self._in_jsonld = False
            self.blocks.append("".join(self._buf))
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._in_jsonld:
            self._buf.append(data)


def _iter_jsonld_objects(node):
    if isinstance(node, dict):
        yield node
        graph = node.get("@graph")
        if isinstance(graph, list):
            for item in graph:
                yield from _iter_jsonld_objects(item)
    elif isinstance(node, list):
        for item in node:
            yield from _iter_jsonld_objects(item)


def _is_job_posting_type(value: object) -> bool:
    if isinstance(value, str):
        return value.strip().lower() == "jobposting"
    if isinstance(value, list):
        return any(isinstance(v, str) and v.strip().lower() == "jobposting" for v in value)
    return False


def _extract_jsonld_metadata(obj: dict) -> dict:
    fields: dict[str, str] = {}
    raw_title = obj.get("title")
    if isinstance(raw_title, str) and raw_title.strip():
        fields["title"] = raw_title.strip()[:500]
    raw_date = obj.get("datePosted")
    if isinstance(raw_date, str) and raw_date.strip():
        val = raw_date.strip()
        cand = val[:10] if len(val) >= 10 else val
        parsed_date = cand if timestamp(cand) == cand else timestamp(val)
        if parsed_date:
            fields["start_date"] = parsed_date
    raw_loc = obj.get("jobLocation")
    loc_items = raw_loc if isinstance(raw_loc, list) else ([raw_loc] if isinstance(raw_loc, dict) else [])
    locations: list[str] = []
    country = ""
    for item in loc_items:
        if not isinstance(item, dict):
            continue
        addr = item.get("address")
        if isinstance(addr, dict):
            parts = [
                addr.get(k).strip()
                for k in ("addressLocality", "addressRegion")
                if isinstance(addr.get(k), str) and addr.get(k).strip()
            ]
            if parts:
                locations.append(", ".join(parts))
            raw_c = addr.get("addressCountry")
            if isinstance(raw_c, dict):
                raw_c = raw_c.get("name")
            if isinstance(raw_c, str) and raw_c.strip() and not country:
                country = raw_c.strip()[:64]
        elif isinstance(addr, str) and addr.strip():
            locations.append(addr.strip())
    if locations:
        joined = "; ".join(dict.fromkeys(locations))
        fields["location"] = joined[:500]
    if country:
        fields["country"] = country
    return fields


def parse_workday_job_page_jsonld_detail(
    status_code: int, html_body: str | None
) -> tuple[str, str, dict]:
    """Extract description and metadata from a Workday public job page's JSON-LD."""
    if status_code in (404, 410):
        return "gone", "", {}
    if status_code != 200:
        return "error", f"HTTP {status_code}", {}
    if not isinstance(html_body, str) or not html_body.strip():
        return "error", "empty Workday job page", {}

    extractor = _JSONLDExtractor()
    try:
        extractor.feed(html_body)
        extractor.close()
    except Exception:
        return "error", "malformed Workday job page HTML", {}

    for raw_block in extractor.blocks:
        raw_block = raw_block.strip()
        if not raw_block:
            continue
        try:
            parsed = json.loads(raw_block)
        except (ValueError, RecursionError, TypeError):
            continue
        for obj in _iter_jsonld_objects(parsed):
            if not _is_job_posting_type(obj.get("@type")):
                continue
            raw_desc = obj.get("description")
            if isinstance(raw_desc, str) and raw_desc.strip():
                text = html_to_text(raw_desc, max_chars=MAX_DESCRIPTION_CHARS)
                if text:
                    return "ok", text, _extract_jsonld_metadata(obj)

    if _WORKDAY_PAGE_GONE_RE.search(html_body):
        return "gone", "", {}
    return "error", "missing JobPosting JSON-LD description", {}


def parse_workday_job_page_jsonld(status_code: int, html_body: str | None) -> tuple[str, str]:
    """Extract a cleaned JobPosting description from a Workday public job page's JSON-LD."""
    outcome, text, _ = parse_workday_job_page_jsonld_detail(status_code, html_body)
    return outcome, text


def parse_retry_after(value: str | None, *, now_utc: datetime | None = None) -> float | None:
    """Parse an HTTP Retry-After header (seconds or HTTP-date) into a nonnegative delay."""
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    try:
        delay = float(raw)
    except ValueError:
        try:
            parsed = parsedate_to_datetime(raw)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            ref = now_utc if now_utc is not None else datetime.now(timezone.utc)
            delay = parsed.timestamp() - ref.timestamp()
        except (ValueError, TypeError, OverflowError):
            return None
        if not math.isfinite(delay):
            return None
        return max(0.0, delay)
    if not math.isfinite(delay) or delay < 0:
        return None
    return delay


@dataclass
class _HostBucketState:
    rate: float
    tokens: float
    last_refill: float
    blocked_until: float = 0.0
    streak_429: int = 0
    total_429: int = 0
    stopped: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class HostTokenBucket:
    """Per-host adaptive AIMD token bucket with Retry-After and 429-streak circuit breaker."""

    def __init__(
        self,
        *,
        initial_rate: float = 0.5,
        min_rate: float = 0.05,
        max_rate: float = 2.0,
        increase_step: float = 0.05,
        max_429_streak: int = 2,
        capacity: float = 1.0,
        clock: Callable[[], float] | None = None,
        sleeper: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        self.initial_rate = initial_rate
        self.min_rate = min_rate
        self.max_rate = max_rate
        self.increase_step = increase_step
        self.max_429_streak = max_429_streak
        self.capacity = capacity
        self._clock = clock or time.monotonic
        self._sleeper = sleeper or asyncio.sleep
        self._hosts: dict[str, _HostBucketState] = {}

    def _state(self, host: str) -> _HostBucketState:
        key = host.lower()
        state = self._hosts.get(key)
        if state is None:
            now = self._clock()
            state = _HostBucketState(
                rate=self.initial_rate,
                tokens=self.capacity,
                last_refill=now,
            )
            self._hosts[key] = state
        return state

    def _refill(self, state: _HostBucketState, now: float) -> None:
        elapsed = max(0.0, now - state.last_refill)
        if elapsed > 0:
            state.tokens = min(self.capacity, state.tokens + elapsed * state.rate)
            state.last_refill = now

    def rate(self, host: str) -> float:
        return self._state(host).rate

    def is_stopped(self, host: str) -> bool:
        return self._state(host).stopped

    def stop_host(self, host: str) -> None:
        self._state(host).stopped = True

    def count_429(self, host: str) -> int:
        return self._state(host).total_429

    def counts_429(self) -> dict[str, int]:
        return {host: state.total_429 for host, state in self._hosts.items() if state.total_429 > 0}

    def top_429_hosts(self, limit: int = 5) -> list[dict]:
        ranked = sorted(self.counts_429().items(), key=lambda item: (-item[1], item[0]))[:limit]
        return [{"host": host, "count": count} for host, count in ranked]

    def wait_seconds(self, host: str) -> float | None:
        """Return seconds until a token is available for host, or None if stopped."""
        state = self._state(host)
        if state.stopped:
            return None
        now = self._clock()
        self._refill(state, now)
        token_wait = (1.0 - state.tokens) / state.rate if state.tokens < 1.0 else 0.0
        retry_wait = max(0.0, state.blocked_until - now)
        return max(token_wait, retry_wait)

    async def acquire(self, host: str, *, deadline: float | None = None) -> bool:
        """Wait for one token on host without exceeding deadline. Returns False if stopped or out of time."""
        state = self._state(host)
        async with state.lock:
            while True:
                if state.stopped:
                    return False
                now = self._clock()
                self._refill(state, now)
                token_wait = (1.0 - state.tokens) / state.rate if state.tokens < 1.0 - 1e-9 else 0.0
                retry_wait = max(0.0, state.blocked_until - now)
                wait = max(token_wait, retry_wait)
                if wait <= 1e-9:
                    state.tokens = max(0.0, state.tokens - 1.0)
                    return True
                if deadline is not None and now + wait >= deadline:
                    return False
                await self._sleeper(wait)

    def record_success(self, host: str) -> None:
        state = self._state(host)
        state.streak_429 = 0
        state.rate = min(self.max_rate, state.rate + self.increase_step)

    def record_client_error(self, host: str) -> None:
        state = self._state(host)
        state.streak_429 = 0

    def record_throttle(
        self,
        host: str,
        status: int,
        *,
        retry_after: str | None = None,
        now_utc: datetime | None = None,
    ) -> None:
        state = self._state(host)
        now = self._clock()
        state.rate = max(self.min_rate, state.rate / 2.0)
        state.tokens = 0.0
        state.last_refill = now
        parsed_delay = parse_retry_after(retry_after, now_utc=now_utc)
        if parsed_delay is not None:
            state.blocked_until = max(state.blocked_until, now + parsed_delay)
        elif status == 429:
            state.blocked_until = max(state.blocked_until, now + (1.0 / state.rate))
        if status == 429:
            state.streak_429 += 1
            state.total_429 += 1
            if state.streak_429 >= self.max_429_streak:
                state.stopped = True


def classify_failure_reason(error: str | None, statuses: list[int] | tuple[int, ...] = ()) -> str:
    """Bucket a poll or detail failure into a compact observability reason."""
    err = (error or "").strip()
    low = err.lower()
    if "timeout" in low or "timedout" in low or "timed out" in low:
        return "timeout"
    if 429 in statuses or "429" in low or "rate limit" in low:
        return "http_429"
    if any(500 <= s < 600 for s in statuses) or re.search(r"\bhttp\s+5\d\d\b", low):
        return "http_5xx"
    if any(400 <= s < 500 for s in statuses) or re.search(r"\bhttp\s+4\d\d\b", low):
        return "http_4xx"
    if any(token in low for token in (
        "invalid json", "jobs array", "incomplete", "listing without", "pagination",
        "cursor", "unrecognized", "missing workday", "errorcode", "json-ld", "malformed", "empty",
        "sitemap", "xml", "doctype", "entity", "urlset", "exceeded",
    )):
        return "parse"
    if 0 in statuses or any(token in low for token in ("error", "connect", "protocol", "ssl", "dns")):
        return "network"
    return "other"


def _board_host_from_key(board_key: str) -> str:
    ats, _, rest = board_key.partition(":")
    if ats == "workday":
        parts = rest.split("/")
        if len(parts) >= 2:
            return f"{parts[0]}.{parts[1]}.myworkdayjobs.com"
    if ats == "greenhouse":
        return "boards-api.greenhouse.io"
    if ats == "lever":
        return "api.eu.lever.co" if rest.endswith("/eu") else "api.lever.co"
    if ats == "ashby":
        return "api.ashbyhq.com"
    if ats == "smartrecruiters":
        return "api.smartrecruiters.com"
    if ats == "workable":
        return "apply.workable.com"
    return board_key


def build_poll_metrics(
    results: list[dict],
    *,
    board_hosts: dict[str, str] | None = None,
    elapsed_seconds: float = 0.0,
    shard: int | None = None,
    total: int | None = None,
    detail_stats: dict | None = None,
    known_posting_ids: set[str] | None = None,
) -> dict:
    """Build one structured JSON-serializable summary dict for a shard or board poll run."""
    board_failures: Counter[str] = Counter()
    host_429: Counter[str] = Counter()
    hosts_map = board_hosts or {}

    boards_ok = 0
    sitemap_ok = 0
    fallback_list_ok = 0
    discovery_failed = 0
    sitemap_urls_seen = 0
    sitemap_intern_candidates = 0
    new_postings_queued = 0
    for row in results:
        statuses = row.get("statuses") or ()
        c429 = sum(1 for s in statuses if s == 429)
        if c429:
            board_key = row.get("board", "")
            host = hosts_map.get(board_key) or _board_host_from_key(board_key)
            host_429[host.lower()] += c429
        path = row.get("discovery_path")
        is_workday = (
            row.get("ats") == "workday"
            or path in {"sitemap", "list", "failed"}
            or str(row.get("board", "")).startswith("workday:")
        )
        if row.get("ok"):
            boards_ok += 1
            if path == "sitemap":
                sitemap_ok += 1
            elif path == "list":
                fallback_list_ok += 1
            if type(row.get("sitemap_urls")) is int and row["sitemap_urls"] >= 0:
                sitemap_urls_seen += row["sitemap_urls"]
            if type(row.get("sitemap_candidates")) is int and row["sitemap_candidates"] >= 0:
                sitemap_intern_candidates += row["sitemap_candidates"]
            if is_workday:
                row_postings = row.get("postings") or ()
                if known_posting_ids is not None:
                    new_postings_queued += sum(
                        1
                        for posting in row_postings
                        if isinstance(posting, dict) and posting.get("id") not in known_posting_ids
                    )
                elif path == "sitemap":
                    new_postings_queued += len(row_postings)
        else:
            if is_workday:
                discovery_failed += 1
            reason = classify_failure_reason(row.get("error"), statuses)
            board_failures[reason] += 1

    details_attempted = 0
    details_ok = 0
    details_sibling_filled = 0
    details_jsonld_fallback = 0
    detail_failures: Counter[str] = Counter()
    if detail_stats:
        details_attempted = int(detail_stats.get("attempted", 0))
        details_ok = int(detail_stats.get("ok", 0))
        details_sibling_filled = int(detail_stats.get("sibling_filled", 0))
        details_jsonld_fallback = int(detail_stats.get("jsonld_fallback", 0))
        for reason, count in (detail_stats.get("failures") or {}).items():
            if count:
                detail_failures[reason] += int(count)
        for host, count in (detail_stats.get("host_429") or {}).items():
            if count:
                host_429[host.lower()] += int(count)

    top_429 = [
        {"host": host, "count": count}
        for host, count in sorted(host_429.items(), key=lambda item: (-item[1], item[0]))[:5]
    ]

    payload: dict = {
        "event": "shard_summary" if shard is not None else "poll_summary",
        "boards_attempted": len(results),
        "boards_ok": boards_ok,
        "board_failures": dict(sorted(board_failures.items())),
        "discovery_paths": {
            "sitemap_ok": sitemap_ok,
            "fallback_list_ok": fallback_list_ok,
            "failed": discovery_failed,
        },
        "sitemap_urls_seen": sitemap_urls_seen,
        "sitemap_intern_candidates": sitemap_intern_candidates,
        "new_postings_queued": new_postings_queued,
        "details_attempted": details_attempted,
        "details_ok": details_ok,
        "details_sibling_filled": details_sibling_filled,
        "details_jsonld_fallback": details_jsonld_fallback,
        "detail_failures": dict(sorted(detail_failures.items())),
        "top_429_hosts": top_429,
        "elapsed_seconds": round(max(0.0, float(elapsed_seconds)), 3),
    }
    if shard is not None:
        payload["shard"] = shard
    if total is not None:
        payload["of"] = total
    return payload


def valid_listing_hash(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def valid_description_source(value: object, *, board: str | None = None) -> bool:
    if not isinstance(value, str) or not value or len(value) > 1032 or _SURROGATE_RE.search(value):
        return False
    if value in ("cxs", "jsonld"):
        return True
    if value.startswith("sibling:"):
        ref_id = value.removeprefix("sibling:")
        if not ref_id or len(ref_id) > 1024 or ":" not in ref_id:
            return False
        if board is not None and not ref_id.startswith(board + ":"):
            return False
        return True
    return False


def valid_workday_details(details: object, board: str) -> bool:
    if not isinstance(details, dict) or len(details) > MAX_DETAILS_PER_SHARD or board.count(":") != 1:
        return False
    for pid, detail in details.items():
        if (
            not isinstance(pid, str) or not pid.startswith(board + ":")
            or len(pid) <= len(board) + 1 or len(pid) > 1024
            or _SURROGATE_RE.search(pid)
            or not isinstance(detail, dict) or not valid_listing_hash(detail.get("listing_hash"))
        ):
            return False
        if detail.get("outcome") in ("failed", "gone"):
            if set(detail) != {"outcome", "listing_hash"}:
                return False
        elif detail.get("outcome") == "ok":
            extra = detail.keys() - {"outcome", "listing_hash", "text"}
            if (
                not {"outcome", "listing_hash", "text"}.issubset(detail)
                or not extra.issubset({"start_date", "source", "title", "location", "country"})
                or not isinstance(detail["text"], str) or len(detail["text"]) > MAX_DESCRIPTION_CHARS
                or _SURROGATE_RE.search(detail["text"])
                or not _valid_legacy_start_date(detail.get("start_date"))
                or ("source" in detail and not valid_description_source(detail["source"], board=board))
                or (
                    "title" in detail
                    and (
                        not isinstance(detail["title"], str)
                        or not detail["title"].strip()
                        or len(detail["title"]) > 500
                        or bool(_SURROGATE_RE.search(detail["title"]))
                    )
                )
                or (
                    "location" in detail
                    and (
                        not isinstance(detail["location"], str)
                        or len(detail["location"]) > 500
                        or bool(_SURROGATE_RE.search(detail["location"]))
                    )
                )
                or (
                    "country" in detail
                    and (
                        not isinstance(detail["country"], str)
                        or len(detail["country"]) > 64
                        or bool(_SURROGATE_RE.search(detail["country"]))
                    )
                )
            ):
                return False
        else:
            return False
    return True


def _valid_legacy_start_date(value: object) -> bool:
    if value is None:
        return True
    if not isinstance(value, str) or len(value) > 32:
        return False
    try:
        return timestamp(value) == value
    except OverflowError:
        return False
