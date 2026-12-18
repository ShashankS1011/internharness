"""Allowlisted public feed generation and validation."""
from collections import Counter
from copy import deepcopy
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from .registry import ATS
from .workday_details import valid_description_source
from .tags import (
    CITIZENSHIP_VALUES,
    DEGREE_VALUES,
    MAX_EV_CHARS,
    SPONSORSHIP_VALUES,
    TAG_KEYS,
    TAG_SOURCES,
    TAG_STATUSES,
    TERM_RE,
    WORK_MODE_VALUES,
)

RECORD_FIELDS = {
    "id", "company", "title", "location", "url", "ats", "first_seen_at",
    "first_seen_exact", "ats_published_at", "term_guess", "role_family",
    "us_flag", "tags", "tag_status",
}
OPTIONAL_RECORD_FIELDS = {"description_source", "title_source"}
META_FIELDS = {"generated_at", "boards_ok", "boards_total"}
TAG_KEY_SET = frozenset(TAG_KEYS)
TAG_ENTRY_FIELDS = frozenset({"v", "src", "ev"})
EASTERN = ZoneInfo("America/New_York")


def _aware_date(value):
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("timestamps must include a timezone")
    return parsed.astimezone(EASTERN).date()


def validate_tags(tags):
    if not isinstance(tags, dict):
        raise ValueError("tags must be an object")
    unknown = set(tags) - TAG_KEY_SET
    if unknown:
        raise ValueError(f"unknown tag keys: {', '.join(sorted(unknown))}")
    for key, entry in tags.items():
        if not isinstance(entry, dict) or set(entry) != TAG_ENTRY_FIELDS:
            raise ValueError(f"tag {key} must have exactly keys v, src, ev")
        src = entry["src"]
        if not isinstance(src, str) or src not in TAG_SOURCES:
            raise ValueError(f"tag {key} has invalid src: {src!r}")
        ev = entry["ev"]
        if not isinstance(ev, str) or not ev.strip() or len(ev) > MAX_EV_CHARS:
            raise ValueError(f"tag {key} ev must be a non-empty string <= {MAX_EV_CHARS} chars")
        val = entry["v"]
        if key == "citizenship":
            if not isinstance(val, str) or val not in CITIZENSHIP_VALUES:
                raise ValueError(f"invalid citizenship tag value: {val!r}")
        elif key == "sponsorship":
            if not isinstance(val, str) or val not in SPONSORSHIP_VALUES:
                raise ValueError(f"invalid sponsorship tag value: {val!r}")
        elif key == "class_years":
            if (
                not isinstance(val, list)
                or not val
                or any(type(y) is not int or not 2020 <= y <= 2040 for y in val)
                or val != sorted(set(val))
            ):
                raise ValueError(f"invalid class_years tag value: {val!r}")
        elif key == "degree":
            if (
                not isinstance(val, list)
                or not val
                or any(not isinstance(d, str) or d not in DEGREE_VALUES for d in val)
                or len(val) != len(set(val))
            ):
                raise ValueError(f"invalid degree tag value: {val!r}")
        elif key == "term":
            if not isinstance(val, str) or (val != "unknown" and not TERM_RE.fullmatch(val)):
                raise ValueError(f"invalid term tag value: {val!r}")
        elif key == "work_mode":
            if not isinstance(val, str) or val not in WORK_MODE_VALUES:
                raise ValueError(f"invalid work_mode tag value: {val!r}")
    return True


