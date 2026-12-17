"""Download and validate the Workday shards for this workflow dispatch."""

import json
import os
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit

from internharness.cli import read_shard
from internharness.workday_details import MAX_SHARD_BYTES, WORKDAY_SHARDS

MAX_FUTURE_SKEW = timedelta(minutes=5)


def download_shards(workday_urls: str, directory: Path) -> None:
    directory.mkdir(exist_ok=True)
    for path in directory.glob("workday-[0-7].json"):
        path.unlink()
    try:
        urls = json.loads(workday_urls or "[]")
        if not isinstance(urls, list) or len(urls) > WORKDAY_SHARDS:
            raise ValueError("expected at most eight URLs")
    except (RecursionError, TypeError, ValueError):
        print("::warning::Invalid Workday URL list. Continuing with fast sources.")
        return
    if not urls:
        return
    bucket = os.environ.get("IH_SHARD_BUCKET")
    if not bucket:
        print("::warning::IH_SHARD_BUCKET is unset. Continuing with fast sources.")
        return
    host = f"{bucket}.s3.us-east-2.amazonaws.com"

    seen: set[str] = set()
    with TemporaryDirectory(dir=directory) as staging:
        candidate = Path(staging) / "download.json"
        for position, url in enumerate(urls, start=1):
            try:
                if not isinstance(url, str) or any(char.isspace() or ord(char) < 32 for char in url):
                    raise ValueError("expected a URL without unescaped whitespace or controls")
                parsed = urlsplit(url)
                name = parsed.path.rsplit("/", 1)[-1]
                if (
                    parsed.scheme != "https" or parsed.hostname != host
                    or parsed.username is not None or parsed.port is not None
                    or not parsed.path.startswith("/workday/")
                    or {".", ".."}.intersection(unquote(parsed.path).split("/"))
                    or not re.fullmatch(r"workday-[0-7]\.json", name)
                ):
                    raise ValueError("invalid Workday shard URL")
                target = directory / name
                if target.exists():
                    raise ValueError("duplicate Workday shard index")
                subprocess.run(
                    [
                        "curl", "--disable", "--fail", "--silent", "--globoff", "--proto", "=https",
                        "--retry", "2", "--retry-max-time", "15", "--connect-timeout", "5",
                        "--max-time", "10", "--max-filesize", str(MAX_SHARD_BYTES),
                        "--output", str(candidate), "--", url,
                    ],
                    check=True,
                    stderr=subprocess.DEVNULL,
                )
                if candidate.stat().st_size > MAX_SHARD_BYTES:
                    raise ValueError("Workday shard exceeds download limit")
                candidate_seen = seen.copy()
                observed_at, results = read_shard(candidate, candidate_seen)
                if datetime.fromisoformat(observed_at) > datetime.now(timezone.utc) + MAX_FUTURE_SKEW:
                    raise ValueError("Workday observation is in the future")
                if not results or any(row["ats"] != "workday" for row in results):
                    raise ValueError("expected only Workday boards")
                candidate.write_text(json.dumps(
                    {"schema_version": 1, "observed_at": observed_at, "results": results},
                    separators=(",", ":"),
                ) + "\n", encoding="utf-8")
                candidate.replace(target)
                seen = candidate_seen
            except (OSError, OverflowError, RecursionError, ValueError, subprocess.CalledProcessError):
                print(f"::warning::Skipping unavailable or invalid Workday shard URL {position}.")


def main() -> None:
    # Reading the event file keeps the presigned URLs out of step environment logs.
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    download_shards((event.get("inputs") or {}).get("workday_urls", ""), Path("shards"))


if __name__ == "__main__":
    main()
