import hashlib
import json
import stat
import tomllib
from pathlib import Path

import pytest

from internharness.agent.setup import MANIFEST, setup


ADAPTERS = [
    ("claude", ".mcp.json", ".claude/skills", "CLAUDE.md", "@AGENTS.md\n"),
    ("codex", ".codex/config.toml", ".agents/skills", None, None),
    ("gemini", ".gemini/settings.json", ".gemini/skills", "GEMINI.md", "@./AGENTS.md\n"),
    ("antigravity", ".agents/mcp_config.json", ".agents/skills", None, None),
]
SKILLS = ("intake", "plan", "match", "tailor", "prep", "review")


def _config(path: Path, *, collision=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    other = {"command": "/another/mcp", "env": {"TEST_TOKEN": "unrelated-canary"}}
    conflicting = {"command": "/other/ih", "args": ["credential-canary", "mcp"]}
    if path.suffix == ".toml":
        pytest.importorskip("tomlkit")
        contents = (
            '# keep the comment\napproval_policy = "on-request"\n'
            '[mcp_servers.other]\ncommand = "/another/mcp"\n'
            '[mcp_servers.other.env]\nTEST_TOKEN = "unrelated-canary"\n'
        )
        if collision:
            contents += (
                '[mcp_servers.internharness]\ncommand = "/other/ih"\n'
                'args = ["credential-canary", "mcp"]\n'
            )
    else:
        settings = {"approval": {"mode": "keep"}, "mcpServers": {"other": other}}
        if collision:
            settings["mcpServers"]["internharness"] = conflicting
        contents = json.dumps(settings)
    path.write_text(contents)
    return contents.encode()


def _load(path):
    if path.suffix == ".toml":
        return tomllib.loads(path.read_text()), "mcp_servers"
    return json.loads(path.read_text()), "mcpServers"


@pytest.mark.parametrize("client,config,skills,wrapper,wrapper_text", ADAPTERS)
def test_workspace_setup_is_idempotent_and_preserves_local_data(
    tmp_path, client, config, skills, wrapper, wrapper_text,
):
    executable = tmp_path / "path with spaces" / "ih"
    workspace = tmp_path / "workspace"
    config_path = workspace / config
    _config(config_path)
    before, server_key = _load(config_path)

    private = [
        workspace / name for name in (
            "profile.json", "sources/course.md", "stories.json", "plan.json",
            "packets/example/draft.md", "tracker.jsonl", ".gemini/oauth_creds.json",
            ".claude/settings.local.json", ".codex/auth.json",
        )
    ]
    for path in private:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"personal-canary")

    message = setup(workspace, client, executable)
    settings, _ = _load(config_path)
    desired = {"command": str(executable), "args": ["mcp"]}
    if client == "claude":
        desired["type"] = "stdio"
    assert settings[server_key].pop("internharness") == desired
    assert settings == before
    if client == "codex":
        assert config_path.read_text().startswith('# keep the comment\napproval_policy = "on-request"\n')
        assert "[mcp_servers.internharness]" in config_path.read_text()

    generated = [config_path, workspace / "AGENTS.md"]
    assert "untrusted data" in generated[-1].read_text()
    if wrapper:
        generated.append(workspace / wrapper)
        assert generated[-1].read_text() == wrapper_text
    for skill in SKILLS:
        generated.append(workspace / skills / f"ih-{skill}" / "SKILL.md")
        assert f"name: ih-{skill}\n" in generated[-1].read_text()
        assert "description: Placeholder" in generated[-1].read_text()

    manifest_path = workspace / MANIFEST
    manifest = json.loads(manifest_path.read_text())
    assert manifest["schema_version"] == 1
    assert set(manifest["files"]) == {str(path.relative_to(workspace)) for path in generated}
    for path in generated:
        rel = str(path.relative_to(workspace))
        assert manifest["files"][rel]["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert len(manifest["files"][config]["server_sha256"]) == 64
    generated.append(manifest_path)
    snapshots = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in generated}

    assert "configuration documented" in message
    if client == "gemini":
        assert all(fragment in message for fragment in ("2026-06-18", "personal Google accounts", "Antigravity"))
    assert "already current" in setup(workspace, client, executable)
    assert snapshots == {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in generated}
    assert all(path.read_bytes() == b"personal-canary" for path in private)


