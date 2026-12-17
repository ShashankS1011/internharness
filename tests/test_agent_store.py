import json
import os
import shlex
import stat
from pathlib import Path
from time import monotonic

import pytest

from internharness.agent import local, store
from internharness.agent.cli import main
from internharness.agent.store import Store, confirmed_stories, stories_digest


def mode(path):
    return stat.S_IMODE(path.stat().st_mode)


def test_atomic_private_writes_preserve_previous_document_and_enforce_lock(tmp_path, monkeypatch):
    root = tmp_path / "student"
    private = Store(root)
    assert private.read("profile") == {"schema_version": 1}
    assert not root.exists()
    initial = private.update("profile", {"target_family": "data"})
    assert mode(root) == 0o700
    assert mode(root / "profile.json") == mode(root / store.LOCK) == 0o600

    def interrupt(*args, **kwargs):
        raise OSError("interrupted before replacement")

    with monkeypatch.context() as patch:
        patch.setattr(local.os, "replace", interrupt)
        with pytest.raises(OSError, match="interrupted"):
            private.update("profile", {"target_family": "swe"})
    assert private.read("profile") == initial
    assert set(path.name for path in root.iterdir()) == {"profile.json", store.LOCK}

    with monkeypatch.context() as patch:
        patch.setattr(local, "WRITER_LOCK_TIMEOUT", 0.05)
        with local.open_absolute_directory(root.resolve()) as directory, local.writer_lock(directory, store.LOCK):
            assert private.read("profile") == initial
            started = monotonic()
            with pytest.raises(ValueError, match="LOCK_TIMEOUT"):
                private.update("plan", {"selected_gap": "sql"})
            assert 0.05 <= monotonic() - started < 2
    assert private.update("plan", {"selected_gap": "sql"})["schema_version"] == 1


def test_private_store_does_not_follow_links(tmp_path):
    root = tmp_path / "student"
    private = Store(root)
    private.update("plan", {})
    outside = tmp_path / "outside.json"
    outside.write_text('{"schema_version":1}')
    outside.chmod(0o600)
    (root / "profile.json").symlink_to(outside)
    with pytest.raises(ValueError, match="private regular file"):
        private.read("profile")
    with pytest.raises(ValueError, match="private regular file"):
        private.update("profile", {"weekly_hours": 2})
    assert outside.read_text() == '{"schema_version":1}'

    (root / "profile.json").unlink()
    os.link(outside, root / "profile.json")
    with pytest.raises(ValueError, match="private regular file"):
        private.read("profile")
    alias = tmp_path / "alias"
    alias.symlink_to(root, target_is_directory=True)
    with pytest.raises(OSError):
        Store(alias).update("plan", {})


def test_profile_updates_keep_existing_eligibility_gates(tmp_path):
    private = Store(tmp_path / "student")
    private.update("profile", {"eligibility": {"citizenship": "us_citizen"}})
    initial = private.update("profile", {"eligibility": {"needs_sponsorship": False}, "weekly_hours": 4})
    assert initial["eligibility"] == {"citizenship": "us_citizen", "needs_sponsorship": False}
    for invalid in ({"sponsorship": False}, [], None):
        with pytest.raises(ValueError, match="INVALID_INPUT"):
            private.update("profile", {"eligibility": invalid})
    assert private.read("profile") == initial

    path = private.root / "profile.json"
    path.write_text(json.dumps({**initial, "eligibility": {"class_years": 2027}}))
    with pytest.raises(ValueError, match="INVALID_INPUT"):
        private.update("profile", {"weekly_hours": 5})


def test_tracker_deduplicates_and_recovers_an_incomplete_append(tmp_path):
    root = tmp_path / "student"
    private = Store(root)
    posting = {"title": "Intern", "company": "Fictional", "url": "https://example.test/", "role_family": "Data"}
    assert private.append_event("track-1", "posting-1", "saved", posting=posting) == {
        "event_id": "track-1", "posting_id": "posting-1", "status": "saved", "deduplicated": False,
    }
    ledger = root / store.TRACKER_FILE
    first = ledger.read_bytes()
    assert mode(ledger) == 0o600
    assert private.append_event("track-1", "posting-1", "saved")["deduplicated"]
    assert ledger.read_bytes() == first
    with ledger.open("ab") as stream:
        stream.write(b'{"schema_version":1,"event_id":"track-2"')
    (event,) = private.read("tracker")["events"]
    assert event["posting"] == posting and event["schema_version"] == 1
    private.append_event("track-2", "posting-1", "prepared")
    assert ledger.read_bytes().startswith(first)
    assert [row["event_id"] for row in private.read("tracker")["events"]] == ["track-1", "track-2"]


