"""What a change reaches in a repository's code, read from two graphs of it, its code before (`base`) and after
(`head`), and the lines the change changes on each side, as its diff's hunks give them: the definitions those lines are
in, who may run or use them, to a depth the caller chooses, nearest first, and the tests that reach them. adk-review's
code map (codegraph 0.5.0, item 2, amb #1214/#1215): for each change it reviews, the definitions the change touches and
who uses them, as context for its models; it measured, per commit at depth 2 without tests, a median of 2 users, 13 at
the 90th percentile and 52 at most. Only codegraph_rag's `impact_of_diff` answered it before, which reads a working
tree, runs git and writes caches; it reads its mapping and its walk from here now (`code_lines`, `innermost`, `within`,
`ref_of`, `walk`), one rule for both packages.

Pure: two graphs in, each built by the caller (`build`, its `extracted` sharing the facts of the files the change
leaves alone), and the lines; no text, no git.

The mapping: each changed line is in the innermost definitions holding it (`innermost`), on its own side, read on that
side's graph: a method, never its class, but where the line is the class's own; an attribute a method sets beside the
method. A line outside every definition is the module's own code, its file. What the core cannot tell, as it holds no
text, is whether a line is a comment or a blank one: inside a definition such a line changes it, and outside every one
it reads as the module's code, so the answer may hold more than the change reaches, never less. A caller that holds the
text drops those lines first (`code_lines`, codegraph_rag's rule). No definition of a file that does not parse is known,
so its lines are its module's code; a file of another language changes no code.

The walk: breadth first from each changed definition and each inside one (`within`: a class's methods, an attribute a
changed method sets), through the uses the side's graph says may run or use each (`Graph.uses_of`: a call, a read, a
dispatch to an override, a class's `__init__` by a call of the class, a fixture's request), each user once by its
shortest chain, to `depth` (codegraph_rag's answer by definition, `query._by_definition`). A head-side definition's
users are read on the head, a base-side one's on the base: a definition the change removes, and the uses that reached
it, are the base's alone. A user both sides find is listed once, the head's, as the code runs after the change, and a
changed definition is never a user. A test is a user only where `tests`, its file walked through then, as a fixture or
a helper there takes the code to the tests that ask it. A file's module code is run by each importer too, which no use
records: `Graph.importers` gives them, and they are no users here.

Apart, the overrides of each changed method (`Graph.overrides`), which a call dispatching to it may run instead: a
review asks whether each still agrees with it (adk-review, amb #1247, #1249). Of the methods the changed lines are in
alone, never of those `within` adds, read and listed once as the users are. And the creators of each class whose
field the change changes (`creators`): a field of a signed dataclass, NamedTuple or pydantic model is a parameter of
the `__init__` Python makes for it, so each call that creates the class, or a subclass taking that `__init__`, may
break (adk-review, amb #1234 rank 4, #1247, #1249: `Outcome('t')` raises TypeError once a field is required); the
class is not made changed, so its other users are not swept in, and the field's readers stay its users.

A read of a method marked `property` or `cached_property` runs its getter, so in the walk it is a call (`ref_of`'s
`getter`), as `Graph.callers` lists it: with `kinds={"call"}` the walk goes on through it.

Never guessed, and so at least: at each step, the calls no graph resolves that may run what the step before reached
(`Graph.possible_callers`: named like it, in code that reaches it), but those in code listed already; the users the
budget left out, by depth; the files not parsed on a side read, any of which may hold a use."""

from __future__ import annotations

import io
import tokenize
from bisect import bisect_left, bisect_right
from collections import Counter, deque
from collections.abc import Callable, Collection, Container, Iterable, Mapping, Sequence, Set
from dataclasses import dataclass
from typing import Literal, NamedTuple, get_args

from .extract import PYTHON
from .model import (
    _EVERY_CLASS,
    _MAKER_MARKS,
    Graph,
    Symbol,
    Use,
    UseKind,
    _file_of,
    _owner,
    _param_name,
    _run_kind,
    _written_as,
)

Side = Literal["base", "head"]
#: Lines `first` to `last` of a file, 1-based and inclusive, as a diff's hunk gives them.
Range = tuple[int, int]


