"""What a change does to a repository's code, read from two graphs of it, the code before (`base`) and after (`head`):
the definitions it removes and adds, the uses and imports it breaks, those it leaves ambiguous, and the calls no graph
resolves that may have run what it removed. adk-review's review of a change, which builds both graphs at review time
(amb #1179-#1181, the owner's approval of 2026-12-09): its prototype over 0.4.1's records found breaks its own
resolver missed, a renamed method called through `self` or a typed object, a renamed fixture with each test that
requests it, a renamed base reached through a module and a renamed name a star import passed on, each in about 1 ms.

Pure: two graphs in, built by the caller from the texts before and after (`build`, its `extracted` sharing the facts
of the files the change leaves alone); no text, no git, no history read here.

A use or an import is matched across the two by what it is, never by its line, which an edit above it moves: a use by
its path, its user, its name as written and its kind; an import by its path, module, name and the name it binds.
Several with one key pair up in line order, and one at the head past the base's count with the base's last, as code
that adds a call of a name pairs it with the calls of it there were. A file the change moved is read at its head path
where the caller says so (`moved`, as git's rename detection gives it: amb #1182): without it, a break inside a moved
file has no counterpart and goes unreported; with it, nothing is guessed, as the caller's git said it. A base `read`
whose key the head holds no record of pairs with the head's call or decorator written the same by the same user: the
graph makes the two of one expression written past the definition it reaches (`self.writer.run()`, a read of `writer`
and a call resolved nowhere), and where that definition is gone the head keeps the call alone, so the read's break
would have no counterpart (`_reads_called`).

Broken: the base's record was `local` and reached `lost` (its definition, else its file); the head holds `lost` no more;
and the head's reaches nothing in its place: `unresolved`; for an import, `external`; or only the module `lost` was
looked up in (a definition's file, a module's package), which binds the name no way: a file read, with no definition,
import or star import of it that runs at its top (none under `TYPE_CHECKING`, nor a function's: review round 3 of 0.4.1,
CPython 3.14: ImportError), and for a package no folder of the name. Python then raises where the code runs it,
AttributeError, ImportError or NameError, each case checked against CPython 3.14 (an annotation, under 3.14's deferred
annotations, raises only where it is read). An import whose head reaches outside the repository, where a local copy
answered it, is broken but where its module is the standard library's, which answers it (review round 3 of 0.4.1,
CPython 3.14: `import json`, a local json.py deleted, runs); a limit: an install of the same name may answer another,
and diff does not read what is installed (`_After.nothing`). Never guessed: a head record that reaches a definition that
still exists is not broken, as Python may run that one; nor is a use `external`, bound by an import of a module outside
the repository, where that import raises if the module lacks the name, never the use (amb #1204: adk_spec replaced its
own `PYTHON` with `from codegraph.extract import PYTHON`; CPython 3.14: `def cache` replaced by `from functools import
cache` runs), or a member a base outside may define (`self.get` of a `dict` subclass whose `get` was renamed runs
dict's); one whose base or head is `ambiguous`, where a candidate or the reach is gone, is listed apart; a use
`unresolved` in a file where a star import that runs may bind any name (`_open`) is a lead, listed with
`possibly_broken`, as Python runs that module's name where it has one and raises NameError where it lacks it (review
round 1 of 0.4.1, CPython 3.14: `def join` removed under `from os.path import *` runs `os.path.join`), where its written
name starts with the module's top name `lost` was bound by: a star binds no object's attribute, so `self.go()`, `go`
renamed, stays broken (`_After.starred`, review round 2 of 0.4.1); where the module `lost` was looked up in holds its
own `__getattr__` (PEP 562), which Python asks for a name the module binds no way read from outside it (`from m import
old`, `m.old()`, or `old()` bound by that import), an import there is listed apart and a use is a lead, as what it
returns is not read, but one inside the module, a bare `old()`, which never asks it, stays broken (`_After.asked`,
review round 3 of 0.4.1, CPython 3.14: NameError); a use whose `lost` is a member of a class the change removes (gone at
its head path too, where git moved its file) is left out where a class at the head defines a member of that name, or the
removed class had a base outside, which may: the object may be that class under a new name and its members run, and the
class's own name, where it is read, is the break (amb #1204: `class Workspace` renamed alone listed 32 of the 45 false
records, each `workspace.graphs` on a parameter declared `Workspace`); left out, it is a lead where `possible_callers`
holds it, and where no class may hold the member it stays broken (review round 3 of 0.4.1, CPython 3.14: `Workspace`
renamed and its `graphs` removed at once, AttributeError), as does one written through that name, `Workspace.make()` or
`a.Workspace.make()`, which reads it (`_on_object`, review round 2 of 0.4.1); a function's annotation is never broken,
in its body, as CPython never evaluates a local variable's, nor in its signature, a parameter's or a return's, which
3.14 defers (`_After.unevaluated`, review round 3 of 0.4.1, CPython 3.14: `def f(x: Missing)` is defined and called; a
limit: `functools.singledispatch`'s `register` and a framework that reads a signature evaluate it, and are not
followed), nor a module's own, `x: T = 1` at its top, which raises only where its `__annotations__` are read (review
round 2 of 0.4.1, CPython 3.14), a class body's still broken, as pydantic evaluates those; and a file the head lists
unparsed is not known, so none of its definitions is removed and nothing that reached one broken, every answer "at
least" (`head.unparsed()`), nor one the base lists unparsed added, each at its head path where git moved it (review
round 2 of 0.4.1)."""

