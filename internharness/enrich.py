"""Description fetching, caching, rule tagging, and incomplete-board closure checks."""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import os
import re
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

import httpx

from .classifiers import geography, is_placeholder_location, role, term_values
from .poll import (
    CookieFreeTransport,
    Network,
    PollError,
    as_list,
    as_object,
    canonical_url,
    host_cluster_key,
    identifier,
    parse_workday_posted_on,
    timestamp,
)
from .registry import Board, load_registry, shard_index
from .state import close_posting, close_stale_postings, listing_hash
from .tags import MAX_DESCRIPTION_CHARS, TAGS_VERSION, html_to_text, model_tagger, tag_posting
from .workday_details import (
    MAX_BACKLOG_BYTES,
    MAX_BACKLOG_ENTRIES,
    MAX_BACKLOG_ENTRIES_PER_SHARD,
    MAX_BACKLOG_ENTRY_BYTES,
    WORKDAY_SHARDS,
    normalize_workday_title,
)

DETAIL_BUDGET_PER_HOST = 150
# Re-tagging takes about 30 ms per description, so this adds about 90 seconds to a run.
RETAG_BUDGET = 3000
DETAIL_CLOSURE_RECHECK_HOURS = 6
MAX_WORKDAY_DETAIL_ATTEMPTS = 5
CACHE_RETENTION_DAYS = 90
BATCH_ATS = frozenset({"greenhouse", "lever", "ashby"})

_SR_UUID_PREFIX_RE = re.compile(
    r"^([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})(?:-|$)",
    re.I,
)
_SR_DIGITS_PREFIX_RE = re.compile(r"^(\d+)(?:-|$)")

_WORKDAY_GONE_RE = re.compile(
    r"\b(?:no\s+longer\s+(?:available|accepting\s+applications|open)|"
    r"doesn['’]?t\s+exist|does\s+not\s+exist|"
    r"page\s+you\s+(?:are\s+looking\s+for|requested)\s+(?:doesn['’]?t|does\s+not)\s+exist|"
    r"posting\s+(?:has\s+expired|is\s+closed)|"
    r"position\s+has\s+been\s+filled)\b",
    re.I,
)


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_cache(path: str | Path) -> dict[str, dict]:
    """Load description cache from .jsonl.gz (or plain .jsonl)."""
    path = Path(path)
    if not path.exists():
        return {}
    opener = gzip.open if path.suffix == ".gz" else open
    cache: dict[str, dict] = {}
    with opener(path, "rt", encoding="utf-8") as stream:
        for line_no, line in enumerate(stream, 1):
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            if not isinstance(row, dict) or not {"id", "sha256", "fetched_at", "text"}.issubset(row):
                raise ValueError(f"{path}:{line_no}: invalid description cache record")
            cache[row["id"]] = {
                "id": row["id"],
                "sha256": row["sha256"],
                "fetched_at": row["fetched_at"],
                "text": row["text"],
            }
    return cache