def test_tracker_dedup_cannot_write_to_future_history(tmp_path):
    private = Store(tmp_path / "student")
    private.append_event("track-1", "posting-1", "saved")
    ledger = private.root / store.TRACKER_FILE
    with ledger.open("ab") as stream:
        stream.write(b'{"schema_version":2,"future":"value"}\n')
    before = ledger.read_bytes()
    assert private.read("tracker")["events"][-1]["future"] == "value"
    with pytest.raises(ValueError, match="UNSUPPORTED_SCHEMA"):
        private.append_event("track-1", "posting-1", "saved")
    assert ledger.read_bytes() == before


@pytest.mark.parametrize(("field", "invalid"), [
    ("event_id", ""), ("posting_id", []), ("ts", "2026-12-17"), ("status", "private value"),
])
def test_tracker_rejects_malformed_committed_records(tmp_path, field, invalid):
    private = Store(tmp_path / "student")
    private.append_event("track-1", "posting-1", "saved")
    ledger = private.root / store.TRACKER_FILE
    event = json.loads(ledger.read_bytes())
    event[field] = invalid
    ledger.write_text(json.dumps(event) + "\n")
    with pytest.raises(ValueError, match="^INVALID_INPUT:"):
        private.read("tracker")
    with pytest.raises(ValueError, match="^INVALID_INPUT:"):
        private.append_event("track-2", "posting-1", "prepared")


def test_schema_migration_keeps_original_and_future_version_is_read_only(tmp_path, monkeypatch):
    private = Store(tmp_path / "student")
    private.update("profile", {})
    path = private.root / "profile.json"
    old = b'{"schema_version":0,"weekly_hours":3}'
    path.write_bytes(old)
    with pytest.raises(ValueError, match="UNSUPPORTED_SCHEMA"):
        private.update("profile", {"target_family": "data"})
    monkeypatch.setitem(store.MIGRATIONS, ("profile.json", 0), lambda document: {**document, "schema_version": 1})
    backup = private.root / "profile.json.v0.backup"
    with pytest.raises(ValueError, match="LOCK_TIMEOUT"):
        private.update("profile", {}, expected={"schema_version": 0, "weekly_hours": 2})
    assert not backup.exists()
    assert private.update("profile", {"target_family": "data"})["weekly_hours"] == 3
    assert backup.read_bytes() == old and mode(backup) == 0o600

    path.write_text('{"schema_version":5,"future":"value"}')
    assert private.read("profile")["future"] == "value"
    with pytest.raises(ValueError, match="UNSUPPORTED_SCHEMA"):
        private.update("profile", {"target_family": "swe"})
    assert private.read("profile")["schema_version"] == 5


def test_confirmation_and_packet_fingerprints_follow_story_edits(tmp_path):
    private = Store(tmp_path / "student")
    locator = private.save_source("I ran 8 trials in May 2026.")
    assert mode(private.root / "sources") == 0o700
    assert mode(private.root / locator) == 0o600
    proposal = private.propose(
        locator, "Class project", "Coursework", "Ran trials", "8 trials",
        ["I ran 8 trials in May 2026."], ["experimentation"], "demonstrated",
    )
    before = private.read("stories")
    assert proposal["status"] == "pending"
    assert confirmed_stories(before) == []
    story = private.confirm(proposal["proposal_id"])
    assert story["status"] == "confirmed"
    assert story["confirmed_at"]
    assert private.confirm(proposal["proposal_id"]) == story
    with pytest.raises(ValueError, match="UNCONFIRMED_CLAIM"):
        private.save_packet("posting", "old draft", before)

    current = private.read("stories")
    fingerprint = stories_digest(current)
    path = Path(private.save_packet("posting", f"<!-- stories-sha256: {fingerprint} -->\n", current))
    assert mode(private.root / path) == 0o600
    assert mode(private.root / "packets") == mode(private.root / path.parent) == 0o700
    assert private.packet_fingerprints() == {"posting": fingerprint}
    current["stories"][0]["status"] = "revoked"
    (private.root / "stories.json").write_text(json.dumps(current))
    assert stories_digest(private.read("stories")) != private.packet_fingerprints()["posting"]
    with pytest.raises(ValueError, match="NOT_FOUND"):
        private.confirm(proposal["proposal_id"])


