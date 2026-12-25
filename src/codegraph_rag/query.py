"""The questions a workspace answers, each with its evidence (`path:line`) and with what it is "at least" of:

- `dependents`: who depends on a repository, how, and how far behind its HEAD each pin is;
- `impact`: what a change to some files (or definitions) affects, inside its repository and across the others,
  with the chain of imports to each, the tests that reach them, and whether the change reaches each consumer now or
  only once it moves its pin; and, apart, the tests that name a changed module in a string, which no import shows,
  and the documents that name the changed code (`docs.py`) and the files its repository's history says usually
  change with it;
- `path`: how one file reaches another, import by import;
- `connections`: every connection of a file, a definition, a folder or a repository, typed and both ways, its calls
  and uses among them;
- `callers`: who calls a definition (or a file's, a folder's, a repository's), directly or on through its callers,
  each with its chain of calls, and the calls no graph resolves that are named like it, apart, as are the uses that
  read it as a value;
- `callees`: what a definition (or a file's, a folder's, a repository's code) calls, directly or on down through
  what they call, each with its chain, the calls no graph resolves in the code read counted;
- `find` and `context`: the code a question names, ranked, and the snippets to hand a model;
- `impact_of_diff`: `impact` of the change git's diff says, each changed line of code mapped to the innermost
  definition holding it;
- `bump`: what the next bump of a consumer's git pin breaks in its code, by codegraph's `diff` of its graph with the
  dependency at the pinned commit and as read now.

Inside a repository a change is followed through importers and the files that take a definition through a re-export,
and through a test file too, as `conftest.py` and a test's helpers take the code for the tests that import them:
what a runner may collect is listed, `conftest.py` aside (`_reached`, `Workspace.collected`). codegraph's
`tests_for(transitive=True)` stops at a test, on purpose: a library rule adk-spec and adk-review share, which would
change only with their agreement."""

from __future__ import annotations

import ast
import difflib
import re
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from codegraph import BrokenImport, BrokenUse, Delta, File, FileFacts, Graph, Import, Misfit, Symbol, Use, diff
from codegraph.config import NAMES
from codegraph.extract import PYTHON, _parsed, symbols_of
from codegraph.link import _first_package, _packages_of, _trie  # how link reads roots: one rule for both packages
from codegraph.model import _EVERY_CLASS, _private, module_parts
from codegraph.reach import code_lines, dispatched, innermost, within  # the core's rules: the mapping, the overrides

from . import discover, link, search
from .calls import (
    CALLS,
    VERBS,
    Affected,
    CountedStep,
    PossibleCall,
    Ref,
    UseIndex,
    UseStep,
    as_step,
    called_names,
    down,
    elsewhere,
    first_call,
    how,
    names_of,
    possible,
    unwritten,
    walk,
)
from .link import dependencies
from .manifest import LOCKED
from .model import Finding, FindingKind, Pin, Repo, at_least_one, file_of, name_of, outer_of, repo_of
from .packages import Exported, exported
from .workspace import Hop, Workspace

#: When a change reaches a consumer; `CHANGED`, the repository the change is made in.
NOW, ON_BUMP, ON_RELEASE, UNKNOWN = "now", "on the next pin bump", "on a release", "unknown"
CHANGED = "changed"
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
#: How close a name must be to one the workspace defines, ignoring case, to be named in a refusal where nothing else is
#: (difflib's ratio): measured on codegraph, adk-spec and adk-review (the read-only audit of 2026-12-23), at 0.8
#: `Graph.calers`, `lnk` and `Workspce.open` named the names meant, and `README.md`, `pyproject.toml` and `nosuch`
#: none; at difflib's own 0.6, `README.md` named `renamed`. In the one file an id names, difflib's own (`_not_defined`).
CLOSE = 0.8
#: Where a refusal says the ids are found: the search answers by id, as no listing of the workspace does.
FINDS = "find_code (the command find) gives ids"
#: A file usually changes with a changed one where the two changed together in at least `SUPPORT` commits, and in at
#: least `CONFIDENCE` of the changed file's; `TOGETHER` such files are listed at most (`_changed_with`).
SUPPORT, CONFIDENCE, TOGETHER = 2, 0.5, 5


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
    line (`_mentioned`); `docs`: each document of a changed repository that names the changed code, as
    `<repo>/<path>:<line>` at its first such line (`_documents`); and, in a changed repository, `changed_with`: the
    files its history says usually change with the change, which the answer does not list already (`_changed_with`)."""

    repo: str
    reach: str
    why: str
    files: tuple[Reached, ...]
    tests: tuple[str, ...]
    mentioned: tuple[str, ...] = ()
    docs: tuple[str, ...] = ()
    changed_with: tuple[CoChange, ...] = ()
    #: Given changed definitions, the answer by definition (`_by_definition`), beside the answer by file and narrower:
    #: the definitions (a file's id for its module's own code) that may run or use a changed one, each with its chain;
    #: the tests that reach them; and the calls no graph resolves, in the files either answer lists, named like a
    #: changed definition, which may run it (never callers: leads to check).
    definitions: tuple[Affected, ...] = ()
    definition_tests: tuple[str, ...] = ()
    possible: tuple[PossibleCall, ...] = ()
    #: Given changed definitions, apart again: each method here that overrides a changed one (`_overridden`), which a
    #: call dispatching to it may run instead, source before tests: a lead to check, never a user.
    overrides: tuple[Override, ...] = ()


@dataclass(frozen=True, slots=True, order=True)
class Override:
    """A method that overrides a changed one, by ids, across repositories: `changed`, the changed method; `override`,
    the definition of its name in a class below its own (`UseIndex.overrides`, the rule connections' "overridden in"
    reads), at its first `line`, which a call dispatching to `changed` may run instead. codegraph's `reach.Override`,
    read on the workspace, where no side is asked (the principal audit of 2026-12-15, validated)."""

    changed: str
    override: str
    line: int


@dataclass(frozen=True, slots=True, order=True)
class CoChange:
    """A file that usually changes with a changed one, from the repository's history, never from the graph: `file`
    changed in `together` of the `commits` that changed the changed file `changed`."""

    file: str
    together: int
    commits: int
    changed: str


@dataclass(frozen=True, slots=True)
class Impact:
    """What a change reaches, by repository, and what the answer is "at least" of: files not parsed on the way, steps
    that may go another way, and imports of a changed repository with no dependency declared, never followed."""

    changed: tuple[str, ...]
    repos: tuple[RepoImpact, ...]
    unknown: tuple[Finding, ...]
    #: The changed definitions given, by id, whose answer by definition each repository's holds.
    symbols: tuple[str, ...] = ()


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
    """A definition handed to a model: its id, its lines, its code, its neighbours' ids, and the tests that reach its
    file (`_tests_of`)."""

    definition: str
    lines: str
    code: str
    neighbours: tuple[str, ...]
    tests: tuple[str, ...] = ()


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
    one that holds it, or a module whole, and each repository's answer holds the answer by definition too
    (`_by_definition`); given `commit` (the change, committed), whether a git pin holds it. `ValueError` for a change
    to no file, a repository not in the workspace, a path or a definition no changed repository holds (naming those it
    may be), a commit given with two changed repositories, as a commit is one repository's, or one git is never given
    or an answer cannot print (`_commit_asked`)."""
    _check(workspace, changes, commit)
    # A repository given with no path is not changed: it read "the change is made here" (review round 1 of 0.3.3)
    changes = {repo: paths for repo, paths in changes.items() if paths}
    changed = tuple(sorted(f"{repo}/{path}" for repo, paths in changes.items() for path in paths))
    named = {_definition(workspace, changes, one) for one in symbols}
    by_repo: dict[str, list[Reached]] = defaultdict(list)
    reached = _reached(workspace, changed, named)
    for one in reached.values():
        by_repo[repo_of(one.file)].append(one)
    level, origins, far = _by_definition(workspace, named, {*changed, *reached}) if named else ({}, {}, [])
    own, installed = _changed_modules(workspace, changes)
    repos = []
    for repo in sorted(by_repo.keys() | changes.keys() | level.keys()):
        if repo in by_repo or repo in changes:
            reach, why = _reach(workspace, repo, by_repo.get(repo, []), changes, commit)
        else:  # reached by a use alone, no import: `importlib.import_module("shared.models")`'s module
            reach, why = _soonest(workspace, repo, origins.get(repo, ()), commit)
        files = tuple(sorted(one for one in by_repo.get(repo, []) if one.file not in workspace.tests))
        covering = {one.file for one in by_repo.get(repo, []) if one.file in workspace.tests}
        covering |= _named_tests(
            workspace, [one.file for one in files] + [f"{repo}/{one}" for one in changes.get(repo, ())]
        )
        tests = tuple(sorted(covering & workspace.collected))
        mentioned = _mentioned(workspace, repo, own.get(repo, set()) | installed, tests)
        documents = _documents(workspace, repo, changes.get(repo, ()), named)
        listed = {*changed, *(one.file for one in files), *tests, *(one.rpartition(":")[0] for one in mentioned)}
        together = _changed_with(workspace, repo, changes.get(repo, ()), listed)
        repos.append(
            RepoImpact(repo, reach, why, files, tests, mentioned, documents, together, *level.get(repo, _NO_LEVEL))
        )
    repos += _mentioned_alone(workspace, changes, installed, by_repo.keys() | changes.keys() | level.keys(), commit)
    repos.sort(key=lambda one: one.repo)
    unknown = _unknown(workspace, [one.repo for one in repos], by_repo, changes) + tuple(far)
    return Impact(changed, tuple(repos), unknown, tuple(sorted(named)))


def callers(
    workspace: Workspace,
    identifier: str,
    *,
    transitive: bool = False,
    tests: bool = False,
    max_depth: int | None = None,
) -> Callers:
    """Who calls the definition `identifier` names, or a file's, a folder's or a repository's definitions, from outside
    it: the calls, decorators and pytest fixture requests that may run it (codegraph's `callers`, across repositories:
    a dispatching call to what it overrides, a call of a class whose `__init__` it is), each caller once with its
    chain, nearest first, then by id; with `transitive`, who calls those, and on; with `max_depth`, on that many calls
    away at most, `transitive` or not; the tests left out unless `tests` (a helper or a fixture in a test folder is a
    caller, as it is an importer). Apart, `values`: each use that reads it as a value from outside it (`_values`);
    and `possible`: the calls no graph resolves named like it, in the files that reach it by imports (`_reached`) or
    hold a caller, which may call it, those elsewhere counted in `unknown`. Nearest first: sorted by id, the 462
    transitive callers of codegraph's `link` cut at the answer's limit kept 38, 7-10 calls away, and dropped both that
    call it directly (the audit of 0.4.0). `ValueError` for an id that names nothing exactly, naming what it may be, as
    `connections` refuses, and for a `max_depth` below 1."""
    if max_depth is not None:
        at_least_one(max_depth=max_depth)
    subject = _subject(workspace, identifier)
    index = workspace.calls
    leave = frozenset() if tests else workspace.collected
    starts = _ends(index, subject)
    deep = transitive or max_depth is not None
    depth = max_depth if deep else 1
    found = walk(index, starts, kinds=CALLS, leave=leave, inside=subject.holds, max_depth=depth)
    narrowed = {subject.definition} if subject.definition else set()  # a file's, a folder's: every import counts
    files = {*subject.files, *_reached(workspace, sorted(subject.files), narrowed)}
    files |= {_file(workspace, one) for one in found}
    listed, far = possible(index, _defined(index, subject), files - leave)
    listed = tuple(one for one in listed if not subject.holds(one.user))
    far = [one for one in far if one.file not in leave and not subject.holds(one.user)]
    repos, consumers = _repos_of(workspace, subject)
    unknown = _unparsed(workspace, repos | consumers | {repo_of(one) for one in found}, FOLLOWED)
    unknown += _ambiguous_uses(found.values())
    unknown += elsewhere(far, "files that do not reach it by imports", "an object passed in may call it there too")
    unknown += unwritten(index, narrowed)
    values = _values(workspace, starts, leave, subject)
    tested = _test_callers(index, starts, leave, subject)
    nearest = _nearest(found.values())
    return Callers(subject.id, subject.kind, deep, tests, nearest, listed, tuple(unknown), values, max_depth, tested)


