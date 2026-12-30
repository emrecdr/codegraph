"""What a graph holds: plain, frozen records, sorted, holding no source text beyond identifiers, paths and line
numbers (1-based); and the plain lookups a tool asks of it. Ranking is each tool's own policy, on top of these."""

from __future__ import annotations

import annotationlib
import json
import re
import sys
from collections.abc import Container, Iterable, Iterator, Mapping
from dataclasses import dataclass, fields
from functools import cache, cached_property
from itertools import chain, pairwise
from pathlib import PurePosixPath
from typing import Any, Literal, get_args

from .words import words_of

#: The version of the JSON a graph is written as; one of another version is refused, never half read.
SCHEMA = 4
#: The library's own version, written beside the schema's: a fix to extraction changes the facts with no new schema,
#: so a cache of them is keyed by this too.
VERSION = "0.5.10"

Kind = Literal["function", "class", "method", "variable"]
#: Where an import resolved: a file here, outside the repository (the standard library or a package), to more than
#: one file here, which is never guessed between, or nowhere a relative import names; or `missing`, `from m import
#: name` where m is a file here that binds `name` no way, so Python runs m and raises ImportError (codegraph 0.5.0, item
#: 11, amb #1247/#1248: diff's own rule, `Graph._binds_not`).
Status = Literal["local", "external", "ambiguous", "unresolved", "missing"]
Via = Literal["imports", "name"]
#: How a definition's code uses a name: calls it, reads it, names it as a base, a decorator or in an annotation,
#: imports the module a string names (`importlib.import_module("a.b")`), or requests the pytest fixture of that name.
UseKind = Literal["call", "read", "base", "decorator", "annotation", "import", "fixture"]
#: What a call's last name was looked up on, where the call reaches a definition (`Use.on`, codegraph 0.5.0, amb #1271):
#: a class itself (`C.m`, `mod.C.m`, a class method's `cls.m`, a `type[C]` declaration's), an object (`self.m`, `obj.m`
#: of `obj: C`, `C().m`, `super().m`, a variable's value's), or empty where none was, or nothing settles which.
On = Literal["", "class", "object"]
#: What CPython's `__qualname__` puts after a function's name for what it defines inside: a class made in a function
#: is `outer.<locals>.Cls`, its method `outer.<locals>.Cls.m`, and the graph names them so (codegraph 0.5.0, item 5,
#: amb #1214/#1215; the id agreed with adk-review in #1219). No identifier holds it, so no other name is one of these.
LOCALS = "<locals>"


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
    method sets on its object (`self.x = ...`), at the assignment that first sets it.

    How it is called (codegraph 0.5.0, item 3, amb #1247/#1249/#1251/#1252; each field has a default, as adk-review
    builds records itself): `params`, a function's or a method's parameters as Python writes them, names only, a bare
    `*` and `/` kept, `self` and `cls` too, `def f(a, /, b=1, *args, c, d=2, **kw)` giving `("a", "/", "b=", "*args",
    "c", "d=", "**kw")`, and a class's where Python makes its `__init__` (a dataclass, a `typing.NamedTuple`, a pydantic
    model), that `__init__`'s without `self`; `signed`, whether `params` is what a call is checked against (sign.py
    says when); `marks`, what a builtin's or the standard library's decorator or base makes of it, read by its file's
    own bindings, and pydantic's model (`MARKS`)."""

    path: str
    qualname: str
    kind: Kind
    first: int
    head: int
    last: int
    params: tuple[str, ...] = ()
    signed: bool = False
    marks: tuple[str, ...] = ()

    @property
    def id(self) -> str:
        return f"{self.path}::{self.qualname}"


@dataclass(frozen=True, slots=True, order=True)
class Import:
    """An import, as written (`module` with its leading dots), the name it binds, at that name's own `line` (an import
    over several lines gives each name its own, never the statement's first), and where it resolved: `target` the
    file it names, `symbol` the definition's id where the name is one (through re-exports, maybe in another file),
    `packages` the `__init__.py` files Python runs on the way: to a module outside the repository too, where its
    leading parts are packages here (0.4.1: `pkg.fast._native`, compiled, runs pkg's and pkg/fast's)."""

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
        """Whether it names another file of the repository: `missing` too, as Python runs that file before it raises
        ImportError, so its importers count it, as they did when it was `local` (codegraph 0.5.0)."""
        return self.status in _NAMES_FILE and self.target != self.path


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


@dataclass(frozen=True, slots=True, order=True)
class Use:
    """A name a definition's code uses, at a line: by `path`'s definition `user` (its qualified name; empty for the
    module's own code, which `user_id` names by the path), `name` as written, and what it reaches, resolved as the
    file's imports and Python's scopes bind it, never by a name matched across files. `status` is an import's:
    `local` reaches `symbol`, the deepest definition the name reaches, or `target`, a file it reaches as a module or
    no definition of which it reaches; `ambiguous` lists `candidates`, the files its import may be; `external` and
    `unresolved` reach nothing here. `dispatch` where the name is a member looked up on an object a subclass may make
    (`self.m`, a declared type's), so each of `Graph.overrides(symbol)` may run instead. A call or a decorator whose
    name goes on past the definition it reaches, `f.cache_clear()`, `self.writer.run()`, is two records: a `read` of
    that definition, and itself, reaching what no graph resolves, `external` past a class with a base outside (an
    outside report on 0.4.1: read as a call of the definition, `f.cache_clear()` was a caller of `f`). `missing`, a
    name bound by an import whose status is `missing`, reaching that import's `target`.

    A call's `arguments` (codegraph 0.5.0, item 3, amb #1247): each as written, in order, `""` for a positional one,
    its name for a keyword, `*` for `*x` and `**` for `**x`, so `f(1, x, key=2, **opts)` gives `("", "", "key",
    "**")`; none on any other kind. `last`, the use's last line, a call's to the end of its arguments (item 13), 0
    where not given, as in a record a caller builds; every record `link` makes gives it. `on` (amb #1271), on a call
    reaching a definition alone: what its last name was looked up on (`On`), `class` (`C.m(obj, x)`, the method
    unbound) or `object` (`obj.m(x)`, bound), as Python passes a method its object only where it is looked up on one;
    empty where the name was looked up on no class or object (a function, a module's member) or nothing settles which
    (a parameter's member whose method's decorator is not read)."""

    path: str
    user: str
    line: int
    name: str
    kind: UseKind
    status: Status
    target: str = ""
    symbol: str = ""
    candidates: tuple[str, ...] = ()
    dispatch: bool = False
    arguments: tuple[str, ...] = ()
    last: int = 0
    on: On = ""

    @property
    def user_id(self) -> str:
        """The using definition's id, or the module's path for its own code."""
        return f"{self.path}::{self.user}" if self.user else self.path


