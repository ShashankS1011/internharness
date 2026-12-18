"""Command-line entry point for the local InternHarness layer."""

import argparse
import asyncio
import json
import os
import shutil
import sys
from pathlib import Path
from uuid import uuid4

from ..tags import DEGREE_ORDER
from .demand import FAMILIES
from .eligibility import CLEARANCE_VALUES
from .errors import error_message
from .local import require_local_platform


class ArgumentParser(argparse.ArgumentParser):
    def error(self, _message):
        super().error("INVALID_INPUT: Check the command and arguments. See --help.")


def _configured_root(explicit: Path | None) -> Path | None:
    if explicit is not None:
        return explicit.expanduser().absolute()
    if value := os.environ.get("IH_HOME"):
        return Path(value).expanduser().absolute()
    cwd = Path.cwd()
    for candidate in (cwd, *cwd.parents):
        if (candidate / ".ih-setup.json").is_file():
            return candidate
    return None


def _executable() -> Path:
    command = Path(sys.argv[0])
    if command.name in {"ih", "ih.exe"} and command.is_file():
        return command.absolute()
    if installed := shutil.which("ih"):
        return Path(installed).absolute()
    raise ValueError("INVALID_INPUT: Install InternHarness and run setup through the ih executable.")


def _parser():
    parser = ArgumentParser(prog="ih", description="InternHarness local agent tools.")
    parser.add_argument(
        "--root", type=Path,
        help="Student folder (IH_HOME, initialized workspace, current directory for setup, "
        "or ~/.internharness for other commands).",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    sync = commands.add_parser("sync", help="Refresh the local public snapshot.")
    sync.add_argument("--offline", action="store_true", help="Inspect the local snapshot without networking.")
    demand = commands.add_parser("demand", help="Print demand counts and evidence from the local snapshot.")
    demand.add_argument("family", choices=("swe", "data", "ai_ml"))
    commands.add_parser("mcp", help="Serve local public and private tools over stdio.")
    setup = commands.add_parser("setup", help="Install the workspace adapter and skills.")
    setup.add_argument("--client", choices=("claude", "codex", "gemini", "antigravity"), required=True)
    setup.add_argument("--show-diff", action="store_true", help="Show the local file diff on a setup collision.")
    intake = commands.add_parser("intake", help="Save a profile and optionally propose exact story claims.")
    intake.add_argument("--family", choices=FAMILIES)
    intake.add_argument("--weekly-hours", type=int)
    intake.add_argument("--citizenship", choices=("us_citizen", "us_permanent_resident", "non_us_citizen", "unknown"))
    intake.add_argument("--needs-sponsorship", choices=("yes", "no", "unknown"))
    intake.add_argument("--class-year", help="Graduation year, or unknown.")
    intake.add_argument("--degree", choices=(*DEGREE_ORDER, "unknown"))
    intake.add_argument("--major", help="Academic major, or unknown.")
    intake.add_argument("--graduation", help="Expected graduation YYYY-MM, or unknown.")
    intake.add_argument("--country", help="Applicant country (e.g. US), or unknown.")
    intake.add_argument("--state", help="Applicant state or region, or unknown.")
    intake.add_argument("--city", help="Applicant city, or unknown.")
    intake.add_argument("--relocate", choices=("us", "state", "none", "unknown"))
    intake.add_argument("--language", action="append", default=None, help="Spoken language (repeat), or unknown.")
    intake.add_argument("--gpa", help="Numeric GPA, or unknown.")
    intake.add_argument("--clearance", choices=(*CLEARANCE_VALUES, "unknown"), help="Active US security clearance.")
    sources = intake.add_mutually_exclusive_group()
    sources.add_argument("--source", help="Pasted excerpt. Use --source-stdin to keep it out of shell history.")
    sources.add_argument("--source-stdin", action="store_true", help="Read a pasted excerpt from stdin.")
    sources.add_argument("--source-locator", help="Reference existing evidence without reading it.")
    intake.add_argument("--title", default="")
    intake.add_argument("--context", default="")
    intake.add_argument("--action", default="")
    intake.add_argument("--result")
    intake.add_argument("--claim", action="append", default=[], help="Exact proposed claim. Repeat as needed.")
    intake.add_argument("--skill", action="append", default=[], help="Canonical skill ID. Repeat as needed.")
    intake.add_argument("--level", choices=("studied", "demonstrated"), default="demonstrated")
    confirm = commands.add_parser("confirm", help="Confirm a proposal you have reviewed.")
    confirm.add_argument("proposal_id")
    match = commands.add_parser("match", help="Rank postings using confirmed skills and selected eligibility gates.")
    match.add_argument("--family", choices=FAMILIES)
    match.add_argument("--days", type=int, default=30)
    match.add_argument("--limit", type=int, default=10)
    match.add_argument("--offline", action="store_true", help="Skip on-demand Workday description fetches.")
    plan = commands.add_parser("plan", help="Save a project and practice plan and show confirmed STAR evidence.")
    plan.add_argument("--gap", help="Choose a canonical skill manually.")
    packet = commands.add_parser("packet", help="Build a local Markdown draft from confirmed claims.")
    packet.add_argument("posting_id")
    packet.add_argument("--claim-id", action="append", help="Include specified confirmed claims only.")
    track = commands.add_parser("track", help="Record an application event locally.")
    track.add_argument("posting_id")
    track.add_argument("event", choices=("saved", "prepared", "applied", "interview", "closed"))
    track.add_argument("--event-id", help="Reuse on retry to avoid recording a second event.")
    track.add_argument("--note")
    review = commands.add_parser("review", help="Summarize tracker and plan progress and flag stale drafts.")
    review.add_argument("--application", help="Set next week's application target.")
    review.add_argument("--practice", help="Set next week's practice target.")
    review.add_argument("--build", help="Set next week's project target.")
    return parser


def _intake(store, args):
    profile = store.read("profile")
    fields = {}
    if args.family:
        fields["target_family"] = args.family
    if args.weekly_hours is not None:
        if not 0 <= args.weekly_hours <= 168:
            raise ValueError("INVALID_INPUT: Weekly hours must be between 0 and 168.")
        fields["weekly_hours"] = args.weekly_hours
    eligibility = {}
    for key in ("citizenship", "needs_sponsorship", "class_year", "degree", "major", "graduation",
                "relocate", "gpa", "clearance"):
        value = getattr(args, key)
        if value is not None:
            if value == "unknown":
                value = None
            elif key == "class_year":
                try:
                    value = int(value)
                except ValueError:
                    raise ValueError("INVALID_INPUT: Enter a four-digit graduation year.") from None
                if not 1900 <= value <= 2200:
                    raise ValueError("INVALID_INPUT: Enter a four-digit graduation year.")
            elif key == "needs_sponsorship":
                value = value == "yes"
            elif key == "gpa":
                try:
                    value = float(value)
                except ValueError:
                    raise ValueError("INVALID_INPUT: Enter a numeric GPA.") from None
            eligibility[key] = value
    loc_updates = {}
    for loc_key in ("country", "state", "city"):
        val = getattr(args, loc_key)
        if val is not None:
            loc_updates[loc_key] = None if val == "unknown" else val
    if loc_updates:
        eligibility["location"] = loc_updates
    if args.language is not None:
        if args.language == ["unknown"]:
            eligibility["languages"] = None
        else:
            eligibility["languages"] = [lang.strip() for lang in args.language if lang.strip() and lang != "unknown"]
    if eligibility:
        fields["eligibility"] = eligibility
    if any(not claim.strip() for claim in args.claim):
        raise ValueError("INVALID_INPUT: Each claim must contain text.")
    family = args.family or profile.get("target_family")
    if family is not None and (not isinstance(family, str) or family not in FAMILIES):
        raise ValueError("INVALID_INPUT: Choose a target family with ih intake --family.")
    locator = args.source_locator
    source = sys.stdin.read(1_000_001) if args.source_stdin else args.source
    if locator:
        fields["source_locators"] = [locator]
    story_args = None
    if args.claim:
        story_args = {
            "source_locator": locator or "applicant intake", "title": args.title, "context": args.context,
            "action": args.action, "result": args.result, "proposed_claims": args.claim,
            "skill_ids": args.skill, "level": args.level,
        }
    elif args.skill:
        raise ValueError("INVALID_INPUT: Supply a claim when selecting story skills.")
    profile, proposal = store.save_intake(fields, source=source, story_args=story_args)
    result = {"profile": profile}
    if proposal is not None:
        result["proposal"] = proposal
        result["exact_proposed_claims"] = args.claim
    return result


def _private_command(root, args):
    from .fetch_details import match_with_details
    from .snapshot import active_snapshot
    from .store import Store, confirmed_stories

    store = Store(root)
    if args.command == "intake":
        return _intake(store, args)
    if args.command == "confirm":
        return store.confirm(args.proposal_id)
    from .matching import match
    from .snapshot import active_snapshot
    from .workflow import build_packet, make_plan, posting_snapshot, review

    snapshot = active_snapshot(root)
    if args.command == "review":
        targets = {
            key: getattr(args, key) for key in ("application", "practice", "build")
            if getattr(args, key) is not None
        }
        return review(store, snapshot, targets)
    if args.command == "match":
        result = match_with_details(
            snapshot, store.read("profile"), confirmed_stories(store.read("stories")),
            family=args.family, days=args.days, limit=args.limit,
            fetch_missing=not getattr(args, "offline", False), cache_root=root,
        )
        return {
            "snapshot_sha": snapshot.sha, "as_of": snapshot.as_of, "stale": snapshot.stale,
            "score_basis": "Detected core groups in the target vocabulary. Null means insufficient text to score.",
            **result,
        }
    if args.command == "plan":
        return make_plan(store, snapshot, args.gap)
    if args.command == "packet":
        return build_packet(store, snapshot, args.posting_id, args.claim_id)
    return store.append_event(
        args.event_id or uuid4().hex, args.posting_id, args.event, args.note,
        posting_snapshot(snapshot, args.posting_id),
    )


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        require_local_platform()
        root = _configured_root(args.root)
        if args.command == "setup":
            from .setup import SetupCollision, setup

            executable = _executable()
            try:
                print(setup(root or Path.cwd(), args.client, executable, require_clean=root is None))
            except ValueError as exc:
                print(f"ih: {exc}", file=sys.stderr)
                if args.show_diff and isinstance(exc, SetupCollision):
                    diff = exc.diff()
                    if diff:
                        print(diff, file=sys.stderr)
                return 1
            return 0
        root = root or Path.home() / ".internharness"
        if args.command == "mcp":
            try:
                from .server import serve
            except ModuleNotFoundError as exc:
                if exc.name not in {"mcp", "jsonschema"}:
                    raise
                raise ValueError('INVALID_INPUT: Install the agent extra with pip install "internharness[agent]".') from exc
            asyncio.run(serve(root))
        elif args.command in {"sync", "demand"}:
            from .snapshot import active_snapshot, sync

            snapshot = (
                sync(root, offline=args.offline) if args.command == "sync" else active_snapshot(root)
            )
            if snapshot is None:
                raise ValueError("NO_SNAPSHOT: Run ih sync to download a public snapshot.")
            if args.command == "sync":
                freshness = "stale" if snapshot.stale else "within 24 hours"
                hours, remainder = divmod(snapshot.age_seconds, 3600)
                cache_age = f"{hours}h {remainder // 60}m"
                print(f"Snapshot {snapshot.sha} as of {snapshot.as_of} ({freshness}, age {cache_age}).")
                if not snapshot.descriptions_available:
                    print("Description cache unavailable. Skill analysis will be retried on a later sync.")
                for family, data in snapshot.index()["families"].items():
                    print(f"{family}: {data['analyzed']}/{data['active']} descriptions ({data['coverage']:.0%}).")
            else:
                data = snapshot.index()["families"][args.family]
                print(json.dumps({
                    "schema_version": 1, "snapshot_sha": snapshot.sha, "as_of": snapshot.as_of,
                    "stale": snapshot.stale, "data": {
                        **data, "analysis_available": snapshot.descriptions_available,
                        "snapshot_age_seconds": snapshot.age_seconds,
                    },
                }, ensure_ascii=False, indent=2))
        else:
            result = _private_command(root, args)
            print(json.dumps(result, ensure_ascii=False, indent=2))
    except Exception as exc:
        print(f"ih: {error_message(exc)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
