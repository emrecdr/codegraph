"""The workspace's questions as the tools of an MCP server, over stdio: installed from git, never from PyPI, whose
`codegraph` is another author's (`pip install "codegraph-ast[mcp] @ git+https://github.com/emrecdr/codegraph"`), then
`python -m codegraph_rag.mcp_server --root <workspace>`, or its console script `codegraph-mcp --root <workspace>`,
which `uvx --from "codegraph-ast[mcp] @ git+..."` runs with no environment to manage (the owner's choice of
2026-12-08: the official SDK, at the version the three repositories share, as an optional extra; never a server
written by hand, as the protocol's 2026-07-28 revision dropped its handshake and a hand-written one would speak two
protocols).

The workspace is the one the server was started for, and no tool names another: an agent misled by text it read could
otherwise point the server at any folder of the person's (adk-spec's MCP server, after its outside audit). Each call
reads the workspace again, from the cache where nothing changed (1.5 s for 20 repositories, measured), so an answer is
never older than the call; calls that come together share one open (`workspace.Opener`), as each tool runs on a
worker thread and Claude Code sends read-only tools in parallel. Its tools are each a few words for the agent to
choose by (Anthropic's "Writing effective tools for agents"), the first of them the words an agent looks for its tools
by (`INSTRUCTIONS`); every answer is text alone (`_TextServer`), under `render.LIMIT` characters, saying what it left
out, each list of it cut on its own and paged with `limit` and `offset` (the audit of 0.4.0: "ask a narrower question"
could not be followed)."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Annotated, Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import Icon, ToolAnnotations
from pydantic import Field, WithJsonSchema

from . import clones, discover, query, render
from .cli import (
    BUDGET_LEAST,
    BUDGET_MOST,
    BUMP,
    BUMP_DEPENDENCY,
    CALLEES_IN_TESTS,
    CALLEES_TRANSITIVE,
    CALLERS_IN_TESTS,
    CONTEXT_MOST,
    COPIES_IN_TESTS,
    DEPTH_MOST,
    DETAILED,
    DIFF,
    FIND_MOST,
    ITSELF,
    LIMIT,
    LINES_MOST,
    MAX_DEPTH,
    OFFSET,
    OFFSET_MOST,
    SIMILAR_MOST,
    TESTS,
    TRANSITIVE,
    USAGE,
    WITHIN,
    itself_a_repository,
    program,
    workspace_root,
)
from .workspace import Opener, Workspace

READS = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
#: The parameters several tools take, each typed once, with the bounds the command line shares (`cli`).
Lines = Annotated[int | None, Field(description=LIMIT, ge=1, le=LINES_MOST)]
Offset = Annotated[int, Field(description=OFFSET, ge=0, le=OFFSET_MOST)]
Detailed = Annotated[bool, Field(description=DETAILED)]
MaxDepth = Annotated[int | None, Field(description=MAX_DEPTH, ge=1, le=DEPTH_MOST)]
Id = Annotated[
    str, Field(description="repo/path::Name, repo/path, a folder as repo/path, or a repository; find_code gives ids")
]
#: A group of `connections`, an enum in the schema made from the one tuple of names `query` keeps: as a string, the
#: names were in the description alone, and an agent learned them from the error a wrong one gave (the principal audit
#: of 2026-12-15, validated). A `Literal` made from the tuple is no type a checker reads (pyrefly: `invalid-literal`),
#: so the schema is given, and a name not there is still `query`'s to refuse, naming them; the command's `--group`
#: takes the same tuple as its choices.
GroupName = Annotated[str, WithJsonSchema({"type": "string", "enum": list(query.GROUP_NAMES)})]
#: What the server says to the agent, kept whole by Claude Code under 4,096 characters (a test holds the bound): when
#: to use its tools, in the words an agent looks for them by ("reference", "usage", "affected", "breaking", "before"),
#: none of which it said, and how they differ from a language server's (the read-only audit of 2026-12-23).
INSTRUCTIONS = """\
Code search, references and change impact across the Python repositories of one workspace, from a deterministic code
graph. Read-only.

