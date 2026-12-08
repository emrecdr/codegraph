"""The questions a workspace answers, each with its evidence (`path:line`) and with what it is "at least" of:

- `dependents`: who depends on a repository, how, and how far behind its HEAD each pin is;
- `impact`: what a change to some files (or definitions) affects, inside its repository and across the others,
  with the chain of imports to each, the tests that reach them, and whether the change reaches each consumer now or
  only once it moves its pin; and, apart, the tests that name a changed module in a string, which no import shows;
- `path`: how one file reaches another, import by import;
- `find` and `context`: the code a question names, ranked, and the snippets to hand a model.

Inside a repository a change is followed through importers and the files that take a definition through a re-export,
and through a test file too, as `conftest.py` and a test's helpers take the code for the tests that import them:
what a runner may collect is listed, `conftest.py` aside (`_reached`, `_collected`). codegraph's
`tests_for(transitive=True)` stops at a test, on purpose: a library rule adk-spec and adk-review share, which would
change only with their agreement."""

from __future__ import annotations

import ast
import re
from collections import defaultdict, deque
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from codegraph import Graph
from codegraph.extract import PYTHON, _parsed
from codegraph.link import _first_package, _packages_of, _trie  # how link reads roots: one rule for both packages
from codegraph.model import module_parts

from . import discover, search
from .manifest import LOCKED
from .model import Finding, Pin, file_of, name_of, repo_of
from .workspace import Hop, Workspace

#: When a change reaches a consumer.
NOW, ON_BUMP, ON_RELEASE, UNKNOWN = "now", "on the next pin bump", "on a release", "unknown"
#: The reaches, soonest first: `unknown` may be now.
_SOONEST = (NOW, UNKNOWN, ON_BUMP, ON_RELEASE)
#: The pins that take a dependency as it is on disk.
_FOLDERS = ("path", "editable", "workspace")
#: A snippet's most lines; the rest is said, not shown.
SNIPPET_LINES = 60
#: Where a line ends, as Python counts lines and codegraph's line numbers do: `str.splitlines` also splits at a form
#: feed and U+2028, which shifted a snippet off its definition (the code review of 0.3.0).
_LINE_END = re.compile(r"\r\n|\r|\n")
#: The most candidates a refusal names; the rest are counted.
CANDIDATES = 5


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


@dataclass(frozen=True, slots=True)
class RepoImpact:
    """What a change reaches in one repository, when (`reach`: `changed`, `now`, `on the next pin bump`, `on a
    release`, `unknown`, with why), and the tests that reach those files; apart, never among them, `mentioned`: each
    test the graph does not list that names a changed module in a string, as `<repo>/<path>:<line>` at its first such
    line (`_mentioned`)."""

    repo: str
    reach: str
    why: str
    files: tuple[Reached, ...]
    tests: tuple[str, ...]
    mentioned: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Impact:
    """What a change reaches, by repository, and what the answer is "at least" of: files not parsed on the way, steps
    that may go another way, and imports of a changed repository with no dependency declared, never followed."""

    changed: tuple[str, ...]
    repos: tuple[RepoImpact, ...]
    unknown: tuple[Finding, ...]


@dataclass(frozen=True, slots=True)
class Dependent:
    """A repository that depends on another, as its pin says; for a git pin, how many commits the dependency's HEAD
    is past it, how many it is past HEAD, and which of its library files differ between (None where git cannot
    say)."""

    repo: str
    kind: str
    rev: str
    group: str
    behind: int | None = None
    ahead: int | None = None
    changed: tuple[str, ...] | None = None


@dataclass(frozen=True, slots=True)
class Entry:
    """A definition handed to a model: its id, its lines, its code, and its neighbours' ids."""

    definition: str
    lines: str
    code: str
    neighbours: tuple[str, ...]


def dependents(workspace: Workspace, repo: str) -> tuple[tuple[Dependent, ...], tuple[Finding, ...]]:
    """Who declares a dependency on `repo`, and who imports it with none declared (never linked, said)."""
    known(workspace, repo)
    found = []
    for pin in sorted(one for one in workspace.pins if one.dependency == repo):
        behind, ahead, changed = None, None, None
        if pin.kind == "git" and pin.rev:
            behind, ahead, changed = discover.drift(_root(workspace, repo), pin.rev, workspace.repos[repo].library)
        found.append(Dependent(pin.consumer, pin.kind, pin.rev, pin.group, behind, ahead, changed))
    undeclared = tuple(one for one in workspace.findings if one.kind == "undeclared" and one.about == repo)
    return tuple(found), undeclared


