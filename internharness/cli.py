"""Command-line entry points for polling, merging, and statistics."""

import argparse
import asyncio
import json
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit

from .enrich import DETAIL_BUDGET_PER_HOST, build_workday_backlog, enrich_state, load_cache, save_cache
from .feed import build_feeds
from .history import build_seed_history, load_seed_history
from .poll import poll_boards
from .registry import ATS, load_registry, select_boards
from .site_feed import build_site_feed
from .state import apply_poll, extract_active_posting_ids, extract_deep_cursors, extract_open_boards, load_state
from .workday_details import MAX_DETAILS_PER_SHARD, build_poll_metrics, valid_workday_details

POSTING_FIELDS = {
    "id", "company", "title", "location", "url", "ats", "ats_published_at",
    "ats_updated_at", "term_guess", "role_family", "us_flag",
}


def utc_string(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def now() -> str:
    return utc_string(datetime.now(timezone.utc))


def write_json(path: Path, data: dict | list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(data, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            stream.write("\n")
            stream.close()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def summarize(results: list[dict]) -> list[str]:
    return [
        f"{ats}: {sum(row['ok'] for row in rows)}/{len(rows)} boards OK, "
        f"{sum(len(row['postings']) for row in rows)} postings, "
        f"{sum(row['requests'] for row in rows)} requests"
        for ats in ATS
        if (rows := [row for row in results if row["ats"] == ats])
    ]


def run_poll(args) -> None:
    if (args.shard is None) != (args.of is None):
        raise ValueError("--shard and --of must be supplied together")
    boards = select_boards(
        load_registry(args.registry), providers=args.ats,
        shard=0 if args.shard is None else args.shard, total=1 if args.of is None else args.of,
    )
    if args.board:
        requested = set(args.board)
        boards = [board for board in boards if board.key in requested]
        if missing := requested - {board.key for board in boards}:
            raise ValueError(f"boards outside the selection: {', '.join(sorted(missing))}")
    state_data = load_state(args.state) if getattr(args, "state", None) else None
    deep_cursors = extract_deep_cursors(state_data) if state_data is not None else {}
    open_boards = extract_open_boards(state_data) if state_data is not None else set()
    known_ids = extract_active_posting_ids(state_data) if state_data is not None else None
    started = time.monotonic()
    poll_kwargs = {}
    if deep_cursors:
        poll_kwargs["deep_cursors"] = deep_cursors
    if open_boards:
        poll_kwargs["open_boards"] = open_boards
    results = asyncio.run(poll_boards(boards, **poll_kwargs))
    elapsed = time.monotonic() - started
    write_json(args.out, {"schema_version": 1, "observed_at": now(), "results": results})
    for line in summarize(results):
        print(line)
    board_hosts = {
        board.key: (board.host if board.ats == "workday" else (urlsplit(board.request()[1]).hostname or ""))
        for board in boards
    }
    metrics = build_poll_metrics(
        results,
        board_hosts=board_hosts,
        elapsed_seconds=elapsed,
        shard=args.shard,
        total=args.of,
        known_posting_ids=known_ids,
    )
    print(json.dumps(metrics, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
    if args.board:
        for row in results:
            detail = (
                f"error={row['error']}"
                if not row["ok"]
                else f"postings={len(row['postings'])} complete={row.get('complete', True)}"
            )
            print(f"{row['board']} {'OK' if row['ok'] else 'FAILED'} {detail} statuses={row.get('statuses', [])}")


def read_shard(path: Path, seen: set[str]) -> tuple[str, list[dict]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(data, dict) or data.get("schema_version") != 1
        or not isinstance(data.get("observed_at"), str) or not isinstance(data.get("results"), list)
    ):
        raise ValueError(f"{path}: invalid shard envelope")
    observed_at = datetime.fromisoformat(data["observed_at"])
    if observed_at.utcoffset() is None:
        raise ValueError(f"{path}: observed_at needs an explicit timezone")
    detail_count = 0
    for row in data["results"]:
        if not valid_board_result(row):
            raise ValueError(f"{path}: invalid board result")
        board = row["board"]
        details = row.pop("workday_details", None)
        if row["ats"] == "workday" and row["ok"] and valid_workday_details(details, board):
            detail_count += len(details)
            # The backlog can include postings outside this observation's listing window.
            usable = {pid: detail for pid, detail in details.items() if detail["outcome"] != "gone"}
            if usable:
                row["workday_details"] = usable
        if board in seen:
            raise ValueError(f"{path}: duplicate board {board}")
        seen.add(board)
        posting_ids = set()
        for posting in row["postings"]:
            if not valid_posting(posting, board, row["ats"]):
                raise ValueError(f"{path}: invalid posting on {board}; expected only normalized fields")
            if posting["id"] in posting_ids:
                raise ValueError(f"{path}: duplicate posting {posting['id']}")
            posting_ids.add(posting["id"])
    if detail_count > MAX_DETAILS_PER_SHARD:
        for row in data["results"]:
            row.pop("workday_details", None)
    return utc_string(observed_at), data["results"]


def valid_board_result(row) -> bool:
    return (
        isinstance(row, dict)
        and row.get("ats") in ATS
        and isinstance(row.get("board"), str)
        and row["board"].startswith(f"{row['ats']}:")
        and bool(row["board"].split(":", 1)[1])
        and type(row.get("ok")) is bool
        and ("complete" not in row or type(row["complete"]) is bool)
        and (
            "deep_cursors" not in row
            or (
                isinstance(row["deep_cursors"], dict)
                and all(isinstance(k, str) and type(v) is int and v >= 0 for k, v in row["deep_cursors"].items())
            )
        )
        and (
            "discovery_path" not in row
            or row["discovery_path"] in {"sitemap", "list", "failed"}
        )
        and (
            "sitemap_urls" not in row
            or (type(row["sitemap_urls"]) is int and row["sitemap_urls"] >= 0)
        )
        and (
            "sitemap_candidates" not in row
            or (type(row["sitemap_candidates"]) is int and row["sitemap_candidates"] >= 0)
        )
        and type(row.get("requests")) is int and row["requests"] >= 0
        and isinstance(row.get("postings"), list)
        and (row["ok"] or not row["postings"])
    )


def valid_posting(posting, board: str, ats: str) -> bool:
    text_fields = ("id", "company", "title", "location", "url", "role_family", "us_flag")
    if (
        not isinstance(posting, dict) or set(posting) != POSTING_FIELDS
        or posting["ats"] != ats
        or not all(isinstance(posting[field], str) for field in text_fields)
        or not posting["id"].startswith(board + ":")
        or len(posting["id"]) <= len(board) + 1
        or any(posting[key] is not None and not isinstance(posting[key], str)
               for key in ("ats_published_at", "ats_updated_at", "term_guess"))
    ):
        return False
    url = urlsplit(posting["url"])
    return url.scheme in {"http", "https"} and bool(url.hostname) and url.username is None


def run_merge(args) -> None:
    seen: set[str] = set()
    batches = [read_shard(path, seen) for path in args.shards]
    if not seen:
        raise ValueError("no boards in the supplied shards")
    state = load_state(args.state)
    seed_history = load_seed_history(getattr(args, "seed_history", None))
    advanced_boards = set()
    for observed_at, rows in batches:
        state = apply_poll(
            state, rows, observed_at=observed_at, seed_history=seed_history,
            advanced_boards=advanced_boards,
        )
    results = [row for _, rows in batches for row in rows]
    main_feed, today_feed = build_feeds(state, results, generated_at=now())
    write_json(args.feed_dir / "v1.json", main_feed)
    write_json(args.feed_dir / "new_today.json", today_feed)
    write_json(args.feed_dir / "site_v1.json", build_site_feed(main_feed, state))
    if args.workday_boards is not None:
        workday_boards = sorted(board for board in advanced_boards if board.startswith("workday:"))
        write_json(args.workday_boards, workday_boards)
    if args.workday_details is not None:
        details = {
            pid: dict(detail, observed_at=observed_at)
            for observed_at, rows in batches
            for row in rows
            if row["board"] in advanced_boards
            for pid, detail in row.get("workday_details", {}).items()
        }
        write_json(args.workday_details, details)
    write_json(args.state, state)
    for line in summarize(results):
        print(line)
    print(f"{len(main_feed['postings'])} active postings, {len(today_feed['postings'])} first seen today (ET)")


def run_seed_history(args) -> None:
    seed, stats = build_seed_history(args.history, registry_path=getattr(args, "registry", None))
    write_json(args.out, seed)
    for ats in (*ATS, "other"):
        row = stats["by_ats"][ats]
        print(f"{ats}: {row['mapped']} mapped, {row['unmapped']} unmapped")
    print(
        f"total: {stats['mapped_rows']} mapped, {stats['unmapped_rows']} unmapped "
        f"({stats['unique_ids']} unique posting IDs written from {stats['total_rows']} rows)"
    )


def _meta_counts_for_enrich(state: dict, feed_dir: Path | None) -> tuple[dict, dict]:
    if feed_dir is not None:
        existing = feed_dir / "v1.json"
        if existing.exists():
            try:
                data = json.loads(existing.read_text(encoding="utf-8"))
                meta = data.get("meta", {})
                if isinstance(meta.get("boards_ok"), dict) and isinstance(meta.get("boards_total"), dict):
                    return meta["boards_ok"], meta["boards_total"]
            except (OSError, ValueError):
                pass
    totals, oks = Counter(), Counter()
    for info in state.get("boards", {}).values():
        ats = info.get("ats")
        if ats in ATS:
            totals[ats] += 1
            if info.get("last_success_at"):
                oks[ats] += 1
    return dict(sorted(oks.items())), dict(sorted(totals.items()))


def run_enrich(args) -> None:
    if args.budget_per_host < 0:
        raise ValueError("--budget-per-host must be nonnegative")
    if args.max_requests is not None and args.max_requests < 0:
        raise ValueError("--max-requests must be nonnegative")
    state = load_state(args.state)
    cache = load_cache(args.cache)
    workday_boards = None
    if args.workday_boards is not None:
        boards = json.loads(args.workday_boards.read_text(encoding="utf-8"))
        if not isinstance(boards, list) or not all(
            isinstance(board, str) and board.startswith("workday:") for board in boards
        ):
            raise ValueError("expected a list of Workday board IDs")
        workday_boards = set(boards)
    ts = now()
    workday_details = None
    if args.workday_details is not None:
        workday_details = json.loads(args.workday_details.read_text(encoding="utf-8"))
        if not isinstance(workday_details, dict):
            raise ValueError("expected an object of merged Workday details")
    new_state, new_cache, summary = asyncio.run(
        enrich_state(
            state,
            cache,
            observed_at=ts,
            budget_per_host=args.budget_per_host,
            max_requests=args.max_requests,
            registry_path=args.registry,
            skip_workday=getattr(args, "skip_workday", False),
            workday_boards=workday_boards,
            workday_details=workday_details,
        )
    )
    save_cache(args.cache, new_cache)
    write_json(args.state, new_state)
    if args.workday_backlog is not None:
        backlog = build_workday_backlog(new_state, new_cache, registry_path=args.registry)
        write_json(args.workday_backlog, backlog)
        print(f"Workday detail backlog: queued {len(backlog)} postings")
    if args.feed_dir is not None:
        meta_counts = _meta_counts_for_enrich(new_state, args.feed_dir)
        main_feed, today_feed = build_feeds(
            new_state, [], generated_at=ts, meta_counts=meta_counts
        )
        write_json(args.feed_dir / "v1.json", main_feed)
        write_json(args.feed_dir / "new_today.json", today_feed)
        write_json(args.feed_dir / "site_v1.json", build_site_feed(main_feed, new_state))
    print(
        f"enrich: {summary['requests']} requests, {summary['fetched']} fetched, "
        f"{summary['tagged'] + summary['tagged_from_cache']} tagged "
        f"({summary['tagged_from_cache']} from cache), "
        f"{summary['closed_by_detail']} closed by detail, "
        f"{summary['closed_stale']} closed stale, "
        f"{summary['errors']} errors, {summary['backlog_remaining']} backlog"
    )


def run_stats(args) -> None:
    registry = load_registry(args.registry)
    state = load_state(args.state)
    for ats in ATS:
        registered = sum(board.ats == ats for board in registry)
        succeeded = sum(
            row["ats"] == ats and row["last_success_at"] is not None
            for row in state["boards"].values()
        )
        active = Counter(
            "closed" if row["closed_at"] else "active"
            for row in state["postings"].values() if row["posting"]["ats"] == ats
        )
        print(f"{ats}: {registered} registered, {succeeded} ever polled successfully, "
              f"{active['active']} active, {active['closed']} closed")
    print(f"Workday priority tenants: {sum(board.priority for board in registry)}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m internharness", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    poll = commands.add_parser("poll", help="Poll registered ATS boards")
    poll.add_argument("--ats", nargs="+", choices=ATS)
    poll.add_argument("--registry", type=Path)
    poll.add_argument("--board", action="append", help="Restrict to this board ID. Repeat to select more.")
    poll.add_argument("--shard", type=int, help="Zero-based shard index")
    poll.add_argument("--of", type=int, help="Total number of shards")
    poll.add_argument("--state", type=Path, help="Optional state file for Workday deep-sweep cursors")
    poll.add_argument("--out", type=Path, required=True)
    poll.set_defaults(run=run_poll)

    merge = commands.add_parser("merge", help="Update state and publish feeds for one poll cycle")
    merge.add_argument("shards", metavar="SHARD", type=Path, nargs="+")
    merge.add_argument("--state", type=Path, required=True)
    merge.add_argument("--feed-dir", type=Path, required=True)
    merge.add_argument("--seed-history", type=Path, help="Optional seed_history.json for first_seen backfill")
    merge.add_argument("--workday-boards", type=Path, help="Write the Workday boards advanced by this merge")
    merge.add_argument("--workday-details", type=Path, help="Write validated details from advanced Workday boards")
    merge.set_defaults(run=run_merge)

    seed_hist = commands.add_parser("seed-history", help="Map private history CSV URLs into posting IDs and dates")
    seed_hist.add_argument("--history", type=Path, required=True)
    seed_hist.add_argument("--out", type=Path, required=True)
    seed_hist.add_argument("--registry", type=Path)
    seed_hist.set_defaults(run=run_seed_history)

    enrich = commands.add_parser("enrich", help="Fetch needed descriptions, apply rule tags, and check incomplete closures")
    enrich.add_argument("--state", type=Path, required=True)
    enrich.add_argument("--cache", type=Path, required=True)
    enrich.add_argument("--feed-dir", type=Path, help="Optional feed output directory to rebuild after tagging")
    enrich.add_argument("--registry", type=Path)
    enrich.add_argument("--budget-per-host", type=int, default=DETAIL_BUDGET_PER_HOST)
    enrich.add_argument("--max-requests", type=int)
    enrich.add_argument("--skip-workday", action="store_true", help="Leave Workday postings untouched")
    enrich.add_argument("--workday-boards", type=Path, help="Limit Workday enrichment to board IDs from this file")
    enrich.add_argument("--workday-details", type=Path, help="Use merged Workday details and skip Workday requests")
    enrich.add_argument("--workday-backlog", type=Path, help="Write pending Workday detail requests for Lambda")
    enrich.set_defaults(run=run_enrich)

    stats = commands.add_parser("stats", help="Show registry and persisted posting counts")
    stats.add_argument("--registry", type=Path)
    stats.add_argument("--state", type=Path, default=Path("state.json"))
    stats.set_defaults(run=run_stats)

    args = parser.parse_args(argv)
    try:
        args.run(args)
    except (OSError, ValueError) as error:
        print(f"internharness: {error}", file=sys.stderr)
        return 1
    return 0