from __future__ import annotations

import sys
from collections import defaultdict
from collections.abc import Callable, Hashable, Iterator, Mapping, Sequence, Set
from dataclasses import dataclass
from itertools import chain
from pathlib import PurePosixPath

from .model import LOCALS, Graph, Import, Symbol, Use, _file_of


@dataclass(frozen=True, slots=True, order=True)
class BrokenUse:
    """A use the change breaks, or leaves ambiguous: `base` as it was, reaching `lost`, a definition's id or a file's
    path the head holds no more; `head` the same use after the change, its own line, reaching nothing in its place."""

    base: Use
    head: Use
    lost: str


@dataclass(frozen=True, slots=True, order=True)
class BrokenImport:
    """An import the change breaks, or leaves ambiguous: `base` as it was, reaching `lost`; `head` the same import after
    the change. `from m import old`, `old` renamed, raises ImportError when the module is imported, before any use of
    it runs (amb #1181)."""

    base: Import
    head: Import
    lost: str


@dataclass(frozen=True, slots=True)
class Delta:
    """`diff`'s answer, each tuple sorted: the definitions `removed` and `added`, by id (one moved is one of each);
    the uses and imports `broken`; those `ambiguous`, uses first, a candidate or the reach gone where Python's answer
    turns on how the code runs, and an import of a name a module's own `__getattr__` may answer, apart; and
    `possibly_broken`, the head's calls no graph resolves named like a removed definition (`Graph.possible_callers`),
    and its uses that lost their definition where a star import or a module's own `__getattr__` may bind the name in
    its place (`_open`, `_After.asked`), apart again: leads, never breaks."""

    removed: tuple[Symbol, ...] = ()
    added: tuple[Symbol, ...] = ()
    broken_uses: tuple[BrokenUse, ...] = ()
    broken_imports: tuple[BrokenImport, ...] = ()
    ambiguous: tuple[BrokenUse | BrokenImport, ...] = ()
    possibly_broken: tuple[Use, ...] = ()


