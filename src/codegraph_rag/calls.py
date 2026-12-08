"""Calls and uses across a workspace's repositories, by workspace ids: who calls a definition, what it calls, and what a
change to it may affect (the owner's questions of 2026-12-08).

Each repository's own `Use` records are codegraph's; a consumer's use that its own graph found outside the repository,
and that its build with its dependencies resolves into another repository, is the link's (`link.py`), and replaces the
consumer's own record of it. Both are indexed once, both ways, at the first question that asks, never at `open`: what
each user's code uses directly, and, for each definition or file, every use that may run or use it.

What a use may run is codegraph's own reading (`Graph.callers`, `Graph.used_by`), taken across repositories: a call of
a class runs its `__init__` and `__new__`, wherever `lookup`'s walk up its bases finds them, another repository's too;
a dispatching use (`self.m()`, a declared type's member) may run each override of what it reaches, in a subclass of
another repository too. Never guessed: a use two files answer reaches each, `ambiguous`; a call no graph resolves is
kept apart (`unresolved`), by its name as written, as "at least", never as a caller."""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass
from functools import cache, cached_property
from typing import TYPE_CHECKING, NamedTuple

from codegraph import Graph, Use

from .model import Finding, file_of, name_of

if TYPE_CHECKING:
    from .workspace import Workspace