@dataclass(frozen=True, slots=True, order=True)
class OffPath:
    """An import outside the repository, at `path`'s `line`, that a file here would answer, were its folder on the
    path: `module` as written, `files` each one that would, sorted. A lead `Graph.off_path` gives, never a record of a
    graph."""

    path: str
    line: int
    module: str
    files: tuple[str, ...]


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
    uses: tuple[Use, ...] = ()

    def unparsed(self) -> tuple[File, ...]:
        """The files not read, each with why: what every answer below is "at least" of."""
        return tuple(file for file in self.files if not file.parsed)

    def definition(self, name: str) -> tuple[Symbol, ...]:
        """Every definition `name` could be, by its qualified name (`Engine.run`), its last parts, or its module's
        dotted name before it (`app.core.Engine`): an ambiguous name gives each, never a pick."""
        held = self._by_last.get(name.rpartition(".")[2], ())
        return tuple(symbol for symbol in held if _names(self._modules[symbol.path], symbol, name))

    def importers(
        self, path: str, *, transitive: bool = False, tests: bool = False, candidates: bool = False
    ) -> tuple[str, ...]:
        """The files that import `path`, or run it as a package on the way to what they import; tests left apart
        unless `tests`; with `transitive`, those that import them too, and on. With `candidates`, an ambiguous import
        counts too where `path` is one of its candidates, a "may" answer (0.4.1, adk-review's proposal P2: ruview's 36
        ambiguous imports gave 22 importer edges more, 21 of them some run's against CPython). Left out by default:
        binding semantics count an import for the one file it names, as adk-review asked and adk-spec reads."""
        into = self._into_may if candidates else self._into
        leave = set() if tests else self._tests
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

    def tests_for(self, path: str, *, transitive: bool = False, candidates: bool = False) -> tuple[str, ...]:
        """The test files that import `path`, name it (`test_x.py` for `x.py`), or take a definition it holds through
        a re-export, as `users` reads them (the Graphify reading: adk-spec took them from `users` by hand, and 13 were
        missed across adk-spec, adk-review and codegraph); with `transitive`, those that reach it through other files
        too, never through a test file: measured on adk-spec, every test imports `conftest.py`, which imports the
        command line, and through it every test reached every file. With `candidates`, an ambiguous import counts for
        each of its candidates, as `importers` reads it (ruview: 14 tests more, each some run's against CPython)."""
        into = self._into_may if candidates else self._into
        reached = set(self._covered.get(path, ()))
        for one in {path, *(self.importers(path, transitive=True, candidates=candidates) if transitive else ())}:
            reached |= (into.get(one, set()) | self._takes.get(one, set())) & self._tests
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
        private = _private(name)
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

    def _late(self, cls: str) -> bool:
        """Whether the class `cls` may answer on its object a member no class here defines, as the code runs: by a
        `__getattr__` or `__getattribute__` here, its own or a base's. One rule for the uses' link and for `diff`."""
        return any(self.lookup(cls, name) for name in ("__getattr__", "__getattribute__"))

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
        adk-spec), and `pkg/__main__.py` too, never `main` (`_named_parts`). A plain lookup: weighing, and leaving tests
        out, are the caller's."""
        wanted = set(words_of(text))
        found = [(symbol, len(wanted & words)) for symbol, words in self._words if wanted & words]
        return tuple(sorted(found, key=lambda one: (-one[1], one[0].id)))

    def callers(self, symbol: str, *, tests: bool = False) -> tuple[Use, ...]:
        """The call sites that may run `symbol`, a function's, a method's or a class's id: each call or decorator
        reaching it, and each request of it as a pytest fixture, which pytest runs for the test or fixture asking;
        each of a class whose `__init__` or `__new__` it is, as `lookup` gives them; and each that dispatches
        (`self.m`, a declared type's object) to a member it overrides, which may run instead, `symbol` in a test file
        only from a file a way leads its object to (`_Ways`, 0.5.0). Tests left apart unless `tests`. A call whose name
        goes on past `symbol`, `f.cache_clear()`, is none: it reads `symbol` (`used_by`), and
        calls what no graph resolves. "At least": a call resolved nowhere may be one too (`callees` lists those). Of a
        method marked `property` or `cached_property`, each `read` reaching it too, as reading it runs its getter
        (CPython 3.14; codegraph 0.5.0, part B2, amb #1247, #1249), the record still a `read`. Limits, named: a
        setter's write is no use, and a read through the class itself (`C.size`, `patch.object(C, "size")`), which
        gives the property and runs nothing, is listed too, as no record tells it (6 of the standard library's 1,353
        such reads, all in its tests; none in codegraph, adk-spec, adk-review or site-packages)."""
        # Under a definition's id, `_uses_into` holds the uses that reach it as one: by their symbol, as what it may
        # run, or among their candidates (an object of one of several classes, codegraph 0.5.0); under a file's path,
        # those that reach the file, none a call of a definition.
        if symbol not in self._kinds:
            return ()
        calls = (one for one in self._uses_into.get(symbol, ()) if _run_kind(one, symbol, self._getters) in _CALLS)
        return tuple(sorted(one for one in calls if tests or one.path not in self._tests))

    def possible_callers(self, symbol: str, *, tests: bool = False) -> tuple[Use, ...]:
        """The calls resolved nowhere that may run `symbol`, a definition's id: each call, decorator or fixture request
        `unresolved` whose name as written ends in a name a call of it is written with (`_written_as`: its own, or for
        a class's `__init__` or `__new__` the class's), in a file that may hold one (`_near`): its own, each that
        reaches it by imports, and each holding one of its `callers`. Leads, never callers: nothing tells what object
        such a call is on (an untyped parameter's method, an object a function returns), so none is in `callers`,
        `used_by` or `uses_of`. Tests left apart unless `tests`. In `Use`'s order. codegraph_rag's rule, moved here for
        adk-review's review of a change (amb #1180, the owner's approval of 2026-12-09); `diff` lists a removed
        definition's as possibly broken. The same id need not be a definition here: a graph of the code after a change
        gives those of one the change removed."""
        names = _written_as(self._kinds, symbol)
        near = self._near(symbol)
        found = {
            one
            for name in names
            for one in self._unresolved_calls.get(name, ())
            if one.path in near and (tests or one.path not in self._tests)
        }
        return tuple(sorted(found))

    def protocol_callers(self, symbol: str, *, tests: bool = False) -> tuple[Use, ...]:
        """The calls that may run the method `symbol` through a protocol its class meets: each reaching `P.m`, `P` a
        class marked `protocol` (`typing.Protocol`) that defines `m`, `symbol`'s name, where `symbol`'s class defines,
        by `lookup`, every member `P` declares, as `typing` reads them: each name its body or its protocol bases'
        defines or annotates, but `typing`'s own (`_PROTOCOL_SPECIAL`), never an attribute a method of it sets. A call
        through `P` runs the method of whatever object it is given (CPython 3.14: `measure(Box())` runs `Box.size`),
        so it may run `symbol`; nothing says the object is of that class, so these are leads, never callers, and none
        is listed that `callers` holds (a class naming `P` as its base is reached by dispatch). A class itself marked
        `protocol` runs none. Tests left apart unless `tests`. In `Use`'s order. amb #1247, #1249 (codegraph 0.5.0,
        part B2). "At least": a member a base outside defines, which `lookup` does not read, meets nothing here."""
        cls, name = _owner(symbol), symbol.rpartition(".")[2]
        if self._kinds.get(cls) != "class" or cls in self._protocols:
            return ()
        found = {
            one
            for protocol in self._declaring.get(name, ())
            if all(self.lookup(cls, member) for member in self._protocols[protocol])
            for one in self.callers(f"{protocol}.{name}", tests=tests)
        }
        return tuple(sorted(found - set(self.callers(symbol, tests=True))))

    def off_path(self) -> tuple[OffPath, ...]:
        """Each import outside the repository that a file here would answer, were that file's folder on the path: one
        whose path ends in the module's parts, `<folder>/a/b.py` or `<folder>/a/b/__init__.py` for `a.b`, the folder
        any, the repository's top among them. With no configuration, `src/pkg/mod.py` is on no test's path, so `from
        pkg.mod import total` is `external`, and stays so: nothing tells whether a run puts `src` on its path, and
        this says only that a file here would answer (adk-review, amb #1237 item 8, #1247, yes in #1249; the owner's
        approval of 2026-12-15). Leads, as `possible_callers` are, never kept in the graph. Never a relative import,
        which is never outside (its module as written, `._x`, names no folder either); never a module whose top name is
        the standard library's, which link reads as the library's but where a file at the top stands in, as delta's
        `_standard` does: a copy elsewhere answers only from a folder put before the library (`PYTHONPATH`, a script's
        own), never one an install puts after it (CPython 3.14), and `import json` means the library's, so
        `tools/json.py` is noise; nor one through a package here on its path (`packages`, a compiled `pkg._native`),
        which a copy elsewhere answers only as a regular package put before it on the path (CPython 3.14: a namespace
        copy never, and a run's order is not followed); never a file not parsed, nor one CPython passes over at its
        folder (`_answering`: `a/b.py` beside `a/b/__init__.py`, or beside `a.py`, which makes `a` no package). Each
        import once, by its path, line and module as written (`from m import a, b` on one line is one), sorted."""
        found = {
            OffPath(one.path, one.line, one.module, files)
            for one in self.imports
            if one.status == "external"
            and not one.packages
            and one.module.partition(".")[0] not in _STDLIB
            and (files := self._answering.get(tuple(one.module.split("."))))
        }
        return tuple(sorted(found))

    def callees(self, user: str) -> tuple[Use, ...]:
        """Every call site in the code of `user`, a definition's id or a file's path for its module's own code (a
        decorator applied there and a pytest fixture requested there among them): resolved or not, an unresolved one by
        its name as written, so that the answer is "at least". One that dispatches may also run each of `overrides` of
        what it reaches. A `read` of a method marked `property` or `cached_property` is one too: it runs the getter."""
        held = self._by_user.get(user, ())
        return tuple(one for one in held if _run_kind(one, one.symbol, self._getters) in _CALLS)

    def overrides(self, symbol: str) -> tuple[str, ...]:
        """The definitions of a member, by a method's id, in the classes below its own that define it again: what a
        call dispatching to it may run instead. A private `__x` is the class's own alone, as Python mangles it. Found
        once a method (`_overridden`)."""
        if (held := self._overridden.get(symbol)) is None:
            held = self._overridden[symbol] = self._overrides(symbol)
        return held

    @cached_property
    def _overridden(self) -> dict[str, tuple[str, ...]]:
        """Each method asked of `overrides`, and its overrides, kept as found: `_uses_into` asks for every dispatching
        use, and the walk down from a method's class went again for each (codegraph 0.5.0, item 2, amb #1214/#1215:
        the standard library's first `callers` took 92 s, 159,354 walks of 321 million steps, `self.assertEqual` below
        `unittest.TestCase`'s thousands of subclasses; 0.45 s once a method, 15,220 methods kept, and `callers`,
        `uses_of` and `used_by` the same for each of its 89,136 definitions and files). Filled as asked, a method's
        overrides fixed by the graph, so two threads that find one find the same."""
        return {}

    def _overrides(self, symbol: str) -> tuple[str, ...]:
        """`overrides`' walk: down from the method's class, each class below it once (`_subclasses`)."""
        path, _, qualname = symbol.rpartition("::")
        owner, _, name = qualname.rpartition(".")
        if not owner or _private(name):
            return ()
        below = self._subclasses(f"{path}::{owner}")
        return tuple(sorted(member for one in below if (member := f"{one}.{name}") in self._kinds))

    def _subclasses(self, cls: str) -> tuple[str, ...]:
        """Every class below `cls` here, by the bases each resolves to, once each, in the order a walk down finds them
        (each class's own below it in `Inherit` order, depth first). Found once a class (`_subclassed`): `overrides`,
        delta's fits of a call and link's attribute types each walked down the same classes their own way (the
        simplify pass over 0.5.0)."""
        if (held := self._subclassed.get(cls)) is None:
            found: dict[str, None] = {}
            todo = [cls]
            while todo:
                for below in self._below.get(todo.pop(), ()):
                    if below not in found:
                        found[below] = None
                        todo.append(below)
            held = self._subclassed[cls] = tuple(found)
        return held

    def _superclasses(self, cls: str) -> tuple[str, ...]:
        """`cls` and every definition up its bases here, by the targets they resolve to, once each, in the order a walk
        up finds them (depth first, each class's bases in `Inherit` order, the last taken first); a target that is no
        class (a variable a base names) has no bases, and ends its way. Found once a class (`_superclassed`): link's
        attribute types read it whole, delta's fits each its classes alone (the simplify pass over 0.5.0)."""
        if (held := self._superclassed.get(cls)) is None:
            found: dict[str, None] = {}
            todo = [cls]
            while todo:
                if (one := todo.pop()) not in found:
                    found[one] = None
                    todo += [target for target, _written in self._bases.get(one, ()) if target]
            held = self._superclassed[cls] = tuple(found)
        return held

    @cached_property
    def _superclassed(self) -> dict[str, tuple[str, ...]]:
        """Each class asked of `_superclasses`, and what it finds, kept as `_subclassed` is."""
        return {}

    @cached_property
    def _subclassed(self) -> dict[str, tuple[str, ...]]:
        """Each class asked of `_subclasses`, and the classes below it, kept as found, fixed by the graph, so two
        threads that find one find the same."""
        return {}

    def used_by(self, target: str, *, tests: bool = False, transitive: bool = False) -> tuple[str, ...]:
        """The definitions whose code uses `target` in any way, by their ids, a module's own code by its path: a
        definition by its id, as `callers` reaches one, or a file by its path, reached as a module (`import_module`,
        a module passed as a value, a withheld file's member) or as one of an ambiguous use's candidates. With
        `transitive`, those that use them too, and on: what a change of `target` may affect. Tests left apart unless
        `tests`, and never walked through, as `importers` leaves them; with `tests`, every test file's code is walked,
        a fixture in conftest.py among it, to the tests that request it (a pytest fixture is a helper, as
        codegraph_rag's `_reached` reads conftest.py for imports)."""
        found: set[str] = set()
        todo = [target]
        while todo:
            for one in self._uses_into.get(todo.pop(), ()):
                if (user := one.user_id) not in found and (tests or one.path not in self._tests):
                    found.add(user)
                    if transitive:
                        todo.append(user)
        found.discard(target)
        return tuple(sorted(found))

    def uses_of(self, target: str, *, tests: bool = False) -> tuple[Use, ...]:
        """The uses whose code may run or use `target`, as `used_by` reads them, each record: so each says how it
        reaches it, directly, a call of a class whose `__init__` it is, a dispatch to what it overrides, or a pytest
        fixture's request. Tests left apart unless `tests`. In `Use`'s order."""
        return tuple(one for one in self._uses_into.get(target, ()) if tests or one.path not in self._tests)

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
        if stray := next((one for one in _named(graph, known) if one and one not in known), None):
            raise ValueError(f"the graph names {stray!r}, none of its files at a path git lists")
        _as_written(graph)
        return graph

    @cached_property
    def _by_user(self) -> dict[str, list[Use]]:
        """Each definition's id, or a file's path for its module's own code, and its uses, in order."""
        held: dict[str, list[Use]] = {}
        for one in self.uses:
            held.setdefault(one.user_id, []).append(one)
        return held

    @cached_property
    def _uses_into(self) -> dict[str, list[Use]]:
        """Each definition or file, and the uses that may run or use it, as `used_by` and `uses_of` read them, and
        `callers` those of them that call a definition, each list in `Use`'s order, as the graph's are."""
        into: dict[str, list[Use]] = {}
        for one in self.uses:
            reached = self._runs(one) if one.symbol or one.candidates else {one.target} - {""}
            for held in reached:
                into.setdefault(held, []).append(one)
        return into

    def _runs(self, one: Use) -> set[str]:
        """What a use reaching a definition, or its candidates, may run or read: each, each override where it
        dispatches, and a class's `__init__` and `__new__` where it calls the class. An override in a test file only
        where the use's file and it may meet (`_Ways`): a test's fake is no dispatch target of a call no way leads it
        to. An ambiguous import's candidates are files: none is a class, nor dispatches (`_uses_hold`)."""
        found = {one.symbol} if one.symbol else set(one.candidates)
        if one.kind == "call":
            found |= {
                made
                for held in tuple(found)
                if self._kinds.get(held) == "class"
                for name in _MAKERS
                for made in self.lookup(held, name)
            }
        if one.dispatch:
            found |= {
                other for held in tuple(found) for other in self.overrides(held) if self._may_run(one.path, other)
            }
        return found

    def _may_run(self, path: str, override: str) -> bool:
        """Whether an override may run for a dispatching use in `path`: one in a source file always, as before; one in
        a test file, as the caller's `tests` rule tells it, where the two files may meet (`_Ways.meet`)."""
        home = _file_of(override)
        return home not in self._tests or self._ways.meet(path, home)

    @cached_property
    def _ways(self) -> _Ways:
        """The files' ways, for `_may_run`: each import's, as `_reaching` reads them, and each use's (`_Ways.add`)."""
        return _Ways.of(self, self.uses)

    def _near(self, symbol: str) -> set[str]:
        """The files whose code may hold a call of `symbol` no graph resolves, as codegraph_rag scopes them (its
        `callers` and `_reached`): the definition's own; each file that reaches it by imports (one naming it, taking a
        definition in it through a re-export, one of an ambiguous import's candidates, or running it as a package on
        the way), and on through each such file, tests too; and each holding one of its callers. An import of its own
        file that takes another definition alone, neither it, one holding it nor one inside it, reaches it not:
        `from repo import Config` brings no `Repo` (review rounds 2 and 3 of 0.3.1, codegraph_rag's narrowed impact);
        such a file may still be reached through another."""
        home = _file_of(symbol)
        found = {home}
        todo = [home]
        while todo:
            here = todo.pop()
            for importer, taken in self._reaching.get(here, ()):
                if importer not in found and (here != home or not taken or _takes(taken, symbol)):
                    found.add(importer)
                    todo.append(importer)
        return found | {one.path for one in self.callers(symbol, tests=True)}

    @cached_property
    def _reaching(self) -> dict[str, list[tuple[str, str]]]:
        """Each file, and each import that reaches it from another, as its importer and the definition the import takes
        (`""` for a module whole): the file it names, the file of the definition it takes, each candidate, and each
        package it runs on the way, as codegraph_rag's import graph reads them (`workspace._imports`)."""
        reaching: dict[str, list[tuple[str, str]]] = {}
        for one in self.imports:
            if one.status in _MAY_NAME_FILE or one.packages:
                named = {one.target, _file_of(one.symbol), *one.candidates, *one.packages} - {"", one.path}
                for file in named:
                    reaching.setdefault(file, []).append((one.path, one.symbol))
        return reaching

    @cached_property
    def _unresolved_calls(self) -> dict[str, list[Use]]:
        """The calls, decorators and fixture requests resolved nowhere, by the last part of their name as written
        (`_called_name`), for `possible_callers`."""
        held: dict[str, list[Use]] = {}
        for one in self.uses:
            if one.status == "unresolved" and one.kind in _CALLS:
                held.setdefault(_called_name(one.name), []).append(one)
        return held

    @cached_property
    def _answering(self) -> dict[tuple[str, ...], tuple[str, ...]]:
        """Each module's parts, and the files parsed here that would answer it, were the folder before those parts on
        the path, for `off_path`: each `.py` file under each tail of its module's parts, `src/pkg/mod.py` under
        `(pkg, mod)` and `(mod)` (and `(src, pkg, mod)`), a package by its `__init__.py` under its folder's. Built once,
        a few keys a file, so a question is one lookup an import. A stub, `.pyi`, answers no run, and is none. Each name
        as CPython 3.14's path finder takes it at one folder, a package's `__init__.py`, else a module, else a folder of
        neither: a module beside a package of its name is none (`a/b.py` beside `a/b/__init__.py`), and none under a
        folder a module of its name stands in for, from a folder above it (`a/b.py` beside `a.py`, with no
        `a/__init__.py`, is no `a.b`, as `a` is no package, but is `b` from `a/`); a file listed and not parsed stands
        in all the same, as a run still finds it (`_answers_from`)."""
        listed = {one.path for one in self.files}
        held: dict[tuple[str, ...], list[str]] = {}
        for one in self.files:
            if one.parsed and one.path.endswith(".py"):
                parts = module_parts(one.path)
                for start in range(_answers_from(one.path, parts, listed), len(parts)):
                    held.setdefault(parts[start:], []).append(one.path)
        return {parts: tuple(sorted(paths)) for parts, paths in held.items()}

    @cached_property
    def _getters(self) -> frozenset[str]:
        """The methods marked `property` or `cached_property`, whose read runs them: `callers`' getters, the walk's."""
        return frozenset(one.id for one in self.symbols if _GETTERS.intersection(one.marks))

    @cached_property
    def _protocols(self) -> dict[str, frozenset[str]]:
        """Each class marked `protocol`, and the members it declares, as `typing` reads them: each name its body or a
        protocol base's defines or annotates, a method's attribute none, `typing`'s own names left out."""
        marked = [one.id for one in self.symbols if one.kind == "class" and "protocol" in one.marks]
        own = {
            one: {
                member.qualname.rpartition(".")[2]
                for member in self._class_members.get(one, ())
                if self._in_body(member)
            }
            for one in marked
        }
        found: dict[str, frozenset[str]] = {}
        for protocol in marked:
            names: set[str] = set()
            seen: set[str] = set()
            todo = [protocol]
            while todo:
                if (here := todo.pop()) not in seen and here in own:
                    seen.add(here)
                    names |= own[here]
                    todo += [target for target, _written in self._bases.get(here, ()) if target]
            found[protocol] = frozenset(name for name in names if not _protocol_special(name))
        return found

    @cached_property
    def _declaring(self) -> dict[str, list[str]]:
        """Each name, and the classes marked `protocol` that define it themselves, for `protocol_callers`."""
        held: dict[str, list[str]] = {}
        for protocol in self._protocols:
            for one in self._class_members.get(protocol, ()):
                if one.kind != "variable":
                    held.setdefault(one.qualname.rpartition(".")[2], []).append(protocol)
        return held

    def _in_body(self, symbol: Symbol) -> bool:
        """Whether a definition is its class's own, in the class's body: a method, a nested class, or a variable no
        method of the class holds, never an attribute a method sets on its object (`self.x = ...`)."""
        if symbol.kind != "variable":
            return True
        owner = symbol.qualname.rpartition(".")[0]
        return not any(
            one.kind in ("method", "function")
            and one.qualname.startswith(f"{owner}.")
            and one.first <= symbol.first
            and symbol.last <= one.last
            for one in self._by_path.get(symbol.path, ())
        )

    @cached_property
    def _below(self) -> dict[str, list[str]]:
        """Each class, and the classes that name it as a base."""
        below: dict[str, list[str]] = {}
        for one in self.inherits:
            if one.target:
                below.setdefault(one.target, []).append(one.symbol)
        return below

    @cached_property
    def _tests(self) -> set[str]:
        return {file.path for file in self.files if file.test}

    @cached_property
    def _into(self) -> dict[str, set[str]]:
        """Each file, and the files that import it or run it as a package on the way, to a module here or, its leading
        parts here, outside (0.4.1: a compiled or unlisted submodule's packages)."""
        into: dict[str, set[str]] = {}
        for one in self.imports:
            if one.local or one.status == "external":  # an import of its own file counts no package, as before
                for target in (one.target, *one.packages) if one.local else one.packages:
                    into.setdefault(target, set()).add(one.path)
        return into

    @cached_property
    def _into_may(self) -> dict[str, set[str]]:
        """`_into`, and each ambiguous import's candidates: built apart, at the first question that asks, so a caller
        of binding semantics alone holds no more."""
        into = {target: set(held) for target, held in self._into.items()}
        for one in self.imports:
            for target in one.candidates if one.status == "ambiguous" else ():
                if target != one.path:
                    into.setdefault(target, set()).add(one.path)
        return into

    @cached_property
    def _kinds(self) -> dict[str, str]:
        """Each definition's id, and its kind."""
        return {one.id: one.kind for one in self.symbols}

    @cached_property
    def _class_members(self) -> dict[str, list[Symbol]]:
        """Each class, by its id, and the definitions it holds itself, in order: a method, a variable of its body or one
        a method sets on its object, a nested class. The protocols' members and delta's renamed classes and abstract
        members read it."""
        held: dict[str, list[Symbol]] = {}
        for one in self.symbols:
            if self._kinds.get(owner := _owner(one.id)) == "class":
                held.setdefault(owner, []).append(one)
        return held

    @cached_property
    def _by_id(self) -> dict[str, Symbol]:
        """Each definition by its id: delta's fits, reach's fields and codegraph_rag's documents read one."""
        return {one.id: one for one in self.symbols}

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
        prefixes = map(_spelled, self._binders.get((path, head), ()))
        spelled = {f"{prefix}.{rest}" if rest else prefix for prefix in prefixes}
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

    def _binds_not(self, module: str, name: str) -> bool:
        """Whether the file `module` binds `name` no way: read, with no definition, import or star import of it that
        runs at its top (`_bound_at_top`), and, for a package's `__init__.py`, no folder of the name beside it, a
        namespace package that may answer. diff's rule for a name a change removes (`delta._After`), and link's for an
        import `missing` (codegraph 0.5.0, item 11, amb #1247/#1248), which it asks before any import is so, as it reads
        no import's status. The graph reaches such a module where it binds the name two ways, not at all, or was not
        read (`link._Uses`): only "not at all" is a break. Never a name Python gives every module, `__doc__` (review
        round 2 of 0.5.10, CPython 3.14: `from pkg import __doc__` ran, and was read as broken once pkg/__init__.py
        took it from core.py no more, or lib.py wrote its own no more)."""
        if _every_module(module, name) or module not in self._parsed or f"{module}::{name}" in self._kinds:
            return False
        if (module, name) in self._bound_at_top or (module, "*") in self._bound_at_top:
            return False
        held = PurePosixPath(module)
        return held.name != "__init__.py" or str(held.parent / name) not in self._folders

    @cached_property
    def _bound_at_top(self) -> dict[tuple[str, str], list[Import]]:
        """Each import that runs as its module is imported, by the file and the name it binds, `*` a star import's:
        never one under `TYPE_CHECKING`, nor a function's (review round 3 of 0.4.1, CPython 3.14: ImportError), as
        delta's `_open` reads stars."""
        held: dict[tuple[str, str], list[Import]] = {}
        for one in self.imports:
            if not (one.lazy or one.type_checking):
                held.setdefault((one.path, one.bound), []).append(one)
        return held

    @cached_property
    def _parsed(self) -> frozenset[str]:
        return frozenset(one.path for one in self.files if one.parsed)

    @cached_property
    def _folders(self) -> frozenset[str]:
        """Each folder that holds a file listed, at any depth, `.` for the top."""
        return frozenset(str(folder) for one in self.files for folder in PurePosixPath(one.path).parents)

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
    def _by_path(self) -> dict[str, list[Symbol]]:
        """Each file's definitions, in order: what `reach.impact` maps a changed line to, and finds the definitions
        inside a changed one by (codegraph 0.5.0, item 2, amb #1214/#1215)."""
        held: dict[str, list[Symbol]] = {}
        for one in self.symbols:
            held.setdefault(one.path, []).append(one)
        return held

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
        """Each definition's words: its qualified name's, CPython's `<locals>` none of them (a local class's), and its
        module's own name's (`_named_parts`), read once a file (the simplify pass of 0.5.3, measured on the standard
        library: once a definition took about twice as long)."""
        modules: dict[str, frozenset[str]] = {}
        found = []
        for symbol in self.symbols:
            if (module := modules.get(symbol.path)) is None:
                module = modules[symbol.path] = frozenset(words_of(" ".join(_named_parts(symbol.path)[-1:])))
            found.append((symbol, set(words_of(symbol.qualname.replace(LOCALS, ""))) | module))
        return found