@dataclass(frozen=True, slots=True)
class Callers:
    """Who calls `subject` (a `kind` as `connections` reads it): each caller with its chain of calls, from the subject
    outward, nearest first, directly or, where `transitive`, on through its callers (`max_depth` calls away at most,
    where given), the tests among them where `tests`; `possible`, the calls no graph resolves that are named like it,
    which may call it, apart; what the answer is at least of; and, apart again, `values`: each use that reads it as a
    value, a step of the subject's, which calls nothing there but may run it later, or a patch's target, which replaces
    it, as no record marks a patch (review round 2 of 0.4.1)."""

    subject: str
    kind: str
    transitive: bool
    tests: bool
    callers: tuple[Affected, ...]
    possible: tuple[PossibleCall, ...]
    unknown: tuple[Finding, ...]
    values: tuple[CountedStep, ...] = ()
    max_depth: int | None = None
    #: Where the tests were left out, how many of their definitions call the subject directly: "0 caller(s)" alone read
    #: as code nothing runs, where only a test called it (the read-only audit of 2026-12-23, P2).
    test_callers: int = 0


def _test_callers(index: UseIndex, starts: Iterable[str], leave: frozenset[str], subject: Subject) -> int:
    """How many users in the files `leave` holds (the tests a runner collects, where they are left out) call one of
    `starts` directly, from outside the subject, as `walk`'s first step would read them with the tests in."""
    return len(
        {
            ref.user
            for end in starts
            for ref in index.into.get(end, ())
            if ref.kind in CALLS and ref.file in leave and not subject.holds(ref.user)
        }
    )


def callees(
    workspace: Workspace,
    identifier: str,
    *,
    transitive: bool = False,
    tests: bool = False,
    max_depth: int | None = None,
) -> Callees:
    """What the definition `identifier` names calls, or a file's, a folder's or a repository's code, outside it: each
    call, decorator and pytest fixture request that may run a definition (codegraph's `callees`, resolved, across
    repositories through the links' uses: a call of a class runs its `__init__` and `__new__`, a dispatching call may
    run each override, each said `through` what it reaches, as `callers` reads the same uses the other way), each
    callee once with its chain from the subject down, nearest first, then by id; with `transitive`, what those call,
    and on; with `max_depth`, that many calls down at most, `transitive` or not; the code of the tests a runner
    collects left out unless `tests`, a folder's or a repository's own among them, but a file or a definition asked by
    name (`_read`). A definition's own code, as `connections` reads it: a class's methods are their own, asked of each
    or of the file. What it is at least of: the calls no graph resolves in the code walked, counted,
    never callees; the files not parsed; each call that may reach another file. "What does it call" had no answer past
    one step, `connections`' (the audit of 0.4.0). `ValueError` as `callers` refuses."""
    if max_depth is not None:
        at_least_one(max_depth=max_depth)
    subject = _subject(workspace, identifier)
    index = workspace.calls
    leave = frozenset() if tests else workspace.collected
    deep = transitive or max_depth is not None
    depth = max_depth if deep else 1
    found = down(index, _users(index, subject, leave), leave=leave, inside=subject.holds, max_depth=depth)
    walked = {one for one, held in found.items() if one in index.kinds and (depth is None or held.hops < depth)}
    repos = {repo_of(one) for one in subject.files} | {repo_of(one) for one in found}
    unresolved = _unresolved_down(index, subject, walked, leave)
    unknown = _unparsed(workspace, repos, FOLLOWED) + _ambiguous_uses(found.values()) + unresolved
    return Callees(subject.id, subject.kind, deep, tests, _nearest(found.values()), tuple(unknown), max_depth)


@dataclass(frozen=True, slots=True)
class Callees:
    """What `subject` (a `kind` as `connections` reads it) calls: each callee with its chain of calls from the subject
    down, nearest first, directly or, where `transitive`, on through what they call (`max_depth` calls down at most,
    where given), the tests' code among them where `tests`; and what the answer is at least of."""

    subject: str
    kind: str
    transitive: bool
    tests: bool
    callees: tuple[Affected, ...]
    unknown: tuple[Finding, ...]
    max_depth: int | None = None


def _nearest(found: Iterable[Affected]) -> tuple[Affected, ...]:
    """Callers or callees nearest first, then by id: a list cut at its end keeps the nearest, and each line's step
    leads to one listed above it."""
    return tuple(sorted(found, key=lambda one: (one.hops, one.definition, one.via)))


def _values(
    workspace: Workspace, ends: Iterable[str], leave: Collection[str], subject: Subject
) -> tuple[CountedStep, ...]:
    """Each use that reads one of `ends` as a value, from outside the subject and the files of `leave`: a function
    passed on (`pool.map(f, rows)`, a callback, a `key=`), kept in a registry or compared. It calls nothing there, so it
    is no caller, but it may run it later, where no graph follows; it is the graph's own evidence, resolved, unlike a
    possible caller. Measured on twelve repositories, 1,031 of 26,762 functions (3.9%) had no caller and such a read,
    and their `callers` read "0 caller(s), 0 possible" (the audit of 0.4.0: `records._chunk`, passed to `pool.map`).
    The read half of a call written past it is none (`_called_past`)."""
    index = workspace.calls
    reads = {
        as_step(ref, end)
        for end in ends
        for ref in index.into.get(end, ())
        if ref.kind == "read" and ref.file not in leave and not subject.holds(ref.user)
    }
    return tuple(sorted(index.counted(one) for one in reads if not _called_past(workspace, one)))


def _called_past(workspace: Workspace, read: UseStep) -> bool:
    """Whether a read is the read half of a call or a decorator written past what it reads: codegraph makes two records
    of `f.cache_clear()`, a read of `f` and the call, which no graph resolves or one outside does, by one user at one
    line under one name, found in that user's own graph (review round 1 of 0.4.1: such a read was said read as a value,
    not called, which it is not: it reads `f` to call what `f` holds). Only a call `unresolved` or `external` is so,
    and only where no link resolves it to what the read reaches: in `f(f)`, the call reaches `f`, in the user's graph
    or, `f` another repository's, through the links, and the read beside it, of the same user, line and name, is a
    value (review round 2 of 0.4.1). So is the read beside a call reaching another definition there: `Made()` of a
    type alias `Made = Order` reads `Made` to call `Order` (codegraph 0.5.3; review round 1 of 0.5.3: listed as a
    value of `Made`, where before 0.5.3 it was its caller). A limit, named: where the alias is also passed as a value
    on that line (`register(Made, Made())`), the two reads are one record, as `link` makes them alike, so that value is
    left out too (review round 2 of 0.5.3: telling them apart would change a record's shape, adk-review's contract;
    measured for 0.5.3: none in the standard library, site-packages, adk-spec, adk-review or codegraph, by a text scan
    of each line holding a call through a variable that reaches a class)."""
    repo, _, user = read.user.partition("/")
    graph = workspace.graphs.get(repo)
    calls = graph.callees(user) if graph is not None else ()
    written = (read.line, read.name)
    if not any((one.line, one.name) == written and _past_it(one, repo, read.used) for one in calls):
        return False
    reached = workspace.calls.into.get(read.used, ())
    return not any((ref.user, ref.line, ref.name) == (read.user, *written) and ref.kind in _PAST for ref in reached)


def _past_it(call: Use, repo: str, used: str) -> bool:
    """Whether a call or a decorator in its own graph goes past what a read beside it reaches (`used`, a workspace
    id): resolved nowhere or outside, or reaching a definition other than it, by the graph's id under `repo`."""
    if call.kind not in _PAST:
        return False
    return call.status in _NOWHERE or (bool(call.symbol) and f"{repo}/{call.symbol}" != used)


#: The kinds of use a read past a definition is written beside, and the statuses of one past it in its own graph: what
#: `_called_past` reads.
_PAST = frozenset({"call", "decorator"})
_NOWHERE = frozenset({"unresolved", "external"})


def _users(index: UseIndex, subject: Subject, leave: frozenset[str]) -> list[str]:
    """Whose code `callees` reads: a definition's own; else each user in the subject's files it reads (`_read`), a
    definition or a file's module code."""
    if subject.definition:
        return [subject.definition]
    return sorted({ref.user for file in _read(subject, leave) for ref in index.out.get(file, ())})


def _read(subject: Subject, leave: frozenset[str]) -> frozenset[str]:
    """The subject's files whose code is read: a folder's or a repository's but the tests of `leave`, those a runner
    collects where `tests` is not given (review round 1 of 0.4.1: `callees` of a repository listed what only its tests
    call, and counted their calls no graph resolves); a file or a definition asked by name, whatever it is."""
    return subject.files if subject.kind in ("file", "definition") else subject.files - leave


def _unresolved_down(
    index: UseIndex, subject: Subject, walked: Collection[str], leave: frozenset[str]
) -> list[Finding]:
    """The calls no graph resolves in the code `callees` read, counted, never callees: the subject's own, which may
    call more than its answer lists, and its callees' that it walked through, which may too."""
    theirs = [ref for ref in index.unresolved if ref.user in walked]
    found = _unresolved_mine(index, subject, leave)
    if theirs:
        said = f"{len(theirs)} call(s) in its callees' code resolve to no definition, e.g. {first_call(theirs)}"
        found.append(Finding("unresolved", subject.id, 0, f"{said}: they may call more"))
    return found


def _ends(index: UseIndex, subject: Subject) -> list[str]:
    """What a use of the subject reaches: a definition itself; else each definition and file in it a use reaches."""
    return [subject.definition] if subject.definition else sorted(end for end in index.into if subject.holds(end))


def _defined(index: UseIndex, subject: Subject) -> list[str]:
    """The subject's definitions: a definition itself; else each its files hold."""
    return [subject.definition] if subject.definition else [one for one in index.kinds if subject.holds(one)]


def _repos_of(workspace: Workspace, subject: Subject) -> tuple[set[str], set[str]]:
    """The subject's repositories, and each that depends on one of them, where an import may reach it."""
    repos = {repo_of(one) for one in subject.files}
    return repos, {name for name, held in dependencies(workspace.pins).items() if held & repos}


#: The answer by definition in one repository: its definitions, its tests, its possible calls and the overrides of a
#: changed method, as `RepoImpact` holds them.
_Level = tuple[tuple[Affected, ...], tuple[str, ...], tuple[PossibleCall, ...], tuple[Override, ...]]
_NO_LEVEL: _Level = ((), (), (), ())


