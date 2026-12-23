"""`python -m codegraph_rag`, or its console script `codegraph-rag`: the workspace's questions from a terminal, or
from an agent's shell (the owner's choice of 2026-12-08: a command line beside the Python API, standard library only,
and an MCP server as an optional extra).

The workspace is the folder given with `-C`; else, run from inside a repository, the folder that holds it (it and its
siblings); else the current folder. Answers are written as UTF-8, whatever the shell's own encoding."""

from __future__ import annotations

import argparse
import io
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from . import clones, discover, query, render
from .workspace import Workspace, unwritten_since

#: Exit codes: an answer; a question with no answer (no chain of imports); a question asked wrongly.
DONE, NONE, USAGE = 0, 1, 2


#: What `--tests` and the MCP tools' `tests` do, in one wording. It says when to set it: asked "which test checks
#: that ...", the test was in the top 10 for none of 180 questions without it, and first for 0.88 with it
#: (`.github/skills/rag-benchmark`, 2026-12-08).
TESTS = (
    "rank tests as code: without it a test ranks after the code that matches, so set it when asking which test "
    "checks something"
)


#: What `--tests` does for the questions of copies, and the MCP tools' `tests`.
COPIES_IN_TESTS = "count the tests' code too: without it, code in tests is left out"
#: What `callers`' `--transitive` and `--tests` do, the command's and the MCP tool's.
TRANSITIVE = "who calls the callers too, and on, each with its chain of calls"
CALLERS_IN_TESTS = "list the tests that call it too: without it, a test's call is left out, as `connections` leaves it"
#: What `callees`' `--transitive` and `--tests` do, the command's and the MCP tool's.
CALLEES_TRANSITIVE = "what the callees call too, and on, each with its chain of calls"
CALLEES_IN_TESTS = "read the tests' code too: without it, a callee in a test a runner collects is left out"
#: What the options that narrow an answer do, the command's and the MCP tools' (the audit of 0.4.0: an answer cut at
#: its limit said "ask a narrower question", and no question took a limit, an offset, a depth or a scope).
LIMIT = (
    "how many lines each list of the answer shows, the rest counted (page with offset); unset, the first "
    f"{render.LINES}, or fewer where the whole answer would not fit otherwise"
)
OFFSET = "how many lines of each list to skip, to page past those an answer left out"
DETAILED = "each chain whole, every step, where a line otherwise gives the one step that reaches what it lists"
MAX_DEPTH = "how many calls away at most: walks on to that depth, transitive or not"
GROUPS = "the groups to answer, by name (repeat); every group where none is named"
WITHIN = "a repository, folder (repo/folder) or file: only the groups with a member there"

#: The bounds the command line shares with the MCP schema, so the two refuse alike: `find --limit 0` answered "Nothing
#: found" with exit 0 where the MCP tool refuses it (the audit of 0.4.0).
FIND_MOST, CONTEXT_MOST, SIMILAR_MOST = 50, 20, 50
BUDGET_LEAST, BUDGET_MOST = 1_000, 20_000
LINES_MOST, OFFSET_MOST, DEPTH_MOST = 500, 1_000_000, 100
#: What `impact`'s `--diff` and the MCP tool `impact_of_diff`'s `base` take, in one wording.
DIFF = (
    "read the change from git's diff: HEAD (given nothing) for the uncommitted work, staged or not, untracked files "
    "as added; another revision to compare the work with; or A..B for the commits after A up to B"
)

