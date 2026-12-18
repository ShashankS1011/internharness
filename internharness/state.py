"""Persistent board and posting lifecycle state."""
import hashlib
import json
from copy import deepcopy
from datetime import datetime, timedelta
from pathlib import Path

from .classifiers import geography, is_placeholder_location

STALE_DAYS = 21

_LISTING_HASH_FIELDS = (
    "title",
    "location",
    "url",
    "ats_published_at",
    "ats_updated_at",
    "term_guess",
    "role_family",
    "us_flag",
)


def empty_state():
    return {"boards": {}, "postings": {}}


def listing_hash(posting: dict) -> str:
    """Stable hash of listing metadata to detect when a posting changed."""
    payload = {field: posting.get(field) for field in _LISTING_HASH_FIELDS}
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def load_state(path):
    path = Path(path)
    if not path.exists():
        return empty_state()
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("boards"), dict) or not isinstance(data.get("postings"), dict):
        raise ValueError("invalid state: expected boards and postings objects")
    return data


def _parse_ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _last_confirmed_open(rec: dict) -> datetime:
    """Most recent timestamp confirming an active posting is open (poll or detail check)."""
    last_seen = _parse_ts(rec["last_seen_at"])
    if rec["board"].startswith("workday:"):
        return last_seen
    detail_checked = rec.get("detail_checked_at")
    if detail_checked:
        checked_dt = _parse_ts(detail_checked)
        if checked_dt > last_seen:
            return checked_dt
    return last_seen


def extract_open_boards(state: dict) -> set[str]:
    """Return board keys that currently have at least one open posting in state."""
    return {
        rec["board"]
        for rec in state.get("postings", {}).values()
        if isinstance(rec, dict) and not rec.get("closed_at") and isinstance(rec.get("board"), str)
    }


def extract_active_posting_ids(state: dict) -> set[str]:
    """Return active (non-closed) posting IDs currently persisted in state."""
    return {
        pid
        for pid, rec in state.get("postings", {}).items()
        if isinstance(rec, dict) and not rec.get("closed_at")
    }


def extract_deep_cursors(state: dict) -> dict[str, dict[str, int]]:
    """Return {board_key: {search: offset}} for incomplete Workday boards."""
    cursors: dict[str, dict[str, int]] = {}
    for board_key, info in state.get("boards", {}).items():
        if not isinstance(info, dict):
            continue
        if info.get("ats") == "workday" and info.get("complete") is False:
            raw = info.get("deep_cursors")
            clean = (
                {str(k): v for k, v in raw.items() if type(v) is int and v >= 0}
                if isinstance(raw, dict)
                else {}
            )
            cursors[board_key] = clean
    return cursors


