"""The MCP server, where its optional extra is installed: six read-only tools over the workspace it was started
for, each answering in text, and a repository not in the workspace a tool error, never a crash."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from rag_helpers import SHARED, repo, service

pytest.importorskip("mcp")

from codegraph_rag.mcp_server import build_server


def text_of(result: object) -> str:
    """The text blocks of a tool's result, as a client reads them."""
    return "\n".join(getattr(block, "text", "") for block in getattr(result, "content", ()))


def test_six_read_only_tools_answer_over_the_workspace(tmp_path: Path) -> None:
    repo(tmp_path, "shared", SHARED)
    files = service("shared-lib")
    files["pyproject.toml"] += '[tool.uv.sources]\nshared-lib = { path = "../shared", editable = true }\n'
    repo(tmp_path, "service", files)
    server = build_server(tmp_path)

    async def asked() -> tuple[list[str], str, str]:
        tools = await server.list_tools()
        found = await server.call_tool("find_code", {"question": "customer order total"})
        reached = await server.call_tool("impact", {"repo": "shared", "paths": ["src/shared/models.py"]})
        return sorted(tool.name for tool in tools), text_of(found), text_of(reached)

    names, found, reached = asyncio.run(asked())
    assert names == ["code_context", "dependents", "find_code", "impact", "import_path", "workspace"]
    assert found.startswith("1. shared/src/shared/models.py - Order")
    assert "service: now" in reached


def test_a_repository_not_in_the_workspace_is_a_tool_error(tmp_path: Path) -> None:
    repo(tmp_path, "only", {"a.py": ""})
    server = build_server(tmp_path)

    async def asked() -> None:
        await server.call_tool("dependents", {"repo": "elsewhere"})

    with pytest.raises(Exception, match="No repository 'elsewhere'"):
        asyncio.run(asked())