class Changed(NamedTuple):
    """The lines a change changes in one file, as its diff's hunks give them: on each side, `(first, last)` pairs,
    1-based and inclusive, in the text before (`base`) and after (`head`). An added file has no base ranges, a deleted
    one no head ranges."""

    base: tuple[Range, ...] = ()
    head: tuple[Range, ...] = ()


@dataclass(frozen=True, slots=True, order=True)
class Touched:
    """A definition a changed line is in, the innermost, by its id on the side the line is on; or a file, by its path,
    for a changed line outside every definition: its module's own code."""

    side: Side
    id: str


@dataclass(frozen=True, slots=True, order=True)
class Override:
    """A method that overrides a changed one, read on `side`'s graph (`Graph.overrides`): by their ids, `changed` the
    method a changed line is in, `override` the definition of its name in a class below its own, which a call
    dispatching to `changed` may run instead."""

    side: Side
    changed: str
    override: str


class Ref(NamedTuple):
    """One use into `end`, a definition or a file it may run or use: `user`, the using definition (a file's path for
    its module's own code), in `file`, at `line`, written `name`, of `kind`; `through`, the definition the use reaches
    where `end` runs only by it (an override of it, or its class's `__init__`); `dispatch` where an override may run
    instead; `ambiguous` where `end` is one of several files that answer. Each id behind a prefix where a caller reads
    several graphs at once (codegraph_rag's workspace ids, `<repo>/`)."""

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
    it, a class whose `__init__` it is); `dispatch` where an override may run instead; `ambiguous` where `used` is one
    of several files that answer."""

    user: str
    line: int
    used: str
    name: str
    kind: str
    through: str = ""
    dispatch: bool = False
    ambiguous: bool = False


@dataclass(frozen=True, slots=True, order=True)
class User:
    """A definition, or a file's module code by its path, that may run or use a changed one: read on `side`'s graph,
    `hops` uses away, by the chain `via`, from the changed definition outward (its first step's `used`), each step's
    line on that side."""

    side: Side
    definition: str
    hops: int
    via: tuple[UseStep, ...]


@dataclass(frozen=True, slots=True)
class Impact:
    """`impact`'s answer, each tuple sorted: `changed`, what the changed lines are in, on each side; `users`, who may
    run or use them, the source code's first, then the tests' where asked, each nearest first, the first `budget`;
    `tests`, the tests that reach them, each by its head path; and what it is at least of: `unresolved`, at each step
    from the first, the calls no graph resolves that may run what the step before reached; `cut`, at each depth from
    the first, the users the budget left out; `unparsed`, the files not parsed on a side read. And apart, `overrides`:
    each override of a changed method, which a call dispatching to it may run instead, source before tests; and
    `creators`: for each changed field of a signed dataclass, NamedTuple or pydantic model, each definition holding a
    call that creates the class, or a subclass that takes the field, at one step, its `via` that call, source before
    tests, listed whole."""

    changed: tuple[Touched, ...] = ()
    users: tuple[User, ...] = ()
    tests: tuple[str, ...] = ()
    unresolved: tuple[int, ...] = ()
    cut: tuple[int, ...] = ()
    unparsed: int = 0
    overrides: tuple[Override, ...] = ()
    creators: tuple[User, ...] = ()


def impact(
    base: Graph,
    head: Graph,
    changed: Mapping[str, Changed],
    *,
    depth: int = 2,
    budget: int = 200,
    moved: Mapping[str, str] | None = None,
    tests: bool = False,
    kinds: Collection[str] | None = None,
) -> Impact:
    """What the change from `base` to `head`, two graphs of one repository, reaches (the module's docstring says each
    rule): `changed` gives each file's changed lines, by its head path, a deleted file's by its base path; `moved` maps
    each file the change moved from its base path to its head path, as git's rename detection gives it, so a moved
    file's base lines are read where it was. Users to `depth` uses away, the first `budget` of them; tests among them
    only where `tests`; with `kinds`, the steps past the first only through uses of those kinds, the first through
    every kind, as each direct user is reached by the change (`{"call"}`: a changed constant's readers, then their
    callers; one step of every use helps a model, a flattened second step hurts it, adk-review's measurement, amb
    #1230, #1234), the tests that reach the change still through every kind. `ValueError` for a depth or a budget
    below 1, a kind no use has, or a range not 1-based and in order."""
    if depth < 1 or budget < 1:
        raise ValueError(f"give a depth and a budget of 1 or more, not {depth} and {budget}")
    if kinds is not None and (unknown := set(kinds) - set(get_args(UseKind))):
        raise ValueError(f"no use is of the kind {', '.join(sorted(unknown))}")
    ahead = dict(moved or {})
    back = {new: old for old, new in ahead.items()}
    heads, bases = _Read(head, "head", {}), _Read(base, "base", ahead)
    touched: set[Touched] = set()
    for path, (before, after) in changed.items():
        touched |= heads.touched(path, after) | bases.touched(back.get(path, path), before)
    heads.starts = within(head, (one.id for one in touched if one.side == "head"))
    bases.starts = within(base, (one.id for one in touched if one.side == "base"))
    heads.walked(depth, tests, kinds, set(map(bases.at_head, bases.starts)))
    bases.walked(depth, tests, kinds, {heads.moved(one, back) for one in heads.starts})
    users = _users(heads, bases)
    kept = users[:budget]
    cut = Counter(one.hops for one in users[budget:])
    at_head = {(heads if one.side == "head" else bases).at_head(one.id) for one in touched}
    return Impact(
        tuple(sorted(touched)),
        tuple(kept),
        _tested(heads, bases),
        _unresolved(heads, bases, kept, depth, tests),
        tuple(cut[hops] for hops in range(1, depth + 1)),
        len(heads.unparsed() | set(map(bases.at_head, bases.unparsed()))),
        _overridden(heads, bases, touched, at_head, tests),
        _created(heads, bases, touched, at_head, tests),
    )


class _Read:
    """One side of the change, read on its graph: the definitions its changed lines are in and those inside them
    (`starts`), the changed ones of the other side at its paths (`others`), never users, and its walk."""

    def __init__(self, graph: Graph, side: Side, ahead: Mapping[str, str]) -> None:
        self.graph = graph
        self.side: Side = side
        #: Each file the change moved, from its path on this side to its head path: none on the head's.
        self.ahead = ahead
        self.files = {one.path: one for one in graph.files}
        self.starts: set[str] = set()
        self.others: set[str] = set()
        #: Each user and its chain, as listed; and, where tests are left out of it, the walk through them too, which
        #: finds the tests that reach the change.
        self.found: dict[str, tuple[UseStep, ...]] = {}
        self.reaching: dict[str, tuple[UseStep, ...]] = {}
        self._params: dict[str, tuple[str, ...]] | None = None

    def touched(self, path: str, ranges: Sequence[Range]) -> set[Touched]:
        """What `ranges` of `path` are in, on this side: nothing where the file is not here or no Python."""
        symbols = self.graph._by_path.get(path, ())
        lines = _lines(ranges, max((one.last for one in symbols), default=0))
        if not lines or path not in self.files or not path.endswith(PYTHON):
            return set()
        names, outside = innermost(symbols, lines)
        return {Touched(self.side, f"{path}::{name}") for name in names} | (
            {Touched(self.side, path)} if outside else set()
        )

    def walked(self, depth: int, tests: bool, kinds: Collection[str] | None, others: set[str]) -> None:
        """The walk from `starts`, a changed definition of the other side never a user nor walked through, past its
        first step through uses of `kinds` alone where given; the tests left out of it unless `tests`, and walked
        through apart then, through every kind, for the tests that reach the change."""
        self.others = others
        graph = self.graph

        def into(here: str) -> list[Ref]:
            return [ref_of(one, here, getters=graph._getters) for one in graph.uses_of(here, tests=True)]

        leave = frozenset() if tests else graph._tests
        self.found = walk(
            into, self.starts, kinds=kinds, past=True, leave=leave, inside=others.__contains__, max_depth=depth
        )
        every = tests and kinds is None
        self.reaching = self.found if every else walk(into, self.starts, inside=others.__contains__, max_depth=depth)

    def path_of(self, identifier: str) -> str:
        """The file of a definition's id, or a file's path itself (which may hold `::`, `d/a::b.py`)."""
        return identifier if identifier in self.files else _file_of(identifier)

    def moved(self, identifier: str, mapping: Mapping[str, str]) -> str:
        """`identifier` with its path mapped to the other side's where the change moved its file."""
        path = self.path_of(identifier)
        return f"{mapping.get(path, path)}{identifier[len(path) :]}"

    def at_head(self, identifier: str) -> str:
        """`identifier` at its head path (`moved`), by which a user or a test both sides find is listed once."""
        return self.moved(identifier, self.ahead)

    def test(self, identifier: str) -> bool:
        return self.path_of(identifier) in self.graph._tests

    def runs(self, method: str, override: str) -> bool:
        """Whether a call dispatching to `method` may run `override` on this side (`dispatched`, over `uses_of`)."""
        return dispatched((ref_of(one, override) for one in self.graph.uses_of(override, tests=True)), method)

    def tests(self) -> set[str]:
        """The test files that reach a changed definition on this side: each holding one, each holding a user the walk
        through the tests finds, and each that imports, names or takes from a changed one's file (`tests_for`)."""
        changed = {self.path_of(one) for one in self.starts}
        found = {path for path in changed | set(map(self.path_of, self.reaching)) if path in self.graph._tests}
        return found.union(*(self.graph.tests_for(path) for path in changed))

    def creations(self, field: str, other: _Read) -> list[tuple[Use, str]]:
        """Each call creating the class a changed field is of, or a subclass that passes it on, with the class it
        creates (`_maker_of`, `_taking`): the calls `callers` gives of each, tests among them. None where the change
        reaches no made `__init__`: a class maker's creation may break only where the field is a parameter of its made
        `__init__`, or where its parameters differ between the two sides (`other`), as a line that is none may change
        them (`_: KW_ONLY`, `model_config`'s `extra="forbid"`); a ClassVar, a `field(init=False)` or a pydantic
        private `_x` changed alone leaves every creation running (CPython 3.14, pydantic 2; review round 2 of 0.5.0:
        each listed every creator)."""
        graph = self.graph
        if not (cls := _maker_of(graph, field)):
            return []
        name = field.rpartition(".")[2]

        def takes(symbol: Symbol) -> bool:
            differs = symbol.params != other.params(self.at_head(symbol.id))
            return differs or name in set(map(_param_name, symbol.params))

        if not takes(graph._by_id[cls]):
            return []
        return [(one, made) for made in _taking(graph, cls, takes) for one in graph.callers(made, tests=True)]

    def params(self, at_head: str) -> tuple[str, ...] | None:
        """The parameters this side's class at the head path `at_head` is signed with, None where it holds no such
        class: each class by its head path, read once a side, as only a changed field of a class maker asks."""
        if self._params is None:
            self._params = {self.at_head(one.id): one.params for one in self.graph.symbols if one.kind == "class"}
        return self._params.get(at_head)

    def unparsed(self) -> set[str]:
        """The files not parsed here, where this side was read at all."""
        return {path for path, one in self.files.items() if not one.parsed} if self.starts else set()

    def possible(self, definitions: Iterable[str], tests: bool) -> set[tuple[Side, Use]]:
        """The calls no graph resolves that may run one of `definitions` (`possible_callers`), but those in code this
        side lists already, which add no user: a changed definition's, or a user's."""
        graph = self.graph
        known = self.starts | self.others | self.found.keys()
        found: set[tuple[Side, Use]] = set()
        for one in definitions:
            if one in graph._kinds and any(name in graph._unresolved_calls for name in _written_as(graph._kinds, one)):
                found |= {
                    (self.side, call) for call in graph.possible_callers(one, tests=tests) if call.user_id not in known
                }
        return found


def _users(heads: _Read, bases: _Read) -> list[User]:
    """Both sides' users, one found on both the head's: the source code's first, then the tests', each nearest first,
    then by id."""
    found = [User("head", user, len(via), via) for user, via in heads.found.items()]
    found += [
        User("base", user, len(via), via) for user, via in bases.found.items() if bases.at_head(user) not in heads.found
    ]
    reads = {"head": heads, "base": bases}
    return sorted(found, key=lambda one: (reads[one.side].test(one.definition), one.hops, one.definition, one.side))


def _overridden(
    heads: _Read, bases: _Read, touched: Collection[Touched], changed: Set[str], tests: bool
) -> tuple[Override, ...]:
    """Each override of a method a changed line is in, as its side's `Graph.overrides` gives it: what a call
    dispatching to the changed method may run instead, so a review sees whether each still agrees (adk-review, amb
    #1247, #1249). Only the definitions the lines are in, never those `within` adds: a class's decorator changed would
    list each override of each of its methods. One the change changes too is none, one in a test file only where
    `tests` and a call dispatching to the method may run it (`dispatched`, the rule codegraph_rag reads too), and one
    both sides find, by its ids at their head paths, is listed once, the head's, as `users` lists a user; source before
    tests. `changed`, the definitions the lines are in, at their head paths (`_Read.at_head`)."""
    reads = {"head": heads, "base": bases}
    found: dict[tuple[str, str], Override] = {}
    for one in sorted(touched, key=lambda one: one.side != "head"):
        read = reads[one.side]
        if read.graph._kinds.get(one.id) != "method":
            continue
        for other in read.graph.overrides(one.id):
            key = (read.at_head(one.id), read.at_head(other))
            if key[1] in changed or key in found or (read.test(other) and not (tests and read.runs(one.id, other))):
                continue
            found[key] = Override(one.side, one.id, other)
    return tuple(sorted(found.values(), key=lambda one: (reads[one.side].test(one.override), one)))


def _created(
    heads: _Read, bases: _Read, touched: Collection[Touched], changed: Set[str], tests: bool
) -> tuple[User, ...]:
    """Who creates each class whose field a changed line is in (`_maker_of`): each definition holding a call of the
    class or of a subclass that takes the field (`_taking`), at one step, its `via` that call, once for each class it
    creates, by the first such call where it holds several (adk-review, amb #1234 rank 4, #1247, #1249: a field made
    required breaks `Outcome('t')`; review round 1 of 0.5.0: one entry a definition kept `A(...)` and lost `B(...)`,
    where a field of each changed). Only
    the definitions the lines are in, as for `overrides`, so the class is not made changed and the field's readers stay
    its users; one the change changes too is none, one in a test file only where `tests`, one both sides find listed
    once, the head's; source before tests, listed whole, as a creation that may break is never cut. `changed`, as
    `_overridden` reads it."""
    reads = {"head": heads, "base": bases}
    others = {"head": bases, "base": heads}
    found: dict[tuple[str, str], User] = {}
    for one in sorted(touched, key=lambda one: (one.side != "head", one.id)):
        read = reads[one.side]
        for call, made in read.creations(one.id, others[one.side]):
            key = (read.at_head(call.user_id), read.at_head(made))
            if key[0] in changed or (not tests and read.test(call.user_id)):
                continue
            creator = User(one.side, call.user_id, 1, (as_step(ref_of(call, made), made),))
            if key not in found or (found[key].side == creator.side and creator.via < found[key].via):
                found[key] = creator
    return tuple(sorted(found.values(), key=lambda one: (reads[one.side].test(one.definition), one)))


def _maker_of(graph: Graph, field: str) -> str:
    """The class `field` is a field of, by its id: a variable in the body of a class Python makes the `__init__` of,
    from its fields, and whose parameters sign.py reads (`Symbol.signed`), never an attribute a method of it sets;
    empty for any other definition, a file's path among them."""
    cls, variable = graph._by_id.get(_owner(field)), graph._by_id.get(field)
    if cls is None or variable is None or variable.kind != "variable" or cls.kind != "class":
        return ""
    return cls.id if cls.signed and _MAKER_MARKS.intersection(cls.marks) and graph._in_body(variable) else ""


def _taking(graph: Graph, cls: str, takes: Callable[[Symbol], bool]) -> list[str]:
    """`cls` and each class below it here whose creation passes the change on to the `__init__` Python makes, on
    through each such class: one whose method order runs first a made `__init__` the change reaches (`_passes_on`,
    `takes`: a plain subclass runs its base's, a dataclass below takes its bases' fields first). A class below that
    defines its own `__init__` over a dataclass or a pydantic model, its own `__new__`, another way to one, or that no
    rule signs, is none: what runs in place of the made method is its own code, which a call of it does not show. Below
    a NamedTuple an `__init__` is no matter: its made method is `__new__`, which runs first (review round 3 of
    0.5.0)."""
    found = [cls]
    todo = [cls]
    while todo:
        for below in graph._below.get(todo.pop(), ()):
            if below not in found and _passes_on(graph, below, takes):
                found.append(below)
                todo.append(below)
    return found


def _passes_on(graph: Graph, cls: str, takes: Callable[[Symbol], bool]) -> bool:
    """Whether a call of the class `cls`, below a class maker's, runs a made `__init__` the change reaches, as CPython
    3.14 runs the first `__init__` up the class's method order: walked up its bases here, each way ends at a class
    maker's (a dataclass, a NamedTuple, a pydantic model), whose made `__init__` stands before every class above it
    (`PlainOverRoot` over `@dataclass OverRoot(Root)` runs the made one, never `Root.__init__`), signed and one the
    change reaches (`takes`: the field among its parameters, or its parameters changed). None where a class on the way
    defines its own `__new__`, has a base outside, which may, or a decorator, which may make one, nor where one defines
    its own `__init__` and a way ends at a dataclass or a pydantic model, whose made method is the `__init__` it
    replaces: `class MixinFirst(Mixin, DC)` runs `Mixin.__init__` (review round 1 of 0.5.0: read through its own class
    alone, it was listed). A NamedTuple's made method is `__new__`, which runs before any `__init__`, so below one an
    `__init__` stops nothing: `NTSub(1)`, `NTSub` defining `__init__`, raises from `NT.__new__` once a field is required
    (CPython 3.14; review round 3 of 0.5.0: it was left out). The graph keeps no order of bases written on one line, so
    `class DCFirst(DC, Mixin)`, which CPython runs through `DC`, is left out too: a miss, never a guess."""
    makers: list[Symbol] = []
    inits, seen, todo = False, {cls}, [cls]
    while todo:
        if (symbol := graph._by_id.get(here := todo.pop())) is None:
            return False
        if _MAKER_MARKS.intersection(symbol.marks):
            if not (symbol.signed and takes(symbol)):
                return False
            makers.append(symbol)
            continue
        if f"{here}.__new__" in graph._kinds or _decorated(graph, symbol):
            return False
        inits = inits or f"{here}.__init__" in graph._kinds
        for target, written in graph._bases.get(here, ()):
            if graph._kinds.get(target) == "class":
                if target not in seen:
                    seen.add(target)
                    todo.append(target)
            elif target or graph._imported_as(_file_of(here), written) not in _EVERY_CLASS:
                return False
    return bool(makers) and not (inits and any("namedtuple" not in one.marks for one in makers))


def _decorated(graph: Graph, symbol: Symbol) -> bool:
    """Whether a class's statement applies a decorator the graph records (Python's own record none), as delta reads it:
    one may make an `__init__`."""
    return any(use.kind == "decorator" and use.line <= symbol.head for use in graph._by_user.get(symbol.id, ()))


def _tested(heads: _Read, bases: _Read) -> tuple[str, ...]:
    """The tests that reach the change on either side, by their head paths: a base-side one where the head still holds
    it, as a test the change deletes is none to run."""
    found = heads.tests() | set(map(bases.at_head, bases.tests()))
    return tuple(sorted(path for path in found if path in heads.files))


def _unresolved(heads: _Read, bases: _Read, kept: Sequence[User], depth: int, tests: bool) -> tuple[int, ...]:
    """At each step from the first, the calls no graph resolves that may run what the step before reached: the
    changed definitions for the first, then the users listed that many uses away. A definition both sides walk is
    asked of once, at the head, as a user both find is listed once: asked of each side, one call counted twice."""
    counts = []
    for step in range(1, depth + 1):
        if step == 1:
            reached = {
                "head": heads.starts,
                "base": {one for one in bases.starts if bases.at_head(one) not in heads.starts},
            }
        else:
            reached = {
                side: {one.definition for one in kept if (one.side, one.hops) == (side, step - 1)}
                for side in ("head", "base")
            }
        counts.append(len(heads.possible(reached["head"], tests) | bases.possible(reached["base"], tests)))
    return tuple(counts)


def _lines(ranges: Sequence[Range], top: int) -> list[int]:
    """The lines of `ranges`, each range's past `top` (the last line a definition of the file holds) one line alone,
    as every such line is outside every definition: a range past a file's end costs no more than its definitions."""
    lines: list[int] = []
    for first, last in ranges:
        if not 1 <= first <= last:
            raise ValueError(f"a range of lines is (first, last), from 1 and in order, not {(first, last)}")
        lines += range(first, min(last, top) + 1)
        if last > top:
            lines.append(max(first, top + 1))
    return lines


def innermost(symbols: Sequence[Symbol], lines: Iterable[int]) -> tuple[set[str], list[int]]:
    """The innermost definitions holding each line, by qualified name: a method, never its class, but where the line is
    the class's own (its signature, a decorator, a statement of its body between methods); an attribute a method sets
    on its object beside the method, as neither holds the other. And the lines none holds: the module's own code, in the
    order given. codegraph_rag's rule (`query._mapped`), moved here (codegraph 0.5.0, item 2, amb #1214/#1215). One pass
    over the definitions in order of their first line and the lines in order, each definition held while a line is in
    it (review round 1 of 0.5.0: every definition asked of every line, an added file of 18,000 lines and 6,000
    definitions took 1.94 s; the answer is the same, checked against that scan on random trees)."""
    given = list(lines)
    ordered = sorted(symbols, key=lambda one: one.first)
    held: dict[int, list[str]] = {}
    active: list[Symbol] = []
    at = 0
    for line in sorted(set(given)):
        while at < len(ordered) and ordered[at].first <= line:
            active.append(ordered[at])
            at += 1
        active = [one for one in active if one.last >= line]
        held[line] = [one.qualname for one in active]
    found: set[str] = set()
    for holding in held.values():
        found |= {name for name in holding if not any(other.startswith(f"{name}.") for other in holding)}
    return found, [line for line in given if not held[line]]


#: The tokens that are no code: a changed line holding only these changes nothing that runs.
_NO_CODE = frozenset(
    {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENCODING,
        tokenize.ENDMARKER,
    }
)


def code_lines(text: str) -> frozenset[int]:
    """The lines of `text` holding code, numbered as git numbers them (at each `\\n`): every line of a string among
    them (a blank line in a docstring is the string's), never a comment or a blank line outside one, but a comment on
    the first two, which may be a script's `#!` or the file's encoding. Every line where it does not tokenize. For a
    caller that holds the text, to give `impact` only these: codegraph_rag's rule (`impact_of_diff`), moved here
    (codegraph 0.5.0, item 2, amb #1214/#1215). Text no UTF-8 holds, a lone surrogate, does not tokenize either, as
    it does not parse (`extract`; the read-only audit of 2026-12-23, P2: UnicodeEncodeError went out of here)."""
    text = text.removeprefix("\ufeff")
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(text).readline))
    except tokenize.TokenError, SyntaxError, ValueError:
        return frozenset(range(1, text.count("\n") + 2))
    found: set[int] = set()
    for token in tokens:
        if token.type not in _NO_CODE or (token.type == tokenize.COMMENT and token.start[0] <= 2):
            found.update(range(token.start[0], token.end[0] + 1))
    return frozenset(found)


