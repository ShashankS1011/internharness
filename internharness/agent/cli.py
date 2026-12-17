"""Command-line entry point for the local InternHarness layer."""

import argparse
import asyncio
import json
import os
import shutil
import sys
import zlib
from pathlib import Path

import httpx


def local_root(explicit: Path | None) -> Path:
    if explicit is not None:
        return explicit.expanduser().absolute()
    if value := os.environ.get("IH_HOME"):
        return Path(value).expanduser().absolute()
    cwd = Path.cwd()
    for candidate in (cwd, *cwd.parents):
        if (candidate / ".ih-setup.json").is_file():
            return candidate
    return Path.home() / ".internharness"


def _executable() -> Path:
    command = Path(sys.argv[0])
    if command.name in {"ih", "ih.exe"} and command.is_file():
        return command.absolute()
    if installed := shutil.which("ih"):
        return Path(installed).absolute()
    raise ValueError("Install InternHarness and run setup through the ih executable.")


def _parser():
    parser = argparse.ArgumentParser(prog="ih", description="InternHarness local agent tools.")
    parser.add_argument(
        "--root", type=Path,
        help="Student folder (IH_HOME, initialized workspace, or ~/.internharness by default).",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    sync = commands.add_parser("sync", help="Refresh the local public snapshot.")
    sync.add_argument("--offline", action="store_true", help="Inspect the local snapshot without networking.")
    demand = commands.add_parser("demand", help="Print demand counts and evidence from the local snapshot.")
    demand.add_argument("family", choices=("swe", "data", "ai_ml"))
    commands.add_parser("mcp", help="Serve the public tools over local stdio.")
    setup = commands.add_parser("setup", help="Generate the project adapter and skill stubs.")
    setup.add_argument("--client", choices=("claude", "codex", "gemini", "antigravity"), required=True)
    return parser


def main(argv=None):
    args = _parser().parse_args(argv)
    root = local_root(args.root)
    try:
        if args.command == "setup":
            from .setup import setup

            print(setup(root, args.client, _executable()))
        elif args.command == "mcp":
            try:
                from .server import serve
            except ModuleNotFoundError as exc:
                if exc.name not in {"mcp", "jsonschema"}:
                    raise
                raise ValueError('Install the agent extra with pip install "internharness[agent]".') from exc
            asyncio.run(serve(root))
        else:
            from .snapshot import active_snapshot, read_index, sync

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
                for family, data in read_index(snapshot.directory)["families"].items():
                    print(f"{family}: {data['analyzed']}/{data['active']} descriptions ({data['coverage']:.0%}).")
            else:
                data = read_index(snapshot.directory)["families"][args.family]
                print(json.dumps({
                    "schema_version": 1, "snapshot_sha": snapshot.sha, "as_of": snapshot.as_of,
                    "stale": snapshot.stale, "data": {
                        **data, "analysis_available": snapshot.descriptions_available,
                        "snapshot_age_seconds": snapshot.age_seconds,
                    },
                }, ensure_ascii=False, indent=2))
    except (ValueError, TypeError, KeyError, OSError, EOFError, zlib.error, httpx.HTTPError) as exc:
        print(f"ih: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