def _by_definition(
    workspace: Workspace, named: set[str], scope: set[str]
) -> tuple[dict[str, _Level], dict[str, set[str]], list[Finding]]:
    """The answer by definition of a change to `named` (and each definition inside one, `_inside`), by repository: the
    definitions that may run or use one, transitively (codegraph's `used_by(transitive=True)`, across repositories
    through the links' uses and on in each consumer), each by its chain; the tests that reach them
    (`_tests_by_definition`); and the calls no graph resolves named like a changed one, in the files `scope` (the answer
    by file's) or this answer lists, apart, and those elsewhere counted as findings. Beside it, by repository, the
    changed repositories its chains start from, a test's too, for when the change reaches one no import of it does
    (review round 1 of 0.4.0, F1: read from the code's chains alone, a repository reached through its tests alone had
    none, and `min()` of nothing raised). Narrower than the answer by file, which it never replaces: a file that imports
    a changed one and uses none of the changed definitions, by any use a graph resolves, is in that answer alone.
    Replayed on 223 commits of codegraph, adk-spec and adk-review that change a function's body, against what the commit
    or its next three changed: 3.2, 4.5 and 7.6 code files listed for 8.1, 10.2 and 24.1 by file, 7.5, 21.7 and 7.6
    tests for 9.9, 30.3 and 11.6, at about the same precision; recall 0.09-0.16 lower on tests and 0.15-0.49 on code
    files, 97% of the code files left out holding no resolved use of the code the change runs and no unresolved call
    named like it. The possible callers added 0.03 of adk-review's tests and nothing elsewhere."""
    index = workspace.calls
    starts = _inside(workspace, named)
    found = walk(index, starts)
    code = [one for one in found.values() if _file(workspace, one.definition) not in workspace.tests]
    affected = starts | {one.definition for one in code}
    tested = {file for one in found.values() if _is_test(workspace, file := _file(workspace, one.definition))}
    tested |= _tests_by_definition(workspace, {_file(workspace, one) for one in affected}, affected)
    listed, far = possible(index, starts, {*scope, *(_file(workspace, one) for one in found), *tested})
    held: dict[str, tuple[list[Affected], list[str], list[PossibleCall], list[Override]]] = defaultdict(
        lambda: ([], [], [], [])
    )
    origins: dict[str, set[str]] = defaultdict(set)
    for one in found.values():
        origins[repo_of(one.definition)].add(repo_of(one.via[0].used))
    for one in code:
        held[repo_of(one.definition)][0].append(one)
    for test in tested:
        held[repo_of(test)][1].append(test)
    for call in listed:
        if call.user not in starts:
            held[repo_of(call.user)][2].append(call)
    for over in _overridden(workspace, named):
        held[repo_of(over.override)][3].append(over)
        origins[repo_of(over.override)].add(repo_of(over.changed))
    level = {
        repo: (tuple(sorted(a)), tuple(sorted(b)), tuple(sorted(c)), tuple(d)) for repo, (a, b, c, d) in held.items()
    }
    then = "an object passed in may run a changed definition there too"
    unknown = elsewhere(far, "files the change does not reach", then)
    return level, dict(origins), unknown + unwritten(index, named)


def _overridden(workspace: Workspace, named: Collection[str]) -> list[Override]:
    """Each override of a changed method, across repositories (`UseIndex.overrides`): what a call dispatching to the
    method may run instead, so a review sees whether each still agrees, as codegraph's `impact` lists them
    (`reach.Override`; adk-review, amb #1247, #1249); this package's impact named the dispatching call's user, never the
    override (the principal audit of 2026-12-15, validated). Of the methods named alone, never those `_inside` adds (a
    class's decorator changed would list each override of each of its methods); one the change changes too is none;
    one in a test file only where a call dispatching to the method may meet it, codegraph's `_Ways`, as `UseIndex`
    keeps such an override among what a use may run (`_dispatched`). Source before tests, then by ids."""
    index = workspace.calls
    found = [
        Override(changed, other, held.first)
        for changed in sorted(named)
        if index.kinds.get(changed) == "method"
        for other in index.overrides(changed)
        if other not in named
        and (file_of(other) not in workspace.tests or _dispatched(index, changed, other))
        and (held := _symbol(workspace, other)) is not None
    ]
    return sorted(found, key=lambda one: (file_of(one.override) in workspace.tests, one))


def _dispatched(index: UseIndex, changed: str, override: str) -> bool:
    """Whether a call dispatching to `changed` may run `override`, as `UseIndex.into` keeps it: an override in a test
    file only where codegraph's `_Ways` say one file reaches both the call's file and the override's. codegraph's own
    rule (`reach.dispatched`), which its `impact` reads too (review round 1 of 0.5.0)."""
    return dispatched(index.into.get(override, ()), changed)


def _inside(workspace: Workspace, named: set[str]) -> set[str]:
    """`named`, and each definition whose lines lie inside one of them, by codegraph's rule (`codegraph.reach.within`,
    codegraph 0.5.0, item 2, amb #1214/#1215): a class's methods, as an import of the class takes them (`_takes`); and
    an attribute a changed method sets on its object first (`self.x = ...`, which codegraph keeps as the class's, at
    that line), whose readers read what the method stores."""
    found = set(named)
    for one in named:
        if one in workspace.definitions:
            repo, _, local = one.partition("/")
            found |= {f"{repo}/{held}" for held in within(workspace.graphs[repo], (local,))}
    return found


def _tests_by_definition(workspace: Workspace, files: set[str], affected: set[str]) -> set[str]:
    """The tests the answer by file finds through the files of the affected definitions: each that imports one of
    those files taking an affected definition, one inside it or one holding it, or the module whole (`_takes`'s rule
    for a named definition's first step), and each named for one (`test_x.py` for `x.py`). A test that calls or uses an
    affected definition is the walk's own (`_by_definition`)."""
    around = {holder for one in affected if "::" in one for holder in outer_of(one)}

    def taken(symbol: str) -> bool:
        return symbol in around or symbol in affected or not affected.isdisjoint(outer_of(symbol))

    found = set()
    for file in sorted(files):
        for hop in workspace.back.get(file, ()):
            if _is_test(workspace, hop.file) and not hop.ran and (not hop.symbol or taken(hop.symbol)):
                found.add(hop.file)
    for repo, graph in workspace.graphs.items():
        for one in graph.covers:
            if one.via == "name" and f"{repo}/{one.target}" in files and f"{repo}/{one.test}" in workspace.collected:
                found.add(f"{repo}/{one.test}")
    return found


def _ambiguous_uses(found: Iterable[Affected]) -> list[Finding]:
    """Each use on the way that may reach another file, one of several that answer."""
    steps = {step for one in found for step in one.via if step.ambiguous}
    return [
        Finding("ambiguous", step.user, step.line, f"may use {step.used}, one of several answers")
        for step in sorted(steps)
    ]


def _unparsed(
    workspace: Workspace, repos: Iterable[str], kinds: Collection[FindingKind] = ("unparsed",)
) -> list[Finding]:
    """The files not parsed in each of `repos`, one finding a repository, and those never read as an answer cannot
    print their names, as `discover` said them (`discover._unprinted`): what an answer is "at least" of; with `kinds`,
    the workspace's other findings of those kinds by repository too (`FOLLOWED`)."""
    found = []
    for repo in sorted(repos):
        if unparsed := workspace.graphs[repo].unparsed():
            found.append(_not_parsed_in(repo, f"{len(unparsed)} file(s)", unparsed[0].path, unparsed[0].why))
        found += _said_of(workspace, repo, kinds)
    return found


def _said_of(workspace: Workspace, repo: str, kinds: Collection[FindingKind]) -> list[Finding]:
    """The workspace's findings of `kinds` on `repo`: `_unparsed`'s, and `bump`'s for the consumer and each dependency
    it checks (review round 1 of 0.5.4: it took the consumer's `off_path` alone, and a file never read for its name,
    which may use the dependency, went unsaid)."""
    return [one for one in workspace.findings if one.kind in kinds and one.where == repo]


def _not_parsed_in(repo: str, count: str, path: str, why: str) -> Finding:
    """A repository's files not parsed, as one finding: how many (`count`, in words), and the first, by `path` in the
    repository, with why; one wording for every answer (`_unparsed`, `_not_parsed`; the simplify pass of 0.5.4)."""
    return Finding("unparsed", repo, 0, f"{count} not parsed, e.g. {path} ({why})")


#: What each repository leaves an answer that follows imports or uses at least of, beside its files not parsed: its
#: imports read as outside that a file of its own would answer (`workspace._off_path`), a lead. Copies follow no
#: import, and say the files not parsed alone.
FOLLOWED: tuple[FindingKind, ...] = ("unparsed", "off_path")


def path(workspace: Workspace, source: str, target: str) -> tuple[Step, ...] | None:
    """The shortest chain of imports from the file `source` (or a definition's) to the file `target` (or a
    definition's); None where there is none. Among chains of that length, the one with the fewest ambiguous steps,
    each of which Python may take to another file; then the first found (`_chains`), so the answer is one. Each id is
    read without whitespace around it (`_subject`)."""
    source, target = source.strip(), target.strip()
    start, goal = _file(workspace, source), _file(workspace, target)
    for one, given in ((start, source), (goal, target)):  # a misspelt id is no answer of "no chain" (round 3)
        if one not in workspace.files:  # said as written, never cut at a `::` its name holds (0.3.1, round 2)
            roots = {f"{name}/": Path(repo.root) for name, repo in workspace.repos.items()}
            found = [*_like(given, roots, workspace.files), *_named(workspace, given)] or _near(workspace, given)
            raise _no_file(given, "the workspace", f"give repo/path or repo/path::Name; {FINDS}", found)
    came = _chains(workspace.forward, start, goal)
    if goal not in came:
        return None
    chain = []
    while (step := came[goal][2]) is not None:
        chain.append(step)
        goal = step.source
    return tuple(reversed(chain))


def _chains(forward: Mapping[str, Sequence[Hop]], start: str, goal: str) -> dict[str, tuple[int, int, Step | None]]:
    """Each file reached from `start`, breadth first, with its fewest steps, the fewest ambiguous ones among chains of
    that length, and the step that comes to it on such a chain: the first found where two tie, in the order each file's
    imports are listed, as a plain breadth-first search found it. An outside report on 0.4.1: that search kept the
    chain it found first, through an import two files answer, over a clear one as short. A file's steps are final once
    it is taken from the queue, as every file one step nearer was taken before it; the search stops there for `goal`."""
    came: dict[str, tuple[int, int, Step | None]] = {start: (0, 0, None)}
    todo = deque([start])
    while todo:
        here = todo.popleft()
        steps, doubts, _ = came[here]
        if goal in came and steps >= came[goal][0]:
            break
        for hop in forward.get(here, ()):
            reached = (steps + 1, doubts + hop.ambiguous)
            held = came.get(hop.file)
            if held is None:
                todo.append(hop.file)
            if held is None or reached < held[:2]:
                came[hop.file] = (*reached, Step(here, hop.line, hop.file, _taken(hop), hop.ambiguous))
    return came


def find(workspace: Workspace, text: str, limit: int = 10, *, tests: bool = False) -> list[search.Hit]:
    """The files a question names, best first, with their best definitions: those that define a name it spells as
    code first; a test counting for half, unless `tests` ranks tests as code. `ValueError` for a limit below 1."""
    at_least_one(limit=limit)
    demoted = frozenset() if tests else workspace.tests
    return search.answer(
        text,
        workspace.file_index,
        workspace.definition_index,
        workspace.near,
        limit,
        demoted=demoted,
        named=lambda: workspace.named,
    )