def impact(
    workspace: Workspace, changes: Mapping[str, Sequence[str]], *, symbols: Iterable[str] = (), commit: str = ""
) -> Impact:
    """What a change to `changes` (repository: paths in it) reaches; given `symbols` (definitions, `path::Name` in a
    changed repository or a whole id), a first step counts only where it takes one of them, a definition inside one or
    one that holds it, or a module whole; given `commit` (the change, committed), whether a git pin holds it.
    `ValueError` for a change to no file, a repository not in the workspace, a path or a definition no changed
    repository holds (naming those it may be), or a commit given with two changed repositories, as a commit is one
    repository's."""
    _check(workspace, changes, commit)
    # A repository given with no path is not changed: it read "the change is made here" (review round 1 of 0.3.3)
    changes = {repo: paths for repo, paths in changes.items() if paths}
    changed = tuple(sorted(f"{repo}/{path}" for repo, paths in changes.items() for path in paths))
    named = {_definition(workspace, changes, one) for one in symbols}
    by_repo: dict[str, list[Reached]] = defaultdict(list)
    for one in _reached(workspace, changed, named).values():
        by_repo[repo_of(one.file)].append(one)
    own, installed = _changed_modules(workspace, changes)
    repos = []
    for repo in sorted(by_repo.keys() | changes.keys()):
        reach, why = _reach(workspace, repo, by_repo.get(repo, []), changes, commit)
        files = tuple(sorted(one for one in by_repo.get(repo, []) if one.file not in workspace.tests))
        covering = {one.file for one in by_repo.get(repo, []) if one.file in workspace.tests}
        covering |= _named_tests(
            workspace, [one.file for one in files] + [f"{repo}/{one}" for one in changes.get(repo, ())]
        )
        tests = tuple(sorted(filter(_collected, covering)))
        mentioned = _mentioned(workspace, repo, own.get(repo, set()) | installed, tests)
        repos.append(RepoImpact(repo, reach, why, files, tests, mentioned))
    repos += _mentioned_alone(workspace, changes, installed, by_repo.keys() | changes.keys(), commit)
    repos.sort(key=lambda one: one.repo)
    return Impact(changed, tuple(repos), _unknown(workspace, [one.repo for one in repos], by_repo, changes))


def path(workspace: Workspace, source: str, target: str) -> tuple[Step, ...] | None:
    """The shortest chain of imports from the file `source` (or a definition's) to the file `target` (or a
    definition's); None where there is none."""
    start, goal = _file(workspace, source), _file(workspace, target)
    for one, given in ((start, source), (goal, target)):  # a misspelt id is no answer of "no chain" (round 3)
        if one not in workspace.files:  # said as written, never cut at a `::` its name holds (0.3.1, round 2)
            roots = {f"{name}/": Path(repo.root) for name, repo in workspace.repos.items()}
            found = [*_like(given, roots, workspace.files), *_named(workspace, given)]
            raise _no_file(given, "the workspace", "give repo/path, as `workspace` lists repositories", found)
    came: dict[str, Step | None] = {start: None}
    todo = deque([start])
    while todo and goal not in came:
        here = todo.popleft()
        for hop in workspace.forward.get(here, ()):
            if hop.file not in came:
                came[hop.file] = Step(here, hop.line, hop.file, _taken(hop), hop.ambiguous)
                todo.append(hop.file)
    if goal not in came:
        return None
    chain = []
    while (step := came[goal]) is not None:
        chain.append(step)
        goal = step.source
    return tuple(reversed(chain))