When to use it:
- Before changing, renaming or removing a Python function, class or method: callers lists its references and usages
(who calls it, who reads it as a value), and impact the affected code, the tests to run and the documents that name it,
so a breaking change is found before it lands.
- Before a commit or a review: impact_of_diff reads git's diff (the uncommitted work, or a range of commits) and answers
as impact, by the definitions the changed lines touch, with the tests to run.
- Before bumping a pin, or before changing an API other repositories read: pin_bump says what the next bump of a
consumer's git pin breaks in its code, each break with its file and line.
- For any question across repositories: who depends on a repository and by which pin (dependents), how one file
reaches another (import_path), every connection of a file, definition, folder or repository (connections).
- Start with find_code to get ids, repo/path and repo/path::Name, then ask the other tools by id.

Unlike a language server's references, the answers cross the workspace's repositories and their pins (whether a
consumer gets a change now or only on its next pin bump), and each counts what it could not resolve.

The tools: find_code and code_context find the code a question names (BM25 over names, comments and docstrings, one
step along the import graph); impact says what a change to files reaches, inside its repository and in every repository
that depends on it, with the chain of imports and the tests, and, apart, the documents that name the changed code and
the files its history says usually change with it; connections lists every connection typed, both ways and across
repositories (imports with the definition each takes, importers, tests, bases, subclasses, overrides, calls, callers,
uses); callers says who calls a definition, directly or on through its callers, each with its chain, and apart who reads
it as a value; callees says what it calls, directly or on down; impact given changed definitions says, beside the files,
the definitions that may run or use them and the methods overriding them; pin_bump says what the next bump of a
consumer's git pin breaks in its code (breaking changes, each with its file and line); workspace lists the repositories,
their dependencies and what could not be followed; duplicates, duplicate_groups and similar_code give copies of code and
code like a definition, as leads with scores, never as links.
Every answer says what it is at least of: a call that resolves to no definition is counted there, and named like the
definition asked of, listed as a possible caller, never as a caller. Each list of an answer shows its first lines and
counts the rest: ask again with offset (and limit) for more, or narrow the question (max_depth, groups, within)."""


#: How the two search tools match, for the agent choosing its words (Anthropic's guidance on writing tools for agents:
#: say what a tool does with its input; the best-practice analysis of 0.3.2).
MATCHES = (
    "It matches words, not meaning: the words of the code's names (split at case and underscores), comments and "
    "docstrings, so give the names the code may use, and other words for the same thing."
)


class _TextServer(MCPServer):
    """The SDK's server, every tool registered with structured output off: a tool that returns `str` would otherwise
    publish `outputSchema {result: string}` and send its text twice, as `structuredContent` too (the audit of 0.4.0:
    every answer doubled, and nothing a machine could read in the copy). The SDK's own switch, `structured_output`,
    turned off here once, so a tool added later answers in text alone too."""

    def tool[F: Callable[..., Any]](
        self,
        name: str | None = None,
        title: str | None = None,
        description: str | None = None,
        annotations: ToolAnnotations | None = None,
        icons: list[Icon] | None = None,
        meta: dict[str, Any] | None = None,
        structured_output: bool | None = False,
    ) -> Callable[[F], F]:
        return super().tool(name, title, description, annotations, icons, meta, structured_output)


def build_server(root: Path) -> MCPServer:
    """The server for the workspace at `root`, with its read-only tools."""
    server = _TextServer(name="codegraph", instructions=INSTRUCTIONS)
    opener = Opener(root)

    def opened() -> Workspace:
        """The workspace read since the call came: the one held where every repository was read at the same labels,
        one open shared by the calls that come together (`Opener`; the audit of 0.4.0: six first calls at once each
        opened it, 16.2 s and 1.7 GB on twelve repositories, against 7.0 s and 0.83 GB one after another)."""
        # A manifest that does not parse is a tool error saying so (an outside review of 0.3.0, F3).
        return _asked(opener)

    @server.tool(
        description="The repositories, the dependencies between them, and what could not be followed.",
        annotations=READS,
    )
    def workspace() -> str:
        workspace = opened()
        return render.bounded(f"{render.repos(workspace)}\n\nFindings:\n{render.findings(workspace)}")

    @server.tool(
        description="Who depends on a repository, by which pin, and how far behind each pin is.", annotations=READS
    )
    def dependents(repo: Annotated[str, Field(description="A repository's name, as `workspace` lists it")]) -> str:
        found, undeclared = _asked(query.dependents, opened(), repo)
        return render.bounded(render.dependents(repo, found, undeclared))

    @server.tool(
        description="Affected code and tests of a change, before it lands: what a change to files reaches, here and "
        "in every dependent repository, with the tests to run first, and the documents that name the changed code; "
        "and, apart, the files its history says usually change with it. Given changed definitions, also the "
        "definitions that may run or use them, with each chain and their tests, the calls no graph resolves named like "
        "them, as possible callers, and the methods overriding a changed one, which a dispatching call may run "
        "instead: what runs the change, never the tests to run, which are the answer by file's. The answer is at least "
        "of the files not parsed, the imports that may go another way, the imports read as outside that a file here "
        "would answer (a lead to configure), and the calls no graph resolves elsewhere, counted.",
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
        limit: Lines = None,
        offset: Offset = 0,
        detailed: Detailed = False,
    ) -> str:
        changes = {repo: paths}
        found = _asked(query.impact, opened(), changes, symbols=symbols or (), commit=commit)
        return render.fitted(lambda page: render.impact(found, page), limit, offset, detailed)

    @server.tool(description="The chain of imports from one file or definition to another.", annotations=READS)
    def import_path(
        source: Annotated[str, Field(description="repo/path or repo/path::Name")],
        target: Annotated[str, Field(description="repo/path or repo/path::Name")],
    ) -> str:
        return render.bounded(render.path(source, target, _asked(query.path, opened(), source, target)))

    @server.tool(
        description="References, usages and dependencies of a file, a definition, a folder or a repository, both "
        "ways: every connection, typed and across repositories: what it imports and what imports it, with the "
        "definition each import takes; the tests that reach it; bases, subclasses and overrides; what it calls and "
        "uses and who calls and uses it; pins. At least: the calls no graph resolves are counted, in its code and "
        "named like it elsewhere, never edges.",
        annotations=READS,
    )
    def connections(
        id: Annotated[str, Field(description="repo/path, repo/path::Name, a folder as repo/path, or a repository")],
        groups: Annotated[
            list[GroupName] | None, Field(description="The groups to answer; every group where none is named")
        ] = None,
        limit: Lines = None,
        offset: Offset = 0,
    ) -> str:
        found = _asked(query.connections, opened(), id, groups=groups)
        return render.fitted(lambda page: render.connections(found, page), limit, offset)

    @server.tool(
        description="References and usages of a definition: who calls it (or a file's, a folder's, a repository's "
        "definitions), across repositories, nearest first, each caller with the call that makes it one: directly, or "
        "on through the callers' callers; apart, the code that reads it, not called (passed on, kept, compared or "
        "patched). At least: the calls no graph resolves that are named like it are listed apart as possible callers, "
        "never as callers, those in files that do not reach it by imports counted.",
        annotations=READS,
    )
    def callers(
        id: Id,
        transitive: Annotated[bool, Field(description=TRANSITIVE)] = False,
        tests: Annotated[bool, Field(description=CALLERS_IN_TESTS)] = False,
        max_depth: MaxDepth = None,
        limit: Lines = None,
        offset: Offset = 0,
        detailed: Detailed = False,
    ) -> str:
        found = _asked(query.callers, opened(), id, transitive=transitive, tests=tests, max_depth=max_depth)
        return render.fitted(lambda page: render.callers(found, page), limit, offset, detailed)

    @server.tool(description=f"The files and definitions a question names, best first. {MATCHES}", annotations=READS)
    def find_code(
        question: Annotated[str, Field(description="The question, with the names the code may use")],
        limit: Annotated[int, Field(description="How many files", ge=1, le=FIND_MOST)] = 10,
        tests: Annotated[bool, Field(description=TESTS)] = False,
    ) -> str:
        workspace = opened()
        return render.bounded(render.hits(query.find(workspace, question, limit=limit, tests=tests), workspace))

    @server.tool(
        description=f"The code a question names, as snippets with their lines and neighbours. {MATCHES}",
        annotations=READS,
    )
    def code_context(
        question: Annotated[str, Field(description="The question, with the names the code may use")],
        limit: Annotated[int, Field(description="How many files to take definitions from", ge=1, le=CONTEXT_MOST)] = 8,
        budget: Annotated[
            int, Field(description="The most characters of code", ge=BUDGET_LEAST, le=BUDGET_MOST)
        ] = 12_000,
        tests: Annotated[bool, Field(description=TESTS)] = False,
    ) -> str:
        workspace = opened()
        entries, left = query.context(workspace, question, limit=limit, budget=budget, tests=tests)
        return render.bounded(render.context(entries, left, workspace))

    _callees_tool(server, opened)
    _diff_tool(server, opened)
    _bump_tool(server, opened)
    _clone_tools(server, opened)
    return server


def _callees_tool(server: MCPServer, opened: Callable[[], Workspace]) -> None:
    """What a definition calls (`query.callees`): the audit of 0.4.0 found no tool for it past `connections`' one
    step."""

    @server.tool(
        description="Outgoing calls, the usages a definition makes: what its code calls (or a file's, a folder's, a "
        "repository's), across repositories, nearest first, each callee with the call that reaches it: directly, or "
        "on down through what they call. A call of a class runs its __init__; a dispatching call is said so, and each "
        "override it may run is a callee. At least: the calls no graph resolves in the code read are counted, never "
        "callees.",
        annotations=READS,
    )
    def callees(
        id: Id,
        transitive: Annotated[bool, Field(description=CALLEES_TRANSITIVE)] = False,
        tests: Annotated[bool, Field(description=CALLEES_IN_TESTS)] = False,
        max_depth: MaxDepth = None,
        limit: Lines = None,
        offset: Offset = 0,
        detailed: Detailed = False,
    ) -> str:
        found = _asked(query.callees, opened(), id, transitive=transitive, tests=tests, max_depth=max_depth)
        return render.fitted(lambda page: render.callees(found, page), limit, offset, detailed)


def _diff_tool(server: MCPServer, opened: Callable[[], Workspace]) -> None:
    """`impact` read from git's diff (`query.impact_of_diff`), apart from `build_server`, as the clone tools are."""

    @server.tool(
        description="What a change reaches, as impact answers, read from git's diff of a repository: by default the "
        "uncommitted work against HEAD, staged or not, untracked files as added; given a revision, the work against "
        "it; given A..B, the commits after A up to B, with whether each consumer's git pin holds B. Each changed line "
        "of code maps to the innermost definitions holding it, which narrow the answer; a file changed outside its "
        "definitions, added, renamed or binary is followed whole. At least: each file it does not follow is said "
        "(deleted, not Python, or only comments, blank lines or its mode changed), with what impact is at least of.",
        annotations=READS,
    )
    def impact_of_diff(
        repo: Annotated[str, Field(description="The changed repository's name")],
        base: Annotated[str, Field(description=DIFF)] = "HEAD",
        limit: Lines = None,
        offset: Offset = 0,
        detailed: Detailed = False,
    ) -> str:
        found = _asked(query.impact_of_diff, opened(), repo, base)
        return render.fitted(lambda page: render.diff(found, page), limit, offset, detailed)