def diff(base: Graph, head: Graph, moved: Mapping[str, str] | None = None) -> Delta:
    """What the change from `base` to `head`, two graphs of one repository, does to its code (the module's docstring
    says each list and its rule). `moved` maps each file the change moved from its base path to its head path, as
    git's rename detection gives it: a use or an import there is matched under its head path, and `lost` stays the
    base's id or path. A definition moved is still removed and added, by id."""
    where = dict(moved or {})
    after = _After(head, where)
    unread = {where.get(one.path, one.path) for one in base.files if not one.parsed}  # by head path, as `gone`
    removed = tuple(one for one in base.symbols if after.gone(one.id, definition=True))
    added = tuple(one for one in head.symbols if one.id not in base._kinds and one.path not in unread)
    pairs = chain(_paired(base.uses, head.uses, _use_key, where), _reads_called(base.uses, head.uses, where))
    uses, maybe_uses, starred = _judged(pairs, after, BrokenUse)
    imports, maybe_imports, _ = _judged(_paired(base.imports, head.imports, _import_key, where), after, BrokenImport)
    if gone := [one for one in removed if one.kind == "class" and not after.moved_here(one)]:
        classes = {cls.id: (cls.qualname.rpartition(".")[2], bool(base.open_bases(cls.id))) for cls in gone}
        members = _members(head)
        uses = [one for one in uses if not _on_object(one, classes, members)]
    # What is told is kept out of the leads once the members `_on_object` leaves out are, so that one falls back to
    # them where `possible_callers` holds it (review round 3 of 0.4.1: before, it was reported nowhere).
    told = {one.head for one in (*uses, *maybe_uses)}
    leads = {one for gone in removed for one in head.possible_callers(gone.id, tests=True)} | set(starred)
    leads -= told
    return Delta(
        removed,
        added,
        tuple(sorted(uses)),
        tuple(sorted(imports)),
        (*sorted(maybe_uses), *sorted(maybe_imports)),
        tuple(sorted(leads)),
    )


