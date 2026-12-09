"""`python -m codegraph_rag`: the workspace's questions from a terminal, or from an agent's shell (the owner's choice
of 2026-12-08: a command line beside the Python API, standard library only, and an MCP server as an optional extra).

The workspace is the folder given with `-C`; else, run from inside a repository, the folder that holds it (it and its
siblings); else the current folder. Answers are written as UTF-8, whatever the shell's own encoding."""

from __future__ import annotations

import argparse
import io
import sys
from collections.abc import Sequence
from pathlib import Path

from . import clones, discover, query, render
from .workspace import Workspace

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


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # cp1252 on Windows through a pipe raised UnicodeEncodeError (round 2)
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = _parser().parse_args(argv)
    try:
        workspace = Workspace.open(workspace_root(args.workspace), use_cache=not args.no_cache)
        value, text, code = answer(workspace, args)
    except ValueError as exc:  # a manifest that does not parse, a repository not in the workspace
        print(f"codegraph_rag: {exc}", file=sys.stderr)
        return USAGE
    print(render.as_json(value) if args.json else render.bounded(text))
    return code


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
        case "dependents":
            found, undeclared = query.dependents(workspace, args.repo)
            return (
                {"dependents": found, "undeclared": undeclared},
                render.dependents(args.repo, found, undeclared),
                DONE,
            )
        case "impact":
            found = query.impact(workspace, {args.repo: args.paths}, symbols=args.symbol, commit=args.commit)
            return found, render.impact(found), DONE
        case "connections":
            joined = query.connections(workspace, args.id)
            return joined, render.connections(joined), DONE
        case "callers":
            found = query.callers(workspace, args.id, transitive=args.transitive, tests=args.tests)
            return found, render.callers(found), DONE
        case "path":
            steps = query.path(workspace, args.source, args.target)
            return steps, render.path(args.source, args.target, steps), DONE if steps is not None else NONE
        case "find":
            hits = query.find(workspace, " ".join(args.text), limit=args.limit, tests=args.tests)
            return hits, render.hits(hits), DONE
        case "context":
            text = " ".join(args.text)
            entries, left = query.context(workspace, text, limit=args.limit, budget=args.budget, tests=args.tests)
            return {"entries": entries, "left_out": left}, render.context(entries, left), DONE
        case "duplicates" | "similar" | "duplicate-groups":
            return _clone_answer(workspace, args)
        case _:
            return workspace.findings, render.findings(workspace.findings), DONE


def _clone_answer(workspace: Workspace, args: argparse.Namespace) -> tuple[object, str, int]:
    """The copies a clone command asks for, apart from `answer` (its branches passed the limit once both the
    connections and the clones commands joined)."""
    match args.command:
        case "duplicates":
            found = clones.duplicates(workspace, args.target, tests=args.tests)
            return found, render.duplicates(found), DONE
        case "similar":
            leads = clones.similar(workspace, args.definition, limit=args.limit, tests=args.tests)
            return leads, render.similar(args.definition, leads), DONE
        case _:
            groups = clones.duplicate_groups(workspace, tests=args.tests)
            return groups, render.groups(groups), DONE


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m codegraph_rag",
        description="Questions about several repositories' Python code: who depends on what, what a change reaches, "
        "how one file reaches another, every connection of a file or a definition, who calls a definition, where "
        "a question's answer is in the code, and the copies of code and code like a definition.",
    )
    parser.add_argument("-C", "--workspace", type=Path, help="the folder that holds the repositories")
    parser.add_argument("--json", action="store_true", help="answer as JSON")
    parser.add_argument("--no-cache", action="store_true", help="read and build everything again; write no cache")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("repos", help="the repositories, what each exports, and the dependencies between them")
    commands.add_parser("dependents", help="who depends on a repository, and how far behind its pins are").add_argument(
        "repo"
    )
    impact = commands.add_parser(
        "impact", help="what a change to files in a repository reaches, here and elsewhere, and the documents naming it"
    )
    impact.add_argument("repo")
    impact.add_argument("paths", nargs="+", help="the changed files, by path in the repository")
    impact.add_argument(
        "--symbol",
        action="append",
        default=[],
        help="a changed definition, path::Name (repeat): adds the answer by definition, what may run or use it",
    )
    impact.add_argument("--commit", default="", help="the change's commit, to tell whether each pin holds it")
    path = commands.add_parser("path", help="the chain of imports from one file (or definition) to another")
    path.add_argument("source", help="repo/path, or repo/path::Name")
    path.add_argument("target", help="repo/path, or repo/path::Name")
    joined = commands.add_parser(
        "connections",
        help="every connection of a file, definition, folder or repository, typed, both ways: its calls among them",
    )
    joined.add_argument("id", help="repo/path, repo/path::Name, a folder as repo/path, or a repository's name")
    called = commands.add_parser("callers", help="who calls a definition (or a file's, a folder's), with each chain")
    called.add_argument("id", help="repo/path::Name, repo/path, a folder as repo/path, or a repository's name")
    called.add_argument("--transitive", action="store_true", help=TRANSITIVE)
    called.add_argument("--tests", action="store_true", help=CALLERS_IN_TESTS)
    find = commands.add_parser("find", help="the files and definitions a question names, best first")
    find.add_argument("text", nargs="+")
    find.add_argument("--limit", type=int, default=10)
    find.add_argument("--tests", action="store_true", help=TESTS)
    context = commands.add_parser("context", help="the code a question names, as snippets for a model")
    context.add_argument("text", nargs="+")
    context.add_argument("--limit", type=int, default=8, help="how many files to take definitions from")
    context.add_argument("--budget", type=int, default=12_000, help="the most characters of code")
    context.add_argument("--tests", action="store_true", help=TESTS)
    commands.add_parser("findings", help="what could not be followed: undeclared imports, skipped copies")
    _clone_commands(commands)
    return parser


def _clone_commands(commands: argparse._SubParsersAction) -> None:
    """The questions of copies and of similar code (`clones.py`)."""
    duplicates = commands.add_parser("duplicates", help="the copies of a definition's, a file's or a folder's code")
    duplicates.add_argument("target", help="repo/path::Name, repo/path, or a folder: repo/folder or repo")
    duplicates.add_argument("--tests", action="store_true", help=COPIES_IN_TESTS)
    similar = commands.add_parser("similar", help="the definitions like one, by their words and imports, as leads")
    similar.add_argument("definition", help="repo/path::Name")
    similar.add_argument("--limit", type=int, default=10)
    similar.add_argument("--tests", action="store_true", help=COPIES_IN_TESTS)
    groups = commands.add_parser("duplicate-groups", help="every group of exact and of renamed copies")
    groups.add_argument("--tests", action="store_true", help=COPIES_IN_TESTS)
