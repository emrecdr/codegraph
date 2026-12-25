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
the uses up, to who calls, by codegraph's own walk (`codegraph.reach.walk`, its `impact`'s, as `Ref` and `UseStep` are
its records: codegraph 0.5.0, item 2, amb #1214/#1215); `down` follows the calls down, to what is called (`callees`),
each step a `UseStep`."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, fields
from typing import TYPE_CHECKING

from codegraph import Graph, Use
from codegraph.model import _CALLS as CALLS  # the kinds of use that run what they reach: codegraph's `callers`' own
from codegraph.model import _MAKERS as MAKERS  # the methods a call of a class runs, as codegraph's `callers` reads them
from codegraph.model import _MAY_NAME_FILE as MAY_NAME_FILE  # the statuses of a record that may reach a file here
from codegraph.model import _WAYS as WAYS  # the kinds of use that are ways: `_Ways.add`'s own
from codegraph.model import (
    _called_name,  # the last part of a call's name, by which `possible_callers` matches it
    _private,  # a name Python mangles by its class: codegraph's `lookup` and `overrides`' rule
    _run_kind,  # a read of a getter is a call: `callers`' rule
    _Ways,  # where a test file's override may run: codegraph's `_runs`' rule
    _written_as,  # the names a call of a definition is written with: `possible_callers`' rule
)
from codegraph.reach import Ref, UseStep, as_step, dispatched, ref_of  # a use as a step, the walk, a fake's rule
from codegraph.reach import walk as walked
from codegraph.uses import MANAGED  # the methods a `with` runs

from .model import Finding, counted, file_of, name_of, repo_of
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


def dispatches(instead: int) -> str:
    """What an answer says where a use dispatches and `instead` overrides may run in place of what it reaches
    (`UseIndex.instead`), said by `how` only where any may."""
    return f"dispatches: {counted(instead, 'override')} may run instead"


def how(kind: str, name: str, end: str, through: str, instead: int = 0) -> str:
    """A use in the library's words: its kind and its name as written; where it runs `end` only through the definition
    it reaches, how: calling `through`, a class whose `__init__` or `__new__` `end` is, or reaching `through`, which
    `end` overrides; and, where it dispatches, how many overrides may run instead (`dispatches`), nothing where none
    may. Said of every dispatching use, the transitive callers of four definitions gave 1,476 steps, 517 so, none with
    an override (measured: the read-only audit of 2026-12-23, P2). JSON's `dispatch` stays codegraph's."""
    text = f"{VERBS.get(kind, 'uses')} {name}".rstrip()
    if through:
        made = name_of(through).rpartition(".")[2] != name_of(end).rpartition(".")[2]
        if not made:
            return f"{text}, reaching {name_of(through)}, which it overrides"
        text += f", calling the class {name_of(through)}"
    return f"{text}, {dispatches(instead)}" if instead else text


@dataclass(frozen=True, slots=True)
# an answer's steps are all counted, so a step is never compared with a plain `UseStep`, which raises TypeError
# pyrefly: ignore[ordered-dataclass-inheritance]
class CountedStep(UseStep):
    """A use on the way, as codegraph's `UseStep` says it, and `instead`: where it dispatches, how many overrides may
    run in place of what it reaches (`UseIndex.instead`), 0 elsewhere. Counted once, as the answer is built, so its
    text and its JSON say it and rendering reads no workspace (the simplify pass of 0.5.5, measured on the standard
    library: counted per line as each answer was rendered, up to four times to fit, the callers of
    `TestCase.assertEqual` took 18.9 s to render, 24 ms since). Ordered as `UseStep` is, by its own fields: the count
    follows from them."""

    instead: int = 0


#: `UseStep`'s fields, in order: a counted step is made of a step's own (`UseIndex.counted`).
_STEP_FIELDS = tuple(one.name for one in fields(UseStep))


