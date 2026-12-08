"""How well codegraph_rag's search finds the code a change touched, measured on repositories' own history.

usage: uv run python -P .github/skills/rag-benchmark/benchmark.py [--per-repo N] [--seed S] [--tests]
       <repository folder> ...

For each sampled commit (no merge, touching at most 12 Python files), its parent is read from git objects (the
working tree is never touched) and indexed as codegraph_rag indexes a repository; the question is the commit's message,
and the answer the non-test Python files it changed that the parent held. Two kinds of question: the whole message,
and its subject with the code words taken out (closer to a question a person asks: messages name identifiers).

Two more kinds are asked of each repository at HEAD, also read from git objects: "by name", N names of definitions
outside the tests that one file alone defines, each asked three ways (the name alone, "where is NAME defined", "what
does NAME do"), the defining file the answer; and "asks for a test", N test functions, "which test checks that" and
the words of the test's name, or the first sentence of its docstring with the code words taken out where the name
says too little, the test's file the answer (the analysis of 0.3.3: a person names a definition, or asks for a test,
and the commits asked neither).

Each method ranks files; reported are hit@1, hit@5 and hit@10 (any answer first, in the top 5, 10), recall@10 and
MRR, and each variant's MRR against the shipped search's with a paired bootstrap 95% interval: a change to ranking
lands only where its interval is above zero on the kind of question it aims at, with no loss beyond its interval on
the others; embeddings only with 5 points of recall@10 on the subjects with the code words taken out (the owner's
gates of 2026-12-08, as the skill's SKILL.md gives them)."""

from __future__ import annotations

import argparse
import ast
import random
import re
import subprocess
import sys
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

from codegraph import Graph, build, looks_like_test
from codegraph.extract import PYTHON, _parsed
from codegraph.model import module_parts
from codegraph.words import words_of
from codegraph_rag import query, search
from codegraph_rag.model import file_of
from codegraph_rag.workspace import Workspace

MAX_FILES = 12
#: The search as `find` and `context` run it, which every other method is weighed against.
SHIPPED = "shipped (find, context)"
CODE = re.compile(r"`[^`]*`|\S*[_.(]\S*|\b[a-z]+[A-Z]\w*\b|\b[A-Z][a-z]+[A-Z]\w*\b")
#: Where a docstring's first sentence ends.
SENTENCE = re.compile(r"(?<=[.!?])\s")
Ranker = Callable[[str], list[str]]
Scores = tuple[float, ...]
#: A question's kind, its text, and the files that answer it.
Question = tuple[str, str, set[str]]
#: The three ways a name is asked for.
BY_NAME = (
    ("by name: the name alone", "{}"),
    ("by name: where is NAME defined", "where is {} defined"),
    ("by name: what does NAME do", "what does {} do"),
)
ASKS_FOR_A_TEST = "asks for a test: which test checks that ..."
#: What `_scores` gives, in its order; MRR last, as the bootstrap reads it.
COLUMNS = ("hit@1", "hit@5", "hit@10", "recall@10", "MRR")


