"""Poll public ATS boards and normalize their internship and co-op postings."""

import asyncio
import math
import random
import re
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx

from .classifiers import geography, is_internship, role, term_values
from .registry import Board, extract_workday_req_key

WORKDAY_LIMIT = 20
WORKDAY_MAX_PAGES = 5
WORKDAY_DEEP_PAGES_PER_RUN = 10
SMARTRECRUITERS_LIMIT = 100
SMARTRECRUITERS_MAX_PAGES = 50
WORKABLE_MAX_PAGES = 50
RETRIES = 2
WORKDAY_429_RETRIES = 4
WORKDAY_429_BACKOFF_BASE = 5.0
WORKDAY_CLUSTER_CONCURRENCY = 1
WORKDAY_CLUSTER_MIN_GAP = 0.5
MAX_RETRY_WAIT = 90
COOLDOWN_HOST = "apply.workable.com"
TRACKING_KEYS = {"gh_src", "source", "ref", "referrer", "lever-source", "fbclid", "gclid"}
IDENTITY_KEYS = {"gh_jid", "gh_job_id"}

_POSTED_DAYS_AGO_RE = re.compile(r"^posted\s+(\d+)\s+days?\s+ago$", re.I)
_WORKDAY_FACET_INTERN_RE = re.compile(r"\b(?:intern(?:s|ship(?:s)?)?|co[\s–-]?op|student(?:s)?)\b", re.I)
_WORKDAY_CLUSTER_HOST_RE = re.compile(r"^[^.]+\.(wd[0-9]+\.myworkdayjobs\.com)$", re.I)


def host_cluster_key(host: str | None) -> str:
    """Group Workday tenant hostnames by cluster (e.g. wd5.myworkdayjobs.com)."""
    if not host:
        return ""
    low = host.lower()
    m = _WORKDAY_CLUSTER_HOST_RE.match(low)
    return m.group(1) if m else low


class PollError(ValueError):
    """The board did not yield a usable search window."""


class CookieFreeTransport(httpx.AsyncHTTPTransport):
    async def handle_async_request(self, request):
        response = await super().handle_async_request(request)
        response.headers.pop("set-cookie", None)
        return response


def retry_delay(value, attempt, *, base: float = 1.0, cap: float | None = None):
    if value:
        try:
            delay = float(value)
        except ValueError:
            try:
                parsed = parsedate_to_datetime(value)
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                delay = parsed.timestamp() - datetime.now(timezone.utc).timestamp()
            except (ValueError, TypeError, OverflowError):
                delay = None
            if delay is not None and math.isfinite(delay) and delay > 0:
                return delay
        else:
            if math.isfinite(delay) and delay >= 0:
                return delay
    delay = base * (2 ** attempt) + random.uniform(0, 1)
    if cap is not None:
        delay = min(delay, cap)
    return delay