def context(
    workspace: Workspace, text: str, *, limit: int = 8, budget: int = 12_000, tests: bool = False
) -> tuple[list[Entry], int]:
    """The definitions a question names, as code with its lines and neighbours, best first, until `budget`
    characters of code are given; and how many were left out for it. A definition whose lines shown overlap those of
    one given from its file is skipped, never counted as left out: an outside report on 0.4.1 found a method (lines
    2-3) and then its class (lines 1-3) both given, lines 2-3 twice, the budget spent on them twice. A method below
    the lines its class shows (`SNIPPET_LINES`) is still given. `ValueError` for a limit or a budget below 1."""
    at_least_one(limit=limit, budget=budget)
    hits = find(workspace, text, limit=limit, tests=tests)
    entries: list[Entry] = []
    shown: dict[str, list[range]] = defaultdict(list)
    left = 0
    spent = 0
    for hit in hits:
        for definition in hit.definitions[:2] or (hit.file,):
            if (made := _entry(workspace, definition, hits)) is None:
                continue
            entry, lines = made
            if any(lines.start < one.stop and one.start < lines.stop for one in shown[hit.file]):
                continue
            if spent + len(entry.code) > budget and entries:
                left += 1
                continue
            spent += len(entry.code)
            entries.append(entry)
            shown[hit.file].append(lines)
    return entries, left


def known(workspace: Workspace, repo: str) -> str:
    """The repository's name, where the workspace holds it; `ValueError` otherwise, naming those it holds."""
    if repo not in workspace.repos:
        raise ValueError(f"no repository {repo!r} in {workspace.root}; there are {', '.join(workspace.repos)}")
    return repo


def _definition(workspace: Workspace, changes: Mapping[str, Sequence[str]], given: str) -> str:
    """A changed definition's id: `given` whole where a changed repository holds it so, else `given` in a changed
    repository (`service/orders.py::Big` in the repository `service`, the code review of 0.3.0); read without
    whitespace around it (`_subject`). A name a file of a changed repository does not define is refused as
    `_not_defined` says, the definitions it names a changed repository's alone, as below."""
    given = given.strip()
    candidates = [(repo, one) for repo in sorted(changes) for one in (given, f"{repo}/{given}") if repo_of(one) == repo]
    for repo, candidate in candidates:
        if candidate in workspace.definitions:
            if file_of(candidate).partition("/")[2] not in changes[repo]:
                raise ValueError(f"{given!r} is not in a changed file of {repo}")
            return candidate
    changed = {one for one in workspace.definitions if repo_of(one) in changes}
    for _, candidate in candidates:
        if (refused := _not_defined(workspace, candidate, changed)) is not None:
            raise refused
    found = [one for one in _named(workspace, given) or _near(workspace, given) if repo_of(one) in changes]
    raise ValueError(f"no definition {given!r} in {', '.join(sorted(changes))}{_did_you_mean(found)}")


def _check(workspace: Workspace, changes: Mapping[str, Sequence[str]], commit: str) -> None:
    """Refuses a change asked wrongly, as `impact` says, each rule from where it was found: a change to no file
    answered "A change to :", reaching nothing (on taking Graphify's near-miss refusals, 0.3.3); a commit as
    `_commit_asked` says; a repository the workspace lacks is `known`'s (0.3.0), asked first, as one given with no path
    read "give at least one changed file" (review round 2 of 0.3.3); and a path its repository lacks reached nothing
    (the code review of 0.3.0, round 2)."""
    for repo in changes:
        known(workspace, repo)
    if not any(changes.values()):  # a repository with none beside one with a change is no error (round 1 of 0.3.3)
        raise ValueError("give at least one changed file, by its path in the repository: a change to none reaches none")
    _commit_asked(changes, commit)
    for repo, paths in changes.items():
        held = {one.path for one in workspace.graphs[repo].files}
        for path in paths:
            if path not in held:
                found = _like(path, {"": Path(workspace.repos[repo].root)}, held, repo)
                raise _no_file(path, repo, "give the path in the repository, as git lists it", found)


def _commit_asked(changes: Mapping[str, Sequence[str]], commit: str) -> None:
    """Refuses a commit `impact` cannot ask git of, or print (`discover._revision`: a space, a NUL, a leading `-` that
    reads as an option, a character an answer cannot print as it is), quoted as other refusals quote what they were
    given: discover would read it as no commit, and the answer would say only that. The read-only audit of
    2026-12-23, P2: given raw, a newline in it forged a line of the answer ("git cannot compare it with abc" then
    "FAKE LINE: all tests pass"), and a lone surrogate reached git, its UnicodeEncodeError the tool's error. And a
    commit asked of two repositories read `unknown` in the one that lacks it (the simplify pass of 0.3.3)."""
    if not commit:
        return
    if not discover._revision(commit):
        rule = "with no space, no control character and no leading '-'"
        raise ValueError(f"{commit!r} is no commit git may be given: give its id, or a branch or a tag, {rule}")
    if sum(1 for paths in changes.values() if paths) > 1:  # a commit is one repository's
        raise ValueError("give a commit with one changed repository: a commit belongs to one")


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


def _near(workspace: Workspace, given: str) -> list[str]:
    """The definitions whose names are closest to the name `given` ends with, after its last `::` (`_close` over
    `Workspace.named`, at `CLOSE`): a refusal's candidates where nothing else is named, `Graph.calers` for
    `Graph.callers`; none for a path, whose candidates are files (`_like`)."""
    name = given.rpartition("::")[2]
    return _close(workspace.named, name, CLOSE) if name and "/" not in name else []


def _not_defined(
    workspace: Workspace,
    given: str,
    ids: Collection[str] | None = None,
    noun: str = "definition",
    advice: str = FINDS,
) -> ValueError | None:
    """The refusal of `file::Name` where the file is the workspace's and defines no such name: said so, naming the
    file's names closest to it, ignoring case, then the definitions of the name in other files (`_named`), never taking
    one; None where no file of the workspace comes before the `::`. The read-only audit of 2026-12-23: `link.py::lnk`
    was "no file", naming nothing, and `link.py::Link` named another file's `Link` before the file's own `link`. Review
    round 1 of 0.5.4: the refusal came before `_named` since, so `r/a.py::Order`, which `r/b.py` defines, named
    nothing; and a file listed and never parsed (a syntax error, withheld, not UTF-8, nested too deep) was said to
    define no such name, where what it defines is not known: said so, with why (`_why_not_parsed`). `ids` are the
    definitions a question takes (every one where none is given), said by `noun`, with `advice`: one rule for the
    questions of copies too (`clones._definition`, the simplify pass of 0.5.4)."""
    file, name = file_of(given), name_of(given)
    if not name or file not in workspace.files:
        return None
    taken = workspace.definitions if ids is None else ids
    elsewhere = [one for one in _named(workspace, given) if one in taken and file_of(one) != file]
    if why := _why_not_parsed(workspace, file):
        said = f"whether {file} defines {name!r} is not known: it was not parsed ({why})"
        return ValueError(f"{said}; {advice}{_did_you_mean(elsewhere)}")
    held = search.named(one for one in taken if file_of(one) == file)
    return ValueError(f"no {noun} {name!r} in {file}: {advice}{_did_you_mean([*_close(held, name), *elsewhere])}")


def _why_not_parsed(workspace: Workspace, file: str) -> str:
    """Why a file of the workspace was not parsed, as its graph says; `""` where it was."""
    repo = repo_of(file)
    graph, path = workspace.graphs.get(repo), file.removeprefix(f"{repo}/")
    return next((one.why for one in graph.unparsed() if one.path == path), "") if graph is not None else ""


def _close(names: Mapping[str, Sequence[str]], name: str, cutoff: float = 0.6) -> list[str]:
    """The ids of the names closest to `name`, ignoring case (difflib's ratio, at `cutoff`, `CANDIDATES` names at most,
    best first, a tie by the name), each name's ids sorted, each id once: a refusal's candidates for a misspelt name,
    never taken."""
    lowered: dict[str, set[str]] = defaultdict(set)
    for one, ids in names.items():
        lowered[one.lower()].update(ids)
    close = difflib.get_close_matches(name.lower(), lowered, CANDIDATES, cutoff)
    return list(dict.fromkeys(one for spelt in close for one in sorted(lowered[spelt])))


def _did_you_mean(found: Sequence[str]) -> str:
    """The candidates a refusal names: the first few, the rest counted, as every answer says what it left out."""
    return f"; did you mean: {_first(found, CANDIDATES)}" if found else ""


def _first(ids: Sequence[str], most: int) -> str:
    """The first `most` ids, and how many more."""
    more = f" ({len(ids) - most} more)" if len(ids) > most else ""
    return ", ".join(ids[:most]) + more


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
    for test in workspace.collected:
        if repo_of(test) != repo or test in listed:
            continue
        text = texts.get(test.partition("/")[2], "")
        if any(name in text for name in names) and (line := _naming(text, names)) is not None:  # parsed where named
            found[test] = line
    return tuple(f"{test}:{line}" for test, line in sorted(found.items()))


def _documents(workspace: Workspace, repo: str, paths: Collection[str], named: set[str]) -> tuple[str, ...]:
    """Each document of `repo` that names a changed file or a definition in it, as `id:line` at its first such line,
    sorted; in a file a named definition narrows, only one that names it, one inside it or the class holding it, as an
    import takes it (`_takes`; measured with the definitions a commit changed and the classes holding them). A
    document links to its own repository's code alone (`docs.py`), so only a changed repository has any: 0.12 of those
    listed changed in the same commit, 0.24 within the next three, and 0.73 of the documents a commit changed were
    listed (1,010 commits of three repositories); the documents to check, never what the change reaches."""
    changed = {f"{repo}/{path}" for path in paths}
    narrowed = {file_of(one) for one in named}
    first: dict[str, int] = {}
    for one in workspace.docs.get(repo, ()):
        target = f"{repo}/{one.target}"
        file = _file(workspace, target)
        if file in changed and (file not in narrowed or _takes(target, named)):
            first[one.doc] = min(first.get(one.doc, one.line), one.line)
    return tuple(f"{repo}/{doc}:{line}" for doc, line in sorted(first.items()))


def _changed_with(
    workspace: Workspace, repo: str, paths: Sequence[str], listed: Collection[str]
) -> tuple[CoChange, ...]:
    """The files of a changed repository that usually change with its changed `paths`, as its history says (ROSE's
    rules, Zimmermann et al.: `SUPPORT` commits together, `CONFIDENCE` of the changed file's), strongest first, each
    by its strongest rule, and none the answer lists already (`listed`) or the repository no longer holds: what
    history says is never mixed into the graph's answer, as `_mentioned`'s strings are not. Replayed for 0.4.0 on 454
    commits of three repositories, each rule mined from the commit's ancestors alone: they added 0.34 files that
    changed to each change against 0.9 that did not, found one the graph missed in 35% of the commits (307 of the
    447 found were neither imports nor importers), and raised the answer's recall from 0.56 to 0.62; a file they list
    is 2.5 times as likely to have changed as one the graph lists."""
    history = workspace.history(repo) if paths else ()
    rules = []
    for path in sorted(set(paths)):
        rows = [files for files in history if path in files]
        together = Counter(other for files in rows for other in files if other != path)
        for other, count in together.items():
            if count >= SUPPORT and count >= CONFIDENCE * len(rows):
                rules.append(CoChange(f"{repo}/{other}", count, len(rows), f"{repo}/{path}"))
    rules.sort(key=lambda one: (-one.together / one.commits, -one.together, one.file, one.changed))
    strongest: dict[str, CoChange] = {}
    for one in rules:
        if one.file not in listed and one.file in workspace.files:
            strongest.setdefault(one.file, one)
    return tuple(strongest.values())[:TOGETHER]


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
        return CHANGED, "the change is made here"
    return _soonest(workspace, repo, {repo_of(one.via[0].target) for one in reached}, commit)