def validate_feed(feed):
    if not isinstance(feed, dict) or set(feed) != {"meta", "postings"}:
        raise ValueError("feed must contain exactly meta and postings")
    if not isinstance(feed["meta"], dict) or set(feed["meta"]) != META_FIELDS:
        raise ValueError("invalid feed meta keys")
    m = feed["meta"]
    if not isinstance(m["generated_at"], str):
        raise ValueError("generated_at must be a timezone-aware ISO timestamp")
    _aware_date(m["generated_at"])
    for key in ("boards_ok", "boards_total"):
        counts = m[key]
        if not isinstance(counts, dict) or set(counts) - set(ATS):
            raise ValueError(f"{key} must map ATS names to counts")
        if any(not isinstance(v, int) or isinstance(v, bool) or v < 0 for v in counts.values()):
            raise ValueError(f"{key} counts must be nonnegative integers")
    if m["boards_ok"].keys() != m["boards_total"].keys():
        raise ValueError("board counters must cover the same ATS names")
    if any(v > m["boards_total"][k] for k, v in m["boards_ok"].items()):
        raise ValueError("boards_ok cannot exceed boards_total")
    if not isinstance(feed["postings"], list):
        raise ValueError("postings must be a list")
    for row in feed["postings"]:
        if not isinstance(row, dict) or not (RECORD_FIELDS <= set(row) <= (RECORD_FIELDS | OPTIONAL_RECORD_FIELDS)):
            raise ValueError("invalid posting keys")
        for key in ("id", "company", "title", "url", "ats", "first_seen_at", "role_family", "us_flag"):
            value = row[key]
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"invalid or empty {key}")
        if row["ats"] not in ATS or not isinstance(row["location"], str):
            raise ValueError("invalid ATS or location")
        if type(row["first_seen_exact"]) is not bool:
            raise ValueError("first_seen_exact must be a boolean")
        validate_tags(row["tags"])
        if not isinstance(row["tag_status"], str) or row["tag_status"] not in TAG_STATUSES:
            raise ValueError(f"invalid tag_status: {row['tag_status']!r}")
        _aware_date(row["first_seen_at"])
        for key in ("ats_published_at", "term_guess"):
            if row[key] is not None and not isinstance(row[key], str):
                raise ValueError(f"{key} must be string or null")
        published = row["ats_published_at"]
        if published is not None:
            if len(published) == 10:
                date.fromisoformat(published)
            else:
                _aware_date(published)
        if "description_source" in row and row["description_source"] is not None:
            board_prefix = ":".join(row["id"].split(":", 2)[:2]) if row["id"].count(":") >= 2 else None
            if not valid_description_source(row["description_source"], board=board_prefix):
                raise ValueError(f"invalid description_source: {row['description_source']!r}")
        if "title_source" in row and row["title_source"] is not None:
            if row["title_source"] != "sitemap":
                raise ValueError(f"invalid title_source: {row['title_source']!r}")
    return True


# A board counts as checked when it answered within this window. Workday boards are polled on
# their own schedule, so a single run's results would leave them out of the count.
BOARD_CHECK_WINDOW = timedelta(hours=24)


def _board_counts(state, results, generated_at):
    """Boards per ATS, and how many answered within BOARD_CHECK_WINDOW, across every tracked board."""
    totals, oks = Counter(), Counter()
    boards = state.get("boards") or {}
    if not boards:
        for r in results:
            totals[r["ats"]] += 1
            oks[r["ats"]] += bool(r["ok"])
        return totals, oks
    since = datetime.fromisoformat(generated_at.replace("Z", "+00:00")) - BOARD_CHECK_WINDOW
    for info in boards.values():
        ats = info.get("ats")
        if ats not in ATS:
            continue
        totals[ats] += 1
        seen = info.get("last_success_at")
        oks[ats] += bool(seen and datetime.fromisoformat(seen.replace("Z", "+00:00")) >= since)
    return totals, oks


def build_feeds(state, results, *, generated_at, meta_counts=None):
    if meta_counts is not None:
        boards_ok, boards_total = meta_counts
        meta = {
            "generated_at": generated_at,
            "boards_ok": dict(sorted(boards_ok.items())),
            "boards_total": dict(sorted(boards_total.items())),
        }
    else:
        totals, oks = _board_counts(state, results, generated_at)
        meta = {
            "generated_at": generated_at,
            "boards_ok": dict(sorted(oks.items())),
            "boards_total": dict(sorted(totals.items())),
        }
    live_rows = []
    daily_rows = []
    day = _aware_date(generated_at)
    for pid, rec in state.get("postings", {}).items():
        p = rec["posting"]
        tags = deepcopy(rec.get("tags") or {})
        tag_status = rec.get("tag_status") or "pending"
        row = {
            "id": pid,
            "company": p["company"],
            "title": p["title"],
            "location": p["location"],
            "url": p["url"],
            "ats": p["ats"],
            "first_seen_at": rec["first_seen_at"],
            "first_seen_exact": bool(rec.get("first_seen_exact", False)),
            "ats_published_at": p.get("ats_published_at"),
            "term_guess": p.get("term_guess"),
            "role_family": p["role_family"],
            "us_flag": p["us_flag"],
            "tags": tags,
            "tag_status": tag_status,
        }
        desc_source = rec.get("description_source")
        if isinstance(desc_source, str) and desc_source:
            row["description_source"] = desc_source
        title_source = rec.get("title_source")
        if isinstance(title_source, str) and title_source:
            row["title_source"] = title_source
        if _aware_date(row["first_seen_at"]) == day:
            daily_rows.append(row)
        if not rec.get("closed_at"):
            live_rows.append(row)
    live_rows.sort(key=lambda r: (r["first_seen_at"], r["id"]))
    daily_rows.sort(key=lambda r: (r["first_seen_at"], r["id"]))
    main = {"meta": meta, "postings": live_rows}
    validate_feed(main)
    today = {"meta": meta.copy(), "postings": daily_rows}
    validate_feed(today)
    return main, today
