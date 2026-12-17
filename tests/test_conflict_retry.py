"""Exercise the workflow's data branch conflict retry against a local remote."""

import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

import yaml

from internharness.cli import write_json
from internharness.state import empty_state


def test_shallow_checkout_recovers_after_competing_fast_forward(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    workflow = yaml.safe_load((repo / ".github/workflows/poll.yml").read_text())
    steps = {step.get("name"): step["run"] for step in workflow["jobs"]["merge"]["steps"] if "run" in step}
    remote = tmp_path / "remote.git"
    writer = tmp_path / "writer"
    runner = tmp_path / "runner"
    for directory in (writer, runner):
        directory.mkdir()

    # Use the same interpreter for shell steps as for pytest.
    python = tmp_path / "python"
    python.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
    python.chmod(0o755)
    env = {
        **os.environ,
        "GIT_ALLOW_PROTOCOL": "file",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GITHUB_RUN_ID": "123",
        "LC_ALL": "C",
        "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}",
        "PYTHONPATH": str(repo),
        "RUNNER_TEMP": str(tmp_path),
    }

    def run(cwd, *args):
        result = subprocess.run(args, cwd=cwd, env=env, text=True, capture_output=True, timeout=30)
        assert result.returncode == 0, result.stdout + result.stderr
        return result

    def commit(cwd, message):
        run(cwd, "git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
            "commit", "--allow-empty", "-m", message)

    def step(name):
        return run(runner, "bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", steps[name])

    run(tmp_path, "git", "init", "--bare", str(remote))
    run(writer, "git", "init", "-b", "data")
    run(writer, "git", "remote", "add", "origin", remote.as_uri())
    write_json(writer / "state.json", empty_state())
    run(writer, "git", "add", "state.json")
    commit(writer, "Seed data")
    run(writer, "git", "push", "origin", "data")

    run(runner, "git", "init", "-b", "main")
    run(runner, "git", "config", "user.name", "Fixture")
    run(runner, "git", "config", "user.email", "fixture@example.test")
    commit(runner, "Seed workflow checkout")
    run(runner, "git", "remote", "add", "origin", remote.as_uri())
    (runner / "cloud").mkdir()
    shutil.copyfile(repo / "cloud/merge_shards.sh", runner / "cloud/merge_shards.sh")
    step("Check out state branch")
    assert run(runner, "git", "rev-parse", "--is-shallow-repository").stdout.strip() == "true"

    observed = "2026-12-17T07:00:00Z"
    write_json(runner / "shards/fast.json", {
        "schema_version": 1,
        "observed_at": observed,
        "results": [{
            "ats": "greenhouse", "board": "greenhouse:runner", "ok": True, "requests": 1, "postings": [],
        }],
    })
    step("Merge current shards")
    step("Enrich descriptions and apply rule tags")

    competing_state = empty_state()
    competing_state["boards"]["greenhouse:writer"] = {
        "ats": "greenhouse", "last_success_at": observed, "last_result_ids": [], "complete": True,
    }
    write_json(writer / "state.json", competing_state)
    run(writer, "git", "add", "state.json")
    commit(writer, "Record competing observation")
    winning_tip = run(writer, "git", "rev-parse", "HEAD").stdout.strip()
    run(writer, "git", "push", "origin", "data")

    result = step("Commit data branch with conflict retry")
    assert "[rejected]" in result.stderr
    assert run(remote, "git", "rev-parse", "refs/heads/data^").stdout.strip() == winning_tip
    assert "(retry 1)" in run(remote, "git", "log", "-1", "--format=%s", "data").stdout
    state = json.loads(run(remote, "git", "show", "refs/heads/data:state.json").stdout)
    assert set(state["boards"]) == {"greenhouse:runner", "greenhouse:writer"}