#: What `bump` and the MCP tool `pin_bump` answer, first in the words an agent searches by, and what their dependency
#: names, in one wording (the simplify pass of 0.5.4: the first words were copied beside it, in each).
BUMP = (
    "breaking changes on the next pin bump: what bumping a consumer's git pins to each workspace repository as it is "
    "now breaks in the consumer's code, each with its file and line"
)
BUMP_DEPENDENCY = "the dependency whose pin to check; every pin the consumer holds where none is given"


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # cp1252 on Windows through a pipe raised UnicodeEncodeError (round 2)
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = _parser().parse_args(argv)
    try:
        workspace = Workspace.open(workspace_root(args.workspace), use_cache=not args.no_cache)
        if not workspace.repos:  # "0 repositories" alone left the cause unsaid (the audit of 0.4.0)
            print(f"codegraph_rag: {render.none_read(workspace)}{_elsewhere(workspace)}", file=sys.stderr)
        value, text, code = answer(workspace, args)
    except ValueError as exc:  # a manifest that does not parse, a folder that is a repository, a repository not there
        print(f"codegraph_rag: {exc}", file=sys.stderr)
        return USAGE
    print(render.as_json(value) if args.json else render.bounded(text))
    for one in unwritten_since(workspace):  # a cache the question could not write, which no open of it says
        print(f"codegraph_rag: {one.kind}: {render.said(one)}", file=sys.stderr)
    return code


#: How the extra `[mcp]` is installed, as README's install line writes it.
INSTALL_MCP = 'pip install "codegraph-ast[mcp] @ git+https://github.com/emrecdr/codegraph"'
#: The top-level modules of this distribution: an import of one that fails is a defect of ours, never the extra's.
_OURS = frozenset({"codegraph", "codegraph_rag"})


def serve(argv: Sequence[str] | None = None) -> None:
    """`codegraph-mcp`, the MCP server's console script: `mcp_server.main`, where the extra `[mcp]` is installed. The
    script is installed without it too, and run so it failed with a traceback, ModuleNotFoundError from the server's
    imports (the read-only audit of 2026-12-23, P2): said in a line on stderr, with how to install it, exit 2. Any
    module the import misses is the extra's, a dependency of its modules too (review round 2 of 0.5.5: pydantic_core,
    anyio, starlette or httpx missing raised a traceback, as `mcp` and `pydantic` alone were told), but one of ours,
    raised as it is."""
    try:
        from .mcp_server import main as served  # the extra's modules: imported only to serve
    except ImportError as exc:
        if (exc.name or "").partition(".")[0] in _OURS:
            raise
        print(f"codegraph-mcp: {exc}: install the extra: {INSTALL_MCP}", file=sys.stderr)
        raise SystemExit(USAGE) from None
    served(argv)


def _elsewhere(workspace: Workspace) -> str:
    """The advice to give another folder, where a workspace holds no repository: only where nothing was found below it.
    Where its findings say what was left out, the folder holds repositories, and the advice was false (review round 1
    of 0.5.4: a repository whose Python files are all named so an answer cannot print them)."""
    return "" if workspace.findings else "; pass -C <folder>"


def workspace_root(given: Path | None) -> Path:
    """The workspace: the folder given; else, in a repository, the folder that holds it, unless the current folder
    holds repositories itself below a larger working tree's top (a home folder kept in git: the code review of 0.3.0,
    round 2); else the current folder. The repository is asked first: a submodule's `.git` at its top made the
    repository the workspace (round 1)."""
    if given is not None:
        return given.resolve()
    here = Path.cwd().resolve()
    top = discover.git(here, "rev-parse", "--show-toplevel")
    if not top:
        return here
    top_path = Path(top.strip()).resolve()
    holds = any((child / ".git").exists() for child in here.iterdir() if child.is_dir())
    return here if top_path != here and holds else top_path.parent


