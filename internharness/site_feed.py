"""Build and validate the slim US-only, tech-only public site feed."""

from __future__ import annotations

from copy import deepcopy

from .classifiers import (
    SITE_CATEGORIES,
    classify_geography,
    is_placeholder_location,
    site_category,
)
from .feed import META_FIELDS, validate_tags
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
    site_rows: list[dict] = []

    for row in full_feed.get("postings", []):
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
