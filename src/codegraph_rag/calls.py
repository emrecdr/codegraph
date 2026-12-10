"""Calls and uses across a workspace's repositories, by workspace ids: who calls a definition, what it calls, and what a
change to it may affect (the owner's questions of 2026-12-08).

Each repository's own `Use` records are codegraph's; a consumer's use that its own graph found outside the repository,
and that its build with its dependencies resolves into another repository, is the link's (`link.py`), and replaces the
consumer's own record of it. Both are indexed once, both ways, at the first question that asks, never at `open`: what
each user's code uses directly, and, for each definition or file, every use that may run or use it.

What a use may run is codegraph's own reading (`Graph.callers`, `Graph.used_by`), taken across repositories: a call of
a class runs its `__init__` and `__new__`, wherever `lookup`'s walk up its bases finds them, another repository's too;
a dispatching use (`self.m()`, a declared type's member) may run each override of what it reaches, in a subclass of
another repository too, one in a test file only where a way leads its object to the use (codegraph 0.5.0, its
`_Ways`, read across repositories through the links). Never guessed: a use two files answer reaches each,
`ambiguous`; a call no graph resolves is kept apart (`unresolved`), by its name as written, as "at least", never as a
caller nor as a callee: a call whose name goes on past the definition it reaches (`self.writer.run()`, `AGENT.run()`)
among them, which codegraph reads as a read of that definition beside such a call, never a call of it. `walk` follows
the uses up, to who calls; `down` follows the calls down, to what is called (`callees`), each step a `UseStep`."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, NamedTuple

from codegraph import Graph, Use
from codegraph.model import _CALLS as CALLS  # the kinds of use that run what they reach: codegraph's `callers`' own
from codegraph.model import _MAKERS as MAKERS  # the methods a call of a class runs, as codegraph's `callers` reads them
from codegraph.model import (
    _called_name,  # the last part of a call's name, by which `possible_callers` matches it
    _private,  # a name Python mangles by its class: codegraph's `lookup` and `overrides`' rule
    _Ways,  # where a test file's override may run: codegraph's `_runs`' rule
    _written_as,  # the names a call of a definition is written with: `possible_callers`' rule
)

from .model import Finding, file_of, name_of, repo_of
from .once import Once

if TYPE_CHECKING:
    from .workspace import Workspace

#: How an answer says a use, by its kind, before its name as written.
VERBS = {
    "call": "as",
    "read": "reads",
    "annotation": "annotates with",
    "decorator": "decorates with",
    "import": "imports by a string",
    "base": "inherits",
    "fixture": "requests the fixture",
}
#: What an answer says where a use dispatches: a subclass's override may run instead of what it reaches.
DISPATCH = "dispatches: an override may run instead"


def how(kind: str, name: str, end: str, through: str, dispatch: bool) -> str:
    """A use in the library's words: its kind and its name as written; where it runs `end` only through the definition
    it reaches, how: calling `through`, a class whose `__init__` or `__new__` `end` is, or reaching `through`, which
    `end` overrides; and whether it dispatches."""
    text = f"{VERBS.get(kind, 'uses')} {name}".rstrip()
    if through:
        made = name_of(through).rpartition(".")[2] != name_of(end).rpartition(".")[2]
        if not made:
            return f"{text}, reaching {name_of(through)}, which it overrides"
        text += f", calling the class {name_of(through)}"
    return text + (f", {DISPATCH}" if dispatch else "")


class Ref(NamedTuple):
    """One use, by workspace ids: `user`, the using definition (a file's id for its module's own code), in `file`, at
    `line`, written `name`, of `kind`; `end`, what it reaches, a definition or a file; `through`, the definition the
    use reaches where `end` runs only by it (an override of it, or its class's `__init__`); `dispatch` where an
    override may run instead; `ambiguous` where `end` is one of several files that answer."""

    user: str
    file: str
    line: int
    name: str
    kind: str
    end: str
    through: str = ""
    dispatch: bool = False
    ambiguous: bool = False


@dataclass(frozen=True, slots=True, order=True)
class UseStep:
    """One use on the way: `user`'s code (a definition, or a file's module code) uses `used` at `line` of its file,
    written `name`, of `kind`; `through`, the definition the use reaches where it runs `used` only so (an override of
    it, a class whose `__init__` it is); `dispatch` where an override may run instead; `ambiguous` where `used` is
    one of several files that answer."""

    user: str
    line: int
    used: str
    name: str
    kind: str
    through: str = ""
    dispatch: bool = False
    ambiguous: bool = False


@dataclass(frozen=True, slots=True, order=True)
class Affected:
    """A definition, or a file's module code by the file's id, that may run or use a changed one, after `hops` uses, by
    the chain `via` (from the changed definition outward); in `callees`' answer, one the subject's code may run, the
    chain from the subject down."""

    definition: str
    hops: int
    via: tuple[UseStep, ...]


@dataclass(frozen=True, slots=True, order=True)
class PossibleCall:
    """A call no graph resolves, in `user`'s code at `line`, whose name as written (`name`) ends in the name of `of`:
    it may run `of`, as nothing tells (an untyped parameter's method, an object a function returns, an attribute's or
    a module object's method, `self.writer.run()`, whose value's type codegraph does not follow: an outside report on
    0.4.1 found such calls neither callers nor possible ones). A lead to check, never a caller."""

    user: str
    line: int
    name: str
    of: str


class UseIndex:
    """The workspace's uses, both ways: `out`, by the user's file, what each use reaches directly; `into`, by what a use
    may run or use, each such use; and `unresolved`, each call no graph resolves.

    Inside a repository, who may run or use each definition and file is its graph's own `uses_of`, each record saying
    how, whatever it comes to read (a pytest fixture's request among them, since 0.4.0: the core's to decide). Only
    what crosses is read here: a consumer's uses the links keep, and what a use may run in another repository, by
    `lookup` and `overrides` read across them (the simplify pass over 0.4.0: a copy of `uses_of` made by hand, from
    `used_by` and `callers`, gave the same `into`, in order, on five repositories of 2,850 files, and took 0.31-0.43 s
    where this takes 0.23-0.26 s)."""

    def __init__(self, workspace: Workspace) -> None:
        self.kinds = {f"{repo}/{one.id}": one.kind for repo, graph in workspace.graphs.items() for one in graph.symbols}
        self.bases: dict[str, list[str]] = defaultdict(list)
        for repo, graph in sorted(workspace.graphs.items()):
            for one in graph.inherits:
                if one.target:
                    self.bases[f"{repo}/{one.symbol}"].append(f"{repo}/{one.target}")
        for link in workspace.links:
            if link.kind == "inherits":
                self.bases[link.source].append(link.target)
        self.out: dict[str, list[Ref]] = defaultdict(list)
        self.into: dict[str, list[Ref]] = defaultdict(list)
        self.unresolved: list[Ref] = []
        self._runs_of: dict[tuple[str, bool, bool], list[tuple[str, bool]]] = {}
        self._tests = workspace.tests
        #: The uses that may run a test file's override in another repository, each kept once the ways are read.
        self._waiting: list[Ref] = []
        crossed: set[tuple[str, str, int, str, str]] = {
            (one.path, one.user, one.line, one.name, one.kind) for one in workspace.uses
        }
        for repo, graph in sorted(workspace.graphs.items()):
            self._repo(repo, graph, crossed)
        for one in workspace.uses:
            self._use(one, "", "")
        if self._waiting:
            self._settle(_ways(workspace, crossed))

    def _settle(self, ways: _Ways) -> None:
        """Each use waiting on a test file's override in another repository, kept where a way leads the override's
        object to it (`_Ways.meet`), as codegraph's own graph keeps one inside a repository."""
        for ref in self._waiting:
            if ways.meet(ref.file, file_of(ref.end)):
                self.into[ref.end].append(ref)
        self._waiting.clear()

    def _repo(self, repo: str, graph: Graph, crossed: set[tuple[str, str, int, str, str]]) -> None:
        """A repository's own uses (each the links replace left out), and who may run or use each of its definitions
        and files, as its graph's `uses_of` answers, but a definition's own use of itself, as `used_by` leaves it."""
        prefix = f"{repo}/"
        for one in graph.uses:
            if (f"{prefix}{one.path}", one.user, one.line, one.name, one.kind) not in crossed:
                self._use(one, prefix, prefix)
        for end in [*(one.id for one in graph.symbols), *sorted({one.path for one in graph.files})]:
            refs = [
                Ref(
                    *self._at(one, prefix),
                    f"{prefix}{end}",
                    "" if not one.symbol or one.symbol == end else f"{prefix}{one.symbol}",
                    one.dispatch,
                    one.status == "ambiguous",
                )
                for one in graph.uses_of(end, tests=True)
                if one.user_id != end
            ]
            if refs:
                self.into[f"{prefix}{end}"] += refs

    def _use(self, one: Use, prefix: str, own: str) -> None:
        """A use's ends: what it reaches directly (`_direct`), in `into` too where no graph's `uses_of` answers it (a
        use the links keep, `own` empty); and what it may run besides, but in the repository `own`, its graph's to
        answer: an override in a test file once the workspace's ways say one leads its object to the use."""
        reached = self._direct(one, prefix, into=not own)
        for end, overriding in self._runs(reached[0], one.kind == "call", one.dispatch) if one.symbol else ():
            if own and end.startswith(own):
                continue
            ref = Ref(*self._at(one, prefix), end, reached[0], one.dispatch)
            (self._waiting if overriding and file_of(end) in self._tests else self.into[end]).append(ref)

    def _direct(self, one: Use, prefix: str, *, into: bool = True) -> list[str]:
        """What a use reaches directly, by workspace ids, kept in `out` (and in `into` where `into`); a call no graph
        resolves, in `unresolved`."""
        if one.status == "unresolved" and one.kind in CALLS:
            self.unresolved.append(Ref(*self._at(one, prefix), ""))
        if one.status not in ("local", "ambiguous"):
            return [""]
        ambiguous = one.status == "ambiguous"
        ends = (one.symbol,) if one.symbol else tuple(end for end in (one.target, *one.candidates) if end)
        for end in ends:
            ref = Ref(*self._at(one, prefix), f"{prefix}{end}", "", one.dispatch, ambiguous)
            self.out[ref.file].append(ref)
            if into:
                self.into[ref.end].append(ref)
        return [f"{prefix}{end}" for end in ends]

    @staticmethod
    def _at(one: Use, prefix: str) -> tuple[str, str, int, str, str]:
        """A use's user, file, line, name and kind, by workspace ids."""
        return f"{prefix}{one.user_id}", f"{prefix}{one.path}", one.line, one.name, one.kind

    def _runs(self, symbol: str, call: bool, dispatch: bool) -> list[tuple[str, bool]]:
        """What a use reaching `symbol` may run besides it, as codegraph's `_runs` reads it, across repositories, each
        with whether it runs only as an override: a class's `__init__` and `__new__` where it calls the class, and each
        override where it dispatches."""
        key = (symbol, call, dispatch)
        if key not in self._runs_of:
            made = {symbol}
            if call and self.kinds.get(symbol) == "class":
                made |= {one for name in MAKERS for one in self.lookup(symbol, name)}
            over = {other for held in made for other in self.overrides(held)} - made if dispatch else set()
            self._runs_of[key] = sorted([(end, False) for end in made - {symbol}] + [(end, True) for end in over])
        return self._runs_of[key]

    def lookup(self, cls: str, name: str) -> list[str]:
        """Where `name` is defined for the class `cls`: its own, else the nearest up each base, across repositories,
        every one where a diamond gives several, as codegraph's `Graph.lookup`; a private `__x` the class's own
        alone."""
        private = _private(name)
        found: set[str] = set()
        seen: set[str] = set()
        todo = [cls]
        while todo:
            if (here := todo.pop()) in seen:
                continue
            seen.add(here)
            if (member := f"{here}.{name}") in self.kinds:
                found.add(member)
            elif not private:
                todo += self.bases.get(here, ())
        return sorted(found)

    def overrides(self, symbol: str) -> list[str]:
        """The definitions of a method's name in the classes below its own, at any depth and across repositories, as
        codegraph's `Graph.overrides`: what a call dispatching to it may run instead."""
        owner, _, name = name_of(symbol).rpartition(".")
        if not owner or _private(name):
            return []
        found: set[str] = set()
        seen: set[str] = set()
        todo = [f"{file_of(symbol)}::{owner}"]
        while todo:
            for below in self._below.get(todo.pop(), ()):
                if below not in seen:
                    seen.add(below)
                    todo.append(below)
                    if (member := f"{below}.{name}") in self.kinds:
                        found.add(member)
        return sorted(found)

    @Once
    def _below(self) -> dict[str, list[str]]:
        below: dict[str, list[str]] = defaultdict(list)
        for cls, bases in self.bases.items():
            for base in bases:
                below[base].append(cls)
        return below

    @Once
    def calls_of(self) -> dict[str, list[Ref]]:
        """What each user's code calls, by the user's id (a definition, or a file's for its module code), for
        `callees`: `into` read the other way, its calls, decorators and fixture requests (`CALLS`), each to what it
        reaches directly or may run besides (a class's `__init__` and `__new__`, each override where it dispatches),
        `through` what it reaches, as `callers` reads them. `into` leaves out a definition's use of itself, which
        `down` never takes, as the subject is seen first (the simplify pass over 0.4.1, against a reading of `out` and
        `_runs` again: the same transitive callees for all 10,854 definitions of three repositories, and the same
        35,552 calls, user by user, on four, 65 uses crossing between two)."""
        found: dict[str, list[Ref]] = defaultdict(list)
        for refs in self.into.values():
            for ref in refs:
                if ref.kind in CALLS:
                    found[ref.user].append(ref)
        return found

    @Once
    def by_name(self) -> dict[str, list[Ref]]:
        """The calls no graph resolves, by the last part of their name as written (codegraph's `_called_name`):
        `thing.total` by `total`."""
        found: dict[str, list[Ref]] = defaultdict(list)
        for one in self.unresolved:
            found[_called_name(one.name)].append(one)
        return found