def answer(workspace: Workspace, args: argparse.Namespace) -> tuple[object, str, int]:
    """The answer to the command `args` names: as records, as text, and the exit code."""
    match args.command:
        case "repos":
            return workspace.repos, render.repos(workspace), DONE
        case "dependents" | "bump":
            return _pin_answer(workspace, args)
        case "impact":
            return _impact_answer(workspace, args)
        case "connections":
            joined = query.connections(workspace, args.id, groups=args.group)
            return joined, _paged(args, lambda page: render.connections(joined, page)), DONE
        case "callers" | "callees":
            return _call_answer(workspace, args)
        case "path":
            steps = query.path(workspace, args.source, args.target)
            return steps, render.path(args.source, args.target, steps), DONE if steps is not None else NONE
        case "find":
            hits = query.find(workspace, " ".join(args.text), limit=args.limit, tests=args.tests)
            return hits, render.hits(hits, workspace), DONE
        case "context":
            text = " ".join(args.text)
            entries, left = query.context(workspace, text, limit=args.limit, budget=args.budget, tests=args.tests)
            return {"entries": entries, "left_out": left}, render.context(entries, left, workspace), DONE
        case "duplicates" | "similar" | "duplicate-groups":
            return _clone_answer(workspace, args)
        case _:
            return workspace.findings, render.findings(workspace), DONE


def _paged(args: argparse.Namespace, answer: Callable[[render.Page], str]) -> str:
    """The answer's text, each list paged as the command's options ask: with no `--limit`, fewer lines where the
    answer would not fit otherwise (`render.fitted`)."""
    return render.fitted(answer, args.limit, args.offset, getattr(args, "detailed", False))


def _pin_answer(workspace: Workspace, args: argparse.Namespace) -> tuple[object, str, int]:
    """The questions of pins, apart from `answer` (its branches passed the limit once `bump` joined): who depends on a
    repository, and what the next bump of a consumer's pins breaks."""
    if args.command == "bump":
        found = query.bump(workspace, args.consumer, args.dependency)
        return found, _paged(args, lambda page: render.bump(found, page)), DONE
    held, undeclared = query.dependents(workspace, args.repo)
    return {"dependents": held, "undeclared": undeclared}, render.dependents(args.repo, held, undeclared), DONE


def _call_answer(workspace: Workspace, args: argparse.Namespace) -> tuple[object, str, int]:
    """Who calls a definition, or what it calls, apart from `answer` (its branches pass the limit with both)."""
    if args.command == "callers":
        found = query.callers(
            workspace, args.id, transitive=args.transitive, tests=args.tests, max_depth=args.max_depth
        )
        return found, _paged(args, lambda page: render.callers(found, page)), DONE
    reached = query.callees(workspace, args.id, transitive=args.transitive, tests=args.tests, max_depth=args.max_depth)
    return reached, _paged(args, lambda page: render.callees(reached, page)), DONE


def _impact_answer(workspace: Workspace, args: argparse.Namespace) -> tuple[object, str, int]:
    """`impact` of the files given, or of git's diff (`--diff`), which gives the files, the definitions and, for a
    range, the commit: the two ways are never mixed. Either is paged alike (`_paged`)."""
    if args.diff is None:
        if not args.paths:
            raise ValueError("give the changed files, by path in the repository, or --diff to read them from git")
        found = query.impact(workspace, {args.repo: args.paths}, symbols=args.symbol, commit=args.commit)
        return found, _paged(args, lambda page: render.impact(found, page)), DONE
    if args.paths or args.symbol or args.commit:
        raise ValueError("give the changed files or --diff, not both: --diff reads files, definitions and commit")
    read = query.impact_of_diff(workspace, args.repo, args.diff)
    return read, _paged(args, lambda page: render.diff(read, page)), DONE


def _clone_answer(workspace: Workspace, args: argparse.Namespace) -> tuple[object, str, int]:
    """The copies a clone command asks for, apart from `answer` (its branches passed the limit once both the
    connections and the clones commands joined)."""
    match args.command:
        case "duplicates":
            found = clones.duplicates(workspace, args.target, tests=args.tests)
            return found, _paged(args, lambda page: render.duplicates(found, page)), DONE
        case "similar":
            leads = clones.similar(workspace, args.definition, limit=args.limit, tests=args.tests)
            return leads, render.similar(args.definition, leads), DONE
        case _:
            groups = clones.duplicate_groups(workspace, tests=args.tests, within=args.within)
            return groups, _paged(args, lambda page: render.groups(groups, page)), DONE