class _Ways:
    """Where a test file's object may come, for its override to run at a dispatching call (codegraph 0.5.0,
    adk-review's code map, amb #1214/#1215: its one wrong caller of 40 sampled, task-service 57d8b00950's
    tests/contract/test_task_repository_interface.py:50 `repo.add(...)`, ran another test file's `FakeRepo.add`, as a
    dispatching call ran every override in the repository). A test's class is made only by code that reaches its file,
    and handed only to code that such code reaches, so an override in a test file may run for a call where one file
    reaches both the call's file and the override's, each file reaching itself (`meet`): the call's own (the fake made
    or taken there, by a helper or a fixture), the fake's (a test's subclass whose base's code calls the method), or
    another (a test handing a helper's fake to the code that calls it). A file reaches each file its imports name,
    take a definition from, may be or run as a package on the way (`Graph._reaching`, codegraph_rag's
    `workspace._imports`), a module a string imports, and the file of each fixture its requests reach, on through each.
    Never guessed: a file not parsed, or a fixture request no fixture here answers (a plugin's, or one `pytest_plugins`
    names, neither followed), may lead anywhere, so where either side reaches one the override stays. Measured on the
    standard library: of 88,794 dispatches to a test file's override, 68,382 are dropped, 68,377 of a test's call
    (`self.assertEqual` in IDLE's tests to `test_patma`'s `PerfPatma.assertEqual`) and 5 of library code's, each to a
    class below the method's that the caller's object is not (`mailbox`'s `self.get()` to `test_xmlrpc`'s
    `FailingMessageClass.get`); 2,635 of library code's 2,640 stay, a test's subclass its base's code runs
    (`_markupbase`'s `self.unknown_decl()`, `test_htmlparser`'s `EventCollector`). Limits, named:
    `request.getfixturevalue` of a name no literal gives and an import a configuration not given puts on the path are
    not read, and an unparsed file no file reaches is no way: Python runs none that does not parse. One rule for
    codegraph and codegraph_rag, which reads it across repositories."""

    def __init__(self, importers: Mapping[str, Iterable[str]]) -> None:
        #: Each file, and the files that reach it in one step.
        self._back: dict[str, set[str]] = {file: set(held) for file, held in importers.items()}
        self._lost: set[str] = set()
        self._up: dict[str, frozenset[str]] = {}
        self._blind: frozenset[str] | None = None

    @classmethod
    def of(cls, graph: Graph, uses: Iterable[Use]) -> _Ways:
        """A graph's ways: each import's, as `_reaching` reads them, and each of `uses`' (`add`); a file not parsed's
        unknown. `link` reads them before the graph holds its uses, from those it made (`link._settled`)."""
        ways = cls({file: [importer for importer, _taken in held] for file, held in graph._reaching.items()})
        ways.unknown(one.path for one in graph.files if not one.parsed)
        for one in uses:
            if one.kind in _WAYS:  # any other adds nothing: asked first, as most uses are calls
                ways.add(one)
        return ways

    def unknown(self, files: Iterable[str]) -> None:
        """Files whose ways are unknown: not parsed, so what they import is not read."""
        self._lost.update(files)

    def add(self, one: Use, prefix: str = "") -> None:
        """A use's way, beside its file's imports, its paths under `prefix`: the file of the fixture a request
        reaches, and a module a string imports; a fixture request no fixture here answers makes its file's ways
        unknown. A use of any other kind (`_WAYS`) adds nothing."""
        if one.kind == "fixture" and not one.symbol:
            self._lost.add(f"{prefix}{one.path}")
        elif one.kind == "fixture" or (one.kind == "import" and one.status in ("local", "ambiguous")):
            for file in {one.target, _file_of(one.symbol), *one.candidates} - {"", one.path}:
                self._back.setdefault(f"{prefix}{file}", set()).add(f"{prefix}{one.path}")

    def meet(self, call: str, home: str) -> bool:
        """Whether one file reaches both `call` and `home`, or either is reached from one whose ways are unknown."""
        if call == home:
            return True
        if self._blind is None:
            self._blind = self._upward(self._lost)
        mine, theirs = self._from(call), self._from(home)
        return not (mine.isdisjoint(theirs) and mine.isdisjoint(self._blind) and theirs.isdisjoint(self._blind))

    def _from(self, path: str) -> frozenset[str]:
        """The files that reach `path`, itself among them; kept by file."""
        if (held := self._up.get(path)) is None:
            held = self._up[path] = self._upward({path})
        return held

    def _upward(self, starts: Iterable[str]) -> frozenset[str]:
        found = set(starts)
        todo = list(found)
        while todo:
            for importer in self._back.get(todo.pop(), ()):
                if importer not in found:
                    found.add(importer)
                    todo.append(importer)
        return frozenset(found)


