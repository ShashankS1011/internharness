import json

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

    action = "I added 12 regression tests in May 2026."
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


def test_literal_claim_cannot_become_active_markdown():
    from internharness.agent.workflow import _literal

    malicious = "`\n\n![stealth](https://example.com/a)\n<script>bad()</script>"
    assert _literal(malicious) == (
        "`` ` ``<br><br>` ![stealth](https://example.com/a) `<br>` <script>bad()</script> `"
    )