def _soonest(workspace: Workspace, consumer: str, origins: Iterable[str], commit: str) -> tuple[str, str]:
    """The soonest a change in one of `origins` reaches `consumer` (`_reach_of`); `unknown` where none is known: a
    repository the answer by definition reaches only through a test that imports an affected file, which no chain of
    uses holds (review round 1 of 0.4.0, F1)."""
    reaches = (_reach_of(workspace, consumer, one, commit) for one in sorted(origins))
    unknown = (UNKNOWN, f"no chain of uses says which changed repository {consumer} takes")
    return min(reaches, key=lambda one: _SOONEST.index(one[0]), default=unknown)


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
        (one for one in workspace.pins if (one.consumer, one.dependency) == (consumer, origin)), key=_installed_first
    )
    if held:
        return _pin_reach(workspace, held[0], commit)
    if through := _through_folders(workspace, consumer, origin):
        return NOW, f"{consumer} takes {origin} through {', '.join(through)}, each as a folder"
    return UNKNOWN, f"{consumer} takes {origin} through another repository, and no lock of its own pins it"


def _installed_first(pin: Pin) -> tuple[bool, bool, Pin]:
    """A pin's place among a consumer's pins on one dependency: the group an install takes first, the project's own,
    then a group, the lock last (`_reach_of`, `_pins_of`)."""
    return pin.group != "", pin.group == LOCKED, pin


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
    found = _unparsed(workspace, answered, FOLLOWED)
    steps = {step for reached in by_repo.values() for one in reached for step in one.via if step.ambiguous}
    found += [
        Finding("ambiguous", step.source, step.line, f"may import {step.target}, one of several answers")
        for step in sorted(steps)
    ]
    found += [one for one in workspace.findings if one.kind == "undeclared" and one.about in changes]
    return tuple(found)


def _entry(workspace: Workspace, identifier: str, hits: Sequence[search.Hit]) -> tuple[Entry, range] | None:
    """A definition's entry, and the lines its code shows, by number."""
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
    tests = _tests_of(workspace, graph, repo, path)
    return Entry(identifier, f"{file}:{first}-{last}", code, tuple(near[:4]), tests), range(first, first + len(shown))


def _tests_of(workspace: Workspace, graph: Graph, repo: str, path: str) -> tuple[str, ...]:
    """The tests that reach a snippet's file, as the graph lists them (`tests_for`: by import, by a re-export, by its
    name) and as `impact` counts them (`Workspace.collected`): a model handed the code is handed its tests. Replayed
    on 176 commits of three repositories (the plan of 0.4.0), the changed tests an answer names rose by 0.59 [0.53,
    0.65] for commit subjects and 0.65 for messages; the changed code files it holds fell by 0.002, the room the line
    takes. The repository's own, as measured: a test of another that imports the file is `connections`'."""
    return tuple(test for one in graph.tests_for(path) if (test := f"{repo}/{one}") in workspace.collected)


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


#: What an edge says where its file only runs the subject's package on the way to a module under it, taking nothing.
RAN = "runs it on the way"
#: What an import's edge says where it names a name the module binds no way (codegraph 0.5.0's `missing`): Python runs
#: the module, then raises ImportError.
MISSING = "a name it binds no way, ImportError"
#: What an edge to a definition says where the importer binds the module that holds it (`import shared.models`).
MODULE = "binds its module"
#: What an edge to a base says where no definition of the workspace answers it: as the code writes it.
WRITTEN = "as written"
#: What a test's edge says where it reaches a file by its name alone (`test_x.py` for `x.py`), as codegraph's `Covers`.
NAMED = "named for it"


@dataclass(frozen=True, slots=True, order=True)
class Edge:
    """One connection: `here`, the subject's own file, definition or repository at one end; `other`, what is at the
    other (a file, a definition, a repository, or a base no definition answers, as written); `line`, where it is
    written, in `here`'s file for a group that goes out of the subject and in `other`'s for one that comes in (0 where
    no line says it); `takes`, the definition an import takes (an id; `""` where it binds a module); `ambiguous` where
    the import is one of several files that answer it; `how`, what more there is to say, in the library's words."""

    here: str
    other: str
    line: int = 0
    takes: str = ""
    ambiguous: bool = False
    how: str = ""


@dataclass(frozen=True, slots=True)
class Group:
    """One kind of connection (`GROUPS`), whether it goes out of the subject or comes in, and its edges, sorted."""

    name: str
    outward: bool
    edges: tuple[Edge, ...]


@dataclass(frozen=True, slots=True)
class Connections:
    """Every connection of `subject`, a `file`, `definition`, `folder` or `repository` (`kind`), by group, and what the
    answer is "at least" of: files not parsed, steps that may go another way, imports never linked."""

    subject: str
    kind: str
    groups: tuple[Group, ...]
    unknown: tuple[Finding, ...]


@dataclass(frozen=True, slots=True)
class Subject:
    """What `connections` is asked of, as read: its id, its kind, its files, and the definition where it is one."""

    id: str
    kind: str
    files: frozenset[str]
    definition: str = ""

    def holds(self, identifier: str) -> bool:
        """Whether an end is the subject's own, so an edge to it is inside: a definition holds itself alone (another
        in its file is a connection); a file, a folder or a repository, its files and what they define."""
        if self.definition:
            return identifier == self.definition
        return identifier in self.files or file_of(identifier) in self.files


def connections(workspace: Workspace, identifier: str, *, groups: Collection[str] | None = None) -> Connections:
    """Every connection of a file (`repo/path`), a definition (`repo/path::Name`), a folder (`repo/path`, the files
    under it) or a repository (its name) the workspace holds, typed, both ways and across repositories, by `GROUPS`;
    a folder or a repository adds up its files', leaving out the edges inside it; given `groups`, those alone (a
    repository's imports alone ran to thousands of lines, and `connections` took an id alone: the audit of 0.4.0).
    One answer where the plan of 0.4.0 measured one `impact` call and 5-25 `import_path` calls for each of the 30
    definitions most imported in each of three repositories, and none for bases, subclasses or what a file imports.
    `ValueError` for an id that is none of these, naming what it may be and never taking one, as `path` refuses, and
    for a group that is none of `GROUPS`, naming them."""
    asked = _asked_groups(groups)
    subject = _subject(workspace, identifier)
    found = []
    for name, outward, edges_of in GROUPS:
        if name in asked and (edges := edges_of(workspace, subject)) is not None:
            found.append(Group(name, outward, _ordered(edges, outward)))
    return Connections(subject.id, subject.kind, tuple(found), _unknown_of(workspace, subject, found))


def _asked_groups(groups: Collection[str] | None) -> frozenset[str]:
    """The groups asked for, every one where none is named; `ValueError` for a name that is no group, naming them."""
    for name in groups or ():
        if name not in GROUP_NAMES:
            raise ValueError(f"no group {name!r}: the groups are {', '.join(GROUP_NAMES)}")
    return frozenset(groups or GROUP_NAMES)


def _subject(workspace: Workspace, given: str) -> Subject:
    """The subject an id names, exactly: a file, a definition, a repository, or a folder holding at least one file. The
    id is read without whitespace around it, as an agent may copy it with a trailing space ("no file '...::link '":
    the read-only audit of 2026-12-23); a limit, named: a folder or a repository whose name begins or ends with
    whitespace is not named so. A definition its file does not define is refused as `_not_defined` says; else the
    files, folders and definitions it may be are named (`_no_subject`)."""
    given = given.strip()
    if given in workspace.files:  # first, as a file's name may hold `::` (an outside review of 0.3.0, F6)
        return Subject(given, "file", frozenset({given}))
    if given in workspace.definitions:
        return Subject(given, "definition", frozenset({file_of(given)}), given)
    name = given.rstrip("/")
    if name in workspace.repos:
        return Subject(name, "repository", frozenset(one for one in workspace.files if repo_of(one) == name))
    if name and (files := frozenset(one for one in workspace.files if one.startswith(f"{name}/"))):
        return Subject(name, "folder", files)
    raise _no_subject(workspace, given)


def _no_subject(workspace: Workspace, given: str) -> ValueError:
    """The refusal of an id `_subject` does not find: a name its file does not define (`_not_defined`); else the files,
    folders and definitions of its name it may be, or, where none is, the definitions named closest to it (`_near`)."""
    if (refused := _not_defined(workspace, given)) is not None:
        return refused
    roots = {f"{repo}/": Path(held.root) for repo, held in workspace.repos.items()}
    folders = {"/".join(one.split("/")[:end]) for one in workspace.files for end in range(2, one.count("/") + 1)}
    name = given.rstrip("/")
    found = [*_like(given, roots, workspace.files), *_like(name, roots, folders), *_named(workspace, given)]
    advice = f"give repo/path, repo/path::Name, a folder as repo/path, or a repository's name; {FINDS}"
    return _no_file(given, "the workspace", advice, list(dict.fromkeys(found)) or _near(workspace, given))


def _ordered(edges: Iterable[Edge], outward: bool) -> tuple[Edge, ...]:
    """Each edge once, in the order its evidence reads: by the subject's end and its line for a group that goes out,
    by the other end and its line for one that comes in. A package run on the way is one edge a file, its first line's,
    as Python runs it once: a name has its own line since codegraph 0.5.6, and an import of three names said
    `__init__.py, runs it on the way` three times (its review round 1)."""

    def outgoing(one: Edge) -> tuple[str, int, str, str, str]:
        return one.here, one.line, one.other, one.takes, one.how

    def incoming(one: Edge) -> tuple[str, int, str, str, str]:
        return one.other, one.line, one.here, one.takes, one.how

    found: dict[Edge | tuple[str, str], Edge] = {}
    for one in sorted(edges, key=outgoing if outward else incoming):
        found.setdefault((one.here, one.other) if one.how == RAN else one, one)
    return tuple(found.values())


def _imports(workspace: Workspace, subject: Subject) -> list[Edge]:
    """What the subject's files import, each file an import reaches and the definition it takes there (a
    definition's are its file's: codegraph keeps imports by file); a package run on the way, said."""
    return [
        Edge(file, hop.file, hop.line, _taken(hop), hop.ambiguous, RAN if hop.ran else MISSING if hop.missing else "")
        for file in subject.files
        for hop in workspace.forward.get(file, ())
        if not subject.holds(hop.file)
    ]


def _imported_by(workspace: Workspace, subject: Subject) -> list[Edge]:
    """Who imports the subject, but the tests (`_tests`)."""
    return [one for one in _coming_in(workspace, subject) if not _is_test(workspace, one.other)]


def _tests(workspace: Workspace, subject: Subject) -> list[Edge]:
    """The tests that reach the subject, as `impact` counts them (`Workspace.collected`): each that imports it, and each
    named for one of its files (`test_x.py` for `x.py`) that imports none of it, as codegraph's `Covers` by name says;
    `conftest.py` and a package's `__init__.py`, which no runner collects, are importers."""
    found = [one for one in _coming_in(workspace, subject) if _is_test(workspace, one.other)]
    listed = {one.other for one in found}
    for repo in sorted({repo_of(one) for one in subject.files}):
        for one in workspace.graphs[repo].covers:
            file, test = f"{repo}/{one.target}", f"{repo}/{one.test}"
            if one.via == "name" and file in subject.files and test not in listed and not subject.holds(test):
                found += [Edge(file, test, how=NAMED)] if test in workspace.collected else []
    return found