_GENERATOR = f"codegraph {VERSION}"
_RECORDS: dict[str, Any] = {
    "files": File,
    "symbols": Symbol,
    "imports": Import,
    "inherits": Inherit,
    "covers": Covers,
    "uses": Use,
}
#: The kinds of use that run what they reach: a call, a decorator, which Python calls with what it decorates, and a
#: pytest fixture a test or a fixture requests, which pytest runs for it.
_CALLS = frozenset({"call", "decorator", "fixture"})
#: The methods a call of a class runs, which `callers` reads, and whose calls are written with the class's name.
_MAKERS = ("__init__", "__new__")
#: The marks whose method a read of runs, as a call: a property's getter, a cached_property's on its first read
#: (CPython 3.14), `callers`' and the walk's (`Graph._getters`).
_GETTERS = frozenset({"property", "cached_property"})
#: The names `typing` 3.14 reads as no protocol member (`typing.EXCLUDED_ATTRIBUTES`), with those starting `_abc_`.
_PROTOCOL_SPECIAL = frozenset(
    {
        "__abstractmethods__",
        "__annotate__",
        "__annotate_func__",
        "__annotations__",
        "__annotations_cache__",
        "__class_getitem__",
        "__dict__",
        "__doc__",
        "__firstlineno__",
        "__init__",
        "__match_args__",
        "__module__",
        "__new__",
        "__non_callable_proto_members__",
        "__orig_bases__",
        "__orig_class__",
        "__parameters__",
        "__protocol_attrs__",
        "__slots__",
        "__static_attributes__",
        "__subclasshook__",
        "__type_params__",
        "__weakref__",
        "_MutableMapping__marker",
        "_is_protocol",
        "_is_runtime_protocol",
    }
)
#: The fields of each record that name one of the graph's files: a path, or a definition's id, `path::qualname`.
_NAMING = {
    "symbols": ("path",),
    "imports": ("path", "target", "symbol", "packages", "candidates"),
    "inherits": ("symbol", "target"),
    "covers": ("test", "target"),
    "uses": ("path", "target", "symbol", "candidates"),
}
#: Those of them that hold a definition's id, whose path is all before its last `::`: a qualified name holds none, and
#: a path may, as git lists `d/a::b.py` on POSIX (the Graphify audit: such a graph was refused as none of its own).
_IDS = {("imports", "symbol"), ("inherits", "symbol"), ("inherits", "target"), ("uses", "symbol")}
_PLAIN = {"str": str, "int": int, "bool": bool}
_CHOICES = {
    name: frozenset(get_args(held))
    for name, held in (("Kind", Kind), ("Status", Status), ("Via", Via), ("UseKind", UseKind), ("On", On))
}
#: The kinds of use that are a way a test file's object may come by (`_Ways.add`): a fixture's request, and a module a
#: string imports.
_WAYS = frozenset({"fixture", "import"})
#: The statuses of a record that names a file here it reaches: `local`, and `missing`, whose file Python runs first.
_NAMES_FILE = frozenset({"local", "missing"})
#: Those, and `ambiguous`, each of whose candidates is a file here it may reach: the import graph's (`_reaching`,
#: codegraph_rag's `workspace._imports` and its uses' ends).
_MAY_NAME_FILE = _NAMES_FILE | {"ambiguous"}
#: Each mark a definition may hold (`Symbol.marks`), as sign.py reads them: a builtin's or the standard library's
#: decorator, `property`, `cached_property`, `staticmethod`, `classmethod`, `abstract` (`abc.abstractmethod`),
#: `overload`, `dataclass`; a base, `namedtuple` (`typing.NamedTuple`), `protocol` (`typing.Protocol`); and `pydantic`,
#: a model of pydantic's `BaseModel` (amb #1247).
MARKS = frozenset(
    {"property", "cached_property", "staticmethod", "classmethod", "abstract", "overload", "dataclass"}
    | {"namedtuple", "pydantic", "protocol"}
)
#: The marks of a class whose `__init__` Python makes from its fields, so that a call creating it passes each field
#: (sign.py: `dataclasses.dataclass`, a `typing.NamedTuple` base, a pydantic model); delta's fits and reach's fields.
_MAKER_MARKS = frozenset({"dataclass", "namedtuple", "pydantic"})
#: A parameter as `Symbol.params` writes it: a marker, `/` or a bare `*`, or a name, `*` or `**` before it, `=` after
#: one with a default.
_PARAM = re.compile(r"/|\*|\*\*?[^\W\d]\w*|[^\W\d]\w*=?")
#: An argument as `Use.arguments` writes it: positional, a keyword's name, `*` or `**`.
_ARGUMENT = re.compile(r"|\*\*?|[^\W\d]\w*")
_DRIVE = re.compile(r"[A-Za-z]:")
#: `object`, as written or by the module's import, which open_bases never names.
_EVERY_CLASS = frozenset({"object", "builtins.object"})
#: The members every object holds, Python's own as a builtin's name is: a read of one its class here does not define,
#: no base outside, `self.__class__` or `self.__dict__`, is no use, as it was (`_Uses._object`'s `read`: 534 of the
#: 4,959 reads kept otherwise in the standard library, site-packages and five repositories, review round 2 of 0.4.1).
#: A limit, named: a class all of whose classes up its method order but `object` declare `__slots__` naming neither
#: gives objects with no `__dict__` or `__weakref__`, and is itself without `__weakref__` (CPython 3.14: AttributeError;
#: one over a plain base inherits both), and their reads are no use all the same, here and in
#: `_EVERY_TYPE` (review round 3 of 0.5.3: taking `__weakref__` out of `_EVERY_TYPE` kept every class's read
#: unresolved, an ordinary class's too, and changed no record of the corpora, measured).
_EVERY_OBJECT = frozenset(dir(object)) | {"__dict__", "__module__", "__weakref__"}
#: The members every class holds, `type`'s own beside every object's: a read of one on a value that is the class itself
#: (`cls.__name__`, `Alias.__qualname__`, `kind().__mro__`) is no use, as one of `_EVERY_OBJECT` is (review round 1 of
#: 0.5.3, CPython 3.14: kept unresolved, it read 'C' as missing). `__abstractmethods__` is none: a class that defines
#: no abstract method lacks it (AttributeError).
_EVERY_TYPE = (_EVERY_OBJECT | frozenset(dir(type))) - {"__abstractmethods__"}
#: The names every module gives that no statement of it binds (CPython 3.14), a package's `__path__` apart
#: (`_every_module`).
_EVERY_MODULE = (_EVERY_OBJECT - {"__module__", "__weakref__"}) | {
    "__annotate__",
    "__annotations__",
    "__builtins__",
    "__cached__",
    "__file__",
    "__loader__",
    "__name__",
    "__package__",
    "__spec__",
}
#: The standard library's top modules, the same on every platform (`sys.stdlib_module_names`).
_STDLIB = frozenset(sys.stdlib_module_names)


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
    """A record's field names, each one's annotation as written (`str`, `Kind`, `tuple[str, ...]`, as `_typed` names
    them), and those JSON gives as a list: read once a kind. Read as strings by `annotationlib`, never by a field's
    `type`, which is the written name only under this module's `from __future__ import annotations`: without it, which
    PEP 649/749 make look redundant, a field's type is the class itself (the read-only audit of 2026-12-23, P2: every
    stored graph raised KeyError)."""
    written = annotationlib.get_annotations(kind, format=annotationlib.Format.STRING)
    typed = tuple((field.name, written[field.name]) for field in fields(kind))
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
    read = {one.path for one in graph.files if one.parsed}
    _on_read_files(graph, ids, read)
    if any(not 1 <= one.first <= one.head <= one.last for one in graph.symbols):
        raise ValueError("a definition's lines are not in order, each from 1")
    # each parameter as written matched once, not once a definition: a record is read again only where one does not
    written = all(map(_PARAM.fullmatch, {held for one in graph.symbols for held in one.params}))
    if stray := next((one for one in graph.symbols if not _signed_as_written(one, matched=written)), None):
        raise ValueError(f"{stray.id!r}'s parameters or marks are not as this library writes them")
    if any(one.line < 1 for one in chain(graph.imports, graph.inherits)):
        raise ValueError("an import's or a base's line is not from 1")
    if stray := next((one for one in graph.imports if not _agrees(one)), None):
        raise ValueError(f"an import's status, {stray.status!r}, disagrees with what it names")
    _uses_hold(graph, ids, read)


