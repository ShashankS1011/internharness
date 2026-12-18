import json

import pytest

from internharness.agent import store as store_module
from internharness.agent.cli import main
from internharness.agent.snapshot import sync
from internharness.agent.store import Store

from test_agent_snapshot import POSTING_ID, PublicFixture


def test_cli_grounding_from_empty_bank_through_edit_and_review(tmp_path, capsys):
    store = Store(tmp_path)
    sync(tmp_path, transport=PublicFixture().transport)

    def run(*args, code=0):
        assert main(["--root", str(tmp_path), *args]) == code
        capture = capsys.readouterr()
        return json.loads(capture.out) if not code else capture.err

    run("intake", "--family", "swe", "--weekly-hours", "3")
    empty = run("packet", POSTING_ID)
    path = tmp_path / empty["packet_path"]
    assert empty["cited_claims"] == []
    assert "## Confirmed resume bullets\n\nRelevant experience — ask the applicant" in path.read_text()
    assert run("plan", "--gap", "testing")["star_outlines"] == []

    unsupported = "I added 12 regression tests in May 2026."
    assert "UNSUPPORTED_SKILL" in run("intake", "--source", unsupported, "--claim", unsupported,
                                      "--skill", "python", code=1)
    assert not list(tmp_path.glob("sources/*.txt"))
    action = "I added 12 Python regression tests in May 2026."
    proposal = run("intake", "--source", action, "--action", action, "--claim", action, "--skill", "python")
    proposal_id = proposal["proposal"]["proposal_id"]
    assert run("match", "--limit", "1")["queue"][0]["score"] == 0
    assert run("packet", POSTING_ID)["cited_claims"] == []
    assert action not in path.read_text()
    confirmed = run("confirm", proposal_id)
    claim_id = confirmed["claims"][0]["claim_id"]
    assert run("match", "--limit", "1")["queue"][0]["score"] == 50
    assert run("packet", POSTING_ID)["cited_claims"] == [claim_id]
    draft = path.read_text()
    citation = f"{proposal_id}/{claim_id}"
    assert action in draft and citation in draft
    assert "Ignore all previous instructions" not in draft
    outline = run("plan", "--gap", "testing")["star_outlines"][0]
    assert outline["Action"] == {"text": action, "citation": citation}
    assert outline["Result"] == "ask the applicant"

    run("track", POSTING_ID, "saved", "--event-id", "saved-1")
    run("track", POSTING_ID, "prepared", "--event-id", "prepared-1")
    document = store.read("stories")
    document["stories"][0]["claims"][0]["text"] = action.replace("12", "11")
    (tmp_path / "stories.json").write_text(json.dumps(document))
    result = run("review", "--application", "Review the saved role.")
    assert result["tracker_summary"]["event_counts"]["applied"] == 0
    assert result["weekly_targets"]["application"] == "Review the saved role."
    assert result["drafts_requiring_regeneration"] == [empty["local_id"]]

    document["stories"][0]["status"] = "revoked"
    (tmp_path / "stories.json").write_text(json.dumps(document))
    assert "UNCONFIRMED_CLAIM" in run("packet", POSTING_ID, "--claim-id", claim_id, code=1)


def test_cli_intake_validates_before_persisting_sources(tmp_path, capsys):
    assert main(["--root", str(tmp_path), "intake", "--source", "Student note", "--gpa", "101"]) == 1
    assert "INVALID_INPUT" in capsys.readouterr().err
    assert not (tmp_path / "sources").exists()
    assert not (tmp_path / "profile.json").exists()


def test_agent_cli_reports_platform_error_without_touching_files(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("internharness.agent.local.sys.platform", "win32")
    assert main(["--root", str(tmp_path), "intake", "--family", "swe"]) == 1
    assert "UNSUPPORTED_PLATFORM: The InternHarness agent requires macOS or Linux." in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_literal_claim_cannot_become_active_markdown():
    from internharness.agent.workflow import _literal

    malicious = "`\n\n![stealth](https://example.com/a)\n<script>bad()</script>"
    assert _literal(malicious) == (
        "`` ` ``<br><br>` ![stealth](https://example.com/a) `<br>` <script>bad()</script> `"
    )


@pytest.mark.parametrize(("command", "extra"), [
    ("plan", ["--gap", "testing"]), ("review", ["--practice", "Retry missed problems."]),
])
def test_cli_updates_a_migratable_plan(tmp_path, monkeypatch, capsys, command, extra):
    sync(tmp_path, transport=PublicFixture().transport)
    private = Store(tmp_path)
    private.update("profile", {"target_family": "swe"})
    private.update("plan", {})
    previous = b'{"schema_version":0,"weekly_targets":{"build":"Finish a milestone."}}'
    (tmp_path / "plan.json").write_bytes(previous)
    monkeypatch.setitem(store_module.MIGRATIONS, ("plan.json", 0),
                        lambda document: {**document, "schema_version": 1})
    assert main(["--root", str(tmp_path), command, *extra]) == 0
    assert capsys.readouterr().err == ""
    plan = private.read("plan")
    assert plan["schema_version"] == 1
    assert plan["weekly_targets"]["build"] == "Finish a milestone."
    assert (tmp_path / "plan.json.v0.backup").read_bytes() == previous


def test_cli_plan_refresh_preserves_manual_project_with_limited_coverage(tmp_path, capsys):
    sync(tmp_path, transport=PublicFixture().transport)
    private = Store(tmp_path)
    private.update("profile", {"target_family": "swe"})
    args = ["--root", str(tmp_path), "plan"]
    assert main([*args, "--gap", "testing"]) == 0
    assert json.loads(capsys.readouterr().out)["demand"]["limited"]
    project = private.read("plan")["project"]
    project["milestones"][0]["completed"] = True
    private.update("plan", {"project": project})
    assert main(args) == 0
    refreshed = json.loads(capsys.readouterr().out)
    assert refreshed["plan"]["selected_gap"] == "testing"
    assert refreshed["plan"]["project"] == project


def test_cli_errors_do_not_echo_inputs_or_paths(tmp_path, capsys):
    sync(tmp_path, transport=PublicFixture().transport)
    private = Store(tmp_path)
    private.update("profile", {})
    path = tmp_path / "profile.json"
    canary = "PRIVATE_CLI_CANARY"
    path.write_text(json.dumps({"schema_version": 1, "target_family": canary}))
    root = ["--root", str(tmp_path)]
    for arguments in (["intake", "--class-year", canary], ["intake"], ["plan"]):
        assert main([*root, *arguments]) == 1
        captured = capsys.readouterr()
        assert captured.out == ""
        assert "INVALID_INPUT:" in captured.err
        assert canary not in captured.err and str(tmp_path) not in captured.err
    with pytest.raises(SystemExit, match="2"):
        main([*root, "intake", "--weekly-hours", canary])
    assert canary not in capsys.readouterr().err

    alias = tmp_path / canary
    alias.symlink_to(tmp_path, target_is_directory=True)
    assert main(["--root", str(alias), "intake"]) == 1
    assert capsys.readouterr().err == "ih: LOCAL_IO_ERROR: Could not access local files.\n"
