"""Exercise the shard-to-state-to-feed CLI without contacting the ATS."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys

import yaml

from internharness import cli
from internharness.enrich import load_cache, save_cache

BOARD = "greenhouse:geniussports"
POSTING = {
    "id": f"{BOARD}:7988854003",
    "ats": "greenhouse",
    "title": "Summer 2027 Engineering Internship",
    "company": "Genius Sports",
    "location": "",
    "url": "https://boards.greenhouse.io/geniussports/jobs/7988854003",
    "ats_published_at": "2026-12-11",
    "ats_updated_at": "2026-12-12T09:00:00Z",
    "term_guess": "summer 2027",
    "role_family": "Other",
    "us_flag": "Unknown",
}


def test_poll_merge_replay_and_field_projection(tmp_path, monkeypatch):
    timestamp = "2026-12-16T04:30:00.000000Z"
    monkeypatch.setattr(cli, "now", lambda: timestamp)
    present = True

    async def poll(boards):
        assert [board.key for board in boards] == [BOARD]
        return [{
            "board": BOARD, "ats": "greenhouse", "ok": True, "requests": 1,
            "postings": [POSTING] if present else [],
        }]

    monkeypatch.setattr(cli, "poll_boards", poll)
    shard = tmp_path / "shard.json"
    state = tmp_path / "data" / "state.json"
    feed = tmp_path / "site" / "feed"
    poll_args = ["poll", "--ats", "greenhouse", "--board", BOARD, "--out", str(shard)]
    merge_args = ["merge", str(shard), "--state", str(state), "--feed-dir", str(feed)]

    assert cli.main(poll_args) == cli.main(merge_args) == 0
    main = json.loads((feed / "v1.json").read_text())
    assert main["meta"]["boards_ok"] == {"greenhouse": 1}
    item, = main["postings"]
    assert item["tag_status"] == "pending"
    assert item["tags"] == {}
    assert item["first_seen_at"] == timestamp
    assert "ats_updated_at" not in item
    assert json.loads((feed / "new_today.json").read_text()) == main

    present = False
    timestamp = "2026-12-16T04:40:00.000000Z"
    assert cli.main(poll_args) == cli.main(merge_args) == cli.main(merge_args) == 0
    record = json.loads(state.read_text())["postings"][item["id"]]
    assert record["missing_count"] == 1
    assert record["closed_at"] is None


def test_merge_rejects_unknown_normalized_fields_without_writing(tmp_path, capsys):
    shard = tmp_path / "shard.json"
    state = tmp_path / "state.json"
    feed = tmp_path / "feed"
    shard.write_text(json.dumps({
        "schema_version": 1,
        "observed_at": "2026-12-16T04:30:00Z",
        "results": [{
            "board": BOARD, "ats": "greenhouse", "ok": True, "requests": 1,
            "postings": [POSTING | {"description": "public feed must reject this"}],
        }],
    }))
    assert cli.main(["merge", str(shard), "--state", str(state), "--feed-dir", str(feed)]) == 1
    assert "invalid posting" in capsys.readouterr().err
    assert not state.exists()
    assert not feed.exists()


def test_cli_enrich_and_merge_emit_tags_without_publishing_cache(tmp_path, monkeypatch):
    timestamp = "2026-12-16T06:00:00.000000Z"
    monkeypatch.setattr(cli, "now", lambda: timestamp)

    async def poll(boards):
        return [{
            "board": BOARD, "ats": "greenhouse", "ok": True, "complete": True, "requests": 1,
            "postings": [POSTING],
        }]

    monkeypatch.setattr(cli, "poll_boards", poll)

    shard = tmp_path / "shard.json"
    state = tmp_path / "data" / "state.json"
    cache = tmp_path / "data" / "state" / "descriptions.jsonl.gz"
    feed = tmp_path / "site" / "feed"

    assert cli.main(["poll", "--ats", "greenhouse", "--board", BOARD, "--out", str(shard)]) == 0
    assert cli.main(["merge", str(shard), "--state", str(state), "--feed-dir", str(feed)]) == 0

    # Seed cache and run enrich using cached description (no network needed) via patched enrich_state.
    async def fake_enrich(st, ca, **kwargs):
        from internharness.enrich import enrich_state
        import httpx

        def handler(_):
            return httpx.Response(200, json={
                "jobs": [{
                    "id": 7988854003,
                    "content": "<p>Pursuing a Bachelor's degree. Work visa sponsorship is not available for this role.</p>",
                }]
            })

        return await enrich_state(st, ca, transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(cli, "enrich_state", fake_enrich)
    assert cli.main(["enrich", "--state", str(state), "--cache", str(cache), "--feed-dir", str(feed)]) == 0

    assert cache.exists()
    assert not (feed / "descriptions.jsonl.gz").exists()
    assert list(sorted(p.name for p in feed.iterdir())) == ["new_today.json", "v1.json"]

    v1 = json.loads((feed / "v1.json").read_text())
    item, = v1["postings"]
    assert item["tag_status"] == "rules"
    assert item["tags"]["sponsorship"]["v"] == "not_offered"
    assert item["tags"]["degree"]["v"] == ["bachelors"]
    assert item["tags"]["term"]["v"] == "summer_2027"

    # Next merge cycle preserves and emits tags in feeds.
    timestamp = "2026-12-16T06:10:00.000000Z"
    assert cli.main(["poll", "--ats", "greenhouse", "--board", BOARD, "--out", str(shard)]) == 0
    assert cli.main(["merge", str(shard), "--state", str(state), "--feed-dir", str(feed)]) == 0
    v1_after = json.loads((feed / "v1.json").read_text())
    assert v1_after["postings"][0]["tag_status"] == "rules"
    assert v1_after["postings"][0]["tags"]["sponsorship"]["v"] == "not_offered"
    assert cli.main(["stats", "--state", str(state)]) == 0


def test_workflow_yaml_contains_enrich_cache_concurrency_and_pinned_actions():
    wf_path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "poll.yml"
    raw = wf_path.read_text(encoding="utf-8")
    assert "group: internharness-poll" in raw
    assert "cancel-in-progress: false" in raw
    assert raw.index("Merge current shards") < raw.index("Enrich descriptions and apply rule tags") < raw.index("Commit data branch")
    assert "python -m internharness enrich --state data/state.json --cache data/state/descriptions.jsonl.gz" in raw
    merge_script = (wf_path.parents[2] / "cloud/merge_shards.sh").read_text(encoding="utf-8")
    assert "--seed-history data/seed_history.json" in merge_script
    assert "python -m cloud.download_shards" in raw
    assert "--workday-boards shards/advanced-workday.json" in raw
    assert "state/descriptions.jsonl.gz" in raw

    wf = yaml.safe_load(raw)
    assert wf["concurrency"]["group"] == "internharness-poll"
    assert wf["concurrency"]["cancel-in-progress"] is False

    merge_steps = wf["jobs"]["merge"]["steps"]
    names = [step.get("name", "") for step in merge_steps]
    download_idx = names.index("Download Workday shards")
    merge_idx = names.index("Merge current shards")
    enrich_idx = names.index("Enrich descriptions and apply rule tags")
    commit_idx = names.index("Commit data branch with conflict retry")
    assert download_idx < merge_idx < enrich_idx < commit_idx
    assert merge_steps[download_idx]["env"]["IH_SHARD_BUCKET"] == "${{ vars.IH_SHARD_BUCKET }}"
    assert merge_steps[merge_idx]["run"] == "bash cloud/merge_shards.sh"

    enrich_run = merge_steps[enrich_idx]["run"]
    assert "python -m internharness enrich" in enrich_run
    assert "data/state/descriptions.jsonl.gz" in enrich_run

    commit_run = merge_steps[commit_idx]["run"]
    assert "state/descriptions.jsonl.gz" in commit_run
    assert "bash cloud/merge_shards.sh" in commit_run
    assert "--workday-boards shards/advanced-workday.json" in commit_run
    assert merge_steps[-1]["uses"].startswith("actions/upload-pages-artifact@")
    assert merge_steps[-1]["with"]["path"] == "site"

    for job in wf["jobs"].values():
        for step in job["steps"]:
            uses = step.get("uses")
            if uses and not uses.startswith("actions/deploy-pages@v"):
                ref = uses.split("@", 1)[1]
                assert len(ref) == 40, f"action not SHA-pinned: {uses}"


def test_merge_reports_only_workday_boards_that_advanced(tmp_path):
    path = tmp_path / "state.json"
    shard = tmp_path / "mixed.json"
    report = tmp_path / "advanced.json"
    args = ["merge", str(shard), "--state", str(path), "--feed-dir", str(tmp_path),
            "--workday-boards", str(report)]
    observed = "2026-12-17T07:00:00Z"
    replayed = {"ats": "workday", "board": "workday:replayed", "ok": True, "requests": 1, "postings": []}
    envelope = {"schema_version": 1, "observed_at": observed, "results": [replayed]}
    cli.write_json(shard, envelope)
    assert cli.main(args) == 0
    assert json.loads(report.read_text()) == ["workday:replayed"]

    envelope["results"].extend([
        dict(replayed, board="workday:advanced", complete=False),
        dict(replayed, board="workday:failed", ok=False),
        dict(replayed, board=BOARD, ats="greenhouse"),
    ])
    cli.write_json(shard, envelope)
    assert cli.main(args) == 0
    assert json.loads(report.read_text()) == ["workday:advanced"]
    assert cli.main(args) == 0
    assert json.loads(report.read_text()) == []


def test_workflow_merge_retries_fast_when_workday_shard_breaks_feed(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    shards = tmp_path / "shards"
    fast = {"ats": "greenhouse", "board": BOARD, "ok": True, "requests": 1, "postings": [POSTING]}
    workday = {
        "ats": "workday", "board": "workday:acme", "ok": True, "requests": 1,
        "postings": [dict(POSTING, id="workday:acme:1", ats="workday", ats_published_at="invalid")],
    }
    for name, row in (("fast.json", fast), ("workday-0.json", workday)):
        cli.write_json(
            shards / name, {"schema_version": 1, "observed_at": "2026-12-17T07:00:00Z", "results": [row]},
        )
    cli.write_json(shards / "advanced-workday.json", ["workday:stale-report"])
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    python = bin_dir / "python"
    python.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
    python.chmod(0o755)
    result = subprocess.run(
        ["bash", str(repo / "cloud/merge_shards.sh")], cwd=tmp_path, capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(repo), "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
    )
    assert result.returncode == 0, result.stderr
    assert "Retrying with the fast shard only." in result.stdout
    assert json.loads((shards / "advanced-workday.json").read_text()) == []
    state = json.loads((tmp_path / "data/state.json").read_text())
    assert set(state["boards"]) == {BOARD}
    feed = json.loads((tmp_path / "site/feed/v1.json").read_text())
    assert [posting["id"] for posting in feed["postings"]] == [POSTING["id"]]