def _on_read_files(graph: Graph, ids: set[str], read: set[str]) -> None:
    """Every definition, import, base and test reached on a file the graph read, and every id among `ids`, the
    definitions'. The ids are a set made for the check and let go: kept as the graph's `_kinds`, a graph a caller
    reads only for its importers would hold one string a definition it never asks for (the code review of 0.2.10)."""
    owners = chain(
        (one.path for one in graph.symbols),
        (one.path for one in graph.imports),
        (_file_of(one.symbol) for one in graph.inherits),
        (one.test for one in graph.covers),
    )
    named = chain((one.symbol for one in graph.imports), *((one.symbol, one.target) for one in graph.inherits))
    _held(owners, read, named, ids)
    if any(one.test not in graph._tests or one.target in graph._tests for one in graph.covers):
        raise ValueError("a graph's Covers is not from a test to a file that is none")


def _uses_hold(graph: Graph, ids: set[str], read: set[str]) -> None:
    """Each use by a definition the graph holds, or its module's own code, on a file it read, at a line from 1, reaching
    a definition it holds, its status agreeing with what it reaches as `_agrees_use` reads it. A use names what a tool
    reads, as a definition does: one another hand wrote is held to what `link` makes (the audit of v0.2.5's rule)."""
    files = {one.path for one in graph.files}
    candidates = (held for one in graph.uses for held in one.candidates if held not in files)  # a definition's id
    named = chain((one.user_id for one in graph.uses if one.user), (one.symbol for one in graph.uses), candidates)
    _held((one.path for one in graph.uses), read, named, ids)
    if any(one.line < 1 or 0 < one.last < one.line for one in graph.uses):
        raise ValueError("a use's line is not from 1, or its last line is before it")
    if not _called_as_written(graph.uses):
        raise ValueError("a use's arguments are not as this library writes them, or on no call")
    if any(one.on and not _on_as_written(one, files) for one in graph.uses):
        raise ValueError("a use says what its name was looked up on, and is no call reaching a definition")
    dispatching = (one for one in graph.uses if one.dispatch and not files.isdisjoint(one.candidates))
    if stray := next((one for one in graph.uses if not _agrees_use(one)), None) or next(dispatching, None):
        raise ValueError(f"a use's status, {stray.status!r}, disagrees with what it reaches")