def find(workspace: Workspace, text: str, limit: int = 10, *, tests: bool = False) -> list[search.Hit]:
    """The files a question names, best first, with their best definitions: those that define a name it spells as
    code first; a test counting for half, unless `tests` ranks tests as code."""
    words = search.question(text)
    demoted = frozenset() if tests else workspace.tests
    return search.search(
        words,
        workspace.file_index,
        workspace.definition_index,
        workspace.near,
        limit,
        demoted=demoted,
        named=search.defining(search.names(text), workspace.named),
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


def known(workspace: Workspace, repo: str) -> str:
    """The repository's name, where the workspace holds it; `ValueError` otherwise, naming those it holds."""
    if repo not in workspace.repos:
        raise ValueError(f"no repository {repo!r} in {workspace.root}; there are {', '.join(workspace.repos)}")
    return repo


def _definition(workspace: Workspace, changes: Mapping[str, Sequence[str]], given: str) -> str:
    """A changed definition's id: `given` whole where a changed repository holds it so, else `given` in a changed
    repository (`service/orders.py::Big` in the repository `service`, the code review of 0.3.0)."""
    for repo in sorted(changes):
        for candidate in (given, f"{repo}/{given}"):
            if repo_of(candidate) == repo and candidate in workspace.definitions:
                if file_of(candidate).partition("/")[2] not in changes[repo]:
                    raise ValueError(f"{given!r} is not in a changed file of {repo}")
                return candidate
    found = [one for one in _named(workspace, given) if repo_of(one) in changes]
    raise ValueError(f"no definition {given!r} in {', '.join(sorted(changes))}{_did_you_mean(found)}")


def _check(workspace: Workspace, changes: Mapping[str, Sequence[str]], commit: str) -> None:
    """Refuses a change asked wrongly, as `impact` says, each rule from where it was found: a change to no file
    answered "A change to :", reaching nothing (on taking Graphify's near-miss refusals, 0.3.3); a commit asked of two
    repositories read `unknown` in the one that lacks it (the simplify pass of 0.3.3); a repository the workspace
    lacks is `known`'s (0.3.0), asked first, as one given with no path read "give at least one changed file" (review
    round 2 of 0.3.3); and a path its repository lacks reached nothing (the code review of 0.3.0, round 2)."""
    for repo in changes:
        known(workspace, repo)
    if not any(changes.values()):  # a repository with none beside one with a change is no error (round 1 of 0.3.3)
        raise ValueError("give at least one changed file, by its path in the repository: a change to none reaches none")
    if commit and sum(1 for paths in changes.values() if paths) > 1:  # a commit is one repository's
        raise ValueError("give a commit with one changed repository: a commit belongs to one")
    for repo, paths in changes.items():
        held = {one.path for one in workspace.graphs[repo].files}
        for path in paths:
            if path not in held:
                found = _like(path, {"": Path(workspace.repos[repo].root)}, held, repo)
                raise _no_file(path, repo, "give the path in the repository, as git lists it", found)


def _no_file(given: str, where: str, advice: str, found: Sequence[str]) -> ValueError:
    """The refusal of a file `where` does not hold, naming the files and definitions it may be and never taking one,
    as codegraph never guesses (Graphify's `serve.py::_near_miss_message` and `affected.py::resolve_seed_outcome`);
    for a file of another language, which git lists (README.md) and the workspace does not read, saying so, as "give
    the path as git lists it" misled."""
    if not found and PurePosixPath(file_of(given)).suffix not in ("", *PYTHON):
        # "names no", not "is no": a misspelt module (`shared.modls`) reads like a file of another language
        return ValueError(f"{given!r} names no Python file in {where}, which is read for {', '.join(PYTHON)} alone")
    return ValueError(f"no file {given!r} in {where}: {advice}{_did_you_mean(found)}")


def _like(given: str, roots: Mapping[str, Path], names: Iterable[str], repo: str = "") -> list[str]:
    """The names a file given loosely may be, each form's sorted, the most exact form's first. Its forms: itself less
    a leading `./`; an absolute path under a repository's folder, as its prefix in `roots` and the path below; less
    `repo/`, for a path in `repo` given as an id; and a dotted module's two files (`a.b`: `a/b.py`, `a/b/__init__.py`;
    identifiers joined by dots, no Python file's extension: README.md is one too, its two files are none of a
    repository's, and it is said to be no Python file). Each is matched whole or as the end of a path after a `/`, so
    a path given without its repository or its first folders is found: of 4,175 paths in the owner's workspace of 20
    repositories, 31 are in two or more, so 99% have one candidate (measured before this rule). Limit: an absolute
    path is matched as written, so one given through a link (macOS's /var, for the /private/var a workspace is read
    at) names no candidate: the query layer reads no disk and follows no link (review round 3 of 0.3.3: resolving it
    did both, and a NUL in it raised the disk's own error instead of this refusal)."""
    plain = given
    while plain.startswith("./"):
        plain = plain.removeprefix("./")
    forms = list(dict.fromkeys([plain, plain.replace("\\", "/")]))  # as Windows tools print it (review round 3)
    if (written := Path(plain)).is_absolute():  # Path, not PurePosixPath: `C:\work\x.py` is one on Windows
        forms += [
            f"{prefix}{written.relative_to(root).as_posix()}"
            for prefix, root in roots.items()
            if written.is_relative_to(root)
        ]
    if repo:
        forms += [one.removeprefix(f"{repo}/") for one in forms if one.startswith(f"{repo}/")]
    modules = [one for one in forms if not one.endswith(PYTHON) and all(part.isidentifier() for part in one.split("."))]
    forms += [one.replace(".", "/") + end for one in modules for end in (".py", "/__init__.py")]
    ordered = sorted(names)
    found: dict[str, None] = {}
    for form in forms:
        found |= dict.fromkeys(one for one in ordered if one == form or one.endswith(f"/{form}"))
    return list(found)


def _named(workspace: Workspace, given: str) -> tuple[str, ...]:
    """The definitions whose qualified name, or its last part, is the name `given` ends with, after its last `::`
    (`Order`; `total` for `Order.total`), sorted (`Workspace.named`)."""
    return workspace.named.get(given.rpartition("::")[2], ())


def _did_you_mean(found: Sequence[str]) -> str:
    """The candidates a refusal names: the first few, the rest counted, as every answer says what it left out."""
    if not found:
        return ""
    more = f" ({len(found) - CANDIDATES} more)" if len(found) > CANDIDATES else ""
    return f"; did you mean: {', '.join(found[:CANDIDATES])}{more}"


def _takes(symbol: str, named: set[str]) -> bool:
    """Whether an import that takes `symbol` takes a changed definition: it, one inside it (a method of a class it
    takes), or one that holds it (an import binds the class, never its method: the code review of 0.3.0)."""
    return symbol in named or any(one.startswith(f"{symbol}.") or symbol.startswith(f"{one}.") for one in named)


def _reached(workspace: Workspace, changed: Sequence[str], symbols: set[str]) -> dict[str, Reached]:
    """Breadth first from the changed files, through importers, a test too: `conftest.py` or a helper in a tests
    folder takes the code for the tests that import it (the best-practice analysis of 0.3.2: codegraph's own
    `test_relations.py`, taking `graph` from conftest.py, was no test of link.py). Replayed on history, the tests a
    runner collects that a commit changed beside its code were named for 0.71 of codegraph's commits, 0.90 of
    adk-spec's and 0.97 of adk-review's, and for 1.00, 1.00 and 0.98 going through; the suite selected went from 62
    to 80%, 49 to 70% and 55 to 62%, as a test taking conftest.py is one of the code's. A reached `conftest.py`
    taking its whole folder's tests, for fixtures given by name, was measured and left out: one more test in
    adk-spec's history, for 92% of its suite."""
    reached: dict[str, Reached] = {}
    todo: deque[tuple[str, tuple[Step, ...]]] = deque((file, ()) for file in changed)
    seen = set(changed)
    narrowed = {file_of(one) for one in symbols}  # a named definition narrows its own file alone (round 3)
    while todo:
        here, via = todo.popleft()
        for hop in workspace.back.get(here, ()):
            if hop.file in seen:
                continue
            # Named definitions say the change is theirs alone: an import that takes a definition reaches it only by
            # taking one of them (round 2 of 0.3.1's review: `from pkg.sub import run` runs `pkg` on the way and takes
            # `run` alone); an import that takes none, a module's, counts whatever module it binds, at least (round
            # 3: `from pkg import sub` binds `sub`, not `pkg`). A change that runs at import is the file's: name none.
            narrow = not via and here in narrowed and hop.symbol and not _takes(hop.symbol, symbols)
            if narrow:
                continue
            seen.add(hop.file)
            chain = (*via, Step(hop.file, hop.line, here, _taken(hop), hop.ambiguous))
            reached[hop.file] = Reached(hop.file, len(chain), chain)
            todo.append((hop.file, chain))
    return reached


def _collected(test: str) -> bool:
    """Whether a test runner may collect the file as tests: any but `conftest.py` and a package's `__init__.py`, which
    no runner collects. Which other names it collects is the project's setting (pytest's `python_files`:
    pytest-django's `*_tests.py`), so a helper stays listed, as an answer is "at least" (review round 1 of 0.3.3:
    `test*.py` and `*_test.py` alone dropped a project's own tests)."""
    return test.rpartition("/")[2] not in {"conftest.py", "__init__.py"} and test.endswith(".py")


def _named_tests(workspace: Workspace, files: Iterable[str]) -> set[str]:
    """The tests that name a file (`test_x.py` for `x.py`), a changed one or one reached, inside its repository."""
    found = set()
    for one in files:
        repo, _, path = one.partition("/")
        graph = workspace.graphs.get(repo)
        found |= {f"{repo}/{test}" for test in graph.tests_for(path)} if graph else set()
    return found


def _mentioned(workspace: Workspace, repo: str, names: Collection[str], listed: Collection[str]) -> tuple[str, ...]:
    """Each test of `repo` that names one of the changed modules `names` in a string its code uses (`_naming`), as
    `id:line` at its first such line (one a test, not one a mention: adk-review's test_failures.py names
    `adk_review.push` 20 times), sorted; none in a test the graph lists already, nor in `conftest.py`, which no runner
    collects. Graphify's `cmd_callers` lists what a text search finds and the graph lacks under a heading of its own,
    never in the graph's answer: a string is read, never resolved, so these are tests to check. Replayed on
    adk-review's history (568 commits changing code and tests), it found 10 of the 32 changed tests `impact` missed,
    each an `importlib.import_module("...")`, and listed 11 tests the commit did not change, 8 of them using the
    module; on adk-spec's, none found and none listed; 15-117 ms per module, as a test is parsed only where its text
    holds a name."""
    texts = workspace.texts.get(repo, {})
    found: dict[str, int] = {}
    for test in workspace.tests:
        if repo_of(test) != repo or test in listed or not _collected(test):
            continue
        text = texts.get(test.partition("/")[2], "")
        if any(name in text for name in names) and (line := _naming(text, names)) is not None:  # parsed where named
            found[test] = line
    return tuple(f"{test}:{line}" for test, line in sorted(found.items()))


def _changed_modules(
    workspace: Workspace, changes: Mapping[str, Sequence[str]]
) -> tuple[dict[str, set[str]], set[str]]:
    """The changed files' modules (`_import_names`), found once for every repository an answer holds: each changed
    repository's, which its own tests may name, and those of the changed repositories' libraries, the files installed
    under them, which any repository's tests may name. Only the changed files' names, not those of the files the
    change reaches."""
    own: dict[str, set[str]] = {}
    installed: set[str] = set()
    for origin, paths in changes.items():
        library = set(workspace.repos[origin].library)
        names = _import_names(workspace.graphs[origin], paths)
        own[origin] = set(names.values())
        installed |= {name for path, name in names.items() if path in library}
    return own, installed


def _import_names(graph: Graph, paths: Iterable[str]) -> dict[str, str]:
    """The dotted name Python imports each file by: from the top of its chain of packages, as codegraph's link reads
    roots (`link._packages_of`), so `src/shared/models.py` is `shared.models`. Dotted names alone: a module in a plain
    folder, `config`, would match any test's string "config" (on joining 0.3.3: every case of the measured gain was
    dotted). None for a file below a tree's top that is a package: it is imported under the name of the folder that
    holds the tree."""
    trie = _trie(_packages_of(one.path for one in graph.files))
    found = {}
    for path in paths:
        parts = module_parts(path)
        if path.endswith(PYTHON) and (top := _first_package(trie, parts)) and len(parts) - top >= 1:
            found[path] = ".".join(parts[top - 1 :])
    return found


def _naming(text: str, names: Collection[str]) -> int | None:
    """The first line of a file's strings that names one of the modules, or one under it (`pkg.push`, `pkg.push.run`),
    never an entry point (`pkg.push:run`); None where none does. A string that is a statement alone, a docstring or an
    f-string among them, does nothing, so it is no use of a module, nor is a format spec's text (`f"{a:pkg.push}"`:
    review round 2 of 0.3.3); `ast.walk` meets the statement or the field before its string, and keeps no recursion
    over input."""
    tree, _why = _parsed(text)
    if tree is None:
        return None
    alone: set[ast.expr] = set()
    fields: set[ast.expr] = set()  # an f-string's literal parts: `f"pkg.push.{name}"` loads a module under pkg.push
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr):
            alone.add(node.value)
            if isinstance(node.value, ast.JoinedStr | ast.TemplateStr):
                alone.update(node.value.values)
        elif isinstance(node, ast.FormattedValue | ast.Interpolation) and isinstance(node.format_spec, ast.JoinedStr):
            alone.update(node.format_spec.values)
        elif isinstance(node, ast.JoinedStr | ast.TemplateStr):  # a t-string's too (PEP 750: review round 2 of 0.3.3)
            # only its first piece may start a name, and one a field follows (review round 3: `f"{prefix}pkg.push"`)
            alone.update(node.values[1:])
            if len(node.values) > 1:
                fields.add(node.values[0])
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node not in alone
            and any(_names_module(node.value, name, node in fields) for name in names)
        ):
            found.add(node.lineno)
    return min(found, default=None)


