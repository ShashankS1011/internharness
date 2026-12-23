"""Build and validate the slim US-only, tech-only public site feed."""

from __future__ import annotations

import re
from copy import deepcopy

from .classifiers import (
    SITE_CATEGORIES,
    classify_geography,
    is_placeholder_location,
    site_category,
)
from .feed import META_FIELDS, _aware_date, validate_tags
from .places import STATE_CODES_SET
from .tags import TAG_STATUSES

SITE_CATEGORY_SET = frozenset(SITE_CATEGORIES)
SITE_RECORD_FIELDS = frozenset({
    "id",
    "company",
    "title",
    "location",
    "states",
    "category",
    "url",
    "first_seen_at",
    "first_seen_exact",
    "ats_published_at",
    "term_guess",
    "tags",
    "tag_status",
})

# A term is past once the feed date moves beyond its final month. Winter
# 2027 therefore sits after Fall 2026 and before Spring 2027: it stays
# through February 2027, while Spring 2027 stays through May 2027 and
# Fall 2026 is gone from a December 2026 feed.
_TERM_END_MONTH = {
    "winter": 2,
    "spring": 5,
    "summer": 8,
    "fall": 11,
}
_TERM_RE = re.compile(
    r"^\s*(?:(?P<season>winter|spring|summer|fall|autumn)[\s_-]+(?P<year>20\d{2})"
    r"|(?P<year_first>20\d{2})[\s_-]+(?P<season_last>winter|spring|summer|fall|autumn))\s*$",
    re.I,
)


def _parse_term(value) -> tuple[str, int] | None:
    if not isinstance(value, str):
        return None
    match = _TERM_RE.match(value)
    if not match:
        return None
    season = (match.group("season") or match.group("season_last")).lower()
    if season == "autumn":
        season = "fall"
    year = int(match.group("year") or match.group("year_first"))
    return season, year


def _effective_term(row: dict):
    """Return the tagged term when known, otherwise the title based guess."""
    tags = row.get("tags")
    if isinstance(tags, dict):
        term_tag = tags.get("term")
        if isinstance(term_tag, dict):
            value = term_tag.get("v")
            if isinstance(value, str) and value.strip().lower() != "unknown":
                return value
    return row.get("term_guess")


def _is_past_term(row: dict, generated_day) -> bool:
    parsed = _parse_term(_effective_term(row))
    if parsed is None:
        # Missing, unknown, or unrecognised terms stay in the feed.
        return False
    season, year = parsed
    return (generated_day.year, generated_day.month) > (year, _TERM_END_MONTH[season])


def resolve_posting_geography(row: dict, record: dict | None = None):
    """Classify posting geography using any cached Workday detail locations when listing says 'N Locations'."""
    record = record or {}
    posting = record.get("posting") if isinstance(record.get("posting"), dict) else row
    raw_loc = posting.get("location") if isinstance(posting.get("location"), str) else row.get("location", "")
    locations: list[str] = []
    country = ""

    detail_loc = record.get("detail_location")
    detail_country = record.get("detail_country")
    extra_locs = posting.get("site_locations") or record.get("workday_site_locations")

    if is_placeholder_location(raw_loc):
        if isinstance(detail_loc, str) and not is_placeholder_location(detail_loc):
            locations.append(detail_loc.strip())
            if isinstance(detail_country, str) and detail_country.strip():
                country = detail_country.strip()
        elif isinstance(extra_locs, (list, tuple)):
            locations.extend(
                loc.strip() for loc in extra_locs if isinstance(loc, str) and not is_placeholder_location(loc)
            )
    else:
        locations.append(raw_loc.strip())

    if not locations and not country:
        return classify_geography([])
    return classify_geography(locations, country)


def build_site_feed(full_feed: dict, state: dict | None = None) -> dict:
    """Project the full active feed into the slim US-only, tech-only site schema."""
    records = (state or {}).get("postings", {}) if isinstance(state, dict) else {}
    # _aware_date converts generated_at to its Eastern calendar date.
    generated_day = _aware_date(full_feed["meta"]["generated_at"])
    site_rows: list[dict] = []

    for row in full_feed.get("postings", []):
        if _is_past_term(row, generated_day):
            continue
        category = site_category(row.get("title", ""), row.get("role_family", ""))
        if not category:
            continue
        place = resolve_posting_geography(row, records.get(row.get("id")))
        if place.flag not in {"US", "Mixed"} or not place.us_locations:
            continue
        site_rows.append({
            "id": row["id"],
            "company": row["company"],
            "title": row["title"],
            "location": "; ".join(place.us_locations),
            "states": list(place.states),
            "category": category,
            "url": row["url"],
            "first_seen_at": row["first_seen_at"],
            "first_seen_exact": bool(row.get("first_seen_exact", False)),
            "ats_published_at": row.get("ats_published_at"),
            "term_guess": row.get("term_guess"),
            "tags": deepcopy(row.get("tags") or {}),
            "tag_status": row.get("tag_status") or "pending",
        })

    site_feed = {
        "meta": deepcopy(full_feed["meta"]),
        "postings": site_rows,
    }
    validate_site_feed(site_feed)
    return site_feed


def validate_site_feed(feed: dict) -> bool:
    if not isinstance(feed, dict) or set(feed) != {"meta", "postings"}:
        raise ValueError("site feed must contain exactly meta and postings")
    if not isinstance(feed["meta"], dict) or set(feed["meta"]) != META_FIELDS:
        raise ValueError("invalid site feed meta keys")
    if not isinstance(feed["postings"], list):
        raise ValueError("site feed postings must be a list")
    for row in feed["postings"]:
        if not isinstance(row, dict) or set(row) != SITE_RECORD_FIELDS:
            raise ValueError("invalid site posting keys")
        for key in ("id", "company", "title", "location", "url", "first_seen_at"):
            if not isinstance(row[key], str) or not row[key].strip():
                raise ValueError(f"invalid or empty site posting {key}")
        if row["category"] not in SITE_CATEGORY_SET:
            raise ValueError(f"invalid site category: {row['category']!r}")
        states = row["states"]
        if (
            not isinstance(states, list)
            or any(not isinstance(st, str) or st not in STATE_CODES_SET for st in states)
            or states != sorted(set(states))
        ):
            raise ValueError(f"invalid site posting states: {states!r}")
        if type(row["first_seen_exact"]) is not bool:
            raise ValueError("first_seen_exact must be a boolean")
        validate_tags(row["tags"])
        if row["tag_status"] not in TAG_STATUSES:
            raise ValueError(f"invalid tag_status: {row['tag_status']!r}")
    return True
