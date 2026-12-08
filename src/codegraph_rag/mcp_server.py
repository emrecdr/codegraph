"""The workspace's questions as the tools of an MCP server, over stdio: `pip install "codegraph[mcp]"`, then
`python -m codegraph_rag.mcp_server --root <workspace>` (the owner's choice of 2026-12-08: the official SDK, at the
version the three repositories share, as an optional extra; never a server written by hand, as the protocol's
2026-07-28 revision dropped its handshake and a hand-written one would speak two protocols).

The workspace is the one the server was started for, and no tool names another: an agent misled by text it read could
otherwise point the server at any folder of the person's (adk-spec's MCP server, after its outside audit). Each call
reads the workspace again, from the cache where nothing changed (1.5 s for 20 repositories, measured), so an answer is
never older than the call. Six tools, each a few words for the agent to choose by (Anthropic's "Writing effective tools
for agents"); every answer is text, under 24,000 characters, saying what it left out."""

from __future__ import annotations

import argparse
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from . import query, render
from .cli import workspace_root
from .workspace import Workspace

READS = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
INSTRUCTIONS = """\
Code search and change impact across the Python repositories of one workspace, from a deterministic code graph:
find_code and code_context find the code a question names (BM25 over names, comments and docstrings, one step along
the import graph); impact says what a change to files reaches, inside its repository and in every repository that
depends on it, with the chain of imports and the tests, and whether each consumer gets the change now or only on its
next pin bump; dependents and import_path answer who depends on a repository and how one file reaches another;
workspace lists the repositories, their dependencies and what could not be followed.
Ids are repo/path and repo/path::Name. For find_code and code_context, put in the names the code may use as well as
the question's words (a function's, a class's, a module's, synonyms): word search finds what the code says."""


def build_server(root: Path) -> MCPServer:
    """The server for the workspace at `root`, with its six tools."""
    server = MCPServer(name="codegraph", instructions=INSTRUCTIONS)

    def opened() -> Workspace:
        return Workspace.open(root)

    @server.tool(
        description="The repositories, the dependencies between them, and what could not be followed.",
        annotations=READS,
    )
    def workspace() -> str:
        held = opened()
        return render.bounded(f"{render.repos(held)}\n\nFindings:\n{render.findings(held.findings)}")

    @server.tool(
        description="Who depends on a repository, by which pin, and how far behind each pin is.", annotations=READS
    )
    def dependents(repo: Annotated[str, Field(description="A repository's name, as `workspace` lists it")]) -> str:
        held = opened()
        found, undeclared = query.dependents(held, _known(held, repo))
        return render.bounded(render.dependents(repo, found, undeclared))

    @server.tool(
        description="What a change to files reaches, here and in every dependent repository, with tests.",
        annotations=READS,
    )
    def impact(
        repo: Annotated[str, Field(description="The changed repository's name")],
        paths: Annotated[list[str], Field(description="The changed files, by path in the repository")],
        symbols: Annotated[
            list[str] | None, Field(description="Changed definitions, as path::Name; none for all")
        ] = None,
        commit: Annotated[str, Field(description="The change's commit, where it is committed")] = "",
    ) -> str:
        held = opened()
        name = _known(held, repo)
        named = [one if one.startswith(f"{name}/") else f"{name}/{one}" for one in symbols or ()]
        return render.bounded(render.impact(query.impact(held, {name: paths}, symbols=named, commit=commit)))

    @server.tool(description="The chain of imports from one file or definition to another.", annotations=READS)
    def import_path(
        source: Annotated[str, Field(description="repo/path or repo/path::Name")],
        target: Annotated[str, Field(description="repo/path or repo/path::Name")],
    ) -> str:
        return render.path(source, target, query.path(opened(), source, target))

    @server.tool(description="The files and definitions a question names, best first.", annotations=READS)
    def find_code(
        question: Annotated[str, Field(description="The question, with the names the code may use")],
        limit: Annotated[int, Field(description="How many files", ge=1, le=50)] = 10,
    ) -> str:
        return render.bounded(render.hits(query.find(opened(), question, limit=limit)))

    @server.tool(
        description="The code a question names, as snippets with their lines and neighbours.", annotations=READS
    )
    def code_context(
        question: Annotated[str, Field(description="The question, with the names the code may use")],
        limit: Annotated[int, Field(description="How many files to take definitions from", ge=1, le=20)] = 8,
        budget: Annotated[int, Field(description="The most characters of code", ge=1_000, le=20_000)] = 12_000,
    ) -> str:
        entries, left = query.context(opened(), question, limit=limit, budget=budget)
        return render.bounded(render.context(entries, left))

    return server


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m codegraph_rag.mcp_server", description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, help="the folder that holds the repositories (default: as the CLI finds)")
    args = parser.parse_args(argv)
    build_server(workspace_root(args.root)).run("stdio")


def _known(workspace: Workspace, repo: str) -> str:
    if repo not in workspace.repos:
        raise ToolError(f"No repository {repo!r}; the workspace holds {', '.join(workspace.repos)}.")
    return repo


if __name__ == "__main__":
    main()