def _bump_tool(server: MCPServer, opened: Callable[[], Workspace]) -> None:
    """What the next bump of a consumer's git pins breaks in its code (`query.bump`): before a change to the API
    adk-spec and adk-review read, the owner told both on the messageboard by hand (the read-only audit of
    2026-12-23). Its description starts with the words an agent searches by."""

    @server.tool(
        description=f"Breaking changes on the next pin bump: {BUMP}. Read by codegraph's diff of the consumer's graph "
        "with the dependency at the pinned commit (from git) and as it is now, uncommitted work too: uses and imports "
        "of what the bump removes, calls whose arguments no longer fit, imports of a name no longer bound; apart, "
        "leads that may break. A pin by a folder, an index or a URL is not checked, and a pinned commit this clone "
        "lacks is said, never guessed. At least: the files not parsed, at the pin and now.",
        annotations=READS,
    )
    def pin_bump(
        consumer: Annotated[str, Field(description="The consumer repository's name, as `workspace` lists it")],
        dependency: Annotated[str | None, Field(description=BUMP_DEPENDENCY)] = None,
        limit: Lines = None,
        offset: Offset = 0,
    ) -> str:
        found = _asked(query.bump, opened(), consumer, dependency)
        return render.fitted(lambda page: render.bump(found, page), limit, offset)