def _ways(workspace: Workspace, crossed: set[tuple[str, str, int, str, str]]) -> _Ways:
    """The workspace's ways, by codegraph's rule (`codegraph.model._Ways`): each import's, inside a repository and
    through the links (`Workspace.back`), each use's, every repository's own but those the links replace and the
    links', and the files no graph parsed."""
    ways = _Ways({file: [hop.file for hop in hops] for file, hops in workspace.back.items()})
    for repo, graph in sorted(workspace.graphs.items()):
        prefix = f"{repo}/"
        ways.unknown(f"{prefix}{one.path}" for one in graph.files if not one.parsed)
        for one in graph.uses:
            if (f"{prefix}{one.path}", one.user, one.line, one.name, one.kind) not in crossed:
                ways.add(one, prefix)
    for one in workspace.uses:
        ways.add(one)
    return ways


def walk(
    index: UseIndex,
    starts: Iterable[str],
    *,
    kinds: Collection[str] | None = None,
    leave: Collection[str] = frozenset(),
    inside: Callable[[str], bool] = lambda _one: False,
    max_depth: int | None = None,
) -> dict[str, Affected]:
    """Breadth first from `starts`, through the uses that may run or use each (`kinds` alone where given): each user
    reached once, by its shortest chain. A user in a file of `leave` (the tests, where they are left out) is neither
    listed nor walked through; a test file not left out is walked through, as a helper or a fixture there takes the
    code for the tests that call it (as `query._reached` walks a test file); a user `inside` the subject is never
    listed nor walked through. With `max_depth`, those at most that many uses away (breadth first, so each is at its
    shortest chain's length), the direct users alone at 1."""
    found: dict[str, Affected] = {}
    seen = set(starts)
    todo: deque[tuple[str, tuple[UseStep, ...]]] = deque((one, ()) for one in sorted(seen))
    while todo:
        here, via = todo.popleft()
        for ref in sorted(index.into.get(here, ())):
            if ref.user in seen or (kinds is not None and ref.kind not in kinds) or inside(ref.user):
                continue
            if ref.file in leave:
                continue
            seen.add(ref.user)
            chain = (*via, as_step(ref, here))
            found[ref.user] = Affected(ref.user, len(chain), chain)
            if max_depth is None or len(chain) < max_depth:
                todo.append((ref.user, chain))
    return found