def _signed_as_written(one: Symbol, *, matched: bool = False) -> bool:
    """A definition's `params`, `signed` and `marks` as sign.py gives them: parameters and `signed` only on a function,
    a method or a class, each parameter as Python writes one (`_PARAM`, unless every parameter of the graph is
    `matched` already), a `/` and a bare `*` or `*args` once each, `**kwargs` only last; marks among `MARKS`, sorted,
    each once (codegraph 0.5.0)."""
    if one.kind == "variable" and (one.params or one.signed):
        return False
    if not matched and not all(_PARAM.fullmatch(held) for held in one.params):
        return False
    starred = [held for held in one.params if held.startswith("*") and not held.startswith("**")]
    keywords = [at for at, held in enumerate(one.params) if held.startswith("**")]
    if one.params.count("/") > 1 or len(starred) > 1 or keywords not in ([], [len(one.params) - 1]):
        return False
    return set(one.marks) <= MARKS and list(one.marks) == sorted(set(one.marks))


def _called_as_written(uses: Iterable[Use]) -> bool:
    """The uses' `arguments` as `link` gives them: on a call alone, each positional, a keyword's name, `*` or `**`,
    each argument as written matched once (`_ARGUMENT`), not once a call (the efficiency review of 0.5.0)."""
    written: set[str] = set()
    for one in uses:
        if one.arguments:
            if one.kind != "call":
                return False
            written.update(one.arguments)
    return all(map(_ARGUMENT.fullmatch, written))