class _After:
    """What `diff` asks of the head, each read once: whether a definition or a file is gone, and whether a record
    reaches nothing in its place."""

    def __init__(self, head: Graph, moved: Mapping[str, str]) -> None:
        self.moved = moved
        self.ids = head._kinds
        self.files = {one.path: one for one in head.files}
        # Only an import that runs as the module is imported binds its name for an importer: never one under
        # `TYPE_CHECKING`, nor a function's (review round 3 of 0.4.1, CPython 3.14: ImportError), as `_open` reads
        # stars.
        runs = [one for one in head.imports if not (one.lazy or one.type_checking)]
        self.binds = {(one.path, one.bound) for one in runs if one.name != "*"}
        self.stars = {one.path for one in runs if one.name == "*"}
        #: Each name an import that may run binds to a module here it reaches no definition in, with that module.
        self.through = {
            (one.path, one.bound, one.target)
            for one in head.imports
            if one.status == "local" and not one.symbol and one.name != "*" and not one.type_checking
        }
        self.open = _open(head)
        self.folders = {str(folder) for one in head.files for folder in PurePosixPath(one.path).parents}

    def moved_here(self, symbol: Symbol) -> bool:
        """Whether a definition the change removed by id is held at its file's head path, where git moved the file: a
        class moved so keeps its members, and a use of one it lost is broken as any (a golden case)."""
        return f"{self.moved.get(symbol.path, symbol.path)}::{symbol.qualname}" in self.ids

    def gone(self, lost: str, *, definition: bool) -> bool:
        """Whether the head holds `lost` no more: a file it does not list; a definition it does not hold, in a file it
        read or does not list (one it lists unparsed is not known), at its head path where git moved it (review round 2
        of 0.4.1: a.py moved to c.py, which does not parse, removed `a.py::f`)."""
        if not definition:
            return lost not in self.files
        path = _file_of(lost)
        file = self.files.get(self.moved.get(path, path))
        return lost not in self.ids and (file is None or file.parsed)

    def nothing(self, now: Use | Import, lost: str, *, definition: bool) -> bool:
        """Whether the head's record reaches nothing in place of `lost`: nowhere; outside the repository, for an
        import alone: a use outside is bound by an import of a module outside, which raises where the module lacks the
        name, or is a member a base outside may define, the graph reading it so where a base of the object's class is
        outside (`link._Uses._object`: a renamed override of Django's `Model.save` leaves `self.save()` running the
        base's), and Python may run either (amb #1204); or only the module `lost` was looked up in, which binds its
        name no way (`_binds_not`), a record `missing` among them (codegraph 0.5.0). An import outside, where a local
        copy answered it, reaches nothing where no module of the standard library answers it (`_standard`): the
        library's runs (review round 3 of 0.4.1, CPython 3.14: `import json`, a local json.py deleted). A limit: an
        install of the same name may answer another (a vendored copy deleted for the installed package), and diff does
        not read what is installed, so it is broken, as a local module renamed or deleted that an importer still names
        raises ModuleNotFoundError where none is; and a name the library's module lacks, or a module the platform does
        not build (`winreg`), raises and is missed."""
        if now.status == "unresolved":
            return True
        if now.status == "external":
            return isinstance(now, Import) and not _standard(now)
        if now.status == "missing":  # its module binds the name no way, by this rule (`link._missing`)
            return self._binds_not(now.target, lost, definition=definition)
        return now.status == "local" and not now.symbol and self._binds_not(now.target, lost, definition=definition)

    def verdict(self, now: Use | Import, lost: str, *, definition: bool) -> str:
        """Where the head's record goes, its base having reached `lost`, gone: nowhere (`""`) where it may reach
        something in its place (`nothing`); else a lead (`"lead"`) where the name may be bound after all, by a module's
        `__getattr__` (`asked`), or by a star import (`starred`), or, for an import asked of such a module, listed apart
        (`"ambiguous"`); else `"broken"`."""
        if not self.nothing(now, lost, definition=definition):
            return ""
        if self.asked(now, lost, definition=definition):
            return "ambiguous" if isinstance(now, Import) else "lead"
        return "lead" if self.starred(now, lost, definition=definition) else "broken"

    def asked(self, now: Use | Import, lost: str, *, definition: bool) -> bool:
        """Whether the head's record, reaching nothing, reads its name from outside the module `lost` was looked up in,
        at its head path, which holds its own `__getattr__` (PEP 562, the test `link._Uses._in_module` makes for a
        patch's target): Python asks it for a name the module binds no way, read as the module's attribute, `from m
        import old` or `m.old()`, the record reaching only the module, or through such an import, `old()`, the record
        unresolved and its first written name one an import that may run binds to the module. What it returns is not
        read, so the name may be bound. A name read inside the module never asks it, a bare `old()` (NameError), nor an
        object's attribute, `self.go()` (AttributeError): broken (review round 3 of 0.4.1, CPython 3.14)."""
        held = _looked_up_in(lost, definition=definition)
        if held is None or f"{(module := self.moved.get(held[0], held[0]))}::__getattr__" not in self.ids:
            return False
        if now.status == "local":
            return now.target == module
        return isinstance(now, Use) and (now.path, now.name.partition(".")[0], module) in self.through

    def unevaluated(self, now: Use | Import) -> bool:
        """Whether the head's record is an annotation CPython 3.14 evaluates only where something reads it, never as the
        code runs: a function's, its user the function, in its body, a local variable's `y: T = v`, a bare `z: T` or an
        attribute's `self.x: T = v`, never evaluated (amb #1204), or in its signature, a parameter's or a return's,
        deferred (review round 3 of 0.4.1, CPython 3.14: `def f(x: Missing) -> Missing` is defined and called), a nested
        def's inside it among them; and a module's own, `x: T = 1` or a bare `w: T` at its top, its user the variable,
        else the module's code, read only by its `__annotations__` (review round 2 of 0.4.1, CPython 3.14: they run, as
        does a dataclass's field `y: T = 2`). A class body's, its user a member of the class, is still broken, as
        pydantic and others evaluate those as the class is made: a class made in a function too, a definition of its
        own since codegraph 0.5.0 (item 5), its methods' annotations a method's. A limit: what reads a signature as the
        code runs, `functools.singledispatch`'s `register` (CPython 3.14: TypeError, an unresolved forward reference), a
        framework that reads a handler's (FastAPI, pydantic's `validate_call`), is not followed, so such a break is
        missed, never one added. It changes no graph record."""
        if not (isinstance(now, Use) and now.kind == "annotation"):
            return False
        kind = self.ids.get(now.user_id)
        return not now.user or kind in ("function", "method") or (kind == "variable" and "." not in now.user)

    def starred(self, now: Use | Import, lost: str, *, definition: bool) -> bool:
        """Whether the head's use, reaching nothing, is in a file where a star import may bind any name (`_open`), and
        its written name starts with the name of the module's top `lost` was bound by, the first part of a definition's
        qualified name (`join`, `Box.make`): looked up there, it may be that module's, so a lead, never a break. A star
        binds names at the module's top alone, never an object's attribute: `self.go()`, `go` renamed, raises
        AttributeError as it does without one, and stays broken (review round 2 of 0.4.1, CPython 3.14). A limit: a
        class body's name, looked up in the class and then at the module's top, is broken where the star may bind it.
        An import's module is no name a star binds. A class a function made (`outer.<locals>.Local.n`) is bound by its
        name in the function, which no star binds: only once the head's function binds it no more is the name read at
        the module's top (`_at_top`; codegraph 0.5.0, item 5, CPython 3.14)."""
        if not (isinstance(now, Use) and now.status == "unresolved" and now.path in self.open):
            return False
        return not definition or now.name.partition(".")[0] == self._at_top(lost)

    def _at_top(self, lost: str) -> str:
        """The name a definition was bound by that the module's top may bind in its place: its qualified name's first
        part; for one a function made, its class's name in the function, where the head's function binds it no more,
        else none (`""`)."""
        path, _, qualname = lost.rpartition("::")
        inside, marked, rest = qualname.rpartition(f".{LOCALS}.")
        if not marked:
            return qualname.partition(".")[0]
        name = rest.partition(".")[0]
        return "" if f"{self.moved.get(path, path)}::{inside}.{LOCALS}.{name}" in self.ids else name

    def _binds_not(self, module: str, lost: str, *, definition: bool) -> bool:
        """Whether `module` is the one `lost` was looked up in, its definition's file or, for a module, its package's
        `__init__.py`, at its head path where the change moved it, and binds its name no way: read, with no definition,
        import or star import of it that runs at its top (`binds`, `stars`), and, for a package, no folder of the name,
        a namespace package that may answer.
        The graph reaches such a module where it binds the name two ways, not at all, or was not read (`link._Uses`):
        only "not at all" is a break."""
        held = _looked_up_in(lost, definition=definition)
        if held is None or self.moved.get(held[0], held[0]) != module:
            return False
        name = held[1]
        file = self.files.get(module)
        unbound = file is not None and file.parsed and f"{module}::{name}" not in self.ids
        unbound = unbound and (module, name) not in self.binds and module not in self.stars
        return unbound and (PurePosixPath(module).name != "__init__.py" or _beside(module, name) not in self.folders)