def down(
    index: UseIndex,
    starts: Iterable[str],
    *,
    leave: Collection[str] = frozenset(),
    inside: Callable[[str], bool] = lambda _one: False,
    max_depth: int | None = None,
) -> dict[str, Affected]:
    """`walk` the other way, for `callees`: breadth first from `starts` down through what each one's code calls
    (`UseIndex.calls_of`), each callee reached once, by its shortest chain, from the subject down. A callee in a file
    of `leave` (the tests a runner collects, where they are left out) or `inside` the subject is neither listed nor
    walked through, as `walk` leaves a caller; a file a call reaches is listed, never walked through, as a call runs no
    module's code. With `max_depth`, those at most that many calls away."""
    found: dict[str, Affected] = {}
    seen = set(starts)
    todo: deque[tuple[str, tuple[UseStep, ...]]] = deque((one, ()) for one in sorted(seen))
    while todo:
        here, via = todo.popleft()
        for ref in sorted(index.calls_of.get(here, ())):
            if ref.end in seen or inside(ref.end) or file_of(ref.end) in leave:
                continue
            seen.add(ref.end)
            chain = (*via, as_step(ref, ref.end))
            found[ref.end] = Affected(ref.end, len(chain), chain)
            if ref.end in index.kinds and (max_depth is None or len(chain) < max_depth):
                todo.append((ref.end, chain))
    return found