def _coming_in(workspace: Workspace, subject: Subject) -> Iterable[Edge]:
    """Every import of the subject's files from outside it; of a definition's file, those that take it, a definition
    holding it (an import binds a method's class, never the method: `_takes`) or the module whole, never one that
    only runs a package on the way, which takes nothing."""
    for file in sorted(subject.files):
        for hop in workspace.back.get(file, ()):
            if subject.holds(hop.file):
                continue
            if subject.definition and (hop.ran or (hop.symbol and not _takes(hop.symbol, {subject.definition}))):
                continue
            how = (
                RAN if hop.ran else MISSING if hop.missing else MODULE if subject.definition and not hop.symbol else ""
            )
            yield Edge(file, hop.file, hop.line, _taken(hop), hop.ambiguous, how)


def _is_test(workspace: Workspace, file: str) -> bool:
    return file in workspace.collected


def _bases(workspace: Workspace, subject: Subject) -> list[Edge] | None:
    """The bases of the subject's classes, by their ids, across repositories too; as written where none answers.
    None for a definition that is no class."""
    if (classes := _classes(workspace, subject)) is None:
        return None
    return [
        Edge(cls, base or written, line, how="" if base else WRITTEN)
        for cls, line, base, written in _inheritance(workspace)
        if cls in classes and not (base and subject.holds(base))
    ]


def _subclasses(workspace: Workspace, subject: Subject) -> list[Edge] | None:
    """The classes whose base is one of the subject's, across repositories too, each at the line naming it."""
    if (classes := _classes(workspace, subject)) is None:
        return None
    return [
        Edge(base, cls, line)
        for cls, line, base, _written in _inheritance(workspace)
        if base in classes and not subject.holds(cls)
    ]


def _overrides(workspace: Workspace, subject: Subject) -> list[Edge] | None:
    """For a class's member, what it overrides: the nearest definition of its name up each base of its class, every
    one (codegraph's `lookup`, in the base's own repository); none for a private name, which Python mangles by the
    class that writes it. None for any other subject."""
    if (member := _member(workspace, subject)) is None:
        return None
    holder, name = member
    if _private(name):
        return []
    found = []
    for cls, _line, base, _written in _inheritance(workspace):
        if cls == holder and base:
            local = base.partition("/")[2]
            found += [f"{repo_of(base)}/{one}" for one in workspace.graphs[repo_of(base)].lookup(local, name)]
    return [Edge(subject.definition, one) for one in found]


def _overridden_in(workspace: Workspace, subject: Subject) -> list[Edge] | None:
    """For a class's member, each class below its class, at any depth and across repositories, that defines its name
    itself (`UseIndex.overrides`), at that definition's first line. None for any other subject."""
    if _member(workspace, subject) is None:
        return None
    return [
        Edge(subject.definition, one, held.first)
        for one in workspace.calls.overrides(subject.definition)
        if one != subject.definition and (held := _symbol(workspace, one)) is not None
    ]


def _depends_on(workspace: Workspace, subject: Subject) -> list[Edge] | None:
    """For a repository, the repositories it declares a dependency on, by which pin."""
    if subject.kind != "repository":
        return None
    return [Edge(subject.id, one.dependency, how=_pinned(one)) for one in workspace.pins if one.consumer == subject.id]


def _depended_on_by(workspace: Workspace, subject: Subject) -> list[Edge] | None:
    """For a repository, those that declare a dependency on it, by which pin."""
    if subject.kind != "repository":
        return None
    return [Edge(subject.id, one.consumer, how=_pinned(one)) for one in workspace.pins if one.dependency == subject.id]


#: The kinds of use the "calls" groups hold, and those the "uses" groups leave out: a call, theirs, and a base, the
#: "bases" groups'. Any other is a use (a read, an annotation, a decorator, a module a string imports, and whatever
#: kind codegraph comes to read), so the groups take it as the graph gives it.
_CALL = frozenset({"call"})
_NO_USE = frozenset({"call", "base"})


def _calls(workspace: Workspace, subject: Subject) -> list[Edge]:
    """What the subject's code calls (`Graph.callees`, resolved; across repositories through the links' uses): a
    definition's own code, or each of a file's, a folder's or a repository's definitions' and its module code's,
    leaving out the calls inside it. A call no graph resolves is said in what the answer is at least of."""
    return _out(workspace, subject, _CALL.__contains__)


def _called_by(workspace: Workspace, subject: Subject) -> list[Edge]:
    """The calls that may run the subject (`Graph.callers`, across repositories), but the tests', as "imported by"
    leaves them to "tests": a dispatching call to what it overrides, a call of a class whose `__init__` it is."""
    return _in(workspace, subject, _CALL.__contains__)


def _uses(workspace: Workspace, subject: Subject) -> list[Edge]:
    """What the subject's code uses but calls: reads, annotations, decorators, a module a string imports."""
    return _out(workspace, subject, lambda kind: kind not in _NO_USE)


def _used_by(workspace: Workspace, subject: Subject) -> list[Edge]:
    """The code that uses the subject but calls it (`Graph.used_by`'s other uses), but the tests'."""
    return _in(workspace, subject, lambda kind: kind not in _NO_USE)


def _out(workspace: Workspace, subject: Subject, kinds: Callable[[str], bool]) -> list[Edge]:
    """Each use of `kinds` by the subject's code, to what it reaches directly outside the subject: a definition, a file
    reached as a module, or each of the files an ambiguous one may be."""
    return [
        Edge(ref.user, ref.end, ref.line, ambiguous=ref.ambiguous, how=_said(workspace, ref))
        for file in sorted(subject.files)
        for ref in workspace.calls.out.get(file, ())
        if kinds(ref.kind) and (not subject.definition or ref.user == subject.definition) and not subject.holds(ref.end)
    ]


def _in(workspace: Workspace, subject: Subject, kinds: Callable[[str], bool]) -> list[Edge]:
    """Each use of `kinds` from outside the subject that may run or use it, at the user's line; never a test's."""
    index = workspace.calls
    return [
        Edge(end, ref.user, ref.line, ambiguous=ref.ambiguous, how=_said(workspace, ref))
        for end in _ends(index, subject)
        for ref in index.into.get(end, ())
        if kinds(ref.kind) and not subject.holds(ref.user) and not _is_test(workspace, ref.file)
    ]


def _said(workspace: Workspace, ref: Ref) -> str:
    """How an edge of calls or uses says its use (`calls.how`), and, where it dispatches, how many overrides may run
    instead (`UseIndex.instead`)."""
    instead = workspace.calls.instead(ref.user, ref.line, ref.name, ref.end, ref.through) if ref.dispatch else 0
    return how(ref.kind, ref.name, ref.end, ref.through, instead)


#: The groups an answer holds, in order: a name, whether the group goes out of the subject (it imports, it inherits,
#: it calls, it depends) or comes in, and what finds its edges, None where the group says nothing of such a subject
#: (overrides, of a file). More kinds of connection slot in here.
GROUPS: tuple[tuple[str, bool, Callable[[Workspace, Subject], Iterable[Edge] | None]], ...] = (
    ("imports", True, _imports),
    ("imported by", False, _imported_by),
    ("tests", False, _tests),
    ("bases", True, _bases),
    ("subclasses", False, _subclasses),
    ("overrides", True, _overrides),
    ("overridden in", False, _overridden_in),
    ("calls", True, _calls),
    ("called by", False, _called_by),
    ("uses", True, _uses),
    ("used by", False, _used_by),
    ("depends on", True, _depends_on),
    ("depended on by", False, _depended_on_by),
)
#: The groups' names, in order: what `connections`' `groups`, the command's `--group` and the MCP tool's take.
GROUP_NAMES = tuple(name for name, _outward, _edges in GROUPS)


def _inheritance(workspace: Workspace) -> list[tuple[str, int, str, str]]:
    """Every class's base in the workspace, by ids: the class, the line, the base's id (`""` where none answers it)
    and the base as written. A base in another repository is the link's: the consumer's own graph leaves it as
    written, and it is said once, where the link names the same last name at the line (an alias, `Order as O`, is
    said both ways, as no rule pairs them); `object` never, as every class has it."""
    across: dict[tuple[str, int], list[str]] = defaultdict(list)
    for one in workspace.links:
        if one.kind == "inherits":
            across[one.source, one.line].append(one.target)
    found = [(cls, line, base, "") for (cls, line), bases in across.items() for base in bases]
    for repo, graph in sorted(workspace.graphs.items()):
        for one in graph.inherits:
            cls = f"{repo}/{one.symbol}"
            if one.target:
                found.append((cls, one.line, f"{repo}/{one.target}", one.base))
            elif one.base not in _EVERY_CLASS and not _answered(one.base, across.get((cls, one.line), ())):
                found.append((cls, one.line, "", one.base))
    return found


def _answered(written: str, bases: Iterable[str]) -> bool:
    """Whether a base as written is one a link resolved at its line: the same last name."""
    return any(name_of(one).rpartition(".")[2] == written.rpartition(".")[2] for one in bases)


def _classes(workspace: Workspace, subject: Subject) -> set[str] | None:
    """The subject's classes: a definition's itself, None where it is no class; else those its files define."""
    if subject.definition:
        held = _symbol(workspace, subject.definition)
        return {subject.definition} if held is not None and held.kind == "class" else None
    found = set()
    for repo in {repo_of(one) for one in subject.files}:
        graph = workspace.graphs[repo]
        found |= {
            f"{repo}/{one.id}" for one in graph.symbols if one.kind == "class" and f"{repo}/{one.path}" in subject.files
        }
    return found


def _member(workspace: Workspace, subject: Subject) -> tuple[str, str] | None:
    """The class and the name of a class's member the subject is; None for any other subject."""
    qualname = name_of(subject.definition)
    if "." not in qualname:
        return None
    holder = f"{file_of(subject.definition)}::{qualname.rpartition('.')[0]}"
    held = _symbol(workspace, holder)
    return (holder, qualname.rpartition(".")[2]) if held is not None and held.kind == "class" else None


def _symbol(workspace: Workspace, identifier: str) -> Symbol | None:
    """The definition an id names, where the workspace holds it."""
    if identifier not in workspace.definitions:
        return None
    local = identifier.partition("/")[2]
    graph = workspace.graphs[repo_of(identifier)]
    return next((one for one in graph.definition(name_of(identifier)) if one.id == local), None)


def _pinned(pin: Pin) -> str:
    """How a pin takes its dependency, as `dependents` says it."""
    return f"by {pin.kind}{f' {pin.rev}' if pin.rev else ''}{_group(pin.group)}"


def _group(group: str) -> str:
    """The group a pin is declared in, as an answer says it: none for `[project].dependencies`."""
    if group == LOCKED:
        return " (through another dependency, as its lock pins it)"
    return f" ({group.replace(':', ' ')})" if group else ""


def _unknown_of(workspace: Workspace, subject: Subject, groups: Iterable[Group]) -> tuple[Finding, ...]:
    """What the answer is "at least" of: the subject's file where it is not parsed; the files not parsed in its
    repositories, in each that depends on them (an import there may reach it) and in each an edge reaches; each import
    that may go another way; and the imports never linked, of its repositories with no dependency declared (`about`)
    or of its own files."""
    repos, consumers = _repos_of(workspace, subject)
    edges = [(group.outward, one, group.name in _IMPORTING) for group in groups for one in group.edges]
    reached = {repo_of(one.other) for _outward, one, _imported in edges} & workspace.graphs.keys()
    found = []
    if subject.kind == "file":
        repo, _, path = subject.id.partition("/")
        found += [
            Finding("unparsed", subject.id, 0, f"not parsed ({one.why}): what it imports and defines is not known")
            for one in workspace.graphs[repo].unparsed()
            if one.path == path
        ]
    found += _unparsed(workspace, repos | consumers | reached, FOLLOWED)
    steps = {
        ((one.here, one.line, one.other) if out else (one.other, one.line, one.here), "import" if imported else "use")
        for out, one, imported in edges
        if one.ambiguous
    }
    found += [
        Finding("ambiguous", importer, line, f"may {verb} {target}, one of several answers")
        for (importer, line, target), verb in sorted(steps)
    ]
    found += [
        one
        for one in workspace.findings
        if (one.kind == "undeclared" and one.about in repos)
        or (one.kind in ("undeclared", "unresolved") and _file(workspace, one.where) in subject.files)
    ]
    return tuple(dict.fromkeys(found + _unresolved_of(workspace, subject)))