def _names_module(value: str, name: str, field: bool) -> bool:
    """Whether a string is the module's dotted name or one under it, dotted identifiers alone: prose starting with it
    ("pkg.push. failed to load") is no use of it, nor an entry point (`pkg.push.run:main`); an f-string's literal part
    may end in the dot before its field (an outside audit of 0.3.3's develop), under a module below it too
    (`f"pkg.push.sub.{name}"`: review round 2 of 0.3.3); a part a field follows names it only where it ends in that
    dot (`f"pkg.push{suffix}"` is another name: review round 3 of 0.3.3)."""
    if field:
        if not value.endswith("."):
            return False
        value = value[:-1]
    rest = value.removeprefix(f"{name}.")
    return value == name or (rest != value and all(part.isidentifier() for part in rest.split(".")))


def _reach(
    workspace: Workspace, repo: str, reached: Sequence[Reached], changes: Mapping[str, Sequence[str]], commit: str
) -> tuple[str, str]:
    """When the change reaches a repository: at once in its own; else the soonest `_reach_of` says for a changed
    repository it takes, `unknown` before a pin's, as it may be now (an outside audit of 0.3.2: the one reached first
    was asked alone, so a consumer taking one change now and another on the next pin bump read as the later)."""
    if repo in changes or not reached:
        return "changed", "the change is made here"
    return _soonest(workspace, repo, {repo_of(one.via[0].target) for one in reached}, commit)