def program(script: str, module: str) -> str:
    """The name a usage line gives: the console script's where the process runs as one (`codegraph-rag`, Windows'
    `codegraph-rag.exe` alike), else `python -m` and the module, as a checkout with no scripts installed runs it."""
    return script if Path(sys.argv[0]).stem == script else f"python -m {module}"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=program("codegraph-rag", "codegraph_rag"),
        description="Questions about several repositories' Python code: who depends on what, what a change reaches, "
        "what the next pin bump breaks, how one file reaches another, every connection of a file or a definition, who "
        "calls a definition and what it calls, where a question's answer is in the code, and the copies of code and "
        "code like a definition.",
    )
    _common(parser)
    commands = parser.add_subparsers(dest="command", required=True)
    _command(commands, "repos", "the repositories, what each exports, and the dependencies between them")
    dependents = _command(commands, "dependents", "who depends on a repository, and how far behind its pins are")
    dependents.add_argument("repo", help="a repository's name, as repos lists it")
    impact = _command(
        commands,
        "impact",
        "what a change to files in a repository reaches, here and elsewhere, and the documents naming it",
    )
    impact.add_argument("repo", help="the changed repository's name, as repos lists it")
    impact.add_argument("paths", nargs="*", help="the changed files, by path in the repository (or --diff)")
    impact.add_argument(
        "--symbol",
        action="append",
        default=[],
        help="a changed definition, path::Name (repeat): adds the answer by definition, what may run or use it",
    )
    impact.add_argument("--commit", default="", help="the change's commit, to tell whether each pin holds it")
    _paging(impact, detailed=True)
    impact.add_argument("--diff", nargs="?", const="HEAD", metavar="REV", help=DIFF)
    bumped = _command(commands, "bump", BUMP)
    bumped.add_argument("consumer", help="the consumer repository's name, as repos lists it")
    bumped.add_argument("dependency", nargs="?", help=BUMP_DEPENDENCY)
    _paging(bumped, detailed=False)
    path = _command(commands, "path", "the chain of imports from one file (or definition) to another")
    path.add_argument("source", help="repo/path, or repo/path::Name")
    path.add_argument("target", help="repo/path, or repo/path::Name")
    joined = _command(
        commands,
        "connections",
        "every connection of a file, definition, folder or repository, typed, both ways: its calls among them",
    )
    joined.add_argument("id", help="repo/path, repo/path::Name, a folder as repo/path, or a repository's name")
    names = query.GROUP_NAMES
    joined.add_argument(
        "--group", action="append", choices=names, metavar="GROUP", help=f"{GROUPS}: {', '.join(names)}"
    )
    _paging(joined, detailed=False)
    _call_commands(commands)
    find = _command(commands, "find", "the files and definitions a question names, best first")
    find.add_argument("text", nargs="+")
    find.add_argument("--limit", type=_between(1, FIND_MOST), default=10, help="how many files")
    find.add_argument("--tests", action="store_true", help=TESTS)
    context = _command(commands, "context", "the code a question names, as snippets for a model")
    context.add_argument("text", nargs="+")
    context.add_argument(
        "--limit", type=_between(1, CONTEXT_MOST), default=8, help="how many files to take definitions from"
    )
    context.add_argument(
        "--budget", type=_between(BUDGET_LEAST, BUDGET_MOST), default=12_000, help="the most characters of code"
    )
    context.add_argument("--tests", action="store_true", help=TESTS)
    _command(
        commands,
        "findings",
        "what could not be followed: undeclared imports, skipped copies, oversized caches, imports read as outside "
        "that a file here would answer",
    )
    _clone_commands(commands)
    return parser