#: The groups whose edges are imports: an ambiguous one "may import" its other end; another group's "may use" it.
_IMPORTING = frozenset({"imports", "imported by", "tests"})


def _unresolved_of(workspace: Workspace, subject: Subject) -> list[Finding]:
    """The calls no graph resolves, counted, never edges: those in the subject's code, which may call more than its
    "calls" lists; and those outside it whose name as written ends in one of its definitions' names, which may call it;
    and, for a special method, that Python may run it where no code names it (`unwritten`), as `callers` says.
    Measured at HEAD on codegraph, adk-spec and adk-review, 33-42% of the call sites that can reach repository code
    resolve to none (codegraph's README)."""
    index = workspace.calls
    found = _unresolved_mine(index, subject)
    names = names_of(index, _defined(index, subject))
    maybe = {ref for name in names for ref in index.by_name.get(name, ()) if not subject.holds(ref.user)}
    if maybe:
        said = f"{len(maybe)} call(s) named {called_names(maybe)} resolve to no definition, e.g. {first_call(maybe)}"
        found.append(Finding("unresolved", subject.id, 0, f"{said}: any may call it"))
    return found + unwritten(index, [subject.definition] if subject.definition else [])


def _unresolved_mine(index: UseIndex, subject: Subject, leave: frozenset[str] = frozenset()) -> list[Finding]:
    """The finding that counts the calls no graph resolves in the subject's own code (a definition's, or every code of
    the files it reads, `_read`), where there are any."""
    files = _read(subject, leave)
    mine = [
        ref
        for ref in index.unresolved
        if ref.file in files and (not subject.definition or ref.user == subject.definition)
    ]
    if not mine:
        return []
    detail = f"{len(mine)} call(s) in its code resolve to no definition, e.g. {first_call(mine)}: it may call more"
    return [Finding("unresolved", subject.id, 0, detail)]


#: Why a changed file is followed whole, or not followed, in the package's own words.
ADDED = "added: every line is new"
DELETED = "deleted: what imported it is not followed, as the graph holds it no more"
NOT_PYTHON = "not Python: not followed"
CONFIGURES = "says how the code runs: how it changes what imports resolve to is not followed"
NOT_HELD = "not in the graph read now: not followed"
MODE = "only its mode changed: nothing runs otherwise"
COMMENTS = "only blank lines and comments changed: nothing runs otherwise"
BINARY = "git reads it as binary: its lines are not compared"
TYPE = "its type changed (a file, a link): every line counts"
UNREAD = "its text on one side of the change does not parse: its definitions there are not known"
#: A change as git's status letter says it.
_CHANGE = {"A": "added", "C": "copied", "D": "deleted", "R": "renamed", "T": "type changed"}


@dataclass(frozen=True, slots=True, order=True)
class ChangedFile:
    """A file a diff changes and how `impact_of_diff` follows it: `change` (modified, added, deleted, renamed, copied,
    type changed), the file it was (`was`, renamed or copied), the innermost definitions its changed lines of code
    touch (`definitions`, by id, on either side of the change); `whole`, why it is given to `impact` with no
    definition narrowing it, or `left`, why it is not given at all. A file with neither is given with its
    definitions."""

    file: str
    change: str
    was: str = ""
    definitions: tuple[str, ...] = ()
    whole: str = ""
    left: str = ""


@dataclass(frozen=True, slots=True)
class DiffImpact:
    """`impact` of a diff: the repository, the commit compared from (`base`) and to (`head`, empty for the working
    tree), each file changed and how it is followed, and `impact`'s answer (None where no file is followed)."""

    repo: str
    base: str
    head: str
    files: tuple[ChangedFile, ...]
    impact: Impact | None


def impact_of_diff(workspace: Workspace, repo: str, revisions: str = "HEAD") -> DiffImpact:
    """`impact` of the change git's diff of `repo` says (`discover.diff`): `REV` (HEAD by default), the working tree
    against it, its untracked files as added; `A..B`, the commits after A up to B, given to `impact` as the change's
    commit, so each git pin says whether it holds the change. Each changed line of code is mapped to the innermost
    definitions holding it on its own side of the change (`_mapped`): the old text's, from git's objects, so a
    definition the change removes is seen; the new text's, from the graph, or for a range from git's objects, as the
    working tree may have moved on. They are the answer by definition's, and narrow their file's importers as
    `impact`'s `symbols` do. A file is followed whole, no definition narrowing it, where a changed line of code lies
    outside every definition (code that runs at import), a definition it held is gone, or it is added, renamed,
    binary, of another type or not parsed; it is said and not followed where it is deleted, is no Python, or changes no
    line of code (comments, blank lines, its mode). The replay of 0.4.0 took a commit's changed definitions the same
    way. Limit: a line is numbered as git numbers it, at each `\\n`, and the graph's lines as Python's, at a lone `\\r`
    too, so a file holding one maps lines below it elsewhere (found in none of codegraph's own files). `ValueError` as
    `discover.diff` says, and for a repository the workspace lacks."""
    known(workspace, repo)
    root = _root(workspace, repo)
    read = discover.diff(root, revisions)
    held = {one.path: one for one in workspace.graphs[repo].files}
    changes = [*read.changes, *(discover.Change(path, "A") for path in read.untracked)]
    said = [(one, _unmapped(repo, one, held)) for one in changes]
    # The blobs of every file mapped by its lines, read by one git call (`discover.blobs`).
    texts = discover.blobs(root, [name for one, done in said if done is None for name in (one.blob, one.now)])
    files = [done if done is not None else _mapped(workspace, repo, read, one, texts) for one, done in said]
    given = [one for one in files if not one.left]
    paths = [one.file.partition("/")[2] for one in given]
    named = [definition for one in given if not one.whole for definition in one.definitions]
    found = impact(workspace, {repo: paths}, symbols=named, commit=read.head) if paths else None
    return DiffImpact(repo, read.base, read.head, tuple(sorted(files)), found)


def _unmapped(repo: str, change: discover.Change, held: Mapping[str, File]) -> ChangedFile | None:
    """How one changed file is followed where its lines are not mapped: not at all, or whole; None where the
    definitions its changed lines touch follow it (`_mapped`)."""
    file, was = f"{repo}/{change.path}", f"{repo}/{change.was}" if change.was else ""
    kind = _CHANGE.get(change.status, "modified")
    if left := _left(change, held):
        return ChangedFile(file, kind, was, left=left)
    if kind != "modified" or change.binary or not held[change.path].parsed:
        return ChangedFile(file, kind, was, whole=_whole(change, held[change.path]))
    return None


def _left(change: discover.Change, held: Mapping[str, File]) -> str:
    """Why a changed file is not followed, or `""`: a file `impact` cannot be given, or one no line of whose runs
    otherwise."""
    if change.status == "D":
        return DELETED
    if not change.path.endswith(PYTHON):
        return CONFIGURES if change.path.rpartition("/")[2] in NAMES else NOT_PYTHON
    if change.path not in held:
        return NOT_HELD
    if change.status == "M" and change.mode and not (change.removed or change.added or change.binary):
        return MODE
    return ""


def _whole(change: discover.Change, file: File) -> str:
    """Why a changed file is followed whole: no line of it is mapped to a definition."""
    if change.status == "R":
        return f"renamed from {change.was}: what imported it by that name is not followed"
    if change.status == "C":
        return f"copied from {change.was}: every line is new"
    if change.status == "A":
        return ADDED
    if change.status == "T":
        return TYPE
    return BINARY if change.binary else f"not parsed ({file.why}): no definition of it is known"


def _mapped(
    workspace: Workspace, repo: str, read: discover.Diff, change: discover.Change, texts: Mapping[str, str]
) -> ChangedFile:
    """A modified file by the innermost definitions holding its changed lines of code, each line on its own side: the
    removed ones in the text as it was, the added ones in the text as it is, each read from git's objects (`texts`, by
    blob) but the working tree's. Followed whole where a line of code lies outside every definition, or a definition it
    touches is gone from the graph."""
    file = f"{repo}/{change.path}"
    old = _side(change.path, texts.get(change.blob)) if change.removed else ((), frozenset())
    if read.head:
        new = _side(change.path, texts.get(change.now)) if change.added else ((), frozenset())
    else:  # the working tree's, as the graph was built from it
        symbols = tuple(one for one in workspace.graphs[repo].symbols if one.path == change.path)
        new = (symbols, code_lines(workspace.texts[repo][change.path]))
    if old is None or new is None:
        return ChangedFile(file, "modified", whole=UNREAD)
    removed = [line for line in change.removed if line in old[1]]
    added = [line for line in change.added if line in new[1]]
    if not removed and not added:
        return ChangedFile(file, "modified", left=COMMENTS)
    (gone, outside_old), (touched, outside) = innermost(old[0], removed), innermost(new[0], added)
    definitions = tuple(sorted(f"{file}::{name}" for name in gone | touched))
    lost = [one for one in definitions if one not in workspace.definitions]
    whole = ""
    if outside or outside_old:
        where = f"line {outside[0]}" if outside else f"line {outside_old[0]} as it was"
        whole = f"{where} changes code outside its definitions, which runs at import"
    elif lost:
        are = "is" if len(lost) == 1 else "are"
        whole = f"{_first(lost, CANDIDATES)} {are} no longer defined here: what used it is followed by file"
    return ChangedFile(file, "modified", definitions=definitions, whole=whole)


def _side(path: str, text: str | None) -> tuple[tuple[Symbol, ...], frozenset[int]] | None:
    """A side of a change read from git's objects: its definitions and its lines of code; None where it does not
    parse."""
    if text is None or (symbols := symbols_of(path, text)) is None:
        return None
    return symbols, code_lines(text)


#: What a pin's check found: `codegraph.diff` read, its breaks and leads listed (none, perhaps); nothing to check, as
#: the dependency's library files at the pin are those read now; or not checked, with why.
CHECKED, SAME, UNCHECKED = "checked", "nothing to check", "not checked"
#: What a broken record reached at the pin and the head holds no more: "gone after the bump".
GONE = "gone after the bump"


@dataclass(frozen=True, slots=True, order=True)
class Break:
    """A record of the consumer's code the next pin bump breaks, or may break, from codegraph's `Delta`: at `file`'s
    `line` (the consumer's, by id), the name as written, how (`kind`: `use`, `import`, `misfit` or `missing import`;
    a lead, `ambiguous` or `possibly broken`), and what, in the package's words (`detail`)."""

    file: str
    line: int
    kind: str
    name: str
    detail: str


@dataclass(frozen=True, slots=True)
class PinCheck:
    """One of a consumer's pins and what its next bump breaks in the consumer's code (`bump`): whether it was
    `checked`, found `nothing to check` or `not checked`, with why; the whole commit the pin names, where git has it
    here; the records the bump breaks (`breaks`) and, apart, those it may break (`leads`), each to check."""

    pin: Pin
    checked: str
    why: str
    commit: str = ""
    breaks: tuple[Break, ...] = ()
    leads: tuple[Break, ...] = ()


