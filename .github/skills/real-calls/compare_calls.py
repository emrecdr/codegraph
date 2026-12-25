"""Compare the calls that ran in a project's tests with what codegraph says of each (`SKILL.md`).

usage: uv run python .github/skills/real-calls/compare_calls.py <project> <calls.json> [<examples to show>]

Builds the project's graph from the files under its folder, its configuration files passed, and gives each call that ran
a definition of the project one of `ANSWERS`, counted for the library's code and the tests' apart. Another codegraph is
measured by putting its `src` first on PYTHONPATH."""

from __future__ import annotations

import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

from codegraph import Graph, Use, build, config

#: What the graph says of a call that ran, the first that holds. `another definition` and `outside` are answers given
#: for sure, so each is read by hand: the graph is wrong, or the definition ran under another name (a class whose
#: `__module__` is set, a function replaced as the test ran). `not said` is a call the graph lists nothing for.
ANSWERS = ("found", "another definition", "outside", "unresolved", "not said")


def graph_of(root: Path) -> Graph:
    """The project's graph, from its Python files and its configuration files, environments and hidden folders out."""
    sources, configured = {}, {}
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root)
        if any(part.startswith(".") or part == "site-packages" for part in relative.parts[:-1]) or not path.is_file():
            continue
        if path.suffix in (".py", ".pyi"):
            sources[relative.as_posix()] = path.read_bytes().decode("utf-8", "replace")
        if path.name in config.NAMES:
            configured[relative.as_posix()] = path.read_bytes().decode("utf-8", "replace")
    return build(sources, commit="", config=configured)


def reached(graph: Graph, use: Use) -> set[str]:
    """Each definition a use may run: what it reaches, its candidates, and each override where it dispatches."""
    direct = {one for one in (use.symbol, *use.candidates) if one}
    return direct | ({other for one in direct for other in graph.overrides(one)} if use.dispatch else set())


def answer(graph: Graph, here: list[Use], callee: str) -> str:
    """What the uses on the call's line say of `callee`, the definition that ran (`ANSWERS`): found by any use, a getter
    by its read; else what the calls say. A read never speaks for a call: `self.url.join()` is a read of `url` by that
    name, resolved, beside the call, unresolved."""
    if any(callee in reached(graph, one) for one in here):
        return "found"
    last = callee.rpartition("::")[2].rpartition(".")[2]
    calls = [one for one in here if one.kind in ("call", "decorator")]
    named = {one.status for one in calls if one.name.rpartition(".")[2].removesuffix("()") == last}
    if named & {"local", "missing", "ambiguous"}:
        return "another definition"
    if "external" in named:
        return "outside"
    return "unresolved" if named or any(one.status == "unresolved" for one in calls) else "not said"


def main(root: Path, calls: Path, shown: int = 0) -> None:
    graph = graph_of(root)
    ids, tests = {one.id for one in graph.symbols}, {one.path for one in graph.files if one.test}
    on: dict[tuple[str, int], list[Use]] = defaultdict(list)
    for use in graph.uses:
        if use.kind != "annotation":
            on[use.path, use.line].append(use)
    counts: dict[bool, Counter[str]] = {False: Counter(), True: Counter()}
    examples: dict[str, list[str]] = defaultdict(list)
    for path, user, first, _last, file, name in json.loads(calls.read_text(encoding="utf-8")):
        if (callee := f"{file}::{name}") not in ids:
            continue  # outside the project, or no definition of the graph's: a nested function, a lambda, a made method
        said = answer(graph, on[path, first], callee)
        counts[path in tests][said] += 1
        examples[said].append(f"{path}:{first} in {user or 'the module'} ran {callee}")
    for tested, held in counts.items():
        total = held.total() or 1
        said = ", ".join(f"{one} {held[one]:,} ({held[one] / total:.1%})" for one in ANSWERS)
        print(f"{'tests' if tested else 'library'}: {held.total():,} calls ran a definition here; {said}")
    for said in ANSWERS[1:] if shown else ():
        print("\n".join([f"{said}:", *(f"  {one}" for one in examples[said][:shown])]))


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    main(Path(sys.argv[1]), Path(sys.argv[2]), *map(int, sys.argv[3:4]))
