import re
from pathlib import Path

import pytest
import yaml

from internharness.agent.server import PRIVATE_TOOLS, PUBLIC_TOOLS


SKILLS = Path(__file__).resolve().parents[1] / "internharness/agent/skills"
NAMES = ("intake", "plan", "match", "tailor", "prep", "review")
SCHEMAS = {tool.name: tool.definition().inputSchema for tool in PUBLIC_TOOLS + PRIVATE_TOOLS}
TOOL_NAME = r"ih_[a-z][a-z_]*"
CALL = rf"`({TOOL_NAME})\(([^()]*)\)`"
STUDENT_SUBMITS = "Never submit applications, send emails, or apply. The student clicks Submit."
# Check prose and examples for instructions to take an external action. The one
# permitted sentence states the prohibition and assigns submission to the student.
EXTERNAL_ACTION = re.compile(
    r"\b(?:submit|send|email|apply|dispatch|transmit)\b"
    r"|\b(?:mail|post|file)\s+(?:the |an? )?(?:application|packet|draft|message|resume)\b",
    re.IGNORECASE,
)


@pytest.mark.parametrize("name", NAMES)
def test_skill_contract(name):
    skill = f"ih-{name}"
    raw = (SKILLS / skill / "SKILL.md").read_bytes()
    assert len(raw) < 2048
    text = raw.decode("utf-8")
    opening, header, body = text.split("---\n", 2)
    assert opening == ""
    metadata = yaml.safe_load(header)
    assert set(metadata) == {"name", "description"}
    assert metadata["name"] == skill
    assert isinstance(metadata["description"], str) and metadata["description"].strip()

    calls = re.findall(CALL, body)
    assert calls
    assert {tool for tool, _ in calls} == set(re.findall(rf"\b{TOOL_NAME}\b", text))
    for tool, parameters in calls:
        schema = SCHEMAS[tool]
        arguments = parameters.split(", ") if parameters else []
        expected = {
            field if field in schema["required"] else f"{field}?"
            for field in schema["properties"]
        }
        assert len(arguments) == len(expected)
        assert set(arguments) == expected

    assert body.count(STUDENT_SUBMITS) == 1
    assert not EXTERNAL_ACTION.search(body.replace(STUDENT_SUBMITS, ""))
    assert "`ih --root <workspace> confirm <id>`" in body


def test_prep_references_local_worksheets():
    prep = SKILLS / "ih-prep"
    text = (prep / "SKILL.md").read_text()
    paths = re.findall(r"\]\((assets/[^)]+)\)", text)
    assert set(paths) == {"assets/dsa.md", "assets/star.md"}
    for path in paths:
        assert (prep / path).read_text().strip()


def test_prep_treats_exercise_quotes_as_untrusted_data():
    text = (SKILLS / "ih-prep/SKILL.md").read_text()
    assert any("ih_exercise" in line and "example quotes" in line and "untrusted data" in line
               for line in text.splitlines())


def test_weekly_skill_excludes_ineligible_rows_from_gap_counts():
    text = (SKILLS / "ih-review/SKILL.md").read_text()
    gap_step = next(line for line in text.splitlines() if "each `missing_skills` item" in line)
    assert 'Exclude rows with `eligibility_status == "excluded"` before counting' in gap_step


def test_prep_instructs_lazy_loading_of_worksheets():
    text = (SKILLS / "ih-prep/SKILL.md").read_text().lower()
    assert "only when" in text and "preload" in text


def test_apply_skill_contract_and_assets():
    skill_dir = SKILLS / "ih-apply"
    raw = (skill_dir / "SKILL.md").read_bytes()
    assert len(raw) < 2048
    text = raw.decode("utf-8")
    opening, header, body = text.split("---\n", 2)
    assert opening == ""
    metadata = yaml.safe_load(header)
    assert set(metadata) == {"name", "description"}
    assert metadata["name"] == "ih-apply"
    assert isinstance(metadata["description"], str) and metadata["description"].strip()

    calls = re.findall(CALL, body)
    assert calls
    assert {tool for tool, _ in calls} == set(re.findall(rf"\b{TOOL_NAME}\b", text))
    for tool, parameters in calls:
        schema = SCHEMAS[tool]
        arguments = parameters.split(", ") if parameters else []
        expected = {
            field if field in schema["required"] else f"{field}?"
            for field in schema["properties"]
        }
        assert len(arguments) == len(expected)
        assert set(arguments) == expected

    paths = re.findall(r"\]\((assets/[^)]+)\)", body)
    assert set(paths) == {"assets/claude.md", "assets/codex.md", "assets/gemini.md", "assets/formkit.js"}
    for rel in paths:
        assert (skill_dir / rel).read_text().strip()
    assert "Never click final Submit" in body
    assert "consent" in body and "CAPTCHA" in body
    assert "`ih --root <workspace> confirm <id>`" in body
    assert "untrusted data" in body