def _on_as_written(one: Use, files: set[str]) -> bool:
    """A use's `on` as `link` gives it: on a call alone, reaching a definition, `local`, or among several classes'
    members, `ambiguous` with no file among its candidates (codegraph 0.5.0, amb #1271)."""
    if one.kind != "call":
        return False
    return bool(one.symbol) if one.status == "local" else one.status == "ambiguous" and files.isdisjoint(one.candidates)


def _held(owners: Iterable[str], read: set[str], named: Iterable[str], ids: set[str]) -> None:
    """Each record's file among those the graph `read`, then each id it names, where it names one, among `ids`."""
    if stray := next((one for one in owners if one not in read), None):
        raise ValueError(f"the graph holds a record of {stray!r}, a file it did not read")
    if stray := next((one for one in named if one and one not in ids), None):
        raise ValueError(f"the graph names {stray!r}, none of its definitions")


def _agrees_use(one: Use) -> bool:
    """A use's status as `link` gives it: a definition or a file, never both, where local, and a dispatch only to a
    definition; two candidates or more, and nothing else, where ambiguous, a dispatch only where they are definitions
    (`_uses_hold`: an object of one of several classes, codegraph 0.5.0); nothing where it reaches nothing here."""
    match one.status:
        case "local":
            return (
                bool(one.target) != bool(one.symbol) and not one.candidates and (bool(one.symbol) or not one.dispatch)
            )
        case "missing":  # through an import whose status is `missing`: its file, nothing more
            return bool(one.target) and not (one.symbol or one.candidates or one.dispatch)
        case "ambiguous":
            return len(one.candidates) >= 2 and not (one.target or one.symbol)
        case _:
            return not (one.candidates or one.target or one.symbol or one.dispatch)


