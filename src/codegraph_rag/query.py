"""The questions a workspace answers, each with its evidence (`path:line`) and with what it is "at least" of:

- `dependents`: who depends on a repository, how, and how far behind its HEAD each pin is;
- `impact`: what a change to some files (or definitions) affects, inside its repository and across the others,
  with the chain of imports to each, the tests that reach them, and whether the change reaches each consumer now or
  only once it moves its pin;
- `path`: how one file reaches another, import by import;
- `find` and `context`: the code a question names, ranked, and the snippets to hand a model.

Inside a repository a change is followed as codegraph's queries follow it: through importers and the files that take
a definition through a re-export, never through a test file (measured on adk-spec: every test imports conftest.py,
and through it every test reached every file)."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from . import discover, search
from .model import Finding, Pin, file_of, repo_of
from .workspace import Workspace

#: How each kind of pin takes a change, worst last: a change that crosses a pin it does not reach yet, reaches what
#: lies beyond that pin no sooner.
NOW, ON_BUMP, ON_RELEASE, UNKNOWN = "now", "on the next pin bump", "on a release", "unknown"
_ORDER = {NOW: 0, ON_BUMP: 1, ON_RELEASE: 2, UNKNOWN: 3}
#: A snippet's most lines; the rest is said, not shown.
SNIPPET_LINES = 60


@dataclass(frozen=True, slots=True, order=True)
class Step:
    """One import on the way: `source` imports `target` at `line`, and `takes` the definition there it binds, where
    it binds one (through a re-export too: `from shared import Order` takes `Order` from shared's models.py);
    `ambiguous` where `target` is one of two or more files that answer it, any of which Python may take."""

    source: str
    line: int
    target: str
    takes: str = ""
    ambiguous: bool = False


@dataclass(frozen=True, slots=True, order=True)
class Reached:
    """A file a change reaches, after `hops` imports, by the chain `via` (from the changed file outward)."""

    file: str
    hops: int
    via: tuple[Step, ...]


@dataclass(frozen=True, slots=True, order=True)
class RepoImpact:
    """What a change reaches in one repository, when (`reach`: `changed`, `now`, `on the next pin bump`, `on a
    release`, `unknown`, with why), and the tests that reach those files."""

    repo: str
    reach: str
    why: str
    files: tuple[Reached, ...]
    tests: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Impact:
    changed: tuple[str, ...]
    repos: tuple[RepoImpact, ...]
    unknown: tuple[str, ...]


@dataclass(frozen=True, slots=True, order=True)
class Dependent:
    """A repository that depends on another, as its pin says; for a git pin, how many commits the dependency's HEAD
    is past it and which of its library files differ since (None where git cannot say)."""

    repo: str
    kind: str
    rev: str
    group: str
    behind: int | None = None
    changed: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class Entry:
    """A definition handed to a model: its id, its lines, its code, and its neighbours' ids."""

    definition: str
    lines: str
    code: str
    neighbours: tuple[str, ...]


def dependents(workspace: Workspace, repo: str) -> tuple[tuple[Dependent, ...], tuple[str, ...]]:
    """Who declares a dependency on `repo`, and who imports it with none declared (never linked, said)."""
    found = []
    for pin in sorted(one for one in workspace.pins if one.dependency == repo):
        behind, changed = None, None
        if pin.kind == "git" and pin.rev and repo in workspace.repos:
            behind, changed = discover.drift(_root(workspace, repo), pin.rev, workspace.repos[repo].library)
        found.append(Dependent(pin.consumer, pin.kind, pin.rev, pin.group, behind, changed))
    undeclared = tuple(_said(one) for one in workspace.findings if one.kind == "undeclared" and one.about == repo)
    return tuple(found), undeclared


def impact(
    workspace: Workspace, changes: Mapping[str, Sequence[str]], *, symbols: Iterable[str] = (), commit: str = ""
) -> Impact:
    """What a change to `changes` (repository: paths in it) reaches; given `symbols` (definition ids), a first step
    counts only where it takes one of them, or a module whole; given `commit` (the change, committed), whether a git
    pin holds it."""
    changed = tuple(sorted(f"{repo}/{path}" for repo, paths in changes.items() for path in paths))
    tests = workspace.tests
    reached = _reached(workspace, changed, set(symbols), tests)
    by_repo: dict[str, list[Reached]] = defaultdict(list)
    for one in reached.values():
        by_repo[repo_of(one.file)].append(one)
    repos = []
    for repo in sorted(by_repo | {repo_of(one): [] for one in changed}):
        reach, why = _reach(workspace, repo, by_repo.get(repo, []), changes, commit)
        files = tuple(sorted(one for one in by_repo.get(repo, []) if one.file not in tests))
        covering = {one.file for one in by_repo.get(repo, []) if one.file in tests} | _named_tests(workspace, files)
        repos.append(RepoImpact(repo, reach, why, files, tuple(sorted(covering))))
    return Impact(changed, tuple(repos), _unknown(workspace, by_repo, changes))


def path(workspace: Workspace, source: str, target: str) -> tuple[Step, ...] | None:
    """The shortest chain of imports from the file `source` (or a definition's) to the file `target` (or a
    definition's); None where there is none."""
    start, goal = file_of(source), file_of(target)
    onward = _edges(workspace, forward=True)
    came: dict[str, Step | None] = {start: None}
    todo = deque([start])
    while todo and goal not in came:
        here = todo.popleft()
        for there, line, symbol, ambiguous in onward.get(here, ()):
            if there not in came:
                came[there] = Step(here, line, there, _taken(symbol, there), ambiguous)
                todo.append(there)
    if goal not in came:
        return None
    chain = []
    while (step := came[goal]) is not None:
        chain.append(step)
        goal = step.source
    return tuple(reversed(chain))


def find(workspace: Workspace, text: str, limit: int = 10, *, tests: bool = False) -> list[search.Hit]:
    """The files a question names, best first, with their best definitions; a test counting for half, unless `tests`
    ranks tests as code."""
    words = search.question(text)
    demoted = () if tests else workspace.tests
    return search.search(
        words, workspace.file_index, workspace.definition_index, workspace.near, limit, demoted=demoted
    )


def context(
    workspace: Workspace, text: str, *, limit: int = 8, budget: int = 12_000, tests: bool = False
) -> tuple[list[Entry], int]:
    """The definitions a question names, as code with its lines and neighbours, best first, until `budget`
    characters of code are given; and how many were left out for it."""
    hits = find(workspace, text, limit=limit, tests=tests)
    entries: list[Entry] = []
    left = 0
    spent = 0
    for hit in hits:
        for definition in hit.definitions[:2] or (hit.file,):
            entry = _entry(workspace, definition, hits)
            if entry is None:
                continue
            if spent + len(entry.code) > budget and entries:
                left += 1
                continue
            spent += len(entry.code)
            entries.append(entry)
    return entries, left


def _edges(workspace: Workspace, *, forward: bool) -> dict[str, list[tuple[str, int, str, bool]]]:
    """Each file's imports (`forward`) or importers, with the line, the definition taken and whether it is one of
    several answers: inside each repository, and across them by the links."""
    found: dict[str, list[tuple[str, int, str, bool]]] = defaultdict(list)
    for importer, line, imported, symbol, ambiguous in _imports(workspace):
        for one in sorted(imported - {importer}):
            key, value = (importer, one) if forward else (one, importer)
            found[key].append((value, line, symbol, ambiguous))
    return found


def _imports(workspace: Workspace) -> Iterator[tuple[str, int, set[str], str, bool]]:
    """Every import that reaches a file, by ids: the file it names, the file of the definition it takes, the packages
    it runs on the way, or each file that may answer it."""
    for name, graph in sorted(workspace.graphs.items()):
        for one in graph.imports:
            if one.status in ("local", "ambiguous"):
                files = {one.target, file_of(one.symbol), *one.packages, *one.candidates} - {""}
                symbol = f"{name}/{one.symbol}" if one.symbol else ""
                yield f"{name}/{one.path}", one.line, {f"{name}/{f}" for f in files}, symbol, one.status == "ambiguous"
    for one in workspace.links:
        if one.kind == "imports":
            files = {one.target, file_of(one.symbol), *one.candidates} - {""}
            yield one.source, one.line, files, one.symbol, bool(one.candidates)


def _reached(
    workspace: Workspace, changed: Sequence[str], symbols: set[str], tests: frozenset[str]
) -> dict[str, Reached]:
    """Breadth first from the changed files, through importers; a test is reached, never gone through."""
    back = _edges(workspace, forward=False)
    reached: dict[str, Reached] = {}
    todo: deque[tuple[str, int, tuple[Step, ...]]] = deque((file, 0, ()) for file in changed)
    seen = set(changed)
    while todo:
        here, hops, via = todo.popleft()
        for there, line, symbol, ambiguous in sorted(back.get(here, ())):
            first = hops == 0 and symbols
            if there in seen or (first and symbol and symbol not in symbols):
                continue
            seen.add(there)
            chain = (*via, Step(there, line, here, _taken(symbol, here), ambiguous))
            reached[there] = Reached(there, hops + 1, chain)
            if there not in tests:
                todo.append((there, hops + 1, chain))
    return reached


def _named_tests(workspace: Workspace, files: Iterable[Reached]) -> set[str]:
    """The tests that name a reached file (`test_x.py` for `x.py`), inside its repository."""
    found = set()
    for one in files:
        repo, _, path = one.file.partition("/")
        graph = workspace.graphs.get(repo)
        found |= {f"{repo}/{test}" for test in graph.tests_for(path)} if graph else set()
    return found


def _reach(
    workspace: Workspace, repo: str, reached: Sequence[Reached], changes: Mapping[str, Sequence[str]], commit: str
) -> tuple[str, str]:
    """When the change reaches a repository: at once in its own; else by the pins on the way to the file reached
    first, the worst of them."""
    if repo in changes or not reached:
        return "changed", "the change is made here"
    first = min(reached, key=lambda one: (one.hops, one.file))
    worst, why = NOW, ""
    for step in first.via:
        consumer, dependency = repo_of(step.source), repo_of(step.target)
        if consumer == dependency:
            continue
        reach, said = _pinned(workspace, consumer, dependency, commit)
        if _ORDER[reach] >= _ORDER[worst]:
            worst, why = reach, said
    return worst, why


def _pinned(workspace: Workspace, consumer: str, dependency: str, commit: str) -> tuple[str, str]:
    """The consumer's pin on the dependency, its main dependencies' before a group's."""
    held = (one for one in workspace.pins if (one.consumer, one.dependency) == (consumer, dependency))
    pins = sorted(held, key=lambda one: (one.group != "", one))
    if not pins:
        return UNKNOWN, f"{consumer} declares no dependency on {dependency}"
    return _pin_reach(workspace, pins[0], commit)


def _pin_reach(workspace: Workspace, pin: Pin, commit: str) -> tuple[str, str]:
    said = f"{pin.consumer} takes {pin.dependency} by {pin.kind}{f' at {pin.rev}' if pin.rev else ''}"
    if pin.kind in ("path", "editable", "workspace"):
        return NOW, said
    if pin.kind == "index":
        return ON_RELEASE, said
    if pin.kind != "git" or not pin.rev:
        return UNKNOWN, said
    if not commit:
        return ON_BUMP, f"{said}; an uncommitted change is in no pin"
    held = discover.contains(_root(workspace, pin.dependency), commit, pin.rev)
    if held is None:
        return UNKNOWN, f"{said}; git cannot compare it with {commit}"
    return (NOW, f"{said}, which holds {commit}") if held else (ON_BUMP, f"{said}, which does not hold {commit}")


def _unknown(
    workspace: Workspace, by_repo: Mapping[str, list[Reached]], changes: Mapping[str, Sequence[str]]
) -> tuple[str, ...]:
    """What the answer is "at least" of: unparsed files in the repositories it reaches, steps that may go another
    way, and imports of a changed repository with no dependency declared, which are never followed."""
    found = []
    for repo in sorted(by_repo | changes.keys()):
        graph = workspace.graphs.get(repo)
        unparsed = graph.unparsed() if graph else ()
        if unparsed:
            found.append(f"{repo}: {len(unparsed)} file(s) not parsed, e.g. {unparsed[0].path} ({unparsed[0].why})")
    steps = {step for reached in by_repo.values() for one in reached for step in one.via if step.ambiguous}
    found += [f"{step.source}:{step.line} may import {step.target}, one of several answers" for step in sorted(steps)]
    found += [_said(one) for one in workspace.findings if one.kind == "undeclared" and one.about in changes]
    return tuple(found)


def _entry(workspace: Workspace, identifier: str, hits: Sequence[search.Hit]) -> Entry | None:
    repo, _, rest = identifier.partition("/")
    path, _, qualname = rest.partition("::")
    text = workspace.texts.get(repo, {}).get(path)
    graph = workspace.graphs.get(repo)
    if text is None or graph is None:
        return None
    lines = text.splitlines()
    held = next((one for one in graph.symbols if one.path == path and one.qualname == qualname), None)
    first, last = (held.first, held.last) if held else (1, min(len(lines), 30))
    shown = lines[first - 1 : min(last, first + SNIPPET_LINES - 1)]
    more = last - first + 1 - len(shown)
    code = "\n".join(shown) + (f"\n# ... {more} more line(s)" if more > 0 else "")
    ranked = {hit.file: hit.rank for hit in hits}
    near = sorted(workspace.near.get(f"{repo}/{path}", ()), key=lambda one: (ranked.get(one, len(ranked) + 1), one))
    return Entry(identifier, f"{repo}/{path}:{first}-{last}", code, tuple(near[:4]))


def _taken(symbol: str, file: str) -> str:
    """The definition an import takes from `file`, where it takes one from there."""
    return symbol if symbol and file_of(symbol) == file else ""


def _root(workspace: Workspace, repo: str) -> Path:
    return Path(workspace.repos[repo].root)


def _said(finding: Finding) -> str:
    return f"{finding.where}:{finding.line}: {finding.detail}" if finding.line else f"{finding.where}: {finding.detail}"