def _soonest(workspace: Workspace, consumer: str, origins: Iterable[str], commit: str) -> tuple[str, str]:
    """The soonest a change in one of `origins` reaches `consumer` (`_reach_of`)."""
    reaches = (_reach_of(workspace, consumer, one, commit) for one in sorted(origins))
    return min(reaches, key=lambda one: _SOONEST.index(one[0]))


def _mentioned_alone(
    workspace: Workspace,
    changes: Mapping[str, Sequence[str]],
    installed: Collection[str],
    answered: Collection[str],
    commit: str,
) -> list[RepoImpact]:
    """The repositories no import of the change reaches, each whose pin names a changed one, where a test names a
    changed module in a string (`_mentioned`), with when the change reaches them: read only where an import reached,
    a dependent whose tests load a module by its name alone was never listed (review round 1 of 0.3.3)."""
    origins: dict[str, set[str]] = defaultdict(set)
    for pin in workspace.pins:
        if pin.dependency in changes and pin.consumer not in answered:
            origins[pin.consumer].add(pin.dependency)
    found = []
    for repo, taken in sorted(origins.items()):
        if mentioned := _mentioned(workspace, repo, installed, ()):
            found.append(RepoImpact(repo, *_soonest(workspace, repo, taken, commit), (), (), mentioned))
    return found