def _standard(one: Import) -> bool:
    """Whether an import outside the repository names the standard library's module: its top name is one
    (`sys.stdlib_module_names`, the same on every platform), and no package here is on its way, which would shadow it,
    `email/__init__.py` making `email.custom` a submodule of that folder alone."""
    return not one.packages and one.module.partition(".")[0] in sys.stdlib_module_names


def _open(head: Graph) -> frozenset[str]:
    """The files where a star import that runs may bind any name at the top: one from outside the repository, from a
    file not read, or from a module two files answer (`link._UNKNOWN`), and one from a file here that is itself open, as
    a star passes on the names another bound there (review round 1 of 0.4.1, CPython 3.14). The graph keeps no
    `__all__`, so a module whose literal `__all__` passes no such name is read open too: a lead where Python raises,
    never a break where it may not. A star under `TYPE_CHECKING` never runs, and binds nothing."""
    read = {one.path for one in head.files if one.parsed}
    found: set[str] = set()
    starring: dict[str, set[str]] = defaultdict(set)
    for one in head.imports:
        if one.name != "*" or one.lazy or one.type_checking:
            continue
        if one.status == "local" and one.target in read:
            starring[one.target].add(one.path)
        else:
            found.add(one.path)
    stack = list(found)
    while stack:
        for path in starring.get(stack.pop(), ()):
            if path not in found:
                found.add(path)
                stack.append(path)
    return frozenset(found)


