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
and the head's reaches nothing in its place: `unresolved`; for an import, `external`; or only the module the name is
looked up in (for a use, `lost`'s: a definition's file, a module's package; for an import, the module it names,
`_unbound`), which binds the name no way: a file read, with no definition, import or star import of it that runs at its
top (none under `TYPE_CHECKING`, nor a function's: review round 3 of 0.4.1, CPython 3.14: ImportError), and for a
package no folder of the name. Python then raises where the code runs it,
AttributeError, ImportError or NameError, each case checked against CPython 3.14 (an annotation, under 3.14's deferred
annotations, raises only where it is read). An import whose head reaches outside the repository, where a local copy
answered it, is broken but where its module is the standard library's, which answers it (review round 3 of 0.4.1,
CPython 3.14: `import json`, a local json.py deleted, runs); a limit: an install of the same name may answer another,
and diff does not read what is installed (`_After.nothing`). An import of a name its module only passes on is broken
with that module, and one behind a broken import, or behind one that went with the definition, with what it lost
(`_After.lost`, `_unbound`; codegraph 0.5.7, amb #1589). A module that only passed a name on and binds it no more
breaks each import of the name from it, each behind one, and each use read through it, `mid.old()` or a patch of
`"mid.old"`, though the definition stands: `lost` is then the name as a definition of that module would be written,
`mid.py::old`, and the definition's own id where that went too (`_After.stopped`, `_After.dropped`; codegraph 0.5.10).
Never guessed: a head record that reaches a definition that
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
old`, `m.old()`, or `old()` bound by that import), an import there, and each behind it, is listed apart and a use is a
lead, as what it returns is not read, but one inside the module, a bare `old()`, which never asks it, stays broken
(`_After.asked`, review round 3 of 0.4.1, CPython 3.14: NameError); where the class that lost a member defines a
`__getattr__` or `__getattribute__` here, its own or a base's, a use of it on an object is a lead too, and one through
the class or `super()` stays broken (`_After.answered`, codegraph 0.5.9, CPython 3.14: AttributeError); a use whose
`lost` is a member of a class the change removes (gone at its head path too, where git moved its file) is left out where
a class at the head defines a member of that name, or the removed class had a base outside, which may: the object may be
that class under a new name and its members run, and the class's own name, where it is read, is the break (amb #1204:
`class Workspace` renamed alone listed
32 of the 45 false records, each `workspace.graphs` on a parameter declared `Workspace`); left out, it is a lead where
`possible_callers` holds it, and where no class may hold the member it stays broken (review round 3 of 0.4.1, CPython
3.14: `Workspace` renamed and its `graphs` removed at once, AttributeError), as does one written through that name,
`Workspace.make()` or `a.Workspace.make()`, which reads it (`_on_object`, review round 2 of 0.4.1); a function's
annotation is never broken, in its body, as CPython never evaluates a local variable's, nor in its signature, a
parameter's or a return's, which 3.14 defers (`_After.unevaluated`, review round 3 of 0.4.1, CPython 3.14: `def f(x:
Missing)` is defined and called; a limit: `functools.singledispatch`'s `register` and a framework that reads a signature
evaluate it, and are not followed), nor a module's own, `x: T = 1` at its top, which raises only where its
`__annotations__` are read (review round 2 of 0.4.1, CPython 3.14), a class body's still broken, as pydantic evaluates
those; and a file the head lists unparsed is not known, so none of its definitions is removed and nothing that reached
one broken, every answer "at least" (`head.unparsed()`), nor one the base lists unparsed added, each at its head path
where git moved it (review round 2 of 0.4.1). A limit: the two graphs alone are read, so a module that binds a name only
as its code runs, by `globals()`, `exec(`, `sys.modules`, a loop's target or a function's `global`, in place of the
definition removed, is read as breaking an import of it and a use, `m.old()`. One that bound it so before the change too
breaks no import behind it, by the status of the import that asks it (`_Names._left_open`, review round 3 of 0.5.7), but
where it is a package's `__init__.py`, asked by a star alone, or holds an import of the name that broke, and for a
dunder; and so is a use of a name a module passed on and binds so since, an import of it apart in `ambiguous`
(`_Names.maybe`, review round 1 of 0.5.10), but where the module is a package's `__init__.py`: that import is broken all
the same, as the graph says `local` of any import a package may answer, and no more (review round 3 of 0.5.10; none in
the histories of 27 repositories, and the fix is a new field of the stored graph). Of a name a module passed on, these
too are in no list: one the module imports under `TYPE_CHECKING` still, one asked of a module an object holds that the
head resolves nowhere, a patch of one that is itself a module mid.py took through a second (`from api import tools`), a
patch of `"mid.old"` where mid.py itself is gone, `mid.join()` where mid.py dropped a star import from outside the
repository, and `mid.old()` where mid.py's own import of `old` stands and breaks: that import is the break, though where
a `try:` catches it the use raises AttributeError (CPython 3.14). Nor is a bare `old()` whose own file dropped its
import of `old`, or took it through a star of a module that dropped it (NameError: a linter names the first; review
round 1 of 0.5.10). Nor are these, each older than 0.5.10 but the first (review round 2 of 0.5.10, CPython 3.14 and
pytest 9.2): a name taken through a star import of the module that dropped it (`from app import old`, `app.old()`,
app/__init__.py's `from app.mid import *`), one dropped by a module that holds any star import too, one a dropped star
import brought that is a module or a name outside (review round 3), and `pkg.old()`, `old` removed from a module that
package takes by a star; `pkg.sub.old()` once the package imports its submodule `sub` no more, as another import may
still bind it; a call of a function that shares its submodule's name, `from pkg import sub`, once the package passes on
the module alone; a name a class body's import seems to bind at the module's top, as no record says where an import
stands; and a fixture a conftest.py imports no more, its definition standing. Nor is a `with` over an object whose class
lost `__enter__` or `__exit__` and defines `__getattr__`, though Python asks the class alone and raises TypeError
(CPython 3.14; measured on the histories of 27 repositories: of ten classes that lost one, none defined it). Two more:
an import a `try:` around it catches is listed as any other, as no graph says that one does, and so is one under `if
TYPE_CHECKING:`, which Python never runs and a type checker fails on, `Import.type_checking` saying so (review round 2
of 0.5.7), read with the imports its module holds under it.

Since codegraph 0.5.0 (amb #1247, #1249, #1251, #1252, #1248): the head's calls that cannot run what they reach
(`misfits`, `_Fits`), each signed definition's parameters (`Symbol.params`) against the call's arguments
(`Use.arguments`) as CPython 3.14 binds them, and a class created that `ABCMeta` leaves abstract; and the head's imports
of a name their module binds no way (`missing_imports`, status `missing`), one a removed name breaks left to
`broken_imports`. Each what the base did not hold so, paired as a use or an import is. Never guessed: a call may run
several definitions (a diamond's, `super()`'s on two bases, one of several classes' members, a dispatching call's
overrides), and is a misfit only where it fits none, each signed and each what runs; a method is bound as its call's
last name was looked up (`Use.on`, amb #1271: `class` unbound, `object` bound), and where nothing settles that, both
readings are taken (`_bindings`). Checked against CPython 3.14 by tests that run each shape, and on the standard
library's 321,802 calls: 66 misfits, 65 raising TypeError (its tests of it), one a test's `run.print_exception =
fake`, a definition replaced from outside its module, which no graph records (a limit)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Container, Hashable, Iterable, Iterator, Mapping, Sequence, Set
from dataclasses import dataclass
from functools import cache, cached_property
from itertools import chain
from pathlib import PurePosixPath

from .model import (
    _EVERY_CLASS,
    _EVERY_OBJECT,
    _EVERY_TYPE,
    _MAKER_MARKS,
    _STDLIB,
    LOCALS,
    Graph,
    Import,
    Symbol,
    Use,
    _every_module,
    _file_of,
    _owner,
    module_parts,
)
from .uses import BUILTIN


@dataclass(frozen=True, slots=True, order=True)
class BrokenUse:
    """A use the change breaks, or leaves ambiguous: `base` as it was, reaching `lost`, a definition's id or a file's
    path the head holds no more, or `mid.py::old`, a name mid.py passed on and binds no more, its definition standing
    (codegraph 0.5.10); `head` the same use after the change, its own line, reaching nothing in its place."""

    base: Use
    head: Use
    lost: str


@dataclass(frozen=True, slots=True, order=True)
class BrokenImport:
    """An import the change breaks, or leaves ambiguous: `base` as it was, reaching `lost`, written as a `BrokenUse`'s;
    `head` the same import after the change. `from m import old`, `old` renamed, raises ImportError when the module is
    imported, before any use of it runs (amb #1181)."""

    base: Import
    head: Import
    lost: str


@dataclass(frozen=True, slots=True, order=True)
class Misfit:
    """A head call that cannot run what it reaches, which the base did not hold so (codegraph 0.5.0, amb #1247, #1249,
    #1251, #1252): `use`, the head's call; `symbol`, the definition whose signature it misfits, by id (a function, a
    method, a plain class's `__init__` or `__new__`, the class itself where Python makes its `__init__`, and the class
    for an abstract one); `why`, as CPython 3.14's TypeError says it, `too many` (positional arguments), `missing` (a
    required parameter), `unknown keyword`, `twice` (by position and by keyword), `positional-only` (passed by keyword)
    or `abstract` (a class whose methods are left abstract); `name`, the parameter, the keyword or the method left
    abstract, empty for `too many`."""

    use: Use
    symbol: str
    why: str
    name: str


@dataclass(frozen=True, slots=True)
class Delta:
    """`diff`'s answer, each tuple sorted: the definitions `removed` and `added`, by id (one moved is one of each);
    the uses and imports `broken`; those `ambiguous`, uses first, a candidate or the reach gone where Python's answer
    turns on how the code runs, and an import of a name a module's own `__getattr__` may answer, apart; and
    `possibly_broken`, the head's calls no graph resolves named like a removed definition (`Graph.possible_callers`),
    and its uses that lost their definition where a star import, a module's own `__getattr__` or its object's class's
    may answer the name in its place (`_open`, `_After.asked`, `_After.answered`), apart again: leads, never breaks.
    Since codegraph 0.5.0 (amb #1247, #1248): `misfits`, the head's calls whose arguments cannot fit what they run
    (`Misfit`, `_Fits`), and `missing_imports`, the head's imports of a name their module binds no way (status
    `missing`), each the base did not hold so."""

    removed: tuple[Symbol, ...] = ()
    added: tuple[Symbol, ...] = ()
    broken_uses: tuple[BrokenUse, ...] = ()
    broken_imports: tuple[BrokenImport, ...] = ()
    ambiguous: tuple[BrokenUse | BrokenImport, ...] = ()
    possibly_broken: tuple[Use, ...] = ()
    misfits: tuple[Misfit, ...] = ()
    missing_imports: tuple[Import, ...] = ()


def diff(base: Graph, head: Graph, moved: Mapping[str, str] | None = None) -> Delta:
    """What the change from `base` to `head`, two graphs of one repository, does to its code (the module's docstring
    says each list and its rule). `moved` maps each file the change moved from its base path to its head path, as
    git's rename detection gives it: a use or an import there is matched under its head path, and `lost` stays the
    base's id or path. A definition moved is still removed and added, by id. A limit: a base path another file takes at
    the head, which `git diff -M` names no move, is read where `moved` says it went, never as the file there now (review
    round 3 of 0.5.10)."""
    where = dict(moved or {})
    after = _After(base, head, where)
    unread = {where.get(one.path, one.path) for one in base.files if not one.parsed}  # by head path, as `gone`
    removed = tuple(one for one in base.symbols if after.gone(one.id, definition=True))
    added = tuple(one for one in head.symbols if one.id not in base._kinds and one.path not in unread)
    pairs = chain(_paired(base.uses, head.uses, _use_key, where), _reads_called(base.uses, head.uses, where))
    uses, maybe_uses, starred = _judged(pairs, after, BrokenUse)
    taken = list(_paired(base.imports, head.imports, _import_key, where))
    imports, maybe_imports, _ = _judged(taken, after, BrokenImport)
    unbound, answered = _unbound(taken, {one.head: one.lost for one in imports}, after)
    imports, maybe_imports = imports + unbound, maybe_imports + answered
    if gone := [one for one in removed if one.kind == "class" and not after.moved_here(one)]:
        classes = {cls.id: (cls.qualname.rpartition(".")[2], bool(base.open_bases(cls.id))) for cls in gone}
        members = _members(head)
        # one a module stopped passing on is read off that module, never an object (review round 1 of 0.5.10: `mid.W`)
        uses = [one for one in uses if after.dropped(one.base, one.head) or not _on_object(one, classes, members)]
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
        _misfits(base, head, where),
        _missing(base.imports, head.imports, where, {one.head for one in (*imports, *maybe_imports)}),
    )


def _misfits(base: Graph, head: Graph, moved: Mapping[str, str]) -> tuple[Misfit, ...]:
    """The head's calls that cannot run what they reach (`_Fits.misfit`), each but one whose base, paired as a use is
    and by its arguments too (`_call_pair_key`, in line order), was a misfit there too: what the change did not make.
    Paired by its arguments, an unchanged call meets its own base, and one the change inserts or edits meets none of
    its own (review round 1 of 0.5.0: by path, user, name and kind alone, `f(1, 2, 3, 4)` inserted above a base's
    misfit `f(1, 2, 3)` took that one's pair and went untold, and the old call was told). One to one: a call past the
    base's count of its key has no pair, as the base's last would keep it untold (review round 3 of 0.5.0: a second
    `f(1, 2, 3)` beside a base's misfit). The base is read only where the head holds one."""
    after = _Fits(head)
    found = {
        one: Misfit(one, *held) for one in head.uses if (held := after.misfit(one)) is not None and after.first(one)
    }
    if not found:
        return ()
    before = _Fits(base)
    calls = [one for one in base.uses if one.kind == "call"], [one for one in head.uses if one.kind == "call"]
    for was, now in _paired(*calls, _call_pair_key, moved, again=False):
        if now in found and before.misfit(was) is not None:
            del found[now]
    return tuple(sorted(found.values()))


def _missing(
    base: Sequence[Import], head: Sequence[Import], moved: Mapping[str, str], told: Set[Import]
) -> tuple[Import, ...]:
    """The head's imports whose status is `missing` (`from m import name`, m a file here that binds the name no way:
    ImportError) that the base, paired by path, module, name and the name bound (`_paired`), did not hold `missing`:
    one the change adds, or changes to a name the module never binds (amb #1248), one to one, so a second import of it
    past the base's count is the change's too (review round 3 of 0.5.0). One it breaks by removing the name is
    `broken_imports`' (`told`), with what it lost, and not listed twice."""
    paired = {now: was for was, now in _paired(base, head, _import_key, moved, again=False)}
    return tuple(
        one
        for one in head
        if one.status == "missing" and one not in told and (one not in paired or paired[one].status != "missing")
    )


class _After:
    """What `diff` asks of the head, each read once: whether a definition or a file is gone, whether a module binds a
    name it passed on no more, and whether a record reaches nothing in its place."""

    def __init__(self, base: Graph, head: Graph, moved: Mapping[str, str]) -> None:
        self.base = base
        self.head = head
        self.moved = moved
        self.ids = head._kinds
        self.files = {one.path: one for one in head.files}
        self.held = {one.path for one in base.files}
        #: The base path of each file git moved, by its head path.
        self.came = {now: was for was, now in moved.items()}
        #: The modules here each name of a file is bound to by an import that may run and reaches no definition.
        self.targets: dict[tuple[str, str], set[str]] = defaultdict(set)
        #: Those the name is bound to itself, `from pkg import mod` or `import a.b as m`, never `a` of `import a.b`.
        self.whole: dict[tuple[str, str], set[str]] = defaultdict(set)
        for one in head.imports:
            if one.status == "local" and not one.symbol and one.name != "*" and not one.type_checking:
                self.targets[one.path, one.bound].add(one.target)
                if one.name or one.bound != one.module.partition(".")[0] or one.bound == one.module:
                    self.whole[one.path, one.bound].add(one.target)
        #: What `_by_name` and `_imported` answered, each question once.
        self.named: dict[tuple[tuple[str, ...], str, str], str] = {}
        self.imported: dict[tuple[str, str], list[tuple[str, str]]] = {}
        self.open = _open(head)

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

    def lost(self, was: Use | Import) -> str:
        """What a base record reached that the head holds no more, by id or path: its definition, else its file, as an
        import of a name its module only passed on breaks with that module, though the definition stands (codegraph
        0.5.7, adk-review's planted changes, amb #1589: jinja2's `from .runtime import concat`, `runtime.py` removed,
        `concat` in `utils.py`); empty where it holds both, or the record reached neither."""
        if was.status != "local":
            return ""
        if was.symbol and self.gone(was.symbol, definition=True):
            return was.symbol
        return "" if was.target in self.files else was.target

    @cached_property
    def given(self) -> dict[tuple[str, str], set[str]]:
        """The modules each name of a file is taken from by an import that reaches no definition: what it holds is the
        module's own (`from mid import json`), never the module, so `json.loads` asks mid.py for nothing. A module so
        given is asked, by a use that reaches its file: `from api import mid`, then `mid.old()`; and so is app/app.py
        behind `from app import app`, which its path leaves open (`_asked`), where it binds no `app` itself (review
        round 1 of 0.5.10). A limit: no record says which function an import stands in, so one function's `from mid
        import json` keeps another's `import mid as json`, then `json.old()`, out of every list."""
        held: dict[tuple[str, str], set[str]] = defaultdict(set)
        for one in self.head.imports:
            if one.status != "local" or one.symbol or (asked := _asked(one)) is False:
                continue
            if asked or not self.head._binds_not(one.target, one.name):
                held[one.path, one.bound].add(one.target)
        return held

    @cached_property
    def typed(self) -> dict[tuple[str, str], list[Import]]:
        """The imports of the head's modules under `TYPE_CHECKING`, by the file and the name each binds, `*` a star's;
        a function's own, which binds nothing a module's reader sees, none of them."""
        held: dict[tuple[str, str], list[Import]] = defaultdict(list)
        for one in self.head.imports:
            if one.type_checking and not one.lazy:
                held[one.path, one.bound].append(one)
        return held

    def stopped(self, module: str, name: str) -> str:
        """The name the base's `module` passed on, written as a definition of it would be (`mid.py::old`), where the
        module binds it no way since the change (`_binds_not`), whatever stands behind it: a definition still there, a
        module, or a name outside the repository; else empty. Empty too where the module imports it for a type checker
        still, as a package that gives its names lazily does, from a module object of its own no graph reads: celery's
        `from celery import uuid` ran on (its ceb5f96558, 24 imports read as broken), a limit where none is given. A
        limit too: a module that binds it as its code runs alone since the change, its import moved into a function
        that declares it `global`, is read as binding it no way, as for a definition removed (review round 1 of
        0.5.10; none in the histories measured)."""
        here = _read_as(module, self.moved, self.files)
        given = not self.typed.keys().isdisjoint({(here, name), (here, "*")})
        return f"{module}::{name}" if self.head._binds_not(here, name) and not given else ""

    def dropped(self, was: Use, now: Use) -> str:
        """What `stopped` says of the name a use asks a module for, the module only passing it on: `mid.old()`, or a
        patch of `"mid.old"`, once mid.py imports `old` no more (codegraph 0.5.10, CPython 3.14: AttributeError;
        measured on the histories of 27 repositories: two commits took an import out of a module whose tests patch the
        name there, one of them mended after months). It asks a module for the part of its name after those that name
        the module (`_at`): `mid.json.loads` asks for `json`. A name the module defined itself is `lost`'s, and one
        an import binds, `old()` of `from mid import old`, that import's (`_unbound`)."""
        if was.status != "local" or now.status not in ("local", "unresolved") or now.symbol:
            return ""
        parts = tuple(now.name.split("."))
        if now.target in self.given.get((now.path, parts[0]), ()):
            return ""
        if now.status == "local":
            module = _read_as(now.target, self.came, self.held)
            return self._at(was, now, module, now.target, parts)
        if now.kind == "read" and (stopped := self._by_name(was, now, parts)):
            return stopped
        asked = (self._at(was, now, module, target, parts) for module, target in self._imported(now.path, parts[0]))
        return next(filter(None, asked), "")

    def _at(self, was: Use, now: Use, module: str, target: str, parts: tuple[str, ...]) -> str:
        """What `stopped` says of the part of a use's name after those that name the head's module `target`, or, where
        none does (`api.m`), of the first the base's `module` passed on. The second part where an import binds the first
        to the module itself, as `app.app` after `from app import app` asks app/app.py for `app` (review round 3 of
        0.5.10: in no list); else after the parts that name it (`_naming`). Where neither says, only where the base's
        use reached something past the module: `pkg.conn`, `import client as conn` in pkg/__init__.py, names client.py
        and asks it for nothing, though client.py drops a `conn` of its own (review round 3 of 0.5.10, CPython 3.14: it
        ran, and was broken). A limit: `api.m.json`, a name outside, api.py calling mid.py `m`, is in no list."""
        if not module or not any(self._passed(was, now, module, name) for name in parts[1:]):
            return ""
        first = now.path, parts[0]
        whole = target in self.whole.get(first, ())
        places = (1,) if whole else _naming(target, parts, self.targets.get(first, frozenset()))
        if not places and (was.symbol or was.target != module):
            places = tuple(range(1, len(parts)))
        passed = (parts[at] for at in places if at < len(parts) and self._passed(was, now, module, parts[at]))
        return self.stopped(module, name) if (name := next(passed, "")) else ""

    def _by_name(self, was: Use, now: Use, parts: tuple[str, ...]) -> str:
        """What `stopped` says of a read that reaches nothing, a patch's target, of each of the base's modules whose
        dotted name its first parts are, from whatever root, `mid.old` naming mid.py before app/mid.py. Never of a
        call: `service.old()` on a parameter beside a service.py that dropped `old` was read as broken (review round 1
        of 0.5.10). Asked once a name and a reach, and of the modules that import the name alone: 2,000 reads of
        `box.os` on objects, beside as many modules `box` that import `os`, took 18 s (review round 2 of 0.5.10,
        measured), and 2,000 of as many names there 3.6 s (review round 3)."""
        asked = parts, was.symbol, was.target
        if asked not in self.named:
            top = was.symbol.rpartition("::")[2].partition(".")[0]
            held = (
                (one, parts[at])
                for at in range(1, len(parts))
                for one in self._importers(parts[:at], parts[at], star=parts[at] == top)
                if self._passed(was, now, one, parts[at])
            )
            self.named[asked] = next(filter(None, (self.stopped(one, name) for one, name in held)), "")
        return self.named[asked]

    def _importers(self, module: tuple[str, ...], name: str, *, star: bool) -> list[str]:
        """The base's files a dotted name `module` may be, whose top imports `name`, or, with `star`, a star, the one
        nearest its root first."""
        held = self.passers.get(name, frozenset()) | (self.passers.get("*", frozenset()) if star else frozenset())
        named = self.base._answering.get(module, ()) if held else ()
        return sorted((one for one in named if one in held), key=lambda one: len(module_parts(one)))

    @cached_property
    def passers(self) -> dict[str, frozenset[str]]:
        """The base's files whose top imports each name, `*` a star."""
        held: dict[str, set[str]] = defaultdict(set)
        for path, name in self.base._bound_at_top:
            held[name].add(path)
        return {name: frozenset(paths) for name, paths in held.items()}

    def _imported(self, path: str, name: str) -> list[tuple[str, str]]:
        """The base's and the head's file of each module an import binds a file's `name` to, by path. A limit: where two
        functions of one file patch two modules under one name and both dropped it, each use's `lost` says the first,
        as no record says which function an import stands in."""
        if (path, name) not in self.imported:
            held = ((_read_as(one, self.came, self.held), one) for one in sorted(self.targets.get((path, name), ())))
            self.imported[path, name] = [one for one in held if one[0]]
        return self.imported[path, name]

    def _passed(self, was: Use, now: Use, module: str, name: str) -> bool:
        """Whether the base's `module` passed on the `name` the base's use read: by a star, where the use reached the
        definition of that name at a module's top, or a member of it; else by an import of it, reaching what the use
        did, where the head's reaches nothing: `service.old` on an object beside a service.py is another `old`. One
        whose head stops at the module did. A limit: a name that is itself a module taken through a second (`from api
        import tools`) is not told so."""
        path, _, qualname = was.symbol.rpartition("::")
        if (module, "*") in self.base._bound_at_top and name == qualname.partition(".")[0]:
            return True
        reached = path or was.target
        return any(
            now.status == "local"
            or (f"{was.symbol}.".startswith(f"{one.symbol}.") if one.symbol else reached == (one.target or module))
            for one in self.gave(module, name)
        )

    def gave(self, module: str, name: str) -> list[Import]:
        """The base's imports at `module`'s top that bound `name` to something a graph knows. Never one that asks the
        module itself, a package's `from . import _core` whose `_core` no file listed is: a compiled or a generated
        submodule answers each import of it with that line gone too (review round 1 of 0.5.10, CPython 3.14: `from pkg
        import _core` was read as broken), as `link._may_bind` weighs for an import `missing`. Nor one whose module
        binds the name no way: it failed before the change (review round 2 of 0.5.10: a `try:` around `from core
        import nope`, taken out of mid.py, broke the same `try:` behind it, which runs)."""
        held = self.base._bound_at_top.get((module, name), ())
        return [
            one for one in held if one.symbol or one.status in ("external", "ambiguous") or self._found(module, one)
        ]

    def _found(self, module: str, one: Import) -> bool:
        """Whether an import of the base's `module` that reaches a file, no definition, gave the name something."""
        if one.status != "local" or one.target == module:
            return False
        return not (_asked(one) and self.base._binds_not(one.target, one.name))

    def nothing(self, now: Use | Import, lost: str, *, definition: bool) -> bool:
        """Whether the head's record reaches nothing in place of `lost`: nowhere; outside the repository, for an
        import alone: a use outside is bound by an import of a module outside, which raises where the module lacks the
        name, or is a member a base outside may define, the graph reading it so where a base of the object's class is
        outside (`link._Uses._object`: a renamed override of Django's `Model.save` leaves `self.save()` running the
        base's), and Python may run either (amb #1204); or, a use, only the module `lost` was looked up in, which binds
        its name no way (`_binds_not`), a record `missing` among them (codegraph 0.5.0); an import of a name a module
        here binds no way is `_unbound`'s to weigh. An import outside, where a local copy answered it, reaches nothing
        where no module of the standard library answers it (`_standard`): the library's runs (review round 3 of 0.4.1,
        CPython 3.14: `import json`, a local json.py deleted). A limit: an install of the same name may answer another
        (a vendored copy deleted for the installed package), and diff does not read what is installed, so it is broken,
        as a local module renamed or deleted that an importer still names raises ModuleNotFoundError where none is; and
        a name the library's module lacks, or a module the platform does not build (`winreg`), raises and is missed.
        Another: a package whose `__init__.py` alone goes, its folder's other files kept, is a namespace package, so
        `import pkg`, `from pkg import *` and `from pkg import folder` run and are listed all the same, where what the
        file bound is what is lost (adk-review, amb #1618; measured for 0.5.7: none in the histories of 54 repositories,
        whose folder stayed at 10 of 872 such deletions)."""
        if now.status == "unresolved":
            return True
        if isinstance(now, Import):
            return now.status == "external" and not _standard(now)
        held = now.status in ("local", "missing") and not now.symbol
        return held and self._binds_not(now.target, lost, definition=definition)

    def verdict(self, was: Use | Import, now: Use | Import, lost: str, *, definition: bool) -> str:
        """Where the head's record goes, its base having reached `lost`, gone: nowhere (`""`) where it may reach
        something in its place (`nothing`); else a lead (`"lead"`), a use alone, where the name may be bound after all,
        by a module's `__getattr__` (`asked`), by its object's class's (`answered`), by a star import (`starred`) or by
        the patch the use may be (`made`); else `"broken"`."""
        if not self.nothing(now, lost, definition=definition):
            return ""
        if isinstance(was, Import) or isinstance(now, Import):
            return "broken"
        may = self.asked(now, lost, definition=definition) or self.starred(now, lost, definition=definition)
        return "lead" if may or self.answered(was, now, lost) or self.made(now) else "broken"

    def answered(self, was: Use, now: Use, lost: str) -> bool:
        """Whether the class that lost the member `lost`, at its head path, may answer it on an object as the code runs,
        by a `__getattr__` or `__getattribute__` here, its own or a base's (`Graph._late`): what that returns is not
        read, and it may raise (codegraph 0.5.9, adk-review, amb #1703; measured on the histories of 27 repositories:
        two commits, one of them werkzeug's 0bdf9bac, whose `__getattr__` took the place of properties, each use of
        which still ran). Python asks it for an object's attribute alone (CPython 3.14), so one read through the class
        stays broken, by the base's `on`, a call's, or by what the file binds the name before the member's to
        (`_a_class`), a patch's (`patch.object(Client, "old")`), and so do `super().old()` and a bare name in the
        class's body. Limits: a read through a variable that holds the class, a class method's `cls` or a parameter
        declared `type[Client]` is a lead, as no record says it is the class; a `__getattr__` a subclass alone defines,
        or a metaclass here, which answers `Client.old`, is not weighed, so a use it answers is broken (adk-review's
        made-up uses, amb #1710); and one that stands under `TYPE_CHECKING` alone, which Python never runs, is read as
        answering, a lead (amb #1721: pytest's and pluggy's are the three found in the packages measured, each on a
        class that fills its objects as it runs). And whether `object` answers it, on the class and by `super()` too: a
        class still there that drops its `__init__` or `__repr__` runs `object`'s, which may take other arguments, so
        each use of it is a lead (review round 2 of 0.5.10, CPython 3.14: `super().__init__()` ran, and was broken;
        measured: 63 of 13,302 commits drop one, none of whose uses was read as broken); and `type`, on the class
        alone, `Kind.mro()` (review round 3 of 0.5.10)."""
        path, _, qualname = _owner(lost).rpartition("::")
        cls = f"{self.moved.get(path, path)}::{qualname}"
        parts, name = tuple(now.name.split(".")), lost.rpartition(".")[2]
        if name not in parts[1:]:
            return False
        holder = parts[: parts.index(name, 1)]
        whole = was.on == "class" or (was.on != "object" and self._a_class(now.path, holder))
        python = name in (_EVERY_TYPE if whole else _EVERY_OBJECT)
        if python and self.ids.get(cls) == "class" and f"{cls}.{name}" not in self.ids:
            return True
        return not whole and holder[-1] != "super()" and self.head._late(cls)

    @cached_property
    def classes(self) -> set[tuple[str, str]]:
        """Each name a file has for a class at the head: a class it defines, or one an import of it binds, by whatever
        name, `from m import Client as C` (adk-review, amb #1721)."""
        held = {(one.path, one.qualname) for one in self.head.symbols if one.kind == "class"}
        return held | {(one.path, one.bound) for one in self.head.imports if self.ids.get(one.symbol) == "class"}

    def _a_class(self, path: str, holder: tuple[str, ...]) -> bool:
        """Whether the dotted name `holder` is a class where the file `path` writes it: a name it has for one, or a
        class's name after a module's or a class's (`m.Client`, a patch's text among them). Never an object's attribute
        or a variable that is only named as a class is, somewhere (review round 1 of 0.5.10: `client.old()` beside
        another file's `class client`, and `self.User.old()`, read as broken where `__getattr__` answered). A limit: a
        parameter or a local named as a class of its own file is read as that class, `User = user.User()`, then
        `User.old`, as no record says what a function binds (review round 2 of 0.5.10; a call's `on` does)."""
        if (path, ".".join(holder)) in self.classes:
            return True
        within = (path, holder[0]) in self.classes or (path, holder[0]) in self.targets
        within = within or any(holder[:at] in self.head._answering for at in range(1, len(holder)))
        return within and len(holder) > 1 and holder[-1] in self.class_names

    @cached_property
    def class_names(self) -> set[str]:
        return {name.rpartition(".")[2] for _path, name in self.classes}

    @staticmethod
    def made(now: Use) -> bool:
        """Whether a use that reaches nothing may be a patch that makes the name it lost: `mock.patch("lib.open")`
        creates a builtin's name on a module that lacks it (CPython 3.14), and `hasattr(lib, "open")` answers False.
        A graph keeps each as the read it is, as it keeps `lib.open` and `monkeypatch.setattr("lib.open", v)`, which
        raise, so none is broken, a limit for those two (review round 2 of 0.5.7: once lib.py defined its own `open` no
        more, each patch of it was). Never a call, a bare `open`, which an
        import that fails bound, nor an object's member, `repo.filter`, `unresolved`, which no patch makes."""
        _, dotted, name = now.name.rpartition(".")
        return now.kind == "read" and now.status == "local" and bool(dotted) and name in BUILTIN

    def asked(self, now: Use, lost: str, *, definition: bool) -> bool:
        """Whether the head's use, reaching nothing, reads its name from outside the module `lost` was looked up in, at
        its head path (`_forms`), which holds its own `__getattr__` (`late`): Python asks it for a name the module
        binds no way, read as the module's attribute, `m.old()`, the use reaching only the module, or through an import
        of it, `old()`, the use unresolved and its first written name one an import that may run binds to the module.
        What it returns is not read, so the name may be bound; an import of the name itself is weighed by `_unbound`. A
        name read inside the module never asks it, a bare `old()` (NameError), nor an object's attribute, `self.go()`
        (AttributeError): broken (review round 3 of 0.4.1, CPython 3.14)."""
        held = _looked_up_in(lost, definition=definition)
        if held is None:
            return False
        modules = {one for one in self._forms(held[0]) if self.late(one)}
        if now.status == "local":
            return now.target in modules
        read = now.name.partition(".")[0]
        return not modules.isdisjoint(self.targets.get((now.path, read), ()))

    def binding(self, module: str, name: str) -> list[Import]:
        """The imports that may bind `name` at a module's top as it runs: each of the name, and each star import."""
        held = self.head._bound_at_top
        return [*held.get((module, name), ()), *held.get((module, "*"), ())]

    def answers(self, module: str, name: str) -> bool:
        """Whether a module holds `name` by no import, or may, as it was not read: a definition of it, a name Python
        gives every module, or a package's submodule or folder, which Python tries once the package's own code binds no
        such name."""
        if _every_module(module, name) or module not in self.head._parsed or f"{module}::{name}" in self.ids:
            return True
        held = PurePosixPath(module)
        if held.stem != "__init__":
            return False
        inside = str(held.parent / name)
        return inside in self.head._folders or not self.files.keys().isdisjoint((f"{inside}.py", f"{inside}.pyi"))

    def late(self, module: str) -> bool:
        """Whether a module's own `__getattr__` (PEP 562), defined or imported, may answer a name it does not bind."""
        return f"{module}::__getattr__" in self.ids or (module, "__getattr__") in self.head._bound_at_top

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

    def starred(self, now: Use, lost: str, *, definition: bool) -> bool:
        """Whether the head's use, reaching nothing, is in a file where a star import may bind any name (`_open`), and
        its written name starts with the name of the module's top `lost` was bound by, the first part of a definition's
        qualified name (`join`, `Box.make`): looked up there, it may be that module's, so a lead, never a break. A star
        binds names at the module's top alone, never an object's attribute: `self.go()`, `go` renamed, raises
        AttributeError as it does without one, and stays broken (review round 2 of 0.4.1, CPython 3.14). A limit: a
        class body's name, looked up in the class and then at the module's top, is broken where the star may bind it.
        A class a function made (`outer.<locals>.Local.n`) is bound by its
        name in the function, which no star binds: only once the head's function binds it no more is the name read at
        the module's top (`_at_top`; codegraph 0.5.0, item 5, CPython 3.14)."""
        if now.status != "unresolved" or now.path not in self.open:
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
        `__init__.py`, as it stands at the head (`_forms`), and binds its name no way (`Graph._binds_not`)."""
        held = _looked_up_in(lost, definition=definition)
        return held is not None and module in self._forms(held[0]) and self.head._binds_not(module, held[1])

    def _forms(self, module: str) -> set[str]:
        """The files that may be at the head the module a base file was: that file, or where git moved it, each as a
        module and as a package, `models.py` split into `models/__init__.py`, one module to Python (adk-review's
        finding, amb #1625: a name the new package forgot to pass on went unnamed)."""
        held = {module, self.moved.get(module, module)}
        return held | {_other_form(one) for one in held}


def _other_form(path: str) -> str:
    """The path of the same module as a package, or of the package as a module: `a/b.py`, `a/b/__init__.py`."""
    held = PurePosixPath(path)
    return f"{held.parent}.py" if held.stem == "__init__" else str(held.with_suffix("") / "__init__.py")


def _naming(target: str, parts: tuple[str, ...], bound: Set[str]) -> tuple[int, ...]:
    """The place of the part a dotted name asks the head's module `target` for, after those that name the module, where
    imports bind its first part to the modules `bound`: the most of its first parts that end the module's own dotted
    name, `app.util.retry.time` asking app/util/retry.py for `time`, never for the `util` it drops (review round 1 of
    0.5.10, CPython 3.14: a use that ran was read as broken), one alone only where no import binds it to another module
    (`import pkg as http`, then `http.http`); else after the module's last name, reached through another module
    (aiohttp's patch of `aiohttp.client_reqrep.http`, its commit 549e6a461a: asked for the `http` it passes on, it was
    read as broken); else none, as no part names it."""
    own = module_parts(target)
    least = 1 if target in bound or not bound else 2
    if named := next((at for at in range(min(len(own), len(parts)), least - 1, -1) if own[-at:] == parts[:at]), 0):
        return (named,)
    return (parts.index(own[-1], 1) + 1,) if own and own[-1] in parts[1:] else ()


def _read_as(path: str, moved: Mapping[str, str], files: Container[str]) -> str:
    """The file, among one side's `files`, Python reads as the module the other side's file `path` is: where git moved
    it (`moved`), a package's `__init__.py` before a module file of its name (CPython 3.14: `models/__init__.py` beside
    models.py), one module by either (`_other_form`); empty where that side holds neither."""
    here = moved.get(path, path)
    forms = sorted((here, _other_form(here)), key=lambda one: PurePosixPath(one).stem != "__init__")
    return next((one for one in forms if one in files), "")


def _standard(one: Import) -> bool:
    """Whether an import outside the repository names the standard library's module: its top name is one
    (`sys.stdlib_module_names`, the same on every platform), and no package here is on its way, which would shadow it,
    `email/__init__.py` making `email.custom` a submodule of that folder alone."""
    return not one.packages and one.module.partition(".")[0] in _STDLIB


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
    return frozenset(one.qualname.rpartition(".")[2] for held in head._class_members.values() for one in held)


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


def _use_key(one: Use, path: str) -> Hashable:
    return path, one.user, one.name, one.kind


def _call_pair_key(one: Use, path: str) -> Hashable:
    return path, one.user, one.name, one.kind, one.arguments


def _call_key(one: Use) -> Hashable:
    """A call site, its records each a definition it may run: its path, user, line, name, arguments and last line."""
    return one.path, one.user, one.line, one.name, one.arguments, one.last


def _written_key(one: Use, path: str) -> Hashable:
    return path, one.user, one.name


#: The kinds of use a read past a definition is written beside: what the graph makes of `x.y.z()` and `@x.y.z`.
_CALLED = frozenset({"call", "decorator"})


def _import_key(one: Import, path: str) -> Hashable:
    return path, one.module, one.name, one.bound


def _paired[R: (Use, Import)](
    base: Sequence[R],
    head: Sequence[R],
    key: Callable[[R, str], Hashable],
    moved: Mapping[str, str],
    *,
    again: bool = True,
) -> Iterator[tuple[R, R]]:
    """Each head record with the base's of its key, a base record's path read at its head path where the change moved
    its file: in line order, as a graph sorts each by its path and its line before the rest (a use by its user first),
    one past the base's count with the base's last, where its pair tells what it broke; with `again` False, none past
    the count, where a pair would keep it untold (`_misfits`, `_missing`)."""
    held: dict[Hashable, list[R]] = defaultdict(list)
    for one in base:
        held[key(one, moved.get(one.path, one.path))].append(one)
    yield from _in_line_order(held, ((key(one, one.path), one) for one in head), again=again)


def _in_line_order[R: (Use, Import)](
    waiting: Mapping[Hashable, list[R]], heads: Iterable[tuple[Hashable, R]], *, again: bool = True
) -> Iterator[tuple[R, R]]:
    """Each head record with a base record waiting under its key (`_paired`, `_reads_called`), in line order: a key's
    first head record with its first base record, and so on, one past the base's count with the base's last, or with
    `again` False, with none."""
    seen: dict[Hashable, int] = defaultdict(int)
    for at, one in heads:
        if (those := waiting.get(at)) and (again or seen[at] < len(those)):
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
    yield from _in_line_order(
        waiting, (((one.path, one.user, name), one) for one in head for name in _written_past(one))
    )


def _written_past(one: Use) -> list[str]:
    """The names a base read pairs a head use by (`_reads_called`): a call's or a decorator's own, and each name it is
    written past, `self.writer` and `self` of `self.writer.run`; a read's, each it is written past."""
    if one.kind not in _CALLED and one.kind != "read":
        return []
    parts = one.name.split(".")
    past = [".".join(parts[:cut]) for cut in range(len(parts) - 1, 0, -1)]
    return [one.name, *past] if one.kind in _CALLED else past


def _unbound(
    pairs: Iterable[tuple[Import, Import]], told: Mapping[Import, str], after: _After
) -> tuple[list[BrokenImport], list[BrokenImport]]:
    """The head's imports of a name the module they ask binds no way since the change, and apart, those a module's own
    `__getattr__` may answer: Python runs the module, looks for the name in it, then raises ImportError (CPython 3.14).
    `lost` is what the base reached, gone, whatever modules passed it on, and dropped with them or not (`core.py` and
    `pkg/__init__.py` both lose `old`); else what an import that alone bound the name there lost (`told`, by head
    record: jinja2's `from .runtime import concat`, `runtime.py` removed, `concat` in `utils.py`), so an import behind
    a broken one is broken with it (codegraph 0.5.7, adk-review's planted changes, amb #1589; one rule for both since
    review round 1 of 0.5.7, where a name was asked of the module `lost` stood in, never of the one the import names).
    One under `TYPE_CHECKING`, which Python never runs, is a type checker's, which reads the imports under it in the
    module asked too (`_Names.typed`, review round 3 of 0.5.7). Where the module only stopped passing the name on, the
    definition standing, `lost` is the name as the module's own (`_After.stopped`, codegraph 0.5.10: such an import was
    in `missing_imports`, one of a package's `__init__.py` and one behind either in no list), apart too where the module
    may bind it as its code runs (`_Names.maybe`). A limit: a star import is
    read as passing on any name, one that starts with `_` too, which it leaves out unless an `__all__` lists it."""
    asking: dict[Import, tuple[Import, bool]] = {}  # each head import once, the first pair's
    for was, now in pairs:
        asks = now.status in ("local", "missing") and not now.symbol and now.name != "*"
        if asks and was.status == "local" and _asks(now, was):
            # with whether the base read what the name was, a module it may be the submodule of among them
            found = bool(was.symbol) or not _asked(was) or bool(after.gave(was.target, was.name))
            asking.setdefault(now, (was, found))
    gone = {
        now: lost
        for now, (was, found) in asking.items()
        if found and (lost := after.lost(was) or after.stopped(was.target, now.name))
    }
    ran, typed = (_Names(asking, told, gone, after, typed=typed) for typed in (False, True))
    broken, answered = [], []
    for now, (was, found) in asking.items():
        asked, names = (now.target, now.name), typed if now.type_checking else ran
        if asked in names.bound or (asked in names.starred and not found):
            continue
        if lost := gone.get(now) or names.lost.get(asked, ""):
            (answered if asked in names.late else broken).append(BrokenImport(was, now, lost))
    return broken, answered


class _Names:
    """What the head's modules bind the names asked of them by, each a module and a name, through every import that
    binds it there and every star import, each asking its own module in turn: read once each, with an explicit stack,
    then each mark passed back to whoever asked, so a chain of modules costs its length (review round 1 of 0.5.7:
    walked from each import anew, 2,000 modules each passing on the one before's name took 15 s, measured). `bound`,
    the names something may bind: a definition, a package's submodule or folder, a file not read, an import that reaches
    a definition, a module or a file outside, or the module's code as it runs (`open`). `lost`, what an import that
    bound the name lost, broken before (`told`) or one that asks for what is gone (`gone`). `starred`, those a star of
    `told` may have bound, which says so only of a name the base found: what a loop binds, or `__name__`, was never the
    star's (CPython 3.14). `late`, those a module's
    `__getattr__` may answer, one whose own import of the name breaks among them: it runs where a `try:` catches that
    import, which no graph says (review round 2 of 0.5.7), and raises itself where none does; and those the base passed
    on, their definition standing, that the module may bind only as its code runs since (`maybe`, by `_left_open`): an
    import moved into a function that declares the name `global` (review round 1 of 0.5.10). `from . import sub` asks
    its own package, which asks itself: nothing binds it. `typed`, as a type checker reads them for the imports under
    `TYPE_CHECKING`, every import under it among those that bind a name."""

    def __init__(
        self,
        asking: Mapping[Import, tuple[Import, bool]],
        told: Mapping[Import, str],
        gone: Mapping[Import, str],
        after: _After,
        *,
        typed: bool,
    ) -> None:
        self.asking, self.told, self.gone, self.after = asking, told, gone, after
        self.typed = after.typed if typed else {}
        self.askers: dict[tuple[str, str], list[tuple[str, str]]] = {}
        self.bound: dict[tuple[str, str], str] = {}
        self.lost: dict[tuple[str, str], str] = {}
        self.starred: dict[tuple[str, str], str] = {}
        self.late: dict[tuple[str, str], str] = {}
        self.open = {(one.target, one.name) for one in after.head.imports if self._left_open(one)}
        found = {(one.target, one.name): after.lost(was) for one, (was, found) in asking.items() if found}
        self.maybe = {one for one in self.open & found.keys() if not found[one]}
        self.open -= found.keys()
        stack = list(dict.fromkeys((one.target, one.name) for one in asking if one.type_checking == typed))
        self.askers.update((one, []) for one in stack)
        while stack:
            stack += self._ask(stack.pop())
        for held in (self.bound, self.lost, self.starred, self.late):
            self._pass_back(held)

    def _left_open(self, one: Import) -> bool:
        """Whether `link`, which reads each file's facts, says that the module an import asked for a name may bind it
        only as its code runs, a loop's or `globals()["old"] = 1`'s: `local` and no definition, where a module that
        binds it no way gives `missing` (`link._may_bind`; review round 3 of 0.5.7: `try: from core import old`,
        `except ImportError: from k import old`, `k.py` binding it so, broke each import behind it). Never a name the
        base found there: a module that only names `sys.modules` is `local` too, and each import of what it lost would
        go unsaid (18 of the breaks planted in nine packages, measured). Never of a package's `__init__.py`, a stub, a
        dunder or an import under `TYPE_CHECKING`, which are `local` whatever they bind, a limit."""
        if one.status != "local" or one.symbol or one.type_checking or one.name in ("", "*"):
            return False
        whatever = one.target.endswith(("__init__.py", ".pyi")) or one.name.startswith("__")
        return not whatever and bool(_asked(one))

    def _ask(self, asked: tuple[str, str]) -> list[tuple[str, str]]:
        """What binds one name, noted; the names it rests on not asked before."""
        module, name = asked
        held = [*self.after.binding(module, name), *self.typed.get(asked, ()), *self.typed.get((module, "*"), ())]
        if self.after.late(module) or (asked in self.maybe and not held):
            self.late[asked] = module
        elif not held and asked in self.open:
            self.bound[asked] = module
        if self.after.answers(module, name):
            self.bound[asked] = module
            return []
        fresh = []
        for one in held:
            if one in self.told:
                self.lost.setdefault(asked, self.told[one])
                if one.name == "*":
                    self.starred[asked] = module
                continue
            if one.symbol or one.status not in ("local", "missing") or not (one in self.asking or _asked(one)):
                self.bound[asked] = module
                continue
            if one in self.gone:
                self.lost.setdefault(asked, self.gone[one])
            rests = one.target, name if one.name == "*" else one.name
            if rests not in self.askers:
                self.askers[rests] = []
                fresh.append(rests)
            self.askers[rests].append(asked)
        return fresh

    def _pass_back(self, held: dict[tuple[str, str], str]) -> None:
        """Each name's mark given to every name that rests on it, however far, one marked already keeping its own."""
        stack = list(held)
        while stack:
            one = stack.pop()
            for asker in self.askers[one]:
                if asker not in held:
                    held[asker] = held[one]
                    stack.append(asker)


def _asked(one: Import) -> bool | None:
    """Whether an import of a name, or a star import, reached the file of the module it names, asked for the name,
    never that package's submodule of the name nor a module the name was bound to: `from pkg import mod` reaches
    `pkg/mod.py`, which is asked for nothing (review round 1 of 0.5.7: it was asked for `mod`). An absolute import whose
    names repeat, `from x import x` reaching `x/x.py`, may be either by its path (review round 2 of 0.5.7: a module or
    a package in a folder of its name, `tab/tab/__init__.py`, was never asked): None."""
    if not one.name:
        return False
    written = one.module.lstrip(".")
    level, parts = len(one.module) - len(written), tuple(written.split(".")) if written else ()
    held = module_parts(one.target)
    if level:
        above = PurePosixPath(one.path).parents
        return level <= len(above) and held == (*above[level - 1].parts, *parts)
    asked = len(held) - len(parts)
    if held[asked:] != parts or held[asked - 1 :] != (*parts, one.name):
        return held[asked:] == parts
    return None


def _asks(now: Import, was: Import) -> bool:
    """Whether the head's import asked the module it reached for the name (`_asked`). Where its path leaves that open,
    only where the base's record `was` left it open too and found the name in the module: both run from one folder. Else
    it may be the submodule, never guessed: `x` a namespace package once `x/__init__.py` alone is gone, or once `x.py`
    became `x/x.py`."""
    if (asked := _asked(now)) is None:
        return bool(was.symbol) and _asked(was) is None
    return asked


def _judged[R: (Use, Import), B: (BrokenUse, BrokenImport)](
    pairs: Iterable[tuple[R, R]], after: _After, make: Callable[[R, R, str], B]
) -> tuple[list[B], list[B], list[R]]:
    """The broken records among `pairs`, each head record once, the first pair's, and apart, the ambiguous: a base
    `ambiguous` with a candidate gone, once a candidate, and a base reaching `lost`, gone, whose head is `ambiguous`;
    and the head's uses whose name something else may bind in place of `lost`, leads (`_After.verdict`). An import of a
    name a module here binds no way is `_unbound`'s. An annotation Python never evaluates is none of them
    (`_After.unevaluated`)."""
    broken: list[B] = []
    ambiguous: list[B] = []
    leads: list[R] = []
    told: set[R] = set()
    for was, now in pairs:
        if (now.symbol and now.status == "local" and was.status != "ambiguous") or after.unevaluated(now):
            continue  # most reach a definition still there: nothing of theirs is broken
        if was.status == "ambiguous":  # a candidate is a file the head lists, else a definition's id (codegraph 0.5.0)
            gone = [one for one in was.candidates if after.gone(one, definition=one not in after.files)]
            ambiguous += [make(was, now, one) for one in gone]
            continue
        dropped = after.dropped(was, now) if isinstance(was, Use) and isinstance(now, Use) else ""
        if not (lost := after.lost(was) or dropped):
            continue
        # The module a use reads the name through is asked for it as for a definition of its own.
        asked = dropped or lost
        if now.status == "ambiguous":
            ambiguous.append(make(was, now, lost))
        elif now not in told and (verdict := after.verdict(was, now, asked, definition=asked != was.target)):
            told.add(now)
            if verdict == "lead":
                leads.append(now)
            else:
                broken.append(make(was, now, lost))
    return broken, ambiguous, leads


# Calls that cannot fit what they run (codegraph 0.5.0, amb #1247, #1249, #1251, #1252)

#: The methods Python binds to the class however they are called, as a class method (its data model, CPython 3.14).
_CLASS_BOUND = frozenset({"__init_subclass__", "__class_getitem__"})
#: The method Python never binds, a static method: `__new__`, which a class's creation passes the class.
_STATIC = "__new__"
_ABC, _ABCMETA = "abc.ABC", "abc.ABCMeta"
#: The standard library's metaclasses, by their full names as `Graph.open_bases` gives them (`_Fits._on_metaclass`).
_METACLASSES = frozenset({"type", "builtins.type", "abc.ABCMeta", "enum.EnumType", "enum.EnumMeta"})


@dataclass(frozen=True, slots=True)
class _Signature:
    """A signature as `Symbol.params` writes it, read as CPython binds a call to it: `positional`, each parameter taken
    by position, and whether it has a default, the first `only` of them by position alone; `rest` where `*args` takes
    more; `keyword`, those taken by name alone; `extra` where `**kwargs` takes any other name."""

    positional: tuple[tuple[str, bool], ...]
    only: int
    rest: bool
    keyword: tuple[tuple[str, bool], ...]
    extra: bool


@cache
def _signature(params: tuple[str, ...]) -> _Signature:
    """`params` read once each, as many definitions share a signature (`self`, `self, x`)."""
    positional: list[tuple[str, bool]] = []
    keyword: list[tuple[str, bool]] = []
    only, rest, extra, starred = 0, False, False, False
    for one in params:
        if one == "/":
            only = len(positional)
        elif one.startswith("**"):
            extra = True
        elif one.startswith("*"):
            starred, rest = True, one != "*"
        else:
            (keyword if starred else positional).append((one.removesuffix("="), one.endswith("=")))
    return _Signature(tuple(positional), only, rest, tuple(keyword), extra)


def _misfit_of(params: tuple[str, ...], arguments: tuple[str, ...], bound: bool) -> tuple[str, str] | None:
    """Why a call's `arguments` (`Use.arguments`, none `*` or `**`) cannot fit `params`, with the parameter or keyword
    it names, or None where they fit; `bound` where Python passes the object or the class first. In CPython 3.14's
    order (`initialize_locals`), each checked by a call that raises TypeError: the keywords in the order written, then
    too many positional arguments, then the first required parameter not passed, by position before by name alone."""
    held = _signature(params)
    given = arguments.count("") + bound
    named = [one for one in arguments if one]
    if (found := _keywords(held, named, given)) is not None:
        return found
    if given > len(held.positional) and not held.rest:
        return "too many", ""
    filled = {name for name, _default in held.positional[:given]}
    filled |= set(named) & {name for name, _default in (*held.positional[held.only :], *held.keyword)}
    return next(
        (
            ("missing", name)
            for name, default in (*held.positional, *held.keyword)
            if not default and name not in filled
        ),
        None,
    )


def _bindings(one: Symbol, use: Use) -> tuple[bool, ...]:
    """Whether Python passes the object or the class first, for each reading of the call (CPython 3.14): a function, a
    static method and `__new__`, never; a class method, `__init_subclass__` and `__class_getitem__`, always; any other
    method as its call's last name was looked up (`Use.on`, amb #1271): on an object, bound, on a class (`C.m(obj, x)`),
    not. Where it says neither, a bare name is a class body's own function, as defined, and any other is read both
    ways: a parameter's member whose method's decorator is not read, a class's or an object's alike."""
    if one.kind == "function":
        return (False,)
    name = one.qualname.rpartition(".")[2]
    if "staticmethod" in one.marks or name == _STATIC:
        return (False,)
    if "classmethod" in one.marks or name in _CLASS_BOUND:
        return (True,)
    if use.on:
        return (use.on == "object",)
    return (True, False) if "." in use.name else (False,)


def _keywords(held: _Signature, named: list[str], given: int) -> tuple[str, str] | None:
    """The first keyword that cannot be taken, as CPython 3.14 reads them in the order written: one no parameter
    takes by name, where no `**kwargs` takes it, is `positional-only` where any keyword names a parameter taken by
    position alone (CPython names that one, whichever keyword came first), else `unknown keyword`; one naming a
    parameter a positional argument filled, `twice`. A positional-only name with `**kwargs` goes in it, its parameter
    then missing (CPython 3.14: `def f(a, /, **kw)`, `f(a=1)`, missing 'a')."""
    by_position = {name: at for at, (name, _default) in enumerate(held.positional) if at >= held.only}
    by_name = by_position.keys() | {name for name, _default in held.keyword}
    only = {name for name, _default in held.positional[: held.only]}
    for one in named:
        if one not in by_name:
            if held.extra:
                continue
            if passed := next((other for other in named if other in only), None):
                return "positional-only", passed
            return "unknown keyword", one
        if by_position.get(one, given) < given:
            return "twice", one
    return None


class _Fits:
    """Whether each call of one graph can run what it reaches (`misfit`): its `arguments` against the signature of each
    definition it may run (`Symbol.params`, where `signed`), bound or not as Python calls it, and a class's creation
    against what makes its object, or the class left abstract. Never guessed: a call that passes `*` or `**`, a
    definition unsigned, or one that may not be what runs is none; where a call may run several, it is one only where
    it fits none."""

    def __init__(self, graph: Graph) -> None:
        self.graph = graph
        self.symbols = graph._by_id
        self.kinds = graph._kinds
        #: Each call site's records: a diamond's member (`lookup`'s several), a `super()` member found on two bases,
        #: is one record a definition, each of one call.
        self.calls: dict[Hashable, list[Use]] = defaultdict(list)
        for one in graph.uses:
            if one.kind == "call":
                self.calls[_call_key(one)].append(one)
        self.found: dict[Hashable, tuple[str, str, str] | None] = {}
        self.abstract: dict[str, str] = {}
        self.metas: dict[str, bool] = {}
        #: The files where a star import that runs may bind any name at the top (`_origin`).
        self.starred = {one.path for one in graph.imports if one.name == "*" and not (one.lazy or one.type_checking)}

    def first(self, use: Use) -> bool:
        """Whether a call's record is the first of its call site's, which a misfit is told by."""
        return self.calls.get(_call_key(use), [use])[0] == use

    def misfit(self, use: Use) -> tuple[str, str, str] | None:
        """The definition, why and name of a call that cannot run what it reaches, or None, the same for each record of
        its call site (`_call_key`), read once: each record reaching a definition (`local`), or several classes'
        members (`ambiguous` with definitions as its candidates); named by the record's own where one, else the first
        by id. One record of the call reaching nothing here, or a file, makes it none."""
        if use.kind != "call" or "*" in use.arguments or "**" in use.arguments:
            return None
        if (key := _call_key(use)) not in self.found:
            self.found[key] = self._site(self.calls.get(key, [use]))
        return self.found[key]

    def _site(self, group: list[Use]) -> tuple[str, str, str] | None:
        use = group[0]
        reached: list[str] = []
        for one in group:
            if one.status == "local" and one.symbol:
                reached.append(one.symbol)
            elif one.status == "ambiguous" and all(held in self.kinds for held in one.candidates):
                reached += one.candidates
            else:
                return None
        reached = sorted(set(reached))
        dispatch = any(one.dispatch for one in group)
        kinds = {self.kinds.get(one) for one in reached}
        if kinds == {"class"}:
            return self._made(use, reached[0], dispatch) if len(reached) == 1 else None
        return self._ran(use, reached, dispatch) if kinds <= {"function", "method"} else None

    # A function's or a method's call

    def _ran(self, use: Use, reached: list[str], dispatch: bool) -> tuple[str, str, str] | None:
        """A call of functions or methods: a misfit only where it fits none it may run, the reached and, where it
        dispatches, each override a way leads to (`Graph.overrides`, `_may_run`), each signed; named by the first
        reached. A member of a `typing.Protocol` class, dispatched, is none: an object of any class holding the members
        may run it, which no override lists; nor is one on a metaclass's own receiver (`_on_metaclass`). Checked last,
        as most calls fit: each is what runs (`_first`, and `_super_runs` for `super()`'s)."""
        found = self._against(reached[0], use)
        if not isinstance(found, tuple) or self._on_metaclass(use):
            return None
        others = reached[1:]
        if dispatch:
            if any("protocol" in self._owner_marks(one) for one in reached):
                return None
            others += [other for one in reached for other in self.graph.overrides(one)]
            others = [one for one in others if one in reached or self.graph._may_run(use.path, one)]
        if any(not isinstance(self._against(one, use), tuple) for one in others):
            return None
        held = {*reached, *others}
        if not all(self._first(one, held) for one in held):
            return None
        return (reached[0], *found) if not use.name.startswith("super().") or self._super_runs(use, reached) else None

    def _against(self, definition: str, use: Use) -> tuple[str, str] | bool | None:
        """Why the call misfits a function's or a method's signature, else True where it fits, or None where it is not
        read: the definition unsigned. Where the record does not say whether a method is bound (`_bindings`), both
        readings are taken, and it misfits only where neither fits, named by the bound one's why."""
        one = self.symbols.get(definition)
        if one is None or not one.signed:
            return None
        found = [_misfit_of(one.params, use.arguments, bound) for bound in _bindings(one, use)]
        return found[0] if all(found) else True

    def _owner_marks(self, definition: str) -> tuple[str, ...]:
        """The marks of the class a method is defined in (`protocol` among them)."""
        owner = self.symbols.get(_owner(definition))
        return owner.marks if owner is not None else ()

    def _first(self, definition: str, weighed: Set[str]) -> bool:
        """Whether a method is what runs for each object that may hold it, among the definitions `weighed`: from its
        class, and from each class below that inherits it (`lookup`), no base outside the repository is reached but
        through its class (`_alone`), as one may come first in the method order and define it (CPython 3.14: `class
        E(Exception, Base)` runs Exception's `__init__`, never Base's), and every other definition `lookup` finds there
        is weighed too (a mixin's `m` before the method's class, `class X(Mixin, Sub)`, runs in its place). A function
        is its module's alone."""
        owner = _owner(definition)
        name = definition.rpartition(".")[2]
        seen, todo = {owner}, [owner] if owner else []
        while todo:
            here = todo.pop()
            if definition not in (found := self.graph.lookup(here, name)):
                continue
            if not weighed >= set(found) or not self._alone(here, owner):
                return False
            fresh = [one for one in self.graph._below.get(here, ()) if one not in seen]
            seen.update(fresh)
            todo += fresh
        return True

    def _super_runs(self, use: Use, reached: list[str]) -> bool:
        """Whether a `super()` member found up the user's class's bases (`link._Uses._super`) is what Python runs:
        `super()` takes the next in the object's method order after that class, and the object may be of any class
        below it. So no base outside is reached from the class but through the definition's class (`_alone`: link
        reads the bases here alone), and no class below the definition's but off the user's class's own way stands
        up the bases of the class or of one below it, as C3 would put it between them (CPython 3.14: `class X(U,
        Mixin)` with `Mixin(O)` runs Mixin's in `U`'s `super()`)."""
        cls = _owner(use.user_id)
        if self.kinds.get(cls) != "class":
            return False
        mine = {cls, *self._up(cls), *(below := self.graph._subclasses(cls))}
        for definition in reached:
            owner = _owner(definition)
            if not owner or not self._alone(cls, owner):
                return False
            between = set(self.graph._subclasses(owner)) - mine
            if any(between.intersection(self._up(one)) for one in (cls, *below)):
                return False
        return True

    def _on_metaclass(self, use: Use) -> bool:
        """Whether a call is written on the receiver of a method of a metaclass, or `super()` in one: its object is a
        class, whose own method order Python looks a member up in first, never the metaclass's that link reads
        (CPython 3.14: `cls.__new__(cls, value)` in `EnumType.__call__` runs the enum's `__new__`). A metaclass is a
        class here below `type` or the standard library's (`_METACLASSES`, by `open_bases`); one below another
        library's is not read, a limit."""
        prefix = use.name.rpartition(".")[0]
        user = self.symbols.get(use.user_id)
        if user is None or user.kind != "method" or prefix not in ("super()", *user.params[:1]):
            return False
        return bool(_METACLASSES.intersection(self.graph.open_bases(_owner(use.user_id))))

    def _alone(self, cls: str, owner: str, *, made: bool = False) -> bool:
        """Whether what `owner` defines comes first in `cls`'s method order wherever another class may define it: no
        base outside the repository is reached from `cls` but through `owner`, and, for what makes an object (`made`),
        no class on the way is a maker's (a dataclass, a NamedTuple or a pydantic model makes its own `__init__`: one
        unsigned, its fields not read, may stand before a base's) or decorated (a class decorator may make one). The
        graph keeps no order of the bases written on one line (`Inherit` records are sorted), so a base outside on any
        other way is taken as first: a miss, never a misfit."""
        seen, todo = {cls}, [cls] if cls != owner else []
        while todo:
            here = todo.pop()
            if made and (_MAKER_MARKS & set(self.symbols[here].marks) or self._decorated(here)):
                return False
            for target, written in self.graph._bases.get(here, ()):
                if self.kinds.get(target) != "class":
                    if target or self._origin(_file_of(here), written) not in _EVERY_CLASS:
                        return False
                elif target not in seen and target != owner:
                    seen.add(target)
                    todo.append(target)
        return True

    def _decorated(self, cls: str) -> bool:
        """Whether a class's statement applies a decorator the graph records (Python's own record none)."""
        return any(use.kind == "decorator" for use in self._header(self.symbols[cls]))

    def _up(self, cls: str) -> list[str]:
        """A class and every class here up its bases, each once, the class first (`Graph._superclasses`, its classes
        alone): no reader here weighs the order past the first."""
        return [one for one in self.graph._superclasses(cls) if one == cls or self.kinds.get(one) == "class"]

    # A class's creation

    def _made(self, use: Use, cls: str, dispatch: bool) -> tuple[str, str, str] | None:
        """A call creating a class: `abstract` where it is left so (`_abstract`), else a misfit only where the call
        fits nothing that makes its object (`_makers`), the class's and, where it dispatches (`cls()` in a class
        method), each class below it a way leads to, as it may be any of them; one not read makes it none. Named by
        the first maker of the class itself. A class called through `cls()` may be a subclass that is not abstract, so
        only a class called by itself is read for that (CPython 3.14)."""
        if not dispatch and (name := self._abstract(cls)):
            return cls, "abstract", name
        classes = [cls, *self._under(cls, use.path)] if dispatch else [cls]
        first: tuple[str, str, str] | None = None
        for one in classes:
            if (makers := self._makers(one)) is None:
                return None
            for definition, params, bound in makers:
                if (found := _misfit_of(params, use.arguments, bound)) is None:
                    return None
                first = first or (definition, *found)
        return first

    def _under(self, cls: str, path: str) -> list[str]:
        """Every class below `cls`, each a way leads to from `path` (`Graph._may_run`), in id order."""
        return sorted(one for one in self.graph._subclasses(cls) if self.graph._may_run(path, one))

    def _makers(self, cls: str) -> list[tuple[str, tuple[str, ...], bool]] | None:
        """What makes a class's object from a call's arguments, each by its id, its parameters and whether Python
        passes it the object or the class first: where Python makes its `__init__` (a dataclass, a NamedTuple, a
        pydantic model, `signed`), the class's own parameters; else each `__init__` and `__new__` its bases here hold
        (`lookup`), the object or the class dropped, each signed and the one that runs (`_alone`); else the made one of
        the one class up its bases that has one (a plain subclass of a dataclass or a NamedTuple runs its base's).
        None where none is read: `object`'s own, as a class outside may take the arguments, and wherever a metaclass
        but `abc.ABCMeta` may make the call otherwise (`_plain_headers`)."""
        one = self.symbols[cls]
        if one.signed:
            return [(cls, one.params, False)]
        up = self._up(cls)
        if not self._plain_headers(up):
            return None
        if found := [*self.graph.lookup(cls, "__init__"), *self.graph.lookup(cls, _STATIC)]:
            if not all(self.symbols[held].signed and self._alone(cls, _owner(held), made=True) for held in found):
                return None
            return [(held, self.symbols[held].params, True) for held in found]
        made = [here for here in up[1:] if self.symbols[here].signed]
        if len(made) != 1 or not self._alone(cls, made[0], made=True):
            return None
        return [(made[0], self.symbols[made[0]].params, False)]

    def _plain_headers(self, classes: list[str]) -> bool:
        """Whether no class here among `classes` may name a metaclass that makes its call otherwise: each name its
        statement reads (a `read` by the class from its first decorator to its colon: a keyword's value, a base's
        subscript) is a variable here (a `TypeVar`), a class here with no base outside, so no metaclass, or
        `abc.ABCMeta` by its import's full name. The graph holds no record of a metaclass beyond that read, so a
        generic base's argument from outside (`Base[Decimal]`) leaves it unread too: a miss, never a misfit."""
        for here in classes:
            one = self.symbols[here]
            for read in self._header(one):
                if read.kind != "read":
                    continue
                kind = self.kinds.get(read.symbol)
                if read.status == "local" and (
                    kind == "variable" or (kind == "class" and not self.graph.open_bases(read.symbol))
                ):
                    continue
                if read.status != "external" or self._origin(one.path, read.name) != _ABCMETA:
                    return False
        return True

    def _header(self, one: Symbol) -> list[Use]:
        """The uses a definition's statement makes, from its first decorator to its colon: its decorators, its bases,
        a class's keywords and its bases' subscripts."""
        return [use for use in self.graph._by_user.get(one.id, ()) if one.first <= use.line <= one.head]

    # An abstract class

    def _abstract(self, cls: str) -> str:
        """The first method, by name, a class is left abstract by, as CPython 3.14's `ABCMeta` reads it, or empty: only
        a class whose bases are all here but `abc.ABC`, whose metaclass is `abc.ABCMeta` (that base, or a class up its
        bases whose statement reads it, `metaclass=ABCMeta`: `abstractmethod` alone enforces nothing), with no
        `__new__` here, which may make no object of it, and no other metaclass (`_plain_headers`). A class's abstract
        names are those of its own body marked abstract, and each of a base's that `getattr` still finds abstract; a
        base that is no `ABCMeta` class has none (CPython 3.14: an abstract method of a plain mixin is never
        enforced). Each class's bases first, by an explicit stack."""
        if (held := self.abstract.get(cls)) is None:
            held = self.abstract[cls] = self._left_abstract(cls)
        return held

    def _left_abstract(self, cls: str) -> str:
        """`_abstract`'s reading, each name once: a name is left abstract where every definition `getattr` may find
        for it (`lookup`) is marked abstract and one of them is an `ABCMeta` class's, whose `__abstractmethods__` passes
        it down; each class on the way, below that one, is an `ABCMeta` class too, and finds what the class finds, so
        holds it as well, as CPython makes the names class by class. One marked abstract only in a plain mixin is never
        enforced; one of several that is not marked makes the name concrete (a miss, never a misfit)."""
        up = self._up(cls)
        if not self._only_abc(up) or self.graph.lookup(cls, _STATIC):
            return ""
        if not self._meta(cls) or not self._plain_headers(up):
            return ""
        marked = sorted(
            {name for one in up for name in self._members_of(one) if self._marked_abstract(f"{one}.{name}")}
        )
        for name in marked:
            found = self.graph.lookup(cls, name)
            if found and all(map(self._marked_abstract, found)) and any(self._meta(_owner(one)) for one in found):
                return name
        return ""

    def _only_abc(self, classes: list[str]) -> bool:
        """Whether every base of `classes` is a class here, `object` or `abc.ABC`, each by its file's own bindings
        (`_origin`)."""
        for here in classes:
            for target, written in self.graph._bases.get(here, ()):
                if self.kinds.get(target) != "class" and (
                    target or self._origin(_file_of(here), written) not in {_ABC, *_EVERY_CLASS}
                ):
                    return False
        return True

    def _meta(self, cls: str) -> bool:
        """Whether a class's metaclass is `abc.ABCMeta`: one up its bases makes it so (`_abc`)."""
        if (held := self.metas.get(cls)) is None:
            held = self.metas[cls] = any(map(self._abc, self._up(cls)))
        return held

    def _abc(self, cls: str) -> bool:
        """Whether a class makes `abc.ABCMeta` its metaclass itself, its bases' read apart (`_left_abstract`): `abc.ABC`
        among its own bases, by its import's full name, or its statement reading `abc.ABCMeta` (`metaclass=ABCMeta`)."""
        path = _file_of(cls)
        if any(
            not target and self._origin(path, written) == _ABC for target, written in self.graph._bases.get(cls, ())
        ):
            return True
        return any(
            read.kind == "read" and read.status == "external" and self._origin(path, read.name) == _ABCMETA
            for read in self._header(self.symbols[cls])
        )

    def _origin(self, path: str, written: str) -> str:
        """`written`, a name `path` reads, by the full dotted name of the imports that bind its first part at the
        module's top, as sign.py's `origin` reads a decorator's or a base's: empty where the module defines that name
        itself (under a branch too), a star import that runs may bind it, or an import of a module here binds it (review
        round 1 of 0.5.0: read by the import's spelling alone, `class ABC` under a branch beside `from abc import ABC`,
        or a module's own `cached_property`, made another of it, and `Base()` ran under CPython 3.14)."""
        head = written.partition(".")[0]
        if f"{path}::{head}" in self.kinds or path in self.starred:
            return ""
        if any(one.status != "external" for one in self.graph._binders.get((path, head), ())):
            return ""
        return self.graph._imported_as(path, written)

    def _members_of(self, cls: str) -> list[str]:
        """The names a class defines itself, by its id."""
        return [one.qualname.rpartition(".")[2] for one in self.graph._class_members.get(cls, ())]

    def _marked_abstract(self, definition: str) -> bool:
        """Whether a definition is abstract as Python reads it: marked so (`abc.abstractmethod`, by its file's
        bindings), and decorated with nothing that may make something else of it: signed, or each decorator the graph
        records (Python's own record none, `property`) one of the standard library's that `Symbol.marks` reads
        (`abc`'s, `functools`' `cached_property`)."""
        one = self.symbols.get(definition)
        if one is None or "abstract" not in one.marks:
            return False
        return one.signed or all(
            self._origin(one.path, use.name) in _MARKED for use in self._header(one) if use.kind == "decorator"
        )


#: The decorators of the standard library that `Symbol.marks` reads and that leave an abstract method abstract
#: (`property`, Python's own, is recorded as no use).
_MARKED = frozenset(
    {"abc.abstractmethod", "abc.abstractproperty", "abc.abstractclassmethod", "abc.abstractstaticmethod"}
    | {"functools.cached_property", "typing.override"}
)