def _reach_of(workspace: Workspace, consumer: str, origin: str, commit: str) -> tuple[str, str]:
    """When a change in `origin` reaches `consumer`: by the consumer's own pin on it, declared or in its lock, which
    is what it installs; else, through folders alone (each taking the next as it is on disk), now; else not known. A
    step through a re-export skips the repository between, and a pin there says nothing of `origin`'s commit (the code
    review of 0.3.0, round 2: either made a consumer two repositories away `unknown`)."""
    held = sorted(
        (one for one in workspace.pins if (one.consumer, one.dependency) == (consumer, origin)),
        key=lambda one: (one.group != "", one.group == LOCKED, one),
    )
    if held:
        return _pin_reach(workspace, held[0], commit)
    if through := _through_folders(workspace, consumer, origin):
        return NOW, f"{consumer} takes {origin} through {', '.join(through)}, each as a folder"
    return UNKNOWN, f"{consumer} takes {origin} through another repository, and no lock of its own pins it"


def _through_folders(workspace: Workspace, consumer: str, origin: str) -> list[str]:
    """The repositories between, where folder pins alone lead from the consumer to `origin`; none where they do not."""
    came: dict[str, str] = {consumer: ""}
    todo = deque([consumer])
    while todo:
        here = todo.popleft()
        for pin in sorted(one for one in workspace.pins if one.consumer == here and one.kind in _FOLDERS):
            if pin.dependency not in came:
                came[pin.dependency] = here
                todo.append(pin.dependency)
    if origin not in came:
        return []
    between, at = [], came[origin]
    while at and at != consumer:
        between.append(at)
        at = came[at]
    return list(reversed(between))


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
    workspace: Workspace,
    answered: Iterable[str],
    by_repo: Mapping[str, list[Reached]],
    changes: Mapping[str, Sequence[str]],
) -> tuple[Finding, ...]:
    """What the answer is "at least" of, as findings: the files not parsed in each repository it holds, those
    `_mentioned_alone` adds too, as a test there that does not parse may name a changed module (review round 2 of
    0.3.3)."""
    found = []
    for repo in sorted(answered):
        if unparsed := workspace.graphs[repo].unparsed():
            detail = f"{len(unparsed)} file(s) not parsed, e.g. {unparsed[0].path} ({unparsed[0].why})"
            found.append(Finding("unparsed", repo, 0, detail))
    steps = {step for reached in by_repo.values() for one in reached for step in one.via if step.ambiguous}
    found += [
        Finding("ambiguous", step.source, step.line, f"may import {step.target}, one of several answers")
        for step in sorted(steps)
    ]
    found += [one for one in workspace.findings if one.kind == "undeclared" and one.about in changes]
    return tuple(found)


