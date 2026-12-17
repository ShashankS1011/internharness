"""Download and validate the Workday shards for this workflow dispatch."""

import json
import os
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from internharness.cli import read_shard


def download_shards(workday_urls: str, directory: Path) -> None:
    directory.mkdir(exist_ok=True)
    for path in directory.glob("workday-[0-7].json"):
        path.unlink()
    try:
        urls = json.loads(workday_urls or "[]")
        if not isinstance(urls, list) or len(urls) > 8:
            raise ValueError("expected at most eight URLs")
    except (TypeError, ValueError):
        print("::warning::Invalid Workday URL list. Continuing with fast sources.")
        return

    seen: set[str] = set()
    with TemporaryDirectory(dir=directory) as staging:
        candidate = Path(staging) / "download.json"
        for position, url in enumerate(urls, start=1):
            try:
                if not isinstance(url, str):
                    raise ValueError("expected a URL string")
                parsed = urlsplit(url)
                name = parsed.path.rsplit("/", 1)[-1]
                if (
                    parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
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
                        "--max-time", "10", "--output", str(candidate), "--", url,
                    ],
                    check=True,
                    stderr=subprocess.DEVNULL,
                )
                candidate_seen = seen.copy()
                _, results = read_shard(candidate, candidate_seen)
                if not results or any(row["ats"] != "workday" for row in results):
                    raise ValueError("expected only Workday boards")
                candidate.replace(target)
                seen = candidate_seen
            except (OSError, OverflowError, ValueError, subprocess.CalledProcessError):
                print(f"::warning::Skipping unavailable or invalid Workday shard URL {position}.")


def main() -> None:
    # Reading the event file keeps the presigned URLs out of step environment logs.
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    download_shards((event.get("inputs") or {}).get("workday_urls", ""), Path("shards"))


if __name__ == "__main__":
    main()