def within(graph: Graph, ids: Iterable[str]) -> set[str]:
    """`ids`, and each definition whose lines lie inside one of them, in its file: a class's methods, as an import of
    the class takes them; and an attribute a changed method sets on its object first (`self.x = ...`, which the graph
    keeps as the class's, at that line), whose readers read what the method stores. A file's path is itself alone.
    codegraph_rag's rule (`query._inside`), moved here (codegraph 0.5.0, item 2, amb #1214/#1215). Each file's
    definitions sorted by their first line once, those inside a definition found by bisection (review round 1 of 0.5.0:
    each id asked of every definition of its file, an added file of 6,000 definitions took 0.65 s)."""
    found = set(ids)
    ordered: dict[str, tuple[list[Symbol], list[int]]] = {}
    for one in list(found):
        if (held := graph._by_id.get(one)) is None:
            continue
        if (sorted_here := ordered.get(held.path)) is None:
            symbols = sorted(graph._by_path[held.path], key=lambda symbol: symbol.first)
            sorted_here = ordered[held.path] = (symbols, [symbol.first for symbol in symbols])
        symbols, firsts = sorted_here
        inside = symbols[bisect_left(firsts, held.first) : bisect_right(firsts, held.last)]
        found |= {other.id for other in inside if other.last <= held.last}
    return found


