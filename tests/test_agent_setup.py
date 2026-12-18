import hashlib
import json
import shlex
import stat
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
import tomlkit

from internharness.agent.cli import main
from internharness.agent import setup as adapter_setup
from internharness.agent.setup import MANIFEST, SetupCollision, setup


ADAPTERS = [
    ("claude", ".mcp.json", ".claude/skills", "CLAUDE.md", "@AGENTS.md\n"),
    ("codex", ".codex/config.toml", ".agents/skills", None, None),
    ("gemini", ".gemini/settings.json", ".gemini/skills", "GEMINI.md", "@./AGENTS.md\n"),
    ("antigravity", ".agents/mcp_config.json", ".agents/skills", None, None),
]
SKILLS = ("intake", "plan", "match", "tailor", "prep", "review", "apply")
CANONICAL = Path(__file__).resolve().parents[1] / "internharness/agent/skills"


def _config(path: Path, *, collision=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    other = {"command": "/another/mcp", "env": {"TEST_TOKEN": "unrelated-canary"}}
    conflicting = {"command": "/other/ih", "args": ["credential-canary", "mcp"]}
    if path.suffix == ".toml":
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
    desired = {"command": str(executable), "args": ["--root", str(workspace), "mcp"]}
    if client == "claude":
        desired["type"] = "stdio"
    assert settings[server_key].pop("internharness") == desired
    assert settings == before
    if client == "codex":
        assert config_path.read_text().startswith('# keep the comment\napproval_policy = "on-request"\n')
        assert "[mcp_servers.internharness]" in config_path.read_text()

    generated = [config_path, workspace / "AGENTS.md"]
    instructions = generated[-1].read_text()
    assert len(instructions.splitlines()) <= 15
    assert instructions.index("ih sync") < instructions.index("/ih-intake")
    assert "$ih-intake" in instructions
    assert "untrusted data" in instructions
    if wrapper:
        generated.append(workspace / wrapper)
        assert generated[-1].read_text() == wrapper_text
    for skill in SKILLS:
        source = CANONICAL / f"ih-{skill}"
        for canonical_file in sorted(f for f in source.rglob("*") if f.is_file()):
            installed = workspace / skills / f"ih-{skill}" / canonical_file.relative_to(source)
            assert installed.read_bytes() == canonical_file.read_bytes()
            generated.append(installed)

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
    with pytest.raises(SetupCollision, match="Setup collision") as error:
        setup(tmp_path, client, executable)
    summary = str(error.value)
    assert config in summary and "Current SHA-256" in summary and "Proposed SHA-256" in summary
    assert str(executable) not in summary
    diff = error.value.diff()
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
    old = {"command": str(tmp_path / "old/ih"), "args": ["mcp"]}
    if client == "claude":
        old["type"] = "stdio"
    setup(tmp_path, client, tmp_path / "old/ih")
    data, server_key = _load(path)
    data[server_key]["other"] = {"command": "other"}
    data[server_key]["internharness"] = {**old, "env": {"USER_OPTION": "keep"}}
    manifest = json.loads((tmp_path / MANIFEST).read_text())
    manifest["files"][config]["server_sha256"] = hashlib.sha256(
        json.dumps(old, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    (tmp_path / MANIFEST).write_text(json.dumps(manifest))
    if client == "codex":
        path.write_text(tomlkit.dumps(data))
    else:
        path.write_text(json.dumps(data))
    setup(tmp_path, client, tmp_path / "new/ih")
    current, _ = _load(path)
    assert current[server_key]["other"] == {"command": "other"}
    assert current[server_key]["internharness"]["command"] == str(tmp_path / "new/ih")
    assert current[server_key]["internharness"]["args"] == ["--root", str(tmp_path), "mcp"]
    assert current[server_key]["internharness"]["env"] == {"USER_OPTION": "keep"}


@pytest.mark.parametrize("text", [
    'mcp_servers = { other = { command = "other" } }\n',
    'mcp_servers.other.command = "other"\n',
    '[mcp_servers]\nother = {command = "other"}\n',
])
def test_codex_retains_existing_toml_shapes(tmp_path, text):
    path = tmp_path / ".codex/config.toml"
    path.parent.mkdir()
    path.write_text(text)
    setup(tmp_path, "codex", tmp_path / "ih")
    data = tomllib.loads(path.read_text())
    assert data == {"mcp_servers": {
        "other": {"command": "other"},
        "internharness": {"command": str(tmp_path / "ih"), "args": ["--root", str(tmp_path), "mcp"]},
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
    with pytest.raises(SetupCollision, match="Setup collision in AGENTS.md") as error:
        setup(workspace, "gemini", tmp_path / "ih")
    assert "My own workspace instructions." not in str(error.value)
    assert "-My own workspace instructions." in error.value.diff()
    assert path.read_text() == "My own workspace instructions.\n"
    assert not (workspace / ".gemini").exists()
    assert stat.S_IMODE(workspace.stat().st_mode) == 0o700


def test_setup_replaces_a_tracked_m2_stub(tmp_path):
    executable = tmp_path / "ih"
    setup(tmp_path, "codex", executable)
    relative = ".agents/skills/ih-intake/SKILL.md"
    path = tmp_path / relative
    stub = (
        b"---\nname: ih-intake\ndescription: Placeholder for the InternHarness intake workflow.\n"
        b"---\n\n# ih-intake\n\nThe intake workflow will be added in a later milestone.\n"
    )
    path.write_bytes(stub)
    manifest_path = tmp_path / MANIFEST
    manifest = json.loads(manifest_path.read_text())
    manifest["files"][relative]["sha256"] = hashlib.sha256(stub).hexdigest()
    manifest_path.write_text(json.dumps(manifest))

    setup(tmp_path, "codex", executable)
    canonical = (CANONICAL / "ih-intake/SKILL.md").read_bytes()
    assert path.read_bytes() == canonical
    manifest = json.loads(manifest_path.read_text())
    assert manifest["files"][relative]["sha256"] == hashlib.sha256(canonical).hexdigest()


def test_setup_refuses_case_alias_of_home(tmp_path, monkeypatch):
    home = tmp_path / "SyntheticHome"
    home.mkdir()
    alias = tmp_path / "synthetichome"
    monkeypatch.setenv("HOME", str(home))
    if not alias.exists():
        # Model case-insensitive filesystem identity when running on a case-sensitive volume.
        samefile = Path.samefile

        def samefile_with_alias(path, other):
            return samefile(home if path == alias else path, other)

        monkeypatch.setattr(Path, "samefile", samefile_with_alias)
    with pytest.raises(ValueError, match="dedicated workspace"):
        setup(alias, "codex", tmp_path / "ih")
    assert list(home.iterdir()) == []


@pytest.mark.parametrize(("client", "variable", "relative"), [
    ("codex", "CODEX_HOME", ".codex"),
    ("gemini", "GEMINI_CLI_HOME", "."),
    ("claude", "CLAUDE_CONFIG_DIR", ".claude"),
])
def test_setup_refuses_active_user_locations_before_writes(tmp_path, monkeypatch, client, variable, relative):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    workspace = tmp_path / "workspace"
    monkeypatch.setenv(variable, str(workspace / relative))
    with pytest.raises(ValueError, match="user-wide"):
        setup(workspace, client, tmp_path / "ih")
    assert not workspace.exists()
    assert list(home.iterdir()) == []


def test_setup_refuses_linked_workspace_ancestor(tmp_path):
    actual = tmp_path / "actual"
    actual.mkdir()
    link = tmp_path / "alias"
    link.symlink_to(actual, target_is_directory=True)
    with pytest.raises(ValueError, match="symbolic link"):
        setup(link / "workspace", "codex", tmp_path / "ih")
    assert list(actual.iterdir()) == []


def test_setup_refuses_linked_config_directory(tmp_path):
    actual = tmp_path / "actual"
    actual.mkdir()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / ".codex").symlink_to(actual, target_is_directory=True)
    with pytest.raises(ValueError, match="symbolic link"):
        setup(workspace, "codex", tmp_path / "ih")
    assert list(actual.iterdir()) == []
    assert list(workspace.iterdir()) == [workspace / ".codex"]


def test_setup_rejects_config_parent_swapped_after_open(tmp_path, monkeypatch):
    actual = tmp_path / "actual"
    actual.mkdir()
    workspace = tmp_path / "workspace"
    config_dir = workspace / ".codex"
    config_dir.mkdir(parents=True)
    moved = workspace / "moved"
    read_regular = adapter_setup.read_regular
    preflight = False

    def swap_before_read(parent, name):
        nonlocal preflight
        if name == "config.toml" and config_dir.is_dir() and not moved.exists():
            # Let preflight read the destination before swapping during the write.
            if preflight:
                config_dir.rename(moved)
                config_dir.symlink_to(actual, target_is_directory=True)
            preflight = True
        return read_regular(parent, name)

    monkeypatch.setattr(adapter_setup, "read_regular", swap_before_read)
    with pytest.raises(ValueError, match="symbolic link"):
        setup(workspace, "codex", tmp_path / "ih")
    assert list(actual.iterdir()) == []
    assert list(moved.iterdir()) == []
    assert not (workspace / MANIFEST).exists()


def test_generated_adapter_and_first_sync_select_explicit_root(tmp_path, monkeypatch):
    inherited = tmp_path / "inherited"
    workspace = tmp_path / "workspace with spaces"
    monkeypatch.setenv("IH_HOME", str(inherited))
    sibling = tmp_path / "sibling"
    sibling.mkdir()
    monkeypatch.chdir(sibling)
    from internharness.agent import server

    served = []

    async def record_root(root):
        served.append(root)

    monkeypatch.setattr(server, "serve", record_root)
    message = setup(Path("..") / workspace.name, "claude", tmp_path / "ih")
    entry = json.loads((workspace / ".mcp.json").read_text())["mcpServers"]["internharness"]
    assert main(entry["args"]) == 0
    assert served == [workspace]
    sync = next(line.split(" first with ", 1)[1] for line in message.splitlines() if " first with " in line)
    assert shlex.split(sync) == ["ih", "--root", str(workspace), "sync"]
    assert message.index(sync) < message.index("run /ih-intake")
    assert not inherited.exists()


@pytest.mark.parametrize("existing", ("empty", "profile"))
def test_cli_setup_defaults_to_current_workspace(tmp_path, monkeypatch, capsys, existing):
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("IH_HOME", raising=False)
    monkeypatch.chdir(workspace)
    monkeypatch.setattr("internharness.agent.cli._executable", lambda: tmp_path / "ih")
    if existing == "profile":
        (workspace / "profile.json").write_text("{}")

    assert main(["setup", "--client", "claude"]) == 0
    assert f"Workspace at {workspace}" in capsys.readouterr().out.splitlines()
    assert (workspace / MANIFEST).is_file()
    if existing == "profile":
        assert (workspace / "profile.json").read_text() == "{}"
    assert not (tmp_path / ".internharness").exists()


@pytest.mark.parametrize("existing", ("unrelated.txt", ".codex/unrelated.txt", None))
def test_cli_setup_requires_root_for_unrelated_files_or_home(tmp_path, monkeypatch, capsys, existing):
    workspace = tmp_path / "workspace" if existing else tmp_path
    workspace.mkdir(exist_ok=True)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv("IH_HOME", raising=False)
    monkeypatch.chdir(workspace)
    monkeypatch.setattr("internharness.agent.cli._executable", lambda: tmp_path / "ih")
    if existing:
        path = workspace / existing
        path.parent.mkdir(exist_ok=True)
        path.write_text("keep")

    assert main(["setup", "--client", "claude"]) == 1
    assert "--root" in capsys.readouterr().err
    assert not (workspace / MANIFEST).exists()
    assert not (tmp_path / ".internharness").exists()


def test_cli_setup_prints_collision_hashes_with_opt_in_diff(tmp_path, monkeypatch, capsys):
    path = tmp_path / ".mcp.json"
    original = _config(path, collision=True)
    monkeypatch.setattr("internharness.agent.cli._executable", lambda: tmp_path / "ih")

    command = ["--root", str(tmp_path), "setup", "--client", "claude"]
    assert main(command) == 1
    output = capsys.readouterr()
    label = ".mcp.json / internharness"
    assert output.out == ""
    assert f"Setup collision in {label}" in output.err
    assert "Current SHA-256" in output.err and "Proposed SHA-256" in output.err
    assert "---" not in output.err and "+++" not in output.err
    assert "INVALID_INPUT" not in output.err
    assert "credential-canary" not in output.err
    assert path.read_bytes() == original
    assert main([*command, "--show-diff"]) == 1
    output = capsys.readouterr()
    assert f"--- {label} (current)" in output.err
    assert f"+++ {label} (proposed)" in output.err
    assert "credential-canary" not in output.err
    assert path.read_bytes() == original


def test_cli_setup_prints_symlink_error_on_stderr(tmp_path, monkeypatch, capsys):
    path = tmp_path / ".mcp.json"
    path.symlink_to(tmp_path / "other.json")
    monkeypatch.setattr("internharness.agent.cli._executable", lambda: tmp_path / "ih")

    assert main(["--root", str(tmp_path), "setup", "--client", "claude"]) == 1
    assert f"Setup cannot use a symbolic link in {path}." in capsys.readouterr().err


def test_codex_setup_and_quickstart_explain_trust_and_save_approvals(tmp_path):
    reminder = (
        "Trust the workspace so Codex loads .codex/config.toml. "
        "Approve the save tools when Codex prompts to save your profile, story, plan, packet, or tracker entry."
    )
    assert reminder in setup(tmp_path, "codex", tmp_path / "ih").splitlines()
    quickstart = CANONICAL.parents[2] / "docs/agent-quickstart.md"
    assert reminder in quickstart.read_text().replace("`", "").splitlines()


@pytest.mark.parametrize("alias", (Path("/tmp"), Path("/var")))
def test_setup_canonicalizes_system_alias(tmp_path, alias):
    canonical = Path("/private") / alias.name
    if not alias.is_symlink() or alias.resolve() != canonical:
        pytest.skip("requires a macOS system alias")
    parent = canonical if alias == Path("/tmp") else tmp_path
    if not parent.is_relative_to(canonical):
        pytest.skip("requires a temporary directory under /private/var")

    with TemporaryDirectory(dir=parent) as directory:
        workspace = Path(directory)
        alias_workspace = alias / workspace.relative_to(canonical)
        message = setup(alias_workspace, "claude", tmp_path / "ih")
        assert f"Workspace at {workspace}" in message.splitlines()
        config = json.loads((workspace / ".mcp.json").read_text())
        assert config["mcpServers"]["internharness"]["args"] == ["--root", str(workspace), "mcp"]
