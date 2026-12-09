"""The workspace's questions as the tools of an MCP server, over stdio: installed from git, never from PyPI, whose
`codegraph` is another author's (`pip install "codegraph-ast[mcp] @ git+https://github.com/emrecdr/codegraph"`), then
`python -m codegraph_rag.mcp_server --root <workspace>` (the owner's choice of 2026-12-08: the official SDK, at the
version the three repositories share, as an optional extra; never a server written by hand, as the protocol's
2026-07-28 revision dropped its handshake and a hand-written one would speak two protocols).

The workspace is the one the server was started for, and no tool names another: an agent misled by text it read could
otherwise point the server at any folder of the person's (adk-spec's MCP server, after its outside audit). Each call
reads the workspace again, from the cache where nothing changed (1.5 s for 20 repositories, measured), so an answer is
never older than the call. Eleven tools, each a few words for the agent to choose by (Anthropic's "Writing effective
tools for agents"); every answer is text, under 24,000 characters, saying what it left out."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Annotated

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from . import clones, query, render
from .cli import CALLERS_IN_TESTS, COPIES_IN_TESTS, TESTS, TRANSITIVE, workspace_root
from .workspace import Workspace

READS = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
INSTRUCTIONS = """\
Code search and change impact across the Python repositories of one workspace, from a deterministic code graph:
find_code and code_context find the code a question names (BM25 over names, comments and docstrings, one step along
the import graph); impact says what a change to files reaches, inside its repository and in every repository that
depends on it, with the chain of imports and the tests, and whether each consumer gets the change now or only on its
next pin bump, and, apart, the documents that name the changed code and the files its history says usually change
with it; dependents and import_path answer who depends on a repository and how one file reaches another;
connections lists every connection of a file, definition, folder or repository, typed, both ways and across
repositories (imports with the definition each takes, importers, tests, bases, subclasses, overrides, calls, callers,
uses); callers says who calls a definition, directly or on through its callers, each with its chain; impact given
changed definitions says, beside the files, the definitions that may run or use them; workspace lists the
repositories, their dependencies and what could not be followed; duplicates, duplicate_groups and similar_code give
copies of code and code like a definition, as leads with scores, never as links. Every answer says what it is at least
of: a call that resolves to no definition is counted there, and named like the definition asked of, listed as a
possible caller, never as a caller. Ids are repo/path and repo/path::Name."""


#: How the two search tools match, for the agent choosing its words (Anthropic's guidance on writing tools for agents:
#: say what a tool does with its input; the best-practice analysis of 0.3.2).
MATCHES = (
    "It matches words, not meaning: the words of the code's names (split at case and underscores), comments and "
    "docstrings, so give the names the code may use, and other words for the same thing."
)


def build_server(root: Path) -> MCPServer:
    """The server for the workspace at `root`, with its eleven tools."""
    server = MCPServer(name="codegraph", instructions=INSTRUCTIONS)
    held: list[Workspace] = []

    def opened() -> Workspace:
        """The workspace read now: the one held where every repository was read at the same commits."""
        # A manifest that does not parse is a tool error saying so (an outside review of 0.3.0, F3).
        workspace = _asked(Workspace.open, root, previous=held[0] if held else None)
        held[:] = [workspace]
        return workspace

    @server.tool(
        description="The repositories, the dependencies between them, and what could not be followed.",
        annotations=READS,
    )
    def workspace() -> str:
        workspace = opened()
        return render.bounded(f"{render.repos(workspace)}\n\nFindings:\n{render.findings(workspace.findings)}")

    @server.tool(
        description="Who depends on a repository, by which pin, and how far behind each pin is.", annotations=READS
    )
    def dependents(repo: Annotated[str, Field(description="A repository's name, as `workspace` lists it")]) -> str:
        found, undeclared = _asked(query.dependents, opened(), repo)
        return render.bounded(render.dependents(repo, found, undeclared))

    @server.tool(
        description="What a change to files reaches, here and in every dependent repository, with tests, and the "
        "documents that name the changed code; and, apart, the files its history says usually change with it."
        " Given changed definitions, also the definitions that may run or use them, with each chain and their"
        " tests, and the calls no graph resolves named like them, as possible callers: what runs the change, "
        "never the tests to run, which are the answer by file's (it holds 0.09-0.16 more of them, replayed on"
        " history). The answer is at least of the files not parsed, the imports that may go another way, and "
        "the calls no graph resolves elsewhere, counted.",
        annotations=READS,
    )
    def impact(
        repo: Annotated[str, Field(description="The changed repository's name")],
        paths: Annotated[list[str], Field(description="The changed files, by path in the repository", min_length=1)],
        symbols: Annotated[
            list[str] | None,
            Field(description="Changed definitions, as path::Name: adds the answer by definition; none for all"),
        ] = None,
        commit: Annotated[str, Field(description="The change's commit, where it is committed")] = "",
    ) -> str:
        changes = {repo: paths}
        found = _asked(query.impact, opened(), changes, symbols=symbols or (), commit=commit)
        return render.bounded(render.impact(found))

    @server.tool(description="The chain of imports from one file or definition to another.", annotations=READS)
    def import_path(
        source: Annotated[str, Field(description="repo/path or repo/path::Name")],
        target: Annotated[str, Field(description="repo/path or repo/path::Name")],
    ) -> str:
        return render.bounded(render.path(source, target, _asked(query.path, opened(), source, target)))

    @server.tool(
        description="Every connection of a file, a definition, a folder or a repository, typed, both ways and across "
        "repositories: what it imports and what imports it, with the definition each import takes; the tests that "
        "reach it; bases, subclasses and overrides; what it calls and uses and who calls and uses it; pins. At least: "
        "the calls no graph resolves are counted, in its code and named like it elsewhere, never edges.",
        annotations=READS,
    )
    def connections(
        id: Annotated[str, Field(description="repo/path, repo/path::Name, a folder as repo/path, or a repository")],
    ) -> str:
        return render.bounded(render.connections(_asked(query.connections, opened(), id)))

    @server.tool(
        description="Who calls a definition (or a file's, a folder's, a repository's definitions), across "
        "repositories, each caller with its chain of calls: directly, or on through the callers' callers. At least: "
        "the calls no graph resolves that are named like it are listed apart as possible callers, never as callers, "
        "those in files that do not reach it by imports counted.",
        annotations=READS,
    )
    def callers(
        id: Annotated[str, Field(description="repo/path::Name, repo/path, a folder as repo/path, or a repository")],
        transitive: Annotated[bool, Field(description=TRANSITIVE)] = False,
        tests: Annotated[bool, Field(description=CALLERS_IN_TESTS)] = False,
    ) -> str:
        found = _asked(query.callers, opened(), id, transitive=transitive, tests=tests)
        return render.bounded(render.callers(found))

    @server.tool(description=f"The files and definitions a question names, best first. {MATCHES}", annotations=READS)
    def find_code(
        question: Annotated[str, Field(description="The question, with the names the code may use")],
        limit: Annotated[int, Field(description="How many files", ge=1, le=50)] = 10,
        tests: Annotated[bool, Field(description=TESTS)] = False,
    ) -> str:
        return render.bounded(render.hits(query.find(opened(), question, limit=limit, tests=tests)))

    @server.tool(
        description=f"The code a question names, as snippets with their lines and neighbours. {MATCHES}",
        annotations=READS,
    )
    def code_context(
        question: Annotated[str, Field(description="The question, with the names the code may use")],
        limit: Annotated[int, Field(description="How many files to take definitions from", ge=1, le=20)] = 8,
        budget: Annotated[int, Field(description="The most characters of code", ge=1_000, le=20_000)] = 12_000,
        tests: Annotated[bool, Field(description=TESTS)] = False,
    ) -> str:
        entries, left = query.context(opened(), question, limit=limit, budget=budget, tests=tests)
        return render.bounded(render.context(entries, left))

    _clone_tools(server, opened)
    return server


def _clone_tools(server: MCPServer, opened: Callable[[], Workspace]) -> None:
    """The questions of copies and of similar code (`clones.py`)."""

    @server.tool(
        description="The copies of a definition's, a file's or a folder's code across the workspace: exact, renamed "
        "or near, each with its score, a file or folder rolled up per other file or folder.",
        annotations=READS,
    )
    def duplicates(
        target: Annotated[str, Field(description="repo/path::Name, repo/path, or a folder: repo/folder or repo")],
        tests: Annotated[bool, Field(description=COPIES_IN_TESTS)] = False,
    ) -> str:
        return render.bounded(render.duplicates(_asked(clones.duplicates, opened(), target, tests=tests)))

    @server.tool(
        description="Every group of exact and of renamed copies in the workspace, the largest code first.",
        annotations=READS,
    )
    def duplicate_groups(tests: Annotated[bool, Field(description=COPIES_IN_TESTS)] = False) -> str:
        return render.bounded(render.groups(clones.duplicate_groups(opened(), tests=tests)))

    @server.tool(
        description="The definitions like one, ranked by the words of names and docstrings fused with the imports "
        "both use, with scores: leads to read, never links.",
        annotations=READS,
    )
    def similar_code(
        definition: Annotated[str, Field(description="repo/path::Name")],
        limit: Annotated[int, Field(description="How many leads", ge=1, le=50)] = 10,
        tests: Annotated[bool, Field(description=COPIES_IN_TESTS)] = False,
    ) -> str:
        leads = _asked(clones.similar, opened(), definition, limit=limit, tests=tests)
        return render.bounded(render.similar(definition, leads))


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m codegraph_rag.mcp_server", description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, help="the folder that holds the repositories (default: as the CLI finds)")
    args = parser.parse_args(argv)
    build_server(workspace_root(args.root)).run("stdio")


def _asked[**P, T](question: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """A query's answer; a question asked wrongly (a repository not in the workspace) a tool error the agent reads,
    never a crash."""
    try:
        return question(*args, **kwargs)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


if __name__ == "__main__":
    main()