def _common(parser: argparse.ArgumentParser, *, given_only: bool = False) -> None:
    """The options every command takes, before the command's name and after it: given after it, `-C`, `--json` and
    `--no-cache` were refused, "unrecognized arguments" (the read-only audit of 2026-12-23). Each command takes them
    `given_only`, `argparse.SUPPRESS` their default (`_command`), so one given before the command's name is kept, never
    set back by the command's own default."""
    unset = argparse.SUPPRESS if given_only else None
    parser.add_argument("-C", "--workspace", type=Path, default=unset, help="the folder that holds the repositories")
    for option, about in (
        ("--json", "answer as JSON"),
        ("--no-cache", "read and build everything again; write no cache"),
    ):
        parser.add_argument(option, action="store_true", default=unset or False, help=about)


def _command(commands: argparse._SubParsersAction, name: str, about: str) -> argparse.ArgumentParser:
    """A command: `about` in the program's list of commands and as the command's own help's description, which gave
    its usage alone (the read-only audit of 2026-12-23); with the options every command takes (`_common`)."""
    common = argparse.ArgumentParser(add_help=False)
    _common(common, given_only=True)
    return commands.add_parser(name, help=about, description=about, parents=[common])


def _call_commands(commands: argparse._SubParsersAction) -> None:
    """Who calls a definition, and what it calls (`calls.py`)."""
    for name, about, transitive, tests in (
        ("callers", "who calls a definition (or a file's, a folder's), with each chain", TRANSITIVE, CALLERS_IN_TESTS),
        (
            "callees",
            "what a definition (or a file, a folder) calls, with each chain",
            CALLEES_TRANSITIVE,
            CALLEES_IN_TESTS,
        ),
    ):
        called = _command(commands, name, about)
        called.add_argument("id", help="repo/path::Name, repo/path, a folder as repo/path, or a repository's name")
        called.add_argument("--transitive", action="store_true", help=transitive)
        called.add_argument("--max-depth", type=_between(1, DEPTH_MOST), help=MAX_DEPTH)
        called.add_argument("--tests", action="store_true", help=tests)
        _paging(called, detailed=True)


def _clone_commands(commands: argparse._SubParsersAction) -> None:
    """The questions of copies and of similar code (`clones.py`)."""
    duplicates = _command(commands, "duplicates", "the copies of a definition's, a file's or a folder's code")
    duplicates.add_argument("target", help="repo/path::Name, repo/path, or a folder: repo/folder or repo")
    duplicates.add_argument("--tests", action="store_true", help=COPIES_IN_TESTS)
    _paging(duplicates, detailed=False)
    similar = _command(commands, "similar", "the definitions like one, by their words and imports, as leads")
    similar.add_argument("definition", help="repo/path::Name")
    similar.add_argument("--limit", type=_between(1, SIMILAR_MOST), default=10, help="how many leads")
    similar.add_argument("--tests", action="store_true", help=COPIES_IN_TESTS)
    groups = _command(commands, "duplicate-groups", "every group of exact and of renamed copies")
    groups.add_argument("--tests", action="store_true", help=COPIES_IN_TESTS)
    groups.add_argument("--within", default="", help=WITHIN)
    _paging(groups, detailed=False)


def _paging(command: argparse.ArgumentParser, *, detailed: bool) -> None:
    """The options that page each list of an answer (`render.Page`), and, for an answer of chains, `--detailed`."""
    command.add_argument("--limit", type=_between(1, LINES_MOST), help=LIMIT)
    command.add_argument("--offset", type=_between(0, OFFSET_MOST), default=0, help=OFFSET)
    if detailed:
        command.add_argument("--detailed", action="store_true", help=DETAILED)


def _between(least: int, most: int) -> Callable[[str], int]:
    """An option's whole number from `least` to `most`; else refused, exit 2, as the MCP schema refuses it."""

    def number(text: str) -> int:
        try:
            value = int(text)
        except ValueError:
            raise argparse.ArgumentTypeError(f"must be a whole number from {least} to {most}, not {text!r}") from None
        if not least <= value <= most:
            raise argparse.ArgumentTypeError(f"must be from {least} to {most}, not {value}")
        return value

    return number