def _on_object(one: BrokenUse, classes: Mapping[str, tuple[str, bool]], members: Set[str]) -> bool:
    """Whether a broken use reads a member of a class the change removes (`classes`, each class's name by its id, gone
    at its head path too, and whether it had a base outside) on an object of it, that may still hold the member:
    `workspace.graphs`, `self.graphs`, whose object may be that class under a new name, so its members run (amb #1204),
    where a class at the head defines a member of that name (`members`), or the removed class had a base outside, which
    may define any. Where neither, no class here holds it, and the use stays broken (review round 3 of 0.4.1, CPython
    3.14: `Workspace` renamed `Space` and its `graphs` removed, AttributeError: 'Space' object has no attribute
    'graphs'). One written through the class's own name, a part of its written name before the last
    (`Workspace.make()`, `a.Workspace.make()`), reads that name, which binds nothing, and stays broken (review round 2
    of 0.4.1, CPython 3.14: NameError, AttributeError). An alias's, `W.make()` of `from a import Workspace as W`, is
    left out, as its import is the break (ImportError)."""
    if (held := classes.get(_owner(one.lost))) is None:
        return False
    name, based_outside = held
    return name not in one.head.name.split(".")[:-1] and (based_outside or one.lost.rpartition(".")[2] in members)


def _members(head: Graph) -> frozenset[str]:
    """The names of the members the classes of `head` define, each its own: a method, a variable of its body or one a
    method sets on its object, a nested class. A member a base defines is the base's own, so among these too."""
    kinds = head._kinds
    return frozenset(
        one.qualname.rpartition(".")[2]
        for one in head.symbols
        if kinds.get(f"{one.path}::{one.qualname.rpartition('.')[0]}") == "class"
    )


def _owner(lost: str) -> str:
    """The class whose member `lost` is, by its id: empty for a module's own definition, or a file."""
    path, _, qualname = lost.rpartition("::")
    owner = qualname.rpartition(".")[0]
    return f"{path}::{owner}" if path and owner else ""


def _looked_up_in(lost: str, *, definition: bool) -> tuple[str, str] | None:
    """The module `lost` is looked up in, and the name it is looked up by: a definition's file and the first part of
    its qualified name; a module's package (`pkg/__init__.py` for `pkg/mod.py` and `pkg/mod/__init__.py`) and its
    name; none for a module at the top, in no package, nor for a class a function made, a local of the function, which
    no module's attribute names (codegraph 0.5.0, item 5)."""
    if definition:
        path, _, qualname = lost.rpartition("::")
        return None if LOCALS in qualname else (path, qualname.partition(".")[0])
    held = PurePosixPath(lost)
    module = held.parent if held.name == "__init__.py" else held
    if str(module.parent) == ".":
        return None
    return str(module.parent / "__init__.py"), module.stem


def _beside(module: str, name: str) -> str:
    """The folder `name` beside a package's `__init__.py`, where a namespace package of that name would be."""
    return str(PurePosixPath(module).parent / name)


def _use_key(one: Use, path: str) -> Hashable:
    return path, one.user, one.name, one.kind


def _written_key(one: Use, path: str) -> Hashable:
    return path, one.user, one.name


#: The kinds of use a read past a definition is written beside: what the graph makes of `x.y.z()` and `@x.y.z`.
_CALLED = frozenset({"call", "decorator"})


def _import_key(one: Import, path: str) -> Hashable:
    return path, one.module, one.name, one.bound


def _paired[R: (Use, Import)](
    base: Sequence[R], head: Sequence[R], key: Callable[[R, str], Hashable], moved: Mapping[str, str]
) -> Iterator[tuple[R, R]]:
    """Each head record with the base's of its key, a base record's path read at its head path where the change moved
    its file: in line order, as a graph sorts each by its path and its line before the rest (a use by its user first),
    one past the base's count with the base's last."""
    held: dict[Hashable, list[R]] = defaultdict(list)
    for one in base:
        held[key(one, moved.get(one.path, one.path))].append(one)
    seen: dict[Hashable, int] = defaultdict(int)
    for one in head:
        if those := held.get(at := key(one, one.path)):
            yield those[min(seen[at], len(those) - 1)], one
            seen[at] += 1


