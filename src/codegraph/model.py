"""What a graph holds: plain, frozen records, sorted, holding no source text beyond identifiers, paths and line
numbers (1-based); and the plain lookups a tool asks of it. Ranking is each tool's own policy, on top of these."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, fields
from functools import cache, cached_property
from itertools import chain, pairwise
from pathlib import PurePosixPath
from typing import Any, Literal, get_args

from .words import words_of

#: The version of the JSON a graph is written as; one of another version is refused, never half read.
SCHEMA = 2
#: The library's own version, written beside the schema's: a fix to extraction changes the facts with no new schema,
#: so a cache of them is keyed by this too.
VERSION = "0.2.13"

Kind = Literal["function", "class", "method", "variable"]
#: Where an import resolved: a file here, outside the repository (the standard library or a package), to more than
#: one file here, which is never guessed between, or nowhere a relative import names.
Status = Literal["local", "external", "ambiguous", "unresolved"]
Via = Literal["imports", "name"]


@dataclass(frozen=True, slots=True, order=True)
class File:
    """A file the caller passed: a test or not, and parsed or why not, so that a query says "at least"."""

    path: str
    test: bool
    parsed: bool
    why: str = ""
    main: bool = False


@dataclass(frozen=True, slots=True, order=True)
class Symbol:
    """A name a file defines, its qualified name within its module: from its first decorator to its last line, the
    signature ending on `head`, by which a tool renders it from its own text. A variable may be a class's attribute a
    method sets on its object (`self.x = ...`), at the assignment that first sets it."""

    path: str
    qualname: str
    kind: Kind
    first: int
    head: int
    last: int

    @property
    def id(self) -> str:
        return f"{self.path}::{self.qualname}"


@dataclass(frozen=True, slots=True, order=True)
class Import:
    """An import, as written (`module` with its leading dots), the name it binds, and where it resolved: `target` the
    file it names, `symbol` the definition's id where the name is one (through re-exports, maybe in another file),
    `packages` the `__init__.py` files Python runs on the way."""

    path: str
    line: int
    module: str
    name: str
    bound: str
    status: Status
    target: str = ""
    symbol: str = ""
    packages: tuple[str, ...] = ()
    #: Where two or more files answer, each of them (agreed with adk-review, amb #720).
    candidates: tuple[str, ...] = ()
    lazy: bool = False
    type_checking: bool = False

    @property
    def local(self) -> bool:
        """Whether it names another file of the repository."""
        return self.status == "local" and self.target != self.path


@dataclass(frozen=True, slots=True, order=True)
class Inherit:
    """A class's base, as written, and its definition's id where resolved."""

    symbol: str
    line: int
    base: str
    target: str = ""


@dataclass(frozen=True, slots=True, order=True)
class Covers:
    """A test file that reaches a file: by importing it, or by its name alone (`test_x.py` for `x.py`)."""

    test: str
    target: str
    via: Via


@dataclass(frozen=True)
class Graph:
    """A repository's code at `commit`, an opaque label the caller gives. Its lookups' indexes are built once, at
    their first use."""

    commit: str
    files: tuple[File, ...]
    symbols: tuple[Symbol, ...]
    imports: tuple[Import, ...]
    inherits: tuple[Inherit, ...]
    covers: tuple[Covers, ...]

    def unparsed(self) -> tuple[File, ...]:
        """The files not read, each with why: what every answer below is "at least" of."""
        return tuple(file for file in self.files if not file.parsed)

    def definition(self, name: str) -> tuple[Symbol, ...]:
        """Every definition `name` could be, by its qualified name (`Engine.run`), its last parts, or its module's
        dotted name before it (`app.core.Engine`): an ambiguous name gives each, never a pick."""
        held = self._by_last.get(name.rpartition(".")[2], ())
        return tuple(symbol for symbol in held if _names(self._modules[symbol.path], symbol, name))

    def importers(self, path: str, *, transitive: bool = False, tests: bool = False) -> tuple[str, ...]:
        """The files that import `path`, or run it as a package on the way to what they import; tests left apart
        unless `tests`; with `transitive`, those that import them too, and on."""
        leave = set() if tests else self._tests
        found: set[str] = set()
        todo = [path]
        while todo:
            for importer in sorted(self._into.get(todo.pop(), ())):
                if importer not in found and importer not in leave:
                    found.add(importer)
                    if transitive:
                        todo.append(importer)
        found.discard(path)
        return tuple(sorted(found))

    def tests_for(self, path: str, *, transitive: bool = False) -> tuple[str, ...]:
        """The test files that import `path`, name it (`test_x.py` for `x.py`), or take a definition it holds through
        a re-export, as `users` reads them (the Graphify reading: adk-spec took them from `users` by hand, and 13 were
        missed across adk-spec, adk-review and codegraph); with `transitive`, those that reach it through other files
        too, never through a test file: measured on adk-spec, every test imports `conftest.py`, which imports the
        command line, and through it every test reached every file."""
        reached = set(self._covered.get(path, ()))
        for one in {path, *(self.importers(path, transitive=True) if transitive else ())}:
            reached |= (self._into.get(one, set()) | self._takes.get(one, set())) & self._tests
        return tuple(sorted(reached))

    def parents(self, symbol: str) -> tuple[str, ...]:
        """A class's bases, by its id: each base's id where resolved, otherwise as written."""
        return tuple(target or written for target, written in self._bases.get(symbol, ()))

    def lookup(self, cls: str, name: str) -> tuple[str, ...]:
        """Where `name` is defined for the class `cls`, by their ids: the class's own, else the nearest definition up
        each base it resolves, every one, never a pick where several are, as Python's method order picks one. A base
        that is no class here stops its line, so the answer is "at least". Checked against CPython over 300 random
        hierarchies of three modules, each member defined unconditionally: its answer was always among these, alone
        where no diamond gave two (adk-spec's `_member_of` and Graphify's `_overridden_members` walk the bases by
        hand). A private name, `__x`, is the class's own alone: Python mangles it by the class that writes it,
        `_Base__x`, so a subclass's `self.__x` never reaches a base's (adk-review, amb #776). Not here, as no line
        defines them: the members every class has from `object` (`__init__`, `__eq__`), and those a class decorator
        makes (`@dataclass`'s `__init__`); a caller asks those itself (the code review of 0.2.5). A member defined
        under a condition, `if TYPE_CHECKING:`, a platform's `if`, a `try`, is taken as the class's own: where it is
        false as the code runs, Python takes a base's, which is then not among these (adk-review, amb #776: 8 in the
        standard library; telling them apart needs a field on `Symbol`, a schema of its own)."""
        private = name.startswith("__") and not name.endswith("__")
        found: set[str] = set()
        seen: set[str] = set()
        todo = [cls]
        while todo:
            if (here := todo.pop()) in seen:
                continue
            seen.add(here)
            if (member := f"{here}.{name}") in self._kinds:
                found.add(member)
            elif not private:
                todo += [target for target, _written in self._bases.get(here, ()) if target]
        return tuple(sorted(found))

    def open_bases(self, cls: str) -> tuple[str, ...]:
        """The bases up the walk from the class `cls` that are no class here, any of which may define any member: one
        unresolved by the full dotted name of the import that binds it, `requests.exceptions.ConnectionError` for
        `from requests.exceptions import ConnectionError`, else as written (Python's own, `Exception`; a call,
        `namedtuple()`); by its id where another kind of definition stands there (`Base = declarative_base()`). With
        `lookup`, adk-spec's whether a member is defined: found, or open, or neither (amb #752, #756, #766: a base
        written `ConnectionError` read as Python's own). Never `object`, every class's base and none `lookup` reads,
        so `class A(object)` is `class A:` (adk-review, amb #776: 4,631 standard-library classes had it open)."""
        found: set[str] = set()
        seen: set[str] = set()
        todo = [cls]
        while todo:
            if (here := todo.pop()) in seen:
                continue
            seen.add(here)
            for target, written in self._bases.get(here, ()):
                if not target:
                    if (named := self._imported_as(_file_of(here), written)) not in _EVERY_CLASS:
                        found.add(named)
                elif self._kinds.get(target) == "class":
                    todo.append(target)
                else:
                    found.add(target)
        return tuple(sorted(found))

    def users(self, path: str, *, tests: bool = False) -> tuple[str, ...]:
        """The files that import `path`, as `importers` reads them, and those that take a definition it holds through
        another file's re-export: `from pkg import Engine`, Engine defined in pkg/core.py, uses pkg/core.py. Tests
        left apart unless `tests`. adk-spec's reach (amb #749, #755); `importers` keeps its binding semantics, as
        adk-review asked. A module a re-export passes on under a name (`from . import core as engine`) is no
        definition, and the graph keeps none of it: such a user is not among these (the code review of 0.2.5), nor one
        taking it through a star import, `from pkg import *`, which takes no one definition: it imports the package
        (adk-review, amb #776)."""
        leave = set() if tests else self._tests
        found = set(self.importers(path, tests=tests)) | (self._takes.get(path, set()) - leave)
        found.discard(path)
        return tuple(sorted(found))

    def matching(self, text: str) -> tuple[tuple[Symbol, int], ...]:
        """The definitions whose names, or their module's own name, share words with `text` (split on case and
        underscores), with how many: most first, then by id. A package's module is its folder's name, `pkg` for
        `pkg/__init__.py`, never `init`, which matched every package's definitions (the Graphify reading: 38 in
        adk-spec). A plain lookup: weighing, and leaving tests out, are the caller's."""
        wanted = set(words_of(text))
        found = [(symbol, len(wanted & words)) for symbol, words in self._words if wanted & words]
        return tuple(sorted(found, key=lambda one: (-one[1], one[0].id)))

    def to_json(self) -> str:
        """The graph as JSON, its keys and records sorted: the same text for the same code."""
        held: dict[str, Any] = {"schema": SCHEMA, "generator": _GENERATOR, "commit": self.commit}
        for name in _RECORDS:
            held[name] = [
                {field.name: getattr(one, field.name) for field in fields(one)} for one in getattr(self, name)
            ]
        return json.dumps(held, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    @classmethod
    def from_json(cls, text: str) -> Graph:
        """A graph read back from `to_json`. `ValueError` for another schema or version, or for anything this library
        never wrote: a graph may come from a file another hand wrote (the code review of v0.2), so each record must
        hold exactly the fields this library writes, each of its type, and name only the graph's own files at paths
        git lists. A file at another path is listed, never read, and named by no record (the audit of v0.2: a crafted
        graph listed `/etc/passwd` and gave it a definition, whose lines a tool would have read). And the records must
        hold together as `link` makes them, `_as_written`."""
        held = json.loads(text)
        if not isinstance(held, dict):
            raise ValueError("a graph is a JSON object")
        if held.get("schema") != SCHEMA:
            raise ValueError(f"the graph's schema is {held.get('schema')!r}, and this library reads {SCHEMA}")
        if held.get("generator") != _GENERATOR:
            raise ValueError(f"{held.get('generator')!r} wrote the graph, and this is {_GENERATOR}: build it again")
        if not isinstance(commit := held.get("commit"), str):
            raise ValueError("a graph's commit is a string")
        graph = cls(commit, **{name: _records(kind, held.get(name)) for name, kind in _RECORDS.items()})
        known = {one.path for one in graph.files if listable(one.path)}
        if not all(listable(one.path) for one in graph.files if one.parsed):
            raise ValueError("a file the graph parsed is at a path git never lists")
        if stray := next((one for one in _named(graph) if one and one not in known), None):
            raise ValueError(f"the graph names {stray!r}, none of its files at a path git lists")
        _as_written(graph)
        return graph

    @cached_property
    def _tests(self) -> set[str]:
        return {file.path for file in self.files if file.test}

    @cached_property
    def _into(self) -> dict[str, set[str]]:
        """Each file, and the files that import it or run it as a package on the way."""
        into: dict[str, set[str]] = {}
        for one in self.imports:
            if one.local:
                for target in (one.target, *one.packages):
                    into.setdefault(target, set()).add(one.path)
        return into

    @cached_property
    def _kinds(self) -> dict[str, str]:
        """Each definition's id, and its kind."""
        return {one.id: one.kind for one in self.symbols}

    @cached_property
    def _bases(self) -> dict[str, list[tuple[str, str]]]:
        """Each class, and each of its bases: its id where resolved here, empty otherwise, and as written."""
        bases: dict[str, list[tuple[str, str]]] = {}
        for one in self.inherits:
            bases.setdefault(one.symbol, []).append((one.target, one.base))
        return bases

    def _imported_as(self, path: str, written: str) -> str:
        """`written`, a name in `path`, by the full dotted name of the import that binds its first part: `from m import
        N as B` makes `B.x` `m.N.x`, `import a.b as c` makes `c.x` `a.b.x`, `import a.b` binds `a` as itself. As written
        where no import that runs at the top binds it, or two bind it differently."""
        head, _dot, rest = written.partition(".")
        spelled = set()
        for one in self._binders.get((path, head), ()):
            if one.name:
                prefix = f"{one.module}.{one.name}"
            else:
                prefix = one.module if one.bound != one.module.split(".")[0] else one.bound
            spelled.add(f"{prefix}.{rest}" if rest else prefix)
        return spelled.pop() if len(spelled) == 1 else written

    @cached_property
    def _binders(self) -> dict[tuple[str, str], list[Import]]:
        """Each file's absolute imports that run at its top, by the name each binds: never a function's, one under
        `TYPE_CHECKING`, a star's or a relative one's."""
        binders: dict[tuple[str, str], list[Import]] = {}
        for one in self.imports:
            if not (one.lazy or one.type_checking or one.name == "*" or one.module.startswith(".") or not one.module):
                binders.setdefault((one.path, one.bound), []).append(one)
        return binders

    @cached_property
    def _takes(self) -> dict[str, set[str]]:
        """Each file, and the files whose imports take a definition it holds, whichever file they name."""
        takes: dict[str, set[str]] = {}
        for one in self.imports:
            if one.symbol:
                takes.setdefault(_file_of(one.symbol), set()).add(one.path)
        return takes

    @cached_property
    def _covered(self) -> dict[str, set[str]]:
        """Each file, and the tests its `Covers` name."""
        covered: dict[str, set[str]] = {}
        for one in self.covers:
            covered.setdefault(one.target, set()).add(one.test)
        return covered

    @cached_property
    def _by_last(self) -> dict[str, list[Symbol]]:
        """Each definition by the last part of its qualified name, which any name `definition` takes for it ends in."""
        held: dict[str, list[Symbol]] = {}
        for one in self.symbols:
            held.setdefault(one.qualname.rpartition(".")[2], []).append(one)
        return held

    @cached_property
    def _modules(self) -> dict[str, str]:
        return {file.path: ".".join(module_parts(file.path)) for file in self.files}

    @cached_property
    def _words(self) -> list[tuple[Symbol, set[str]]]:
        return [
            (symbol, set(words_of(symbol.qualname)) | set(words_of(" ".join(module_parts(symbol.path)[-1:]))))
            for symbol in self.symbols
        ]


_GENERATOR = f"codegraph {VERSION}"
_RECORDS: dict[str, Any] = {"files": File, "symbols": Symbol, "imports": Import, "inherits": Inherit, "covers": Covers}
#: The fields of each record that name one of the graph's files: a path, or a definition's id, `path::qualname`.
_NAMING = {
    "symbols": ("path",),
    "imports": ("path", "target", "symbol", "packages", "candidates"),
    "inherits": ("symbol", "target"),
    "covers": ("test", "target"),
}
#: Those of them that hold a definition's id, whose path is all before its last `::`: a qualified name holds none, and
#: a path may, as git lists `d/a::b.py` on POSIX (the Graphify audit: such a graph was refused as none of its own).
_IDS = {("imports", "symbol"), ("inherits", "symbol"), ("inherits", "target")}
_PLAIN = {"str": str, "int": int, "bool": bool}
_CHOICES = {name: frozenset(get_args(held)) for name, held in (("Kind", Kind), ("Status", Status), ("Via", Via))}
_DRIVE = re.compile(r"[A-Za-z]:")
#: `object`, as written or by the module's import, which open_bases never names.
_EVERY_CLASS = frozenset({"object", "builtins.object"})


def listable(path: str) -> bool:
    """Whether `path` is one git lists: relative, `/`-separated, with no empty, `.` or `..` part, and no NUL, which
    no path git lists holds and none a tool could open (the audit of v0.2.5). A backslash is a letter of a file's
    name on a POSIX system, and is kept."""
    parts = set(path.split("/"))
    whole = bool(path) and "\0" not in path
    return whole and not path.startswith("/") and not _DRIVE.match(path) and not {"", ".", ".."} & parts


def _records(kind: Any, held: object) -> tuple[Any, ...]:
    if not isinstance(held, list):
        raise ValueError(f"a graph's {kind.__name__} records are a list")
    return tuple(_record(kind, one) for one in held)


def _record(kind: Any, held: object) -> Any:
    """One record as this library writes it: exactly its fields, each of its type; a list a tuple again, as JSON has
    no tuple."""
    names, typed, tuples = _shape(kind)
    if not isinstance(held, dict) or held.keys() != names:
        raise ValueError(f"a {kind.__name__} record is not as this library writes it")
    for name, annotation in typed:
        if not _typed(annotation, held[name]):
            raise ValueError(f"a {kind.__name__}'s {name} is not as this library writes it")
    return kind(**(held | {name: tuple(held[name]) for name in tuples})) if tuples else kind(**held)


@cache
def _shape(kind: Any) -> tuple[set[str], tuple[tuple[str, str], ...], tuple[str, ...]]:
    """A record's field names, each one's annotation, and those JSON gives as a list: read once a kind."""
    typed = tuple((field.name, str(field.type)) for field in fields(kind))
    return (
        {name for name, _ in typed},
        typed,
        tuple(name for name, annotation in typed if annotation.startswith("tuple")),
    )


def _typed(annotation: str, value: object) -> bool:
    if annotation == "tuple[str, ...]":
        return isinstance(value, list) and all(type(one) is str for one in value)
    if annotation in _CHOICES:
        return type(value) is str and value in _CHOICES[annotation]
    return type(value) is _PLAIN[annotation]  # never a bool for an int


def _as_written(graph: Graph) -> None:
    """What every graph this library writes holds across its records, so that one another hand wrote is refused before
    a tool trusts it (the audit of v0.2.5): each record list in order, no file or definition twice, every record on a
    file the graph read, every id a definition's, lines in order, each import's status agreeing with what it names,
    each `Covers` from a test to a file that is none. A definition on a file the caller withheld is the one that
    matters most: a tool would read its lines. None of the library's own graphs of the standard library and
    site-packages breaks one (measured)."""
    for name in _RECORDS:
        if any(one > after for one, after in pairwise(getattr(graph, name))):
            raise ValueError(f"a graph's {name} are not in the order this library writes them")
    ids = {one.id for one in graph.symbols}
    if len({one.path for one in graph.files}) < len(graph.files) or len(ids) < len(graph.symbols):
        raise ValueError("a graph lists a file or a definition twice")
    _on_read_files(graph, ids)
    if any(not 1 <= one.first <= one.head <= one.last for one in graph.symbols):
        raise ValueError("a definition's lines are not in order, each from 1")
    if any(one.line < 1 for one in chain(graph.imports, graph.inherits)):
        raise ValueError("an import's or a base's line is not from 1")
    if stray := next((one for one in graph.imports if not _agrees(one)), None):
        raise ValueError(f"an import's status, {stray.status!r}, disagrees with what it names")


def _on_read_files(graph: Graph, ids: set[str]) -> None:
    """Every definition, import, base and test reached on a file the graph read, and every id among `ids`, the
    definitions'. The ids are a set made for the check and let go: kept as the graph's `_kinds`, a graph a caller
    reads only for its importers would hold one string a definition it never asks for (the code review of 0.2.10)."""
    read = {one.path for one in graph.files if one.parsed}
    owners = chain(
        (one.path for one in graph.symbols),
        (one.path for one in graph.imports),
        (_file_of(one.symbol) for one in graph.inherits),
        (one.test for one in graph.covers),
    )
    if stray := next((one for one in owners if one not in read), None):
        raise ValueError(f"the graph holds a record of {stray!r}, a file it did not read")
    named = chain((one.symbol for one in graph.imports), *((one.symbol, one.target) for one in graph.inherits))
    if stray := next((one for one in named if one and one not in ids), None):
        raise ValueError(f"the graph names {stray!r}, none of its definitions")
    if any(one.test not in graph._tests or one.target in graph._tests for one in graph.covers):
        raise ValueError("a graph's Covers is not from a test to a file that is none")


def _agrees(one: Import) -> bool:
    """An import's status as `link` gives it: a file it names exactly where local, with the packages it runs and the
    definition it reaches; two candidates or more exactly where ambiguous."""
    match one.status:
        case "local":
            return bool(one.target) and not one.candidates
        case "ambiguous":
            return len(one.candidates) >= 2 and not (one.target or one.symbol or one.packages)
        case _:
            return not (one.candidates or one.target or one.symbol or one.packages)


def _named(graph: Graph) -> Iterator[str]:
    """Every path the graph's records name, a definition's id by its own."""
    for name, naming in _NAMING.items():
        for one in getattr(graph, name):
            for field in naming:
                value = getattr(one, field)
                for held in value if isinstance(value, tuple) else (value,):
                    yield (_file_of(held) or held) if (name, field) in _IDS else held


def _file_of(identifier: str) -> str:
    """The file a definition's id, `path::qualname`, names: all before its last `::`, as a qualified name holds none
    and a path may, `d/a::b.py` on POSIX (the Graphify audit; split at its first, open_bases named a base by no
    import, the audit of 0.2.11)."""
    return identifier.rpartition("::")[0]


def module_parts(path: str) -> tuple[str, ...]:
    """A file's dotted module parts by its path: `src/pkg/core.py` is `(src, pkg, core)`; a package is its folder."""
    parts = PurePosixPath(path).with_suffix("").parts
    return parts[:-1] if parts and parts[-1] == "__init__" else parts


def stem_of(path: str) -> str:
    return PurePosixPath(path).stem


def tested_name(path: str) -> str:
    """The name a test file's own name gives what it tests: `x` for `test_x.py` or `x_test.py`; empty otherwise."""
    stem = stem_of(path)
    if stem.startswith("test_"):
        return stem.removeprefix("test_")
    return stem.removesuffix("_test") if stem.endswith("_test") else ""


def looks_like_test(path: str) -> bool:
    """Whether `path` is a test by the shapes pytest and unittest share: under a `tests` or `test` folder, `test_*`,
    `*_test` or `conftest.py`. The default of `build`'s `tests`; a caller may pass its own rule."""
    held = PurePosixPath(path)
    return bool({"tests", "test"} & set(held.parts[:-1])) or bool(tested_name(path)) or held.name == "conftest.py"


def _names(module: str, symbol: Symbol, name: str) -> bool:
    """Whether `name` spells the definition: its qualified name, its last parts, or its module's dotted name before it;
    a module at the top of the tree, the root's `__init__.py`, has no name to put before it (`.Thing` named one)."""
    spelled = (symbol.qualname, f"{module}.{symbol.qualname}") if module else (symbol.qualname,)
    return any(one == name or one.endswith(f".{name}") for one in spelled)