@dataclass(frozen=True, slots=True)
class Bump:
    """What the next bump of each of a consumer's pins breaks in its code, and what the answer is at least of: the
    files the graphs compared could not parse, at the pin and now; the files never read for their names
    (`discover._unprinted`), at the pin and now; and the imports of the consumer and of each dependency checked read as
    outside that a file of its own would answer (`workspace._off_path`), a lead."""

    consumer: str
    pins: tuple[PinCheck, ...]
    unknown: tuple[Finding, ...]


def bump(workspace: Workspace, consumer: str, dependency: str | None = None) -> Bump:
    """What the next bump of each git pin `consumer` holds on a workspace repository (on `dependency`, where given)
    breaks in its code. The consumer's graph with its dependencies' library files is built twice, as `link` builds it
    (`link.closure`): with the dependency's files at the pinned commit, read from git's objects (`discover.read_at`),
    and as the workspace reads it now, its uncommitted work too; codegraph's `diff` of the two says what breaks, and
    its records on the consumer's own files are kept (`_breaks`). `impact` says when a change reaches a pinned consumer
    (`_pin_reach`), never whether it breaks it: before a change to the API adk-spec and adk-review read, the owner told
    both on the messageboard by hand (the read-only audit of 2026-12-23). A pin by a folder takes the dependency as it
    is now, and one by an index or a URL installs code not read here: neither is checked, each said so. `ValueError`
    for a repository the workspace lacks, or a dependency the consumer does not pin, each refusal naming those there
    are; each name read without whitespace around it, as `_subject` reads an id (the read-only audit of 2026-12-23)."""
    consumer, dependency = consumer.strip(), None if dependency is None else dependency.strip()
    now = _Now(workspace, consumer, _pins_of(workspace, consumer, dependency))
    checks: list[PinCheck] = []
    unknown = _said_of(workspace, consumer, FOLLOWED)
    for pin in now.pins:
        check, said = _bumped(now, pin)
        checks.append(check)
        unknown += said
    return Bump(consumer, tuple(checks), tuple(dict.fromkeys([*now.unknown, *unknown])))


def _pins_of(workspace: Workspace, consumer: str, dependency: str | None) -> list[Pin]:
    """The consumer's pins to check, on `dependency` where given, each dependency, kind and rev once, in the group an
    install takes first (`_installed_first`), as `_reach_of` orders them."""
    known(workspace, consumer)
    pins = [one for one in workspace.pins if one.consumer == consumer]
    held = [one for one in pins if dependency in (None, one.dependency)]
    if dependency is not None and not held:
        on = ", ".join(sorted({one.dependency for one in pins})) or "none"
        raise ValueError(f"{consumer} pins no repository {dependency!r}; it pins {on}")
    chosen: dict[tuple[str, str, str], Pin] = {}
    for pin in sorted(held, key=lambda one: (one.dependency, *_installed_first(one))):
        chosen.setdefault((pin.dependency, pin.kind, pin.rev), pin)
    return list(chosen.values())


class _Now:
    """A consumer's graph with its dependencies' library files as the workspace reads them, built once, at the first
    pin whose library changed since (`graph`), and the files it could not parse; and the same graph with one
    dependency's library at a pinned commit (`at`). Each file's facts are extracted once a bump, by path and text
    (`facts`, `link.closure`'s `kept`): most files' text is the same in every build (the simplify pass of 0.5.4), and
    the same as the open's builds of the links, whose facts the workspace holds (`Workspace.facts`, copied, as a bump
    adds those of the files at a pin: the simplify pass of 0.5.5)."""

    def __init__(self, workspace: Workspace, consumer: str, pins: list[Pin]) -> None:
        self.workspace, self.consumer, self.pins = workspace, consumer, pins
        self.others = dependencies(workspace.pins).get(consumer, set())
        self.unknown: list[Finding] = []
        self.facts: dict[tuple[str, str], FileFacts] = dict(workspace.facts)
        self._graph: Graph | None = None

    def graph(self) -> Graph:
        if self._graph is None:
            workspace = self.workspace
            self._graph = self._closure(workspace.repos, workspace.texts, workspace.unread)
            self.unknown += _not_parsed(self._graph)
        return self._graph

    def at(self, name: str, read: discover.Source, library: Exported) -> Graph:
        """The graph with `name`'s library files as `read` holds them, at a pinned commit, and its exports then."""
        workspace = self.workspace
        repo = replace(workspace.repos[name], packages=library.packages, library=library.library)
        repos = {**workspace.repos, name: repo}
        return self._closure(repos, {**workspace.texts, name: read.files}, {**workspace.unread, name: read.unread})

    def _closure(
        self,
        repos: Mapping[str, Repo],
        texts: Mapping[str, Mapping[str, str]],
        unread: Mapping[str, Mapping[str, str]],
    ) -> Graph:
        return link.closure(self.consumer, self.others, repos, texts, unread, self.facts)


def _bumped(now: _Now, pin: Pin) -> tuple[PinCheck, list[Finding]]:
    """One pin checked, and what its check is at least of: the dependency's library files not parsed at the pin, its
    files there whose names an answer cannot print (`discover._unprinted`), and its findings as read now that every
    answer following imports is at least of (`FOLLOWED`). A workspace made by hand, not by `Workspace.open`, holds no
    folder of the dependency (`members`): its pin is not checked, said so (review round 1 of 0.5.4: KeyError)."""
    if why := _unchecked(pin):
        return PinCheck(pin, UNCHECKED, why), []
    name, workspace = pin.dependency, now.workspace
    if (member := workspace.members.get(name)) is None:
        return PinCheck(pin, UNCHECKED, f"{name}'s folder is not known: {UNOPENED}"), []
    read = discover.read_at(member, pin.rev)
    if read is None:
        return PinCheck(pin, UNCHECKED, f"{name}'s clone holds no commit {pin.rev}: fetch it there, then ask again"), []
    library = exported(read.pyproject, [*read.files, *read.unread], member.packages)
    said = f"{name}'s library at {read.commit[:12]}"
    then, held = _library(read.files, read.unread, library), workspace.repos[name]
    if then == _library(workspace.texts[name], workspace.unread.get(name, {}), held):
        return PinCheck(pin, SAME, f"{said} is the one read now", read.commit), []
    base = now.at(name, read, library)
    breaks, leads = _breaks(diff(base, now.graph()), now.consumer)
    why = f"{said} against {name} as read now, {_head_of(workspace, name, read.commit)}"
    unknown = [*_not_parsed(base, name, read.commit), *read.findings, *_said_of(workspace, name, FOLLOWED)]
    return PinCheck(pin, CHECKED, why, read.commit, breaks, leads), unknown


#: Why a pin of a workspace made by hand is not checked: its commit is read from the dependency's clone, whose folder
#: `Workspace.open` keeps (`Workspace.members`).
UNOPENED = "the workspace was not opened by Workspace.open, which keeps each repository's folder to read a commit from"


def _unchecked(pin: Pin) -> str:
    """Why a pin's next bump is not checked; `""` where it is: a git pin naming a commit."""
    if pin.kind in _FOLDERS:
        return f"{pin.consumer} takes {pin.dependency} as it is on disk: it runs what is read now, and no bump waits"
    if pin.kind != "git":
        return f"by {pin.kind}: the code it installs is not read here"
    return "" if pin.rev else "by git with no commit named: which code it installs is not known"


def _library(
    texts: Mapping[str, str], unread: Mapping[str, str], exports: Exported | Repo
) -> tuple[tuple[str, ...], dict[str, str], dict[str, str]]:
    """What a dependency gives the consumer's graph: its exports, its library files' texts and those never read, with
    why (`link.library_files`); two equal give the same graph, so a pin whose library is the one read now has nothing
    to check."""
    return (exports.packages, *link.library_files(texts, unread, exports.library))


def _head_of(workspace: Workspace, name: str, commit: str) -> str:
    """What is read now of a dependency, and whether its HEAD holds the pin's commit, as git says: one that does not is
    behind the pin or on another line, so what is read now may be no bump of the pin."""
    head = workspace.repos[name].commit.partition("+")[0]
    said = f"its working tree at HEAD {head[:12]}"
    held = discover.contains(_root(workspace, name), commit, head)
    if held is None:
        return f"{said}; git cannot tell whether HEAD holds the pin's commit"
    return said if held else f"{said}, which does not hold the pin's commit: what is read now may be no bump of it"


def _not_parsed(graph: Graph, only: str = "", commit: str = "") -> list[Finding]:
    """The files a consumer's graph with its dependencies could not parse, one finding a repository, as `_unparsed`
    says them; given `only`, that dependency's library files alone, at the pinned `commit`."""
    by_repo: dict[str, list[File]] = defaultdict(list)
    for one in graph.unparsed():
        if repo_of(one.path) == (only or repo_of(one.path)):
            by_repo[repo_of(one.path)].append(one)
    found = []
    for repo, files in sorted(by_repo.items()):
        at = f"at {commit[:12]}, {len(files)} library file(s)" if commit else f"{len(files)} file(s)"
        found.append(_not_parsed_in(repo, at, files[0].path.partition("/")[2], files[0].why))
    return found


def _breaks(found: Delta, consumer: str) -> tuple[tuple[Break, ...], tuple[Break, ...]]:
    """The records of `diff`'s answer on the consumer's own files: those the bump breaks (uses and imports of what it
    removes, calls whose arguments no longer fit, imports of a name no longer bound), and apart, those it may break
    (`ambiguous`, a candidate or the reach gone, and `possibly_broken`, calls no graph resolves): leads."""
    mine = f"{consumer}/"
    breaks = [_lost(one, "use") for one in found.broken_uses if one.head.path.startswith(mine)]
    breaks += [_lost(one, "import") for one in found.broken_imports if one.head.path.startswith(mine)]
    breaks += [_misfit(one) for one in found.misfits if one.use.path.startswith(mine)]
    missing = (one for one in found.missing_imports if one.path.startswith(mine))
    breaks += [Break(one.path, one.line, "missing import", link._written(one), _unbound(one)) for one in missing]
    leads = [_lost(one, "ambiguous") for one in found.ambiguous if one.head.path.startswith(mine)]
    possibly = (one for one in found.possibly_broken if one.path.startswith(mine))
    leads += [Break(one.path, one.line, "possibly broken", one.name, POSSIBLY) for one in possibly]
    return tuple(sorted(breaks)), tuple(sorted(leads))


#: What a call no graph resolves after the bump may be: one of what the bump removes, named like it, or bound by a star
#: import in its place (`Delta.possibly_broken`).
POSSIBLY = "resolves to no definition; it may run one the bump removes"


def _unbound(one: Import) -> str:
    """Why an import the bump leaves `missing` raises: the module it names binds the name no way (ImportError)."""
    return f"{one.target} binds it no way after the bump: ImportError"


def _lost(one: BrokenUse | BrokenImport, kind: str) -> Break:
    """A record that reached what the bump removes, `lost`: a use as its kind says it, an import as written."""
    if isinstance(one, BrokenImport):
        return Break(one.head.path, one.head.line, kind, link._written(one.head), f"imports {one.lost}, {GONE}")
    verb = "calls" if one.head.kind == "call" else VERBS.get(one.head.kind, "uses")
    return Break(one.head.path, one.head.line, kind, one.head.name, f"{verb} {one.lost}, {GONE}")


def _misfit(one: Misfit) -> Break:
    """A call whose arguments no longer fit what it runs, as CPython's TypeError says why (`codegraph.Misfit`)."""
    why = f"{one.why} {one.name}" if one.name else one.why
    return Break(one.use.path, one.use.line, "misfit", one.use.name, f"its arguments no longer fit {one.symbol}: {why}")
