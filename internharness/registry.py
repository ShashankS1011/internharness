"""Load verified boards and one ranked Workday site per discovered tenant."""

import csv
import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib.resources import files
from pathlib import Path

ATS = ("greenhouse", "lever", "ashby", "smartrecruiters", "workable", "workday")
WORKDAY_ROTATION_GROUPS = 4
WORKDAY_ROTATION_SLOT_MINUTES = 10
BOARD_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
WORKDAY_TENANT = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*")
WORKDAY_CLUSTER = re.compile(r"wd[0-9]+")
_WORKDAY_SHORT_SUFFIX_RE = re.compile(r"^(?:\d+|[A-Za-z]\d?)$")
CSV_FIELDS = {"company", "ats", "token/tenant+site", "source", "verified_ok"}


def extract_workday_req_key(slug: str, fallback: str) -> str:
    """Extract a stable requisition key from a Workday externalPath slug without collapsing _1 suffixes."""
    if "_" not in slug:
        return fallback
    parts = slug.split("_")
    last = parts[-1]
    if (
        len(parts) >= 3
        and len(last) <= 3
        and _WORKDAY_SHORT_SUFFIX_RE.fullmatch(last)
        and re.search(r"\d", parts[-2])
    ):
        return f"{parts[-2]}_{last}"
    return last

# All 32 tenants tied for the highest observed internship count (20) in the spike.
# That count was bounded by the spike's single Workday results page.
PRIORITY_WORKDAY = frozenset("""
    adobe alliance amat analogdevices avav axos bloomenergy cadence copart
    entegris eversource gaig generalmotors globalfoundries hitachi hntb hpe
    intel interdigital kla menasha nvidia parsons pg philips plexus rb
    rockwellautomation selinc thales valeo wattswater
""".split())


@dataclass(frozen=True)
class Board:
    company: str
    ats: str
    token: str
    wd: str = ""
    site: str = ""
    priority: bool = False

    @property
    def key(self) -> str:
        parts = (part.lower() for part in (self.token, self.wd, self.site) if part)
        return f"{self.ats}:{'/'.join(parts)}"

    @property
    def host(self) -> str:
        return f"{self.token}.{self.wd}.myworkdayjobs.com"

    @property
    def cxs(self) -> str:
        return f"https://{self.host}/wday/cxs/{self.token}/{self.site}"

    def request(
        self,
        offset: int = 0,
        search: str = "intern",
        cursor: str | None = None,
        applied_facets: dict | None = None,
    ):
        token = self.token
        if self.ats == "workday":
            return "POST", f"{self.cxs}/jobs", {
                "appliedFacets": dict(applied_facets) if applied_facets else {},
                "limit": 20,
                "offset": offset,
                "searchText": search,
            }
        if self.ats == "workable":
            body = {"query": ""}
            if cursor is not None:
                body["token"] = cursor
            return "POST", f"https://apply.workable.com/api/v3/accounts/{token}/jobs", body

        lever_host = "api.eu.lever.co" if self.wd == "eu" else "api.lever.co"
        urls = {
            "greenhouse": f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs",
            "lever": f"https://{lever_host}/v0/postings/{token}?mode=json",
            "ashby": f"https://api.ashbyhq.com/posting-api/job-board/{token}",
            "smartrecruiters": (
                f"https://api.smartrecruiters.com/v1/companies/{token}/postings"
                f"?limit=100&offset={offset}"
            ),
        }
        return "GET", urls[self.ats], None


def parse_board(company: str, ats: str, identifier: str) -> Board:
    parts = identifier.split("/")
    if ats == "workday":
        if (len(parts) != 3 or not WORKDAY_TENANT.fullmatch(parts[0])
                or not WORKDAY_CLUSTER.fullmatch(parts[1]) or not BOARD_TOKEN.fullmatch(parts[2])):
            raise ValueError(f"invalid Workday endpoint {identifier!r}")
        token, cluster, site = parts
        return Board(company, ats, token, cluster, site, token.lower() in PRIORITY_WORKDAY)
    if not BOARD_TOKEN.fullmatch(parts[0]) or not (
        len(parts) == 1 or ats == "lever" and len(parts) == 2 and parts[1] == "eu"
    ):
        raise ValueError(f"invalid {ats} endpoint {identifier!r}")
    return Board(company, ats, *parts)