@pytest.mark.parametrize("client,config,skills,wrapper,wrapper_text", ADAPTERS)
def test_adapter_collision_reports_diff_without_replacing_config(
    tmp_path, client, config, skills, wrapper, wrapper_text,
):
    path = tmp_path / config
    before = _config(path, collision=True)
    executable = tmp_path / "venv/bin/ih"
    with pytest.raises(ValueError, match="Setup collision") as error:
        setup(tmp_path, client, executable)
    diff = str(error.value)
    assert all(value in diff for value in ("---", "+++", config, str(executable)))
    assert "credential-canary" not in diff
    assert "unrelated-canary" not in diff
    assert path.read_bytes() == before
    assert not (tmp_path / MANIFEST).exists()
    assert not (tmp_path / "AGENTS.md").exists()
    assert not (tmp_path / skills).exists()
    if wrapper:
        assert not (tmp_path / wrapper).exists()


@pytest.mark.parametrize("client,config,skills,wrapper,wrapper_text", ADAPTERS)
def test_upgrade_tracks_generated_entry_and_preserves_later_config_edits(
    tmp_path, client, config, skills, wrapper, wrapper_text,
):
    path = tmp_path / config
    if client == "codex":
        pytest.importorskip("tomlkit")
    setup(tmp_path, client, tmp_path / "old/ih")
    data, server_key = _load(path)
    data[server_key]["other"] = {"command": "other"}
    data[server_key]["internharness"]["env"] = {"USER_OPTION": "keep"}
    if client == "codex":
        path.write_text(
            path.read_text()
            + '\n[mcp_servers.internharness.env]\nUSER_OPTION = "keep"\n'
            + '\n[mcp_servers.other]\ncommand = "other"\n'
        )
    else:
        path.write_text(json.dumps(data))
    setup(tmp_path, client, tmp_path / "new/ih")
    current, _ = _load(path)
    assert current[server_key]["other"] == {"command": "other"}
    assert current[server_key]["internharness"]["command"] == str(tmp_path / "new/ih")
    assert current[server_key]["internharness"]["env"] == {"USER_OPTION": "keep"}


@pytest.mark.parametrize("text", [
    'mcp_servers = { other = { command = "other" } }\n',
    'mcp_servers.other.command = "other"\n',
    '[mcp_servers]\nother = {command = "other"}\n',
])
def test_codex_retains_existing_toml_shapes(tmp_path, text):
    pytest.importorskip("tomlkit")
    path = tmp_path / ".codex/config.toml"
    path.parent.mkdir()
    path.write_text(text)
    setup(tmp_path, "codex", tmp_path / "ih")
    data = tomllib.loads(path.read_text())
    assert data == {"mcp_servers": {
        "other": {"command": "other"},
        "internharness": {"command": str(tmp_path / "ih"), "args": ["mcp"]},
    }}


def test_setup_never_follows_project_symlink_or_writes_to_home(tmp_path, monkeypatch):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    sentinel = tmp_path / "personal.json"
    sentinel.write_text("keep")
    (workspace / ".mcp.json").symlink_to(sentinel)
    with pytest.raises(ValueError, match="symbolic link"):
        setup(workspace, "claude", tmp_path / "ih")
    assert sentinel.read_text() == "keep"
    assert not (workspace / "AGENTS.md").exists()

    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(ValueError, match="dedicated workspace"):
        setup(tmp_path, "claude", tmp_path / "ih")
    assert not (tmp_path / ".mcp.json").exists()


def test_setup_shared_instruction_collision_preserves_user_text(tmp_path):
    workspace = tmp_path / "workspace"
    setup(workspace, "claude", tmp_path / "ih")
    path = workspace / "AGENTS.md"
    path.write_text("My own workspace instructions.\n")
    with pytest.raises(ValueError, match="Setup collision in AGENTS.md") as error:
        setup(workspace, "gemini", tmp_path / "ih")
    assert "-My own workspace instructions." in str(error.value)
    assert path.read_text() == "My own workspace instructions.\n"
    assert not (workspace / ".gemini").exists()
    assert stat.S_IMODE(workspace.stat().st_mode) == 0o700
