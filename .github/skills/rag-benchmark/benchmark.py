"""How well codegraph_rag's search finds the code a change touched, measured on repositories' own history.

usage: uv run python -P .github/skills/rag-benchmark/benchmark.py [--per-repo N] <repository folder> ...

For each sampled commit (no merge, touching at most 12 Python files), its parent is read from git objects (the
working tree is never touched) and indexed as codegraph_rag indexes a repository; the question is the commit's message,
and the answer the non-test Python files it changed that the parent held. Two kinds of question: the whole message,
and its subject with the code words taken out (closer to a question a person asks: messages name identifiers). Each
method ranks files; reported are hit@5 and hit@10 (any answer in the top 5, 10), recall@10 and MRR, and each
variant's MRR against the shipped search's with a paired bootstrap 95% interval: a change to ranking, or embeddings
one day, lands only where its interval excludes zero (the owner's gate of 2026-12-08: 5 points of recall@10, on
questions with the code words taken out)."""

from __future__ import annotations

import argparse
import random
import re
import subprocess
import sys
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

from codegraph import build, looks_like_test
from codegraph.words import words_of
from codegraph_rag import search
from codegraph_rag.search import _path_words

MAX_FILES = 12
#: The search as `find` and `context` run it, which every other method is weighed against.
SHIPPED = "shipped (find, context)"
CODE = re.compile(r"`[^`]*`|\S*[_.(]\S*|\b[a-z]+[A-Z]\w*\b|\b[A-Z][a-z]+[A-Z]\w*\b")
Ranker = Callable[[list[str]], list[str]]


def git(root: Path, *args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(["git", "-C", str(root), *args], input=data, capture_output=True, check=True).stdout


def files_at(root: Path, ref: str) -> dict[str, str]:
    """The Python files at `ref`, from git's objects."""
    listed = git(root, "ls-tree", "-r", "-z", "--name-only", ref).decode().split("\0")
    names = [name for name in listed if name.endswith((".py", ".pyi"))]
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


def rankers(repo: str, files: dict[str, str]) -> dict[str, Ranker]:
    """Each method to compare, ready to rank the files of this snapshot."""
    graph = build(files, commit="benchmark")
    words = search.words_of_repo(repo, files, graph)
    near: dict[str, set[str]] = defaultdict(set)
    for one in graph.imports:
        for other in {one.target, one.symbol.partition("::")[0]} - {"", one.path}:
            if one.local:
                near[f"{repo}/{one.path}"].add(f"{repo}/{other}")
                near[f"{repo}/{other}"].add(f"{repo}/{one.path}")
    by_file, by_definition = search.Index(words.files), search.Index(words.definitions)
    tests = frozenset(f"{repo}/{one.path}" for one in graph.files if one.test)
    identifiers = {  # the plan's own: a definition's qualified name and module, no docstring
        f"{repo}/{one.id}": {*words_of(one.qualname), *_path_words(one.path)} for one in graph.symbols
    }

    def shipped(question: list[str], demoted: frozenset[str] = tests) -> list[str]:
        return [hit.file for hit in search.search(question, by_file, by_definition, near, 10_000, demoted=demoted)]

    def plain(question: list[str]) -> list[str]:
        """The plan's search: identifier words, a plain count, a file by its best definition."""
        best: dict[str, float] = {}
        for key, held in identifiers.items():
            file = key.partition("::")[0]
            best[file] = max(best.get(file, 0), len(set(question) & held))
        return search.ranked(best)

    return {
        SHIPPED: shipped,
        "tests ranked as code (find --tests)": lambda question: shipped(question, frozenset()),
        "plan: identifier words, plain count": plain,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("repos", nargs="+", type=Path)
    parser.add_argument("--per-repo", type=int, default=60)
    parser.add_argument("--seed", type=int, default=8)
    parser.add_argument("--tests", action="store_true", help="count the tests a commit changed as answers too")
    args = parser.parse_args()
    rows: dict[str, dict[str, list[tuple[float, ...]]]] = defaultdict(lambda: defaultdict(list))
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
            methods = rankers(root.name, files)
            subject = CODE.sub(" ", message.splitlines()[0])
            for kind, text in (("whole message", message), ("subject, code words taken out", subject)):
                question = search.question(text)
                for name, rank in methods.items():
                    rows[kind][name].append(_scores(rank(question), answer))
        print(f"{root.name}: {used} commits", file=sys.stderr)
    _report(rows)


def _change(root: Path, sha: str, parent: str, tests: bool) -> tuple[set[str], str]:
    """The Python files the commit changed that its parent held (its tests among them where `tests`), and its
    message."""
    changed = git(root, "diff", "--name-status", "--no-renames", parent, sha).decode().splitlines()
    python = [line.split("\t")[1] for line in changed if line.startswith("M\t") and line.endswith(".py")]
    if len(python) > MAX_FILES:
        return set(), ""
    answer = {path for path in python if tests or not looks_like_test(path)}
    return answer, git(root, "log", "-1", "--format=%s%n%n%b", sha).decode()


def _scores(order: list[str], answer: set[str]) -> tuple[float, ...]:
    first = next((at for at, file in enumerate(order, 1) if file in answer), None)
    top10 = set(order[:10])
    return (
        float(bool(answer & set(order[:5]))),
        float(bool(answer & top10)),
        len(answer & top10) / len(answer),
        (1 / first if first else 0.0),
    )


def _report(rows: dict[str, dict[str, list[tuple[float, ...]]]]) -> None:
    boot = random.Random(1)
    for kind, methods in rows.items():
        print(f"\nquestion = {kind} ({len(methods[SHIPPED])} commits)")
        print(f"  {'method':40} hit@5  hit@10  recall@10  MRR   MRR vs shipped (95%)")
        for name, scores in methods.items():
            mean = [sum(one[at] for one in scores) / len(scores) for at in range(4)]
            versus = "" if name == SHIPPED else _bootstrap(boot, scores, methods[SHIPPED])
            print(f"  {name:40} {mean[0]:.2f}   {mean[1]:.2f}    {mean[2]:.2f}       {mean[3]:.2f}  {versus}")


def _bootstrap(boot: random.Random, scores: list[tuple[float, ...]], shipped: list[tuple[float, ...]]) -> str:
    gaps = [one[3] - two[3] for one, two in zip(scores, shipped, strict=True)]
    means = sorted(sum(gaps[boot.randrange(len(gaps))] for _ in gaps) / len(gaps) for _ in range(2000))
    return f"{sum(gaps) / len(gaps):+.3f} [{means[50]:+.3f}, {means[1949]:+.3f}]"


if __name__ == "__main__":
    main()