@dataclass(frozen=True, slots=True, order=True)
class Affected:
    """A definition, or a file's module code by the file's id, that may run or use a changed one, after `hops` uses, by
    the chain `via` (from the changed definition outward); in `callees`' answer, one the subject's code may run, the
    chain from the subject down."""

    definition: str
    hops: int
    via: tuple[CountedStep, ...]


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
        #: The methods marked `property` or `cached_property`, by workspace ids: a read of one runs its getter, a call
        #: in the walk, as codegraph's `callers` reads it (`Graph._getters`, codegraph 0.5.0, part B2).
        self.getters = {f"{repo}/{one}" for repo, graph in workspace.graphs.items() for one in graph._getters}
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
        self._overrides_of: dict[str, tuple[str, ...]] = {}
        self._placed: dict[str, dict[tuple[str, int, str], list[Ref]]] = {}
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
                ref_of(one, end, prefix, getters=graph._getters)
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
        # each definition a use reaches, its symbol or a candidate (an object of one of several classes, codegraph
        # 0.5.0); an ambiguous import's candidates are files, which run nothing besides
        for start in reached if one.symbol or one.status == "ambiguous" else ():
            for end, overriding in self._runs(start, one.kind == "call", one.dispatch):
                if own and end.startswith(own):
                    continue
                ref = Ref(*self._at(one, prefix, end), end, start, one.dispatch)
                (self._waiting if overriding and file_of(end) in self._tests else self.into[end]).append(ref)

    def _direct(self, one: Use, prefix: str, *, into: bool = True) -> list[str]:
        """What a use reaches directly, by workspace ids, kept in `out` (and in `into` where `into`); a call no graph
        resolves, in `unresolved`."""
        if one.status == "unresolved" and one.kind in CALLS:
            self.unresolved.append(Ref(*self._at(one, prefix), ""))
        if one.status not in MAY_NAME_FILE:  # `missing` reaches its module's file, as `local` did
            return [""]
        ambiguous = one.status == "ambiguous"
        ends = (one.symbol,) if one.symbol else tuple(end for end in (one.target, *one.candidates) if end)
        for end in ends:
            ref = Ref(*self._at(one, prefix, f"{prefix}{end}"), f"{prefix}{end}", "", one.dispatch, ambiguous)
            self.out[ref.file].append(ref)
            if into:
                self.into[ref.end].append(ref)
        return [f"{prefix}{end}" for end in ends]

    def _at(self, one: Use, prefix: str, end: str = "") -> tuple[str, str, int, str, str]:
        """A use's user, file, line, name and kind, by workspace ids: a read of a getter `end` a call (`getters`)."""
        return f"{prefix}{one.user_id}", f"{prefix}{one.path}", one.line, one.name, _run_kind(one, end, self.getters)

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

    def overrides(self, symbol: str) -> tuple[str, ...]:
        """The definitions of a method's name in the classes below its own, at any depth and across repositories, as
        codegraph's `Graph.overrides`: what a call dispatching to it may run instead. Read once a symbol, as every
        dispatching step of an answer asks it (`instead`)."""
        if (held := self._overrides_of.get(symbol)) is None:
            held = self._overrides_of[symbol] = tuple(self._overriding(symbol))
        return held

    def _overriding(self, symbol: str) -> list[str]:
        """`overrides`' reading: each class below the method's own, down from it."""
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

    def instead(self, user: str, line: int, name: str, used: str, through: str = "") -> int:
        """How many overrides may run in place of `used` where the dispatching use `user` makes at `line`, written
        `name`, reaches it (`through` it, where the use runs `used` only so): each of `overrides(used)`, one in a test
        file only where the use's own records into it dispatch to what it reaches (`reach.dispatched`), as `into` keeps
        them where codegraph's `_Ways` lead the fake's object to the use: the rule `impact` lists a test file's override
        by (`query._overridden`), one rule. The uses into an override are read by place once an index (`_by_place`)."""
        own = (user, line, name)
        return sum(
            1
            for one in self.overrides(used)
            if file_of(one) not in self._tests or dispatched(self._by_place(one).get(own, ()), through or used)
        )

    def _by_place(self, end: str) -> dict[tuple[str, int, str], list[Ref]]:
        """The uses into `end`, by their user, line and name as written: each use's own records."""
        if (held := self._placed.get(end)) is None:
            held = {}
            for ref in self.into.get(end, ()):
                held.setdefault((ref.user, ref.line, ref.name), []).append(ref)
            self._placed[end] = held
        return held

    def counted(self, step: UseStep) -> CountedStep:
        """`step`, with how many overrides may run in its place where it dispatches (`instead`)."""
        instead = self.instead(step.user, step.line, step.name, step.used, step.through) if step.dispatch else 0
        return CountedStep(*(getattr(step, name) for name in _STEP_FIELDS), instead=instead)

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
        for one in graph.uses:  # a use of another kind adds no way: asked first, as most uses are calls
            if one.kind in WAYS and (f"{prefix}{one.path}", one.user, one.line, one.name, one.kind) not in crossed:
                ways.add(one, prefix)
    for one in workspace.uses:
        if one.kind in WAYS:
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
    """Breadth first from `starts`, through the uses that may run or use each, across repositories: codegraph's walk
    (`codegraph.reach.walk`, its rule for `kinds`, `leave`, `inside` and `max_depth`), read on the workspace's uses
    (`UseIndex.into`), each user reached once, by its shortest chain, as an `Affected`. One walk for codegraph's
    `impact` and for this package's `callers` and answer by definition (codegraph 0.5.0, item 2, amb #1214/#1215).
    Each step counted (`UseIndex.counted`) once, as a chain shares its steps with those of the users it leads to."""
    found = walked(
        lambda here: index.into.get(here, ()), starts, kinds=kinds, leave=leave, inside=inside, max_depth=max_depth
    )
    made: dict[UseStep, CountedStep] = {}
    for via in found.values():
        for step in via:
            if step not in made:
                made[step] = index.counted(step)
    return {user: Affected(user, len(via), tuple(made[step] for step in via)) for user, via in found.items()}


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
    todo: deque[tuple[str, tuple[CountedStep, ...]]] = deque((one, ()) for one in sorted(seen))
    while todo:
        here, via = todo.popleft()
        for ref in sorted(index.calls_of.get(here, ())):
            if ref.end in seen or inside(ref.end) or file_of(ref.end) in leave:
                continue
            seen.add(ref.end)
            chain = (*via, index.counted(as_step(ref, ref.end)))
            found[ref.end] = Affected(ref.end, len(chain), chain)
            if ref.end in index.kinds and (max_depth is None or len(chain) < max_depth):
                todo.append((ref.end, chain))
    return found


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