def git(root: Path, *args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(["git", "-C", str(root), *args], input=data, capture_output=True, check=True).stdout


def files_at(root: Path, ref: str) -> dict[str, str]:
    """The Python files at `ref`, from git's objects."""
    listed = git(root, "ls-tree", "-r", "-z", "--name-only", ref).decode().split("\0")
    names = [name for name in listed if name.endswith(PYTHON)]
    if not names:
        return {}
    out = git(root, "cat-file", "--batch", data="".join(f"{ref}:{name}\n" for name in names).encode())
    found, at = {}, 0
    for name in names:
        end = out.index(b"\n", at)
        head = out[at:end].split()
        size = int(head[2]) if len(head) == 3 else 0
        if head[1:2] == [b"blob"]:
            found[name] = out[end + 1 : end + 1 + size].decode("utf-8", "replace")
        at = end + 1 + size + 1
    return found


def rankers(repo: str, files: dict[str, str], graph: Graph) -> dict[str, Ranker]:
    """Each method to compare, ready to rank the files of this snapshot: the shipped ones through `query.find` itself,
    on a workspace of this one repository, so what is measured is what ships."""
    words = {repo: search.words_of_repo(repo, files, graph)}
    workspace = Workspace(Path(repo), {}, {repo: graph}, {repo: files}, (), (), (), words)
    identifiers = {  # the plan's own: a definition's qualified name and its module, no docstring
        f"{repo}/{one.id}": {
            *words_of(one.qualname),
            *(word for part in module_parts(one.path) for word in words_of(part)),
        }
        for one in graph.symbols
    }

    def found(text: str, tests: bool) -> list[str]:
        return [hit.file for hit in query.find(workspace, text, limit=10_000, tests=tests)]

    def plain(text: str) -> list[str]:
        """The plan's search: identifier words, a plain count, a file by its best definition."""
        asked = set(search.question(text))
        best: dict[str, float] = {}
        for key, held in identifiers.items():
            best[file_of(key)] = max(best.get(file_of(key), 0), len(asked & held))
        return search.ranked(best)

    def named_first(most: int) -> Ranker:
        """The search with the names a question spells first where at most `most` files define one: 0, none first."""

        def rank(text: str) -> list[str]:
            hits = search.search(
                search.question(text),
                workspace.file_index,
                workspace.definition_index,
                workspace.near,
                10_000,
                demoted=workspace.tests,
                named=search.defining(search.names(text), workspace.named, most),
            )
            return [hit.file for hit in hits]

        return rank

    return {
        SHIPPED: lambda text: found(text, tests=False),
        "tests ranked as code (find --tests)": lambda text: found(text, tests=True),
        "plan: identifier words, plain count": plain,
        "names not ranked first (before 0.3.3)": named_first(0),
        "names first, however many define them": named_first(len(files)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("repos", nargs="+", type=Path)
    parser.add_argument("--per-repo", type=int, default=60)
    parser.add_argument("--seed", type=int, default=8)
    parser.add_argument("--tests", action="store_true", help="count the tests a commit changed as answers too")
    args = parser.parse_args()
    rows: dict[str, dict[str, list[Scores]]] = defaultdict(lambda: defaultdict(list))
    rng = random.Random(args.seed)
    for root in args.repos:
        used = 0
        commits = [
            line.split() for line in git(root, "log", "--no-merges", "--format=%H %P", "HEAD").decode().splitlines()
        ]
        rng.shuffle(commits)
        for sha, *parents in commits:
            if used >= args.per_repo or len(parents) != 1:
                continue
            answer, message = _change(root, sha, parents[0], args.tests)
            files = files_at(root, parents[0]) if answer else {}
            answer = {f"{root.name}/{path}" for path in answer if path in files}
            if not answer:
                continue
            used += 1
            subject = CODE.sub(" ", message.splitlines()[0])
            _ask(
                rows,
                rankers(root.name, files, build(files, commit="benchmark")),
                [
                    ("whole message", message, answer),
                    ("subject, code words taken out", subject, answer),
                ],
            )
        # Its own seed, by name, so the commits sampled stay those of the runs before these kinds were added.
        asked = _at_head(root, random.Random(f"{args.seed}/{root.name}"), args.per_repo, rows)
        print(f"{root.name}: {used} commits, {asked} questions at HEAD", file=sys.stderr)
    _report(rows)


def _ask(rows: dict[str, dict[str, list[Scores]]], methods: dict[str, Ranker], asked: list[Question]) -> None:
    for kind, text, answer in asked:
        for name, rank in methods.items():
            rows[kind][name].append(_scores(rank(text), answer))


def _at_head(root: Path, rng: random.Random, count: int, rows: dict[str, dict[str, list[Scores]]]) -> int:
    """Ask the repository at HEAD by name and for its tests; how many questions were asked."""
    files = files_at(root, "HEAD")
    graph = build(files, commit="benchmark")
    asked = by_name(root.name, graph, rng, count) + asks_for_a_test(root.name, graph, files, rng, count)
    _ask(rows, rankers(root.name, files, graph), asked)
    return len(asked)


def by_name(repo: str, graph: Graph, rng: random.Random, count: int) -> list[Question]:
    """`count` names, each of a definition outside the tests that one file alone defines, each asked three ways."""
    tests = {one.path for one in graph.files if one.test}
    defining: dict[str, set[str]] = defaultdict(set)
    for one in graph.symbols:
        defining[one.qualname.rpartition(".")[2]].add(one.path)
    # A name of no word (`T`, `_`) is left out: a question of words cannot ask for it.
    names = sorted(
        (name, min(paths))
        for name, paths in defining.items()
        if len(paths) == 1 and not paths & tests and any(words_of(name))
    )
    return [
        (kind, ask.format(name), {f"{repo}/{path}"})
        for name, path in rng.sample(names, min(count, len(names)))
        for kind, ask in BY_NAME
    ]


def asks_for_a_test(repo: str, graph: Graph, files: dict[str, str], rng: random.Random, count: int) -> list[Question]:
    """`count` test functions, each asked for by its name's words, as these repositories name a test by what it checks
    (`test_two_repositories_that_export_one_package_stay_ambiguous`), or, where the name says fewer than three, by the
    first sentence of its docstring with the code words taken out (their docstrings mostly say where a test came
    from); a name two test files define is left out, as is a question of no word."""
    found: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for path in sorted(one.path for one in graph.files if one.test and one.parsed):
        for name, doc in _test_functions(files[path]):
            found[name].append((path, doc))
    asked = []
    for name, held in sorted(found.items()):
        path, doc = held[0]
        text = " ".join(list(words_of(name))[1:])  # its words after `test`
        if len(text.split()) < 3:
            text = " ".join(CODE.sub(" ", SENTENCE.split(" ".join(doc.split()), maxsplit=1)[0]).split()) or text
        if len({one for one, _ in held}) == 1 and search.question(text):
            asked.append((ASKS_FOR_A_TEST, f"which test checks that {text}", {f"{repo}/{path}"}))
    return rng.sample(asked, min(count, len(asked)))


def _test_functions(text: str) -> list[tuple[str, str]]:
    """Each test function's name and docstring, as pytest collects them (`test` first), in a class too; parsed as
    codegraph parses, its warnings silenced without `catch_warnings`, which changes them for the whole process."""
    tree, _why = _parsed(text)
    if tree is None:
        return []
    return [
        (node.name, ast.get_docstring(node) or "")
        for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test")
    ]


def _change(root: Path, sha: str, parent: str, tests: bool) -> tuple[set[str], str]:
    """The Python files the commit changed that its parent held (its tests among them where `tests`), and its
    message."""
    changed = git(root, "diff", "--name-status", "--no-renames", parent, sha).decode().splitlines()
    python = [line.split("\t")[1] for line in changed if line.startswith("M\t") and line.endswith(".py")]
    if len(python) > MAX_FILES:
        return set(), ""
    answer = {path for path in python if tests or not looks_like_test(path)}
    return answer, git(root, "log", "-1", "--format=%s%n%n%b", sha).decode()


def _scores(order: list[str], answer: set[str]) -> Scores:
    first = next((at for at, file in enumerate(order, 1) if file in answer), None)
    top10 = set(order[:10])
    return (
        float(first == 1),
        float(bool(answer & set(order[:5]))),
        float(bool(answer & top10)),
        len(answer & top10) / len(answer),
        (1 / first if first else 0.0),
    )


def _report(rows: dict[str, dict[str, list[Scores]]]) -> None:
    boot = random.Random(1)
    for kind, methods in rows.items():
        print(f"\nquestion = {kind} ({len(methods[SHIPPED])} questions)")
        print(f"  {'method':40}" + "".join(f"{column:>10}" for column in COLUMNS) + "   MRR vs shipped (95%)")
        for name, scores in methods.items():
            mean = [sum(one[at] for one in scores) / len(scores) for at in range(len(COLUMNS))]
            versus = "" if name == SHIPPED else _bootstrap(boot, scores, methods[SHIPPED])
            print(f"  {name:40}" + "".join(f"{value:>10.2f}" for value in mean) + f"   {versus}")


def _bootstrap(boot: random.Random, scores: list[Scores], shipped: list[Scores]) -> str:
    gaps = [one[-1] - two[-1] for one, two in zip(scores, shipped, strict=True)]
    means = sorted(sum(gaps[boot.randrange(len(gaps))] for _ in gaps) / len(gaps) for _ in range(2000))
    return f"{sum(gaps) / len(gaps):+.3f} [{means[50]:+.3f}, {means[1949]:+.3f}]"


if __name__ == "__main__":
    main()