def load_registry(path: str | Path | None = None) -> list[Board]:
    """Use the bundled CSV by default, with support for a custom local registry."""
    source = files("internharness").joinpath("boards.csv") if path is None else Path(path)
    boards: dict[str, Board] = {}
    workday: dict[str, tuple[tuple, Board]] = {}
    with source.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        if not CSV_FIELDS.issubset(rows.fieldnames or ()):
            raise ValueError("invalid board registry columns")
        for row in rows:
            if None in row or any(row[key] is None for key in CSV_FIELDS):
                raise ValueError(f"invalid board registry row {rows.line_num}")
            company, ats = row["company"].strip(), row["ats"].strip().lower()
            verified = row["verified_ok"].strip().lower()
            if not company or ats not in ATS or verified not in {"", "true", "false"}:
                raise ValueError(f"invalid board registry row {rows.line_num}")
            board = parse_board(company, ats, row["token/tenant+site"].strip())
            if ats != "workday":
                if verified == "true":
                    boards.setdefault(board.key, board)
                continue

            # Match the spike's source preference when the tenant has no verified site.
            sources = set(filter(None, row["source"].split("|")))
            public_listing = any(source not in {"boards_full", "harvested", "curated"} for source in sources)
            rank = ({"true": 0, "": 1, "false": 2}[verified],
                    not public_listing, "curated" not in sources, -len(sources), board.key)
            tenant = board.token.lower()
            if tenant not in workday or rank < workday[tenant][0]:
                workday[tenant] = rank, board
    boards.update((board.key, board) for _, board in workday.values())
    return sorted(boards.values(), key=lambda board: (not board.priority, board.key))


def shard_index(board: Board, total: int) -> int:
    """Assign by SHA-256, so moving a Workday tenant to a new site preserves its shard."""
    if total < 1:
        raise ValueError("shard count must be positive")
    identity = board.token.lower() if board.ats == "workday" else board.key
    return int.from_bytes(hashlib.sha256(identity.encode()).digest(), "big") % total


def rotation_group(board: Board, groups: int = WORKDAY_ROTATION_GROUPS) -> int:
    """Assign a stable rotation group independent of shard_index."""
    if groups < 1:
        raise ValueError("rotation group count must be positive")
    identity = board.token.lower() if board.ats == "workday" else board.key
    digest = hashlib.sha256(f"rotation:{identity}".encode()).digest()
    return int.from_bytes(digest, "big") % groups


def rotation_slot(
    observed_at: datetime | None = None,
    *,
    groups: int = WORKDAY_ROTATION_GROUPS,
    slot_minutes: int = WORKDAY_ROTATION_SLOT_MINUTES,
) -> int:
    """Map a UTC timestamp to its zero-based rotation group."""
    if groups < 1:
        raise ValueError("rotation group count must be positive")
    if slot_minutes < 1:
        raise ValueError("slot_minutes must be positive")
    ts = observed_at if observed_at is not None else datetime.now(timezone.utc)
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return (int(ts.timestamp()) // (slot_minutes * 60)) % groups


def select_boards(
    boards: list[Board],
    *,
    providers: list[str] | None = None,
    shard: int = 0,
    total: int = 1,
    rotation: int | None = None,
    rotation_groups: int = WORKDAY_ROTATION_GROUPS,
) -> list[Board]:
    if not 0 <= shard < total:
        raise ValueError("shards are zero-based and require 0 <= --shard < --of")
    if rotation is not None:
        if rotation_groups < 1:
            raise ValueError("rotation group count must be positive")
        if not 0 <= rotation < rotation_groups:
            raise ValueError("rotation must satisfy 0 <= --rotation < --rotation-groups")
    selected = []
    for board in boards:
        if providers is not None and board.ats not in providers:
            continue
        if shard_index(board, total) != shard:
            continue
        if rotation is not None and board.ats == "workday":
            if rotation_group(board, rotation_groups) != rotation:
                continue
        selected.append(board)
    return selected