def _clone_tools(server: MCPServer, opened: Callable[[], Workspace]) -> None:
    """The questions of copies and of similar code (`clones.py`)."""

    @server.tool(
        description="The copies of a definition's, a file's or a folder's code across the workspace: exact, renamed "
        "or near, each with its score, a file or folder rolled up per other file or folder. At least: the files not "
        "parsed, whose code is compared with none.",
        annotations=READS,
    )
    def duplicates(
        target: Annotated[str, Field(description="repo/path::Name, repo/path, or a folder: repo/folder or repo")],
        tests: Annotated[bool, Field(description=COPIES_IN_TESTS)] = False,
        limit: Lines = None,
        offset: Offset = 0,
    ) -> str:
        found = _asked(clones.duplicates, opened(), target, tests=tests)
        return render.fitted(lambda page: render.duplicates(found, page), limit, offset)

    @server.tool(
        description="Every group of exact and of renamed copies in the workspace, the largest code first; within a "
        "repository, folder or file, those with a member there. At least: the files not parsed, whose code is "
        "compared with none.",
        annotations=READS,
    )
    def duplicate_groups(
        tests: Annotated[bool, Field(description=COPIES_IN_TESTS)] = False,
        within: Annotated[str, Field(description=WITHIN)] = "",
        limit: Lines = None,
        offset: Offset = 0,
    ) -> str:
        found = _asked(clones.duplicate_groups, opened(), tests=tests, within=within)
        return render.fitted(lambda page: render.groups(found, page), limit, offset)

    @server.tool(
        description="The definitions like one, ranked by the words of names and docstrings fused with the imports "
        "both use, with scores: leads to read, never links.",
        annotations=READS,
    )
    def similar_code(
        definition: Annotated[str, Field(description="repo/path::Name")],
        limit: Annotated[int, Field(description="How many leads", ge=1, le=SIMILAR_MOST)] = 10,
        tests: Annotated[bool, Field(description=COPIES_IN_TESTS)] = False,
    ) -> str:
        leads = _asked(clones.similar, opened(), definition, limit=limit, tests=tests)
        return render.bounded(render.similar(definition, leads))


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog=program("codegraph-mcp", "codegraph_rag.mcp_server"), description=__doc__.splitlines()[0]
    )
    parser.add_argument("--root", type=Path, help="the folder that holds the repositories (default: as the CLI finds)")
    args = parser.parse_args(argv)
    root = workspace_root(args.root)
    if itself_a_repository(root) and not _holds_repositories(root):
        # Refused at the start, on stderr, where a client shows why a server failed: started, every tool answered as
        # if the code held no match (the read-only audit of 2026-12-23), and no tool may name another folder.
        print(f"codegraph-mcp: {ITSELF.format(root=root)}", file=sys.stderr)
        raise SystemExit(USAGE)
    build_server(root).run("stdio")


def _holds_repositories(root: Path) -> bool:
    """Whether discovery finds a repository in the workspace, its child folders and its manifest's entries, without
    reading one (`discover.members`); a workspace it refuses (a manifest that does not parse) is left to each tool's
    error, which says why, as before."""
    try:
        return bool(discover.members(root)[0])
    except ValueError:
        return True


def _asked[**P, T](question: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """A query's answer; a question asked wrongly (a repository not in the workspace) a tool error the agent reads,
    never a crash."""
    try:
        return question(*args, **kwargs)
    except ValueError as exc:
        raise ToolError(str(exc)) from exc


if __name__ == "__main__":
    main()
