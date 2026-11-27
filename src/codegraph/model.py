"""What a graph holds: plain, frozen records, sorted, holding no source text beyond identifiers, paths and line
numbers; and the queries a tool asks of it, each answered as plain data."""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Literal

from .rank import pagerank, words_of

#: The version of the JSON a graph is written as; one of another version is refused, never half read.
SCHEMA = 1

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
    """An import, as written (`module` with its leading dots), the name it binds, where it resolved: `target` the
    file, `symbol` the definition's id where the name is one, followed through re-exports."""

    path: str
    line: int
    module: str
    name: str
    bound: str
    status: Status
    target: str = ""
    symbol: str = ""
    lazy: bool = False
    type_checking: bool = False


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


@dataclass(frozen=True, slots=True)
class Graph:
    """A repository's code at `commit`, an opaque label the caller gives."""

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
        return tuple(symbol for symbol in self.symbols if _names(symbol, name))

    def importers(self, path: str, *, transitive: bool = False, tests: bool = False) -> tuple[str, ...]:
        """The files that import `path`, tests left apart unless `tests`; with `transitive`, those that import them
        too, and on."""
        leave = set() if tests else self._tests()
        into = self._into()
        found: set[str] = set()
        todo = [path]
        while todo:
            for importer in sorted(into.get(todo.pop(), ())):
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
        tests, into = self._tests(), self._into()
        reached = {one.test for one in self.covers if one.target == path}
        for one in {path, *(self.importers(path, transitive=True) if transitive else ())}:
            reached |= into.get(one, set()) & tests
        return tuple(sorted(reached))

    def parents(self, symbol: str) -> tuple[str, ...]:
        """A class's bases, by its id: each base's id where resolved, otherwise as written."""
        return tuple(one.target or one.base for one in self.inherits if one.symbol == symbol)

    def hubs(self, limit: int = 10) -> tuple[tuple[str, int], ...]:
        """The files most files import, with how many: imports from tests and from `__init__` re-exports aside."""
        leave = self._tests()
        importers: dict[str, set[str]] = {}
        for one in self._local():
            if one.path not in leave and not one.path.endswith(("__init__.py", "__init__.pyi")):
                importers.setdefault(one.target, set()).add(one.path)
        counted = sorted(((path, len(held)) for path, held in importers.items()), key=lambda kv: (-kv[1], kv[0]))
        return tuple(counted[:limit])

    def matching(self, text: str, *, tests: bool = False) -> tuple[tuple[Symbol, float], ...]:
        """The definitions whose names, or their file's name, share words with `text` (split on case and
        underscores), best first: each word weighs by how rare it is among the definitions, a private name a tenth.
        Test files' are left out unless `tests`: measured on adk-spec, test names are sentences, and they outweighed
        the code in every request's matches."""
        leave = set() if tests else self._tests()
        held = [(symbol, _words(symbol)) for symbol in self.symbols if symbol.path not in leave]
        spread = Counter(word for _symbol, words in held for word in words)
        wanted = set(words_of(text))
        found = []
        for symbol, words in held:
            rare = math.fsum(math.log(len(held) / spread[word]) for word in sorted(wanted & words))
            if rare > 0:
                private = symbol.qualname.rsplit(".", 1)[-1].startswith("_")
                found.append((symbol, round(rare * (0.1 if private else 1.0), 6)))
        return tuple(sorted(found, key=lambda one: (-one[1], one[0].id)))

    def ranked(self, seeds: Mapping[str, float], limit: int = 20) -> tuple[tuple[str, float], ...]:
        """The files ranked by a personalised PageRank over imports and tests, restarting at `seeds` (paths, with
        weights), every file where none: fixed iterations, ties by path, so the same answer every time. It restarts
        often (damping 0.5), so the rank stays near the seeds rather than with the most imported files: measured on
        adk-spec, the file a request was about stood a place or more higher than at the usual 0.85."""
        links: dict[str, dict[str, float]] = {}
        for one in self._local():
            _link(links, one.path, one.target, 1.0)
            _link(links, one.target, one.path, 0.5)
        for one in self.covers:
            _link(links, one.test, one.target, 0.5)
            _link(links, one.target, one.test, 0.25)
        scores = pagerank([file.path for file in self.files], links, seeds, damping=0.5)
        ordered = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
        return tuple((path, round(score, 6)) for path, score in ordered[:limit])

    def to_json(self) -> str:
        """The graph as JSON, its keys and records sorted: the same text for the same code."""
        held = {"schema": SCHEMA, "commit": self.commit} | {
            name: [asdict(one) for one in getattr(self, name)] for name in _RECORDS
        }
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
            tuple(Import(**one) for one in held["imports"]),
            tuple(Inherit(**one) for one in held["inherits"]),
            tuple(Covers(**one) for one in held["covers"]),
        )

    def _tests(self) -> set[str]:
        return {file.path for file in self.files if file.test}

    def _local(self) -> list[Import]:
        return [one for one in self.imports if one.status == "local" and one.target and one.target != one.path]

    def _into(self) -> dict[str, set[str]]:
        into: dict[str, set[str]] = {}
        for one in self._local():
            into.setdefault(one.target, set()).add(one.path)
        return into


_RECORDS = ("files", "symbols", "imports", "inherits", "covers")


def module_of(path: str) -> str:
    """A file's dotted module name by its path: `src/pkg/__init__.py` is `src.pkg`."""
    parts = path.rsplit(".", 1)[0].split("/")
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def _words(symbol: Symbol) -> set[str]:
    """The words of a definition's qualified name and of its file's name: `Source.lines` in `source.py`."""
    return set(words_of(symbol.qualname)) | set(words_of(symbol.path.rsplit("/", 1)[-1].rsplit(".", 1)[0]))


def _names(symbol: Symbol, name: str) -> bool:
    full = f"{module_of(symbol.path)}.{symbol.qualname}"
    return any(one == name or one.endswith(f".{name}") for one in (symbol.qualname, full))


def _link(links: dict[str, dict[str, float]], source: str, target: str, weight: float) -> None:
    held = links.setdefault(source, {})
    held[target] = held.get(target, 0.0) + weight