#: The kinds of use that run what they reach, as codegraph's `callers` reads them: a call, a decorator, which Python
#: calls with what it decorates, and a pytest fixture a test or a fixture requests, which pytest runs for it.
CALLS = frozenset({"call", "decorator", "fixture"})
#: The methods a call of a class runs, as codegraph's `callers` reads them.
MAKERS = ("__init__", "__new__")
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
#: The kind of a use `Graph.used_by` answers that no record of the user's says how: taken as the graph gives it.
USED = "use"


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
    the chain `via` (from the changed definition outward)."""

    definition: str
    hops: int
    via: tuple[UseStep, ...]


@dataclass(frozen=True, slots=True, order=True)
class PossibleCall:
    """A call no graph resolves, in `user`'s code at `line`, whose name as written (`name`) ends in the name of `of`:
    it may run `of`, as nothing tells (an untyped parameter's method, an object a function returns). A lead to check,
    never a caller."""

    user: str
    line: int
    name: str
    of: str


class UseIndex:
    """The workspace's uses, both ways: `out`, by the user's file, what each use reaches directly; `into`, by what a use
    may run or use, each such use; and `unresolved`, each call no graph resolves.

    Inside a repository, who may run or use each definition and file is what its graph's `used_by` and `callers`
    answer, whatever they come to read (a pytest fixture, one day: the core's to decide), each with the record that
    says how, or, where none does, `used_by`'s answer alone (`USED`, at line 0). Only what crosses is read here: a
    consumer's uses the links keep, and what a use may run in another repository, by `lookup` and `overrides` read
    across them."""

    def __init__(self, workspace: Workspace) -> None:
        self.tests = workspace.tests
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
        self._runs_of: dict[tuple[str, bool, bool], list[str]] = {}
        crossed: set[tuple[str, str, int, str, str]] = {
            (one.path, one.user, one.line, one.name, one.kind) for one in workspace.uses
        }
        for repo, graph in sorted(workspace.graphs.items()):
            self._repo(repo, graph, crossed)
        for one in workspace.uses:
            reached = self._direct(one, "")
            for end in self._runs(reached[0], one.kind == "call", one.dispatch) if one.symbol else ():
                self.into[end].append(Ref(*self._at(one, ""), end, reached[0], one.dispatch))

    def _repo(self, repo: str, graph: Graph, crossed: set[tuple[str, str, int, str, str]]) -> None:
        """A repository's own uses (each the links replace left out): what each reaches, from its record; who may run
        or use each of its definitions and files, as its graph answers; and what a use may run in another repository."""
        prefix = f"{repo}/"
        mine: dict[str, list[Use]] = defaultdict(list)
        for one in graph.uses:
            if (f"{prefix}{one.path}", one.user, one.line, one.name, one.kind) in crossed:
                continue
            mine[one.user_id].append(one)
            reached = self._direct(one, prefix, into=False)
            for end in self._runs(reached[0], one.kind == "call", one.dispatch) if one.symbol else ():
                if not end.startswith(prefix):  # the graph answers its own repository's
                    self.into[end].append(Ref(*self._at(one, prefix), end, reached[0], one.dispatch))
        paths = {one.path for one in graph.files}
        overrides = cache(graph.overrides)
        for end in [*(one.id for one in graph.symbols), *sorted(paths)]:
            if not (users := graph.used_by(end, tests=True)):
                continue
            called = set(graph.callers(end, tests=True)) if end not in paths else set()
            for user in users:
                held = [
                    Ref(
                        *self._at(one, prefix),
                        f"{prefix}{end}",
                        f"{prefix}{through}" if through else "",
                        one.dispatch,
                        one.status == "ambiguous",
                    )
                    for one in mine.get(user, ())
                    if (through := _through(one, end, called, overrides)) is not None
                ]
                file = user if user in paths else user.rpartition("::")[0]
                self.into[f"{prefix}{end}"] += held or [
                    Ref(f"{prefix}{user}", f"{prefix}{file}", 0, "", USED, f"{prefix}{end}")
                ]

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

    def _runs(self, symbol: str, call: bool, dispatch: bool) -> list[str]:
        """What a use reaching `symbol` may run besides it, as codegraph's `_runs` reads it, across repositories: a
        class's `__init__` and `__new__` where it calls the class, and each override where it dispatches."""
        key = (symbol, call, dispatch)
        if key not in self._runs_of:
            found = {symbol}
            if call and self.kinds.get(symbol) == "class":
                found |= {made for name in MAKERS for made in self.lookup(symbol, name)}
            if dispatch:
                found |= {other for held in tuple(found) for other in self.overrides(held)}
            self._runs_of[key] = sorted(found - {symbol})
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
        path, _, qualname = symbol.rpartition("::")
        owner, _, name = qualname.rpartition(".")
        if not owner or _private(name):
            return []
        found: set[str] = set()
        seen: set[str] = set()
        todo = [f"{path}::{owner}"]
        while todo:
            for below in self._below.get(todo.pop(), ()):
                if below not in seen:
                    seen.add(below)
                    todo.append(below)
                    if (member := f"{below}.{name}") in self.kinds:
                        found.add(member)
        return sorted(found)

    @cached_property
    def _below(self) -> dict[str, list[str]]:
        below: dict[str, list[str]] = defaultdict(list)
        for cls, bases in self.bases.items():
            for base in bases:
                below[base].append(cls)
        return below

    @cached_property
    def by_name(self) -> dict[str, list[Ref]]:
        """The calls no graph resolves, by the last part of their name as written: `thing.total` by `total`."""
        found: dict[str, list[Ref]] = defaultdict(list)
        for one in self.unresolved:
            found[one.name.rpartition(".")[2]].append(one)
        return found


def walk(
    index: UseIndex,
    starts: Iterable[str],
    *,
    kinds: Collection[str] | None = None,
    leave: Collection[str] = frozenset(),
    transitive: bool = True,
    inside: Callable[[str], bool] = lambda _one: False,
) -> dict[str, Affected]:
    """Breadth first from `starts`, through the uses that may run or use each (`kinds` alone where given): each user
    reached once, by its shortest chain. A user in a file of `leave` (the tests, where they are left out) is neither
    listed nor walked through; a test file not left out is walked through, as a helper or a fixture there takes the
    code for the tests that call it (as `query._reached` walks a test file); a user `inside` the subject is never
    listed nor walked through. With `transitive` off, the direct users alone."""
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
            chain = (
                *via,
                UseStep(ref.user, ref.line, here, ref.name, ref.kind, ref.through, ref.dispatch, ref.ambiguous),
            )
            found[ref.user] = Affected(ref.user, len(chain), chain)
            if transitive:
                todo.append((ref.user, chain))
    return found


def names_of(index: UseIndex, definitions: Iterable[str]) -> dict[str, list[str]]:
    """The names a call of each definition is written with, as its last part: its own, and for a class's `__init__` or
    `__new__`, the class's, as calling the class runs them."""
    found: dict[str, list[str]] = defaultdict(list)
    for one in sorted(definitions):
        qualname = name_of(one)
        owner, _, name = qualname.rpartition(".")
        found[name].append(one)
        if name in MAKERS and owner and index.kinds.get(f"{file_of(one)}::{owner}") == "class":
            found[owner.rpartition(".")[2]].append(one)
    return found


def possible(
    index: UseIndex, definitions: Iterable[str], files: Collection[str] | None = None
) -> tuple[tuple[PossibleCall, ...], list[Ref]]:
    """The calls no graph resolves that are named like one of `definitions` (`names_of`), as `PossibleCall`s: in
    `files` alone where given, the rest returned apart, to be counted."""
    listed: set[PossibleCall] = set()
    elsewhere: list[Ref] = []
    for name, held in names_of(index, definitions).items():
        for ref in index.by_name.get(name, ()):
            if files is None or ref.file in files:
                listed |= {PossibleCall(ref.user, ref.line, ref.name, one) for one in held}
            else:
                elsewhere.append(ref)
    return tuple(sorted(listed)), sorted(set(elsewhere))


def _through(one: Use, end: str, called: set[Use], overrides: Callable[[str], tuple[str, ...]]) -> str | None:
    """How a use of a repository runs or uses `end`, by its graph's own ids: directly (`""`); through the definition
    it reaches (its id), where `callers` reads it running `end` (an override, a class's `__init__`) or it dispatches
    to what `end` overrides; None where it does neither."""
    if one.symbol == end or (not one.symbol and end in (one.target, *one.candidates)):
        return ""
    if one.symbol and (one in called or (one.dispatch and end in overrides(one.symbol))):
        return one.symbol
    return None


def _private(name: str) -> bool:
    """A name Python mangles by the class that writes it, `__x`, so no other class's is it (codegraph's `lookup`)."""
    return name.startswith("__") and not name.endswith("__")


def elsewhere(refs: Sequence[Ref], where: str, then: str) -> list[Finding]:
    """The calls named like a definition asked of that resolve to no definition outside the files an answer lists, one
    finding a repository with how many, at the first: Python's duck typing may run the definition there (an object
    passed in), which no reading of imports tells, so the answer is "at least" of them."""
    held: dict[str, list[Ref]] = defaultdict(list)
    for ref in refs:
        held[ref.file.partition("/")[0]].append(ref)
    found = []
    for repo, those in sorted(held.items()):
        first = min(those, key=lambda one: (one.file, one.line, one.name))
        names = sorted({one.name.rpartition(".")[2] for one in those})
        named = ", ".join(names[:3]) + (f" and {len(names) - 3} more" if len(names) > 3 else "")
        detail = f"{len(those)} more call(s) named {named} resolve to no definition in {where}, e.g. "
        found.append(Finding("unresolved", repo, 0, f"{detail}{first.file}:{first.line} {first.name}: {then}"))
    return found