def ref_of(one: Use, end: str, prefix: str = "", *, getters: Container[str] = frozenset()) -> Ref:
    """A use that `Graph.uses_of(end)` gives, as a step into `end`: `through` the definition it reaches where that is
    not `end` (an override `end` is, a class whose `__init__` `end` is), and ambiguous where it is one of several
    files that answer; each id behind `prefix` (codegraph_rag's `UseIndex`, which reads it so). Where `end` is one of
    `getters` (`Graph._getters`), a read of it is a call: it runs the getter, as `Graph.callers` lists it
    (`model._run_kind`; codegraph 0.5.0, part B2)."""
    through = "" if not one.symbol or one.symbol == end else f"{prefix}{one.symbol}"
    return Ref(
        f"{prefix}{one.user_id}",
        f"{prefix}{one.path}",
        one.line,
        one.name,
        _run_kind(one, end, getters),
        f"{prefix}{end}",
        through,
        one.dispatch,
        one.status == "ambiguous",
    )


def dispatched(refs: Iterable[Ref], method: str) -> bool:
    """Whether a call dispatching to `method` may run the override `refs` go into: one of them reaches `method` and
    dispatches (`Ref.through`). The uses into an override in a test file are kept only where codegraph's `_Ways` lead
    its object to the call, one file reaching both the call's file and the fake's (`Graph._may_run`; codegraph_rag's
    `UseIndex` across repositories), so this is the rule by which `impact` lists a test file's override, and
    codegraph_rag's too: one rule, never a copy (review round 1 of 0.5.0: core listed one whatever the ways)."""
    return any(ref.dispatch and ref.through == method for ref in refs)


