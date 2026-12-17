"""Exercise the shard-to-state-to-feed CLI without contacting the ATS."""

import json
from pathlib import Path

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
    assert raw.index("Merge all nine shards") < raw.index("Enrich descriptions and apply rule tags") < raw.index("Commit data branch")
    assert "python -m internharness enrich --state data/state.json --cache data/state/descriptions.jsonl.gz" in raw
    assert "data/seed_history.json" in raw
    assert "--seed-history" in raw
    assert "--state state.json" in raw
    assert "state/descriptions.jsonl.gz" in raw

    try:
        import yaml
    except ImportError:
        return

    wf = yaml.safe_load(raw)
    assert wf["concurrency"]["group"] == "internharness-poll"
    assert wf["concurrency"]["cancel-in-progress"] is False

    merge_steps = wf["jobs"]["merge"]["steps"]
    names = [step.get("name", "") for step in merge_steps]
    merge_idx = names.index("Merge all nine shards")
    enrich_idx = names.index("Enrich descriptions and apply rule tags")
    commit_idx = names.index("Commit data branch")
    assert merge_idx < enrich_idx < commit_idx

    enrich_run = merge_steps[enrich_idx]["run"]
    assert "python -m internharness enrich" in enrich_run
    assert "data/state/descriptions.jsonl.gz" in enrich_run

    commit_run = merge_steps[commit_idx]["run"]
    assert "state/descriptions.jsonl.gz" in commit_run
    assert merge_steps[-2].get("with", {}).get("path") == "site"

    for job in wf["jobs"].values():
        for step in job["steps"]:
            uses = step.get("uses")
            if uses and not uses.startswith("actions/deploy-pages@v"):
                ref = uses.split("@", 1)[1]
                assert len(ref) == 40, f"action not SHA-pinned: {uses}"


def test_cli_poll_rotation_and_workflow_pacing(tmp_path, monkeypatch):
    from internharness.registry import WORKDAY_ROTATION_GROUPS, load_registry, select_boards

    seen_keys = []

    async def fake_poll(boards):
        seen_keys.clear()
        seen_keys.extend(b.key for b in boards)
        return []

    monkeypatch.setattr(cli, "poll_boards", fake_poll)
    out = tmp_path / "wd.json"

    expected = [
        b.key
        for b in select_boards(
            load_registry(), providers=["workday"], shard=0, total=8,
            rotation=1, rotation_groups=WORKDAY_ROTATION_GROUPS,
        )
    ]
    assert cli.main(["poll", "--ats", "workday", "--shard", "0", "--of", "8", "--rotation", "1", "--out", str(out)]) == 0
    assert seen_keys == expected

    # --rotation auto selects a valid group.
    assert cli.main(["poll", "--ats", "workday", "--shard", "0", "--of", "8", "--rotation", "auto", "--out", str(out)]) == 0
    assert 0 < len(seen_keys) < len(select_boards(load_registry(), providers=["workday"], shard=0, total=8))

    # Invalid --rotation fails cleanly.
    assert cli.main(["poll", "--ats", "workday", "--rotation", "99", "--out", str(out)]) == 1
    assert cli.main(["poll", "--ats", "workday", "--rotation", "bogus", "--out", str(out)]) == 1

    # Workflow passes --rotation and a Workday time budget below the 15-minute job timeout.
    wf_path = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "poll.yml"
    raw = wf_path.read_text(encoding="utf-8")
    assert "--time-budget 540" in raw
    assert '--rotation "$rotation"' in raw