def as_step(ref: Ref, used: str) -> UseStep:
    """A use on the way: `ref`'s user uses `used`."""
    return UseStep(ref.user, ref.line, used, ref.name, ref.kind, ref.through, ref.dispatch, ref.ambiguous)


def names_of(index: UseIndex, definitions: Iterable[str]) -> dict[str, list[str]]:
    """The names a call of each definition is written with, as its last part, by codegraph's own rule (`_written_as`,
    `Graph.possible_callers`'): its own, and for a class's `__init__` or `__new__`, the class's, as calling the class
    runs them. Read here by workspace ids, the class in any repository's graph (amb #1180: one rule, the core's)."""
    found: dict[str, list[str]] = defaultdict(list)
    for one in sorted(definitions):
        for name in _written_as(index.kinds, one):
            found[name].append(one)
    return found


def possible(
    index: UseIndex, definitions: Iterable[str], files: Collection[str] | None = None
) -> tuple[tuple[PossibleCall, ...], list[Ref]]:
    """The calls no graph resolves that are named like one of `definitions` (`names_of`), as `PossibleCall`s: in
    `files` alone where given, the rest returned apart, to be counted. The rule is codegraph's `possible_callers`';
    the files are this package's, across repositories (a consumer's that reach the definition, `elsewhere`'s count)."""
    listed: set[PossibleCall] = set()
    elsewhere: list[Ref] = []
    for name, held in names_of(index, definitions).items():
        for ref in index.by_name.get(name, ()):
            if files is None or ref.file in files:
                listed |= {PossibleCall(ref.user, ref.line, ref.name, one) for one in held}
            else:
                elsewhere.append(ref)
    return tuple(sorted(listed)), sorted(set(elsewhere))


def elsewhere(refs: Sequence[Ref], where: str, then: str) -> list[Finding]:
    """The calls named like a definition asked of that resolve to no definition outside the files an answer lists, one
    finding a repository with how many, at the first: Python's duck typing may run the definition there (an object
    passed in), which no reading of imports tells, so the answer is "at least" of them."""
    held: dict[str, list[Ref]] = defaultdict(list)
    for ref in refs:
        held[repo_of(ref.file)].append(ref)
    found = []
    for repo, those in sorted(held.items()):
        detail = f"{len(those)} more call(s) named {called_names(those)} resolve to no definition in {where}, e.g. "
        found.append(Finding("unresolved", repo, 0, f"{detail}{first_call(those)}: {then}"))
    return found


def called_names(refs: Iterable[Ref]) -> str:
    """The last names calls are written with, the first three and how many more: `total, sum and 2 more`."""
    names = sorted({one.name.rpartition(".")[2] for one in refs})
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def first_call(refs: Iterable[Ref]) -> str:
    """The first of some calls, by file, line and name, as evidence: `path:line name`."""
    one = min(refs, key=lambda ref: (ref.file, ref.line, ref.name))
    return f"{one.file}:{one.line} {one.name}"