def as_step(ref: Ref, used: str) -> UseStep:
    """A use on the way: `ref`'s user uses `used`."""
    return UseStep(ref.user, ref.line, used, ref.name, ref.kind, ref.through, ref.dispatch, ref.ambiguous)


def walk(
    into: Callable[[str], Iterable[Ref]],
    starts: Iterable[str],
    *,
    kinds: Collection[str] | None = None,
    past: bool = False,
    leave: Collection[str] = frozenset(),
    inside: Callable[[str], bool] = lambda _one: False,
    max_depth: int | None = None,
) -> dict[str, tuple[UseStep, ...]]:
    """Breadth first from `starts`, through the uses that may run or use each (`into`, `kinds` alone where given): each
    user reached once, by its shortest chain, the uses into each taken in order (`Ref`'s), with `past` the first step
    through every kind and `kinds` only past it (impact's, amb #1234). A user in a file of `leave`
    (the tests, where they are left out) is neither listed nor walked through; a test file not left out is walked
    through, as a helper or a fixture there takes the code for the tests that call it; a user `inside` the subject is
    never listed nor walked through. With `max_depth`, those at most that many uses away (breadth first, so each is at
    its shortest chain's length), the direct users alone at 1. codegraph_rag's walk (`calls.walk`), moved here: its
    `callers` and its answer by definition read it across repositories (codegraph 0.5.0, item 2, amb #1214/#1215)."""
    found: dict[str, tuple[UseStep, ...]] = {}
    seen = set(starts)
    todo: deque[tuple[str, tuple[UseStep, ...]]] = deque((one, ()) for one in sorted(seen))
    while todo:
        here, via = todo.popleft()
        for ref in sorted(into(here)):
            kept = kinds is None or (past and not via) or ref.kind in kinds
            if ref.user in seen or not kept or inside(ref.user):
                continue
            if ref.file in leave:
                continue
            seen.add(ref.user)
            chain = (*via, as_step(ref, here))
            found[ref.user] = chain
            if max_depth is None or len(chain) < max_depth:
                todo.append((ref.user, chain))
    return found