def apply_poll(
    state, results, *, observed_at, seed_history: dict[str, dict] | None = None,
    advanced_boards: set[str] | None = None,
):
    """Apply one poll batch. Only complete successful board observations advance misses."""
    out = deepcopy(state)
    boards, postings = out.setdefault("boards", {}), out.setdefault("postings", {})
    observed = _parse_ts(observed_at)
    stale_cutoff = timedelta(days=STALE_DAYS)
    seed_map = seed_history or {}
    active_by_board = {}
    for pid, rec in postings.items():
        if not rec.get("closed_at"):
            active_by_board.setdefault(rec.get("board"), {})[pid] = rec
    for result in results:
        board, ats = result["board"], result["ats"]
        prior = boards.setdefault(
            board, {"ats": ats, "last_success_at": None, "last_result_ids": [], "complete": True}
        )
        if not result["ok"]:
            continue
        # A rerun/replay of the same workflow observation must not count as a
        # second successful miss. Each artifact retains its observation time.
        last_success = prior["last_success_at"]
        if last_success and observed <= _parse_ts(last_success):
            continue
        had_prior_success = bool(last_success)
        discovery_path = result.get("discovery_path")
        from_sitemap = discovery_path == "sitemap"
        # A Workday siteMap.xml can list only part of a board (some list 100 URLs),
        # so a sitemap pass adds postings but never proves one closed. Those boards
        # fall back to the stale rule below.
        complete = bool(result.get("complete", True)) and not from_sitemap
        rows = result.get("postings", [])
        ids = {row["id"] for row in rows}
        prior.update(ats=ats, last_success_at=observed_at, last_result_ids=sorted(ids), complete=complete)
        if isinstance(discovery_path, str) and discovery_path in {"sitemap", "list", "failed"}:
            prior["discovery_path"] = discovery_path
        if advanced_boards is not None:
            advanced_boards.add(board)
        if complete:
            prior.pop("deep_cursors", None)
        elif isinstance(result.get("deep_cursors"), dict):
            prior["deep_cursors"] = {
                str(k): v for k, v in result["deep_cursors"].items() if type(v) is int and v >= 0
            }
        active = active_by_board.setdefault(board, {})
        for pid in list(active.keys() - ids):
            rec = active[pid]
            if complete:
                rec["missing_count"] += 1
                if rec["missing_count"] >= 2:
                    rec["closed_at"] = observed_at
                    del active[pid]
            else:
                # Incomplete boards never increment missing_count; unseen postings
                # close after STALE_DAYS without live confirmation.
                if observed - _last_confirmed_open(rec) >= stale_cutoff:
                    rec["closed_at"] = observed_at
                    del active[pid]
        for row in rows:
            pid = row["id"]
            row_copy = row.copy()
            if pid not in postings:
                seed = seed_map.get(pid)
                seed_published = None
                if seed is not None:
                    seed_fs = seed["first_seen_at"]
                    first_seen_at = seed_fs if _parse_ts(seed_fs) <= observed else observed_at
                    first_seen_exact = True
                    if row_copy.get("ats_published_at") is None and seed.get("posted"):
                        row_copy["ats_published_at"] = seed["posted"]
                        seed_published = seed["posted"]
                else:
                    first_seen_at = observed_at
                    first_seen_exact = had_prior_success
                lhash = listing_hash(row_copy)
                rec = {
                    "board": board,
                    "posting": row_copy,
                    "first_seen_at": first_seen_at,
                    "first_seen_exact": first_seen_exact,
                    "last_seen_at": observed_at,
                    "missing_count": 0,
                    "closed_at": None,
                    "listing_hash": lhash,
                    "tags": {},
                    "tag_status": "pending",
                }
                if seed_published is not None:
                    rec["seed_published_at"] = seed_published
                if from_sitemap:
                    rec["title_source"] = "sitemap"
                postings[pid] = rec
                active[pid] = rec
            else:
                rec = postings[pid]
                reopened = bool(rec.get("closed_at"))
                if from_sitemap:
                    if reopened:
                        rec.pop("detail_published_at", None)
                        rec.pop("enriched_listing_hash", None)
                        rec.pop("detail_attempts", None)
                        rec.pop("last_detail_attempt_at", None)
                        rec.pop("description_source", None)
                        existing_posting = rec.get("posting")
                        if not isinstance(existing_posting, dict) or rec.get("title_source") == "sitemap":
                            rec["posting"] = row_copy
                        elif row_copy.get("url"):
                            existing_posting["url"] = row_copy["url"]
                        rec["title_source"] = "sitemap"
                        rec["listing_hash"] = listing_hash(rec["posting"])
                    # Active postings already in state keep their real title, location, dates, and description.
                    rec.update(
                        last_seen_at=observed_at,
                        missing_count=0,
                        closed_at=None,
                    )
                    rec.setdefault("first_seen_exact", False)
                    rec.setdefault("tags", {})
                    rec.setdefault("tag_status", "pending")
                    active[pid] = rec
                    continue
                detail_pub = rec.get("detail_published_at")
                incoming_pub = row_copy.get("ats_published_at")
                if reopened or (detail_pub and incoming_pub and incoming_pub[:10] > detail_pub[:10]):
                    rec.pop("detail_published_at", None)
                    rec.pop("enriched_listing_hash", None)
                elif detail_pub:
                    row_copy["ats_published_at"] = detail_pub
                elif incoming_pub is None and rec.get("seed_published_at"):
                    row_copy["ats_published_at"] = rec["seed_published_at"]
                detail_loc = rec.get("detail_location")
                if reopened:
                    rec.pop("detail_location", None)
                    rec.pop("detail_country", None)
                elif detail_loc and is_placeholder_location(row_copy.get("location", "")):
                    row_copy["location"] = detail_loc
                    row_copy["us_flag"] = geography([detail_loc], rec.get("detail_country", ""))
                rec.pop("title_source", None)
                lhash = listing_hash(row_copy)
                if reopened or lhash != rec.get("listing_hash"):
                    rec.pop("detail_attempts", None)
                    rec.pop("last_detail_attempt_at", None)
                    rec.pop("description_source", None)
                rec.update(
                    posting=row_copy,
                    last_seen_at=observed_at,
                    missing_count=0,
                    closed_at=None,
                    listing_hash=lhash,
                )
                rec.setdefault("first_seen_exact", False)
                rec.setdefault("tags", {})
                rec.setdefault("tag_status", "pending")
                active[pid] = rec
    return out


def close_posting(state, pid: str, *, closed_at: str) -> bool:
    """Close an active posting confirmed gone (e.g., 404/410 or Workday unavailable)."""
    rec = state.get("postings", {}).get(pid)
    if rec is None or rec.get("closed_at"):
        return False
    rec["closed_at"] = closed_at
    rec["detail_checked_at"] = closed_at
    return True


def close_stale_postings(state, *, observed_at: str, active_boards: set[str] | None = None) -> list[str]:
    """Close active postings on incomplete or retired/unpolled boards not confirmed open within STALE_DAYS."""
    observed = _parse_ts(observed_at)
    cutoff = timedelta(days=STALE_DAYS)
    boards = state.get("boards", {})
    closed = []
    for pid, rec in state.get("postings", {}).items():
        if rec.get("closed_at"):
            continue
        board_key = rec.get("board")
        board_info = boards.get(board_key, {})
        if active_boards is not None and board_key not in active_boards:
            rec["closed_at"] = observed_at
            closed.append(pid)
            continue
        if board_info.get("complete") is False:
            if observed - _last_confirmed_open(rec) >= cutoff:
                rec["closed_at"] = observed_at
                closed.append(pid)
        else:
            last_success = board_info.get("last_success_at")
            if (not last_success or observed - _parse_ts(last_success) >= cutoff) and (
                observed - _last_confirmed_open(rec) >= cutoff
            ):
                rec["closed_at"] = observed_at
                closed.append(pid)
    return closed
