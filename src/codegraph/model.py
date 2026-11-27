"""What a graph holds: plain, frozen records, sorted, holding no source text beyond identifiers, paths and line
numbers (1-based); and the plain lookups a tool asks of it. Ranking is each tool's own policy, on top of these."""

from __future__ import annotations

import json
from dataclasses import dataclass, fields
from functools import cached_property
from pathlib import PurePosixPath
from typing import Any, Literal

from .words import words_of

#: The version of the JSON a graph is written as; one of another version is refused, never half read.
SCHEMA = 2
#: The library's own version, written beside the schema's: a fix to extraction changes the facts with no new schema,
#: so a cache of them is keyed by this too.
VERSION = "0.2.0"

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
    signature ending on `head`, by which a tool renders it from its own text."""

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
    #: Where two or more files answer: each of them, never a pick among them (agreed with adk-review, amb #720).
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
        return tuple(symbol for symbol in self.symbols if _names(self._modules[symbol.path], symbol, name))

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
        """The test files that import `path` or name it (`test_x.py` for `x.py`); with `transitive`, those that reach
        it through other files too, never through a test file: measured on adk-spec, every test imports
        `conftest.py`, which imports the command line, and through it every test reached every file."""
        reached = {one.test for one in self.covers if one.target == path}
        for one in {path, *(self.importers(path, transitive=True) if transitive else ())}:
            reached |= self._into.get(one, set()) & self._tests
        return tuple(sorted(reached))

    def parents(self, symbol: str) -> tuple[str, ...]:
        """A class's bases, by its id: each base's id where resolved, otherwise as written."""
        return tuple(one.target or one.base for one in self.inherits if one.symbol == symbol)

    def matching(self, text: str) -> tuple[tuple[Symbol, int], ...]:
        """The definitions whose names, or their file's name, share words with `text` (split on case and
        underscores), with how many: most first, then by id. A plain lookup: weighing, and leaving tests out, are the
        caller's."""
        wanted = set(words_of(text))
        found = [(symbol, len(wanted & words)) for symbol, words in self._words if wanted & words]
        return tuple(sorted(found, key=lambda one: (-one[1], one[0].id)))

    def to_json(self) -> str:
        """The graph as JSON, its keys and records sorted: the same text for the same code."""
        held: dict[str, Any] = {"schema": SCHEMA, "generator": f"codegraph {VERSION}", "commit": self.commit}
        for name in _RECORDS:
            held[name] = [
                {field.name: getattr(one, field.name) for field in fields(one)} for one in getattr(self, name)
            ]
        return json.dumps(held, sort_keys=True, separators=(",", ":"), ensure_ascii=False)

    @classmethod
    def from_json(cls, text: str) -> Graph:
        """A graph read back from `to_json`. `ValueError` for another schema."""
        held = json.loads(text)
        if held.get("schema") != SCHEMA:
            raise ValueError(f"the graph's schema is {held.get('schema')!r}, and this library reads {SCHEMA}")
        return cls(
            held["commit"],
            tuple(File(**one) for one in held["files"]),
            tuple(Symbol(**one) for one in held["symbols"]),
            tuple(_import(one) for one in held["imports"]),
            tuple(Inherit(**one) for one in held["inherits"]),
            tuple(Covers(**one) for one in held["covers"]),
        )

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
    def _modules(self) -> dict[str, str]:
        return {file.path: ".".join(module_parts(file.path)) for file in self.files}

    @cached_property
    def _words(self) -> list[tuple[Symbol, set[str]]]:
        return [
            (symbol, set(words_of(symbol.qualname)) | set(words_of(stem_of(symbol.path)))) for symbol in self.symbols
        ]


_RECORDS = ("files", "symbols", "imports", "inherits", "covers")


def _import(held: dict[str, Any]) -> Import:
    """An import read back from JSON, its packages and candidates tuples again, as JSON has no tuple."""
    return Import(**(held | {"packages": tuple(held["packages"]), "candidates": tuple(held["candidates"])}))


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
    return any(one == name or one.endswith(f".{name}") for one in (symbol.qualname, f"{module}.{symbol.qualname}"))