def test_proposal_confirmation_command_uses_workspace_with_spaces(tmp_path, monkeypatch):
    private = Store(tmp_path / "student workspace")
    inherited = tmp_path / "inherited"
    monkeypatch.setenv("IH_HOME", str(inherited))
    proposal = private.propose(
        "source", "Class project", "Context", "Action", None, ["I ran the test."], [], "demonstrated",
    )

    command = shlex.split(proposal["confirm_command"])
    assert command == ["ih", "--root", str(private.root), "confirm", proposal["proposal_id"]]
    assert main(command[1:]) == 0
    assert confirmed_stories(private.read("stories"))[0]["story_id"] == proposal["proposal_id"]
    assert not inherited.exists()


def test_empty_and_corrupted_claim_records_fail_before_grounding(tmp_path):
    private = Store(tmp_path / "student")
    with pytest.raises(ValueError, match="at least one nonempty"):
        private.propose("source", "Class project", "Context", "Action", None, [], [], "demonstrated")
    proposal = private.propose(
        "source", "Class project", "Context", "Action", None, ["I ran the test."], [], "demonstrated",
    )
    private.confirm(proposal["proposal_id"])
    document = private.read("stories")
    document["stories"][0]["claims"][0]["claim_id"] = "invalid\nclaim-id"
    with pytest.raises(ValueError, match="safe and unique"):
        confirmed_stories(document)


def test_save_profile_and_propose_is_atomic_and_stays_pending(tmp_path):
    private = Store(tmp_path / "student")
    story_args = {
        "source_locator": "student intake excerpt",
        "title": "City bike dashboard",
        "context": "Spring 2026 stats class",
        "action": "Cleaned dataset in pandas and built Tableau dashboard",
        "result": None,
        "proposed_claims": ["Cleaned a 40,000-row city bike dataset in pandas."],
        "skill_ids": ["pandas"],
        "level": "demonstrated",
    }
    profile, proposal = private.save_profile_and_propose(
        {"target_family": "data", "weekly_hours": 4, "eligibility": {"degree": "bachelors"}},
        story_args,
    )
    assert profile["target_family"] == "data"
    assert profile["weekly_hours"] == 4
    assert proposal["status"] == "pending"
    stories = private.read("stories")["stories"]
    assert len(stories) == 1
    assert stories[0]["status"] == "pending"
    assert stories[0]["confirmed_at"] is None
    assert confirmed_stories(private.read("stories")) == []

    # Invalid stories.json prevents profile.json from being mutated.
    stories_path = private.root / "stories.json"
    stories_path.write_text(json.dumps({"schema_version": 99, "stories": []}))
    before_profile = private.read("profile")
    with pytest.raises(ValueError, match="UNSUPPORTED_SCHEMA"):
        private.save_profile_and_propose({"weekly_hours": 10}, story_args)
    assert private.read("profile") == before_profile


def test_propose_without_skill_ids_tags_skills_named_in_claims(tmp_path):
    store = Store(tmp_path)
    store.propose(
        "student intake excerpt", "City bike dashboard", "Spring 2026 stats class",
        "Cleaned data and built a dashboard", None,
        ["I cleaned a city bike dataset in pandas and built a Tableau dashboard for my stats class."],
        [], "demonstrated",
    )
    story = store.read("stories")["stories"][-1]
    assert story["skill_ids"] == ["pandas", "tableau"]
    assert story["status"] == "pending" and story["confirmed_at"] is None