class Network:
    def __init__(self, client, *, workday_min_gap: float | None = None, time_budget: float | None = None):
        self.client = client
        self.global_limit = asyncio.Semaphore(48)
        self.limits = defaultdict(lambda: asyncio.Semaphore(4))
        self.cluster_limits = defaultdict(lambda: asyncio.Semaphore(WORKDAY_CLUSTER_CONCURRENCY))
        self.workday_min_gap = WORKDAY_CLUSTER_MIN_GAP if workday_min_gap is None else workday_min_gap
        # Deep-sweep Workday pages stay at concurrency 1 per host to respect rate limits.
        self.deep_limits = defaultdict(lambda: asyncio.Semaphore(1))
        # Workable enforces a host-wide cooldown under cursor traffic.
        self.limits[COOLDOWN_HOST] = asyncio.Semaphore(1)
        self.ready_at = defaultdict(float)
        self.time_budget = time_budget
        self._deadline = None

    def _past_deadline(self, loop, extra: float = 0.0) -> bool:
        if self.time_budget is None:
            return False
        if self._deadline is None:
            self._deadline = loop.time() + self.time_budget
        return loop.time() + extra > self._deadline

    async def request_response(self, method, url, body, statuses, *, deep: bool = False):
        host = urlsplit(url).hostname
        cluster = host_cluster_key(host)
        is_cluster = bool(cluster and cluster != (host or "").lower())
        loop = asyncio.get_running_loop()
        max_attempts = (WORKDAY_429_RETRIES if is_cluster else RETRIES) + 1
        for attempt in range(max_attempts):
            if self._past_deadline(loop):
                raise PollError("time budget exhausted")
            if deep:
                async with self.deep_limits[host]:
                    response, status, delay, should_return, err_label = await self._attempt_request(
                        host, cluster, is_cluster, loop, method, url, body, statuses, attempt
                    )
            else:
                response, status, delay, should_return, err_label = await self._attempt_request(
                    host, cluster, is_cluster, loop, method, url, body, statuses, attempt
                )
            if should_return:
                return response
            label = err_label or f"HTTP {status}"
            if delay > MAX_RETRY_WAIT:
                raise PollError(f"{label}, retry deferred ({math.ceil(delay)}s)")
            allowed_retries = WORKDAY_429_RETRIES if (is_cluster and status == 429) else RETRIES
            if attempt >= allowed_retries:
                raise PollError(f"{label}, retry budget exhausted")
            if self._past_deadline(loop, delay):
                raise PollError(f"{label}, time budget exhausted")
            await asyncio.sleep(delay)

    async def _attempt_request(self, host, cluster, is_cluster, loop, method, url, body, statuses, attempt):
        async with self.limits[host]:
            if is_cluster:
                async with self.cluster_limits[cluster]:
                    return await self._send_paced(
                        host, cluster, True, loop, method, url, body, statuses, attempt
                    )
            return await self._send_paced(
                host, cluster, False, loop, method, url, body, statuses, attempt
            )

    async def _send_paced(self, host, cluster, is_cluster, loop, method, url, body, statuses, attempt):
        while (wait := max(self.ready_at[host], self.ready_at[cluster]) - loop.time()) > 0:
            if wait > MAX_RETRY_WAIT:
                raise PollError(f"host cooldown deferred ({math.ceil(wait)}s)")
            if self._past_deadline(loop, wait):
                raise PollError("time budget exhausted")
            await asyncio.sleep(wait)
        if is_cluster and self.workday_min_gap > 0:
            self.ready_at[cluster] = max(
                self.ready_at[cluster], loop.time() + self.workday_min_gap
            )
        try:
            async with self.global_limit:
                response = await self.client.request(method, url, json=body)
        except httpx.HTTPError as error:
            statuses.append(0)
            return None, 0, retry_delay(None, attempt), False, type(error).__name__
        finally:
            if host == COOLDOWN_HOST:
                self.ready_at[host] = loop.time() + 1
        status = response.status_code
        statuses.append(status)
        if status != 429 and not 500 <= status < 600:
            return response, status, 0.0, True, None
        header = response.headers.get("Retry-After")
        if is_cluster and status == 429:
            delay = retry_delay(
                header, attempt, base=WORKDAY_429_BACKOFF_BASE, cap=MAX_RETRY_WAIT
            )
        else:
            delay = retry_delay(header, attempt)
        if status == 429 or header:
            cooldown_until = loop.time() + delay
            self.ready_at[host] = max(self.ready_at[host], cooldown_until)
            if is_cluster:
                self.ready_at[cluster] = max(self.ready_at[cluster], cooldown_until)
        return response, status, delay, False, None

    async def request(self, method, url, body, statuses, *, deep: bool = False):
        response = await self.request_response(method, url, body, statuses, deep=deep)
        if response.status_code != 200:
            raise PollError(f"HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError as error:
            raise PollError("invalid JSON (HTTP 200)") from error


def as_object(value):
    return value if isinstance(value, dict) else {}


def as_list(value):
    return value if isinstance(value, list) else []


def identifier(value):
    if isinstance(value, str):
        return value.strip()
    return str(value) if type(value) is int else ""


def timestamp(value):
    """Convert Lever milliseconds and explicit provider timestamps to UTC ISO 8601."""
    try:
        if type(value) in (int, float):
            parsed = datetime.fromtimestamp(value / 1000, timezone.utc)
        elif isinstance(value, str):
            parsed = datetime.fromisoformat(value)
            if parsed.tzinfo is None:
                return value if len(value) == 10 else None
        else:
            return None
    except (ValueError, OSError, OverflowError):
        return None
    return parsed.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def canonical_url(url):
    """Keep the apply destination and identity parameters while removing tracking."""
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        return None
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
        return None
    host = parts.netloc.lower() if port else parts.hostname
    path = parts.path.rstrip("/") or "/"
    if host in {"jobs.lever.co", "jobs.eu.lever.co", "jobs.ashbyhq.com"}:
        path = path.removesuffix("/apply")
    parameters = []
    for name, value in parse_qsl(parts.query, keep_blank_values=True):
        key = name.lower()
        if key.startswith("utm_") or key in TRACKING_KEYS:
            continue
        if key in IDENTITY_KEYS and path.endswith(f"/jobs/{value}"):
            continue
        parameters.append((name, value))
    return urlunsplit((parts.scheme, host, path, urlencode(sorted(parameters)), ""))


def parse_workday_posted_on(value, observed_at: datetime | None = None) -> str | None:
    """Parse Workday relative postedOn text into YYYY-MM-DD relative to observed_at.

    Returns None for 'Posted 30+ Days Ago' or unrecognized text so we never invent a date.
    """
    if not isinstance(value, str):
        return None
    text = " ".join(value.strip().split())
    if not text or "+" in text:
        return None
    ref_dt = observed_at if observed_at is not None else datetime.now(timezone.utc)
    if ref_dt.tzinfo is None:
        ref_dt = ref_dt.replace(tzinfo=timezone.utc)
    ref_date = ref_dt.astimezone(timezone.utc).date()
    low = text.lower()
    if low in {"posted today", "today"}:
        return ref_date.isoformat()
    if low in {"posted yesterday", "yesterday"}:
        return (ref_date - timedelta(days=1)).isoformat()
    match = _POSTED_DAYS_AGO_RE.fullmatch(text)
    if match:
        days = int(match.group(1))
        if 0 <= days <= 365:
            return (ref_date - timedelta(days=days)).isoformat()
    return None


def _iter_workday_facets(facets):
    for item in as_list(facets):
        if not isinstance(item, dict):
            continue
        param = item.get("facetParameter")
        values = as_list(item.get("values"))
        if values and isinstance(values[0], dict) and "facetParameter" in values[0]:
            yield from _iter_workday_facets(values)
        elif isinstance(param, str) and values:
            yield param, values


def detect_workday_intern_facets(payload, total: int) -> dict[str, list[str]]:
    """Return a single server-side appliedFacets filter if Workday exposes an explicit intern/co-op/student workerSubType."""
    if not isinstance(payload, dict) or total <= 0:
        return {}
    by_param: dict[str, list[dict]] = {}
    for param, values in _iter_workday_facets(payload.get("facets")):
        by_param.setdefault(param, []).extend(values)

    # Restrict automatic facet narrowing to workerSubType (employment contract subtype);
    # never narrow on jobFamily/jobFamilyGroup where technical internships sit under Engineering/IT.
    candidates = (("workerSubType", _WORKDAY_FACET_INTERN_RE),)
    for param, pattern in candidates:
        values = by_param.get(param)
        if not values:
            continue
        ids: list[str] = []
        matched_count = 0
        for entry in values:
            if not isinstance(entry, dict):
                continue
            desc = entry.get("descriptor")
            fid = entry.get("id")
            count = entry.get("count")
            if (
                isinstance(desc, str)
                and isinstance(fid, str)
                and fid.strip()
                and pattern.search(desc)
                and (count is None or (isinstance(count, int) and count > 0))
            ):
                ids.append(fid.strip())
                if isinstance(count, int):
                    matched_count += count
        if ids and (matched_count == 0 or matched_count < total):
            return {param: ids}
    return {}


def normalize(board: Board, row, *, observed_at: datetime | None = None):
    """Build one normalized posting, or return None for a filtered listing."""
    ats = board.ats
    title = row.get("title") or row.get("text") or row.get("name")
    if not isinstance(title, str) or not title.strip():
        raise PollError("listing without a title")
    title = title.strip()
    categories = as_object(row.get("categories"))
    employment = (
        categories.get("commitment"),
        *(row.get(key) for key in ("employmentType", "typeOfEmployment", "employment_type", "type")),
    )
    if not is_internship(title, employment) or row.get("isListed") is False:
        return None

    place = as_object(row.get("location"))
    country = ""
    key = identifier(row.get("id"))
    updated = row.get("updated_at") or row.get("updatedAt")

    if ats == "greenhouse":
        locations = [place.get("name")]
        published, url = row.get("first_published"), row.get("absolute_url")
    elif ats == "lever":
        locations = as_list(categories.get("allLocations")) or [categories.get("location")]
        published, url = row.get("createdAt"), row.get("hostedUrl")
    elif ats == "ashby":
        locations = [row.get("location"), *(as_object(loc).get("location") for loc in as_list(row.get("secondaryLocations")))]
        country = as_object(as_object(row.get("address")).get("postalAddress")).get("addressCountry")
        published, url = row.get("publishedAt"), row.get("jobUrl")
        if not key and isinstance(url, str):
            ashby_url = canonical_url(url)
            if ashby_url:
                key = urlsplit(ashby_url).path.rsplit("/", 1)[-1]
    elif ats == "smartrecruiters":
        country = place.get("country")
        locations = [place.get("city"), place.get("region"), country]
        published = row.get("releasedDate")
        key = key or identifier(row.get("uuid"))
        url = row.get("jobAdUrl") or (f"https://jobs.smartrecruiters.com/{board.token}/{key}" if key else None)
    elif ats == "workable":
        country = place.get("countryCode") or place.get("country_code")
        locations = [place.get("location_str") or row.get("location")] if not place.get("city") else [
            place.get("city"), place.get("region"), place.get("country")
        ]
        published = row.get("published")
        key = identifier(row.get("shortcode")) or key
        url = row.get("url") or (f"https://apply.workable.com/{board.token}/j/{key}/" if key else None)
    else:
        locations = [row.get("locationsText")]
        published = row.get("postedDate") or parse_workday_posted_on(row.get("postedOn"), observed_at=observed_at)
        path = row.get("externalPath")
        if not isinstance(path, str) or not path.startswith("/job/"):
            raise PollError("Workday listing without externalPath")
        url = f"https://{board.host}/{board.site}{path}"
        slug = path.rstrip("/").rsplit("/", 1)[-1]
        key = extract_workday_req_key(slug, path.removeprefix("/job/"))

    url = canonical_url(url)
    if not key or url is None:
        raise PollError("internship listing without a usable ID or URL")
    locations = list(dict.fromkeys(part.strip() for part in locations if isinstance(part, str) and part.strip()))
    terms = term_values(title)
    team = " ".join(str(categories.get(name) or "") for name in ("team", "department"))
    return {
        "id": f"{board.key}:{key}",
        "company": board.company,
        "title": title,
        "location": "; ".join(locations),
        "url": url,
        "ats": ats,
        "ats_published_at": timestamp(published),
        "ats_updated_at": timestamp(updated),
        "term_guess": terms[0] if len(terms) == 1 else None,
        "role_family": role(title, team),
        "us_flag": geography(locations, country if isinstance(country, str) else ""),
    }


ROW_KEYS = {
    "greenhouse": "jobs",
    "ashby": "jobs",
    "smartrecruiters": "content",
    "workable": "results",
    "workday": "jobPostings",
}


def rows_from(ats, payload):
    rows = payload if ats == "lever" else as_object(payload).get(ROW_KEYS[ats])
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise PollError(f"invalid {ats} jobs array")
    return rows


def read_total(payload, key, *, required=True):
    total = payload.get(key)
    if total is None and not required:
        return None
    if type(total) is not int or total < 0:
        raise PollError(f"invalid pagination total ({key})")
    return total


def check_page(rows, expected):
    if len(rows) != expected:
        raise PollError(f"incomplete page ({len(rows)} rows, expected {expected})")


async def fetch_rows(board, fetch, *, deep_cursors: dict[str, int] | None = None):
    if board.ats == "workday":
        rows = []
        complete = True
        next_cursors: dict[str, int] = {}
        deep_start = WORKDAY_MAX_PAGES * WORKDAY_LIMIT
        deep_queue: list[tuple[str, dict[str, list[str]], int, int]] = []
        # Phase 1: read the first WORKDAY_MAX_PAGES pages for both searches before any deep sweep,
        # so a rate-limit cooldown during deep sweep can never abort the base window of the second search.
        for search in ("intern", "co-op"):
            applied_facets: dict[str, list[str]] = {}
            unfiltered_truncated = False
            first, page = await fetch(search=search)
            first_total = read_total(page, "total")
            check_page(first, min(first_total, WORKDAY_LIMIT))

            # If Workday truncates results and exposes an explicit intern/student facet, narrow server-side.
            if first_total > deep_start:
                facet_filter = detect_workday_intern_facets(page, first_total)
                if facet_filter:
                    narrowed_first, narrowed_page = await fetch(search=search, applied_facets=facet_filter)
                    narrowed_total = read_total(narrowed_page, "total")
                    check_page(narrowed_first, min(narrowed_total, WORKDAY_LIMIT))
                    if narrowed_total > 0:
                        rows.extend(first)
                        applied_facets = facet_filter
                        first, page = narrowed_first, narrowed_page
                        first_total = narrowed_total
                        unfiltered_truncated = True

            rows.extend(first)
            fetched = len(first)
            reported_total = first_total
            max_total = first_total
            pages = 1
            while fetched < reported_total and pages < WORKDAY_MAX_PAGES:
                offset = pages * WORKDAY_LIMIT
                next_rows, next_payload = await fetch(
                    search=search, offset=offset, applied_facets=applied_facets
                )
                next_total = read_total(next_payload, "total")
                if next_total > 0 and next_total != first_total:
                    complete = False
                    max_total = max(max_total, next_total)
                # Workday totals can change between offsets (or report 0 on offset > 0).
                # A full page covers the window; a shorter page must agree with a reported total.
                expected_sizes = {min(reported_total - offset, WORKDAY_LIMIT)}
                if next_total > 0:
                    expected_sizes.add(min(next_total - offset, WORKDAY_LIMIT))
                    if next_total != reported_total:
                        expected_sizes.add(WORKDAY_LIMIT)
                if not next_rows or len(next_rows) not in expected_sizes:
                    raise PollError(f"incomplete Workday page at offset {offset}")
                rows.extend(next_rows)
                fetched += len(next_rows)
                pages += 1
                if next_total > 0 and next_total != reported_total:
                    reported_total = next_total
                if len(next_rows) < WORKDAY_LIMIT:
                    break

            search_truncated = fetched < max_total or fetched < reported_total
            if search_truncated or unfiltered_truncated:
                complete = False

            if search_truncated and deep_cursors is not None:
                deep_queue.append((search, applied_facets, reported_total, max_total))

        # Phase 2: bounded rotating deep sweep for incomplete boards (concurrency 1 per host).
        for search, applied_facets, reported_total, max_total in deep_queue:
            total_bound = max(reported_total, max_total)
            cur = deep_cursors.get(search) if deep_cursors is not None else None
            if type(cur) is not int or cur < deep_start or cur >= total_bound:
                cur = deep_start
            offset = cur
            deep_pages = 0
            wrapped = False
            while deep_pages < WORKDAY_DEEP_PAGES_PER_RUN and offset < reported_total:
                try:
                    next_rows, next_payload = await fetch(
                        search=search, offset=offset, applied_facets=applied_facets, deep=True
                    )
                except PollError:
                    # Preserve base-window results and resume from this offset next run.
                    break
                next_total = read_total(next_payload, "total")
                if next_total > 0 and next_total != reported_total:
                    reported_total = next_total
                    max_total = max(max_total, next_total)
                if not next_rows:
                    wrapped = True
                    break
                rows.extend(next_rows)
                offset += len(next_rows)
                deep_pages += 1
                if len(next_rows) < WORKDAY_LIMIT or offset >= reported_total:
                    wrapped = True
                    break
            next_cursors[search] = deep_start if (wrapped or offset >= reported_total) else offset

        return rows, complete, next_cursors

    rows, payload = await fetch()
    rows = list(rows)
    complete = True
    if board.ats == "smartrecruiters":
        total = read_total(payload, "totalFound")
        check_page(rows, min(total, SMARTRECRUITERS_LIMIT))
        pages = 1
        for offset in range(SMARTRECRUITERS_LIMIT, total, SMARTRECRUITERS_LIMIT):
            if pages >= SMARTRECRUITERS_MAX_PAGES:
                complete = False
                break
            page, next_payload = await fetch(offset=offset)
            if read_total(next_payload, "totalFound") != total:
                raise PollError("SmartRecruiters pagination total changed")
            check_page(page, min(total - offset, SMARTRECRUITERS_LIMIT))
            rows.extend(page)
            pages += 1
        if len(rows) < total:
            complete = False
    elif board.ats == "workable":
        total = read_total(payload, "total", required=False)
        seen = set()
        pages = 1
        while (cursor := payload.get("nextPage")):
            if pages >= WORKABLE_MAX_PAGES:
                complete = False
                break
            if not isinstance(cursor, str) or cursor in seen:
                raise PollError("invalid or repeated Workable cursor")
            seen.add(cursor)
            page, payload = await fetch(cursor=cursor)
            if not page:
                raise PollError("empty Workable cursor page")
            rows.extend(page)
            pages += 1
        if complete and total is not None:
            check_page(rows, total)
    return rows, complete, {}


async def poll_board(
    network,
    board,
    *,
    deep_cursors: dict[str, int] | None = None,
    observed_at: datetime | None = None,
):
    statuses = []
    obs_time = observed_at or datetime.now(timezone.utc)

    async def fetch(*, deep: bool = False, **options):
        payload = await network.request(*board.request(**options), statuses=statuses, deep=deep)
        return rows_from(board.ats, payload), payload

    postings = {}
    error = None
    complete = False
    next_cursors: dict[str, int] = {}
    try:
        raw_rows, complete, next_cursors = await fetch_rows(board, fetch, deep_cursors=deep_cursors)
        for row in raw_rows:
            posting = normalize(board, row, observed_at=obs_time)
            if posting is not None:
                postings.setdefault(posting["id"], posting)
    except PollError as failure:
        postings.clear()
        complete = False
        next_cursors = {}
        error = str(failure)
    result = {
        "board": board.key,
        "ats": board.ats,
        "ok": error is None,
        "complete": bool(complete and error is None),
        "postings": list(postings.values()),
        "error": error,
        "requests": len(statuses),
        "statuses": statuses,
    }
    if next_cursors:
        result["deep_cursors"] = next_cursors
    return result


async def poll_boards(
    boards,
    *,
    transport=None,
    deep_cursors: dict[str, dict[str, int]] | None = None,
    observed_at: datetime | None = None,
    time_budget: float | None = None,
):
    if transport is None:
        transport = CookieFreeTransport(
            trust_env=False,
            limits=httpx.Limits(max_connections=64, max_keepalive_connections=32),
        )
    obs_time = observed_at or datetime.now(timezone.utc)
    cursors_by_board = deep_cursors or {}
    async with httpx.AsyncClient(
        transport=transport,
        headers={"User-Agent": "InternHarness/0.1", "Accept": "application/json, text/plain;q=0.9"},
        timeout=httpx.Timeout(18, connect=8),
        trust_env=False,
    ) as client:
        network = Network(client, time_budget=time_budget)
        return await asyncio.gather(
            *(
                poll_board(
                    network,
                    board,
                    deep_cursors=cursors_by_board.get(board.key),
                    observed_at=obs_time,
                )
                for board in boards
            )
        )