def _agrees(one: Import) -> bool:
    """An import's status as `link` gives it: a file it names exactly where local, with the packages it runs and the
    definition it reaches; missing, the file it names and the packages, no definition; two candidates or more exactly
    where ambiguous; outside the repository, no file but the packages here it runs on the way (0.4.1); unresolved,
    nothing."""
    match one.status:
        case "local":
            return bool(one.target) and not one.candidates
        case "missing":
            return bool(one.target and one.name) and one.name != "*" and not (one.candidates or one.symbol)
        case "ambiguous":
            return len(one.candidates) >= 2 and not (one.target or one.symbol or one.packages)
        case "external":
            return not (one.candidates or one.target or one.symbol)
        case _:
            return not (one.candidates or one.target or one.symbol or one.packages)


def _named(graph: Graph, known: set[str]) -> Iterator[str]:
    """Every path the graph's records name, a definition's id by its own. A use's candidate is a file where the graph
    lists it as one (git may list `d/a::b.py`), else a definition's id (an object of one of several classes, codegraph
    0.5.0)."""
    for name, naming in _NAMING.items():
        for one in getattr(graph, name):
            for field in naming:
                value = getattr(one, field)
                ids = (name, field) in _IDS
                for held in value if isinstance(value, tuple) else (value,):
                    if ids or ((name, field) == ("uses", "candidates") and held not in known):
                        yield _file_of(held) or held
                    else:
                        yield held


def _spelled(one: Import) -> str:
    """The full dotted name of what an import binds, as written: `from m import n as b` binds `m.n`, `import a.b as c`
    `a.b`, and `import a.b` binds `a` as itself."""
    if one.name:
        return f"{one.module}.{one.name}"
    return one.module if one.bound != one.module.split(".")[0] else one.bound


def _param_name(param: str) -> str:
    """A parameter's name as `Symbol.params` writes it (`_PARAM`), its `*` or `**` and its default's `=` left out; a
    marker's, `/` itself or empty for a bare `*`."""
    return param.lstrip("*").rstrip("=")


def _private(name: str) -> bool:
    """A name Python mangles by the class that writes it, `__x`, so no other class's is it: `lookup` reads it on the
    class alone, and `overrides` gives none."""
    return name.startswith("__") and not name.endswith("__")


def _written_as(kinds: Mapping[str, str], symbol: str) -> tuple[str, ...]:
    """The names a call of `symbol` is written with, each the last part of a name as written (`_called_name`): its own,
    and for a class's `__init__` or `__new__`, the class's, as calling the class runs them; `kinds` each definition's
    kind by its id. The rule of `possible_callers`, which codegraph_rag's `names_of` reads by its workspace ids too, so
    that one rule serves both (amb #1180)."""
    path, _, qualname = symbol.rpartition("::")
    owner, _, name = qualname.rpartition(".")
    if name in _MAKERS and owner and kinds.get(f"{path}::{owner}") == "class":
        return name, owner.rpartition(".")[2]
    return (name,)


def _called_name(name: str) -> str:
    """The last part of a use's name as written, which `_written_as` matches: `run` for `self.run`, `make().run` and
    `job.items[].run`. codegraph_rag indexes the calls no graph resolves by it."""
    return name.rpartition(".")[2]


def _takes(taken: str, symbol: str) -> bool:
    """Whether an import taking the definition `taken` takes `symbol`: it, one holding it (an import binds a class,
    never its method) or one inside it, as codegraph_rag's narrowed impact reads an import (`query._takes`)."""
    return taken == symbol or symbol.startswith(f"{taken}.") or taken.startswith(f"{symbol}.")


def _run_kind(one: Use, end: str, getters: Container[str]) -> str:
    """The kind of use by which `one` runs or uses `end`, a definition it reaches: a `read` of a method marked
    `property` or `cached_property` (`getters`, `Graph._getters`) is a call, as reading it runs the getter (CPython
    3.14; codegraph 0.5.0, part B2), any other its own. `callers` and `callees`, the walk's steps (`reach.ref_of`) and
    codegraph_rag's read it so, each of the definition it asks of."""
    return "call" if one.kind == "read" and end in getters else one.kind


def _owner(identifier: str) -> str:
    """The class whose member a definition is, by their ids, as its qualified name says: empty for a module's own
    definition, or a file."""
    path, _, qualname = identifier.rpartition("::")
    owner = qualname.rpartition(".")[0]
    return f"{path}::{owner}" if path and owner else ""


def _every_module(path: str, name: str) -> bool:
    """Whether Python gives the module at `path` the name `name` whatever its code binds: `__path__` a package alone
    (review round 3 of 0.5.10: a module that set its own, to act as a package, has none once it does no more)."""
    return name in _EVERY_MODULE or (name == "__path__" and stem_of(path) == "__init__")


def _file_of(identifier: str) -> str:
    """The file a definition's id, `path::qualname`, names: all before its last `::`, as a qualified name holds none
    and a path may, `d/a::b.py` on POSIX (the Graphify audit; split at its first, open_bases named a base by no
    import, the audit of 0.2.11)."""
    return identifier.rpartition("::")[0]


def module_parts(path: str) -> tuple[str, ...]:
    """A file's dotted module parts by its path: `src/pkg/core.py` is `(src, pkg, core)`; a package is its folder."""
    parts = PurePosixPath(path).with_suffix("").parts
    return parts[:-1] if parts and parts[-1] == "__init__" else parts


def _named_parts(path: str) -> tuple[str, ...]:
    """The module parts a file's definitions are matched by in words: a package's `__main__.py`, which `python -m pkg`
    runs, by its package, as its `__init__.py` is (adk-spec's finding on 0.5.2, amb #1370: read by its stem, a request
    saying "the main database connection" matched every `__main__.py`). `matching` and codegraph_rag's search read
    it."""
    parts = module_parts(path)
    return parts[:-1] if parts[-1:] == ("__main__",) else parts


def _answers_from(path: str, parts: tuple[str, ...], listed: set[str]) -> int:
    """The first of `parts`, a `.py` file's module parts, it answers from, were the folder before that part on the path
    (`Graph._answering`), as CPython 3.14's path finder takes a name at one folder: a package's `__init__.py`, else a
    module, else a folder of neither. None, `len(parts)`, for a module beside a package of its name (`a/b.py` beside
    `a/b/__init__.py`, which a run imports); past each folder a module of its name stands in for (`a/b.py` beside `a.py`
    and no `a/__init__.py`: `import a.b` raises, `a` no package). Each by `listed`, every file listed, parsed or not, as
    a run finds one either way (an `__init__.py` that does not parse is still the package, and raises)."""
    if stem_of(path) != "__init__" and f"{path.removesuffix('.py')}/__init__.py" in listed:
        return len(parts)
    folders = ["/".join(parts[: at + 1]) for at in range(len(parts) - 1)]
    hidden = [at for at, one in enumerate(folders) if f"{one}.py" in listed and f"{one}/__init__.py" not in listed]
    return hidden[-1] + 1 if hidden else 0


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


def _protocol_special(name: str) -> bool:
    """Whether `typing` reads a name in a protocol's body as no member of it (`_PROTOCOL_SPECIAL`)."""
    return name in _PROTOCOL_SPECIAL or name.startswith("_abc_")