#: How Python runs a special method no code names, that codegraph does not read; what a `with` runs it reads where the
#: item's class is known, and `__init__` and `__new__` at each call of their class (`MAKERS`).
_UNWRITTEN = "an operator, a loop, a builtin or a call of the object"
_MANAGED = "a `with` over an object whose class nothing says"


def unwritten(index: UseIndex, asked: Iterable[str]) -> list[Finding]:
    """A finding for each special method asked of that Python runs where no code names it, `len(shop)` its `__len__`,
    `shop == other` its `__eq__`, `shop(1)` its `__call__`: codegraph reads none of those (measured on 2026-12-25: 0 to
    2 more calls a home repository), nor a `with` over an object of no class known (its review round 2 of 0.5.6), so "0
    caller(s)" read as code nothing runs."""
    found = []
    for one in sorted(asked):
        name = name_of(one).rpartition(".")[2]
        special = len(name) > 4 and name.startswith("__") and name.endswith("__") and name not in MAKERS
        if special and index.kinds.get(one) in ("method", "function"):
            how = _MANAGED if name in MANAGED else _UNWRITTEN
            detail = f"Python may run {name} where no code names it ({how}), which codegraph does not read"
            found.append(Finding("unresolved", one, 0, detail))
    return found


def called_names(refs: Iterable[Ref]) -> str:
    """The last names calls are written with, the first three and how many more: `total, sum and 2 more`."""
    names = sorted({one.name.rpartition(".")[2] for one in refs})
    return ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")


def first_call(refs: Iterable[Ref]) -> str:
    """The first of some calls, by file, line and name, as evidence: `path:line name`."""
    one = min(refs, key=lambda ref: (ref.file, ref.line, ref.name))
    return f"{one.file}:{one.line} {one.name}"
