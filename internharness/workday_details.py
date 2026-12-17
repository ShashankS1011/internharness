"""Limits and validation for the Workday description handoff."""

import re

from .poll import timestamp
from .tags import MAX_DESCRIPTION_CHARS

WORKDAY_SHARDS = 8
BACKLOG_PER_SHARD = 100
BACKLOG_PER_HOST = 20
MAX_BACKLOG_BYTES = 2_000_000
MAX_BACKLOG_ENTRY_BYTES = 2_400
MAX_DETAILS_PER_SHARD = 40
MAX_SHARD_BYTES = 20_000_000


def valid_listing_hash(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def valid_workday_details(details: object, board: str) -> bool:
    if not isinstance(details, dict) or len(details) > MAX_DETAILS_PER_SHARD or board.count(":") != 1:
        return False
    for pid, detail in details.items():
        if (
            not isinstance(pid, str) or not pid.startswith(board + ":")
            or len(pid) <= len(board) + 1 or len(pid) > 1024
            or re.search(r"[\ud800-\udfff]", pid)
            or not isinstance(detail, dict) or not valid_listing_hash(detail.get("listing_hash"))
        ):
            return False
        if detail.get("outcome") in ("failed", "gone"):
            if set(detail) != {"outcome", "listing_hash"}:
                return False
        elif detail.get("outcome") == "ok":
            if (
                detail.keys() - {"start_date"} != {"outcome", "listing_hash", "text"}
                or not isinstance(detail["text"], str) or len(detail["text"]) > MAX_DESCRIPTION_CHARS
                or re.search(r"[\ud800-\udfff]", detail["text"])
                or not _valid_legacy_start_date(detail.get("start_date"))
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