def _entry(workspace: Workspace, identifier: str, hits: Sequence[search.Hit]) -> Entry | None:
    repo, file = repo_of(identifier), _file(workspace, identifier)
    path, qualname = file.partition("/")[2], "" if file == identifier else name_of(identifier)
    text = workspace.texts.get(repo, {}).get(path)
    graph = workspace.graphs.get(repo)
    if text is None or graph is None:
        return None
    lines = _LINE_END.split(text)
    held = next((one for one in graph.definition(qualname) if one.path == path and one.qualname == qualname), None)
    first, last = (held.first, held.last) if held else (1, min(len(lines), 30))
    shown = lines[first - 1 : min(last, first + SNIPPET_LINES - 1)]
    more = last - first + 1 - len(shown)
    code = "\n".join(shown) + (f"\n# ... {more} more line(s)" if more > 0 else "")
    ranked = {hit.file: hit.rank for hit in hits}
    near = sorted(workspace.near.get(file, ()), key=lambda one: (ranked.get(one, len(ranked) + 1), one))
    return Entry(identifier, f"{file}:{first}-{last}", code, tuple(near[:4]))


def _file(workspace: Workspace, identifier: str) -> str:
    """The file an id names: itself where it is a file's, as `d/a::b.py` is on POSIX (an outside review of 0.3.0,
    F6), else the file of the definition it names."""
    return identifier if identifier in workspace.files else file_of(identifier)


def _taken(hop: Hop) -> str:
    """What an import takes from the hop's imported file, as a step says it: nothing from a package it only runs on
    the way."""
    return "" if hop.ran else hop.symbol


def _root(workspace: Workspace, repo: str) -> Path:
    return Path(workspace.repos[repo].root)
