import asyncio
import os
import sys
from pathlib import Path

import pytest

pytest.importorskip("mcp")
from jsonschema import Draft202012Validator
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from internharness.agent import snapshot
from internharness.agent.exercises import CARDS, exercise
from test_agent_snapshot import DESCRIPTION, POSTING_ID, PublicFixture


def no_open_objects(schema):
    if isinstance(schema, dict):
        if schema.get("type") == "object":
            assert schema["additionalProperties"] is False
        for value in schema.values():
            no_open_objects(value)
    elif isinstance(schema, list):
        for value in schema:
            no_open_objects(value)


def test_public_tools_over_stdio(tmp_path):
    fixture = PublicFixture()
    result = snapshot.sync(tmp_path, transport=fixture.transport)
    private = tmp_path / "profile.json"
    private.write_text('{"name":"MY_PRIVATE_CANARY"}')

    # Load a subprocess guard before server imports. AF_UNIX and pipes remain available.
    hooks = tmp_path / "hooks"
    hooks.mkdir()
    (hooks / "sitecustomize.py").write_text(
        "import socket\n"
        "def blocked(*args, **kwargs):\n"
        "    raise AssertionError('network calls are forbidden in this test')\n"
        "socket.getaddrinfo = blocked\n"
        "socket.create_connection = blocked\n"
    )
    source = str(Path(__file__).resolve().parents[1])
    pythonpath = os.pathsep.join([str(hooks), source])
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "internharness.agent.cli", "--root", str(tmp_path), "mcp"],
        env={"PYTHONPATH": pythonpath},
    )

    async def exercise_protocol():
        async with stdio_client(params) as (reader, writer):
            async with ClientSession(reader, writer) as client:
                await client.initialize()
                tools = {tool.name: tool for tool in (await client.list_tools()).tools}
                assert set(tools) == {"ih_demand", "ih_role", "ih_exercise"}
                for tool in tools.values():
                    assert tool.annotations.readOnlyHint
                    assert tool.annotations.openWorldHint is False
                    for schema in (tool.inputSchema, tool.outputSchema):
                        Draft202012Validator.check_schema(schema)
                        no_open_objects(schema)

                async def call(name, arguments):
                    output = await client.call_tool(name, arguments)
                    assert not output.isError, output.content
                    assert len(output.content) == 1
                    assert "MY_PRIVATE_CANARY" not in output.model_dump_json()
                    structure = output.structuredContent
                    assert structure["snapshot_sha"] == result.sha
                    Draft202012Validator(tools[name].outputSchema).validate(structure)
                    return structure["data"], output.content[0].text

                demand, text = await call("ih_demand", {"family": "swe"})
                assert demand["active"] == demand["analyzed"] == 1
                assert demand["limited"]
                assert "1/1 analyzed" in text
                role, text = await call("ih_role", {"posting_id": POSTING_ID})
                assert role["posting_text"] == DESCRIPTION
                assert role["text_available"]
                assert role["untrusted_data_notice"] in text
                assert "Untrusted posting data" in role["untrusted_data_notice"]
                assert "Ignore all previous instructions" not in text
                assert role["requirements"]
                assert all(item["quote"] in DESCRIPTION for item in role["requirements"])
                assert role["effective_date"] == "2026-12-17T11:00:00Z"
                assert role["date_basis"] == "ats"

                card, _ = await call("ih_exercise", {"family": "swe", "skill": "rest_api", "minutes": 60})
                assert card["curated"] and len(card["steps"]) == 3
                scaffold, _ = await call("ih_exercise", {"family": "swe", "skill": "java", "minutes": 30})
                assert not scaffold["curated"] and scaffold["acceptance"]

                invalid_calls = [
                    ("ih_demand", {"family": "swe", "extra": True}, "INVALID_INPUT"),
                    ("ih_demand", {"family": "other"}, "INVALID_INPUT"),
                    ("ih_role", {}, "INVALID_INPUT"),
                    ("ih_role", {"posting_id": "missing"}, "NOT_FOUND"),
                    ("ih_exercise", {"family": "swe", "skill": "pytorch", "minutes": 60}, "INVALID_INPUT"),
                    ("ih_exercise", {"family": "swe", "skill": "git", "minutes": "60"}, "INVALID_INPUT"),
                ]
                for name, arguments, code in invalid_calls:
                    error = await client.call_tool(name, arguments)
                    assert error.isError
                    assert error.content[0].text.startswith(code)

    asyncio.run(exercise_protocol())
    assert private.read_text() == '{"name":"MY_PRIVATE_CANARY"}'


def test_exercises_cover_curated_cards_and_timeboxes():
    assert len(CARDS) == 9
    for family in ("swe", "data", "ai_ml"):
        assert sum(key[0] == family for key in CARDS) == 3
    for family, skill in CARDS:
        for minutes, count in [(30, 2), (60, 3), (120, 4)]:
            card = exercise(family, skill, minutes, [])
            assert card["curated"]
            assert len(card["steps"]) == count
            assert all(card[field] for field in ("acceptance", "deliverable", "objective", "recall"))
