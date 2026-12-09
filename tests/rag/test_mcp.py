"""The MCP server, where its optional extra is installed: thirteen read-only tools over the workspace it was started
for, each answering in text, and a repository not in the workspace a tool error, never a crash."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from rag_helpers import editable, repo

pytest.importorskip("mcp")

from codegraph_rag.mcp_server import build_server


def text_of(result: object) -> str:
    """The text blocks of a tool's result, as a client reads them."""
    return "\n".join(getattr(block, "text", "") for block in getattr(result, "content", ()))


def test_thirteen_read_only_tools_answer_over_the_workspace(tmp_path: Path) -> None:
    server = build_server(editable(tmp_path))

    async def asked() -> tuple[list[str], str, str, str]:
        tools = await server.list_tools()
        found = await server.call_tool("find_code", {"question": "customer order total"})
        reached = await server.call_tool("impact", {"repo": "shared", "paths": ["src/shared/models.py"]})
        joined = await server.call_tool("connections", {"id": "shared/src/shared/models.py::Order"})
        return sorted(tool.name for tool in tools), text_of(found), text_of(reached), text_of(joined)

    names, found, reached, joined = asyncio.run(asked())
    assert names == [
        "callees",
        "callers",
        "code_context",
        "connections",
        "dependents",
        "duplicate_groups",
        "duplicates",
        "find_code",
        "impact",
        "impact_of_diff",
        "import_path",
        "similar_code",
        "workspace",
    ]
    assert found.startswith("1. shared/src/shared/models.py - Order")
    assert "service: now" in reached
    assert "subclasses: 1 (1 across repositories)" in joined


def test_a_repository_not_in_the_workspace_is_a_tool_error(tmp_path: Path) -> None:
    repo(tmp_path, "only", {"a.py": ""})
    server = build_server(tmp_path)

    async def asked() -> None:
        await server.call_tool("dependents", {"repo": "elsewhere"})

    with pytest.raises(Exception, match="no repository 'elsewhere'"):
        asyncio.run(asked())


def test_a_question_asked_wrongly_is_a_tool_error_saying_why(tmp_path: Path) -> None:
    """An outside review of 0.3.0 (F3): `import_path` with a file not there, and any tool over a manifest that does not
    parse, raised an error that hid the message."""
    repo(tmp_path, "only", {"a.py": ""})
    server = build_server(tmp_path)

    async def asked(tool: str, arguments: dict[str, object]) -> None:
        await server.call_tool(tool, arguments)

    with pytest.raises(Exception, match=r"no file 'only/bad\.py'"):
        asyncio.run(asked("import_path", {"source": "only/bad.py", "target": "only/a.py"}))
    (tmp_path / "codegraph-workspace.toml").write_text("[broken\n")
    with pytest.raises(Exception, match="does not parse"):
        asyncio.run(asked("find_code", {"question": "a"}))


def test_impact_takes_at_least_one_path_and_names_the_file_a_loose_one_may_be(tmp_path: Path) -> None:
    """A change to no file answered "A change to :", reaching nothing; a path given without its folders was refused
    naming none of the files it may be."""
    server = build_server(editable(tmp_path))

    async def schema() -> dict:
        return {tool.name: tool.input_schema["properties"] for tool in await server.list_tools()}["impact"]

    async def asked(paths: list[str]) -> None:
        await server.call_tool("impact", {"repo": "shared", "paths": paths})

    assert asyncio.run(schema())["paths"]["minItems"] == 1
    with pytest.raises(Exception, match="at least 1 item"):
        asyncio.run(asked([]))
    with pytest.raises(Exception, match=r"did you mean: src/shared/models\.py"):
        asyncio.run(asked(["models.py"]))


def test_the_two_search_tools_rank_tests_as_code_when_asked(tmp_path: Path) -> None:
    """As the command line's `--tests` does: an outside audit of 0.3.2 found the MCP tools could not."""
    server = build_server(editable(tmp_path))

    async def asked() -> tuple[dict, str]:
        tools = {tool.name: tool.input_schema["properties"] for tool in await server.list_tools()}
        found = await server.call_tool("find_code", {"question": "test models order", "tests": True})
        return tools, text_of(found)

    tools, found = asyncio.run(asked())
    assert "tests" in tools["find_code"] and "tests" in tools["code_context"]
    assert found.startswith("1. shared/src/shared/tests/test_inside.py")  # fourth without the flag


def test_every_tool_s_answer_is_bounded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The review of 0.3.1, round 1: `import_path` alone was not cut at the limit."""
    from codegraph_rag import render

    server = build_server(editable(tmp_path))
    monkeypatch.setattr(render, "path", lambda *_: "x\n" * 20_000)

    async def asked() -> str:
        found = await server.call_tool(
            "import_path", {"source": "service/service/api.py", "target": "service/service/api.py"}
        )
        return text_of(found)

    assert len(asyncio.run(asked())) <= render.LIMIT


def test_who_calls_a_definition_is_one_tool_and_each_answer_says_what_it_is_at_least_of(tmp_path: Path) -> None:
    """The owner's three questions, each one call: who calls it (`callers`, direct or on, tests in or out), what it
    calls (`connections`' calls), what a change to it affects (`impact` with `symbols`)."""
    root = editable(tmp_path)
    (root / "service" / "service" / "report.py").write_text(
        "from shared import Order\n\n\ndef page():\n    return Order().total()\n"
    )
    server = build_server(root)
    total = "shared/src/shared/models.py::Order.total"

    async def asked() -> tuple[dict, str, str]:
        tools = {tool.name: tool for tool in await server.list_tools()}
        found = await server.call_tool("callers", {"id": total, "transitive": True, "tests": True})
        changed = await server.call_tool(
            "impact",
            {"repo": "shared", "paths": ["src/shared/models.py"], "symbols": ["src/shared/models.py::Order.total"]},
        )
        return tools, text_of(found), text_of(changed)

    tools, found, changed = asyncio.run(asked())
    assert set(tools["callers"].input_schema["properties"]) == {
        "id",
        "transitive",
        "tests",
        "max_depth",
        "limit",
        "offset",
        "detailed",
    }
    assert found.startswith(f"Who calls {total}, a definition (and who calls them, tests in): 1 caller(s)")
    assert "by definition: 1 definition(s)" in changed
    for name in ("callers", "connections", "impact"):
        assert "at least" in (tools[name].description or "").lower(), name