def _reads_called(base: Sequence[Use], head: Sequence[Use], moved: Mapping[str, str]) -> Iterator[tuple[Use, Use]]:
    """Each base `read` whose key (`_use_key`) the head holds no record of, with the head's call or decorator of the
    same path, user and name as written, or the head's use written past it, in line order. The graph makes a read and a
    call of one expression written past the definition it reaches (`self.writer.run()`, `a.f.cache_clear()`: a read of
    `writer` or `f`, and the call, resolved nowhere); and where it reaches a member of the value's class, a read of the
    definition by the name written up to it (`self.writer`, beside `self.writer.run()`, codegraph 0.5.0, item 1).
    Where that definition is gone the read is no more, the call on an object whose class lacks the member making none,
    or the call stops at the module, and the call stays. The pairing is exact: the two are written the same, or the
    head's past the read's name, by the same user; a read the head still holds pairs with it alone."""
    held = {_use_key(one, one.path) for one in head}
    reads = [one for one in base if one.kind == "read" and _use_key(one, moved.get(one.path, one.path)) not in held]
    if not reads:
        return
    waiting: dict[Hashable, list[Use]] = defaultdict(list)
    for one in reads:
        waiting[_written_key(one, moved.get(one.path, one.path))].append(one)
    seen: dict[Hashable, int] = defaultdict(int)
    for one in head:
        for name in _written_past(one):
            if those := waiting.get(at := (one.path, one.user, name)):
                yield those[min(seen[at], len(those) - 1)], one
                seen[at] += 1


def _written_past(one: Use) -> list[str]:
    """The names a base read pairs a head use by (`_reads_called`): a call's or a decorator's own, and each name it is
    written past, `self.writer` and `self` of `self.writer.run`; a read's, each it is written past."""
    if one.kind not in _CALLED and one.kind != "read":
        return []
    parts = one.name.split(".")
    past = [".".join(parts[:cut]) for cut in range(len(parts) - 1, 0, -1)]
    return [one.name, *past] if one.kind in _CALLED else past


def _judged[R: (Use, Import), B: (BrokenUse, BrokenImport)](
    pairs: Iterator[tuple[R, R]], after: _After, make: Callable[[R, R, str], B]
) -> tuple[list[B], list[B], list[R]]:
    """The broken records among `pairs`, each head record once, the first pair's, and apart, the ambiguous: a base
    `ambiguous` with a candidate gone, once a candidate; a base reaching `lost`, gone, whose head is `ambiguous`, or an
    import a module's `__getattr__` may answer; and the head's uses a star import or a module's `__getattr__` may bind
    in place of `lost`, leads (`_After.verdict`). An annotation Python never evaluates is none of them
    (`_After.unevaluated`)."""
    broken: list[B] = []
    ambiguous: list[B] = []
    leads: list[R] = []
    told: set[R] = set()
    for was, now in pairs:
        if after.unevaluated(now):
            continue
        if was.status == "ambiguous":  # a candidate is a file the head lists, else a definition's id (codegraph 0.5.0)
            gone = [one for one in was.candidates if after.gone(one, definition=one not in after.files)]
            ambiguous += [make(was, now, one) for one in gone]
            continue
        definition = bool(was.symbol)
        lost = was.symbol or was.target
        if was.status != "local" or not after.gone(lost, definition=definition):
            continue
        if now.status == "ambiguous":
            ambiguous.append(make(was, now, lost))
        elif now not in told and (verdict := after.verdict(now, lost, definition=definition)):
            told.add(now)
            if verdict == "lead":
                leads.append(now)
            else:
                (broken if verdict == "broken" else ambiguous).append(make(was, now, lost))
    return broken, ambiguous, leads