def save_cache(path: str | Path, cache: dict[str, dict]) -> None:
    """Atomically write deterministic description cache (.jsonl.gz or .jsonl)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        mode="wb", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as raw:
        temporary = Path(raw.name)
        try:
            if path.suffix == ".gz":
                with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0) as gz:
                    for pid in sorted(cache):
                        line = json.dumps(cache[pid], ensure_ascii=False, separators=(",", ":")) + "\n"
                        gz.write(line.encode("utf-8"))
            else:
                for pid in sorted(cache):
                    line = json.dumps(cache[pid], ensure_ascii=False, separators=(",", ":")) + "\n"
                    raw.write(line.encode("utf-8"))
            raw.flush()
            raw.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def _board_from_key(board_key: str, ats: str, sample_url: str, boards_by_key: dict[str, Board]) -> Board:
    if board_key in boards_by_key:
        return boards_by_key[board_key]
    suffix = board_key.split(":", 1)[1]
    if ats == "workday":
        parts = suffix.split("/")
        token = parts[0]
        wd = parts[1] if len(parts) > 1 else "wd5"
        site = parts[2] if len(parts) > 2 else ""
        # Recover case-preserved site from posting URL if available.
        url_parts = urlsplit(sample_url)
        segs = [s for s in url_parts.path.split("/") if s]
        if segs and segs[0].lower() == site.lower():
            site = segs[0]
        return Board(company=token, ats=ats, token=token, wd=wd, site=site)
    if ats == "lever":
        parts = suffix.split("/")
        return Board(company=parts[0], ats=ats, token=parts[0], wd=parts[1] if len(parts) > 1 else "")
    if ats == "smartrecruiters":
        token = suffix
        parsed = urlsplit(sample_url)
        if (parsed.hostname or "").lower() == "jobs.smartrecruiters.com":
            segs = [s for s in parsed.path.split("/") if s]
            if len(segs) >= 3 and segs[0].lower() == "ni":
                segs = segs[1:]
            if segs and segs[0].lower() == token.lower():
                token = segs[0]
        return Board(company=token, ats=ats, token=token)
    return Board(company=suffix, ats=ats, token=suffix)


def batch_description_request(board: Board) -> tuple[str, str, dict | None]:
    """Return cheapest board-level description request for Greenhouse, Lever, or Ashby."""
    if board.ats == "greenhouse":
        return "GET", f"https://boards-api.greenhouse.io/v1/boards/{board.token}/jobs?content=true", None
    if board.ats == "lever":
        lever_host = "api.eu.lever.co" if board.wd == "eu" else "api.lever.co"
        return "GET", f"https://{lever_host}/v0/postings/{board.token}?mode=json", None
    if board.ats == "ashby":
        return "GET", f"https://api.ashbyhq.com/posting-api/job-board/{board.token}", None
    raise ValueError(f"{board.ats} does not use batch description fetching")


def detail_request_for_posting(board: Board, posting: dict) -> tuple[str, str, dict | None]:
    """Return per-posting detail request URL for SmartRecruiters, Workable, or Workday."""
    pid = posting["id"]
    posting_key = pid.rsplit(":", 1)[-1]
    url = posting["url"]
    if board.ats == "smartrecruiters":
        sr_id = posting_key
        parsed = urlsplit(url)
        if (parsed.hostname or "").lower() == "jobs.smartrecruiters.com":
            segs = [s for s in parsed.path.split("/") if s]
            if len(segs) >= 2:
                raw_seg = segs[-1]
                m_uuid = _SR_UUID_PREFIX_RE.match(raw_seg)
                if m_uuid:
                    sr_id = m_uuid.group(1)
                else:
                    m_digits = _SR_DIGITS_PREFIX_RE.match(raw_seg)
                    if m_digits:
                        sr_id = m_digits.group(1)
        return "GET", f"https://api.smartrecruiters.com/v1/companies/{board.token}/postings/{sr_id}", None
    if board.ats == "workable":
        return "GET", f"https://apply.workable.com/api/v2/accounts/{board.token}/jobs/{posting_key}", None
    if board.ats == "workday":
        path = urlsplit(url).path
        idx = path.find("/job/")
        if idx != -1:
            external_path = path[idx:]
        else:
            external_path = f"/job/{posting_key}"
        return "GET", f"{board.cxs}{external_path}", None
    raise ValueError(f"unsupported detail ATS: {board.ats}")


def parse_batch_descriptions(board: Board, payload) -> dict[str, str]:
    """Extract {posting_id: plain_text} from a board-level GH/Lever/Ashby payload."""
    descriptions: dict[str, str] = {}
    if board.ats == "greenhouse":
        rows = as_list(as_object(payload).get("jobs"))
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = identifier(row.get("id"))
            if not key:
                continue
            descriptions[f"{board.key}:{key}"] = html_to_text(
                row.get("content") or "", max_chars=MAX_DESCRIPTION_CHARS
            )
    elif board.ats == "lever":
        rows = as_list(payload)
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = identifier(row.get("id"))
            if not key:
                continue
            parts: list[str] = []
            main_desc = row.get("descriptionPlain") or row.get("description")
            if main_desc:
                parts.append(html_to_text(main_desc, max_chars=MAX_DESCRIPTION_CHARS))
            for lst in as_list(row.get("lists")):
                if not isinstance(lst, dict):
                    continue
                heading = lst.get("text")
                body = lst.get("content")
                if heading:
                    parts.append(html_to_text(heading, max_chars=MAX_DESCRIPTION_CHARS))
                if body:
                    parts.append(html_to_text(body, max_chars=MAX_DESCRIPTION_CHARS))
            extra = row.get("additionalPlain") or row.get("additional")
            if extra:
                parts.append(html_to_text(extra, max_chars=MAX_DESCRIPTION_CHARS))
            combined = "\n\n".join(p for p in parts if p)
            descriptions[f"{board.key}:{key}"] = combined[:MAX_DESCRIPTION_CHARS]
    elif board.ats == "ashby":
        rows = as_list(as_object(payload).get("jobs"))
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = identifier(row.get("id"))
            if not key and isinstance(row.get("jobUrl"), str):
                c_url = canonical_url(row["jobUrl"])
                if c_url:
                    key = urlsplit(c_url).path.rsplit("/", 1)[-1]
            if not key:
                continue
            plain = row.get("descriptionPlain")
            if isinstance(plain, str) and plain.strip():
                text = html_to_text(plain, max_chars=MAX_DESCRIPTION_CHARS)
            else:
                text = html_to_text(row.get("descriptionHtml") or "", max_chars=MAX_DESCRIPTION_CHARS)
            descriptions[f"{board.key}:{key}"] = text
    return descriptions


def parse_detail_response(ats: str, status_code: int, payload) -> tuple[str, str]:
    """Classify one detail HTTP response as ('ok', text), ('gone', ''), or ('error', reason)."""
    if status_code in (404, 410):
        return "gone", ""
    if status_code != 200:
        return "error", f"HTTP {status_code}"
    if not isinstance(payload, dict):
        return "error", "invalid detail JSON"

    if ats == "smartrecruiters":
        if payload.get("active") is False or str(payload.get("status", "")).upper() in {
            "CLOSED", "CANCELLED", "ARCHIVED",
        }:
            return "gone", ""
        if payload.get("error") is not None or payload.get("errorCode") is not None:
            return "error", "SmartRecruiters error response"
        if not any(k in payload for k in ("jobAd", "id", "uuid")):
            return "error", "unrecognized SmartRecruiters detail response"
        sections = as_object(as_object(payload.get("jobAd")).get("sections"))
        ordered = ["companyDescription", "jobDescription", "qualifications", "additionalInformation"]
        seen = set()
        parts: list[str] = []
        for name in ordered + [k for k in sections if k not in ordered]:
            if name in seen:
                continue
            seen.add(name)
            sec = as_object(sections.get(name))
            sec_title = sec.get("title")
            sec_text = sec.get("text")
            if sec_text:
                chunk = html_to_text(sec_text, max_chars=MAX_DESCRIPTION_CHARS)
                if sec_title and isinstance(sec_title, str) and sec_title.strip():
                    parts.append(f"{sec_title.strip()}\n{chunk}")
                elif chunk:
                    parts.append(chunk)
        return "ok", "\n\n".join(parts)[:MAX_DESCRIPTION_CHARS]

    if ats == "workable":
        if str(payload.get("state", "")).lower() in {"closed", "archived"}:
            return "gone", ""
        if payload.get("error") is not None or payload.get("errorCode") is not None:
            return "error", "Workable error response"
        if not any(k in payload for k in ("description", "requirements", "benefits", "shortcode", "title")):
            return "error", "unrecognized Workable detail response"
        parts = []
        for field in ("description", "requirements", "benefits"):
            val = payload.get(field)
            if val:
                chunk = html_to_text(val, max_chars=MAX_DESCRIPTION_CHARS)
                if chunk:
                    parts.append(chunk)
        return "ok", "\n\n".join(parts)[:MAX_DESCRIPTION_CHARS]

    if ats == "workday":
        msg = " ".join(str(payload.get(k) or "") for k in ("message", "error", "errorMessage"))
        if msg and _WORKDAY_GONE_RE.search(msg):
            return "gone", ""
        if payload.get("errorCode") is not None:
            return "error", f"Workday errorCode {payload.get('errorCode')}"
        info = payload.get("jobPostingInfo")
        if not isinstance(info, dict):
            return "error", "missing Workday jobPostingInfo"
        raw_desc = info.get("jobDescription") or ""
        if info.get("canApply") is False and not str(raw_desc).strip():
            return "gone", ""
        text = html_to_text(raw_desc, max_chars=MAX_DESCRIPTION_CHARS)
        if not text and any(
            isinstance(info.get(k), str) and _WORKDAY_GONE_RE.search(info[k])
            for k in ("title", "postingMessage", "status")
        ):
            return "gone", ""
        return "ok", text

    return "error", f"unsupported detail ATS: {ats}"


def extract_workday_start_date(payload) -> str | None:
    """Extract normalized posting date (YYYY-MM-DD) from Workday jobPostingInfo.startDate."""
    if not isinstance(payload, dict):
        return None
    info = payload.get("jobPostingInfo")
    if not isinstance(info, dict):
        return None
    raw = info.get("startDate")
    if not isinstance(raw, str) or not raw.strip():
        return None
    val = raw.strip()
    if len(val) >= 10:
        cand = val[:10]
        if timestamp(cand) == cand:
            return cand
    return timestamp(val)


def extract_workday_detail_fields(payload, *, observed_at: datetime | None = None) -> dict:
    """Extract authoritative title, location, country, and posted date from Workday CXS detail JSON."""
    if not isinstance(payload, dict):
        return {}
    info = payload.get("jobPostingInfo")
    if not isinstance(info, dict):
        return {}
    fields: dict[str, str] = {}
    raw_title = info.get("title")
    if isinstance(raw_title, str) and raw_title.strip():
        fields["title"] = raw_title.strip()[:500]
    locations: list[str] = []
    for candidate in (
        info.get("location"),
        as_object(info.get("jobRequisitionLocation")).get("descriptor"),
        *as_list(info.get("additionalLocations")),
    ):
        if isinstance(candidate, str) and candidate.strip():
            locations.append(candidate.strip())
    if locations:
        joined_parts: list[str] = []
        total_len = 0
        for loc in dict.fromkeys(locations):
            sep = 2 if joined_parts else 0
            if joined_parts and total_len + sep + len(loc) > 500:
                break
            joined_parts.append(loc[:500])
            total_len += sep + len(joined_parts[-1])
        fields["location"] = "; ".join(joined_parts)
    req_country = as_object(as_object(info.get("jobRequisitionLocation")).get("country"))
    top_country = as_object(info.get("country"))
    country_code = req_country.get("alpha2Code") or top_country.get("alpha2Code")
    country_desc = req_country.get("descriptor") or top_country.get("descriptor")
    if isinstance(country_code, str) and country_code.strip():
        fields["country"] = country_code.strip()[:64]
    elif isinstance(country_desc, str) and country_desc.strip():
        low_desc = country_desc.strip().lower()
        if low_desc in {"united states", "united states of america", "usa", "us"}:
            fields["country"] = "US"
        else:
            fields["country"] = country_desc.strip()[:64]
    start_date = extract_workday_start_date(payload) or parse_workday_posted_on(
        info.get("postedOn"), observed_at=observed_at
    )
    if start_date:
        fields["start_date"] = start_date
    return fields


def _tagging_location(rec: dict):
    """Location text for work mode tagging, preferring detail text over a placeholder."""
    location = rec["posting"].get("location", "")
    if not is_placeholder_location(location):
        return location
    detail_location = rec.get("detail_location")
    if isinstance(detail_location, str) and not is_placeholder_location(detail_location):
        return detail_location
    extra = rec["posting"].get("site_locations") or rec.get("workday_site_locations")
    if isinstance(extra, (list, tuple)):
        return [item for item in extra if isinstance(item, str) and not is_placeholder_location(item)]
    return location


def _apply_tags_to_record(rec: dict, text: str, *, sha: str, lhash: str, timestamp: str) -> None:
    if rec.get("tag_status") != "reviewed":
        rec["tags"] = tag_posting(
            rec["posting"].get("title", ""), text, _tagging_location(rec)
        )
        rec["tag_status"] = "rules"
        rec["tags_version"] = TAGS_VERSION
    rec["enriched_at"] = timestamp
    rec["enriched_listing_hash"] = lhash
    rec["description_sha256"] = sha


def _needs_detail_closure(rec: dict, board: dict, now_dt: datetime) -> bool:
    last_success = board.get("last_success_at")
    detail_checked = rec.get("detail_checked_at")
    return (
        board.get("complete") is False
        and bool(last_success)
        and _parse_ts(rec["last_seen_at"]) < _parse_ts(last_success)
        and (
            not detail_checked or (
                _parse_ts(detail_checked) < _parse_ts(last_success)
                and now_dt - _parse_ts(detail_checked) >= timedelta(hours=DETAIL_CLOSURE_RECHECK_HOURS)
            )
        )
    )


def _is_sibling_source(rec: dict) -> bool:
    source = rec.get("description_source")
    return isinstance(source, str) and source.startswith("sibling:")


def _rec_freshness_ts(rec: dict) -> float:
    published = rec.get("posting", {}).get("ats_published_at")
    if isinstance(published, str) and published.strip():
        raw = published.strip()
        try:
            if len(raw) == 10:
                return datetime.fromisoformat(raw).replace(tzinfo=timezone.utc).timestamp()
            dt = _parse_ts(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.timestamp()
        except ValueError:
            pass
    return _parse_ts(rec["first_seen_at"]).timestamp()


def _round_robin_by_title(items_by_tenant: dict[str, dict[str, list[tuple]]]) -> list[tuple]:
    """Interleave items within each tenant round-robin across distinct normalized titles."""
    scheduled: list[tuple] = []
    for by_title in items_by_tenant.values():
        queues: list[tuple[tuple, list[tuple]]] = []
        for norm_title, items in by_title.items():
            items.sort(key=lambda entry: (entry[0], -entry[1], entry[2]))
            first = items[0]
            queues.append(((first[0], -first[1], norm_title), items))
        queues.sort(key=lambda item: item[0])
        max_len = max((len(q) for _, q in queues), default=0)
        for round_idx in range(max_len):
            for _, queue in queues:
                if round_idx < len(queue):
                    attempts, ts_val, pid, board, posting, lhash, sibling_count = queue[round_idx]
                    scheduled.append((attempts, round_idx, -ts_val, pid, board, posting, lhash, sibling_count))
    scheduled.sort(key=lambda entry: entry[:4])
    return scheduled


def _split_grouped_missing(
    groups: dict[tuple[str, str], list[tuple]],
) -> tuple[dict[str, dict[str, list[tuple]]], dict[str, dict[str, list[tuple]]]]:
    target: dict[str, dict[str, list[tuple]]] = defaultdict(lambda: defaultdict(list))
    other: dict[str, dict[str, list[tuple]]] = defaultdict(lambda: defaultdict(list))
    for (board_key, group_title), members in groups.items():
        members.sort(key=lambda entry: (entry[0], -entry[1], entry[2]))
        attempts, _, pid, board, posting, lhash = members[0]
        newest_ts = max(entry[1] for entry in members)
        is_target = any(entry[4].get("role_family") != "Other" for entry in members)
        sibling_count = len(members) - 1
        bucket = target if is_target else other
        bucket[board_key][group_title].append((attempts, newest_ts, pid, board, posting, lhash, sibling_count))
    return target, other


def build_workday_backlog(state: dict, cache: dict, *, registry_path=None) -> list[dict]:
    """Build priority-ordered, near-duplicate-grouped Workday detail backlog.

    Order:
    1. Provisional sitemap-discovered postings awaiting real title/location/date/description
       (missing target-family, missing Other, then sibling-filled provisional target/Other).
    2. Missing target-family groups (role_family != "Other"), newest first, one per (board, normalized_title).
    3. Missing "Other" groups, newest first, one per (board, normalized_title).
    4. Low-priority own-text upgrades for sibling-filled target-family postings, round-robin across titles.
    5. Low-priority own-text upgrades for sibling-filled "Other" postings, round-robin across titles.
    """
    boards = {board.key: board for board in load_registry(registry_path) if board.ats == "workday"}
    provisional_missing_groups: dict[tuple[str, str], list[tuple]] = defaultdict(list)
    provisional_upgrade_target: dict[str, dict[str, list[tuple]]] = defaultdict(lambda: defaultdict(list))
    provisional_upgrade_other: dict[str, dict[str, list[tuple]]] = defaultdict(lambda: defaultdict(list))
    missing_groups: dict[tuple[str, str], list[tuple]] = defaultdict(list)
    upgrade_target: dict[str, dict[str, list[tuple]]] = defaultdict(lambda: defaultdict(list))
    upgrade_other: dict[str, dict[str, list[tuple]]] = defaultdict(lambda: defaultdict(list))

    for pid, rec in state["postings"].items():
        board = boards.get(rec["board"])
        if board is None or rec.get("closed_at") or rec["posting"]["ats"] != "workday":
            continue
        attempts = rec.get("detail_attempts", 0)
        if attempts >= MAX_WORKDAY_DETAIL_ATTEMPTS:
            continue
        posting = rec["posting"]
        lhash = rec.get("listing_hash") or listing_hash(posting)
        needs_desc = pid not in cache or rec.get("enriched_listing_hash") != lhash
        is_provisional = rec.get("title_source") == "sitemap"
        has_own_detail = not needs_desc and rec.get("description_source") in {"cxs", "jsonld"}
        norm_title = normalize_workday_title(posting.get("title", ""))
        group_title = norm_title if norm_title else f"__id__:{pid}"
        ts_val = _rec_freshness_ts(rec)
        if is_provisional and needs_desc:
            provisional_missing_groups[(board.key, group_title)].append((attempts, ts_val, pid, board, posting, lhash))
        elif is_provisional and not has_own_detail:
            bucket = provisional_upgrade_other if posting.get("role_family") == "Other" else provisional_upgrade_target
            bucket[board.key][group_title].append((attempts, ts_val, pid, board, posting, lhash, 0))
        elif needs_desc:
            missing_groups[(board.key, group_title)].append((attempts, ts_val, pid, board, posting, lhash))
        elif _is_sibling_source(rec):
            bucket = upgrade_other if posting.get("role_family") == "Other" else upgrade_target
            bucket[board.key][group_title].append((attempts, ts_val, pid, board, posting, lhash, 0))

    prov_missing_target, prov_missing_other = _split_grouped_missing(provisional_missing_groups)
    missing_target, missing_other = _split_grouped_missing(missing_groups)

    # Student-facing families come first, whether a posting is new from a
    # sitemap or still waiting for text; "Other" never delays them.
    ordered_tiers = (
        (True, _round_robin_by_title(prov_missing_target)),
        (False, _round_robin_by_title(missing_target)),
        (True, _round_robin_by_title(provisional_upgrade_target)),
        (True, _round_robin_by_title(prov_missing_other)),
        (False, _round_robin_by_title(missing_other)),
        (True, _round_robin_by_title(provisional_upgrade_other)),
        (False, _round_robin_by_title(upgrade_target)),
        (False, _round_robin_by_title(upgrade_other)),
    )

    backlog: list[dict] = []
    counts: dict[int, int] = defaultdict(int)
    total_bytes = 2  # JSON array brackets "[]"
    for is_provisional_tier, tier in ordered_tiers:
        for _, _, _, pid, board, posting, lhash, sibling_count in tier:
            if len(backlog) >= MAX_BACKLOG_ENTRIES:
                return backlog
            shard = shard_index(board, WORKDAY_SHARDS)
            if counts[shard] >= MAX_BACKLOG_ENTRIES_PER_SHARD:
                continue
            if len(pid) > 1024:
                continue
            _, url, _ = detail_request_for_posting(board, posting)
            entry: dict = {"id": pid, "url": url, "listing_hash": lhash}
            if sibling_count > 0:
                entry["sibling_count"] = sibling_count
            if is_provisional_tier:
                entry["provisional"] = True
            encoded_len = len(json.dumps(entry, ensure_ascii=False, separators=(",", ":")).encode())
            if encoded_len > MAX_BACKLOG_ENTRY_BYTES:
                continue
            extra = encoded_len + (1 if backlog else 0)
            if total_bytes + extra > MAX_BACKLOG_BYTES:
                return backlog
            backlog.append(entry)
            counts[shard] += 1
            total_bytes += extra
    return backlog


def _apply_provisional_detail_fields(rec: dict, detail_fields: dict) -> str | None:
    """Replace provisional sitemap fields on rec['posting'] with authoritative detail metadata."""
    posting = rec["posting"]
    changed = False
    raw_title = detail_fields.get("title")
    if isinstance(raw_title, str) and raw_title.strip():
        real_title = raw_title.strip()
        posting["title"] = real_title
        terms = term_values(real_title)
        posting["term_guess"] = terms[0] if len(terms) == 1 else None
        posting["role_family"] = role(real_title)
        rec.pop("title_source", None)
        changed = True
    raw_loc = detail_fields.get("location")
    raw_country = detail_fields.get("country")
    country = raw_country.strip() if isinstance(raw_country, str) else ""
    if isinstance(raw_loc, str) and raw_loc.strip():
        real_loc = raw_loc.strip()
        posting["location"] = real_loc
        posting["us_flag"] = geography([real_loc], country)
        changed = True
    elif country:
        loc_list = [posting["location"]] if posting.get("location") else []
        posting["us_flag"] = geography(loc_list, country)
        changed = True
    if changed:
        rec["listing_hash"] = listing_hash(posting)
    raw_start = detail_fields.get("start_date")
    return raw_start if isinstance(raw_start, str) and raw_start.strip() else None


def _cache_detail(
    rec: dict,
    cache: dict,
    pid: str,
    text: str,
    start_date: str | None,
    fetched_at: str,
    *,
    description_source: str | None = None,
    detail_fields: dict | None = None,
) -> None:
    if detail_fields:
        if rec.get("title_source") == "sitemap":
            detail_start = _apply_provisional_detail_fields(rec, detail_fields)
            if detail_start and not start_date:
                start_date = detail_start
        elif rec["posting"]["ats"] == "workday":
            raw_loc = detail_fields.get("location")
            raw_country = detail_fields.get("country")
            country = raw_country.strip() if isinstance(raw_country, str) else ""
            if isinstance(raw_loc, str) and not is_placeholder_location(raw_loc):
                real_loc = raw_loc.strip()
                rec["detail_location"] = real_loc
                if country:
                    rec["detail_country"] = country
                if is_placeholder_location(rec["posting"].get("location", "")):
                    rec["posting"]["location"] = real_loc
                    rec["posting"]["us_flag"] = geography([real_loc], country)
                    rec["listing_hash"] = listing_hash(rec["posting"])
    if start_date:
        rec["posting"]["ats_published_at"] = start_date
        rec["detail_published_at"] = start_date
        rec["listing_hash"] = listing_hash(rec["posting"])
    sha = sha256_text(text)
    if pid not in cache or cache[pid].get("sha256") != sha:
        cache[pid] = {"id": pid, "sha256": sha, "fetched_at": fetched_at, "text": text}
    lhash = rec.get("listing_hash") or listing_hash(rec["posting"])
    _apply_tags_to_record(rec, text, sha=sha, lhash=lhash, timestamp=fetched_at)
    if description_source is not None:
        rec["description_source"] = description_source
    elif rec["posting"]["ats"] == "workday":
        rec["description_source"] = "cxs"
    if rec["posting"]["ats"] != "workday":
        rec["detail_checked_at"] = fetched_at


def _ingest_workday_details(postings, boards, cache, details) -> int:
    fetched = 0
    for pid, detail in details.items():
        rec = postings.get(pid)
        if rec is None or rec.get("closed_at") or rec["posting"]["ats"] != "workday":
            continue
        observed_at = detail["observed_at"]
        lhash = rec.get("listing_hash") or listing_hash(rec["posting"])
        if (
            detail["listing_hash"] != lhash
            or observed_at != boards.get(rec["board"], {}).get("last_success_at")
        ):
            continue
        if detail["outcome"] == "ok":
            source = detail.get("source") if isinstance(detail.get("source"), str) else "cxs"
            detail_fields = {
                k: detail[k]
                for k in ("title", "location", "country", "start_date")
                if k in detail and detail[k] is not None
            } or None
            _cache_detail(
                rec,
                cache,
                pid,
                detail["text"],
                None,
                observed_at,
                description_source=source,
                detail_fields=detail_fields,
            )
            rec.pop("detail_attempts", None)
            rec.pop("last_detail_attempt_at", None)
            fetched += 1
        elif detail["outcome"] == "failed":
            last_attempt = rec.get("last_detail_attempt_at")
            if not last_attempt or _parse_ts(observed_at) > _parse_ts(last_attempt):
                rec["detail_attempts"] = min(MAX_WORKDAY_DETAIL_ATTEMPTS, rec.get("detail_attempts", 0) + 1)
                rec["last_detail_attempt_at"] = observed_at
    return fetched


def _fill_workday_siblings(postings: dict, cache: dict, *, observed_at: str) -> int:
    """Share authoritative cached Workday descriptions with same-board, same-normalized-title siblings."""
    authoritative: dict[tuple[str, str], tuple[float, str, str, str]] = {}
    for pid, rec in postings.items():
        if rec.get("closed_at") or rec["posting"]["ats"] != "workday":
            continue
        if _is_sibling_source(rec):
            continue
        cached = cache.get(pid)
        if not cached or not cached.get("text"):
            continue
        lhash = rec.get("listing_hash") or listing_hash(rec["posting"])
        if rec.get("enriched_listing_hash") != lhash:
            continue
        norm_title = normalize_workday_title(rec["posting"].get("title", ""))
        if not norm_title:
            continue
        key = (rec["board"], norm_title)
        ts_val = _rec_freshness_ts(rec)
        existing = authoritative.get(key)
        if existing is None or (ts_val, pid) > (existing[0], existing[1]):
            authoritative[key] = (ts_val, pid, cached["text"], cached["sha256"])

    if not authoritative:
        return 0

    filled = 0
    for pid, rec in sorted(postings.items()):
        if rec.get("closed_at") or rec["posting"]["ats"] != "workday":
            continue
        lhash = rec.get("listing_hash") or listing_hash(rec["posting"])
        needs_desc = pid not in cache or rec.get("enriched_listing_hash") != lhash
        if not needs_desc:
            continue
        norm_title = normalize_workday_title(rec["posting"].get("title", ""))
        if not norm_title:
            continue
        source_entry = authoritative.get((rec["board"], norm_title))
        if source_entry is None:
            continue
        _, rep_pid, rep_text, rep_sha = source_entry
        if rep_pid == pid or not rep_pid.startswith(rec["board"] + ":"):
            continue
        cache[pid] = {"id": pid, "sha256": rep_sha, "fetched_at": observed_at, "text": rep_text}
        _apply_tags_to_record(rec, rep_text, sha=rep_sha, lhash=lhash, timestamp=observed_at)
        rec["description_source"] = f"sibling:{rep_pid}"
        rec.pop("detail_attempts", None)
        rec.pop("last_detail_attempt_at", None)
        filled += 1
    return filled


async def enrich_state(
    state: dict,
    cache: dict[str, dict],
    *,
    observed_at: str | None = None,
    budget_per_host: int = DETAIL_BUDGET_PER_HOST,
    max_requests: int | None = None,
    registry_path: str | Path | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    skip_workday: bool = False,
    workday_boards: set[str] | None = None,
    workday_details: dict[str, dict] | None = None,
) -> tuple[dict, dict[str, dict], dict]:
    """Fetch needed descriptions within host budgets, run rule tags, and check incomplete-board closures."""
    now_ts = observed_at or _now_utc()
    out_state = deepcopy(state)
    out_cache = deepcopy(cache)

    boards_by_key: dict[str, Board] = {}
    try:
        for board in load_registry(registry_path):
            boards_by_key[board.key] = board
    except OSError:
        pass

    boards_state = out_state.get("boards", {})
    all_postings = out_state.get("postings", {})
    postings_state = all_postings
    if skip_workday:
        workday_boards = set()
    if workday_boards is not None:
        postings_state = {
            pid: rec for pid, rec in all_postings.items()
            if rec["posting"]["ats"] != "workday" or rec["board"] in workday_boards
        }
    fetched_from_workday = _ingest_workday_details(postings_state, boards_state, out_cache, workday_details or {})
    closed_stale = close_stale_postings(
        {"boards": boards_state, "postings": postings_state}, observed_at=now_ts
    )
    sibling_filled = _fill_workday_siblings(postings_state, out_cache, observed_at=now_ts)
    now_dt = _parse_ts(now_ts)
    tagged_from_cache = 0
    retagged = 0
    stale_tags: list[tuple[str, str]] = []
    batch_work: dict[str, list[tuple[str, str, bool]]] = defaultdict(list)
    detail_work: list[tuple[str, str, bool, bool]] = []

    for pid, rec in postings_state.items():
        if rec.get("closed_at"):
            continue
        posting = rec["posting"]
        lhash = rec.get("listing_hash") or listing_hash(posting)
        rec["listing_hash"] = lhash

        board_key = rec["board"]
        is_unseen_incomplete = posting["ats"] != "workday" and _needs_detail_closure(
            rec, boards_state.get(board_key, {}), now_dt,
        )

        listing_changed = rec.get("enriched_listing_hash") != lhash
        cached = out_cache.get(pid)
        needs_desc = cached is None or listing_changed

        # Tag directly from existing cache if unchanged and still pending.
        if not needs_desc and rec.get("tag_status", "pending") == "pending":
            _apply_tags_to_record(
                rec, cached["text"], sha=cached["sha256"], lhash=lhash, timestamp=now_ts
            )
            tagged_from_cache += 1
        elif (
            not needs_desc
            and rec.get("tag_status") == "rules"
            and rec.get("tags_version") != TAGS_VERSION
        ):
            stale_tags.append((rec["first_seen_at"], pid))

        needs_provisional = (
            posting["ats"] == "workday"
            and rec.get("title_source") == "sitemap"
            and rec.get("description_source") not in {"cxs", "jsonld"}
        )
        if not needs_desc and not is_unseen_incomplete and not needs_provisional:
            continue

        ats = posting["ats"]
        if ats == "workday" and workday_details is not None:
            continue
        if ats in BATCH_ATS and needs_desc:
            batch_work[board_key].append((rec["first_seen_at"], pid, is_unseen_incomplete))
        elif ats not in BATCH_ATS:
            prio_ts = rec["first_seen_at"] if (needs_desc or needs_provisional) else (rec.get("detail_checked_at") or rec["last_seen_at"])
            prio_rank = 0 if needs_provisional else 1
            detail_work.append(((prio_rank, prio_ts), pid, needs_desc or needs_provisional, is_unseen_incomplete))

    # Re-tag stored descriptions that older rules tagged, newest postings first.
    stale_tags.sort(reverse=True)
    for _, pid in stale_tags[:RETAG_BUDGET]:
        rec = postings_state[pid]
        cached = out_cache[pid]
        _apply_tags_to_record(
            rec, cached["text"], sha=cached["sha256"], lhash=rec["listing_hash"], timestamp=now_ts
        )
        retagged += 1

    # Build ordered request plan respecting DETAIL_BUDGET_PER_HOST and optional max_requests.
    host_used: dict[str, int] = defaultdict(int)
    total_planned = 0
    selected_batches: list[tuple[Board, str, list[str]]] = []
    selected_details: list[tuple[str, Board, dict, bool, bool]] = []
    backlog_remaining = 0

    # Schedule batch board requests oldest-first.
    batch_order = sorted(
        batch_work.items(),
        key=lambda item: (min(entry[0] for entry in item[1]), item[0]),
    )
    for board_key, items in batch_order:
        sample_posting = postings_state[items[0][1]]["posting"]
        board = _board_from_key(board_key, sample_posting["ats"], sample_posting["url"], boards_by_key)
        _, url, _ = batch_description_request(board)
        host = host_cluster_key(urlsplit(url).hostname)
        if host_used[host] >= budget_per_host or (max_requests is not None and total_planned >= max_requests):
            backlog_remaining += len(items)
            continue
        host_used[host] += 1
        total_planned += 1
        selected_batches.append((board, board_key, [pid for _, pid, _ in items]))

    # Schedule per-posting detail requests oldest-first.
    detail_work.sort(key=lambda item: (item[0], item[1]))
    for _, pid, needs_desc, needs_closure in detail_work:
        rec = postings_state[pid]
        posting = rec["posting"]
        board = _board_from_key(rec["board"], posting["ats"], posting["url"], boards_by_key)
        _, url, _ = detail_request_for_posting(board, posting)
        host = host_cluster_key(urlsplit(url).hostname)
        if host_used[host] >= budget_per_host or (max_requests is not None and total_planned >= max_requests):
            backlog_remaining += 1
            continue
        host_used[host] += 1
        total_planned += 1
        selected_details.append((pid, board, posting, needs_desc, needs_closure))

    stats = {
        "requests": 0,
        "requests_by_host": defaultdict(int),
        "fetched": fetched_from_workday,
        "sibling_filled": sibling_filled,
        "tagged_from_cache": tagged_from_cache,
        "retagged": retagged,
        "tagged": fetched_from_workday + sibling_filled,
        "closed_by_detail": 0,
        "closed_stale": len(closed_stale),
        "errors": 0,
        "backlog_remaining": backlog_remaining,
    }

    if selected_batches or selected_details:
        if transport is None:
            transport = CookieFreeTransport(
                trust_env=False,
                limits=httpx.Limits(max_connections=64, max_keepalive_connections=32),
            )
        async with httpx.AsyncClient(
            transport=transport,
            headers={"User-Agent": "InternHarness/0.1", "Accept": "application/json, text/plain;q=0.9", "Accept-Encoding": "gzip"},
            timeout=httpx.Timeout(18, connect=8),
            trust_env=False,
        ) as client:
            network = Network(client)

            async def run_batch(board: Board, board_key: str, pids: list[str]):
                method, url, body = batch_description_request(board)
                host = urlsplit(url).hostname or ""
                statuses: list[int] = []
                try:
                    payload = await network.request(method, url, body, statuses=statuses)
                except PollError as error:
                    return ("batch", board_key, pids, host, len(statuses), None, str(error))
                return ("batch", board_key, pids, host, len(statuses), parse_batch_descriptions(board, payload), None)

            async def run_detail(pid: str, board: Board, posting: dict, needs_desc: bool, needs_closure: bool):
                method, url, body = detail_request_for_posting(board, posting)
                host = urlsplit(url).hostname or ""
                statuses: list[int] = []
                try:
                    response = await network.request_response(method, url, body, statuses=statuses)
                except PollError as error:
                    return ("detail", pid, host, len(statuses), "error", str(error), None, None, needs_closure)
                status = response.status_code
                if status in (404, 410):
                    return ("detail", pid, host, len(statuses), "gone", "", None, None, needs_closure)
                if status != 200:
                    return ("detail", pid, host, len(statuses), "error", f"HTTP {status}", None, None, needs_closure)
                try:
                    payload = response.json()
                except ValueError:
                    return ("detail", pid, host, len(statuses), "error", "invalid JSON", None, None, needs_closure)
                outcome, text_or_err = parse_detail_response(board.ats, status, payload)
                start_date = (
                    extract_workday_start_date(payload)
                    if board.ats == "workday" and outcome == "ok"
                    else None
                )
                detail_fields = (
                    extract_workday_detail_fields(payload, observed_at=now_dt)
                    if board.ats == "workday" and outcome == "ok"
                    else None
                )
                return ("detail", pid, host, len(statuses), outcome, text_or_err, start_date, detail_fields, needs_closure)

            tasks = [
                *(run_batch(board, board_key, pids) for board, board_key, pids in selected_batches),
                *(run_detail(pid, board, posting, nd, nc) for pid, board, posting, nd, nc in selected_details),
            ]
            outcomes = await asyncio.gather(*tasks)

        for result in outcomes:
            if result[0] == "batch":
                _, board_key, pids, host, req_count, descriptions, err = result
                stats["requests"] += req_count
                stats["requests_by_host"][host] += req_count
                if err is not None:
                    stats["errors"] += 1
                    continue
                for pid in pids:
                    if pid not in descriptions:
                        continue
                    text = descriptions[pid]
                    sha = sha256_text(text)
                    existing = out_cache.get(pid)
                    if existing is None or existing.get("sha256") != sha:
                        out_cache[pid] = {"id": pid, "sha256": sha, "fetched_at": now_ts, "text": text}
                    rec = postings_state[pid]
                    lhash = rec.get("listing_hash") or listing_hash(rec["posting"])
                    _apply_tags_to_record(rec, text, sha=sha, lhash=lhash, timestamp=now_ts)
                    rec["detail_checked_at"] = now_ts
                    stats["fetched"] += 1
                    stats["tagged"] += 1
            else:
                _, pid, host, req_count, outcome, payload_text, start_date, detail_fields, needs_closure = result
                stats["requests"] += req_count
                stats["requests_by_host"][host] += req_count
                rec = postings_state[pid]
                if outcome == "gone":
                    if needs_closure:
                        if close_posting(out_state, pid, closed_at=now_ts):
                            stats["closed_by_detail"] += 1
                    else:
                        stats["errors"] += 1
                elif outcome == "ok":
                    _cache_detail(
                        rec,
                        out_cache,
                        pid,
                        payload_text,
                        start_date,
                        now_ts,
                        detail_fields=detail_fields,
                    )
                    stats["fetched"] += 1
                    stats["tagged"] += 1
                else:
                    stats["errors"] += 1

    if selected_details and stats["fetched"] > fetched_from_workday:
        extra_siblings = _fill_workday_siblings(postings_state, out_cache, observed_at=now_ts)
        stats["sibling_filled"] += extra_siblings
        stats["tagged"] += extra_siblings

    # Prune cached descriptions for removed postings or postings closed longer than CACHE_RETENTION_DAYS.
    retention_cutoff = timedelta(days=CACHE_RETENTION_DAYS)
    for pid in list(out_cache):
        if pid in all_postings and pid not in postings_state:
            continue
        rec = postings_state.get(pid)
        if rec is None:
            if workday_boards is not None and pid.startswith("workday:"):
                board_key = ":".join(pid.split(":", 2)[:2])
                if board_key not in workday_boards:
                    continue
            del out_cache[pid]
        elif rec.get("closed_at") and now_dt - _parse_ts(rec["closed_at"]) > retention_cutoff:
            del out_cache[pid]

    # Optional external tagger hook (no-op unless KNOCKOUT_URL is set).
    active_rows = [rec for rec in postings_state.values() if not rec.get("closed_at")]
    model_tagger(active_rows)

    stats["requests_by_host"] = dict(sorted(stats["requests_by_host"].items()))
    return out_state, out_cache, stats
