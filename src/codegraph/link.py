"""The files joined: each import resolved to the file it names and, through re-exports, to a definition; each base
to its class; each test file to what it names; each use a definition's code makes to what it reaches (`_Uses`): a
call whose name goes on past the definition it reaches reads that definition, and calls what no graph resolves; a
patch's target a dotted string names, a read of it, unresolved where renamed; and each pytest fixture a test or a
fixture requests to the fixture pytest takes (`_Fixtures`).

Resolution follows the rules adk-review measured (its `core/blast.py`, ported with its tests as shared golden cases):

- a relative import resolves by the importing file's own folder, exactly;
- an absolute one by the last parts of a file's path, and only where the folder above those parts is a root: a
  folder holding `__init__.py` is a package, never a root, nor is any folder inside one, so `from types import` lands
  on no `rules/types.py`. The importing file's own folder is searched first where Python searches it: a script's
  outside any package, and a test's, which pytest puts on the path;
- and only from the folders a run of the importing file puts on its path (0.4.0, against CPython: 50 imports of
  arjancodes-examples and ruview read a copy in another project, which no run of the file reaches): a root that is
  its own folder or one above it (a script's, a test's, library code's package root, each a `python -m` run may start
  from); the roots its project's configuration declares or an environment installs, which the caller passes as text
  (`config`); the folders its own `sys.path` edits before the import add, where built from `__file__` (`syspath`);
  for a test, pytest's `pythonpath`, each conftest.py's folder above it, as pytest's rootdir insertion puts it, and
  the folders such a conftest's edits add; and for each file a test session imports, library code a test imports
  directly or through other files and the packages run on the way, pytest's `pythonpath`, which pytest puts on the
  path for the whole session (`_Index.settle`; adk-review's measurement, amb #1190: 64 imports of adk read as
  outside), never for a script no test imports, and beside its other runs, so where they answer apart it is
  ambiguous. A copy elsewhere is no answer, but where some root's copy of a package the name runs may extend its
  `__path__` or was not read, every root's copy stays a candidate: distributions of one namespace are installed
  together, or a `__path__` may append another root's folder. Where an edit's folder and the file's own both hold the
  name, it is ambiguous, as an edit may put its folder first;
- a dotted name of two parts or more that no root on the path answers, from a file whose own folder is no package or
  a test, is read from the nearest folder above the file that holds its whole path (adk-review's rule, its d68ea53: a
  script importing `src.hardware.csi` from a folder above it read as importing nothing). A single name is never
  looked for above, and library code inside a package keeps its roots. The one file that alone answered such a name
  anywhere, adk-review's second rule, is read no more: no run of the file reaches it (0.4.0: arjancodes-examples'
  `returns.maybe` read 2024/returns/maybe.py, a test fixture `openai.types` before);
- a name of the standard library lands only on a file at the top of the tree, which stands in for it;
- library code in a package's own folder runs as part of its package only where its own package is the one imported,
  so a dotted name whose first part names its top package (its first, through plain folders) reads from that
  package's root: another copy of the package in the tree is never the answer, and a module its own copy lacks is
  none (CPython raises ImportError; 283 imports of the owner's workspace read ambiguous before, 0.3.2). Not where a
  root above the own one holds the name, as the file may run from there as part of a namespace package, nor where
  another root's copy of the top may extend its `__path__` (`pkgutil.extend_path`, `__path__.append`,
  `pkg_resources.declare_namespace`: each root's folder of its name is then one package) or was not read, as the
  file may run under that copy's `__init__.py`, nor, for a module under the top, where the own copy of a package on
  the way may extend it or was not read; which copy of a package runs is its parent's `__path__`'s to say, so the
  package a dotted name ends in is not asked (review round 1 of 0.3.3), nor below a tree's top that is a package.
  Limit: a package named as a module of the standard library reads its own imports of that name as the standard
  library's, though run under that name Python takes its own (`calendar`), since a module Python imports at startup
  (`os`, `abc` in CPython 3.14) is the standard library's however the file runs;
- where two files answer, the import is ambiguous, each file listed as a candidate, and never picked among;
- one module named by two files is the package's `__init__.py`, as Python imports it, then the `.py`, then a stub;
- a name a package binds itself, a definition, a name it imports or one a star import may pass on, is the package's
  before a submodule of that name, as Python takes it: `from unittest import main` is `unittest/__init__.py`'s
  `main`, the function; what a package not read binds is unknown, never the submodule; a module that is no package
  holds no submodule, `a.py` beside a folder `a/`: `b.py` there is none of `from a import b`'s, `import a.b`'s or
  `from .a.b import x`'s, as Python imports `a.py` first and raises;
- a module the tree holds once is the one Python imports, so a submodule it lacks is none of another folder's, though
  two hold one; from a script or a test, whose own folder is first on the path, a module or package there named by
  a dotted name's first part is the one, so `from shop import repo` beside `shop/__init__.py` is no lone
  `other/shop/repo.py`; library code in a package at the tree's top runs only with the top on the path, so a module
  or package there named by the first part is the one over another root's folder of no `__init__.py`. Limits, each
  none in real code: a file in a folder no package holds is read as a script, as adk-review measured, though run
  as part of a namespace package (`python -m app.views`) its imports may read otherwise; where a root
  holds the first part as a module or a package lacking the rest, another root's package holding it is taken
  alone, though which runs first decides and Python may raise; and a package that extends its `__path__`
  (`pkgutil.extend_path`) is read as holding its own folder alone;
- a regular package or a module on every run's path of the file (where it starts, a root its configuration declares
  or an environment installs, a folder its edits add) comes before another root's namespace portion of its name, a
  folder of no `__init__.py`, in any order, as Python takes portions only where no root holds a regular one: beside
  ns/a.py, with lib/ns/__init__.py on the path, `import ns.a` is lib/ns/a.py (0.4.1, against CPython 3.14; it was
  ambiguous), and where lib/ns holds no a.py, or lib holds mod.py, `import ns.a` and `import mod.b` reach no file, as
  Python raises (0.4.1: each read the portion's file); several regular ones stay ambiguous, as the first on the path
  wins, and so do a regular copy and a portion at two folders above the file, each a run's start (`_regular`);
- an import depends on every package on the way to what it names, as Python runs each package's `__init__.py`, the
  importing file's own package aside; one outside the repository too, where its leading parts are packages here,
  `from pkg.fast._native import encode` with `_native` compiled or not listed (0.4.1, adk-review's proposal P1:
  `import shop.missing` read as depending on no file, though Python runs `shop/__init__.py`);
- the run's path has limits, each measured for 0.4.0: projects installed together that no uv workspace joins, a
  namespace package split across distributions with no `__init__.py` among them, each read their own roots alone (a
  uv workspace's members read every installed member's, config.py's `_workspaces`, 0.4.1: 3 imports of
  arjancodes-examples' 2025/workspaces read as outside before); an edit is followed only where built from `__file__`, so
  one relative to the working directory or made by a helper is not (2 imports of adk-spec's research scripts, 7 of
  the standard library's test_namespace_pkgs.py read as outside), and is taken as made before every import written
  after it, in any function; with no configuration passed, a project's install root is none, so a `src` layout's
  tests read their package as outside (codegraph's own 134, adk-review's 293 through pytest's `pythonpath`); and of
  what a test session puts on the path, library code reads `pythonpath` alone: pytest 9.2's rootdir insertion puts
  the test's own first folder up with no `__init__.py` and each conftest.py's above it there too before the test
  imports it, but put on library code's path they changed no import of adk, adk-spec, adk-review, codegraph,
  arjancodes-examples, the standard library or site-packages, and made site-packages' link 13% slower (0.4.1's
  measurement for `settle`);
- a file at a path git never lists is no import's answer, nor a test's by its name: listed, never read;
- a name taken from a module is followed to its definition through what that module imports, `PASSED_ON` modules
  deep, and to none where two of its imports pass it on differently (two star imports, or an import and a star), as
  for a name two imports bind, or a star run after the module defines it passes it on: Python keeps the last, but
  which runs last is not followed."""

from __future__ import annotations

import sys
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Generator, Iterable, Mapping, Sequence
from dataclasses import replace
from pathlib import PurePosixPath
from typing import Any

from .config import Roots
from .extract import PYTHON, FileFacts, RawBase, RawImport
from .model import (
    _CALLS,
    _EVERY_CLASS,
    _STDLIB,
    _WAYS,
    LOCALS,
    Covers,
    File,
    Graph,
    Import,
    Inherit,
    Status,
    Symbol,
    Use,
    _file_of,
    _spelled,
    _Ways,
    listable,
    module_parts,
    stem_of,
    tested_name,
)
from .sign import Signs
from .uses import _ENTERED as ENTERED
from .uses import _ENTERING as ENTERING
from .uses import (
    ALIASED,
    BUILTIN,
    CLASS_OF,
    CLOSING,
    EITHER_OF,
    FIXTURE_VALUE,
    GETFIXTUREVALUE,
    IMPORT_MODULE,
    MODULE_RETURN,
    MODULE_TYPE,
    NO_IDENTIFIER,
    PASSING,
    PATCHING,
    UNREAD,
    VALUE_OF,
    RawRequest,
    RawType,
    RawUse,
    Root,
)
from .uses import PARTS as PARTS_READ

#: How many modules a name is looked for in, through re-exports, before an import stops at the file it names.
PASSED_ON = 4
#: An import's line where none is given: every `sys.path` edit of its file is taken as made before it.
_EVERY = sys.maxsize
#: The callees that patch a target, by the full dotted name the file's imports give them: `unittest.mock`'s, and the
#: `mock` package's, its backport, where it is outside the repository (amb #1180, #1187).
_PATCHERS = frozenset({"unittest.mock.patch", "unittest.mock.patch.object", "mock.patch", "mock.patch.object"})

_Parts = tuple[str, ...]
_Bound = tuple[str, str | None]  # a file, and the name taken from it; None for the module itself
_Found = tuple[str, str]  # a file, and a definition's id in it
_Binds = dict[str, tuple[str, str]]  # a module's fixtures by name: each one's id, and the name the module binds it by
#: What a re-export's following gives where it cannot know, beside a definition found and None, which no import
#: passes on: a file not read, a star from outside the repository, a name bound two ways (the code review of 0.2.5).
_UNKNOWN: _Found = ("", "")


def link(facts: Sequence[FileFacts], *, commit: str, tests: Callable[[str], bool], roots: Roots | None = None) -> Graph:
    if not isinstance(commit, str):  # the audit of 0.2.11: written as given, it made a graph from_json refuses
        raise TypeError(f"a graph's commit is a string, not {type(commit).__name__}")
    # `bool`: a caller's rule is untyped at run time, and `None` for no test wrote a graph from_json refuses (the review
    # of 0.2.11-0.2.12)
    # pyrefly: ignore[unnecessary-type-conversion]
    files = tuple(sorted(replace(one.file, test=bool(tests(one.file.path))) for one in facts))
    index = _Index(facts, {one.path for one in files if one.test}, roots or Roots())
    index.settle()
    imports = tuple(sorted(index.resolve(one.file.path, raw) for one in facts for raw in one.imports))
    bases = [(one.file.path, base) for one in facts for base in one.bases]
    inherits = [index.inherit(path, base) for path, base in bases if LOCALS not in base.qualname]
    symbols = tuple(sorted(symbol for one in facts for symbol in one.symbols))
    graph = Graph(commit, files, symbols, imports, tuple(sorted(inherits)), _covers(files, imports))
    graph = replace(graph, imports=_missing(index, graph))  # `Import.local` holds `missing`: the same `Covers`
    if local := [(path, base) for path, base in bases if LOCALS in base.qualname]:
        # A class made in a function reads its bases there, as the function's code reads a name (`_Uses.inherit`).
        early = _Uses(index, graph, _Fixtures(index, graph, facts))
        graph = replace(graph, inherits=tuple(sorted([*inherits, *(early.inherit(*one) for one in local)])))
    fixtures = _Fixtures(index, graph, facts)
    uses = _Uses(index, graph, fixtures)
    rows = uses.rows(facts)
    requests = fixtures.rows(facts)  # each a fixture's request, a way as a module a string imports is
    rows |= requests
    rows = _settled(graph, rows, uses.held, [*requests, *uses.ways])
    symbols = Signs(index, graph, rows, fixtures._mro).symbols()
    return replace(graph, symbols=symbols, uses=tuple(Use(*row) for row in sorted(rows)))


def _missing(index: _Index, graph: Graph) -> tuple[Import, ...]:
    """The graph's imports, each `from m import name` made `missing` where m is a file here that binds `name` no way:
    the import reaches m's file itself, never a submodule, and reaches no definition, and diff's own rule says m binds
    the name no way (`Graph._binds_not`: no definition, no import of it that runs, no star import that runs, no folder
    of the name beside a package), nor may m bind it otherwise (`_may_bind`) (codegraph 0.5.0, item 11, amb
    #1247/#1248). Python runs m, then raises ImportError (CPython 3.14). One under `TYPE_CHECKING` never runs, and stays
    as it was."""
    return tuple(
        replace(one, status="missing")
        if _looked_up(index, one) and graph._binds_not(one.target, one.name) and not _may_bind(index, one, graph)
        else one
        for one in graph.imports
    )


def _looked_up(index: _Index, one: Import) -> bool:
    """Whether an import that runs is `from m import name` answered by m's own file, never a submodule, and no
    definition in it: where `_follow` found the name bound to nothing, two ways, or past `PASSED_ON` modules."""
    if one.status != "local" or one.symbol or one.name in ("", "*") or one.type_checking:
        return False
    module = one.module.lstrip(".")
    return index.one(one.path, len(one.module) - len(module), _dotted(module), one.line) == ("local", one.target)


def _may_bind(index: _Index, one: Import, graph: Graph) -> bool:
    """Whether the module an import names may bind its name by what `_binds_not` does not read: its own `__getattr__`
    (PEP 562), defined or imported; a write to its globals, `globals().update(...)`, `exec(...)` or itself replaced in
    `sys.modules` (`FileFacts.dynamic`); a loop's, a `with`'s, an exception's, a match capture's or a walrus's target at
    its top, or a function's or a class body's `global` of the name (`FileFacts.loose`); a module's own attribute, a
    dunder, every
    module's `__file__` and `__doc__` among them; and a module that may answer more than it holds: a package's
    `__init__.py`, as Python then tries the name as its submodule, which a file the caller does not list may be (a
    compiled extension, a generated `_version.py`), and a stub, `.pyi`, whose compiled module may define more. The
    refinement of 2026-12-15, measured against CPython 3.14: of 35 imports of the standard library `_binds_not` alone
    read as `missing`, about 30 run (`from re import IGNORECASE`, `from inspect import CO_COROUTINE`, `from
    multiprocessing import get_context`, `from hashlib import sha512`, `from mimetypes import types_map`, `from email
    import __file__`); review round 1 of 0.5.0, each run under CPython 3.14: `_speedups` present as a `.pyc` alone, a
    stub's undeclared `b`, a loop's `VALUE`, and a name `from ._lazy import __getattr__` answers."""
    held = index.facts[one.target]
    if (one.name.startswith("__") and one.name.endswith("__")) or held.dynamic or one.name in held.loose:
        return True
    if one.target.endswith(".pyi") or stem_of(one.target) == "__init__":
        return True
    return f"{one.target}::__getattr__" in graph._kinds or (one.target, "__getattr__") in graph._bound_at_top


def _settled(graph: Graph, rows: set[tuple], held: set[tuple], ways: Iterable[tuple]) -> set[tuple]:
    """Each call of a member of an object declared a builtin that only a test file's subclass of it defines
    (`_Uses._python`): kept, unresolved, where a way leads that class's object to the call, as a test file's override
    is weighed for a dispatching call (`model._Ways`, `Graph._may_run`); else Python's own, no use. The ways are the
    imports' and the uses' (a fixture request, a module a string imports), so they are read once every use is made.
    codegraph's own tests/rag/test_concurrency.py holds a `SlowDict(dict)` in a test function, which, counted
    everywhere, kept 112 of codegraph's calls of `items()` and `values()` unresolved (the lead's measurement of
    0.5.0's classes inside functions). `held` are the guarded rows and `ways` the rows of the fixtures' requests and of
    the modules strings import, each as `_Uses.rows` and `_Fixtures.rows` made them: no scan of every row finds them
    again (the efficiency review of 0.5.0: 0.11 s of the standard library's link). `rows` is changed in place."""
    if not held:
        return rows
    found = _Ways.of(graph, (Use(*one) for one in ways))
    # its arguments and last line kept, past the five fields a reach holds (codegraph 0.5.0, SCHEMA 4)
    kept = {one[:5] + _NOWHERE + one[10:] for one in held if any(found.meet(one[0], home) for home in one[8])}
    rows -= held
    rows |= kept
    return rows


class _Index:
    def __init__(self, facts: Sequence[FileFacts], tests: set[str], roots: Roots) -> None:
        self.facts = {one.file.path: one for one in facts}
        self.tests = tests
        self.roots = roots
        # A file at a path git never lists is listed, never read, and no import's answer: `/abs/a.py` answered
        # `import a` (the audit of v0.2), and a tool reading a target would have read outside the project.
        python = sorted((path for path in self.facts if path.endswith(PYTHON) and listable(path)), key=_precedence)
        self.packages = _packages_of(python)
        self.exact: dict[_Parts, str] = {module_parts(path): path for path in python}  # the last, by precedence
        # Each file's parts, `module_parts` kept: asked of every dotted import's answer, it made `link` 8% slower on
        # the standard library (the simplify pass of #13 and #14).
        self.parts_of = {path: parts for parts, path in self.exact.items()}
        self.by_tail: dict[_Parts, set[str]] = defaultdict(set)
        trie = _trie(self.packages)
        for parts, path in self.exact.items():
            for start in range(max(0, len(parts) - PARTS_READ), _first_package(trie, parts)):
                self.by_tail[parts[start:]].add(path)
        # Each conftest.py by its folder: pytest puts the folder on a test's path, and reads its fixtures (`_Fixtures`).
        self.conftests = {
            held.parent.parts: path for path in python if (held := PurePosixPath(path)).name == "conftest.py"
        }
        self._declared: dict[str, tuple[_Parts, ...]] = {}
        self.defined: dict[str, dict[str, Symbol]] = {
            path: {symbol.qualname: symbol for symbol in one.symbols} for path, one in self.facts.items()
        }
        # How many parts each package's top is, as `by_tail` reads roots: its first package, through plain folders, so a
        # folder inside a package is no root; 0 below a tree's top that is a package, one of no name, as an ADK
        # agent's folder is, run from the folder above. Found once: walked at each import, 3,000 imports at the bottom
        # of a chain of packages 1,000 deep took 5.9 s, 0.28 s found once (the simplify pass, review round 1, 0.3.2).
        self.tops = {package: _first_package(trie, package) for package in self.packages}
        # The roots whose copy of a top package may extend its `__path__` or was not read, by the package's name, for
        # `_own_root`: asked of every other root's copy at each import, 1,000 copies of `azure` extending it, 5
        # modules each, took 0.96 s, and 2,000 plain copies of `app`, 3 importers each, 5.73 s; 0.19 s and 0.27 s
        # found once, here and by `_holding_roots` (review round 1 of 0.3.3).
        self.open_tops: dict[str, set[_Parts]] = defaultdict(set)
        # Every open package by the dotted name it is imported as from its root, for `_unsure`.
        self.open_names: set[_Parts] = set()
        for package in self.packages:
            if package and self._open(package):
                self.open_names.add(package[max(self.tops[package] - 1, 0) :])
                if self.tops[package] == len(package):
                    self.open_tops[package[-1]].add(package[:-1])
        self._holders: dict[_Parts, dict[int, set[_Parts]]] = {}
        self._imported: dict[str, frozenset[str]] = {}
        self._star_lists: dict[tuple[str, bool], list[RawImport]] = {}
        self._plain_at: dict[str, int] = {}
        self._lines: dict[str, dict[str, list[int]]] = {}
        # The roots a test session puts on the path of each file but a test that it imports (`settle`), and what is
        # kept that hangs on them, made again each time they grow (`_forget`).
        self.session: dict[str, frozenset[_Parts]] = {}
        self._bound: dict[str, dict[str, _Bound | None]] = {}
        self._followed: dict[tuple[str, str, int], _Found | None] = {}
        self._holding: dict[tuple[str, str, str | None], bool] = {}
        self._sources: dict[tuple[str, int, int, str], FileFacts | None] = {}
        self._rebinding: dict[tuple[str, str], tuple[list[int], list[int]]] = {}
        self._ones: dict[tuple[str, int, _Parts, int], tuple[Status, str]] = {}
        self._resolved: dict[tuple[str, RawImport], Import] = {}
        self._next: dict[str, tuple[str, ...]] = {}

    def settle(self) -> None:
        """Put pytest's `pythonpath` on the path of every file a test session imports, as pytest puts it on `sys.path`
        for the whole session: library code a test imports, directly or through other files, the packages run on the
        way among them, and never a script no test imports (adk-review measured it, amb #1190: adk's
        apps/app_03_pr_reviewer/pr_review_orchestrator/agent.py:51 `import _shared` read as outside, where pytest
        9.2, `pythonpath = ["src", "apps"]`, binds src/_shared/__init__.py; 64 such imports of adk, and 1 of the 21 of
        arjancodes-examples a `pythonpath` answers, the other 20 in files no test imports; the owner's approval of
        2026-12-09). Which files a session imports hangs on how their imports resolve, and that on these roots, so the
        tests' imports are read, the files they reach read again with the roots, and so on until no file is added. A
        file once reached keeps the roots, so the reading ends, and is the same whatever order the files came in. Its
        runs are a union: where the session and a plain run answer an import apart, it stays ambiguous among them
        (`_held`), as roots no run of the file is sure to hold never hide a namespace portion (`_every_run`). Nothing is
        read where no configuration gives pytest a `pythonpath`, and what was read is kept where the roots answer no
        import anew (`_moves`): adk-spec's and adk-review's links, whose sessions change no answer, took 45% longer
        with every answer read again, and take 1-4% longer so."""
        if not any(self.roots.pytest.values()):
            return
        while (reached := self._sessions()) != self.session:
            if self._moves(reached):
                self._forget()
            self.session = reached

    def _moves(self, reached: Mapping[str, frozenset[_Parts]]) -> bool:
        """Whether the roots a session newly puts on a file's path hold a module one of its absolute imports asked for
        that no root it had held: only then may an answer kept change, as they enter none but by `_held`. Its own
        `sys.path` edits are not asked, so a module only they held reads as new, and the answers are read again."""
        for importer, level, parts, _ in self._ones:
            added = reached.get(importer, frozenset()) - self.session.get(importer, frozenset())
            if level or not added or not (new := self._at(added, parts)):
                continue
            had = (*self._run_roots(importer), *self.session.get(importer, ()))
            if new - self._on_path(PurePosixPath(importer).parent.parts, parts) - self._at(had, parts):
                return True
        return False

    def _forget(self) -> None:
        """Drop each answer kept that hangs on a session's roots: what an import resolves to, a module's bindings, a
        name followed through them, and the files a session reaches from each file."""
        for held in (self._bound, self._followed, self._holding, self._sources, self._rebinding, self._ones):
            held.clear()
        self._resolved.clear()
        self._next.clear()

    def _sessions(self) -> dict[str, frozenset[_Parts]]:
        """Each file but a test that a test session imports, with pytest's `pythonpath` for each test that reaches it
        (the configuration nearest up from the test, as `_pytest_roots` reads it), those it held before kept."""
        starts: dict[tuple[_Parts, ...], list[str]] = defaultdict(list)
        for test in sorted(self.tests):
            if roots := _nearest(self.roots.pytest, PurePosixPath(test).parent.parts)[1]:
                starts[roots].append(test)
        found = {path: set(held) for path, held in self.session.items()}
        for roots, tests in sorted(starts.items()):
            for path in self._taken(tests) - self.tests:
                found.setdefault(path, set()).update(roots)
        return {path: frozenset(held) for path, held in found.items()}

    def _taken(self, tests: list[str]) -> set[str]:
        """The files a session of `tests` imports: each import that runs, a function's among them as a test calls it,
        never one only the type checker reads, followed to the file it resolves to and the packages run on the way,
        transitively. An ambiguous import's candidates are not followed, as `importers` counts none of them."""
        seen, todo = set(tests), list(tests)
        while todo:
            for one in self._runs_next(todo.pop()):
                if one not in seen:
                    seen.add(one)
                    todo.append(one)
        return seen

    def _runs_next(self, path: str) -> tuple[str, ...]:
        """The files importing the file at `path` runs next, kept by file until the roots change."""
        if (held := self._next.get(path)) is None:
            found: list[str] = []
            for raw in self.facts[path].imports:
                if not raw.type_checking:
                    one = self._resolved[path, raw] = self.resolve(path, raw)
                    found += [one.target, *one.packages] if one.status == "local" else one.packages
            held = self._next[path] = tuple(found)
        return held

    def resolve(self, path: str, raw: RawImport) -> Import:
        """An import's record, as `settle` kept it for the files a session reaches, where the roots changed no answer
        since, so `link` reads none twice. Only those are kept: keeping every record, each import's key hashed twice,
        made the standard library's link 7% slower, where no session is read."""
        if self._resolved and (held := self._resolved.get((path, raw))) is not None:
            return held
        return self._resolve(path, raw)

    def _resolve(self, path: str, raw: RawImport) -> Import:
        named = _dotted(raw.module)
        status, target = self.one(path, raw.level, named, raw.line)
        symbol = ""
        if raw.name and raw.name != "*":
            sub_status, sub = self.one(path, raw.level, (*named, raw.name), raw.line)
            # `from pkg import mod`: the submodule, where the tree holds one and the package binds no `mod` itself
            if sub_status == "local" and self._takes_submodule(path, status, target, raw.name, sub):
                status, target, named = "local", sub, (*named, raw.name)
            elif status == "local" and (found := self._follow(target, raw.name, 1)) and found != _UNKNOWN:
                symbol = found[1]
            elif sub_status == "ambiguous" and status != "local":  # two folders hold it, and no module names it
                # A module the tree holds once is the one Python imports, and a submodule it lacks is none of another
                # folder's: `from shop import repo` beside `shop/__init__.py` is no `other/shop/repo.py` (the audit of
                # v0.2.5; CPython raises ImportError).
                status, target, named = "ambiguous", "", (*named, raw.name)
        if status == "local":
            packages = self._packages(path, raw.level, named, target)
        else:
            packages = self._on_the_way(path, named, raw.line) if status == "external" else ()
        candidates = tuple(sorted(self.found(path, named, raw.line))) if status == "ambiguous" else ()
        written = "." * raw.level + raw.module
        return Import(
            path,
            raw.line,
            written,
            raw.name,
            raw.bound,
            status,
            target,
            symbol,
            packages,
            candidates,
            raw.lazy,
            raw.type_checking,
        )

    def inherit(self, path: str, base: RawBase) -> Inherit:
        """A class's base, never the class itself: a base is read before the class's name is bound, so
        `class Request(Request)` takes the name as it stood, an import's (the Graphify audit: CPython's own tests hold
        one, read as its own parent)."""
        own = f"{path}::{base.qualname}"
        named = all(part.isidentifier() for part in base.base.split("."))  # a call's result is never its callee
        target = "" if base.shadowed or not named else self._base(path, base.base, base.qualname, base.line)
        return Inherit(own, base.line, base.base, "" if target == own else target)

    def one(self, importer: str, level: int, parts: _Parts, line: int = _EVERY) -> tuple[Status, str]:
        """The one file a module's dotted parts name from `importer`, `level` dots before them, at `line`. Kept by what
        it asks: a module's bindings (`_bindings`) ask again what its imports asked, and a use of an imported name asks
        for them, so each import was resolved twice (calls and uses, 0.4.0: 40,000 imports of one module took 4.9-6.5
        s to build, against 2.0-3.0 s before uses, on a machine at load 23). The answer hangs on `line` only through the
        file's `sys.path` edits before it (`_edited`), so it is kept by how many there are: the imports of a file with
        no edit, or between two, share one answer (the simplify pass over 0.4.1: the deep chain's timed test, 0.50 s,
        then 0.37 s; `to_json()` the same)."""
        key = (importer, level, parts, self._edits_before(importer, line))
        if (held := self._ones.get(key)) is None:
            held = self._ones[key] = self._one(importer, level, parts, line)
        return held

    def _one(self, importer: str, level: int, parts: _Parts, line: int) -> tuple[Status, str]:
        if level:
            folder = PurePosixPath(importer).parent.parts
            if level - 1 > len(folder):
                return "unresolved", ""
            key = folder[: len(folder) - (level - 1)] + parts
            if key in self.exact and not self._through_module(self.exact[key], parts):
                return "local", self.exact[key]
            return "unresolved", ""
        found = self.found(importer, parts, line)
        if len(found) == 1:
            return "local", next(iter(found))
        return ("ambiguous", "") if found else ("external", "")

    def found(self, importer: str, parts: _Parts, line: int = _EVERY) -> set[str]:
        """Every file an absolute import's dotted parts could name from `importer` at `line`: one where it resolves,
        several where it is ambiguous (run from `examples/`, Python takes `examples/shop`: "the top wins" was a
        guess). Only from the folders a run of the file puts on its path: those above it (`_on_path`), those its
        project's configuration declares or an environment installs, and those its own `sys.path` edits before
        `line` add; a copy elsewhere in the tree is no answer (`_run_roots`)."""
        if not parts:
            return set()
        if parts[0] in _STDLIB:  # the standard library's, unless a file at the top stands in for it
            return self._reached({self.exact[parts]} if parts in self.exact else set(), parts)
        folder = PurePosixPath(importer).parent
        below = importer not in self.tests and any(parent.parts in self.packages for parent in folder.parents)
        library = folder.parts in self.packages or below
        moved = self._edited(importer, line)
        edited = self._at(moved, parts)
        every = self._every_run(importer, folder.parts, library, moved)
        # First on the path: a script's folder or a test's, or, where the name's first part is library code's own top
        # package, that package's root (`_own_root`); but a `sys.path` edit before the import may come before it, so
        # where one holds the name too, which is first is not followed.
        if (first := self._own_root(folder.parts, parts) if library else folder.parts) is not None:
            if first + parts in self.exact:
                return self._reached(self._own_first(importer, first, parts, edited, every), parts)  # adk-review
            if self.exact.get(first + parts[:1], "").endswith(".py"):
                # Its first part is a module or a package there, which Python imports and takes at once, and which
                # lacks the rest: `from shop import repo` beside `shop/__init__.py` read a lone `other/shop/repo.py`
                # (the Gemini audit's pass 11 measured; CPython raises ImportError).
                return set()
        held = self._past_folders(folder.parts, parts, self._held(importer, parts, edited), library)
        found = self._reached(self._regular(held, parts, every), parts)
        if not found and (above := self._above(importer, folder, parts)) is not None:
            held = self._past_folders(folder.parts, parts, {self.exact[above + parts]}, library)
            found = self._reached(self._regular(held, parts, every), parts)
        return found

    def _every_run(self, importer: str, folder: _Parts, library: bool, moved: list[_Parts]) -> list[_Parts]:
        """The roots on the path of every run of `importer`, as runs are read here: where it starts (a script's or a
        test's own folder; for library code, the tree's top where its package is there, as `_past_folders` reads it:
        below a folder of no `__init__.py` it may run from any folder above, `src/company/product` as
        `company.product` from `src`), the folders its `sys.path` edits before the import add (`moved`), and those its
        configuration declares or an environment installs. Another folder above it is a run's start on its own, as
        `python -m` from there, never on one path with this one."""
        certain = not library or self.tops.get(folder, 0) == 1
        return [*([() if library else folder] if certain else []), *moved, *self._run_roots(importer)]

    def _held(self, importer: str, parts: _Parts, edited: set[str]) -> set[str]:
        """The files `parts` names from each root a run of `importer` puts on its path: those above it, those its own
        edits add (`edited`, already asked), those its configuration declares or an environment installs, and those a
        test session that imports it puts there (`settle`)."""
        folder = PurePosixPath(importer).parent.parts
        roots = (*self._run_roots(importer), *self.session.get(importer, ()))
        return self._on_path(folder, parts) | edited | self._at(roots, parts)

    def _own_first(
        self, importer: str, first: _Parts, parts: _Parts, edited: set[str], every: list[_Parts]
    ) -> set[str]:
        """The files a name may be where the root first on the importer's path holds it, its `sys.path` edits' copies
        beside it: that root's copy, unless the name's first part there is a namespace portion, a folder of no
        `__init__.py`, and a root on every run's path holds a regular package or a module of a part, which Python takes
        in any order (`_regular`: beside ns/a.py, a script's `import ns.a` read ns/a.py where an installed
        lib/ns/__init__.py holds a.py too, and where it holds none, Python raises)."""
        own = self.exact[first + parts]
        mine = {own, *edited}
        if len(parts) > 1 and not self._regular_at(first + parts[:1]):
            wider = self._regular(mine | self._held(importer, parts, edited), parts, every)
            return mine & wider if own in wider else wider
        return self._regular(mine, parts, every)

    def _regular(self, found: set[str], parts: _Parts, every: list[_Parts]) -> set[str]:
        """Of the files `found` a dotted name may be, those Python may import. At the first part where a root on every
        run's path (`every`) holds a regular package or a module, Python takes it before any namespace portion of the
        name, a folder of no `__init__.py`, in any order, as it takes portions only where no root holds a regular one,
        so the files reached through a portion there are none. Against CPython 3.14, beside ns/a.py with lib on the
        path first or last: `import ns.a` is lib/ns/a.py where lib/ns/__init__.py holds it (0.4.1: it was ambiguous),
        and raises ModuleNotFoundError where lib/ns holds no a.py, or behind lib/ns.py (0.4.1: each read ns/a.py, a
        wrong binding); none of either in the eight repositories the study read, the standard library or
        site-packages. Where no root on every run's path holds one, a regular copy and a portion at two folders above
        the importer are two runs' answers, `-m` from each, and both stay (0.4.1 read the regular one alone). Of several
        regular ones the first on the path wins, which is not known: they stay ambiguous. A module among them stays for
        `_reached`, as Python imports it and raises ("'ns' is not a package"). Not where a package on the way may
        extend its `__path__` or was not read (`_unsure`, or a regular copy itself): its `__path__` may hold the
        portion's folder, as `pkgutil.extend_path` takes each folder of its name on the path."""
        if not found or len(parts) < 2 or self._unsure(parts):
            return found
        for depth in range(1, len(parts)):
            name = parts[:depth]
            at = {one: self._root(one, parts) + name for one in found}
            regular = {one for one, folder in at.items() if self._regular_at(folder)}
            if regular == found:  # every copy regular here asks no root: 100 copies, 1,500 imports, 0.17 s more
                return found
            held = [root + name for root in every if self._regular_at(root + name)]
            if any(self._open(folder) for folder in (*held, *(at[one] for one in regular))):
                return found
            if held or regular:
                return regular if held else found
        return found

    def _regular_at(self, folder: _Parts) -> bool:
        """Whether a root holds the module `folder` names as a regular package or a module, either of which Python's
        finder takes before a namespace portion: a stub alone, which Python never imports, leaves the folder one."""
        return folder in self.packages or _plain(self.exact.get(folder, ""))

    def _on_path(self, folder: _Parts, parts: _Parts) -> set[str]:
        """The files `parts` names from a root that is `folder` or a folder above it: a script's own folder, a test's
        as pytest inserts it, library code's package root, and each folder a `python -m` run may start from. A copy
        at another root is on no run's path: 50 imports, 45 of arjancodes-examples' and 5 of ruview's, read a lone
        copy in another project, which no run of the importer reaches (0.4.0, against CPython; `import stripe` in
        2024/burn read 2026/facade/stripe.py). Where some root's copy of the name's top package may extend its
        `__path__` or was not read, distributions of one namespace are installed together, so which roots a run holds
        is not known, and every root's copy stays a candidate (`_unsure`; the golden case `a top package another copy
        extends`)."""
        held = self.by_tail.get(parts, ())
        if self._unsure(parts):
            return set(held)
        return {one for one in held if folder[: len(root := self._root(one, parts))] == root}

    def _unsure(self, parts: _Parts) -> bool:
        """Whether some root's copy of a package a dotted name runs on the way may extend its `__path__` or was not
        read: its top, or a package under it but the one the name ends in, which its parent's `__path__` picks
        (`_own_root`). Then another root's folder may be part of it, installed together or appended to its `__path__`,
        so no copy is left out (review round 2 of 0.3.2: proj1's `app.plugins`, appending proj2's folder, imports
        proj2's `app.plugins.extra`, against CPython 3.14)."""
        return parts[:1] in self.open_names or any(parts[:depth] in self.open_names for depth in range(2, len(parts)))

    def _at(self, roots: Iterable[_Parts], parts: _Parts) -> set[str]:
        """The files `parts` names from each of `roots`, wherever in the tree, a package's folder among them."""
        return {self.exact[root + parts] for root in roots if root + parts in self.exact}

    def _edits_before(self, importer: str, line: int) -> int:
        """How many of `importer`'s own `sys.path` edits come before `line` (`_edited`'s): they are in order by line
        (`syspath.path_edits`), `_EVERY` after every one."""
        held = self.facts.get(importer)
        edits = held.path_edits if held is not None else ()
        return bisect_left(edits, line, key=lambda edit: edit.line) if edits else 0

    def _edited(self, importer: str, line: int) -> list[_Parts]:
        """The folders `importer`'s own `sys.path` edits put on its path before `line` (`syspath`). A limit, named in
        the guide: an edit is taken as made before the imports written after it, so a function's import above an
        edit that runs first misses it, and one in a function never called is taken."""
        held = self.facts.get(importer)
        edits = held.path_edits if held is not None else ()
        return [_split(edit.folder) for edit in edits if edit.line < line]

    def _run_roots(self, importer: str) -> tuple[_Parts, ...]:
        """The folders beside those above it that `importer`'s run puts on its path, as text declares them: the
        folders an environment installs; its project's install roots (`config`); and for a test, pytest's
        `pythonpath`, the folder of each conftest.py above it that pytest reads (from the one that configures it
        down), as pytest's rootdir insertion puts it, and each folder such a conftest's own `sys.path` edits add, as
        it runs before the tests below it. Kept by file."""
        if (held := self._declared.get(importer)) is None:
            folder = PurePosixPath(importer).parent.parts
            found = [*self.roots.installed, *_nearest(self.roots.projects, folder)[1]]
            if importer in self.tests:
                found += self._pytest_roots(folder)
            held = self._declared[importer] = tuple(dict.fromkeys(found))
        return held

    def _pytest_roots(self, folder: _Parts) -> list[_Parts]:
        """pytest's `pythonpath` for a test in `folder`, and each conftest.py's folder and edits from there up to the
        folder of the file that configures pytest, or the top."""
        cut, found = _nearest(self.roots.pytest, folder)
        found = list(found)
        for size in range(len(folder), len(cut) - 1 if cut is not None else -1, -1):
            above = folder[:size]
            if (conftest := self.conftests.get(above)) is not None:
                found.append(self._basedir(above))
                found += [_split(edit.folder) for edit in self.facts[conftest].path_edits]
        return found

    def _basedir(self, folder: _Parts) -> _Parts:
        """The first folder up from `folder` that is no package: the one pytest's rootdir insertion puts on the path."""
        while folder and folder in self.packages:
            folder = folder[:-1]
        return folder

    def _own_root(self, folder: _Parts, parts: _Parts) -> _Parts | None:
        """The root of the importer's own top package, where the name's first part names that package (the module's
        rule, 0.3.2). None where the rule says nothing: the folder is no package, below a tree's top that is one, or
        the name is another's; a root above holds the name, as the file may run from there as part of a namespace
        package (PEP 420): `examples/app/m.py`'s `import app.x` takes the top's `app/x.py`; another root's copy of
        the top may extend its `__path__` or was not read, as the file may run under that copy's `__init__.py`; or,
        for what is under the top, the own copy of a package on the way may extend it or was not read, as a module
        under it may then be another root's. Which copy Python imports is its parent's `__path__`'s to say, never its
        own: the package a dotted name ends in is not asked (reviews 1 and 2 of 0.3.2, an outside audit and review
        round 1 of 0.3.3, each against CPython 3.14)."""
        top = self.tops.get(folder, 0)
        if not top or folder[top - 1] != parts[0]:
            return None
        root = folder[: top - 1]
        if any(root[:size] in held for size, held in self._holding_roots(parts).items() if size < len(root)):
            return None
        opened = self.open_tops.get(parts[0], ())
        if len(opened) > (root in opened):  # another root's copy
            return None
        return None if any(self._open(root + parts[:depth]) for depth in range(1, len(parts))) else root

    def _holding_roots(self, parts: _Parts) -> dict[int, set[_Parts]]:
        """The roots that hold `parts`, by their length, so that a root above the own one is asked once a length, not
        once a copy: kept, as `_own_root` asks it at each import (review round 1 of 0.3.3, the copies it measured)."""
        if (held := self._holders.get(parts)) is None:
            held = self._holders[parts] = defaultdict(set)
            for one in self.by_tail.get(parts, ()):
                root = self._root(one, parts)
                held[len(root)].add(root)
        return held

    def _open(self, package: _Parts) -> bool:
        """Whether a package's folder may not be all of it: its `__init__.py` may extend its `__path__`, or was not
        read."""
        held = self.facts[self.exact[package]] if package in self.packages else None
        return held is not None and (not held.file.parsed or held.extends_path)

    def _past_folders(self, folder: _Parts, parts: _Parts, found: set[str], library: bool) -> set[str]:
        """What library code in `folder` can import of `found`. Its package at the tree's top runs only with the top on
        the path, so a module or a package there named by a dotted name's first part is the one Python imports over
        another root's folder of no `__init__.py`, in any order (the code review of #13 and #14, against CPython:
        beside `shop/__init__.py`, `pkg/m.py`'s `from shop import repo` read a lone `other/shop/repo.py`). A package
        below a folder of no `__init__.py` may run from any folder above it, `src/company/product` as
        `company.product` from `src` (PEP 420), so its first package's folder was no certain root (the same review,
        round 2: `import foo.bar` read as outside, where Python imports `src/foo/bar.py`). Asked of `_above`'s answer
        too, which assumes another folder on the path."""
        if not library or len(parts) < 2 or folder[:1] not in self.packages:
            return found
        if not self.exact.get(parts[:1], "").endswith(".py"):
            return found
        return {one for one in found if self.exact.get(self._root(one, parts) + parts[:1], "").endswith(".py")}

    def _reached(self, found: set[str], parts: _Parts) -> set[str]:
        """The files of `found` Python can import as `parts`, none through a plain module (`_through_module`). Where one
        is left out, no other is picked alone: the plain module its folder holds may be what Python imports first, so
        beside `a.py`, `a/b.py` and `lib/a/b.py` stay ambiguous, never `lib/a/b.py` (the code review of #13 and #14);
        the file left out stays among the candidates, as the one that keeps the other from standing alone."""
        if len(parts) < 2:
            return found
        kept = {path for path in found if not self._through_module(path, parts)}
        return kept if len(kept) != 1 or kept == found else found

    def _through_module(self, path: str, parts: _Parts) -> bool:
        """Whether `path` is named by `parts` only through a plain module, which holds no submodule: beside `a.py`,
        `import a.b`, `from a.b import x` and `from .a.b import x` read `a/b.py`, where Python imports `a.py` and
        raises, "'a' is not a package" (the Gemini audit's pass 11, beside the code review of 0.2.10's `from a
        import b`). Each path keeps the depth of the deepest plain module on its way, its last `PARTS_READ` parts
        read, as a name has no more: each ambiguous import asked it of every candidate, and 100 copies of a package
        32 deep imported by 500 files took 17.3 s, not 86 ms (the simplify pass of #13 and #14)."""
        held = self.parts_of[path]
        if (deepest := self._plain_at.get(path)) is None:
            low = max(1, len(held) - PARTS_READ)
            plain = (depth for depth in range(low, len(held)) if _plain(self.exact.get(held[:depth], "")))
            deepest = self._plain_at[path] = max(plain, default=0)
        return deepest > len(held) - len(parts)

    def _root(self, path: str, parts: _Parts) -> _Parts:
        """The folder `path` is named by `parts` from."""
        held = self.parts_of[path]
        return held[: len(held) - len(parts)]

    def _above(self, importer: str, folder: PurePosixPath, parts: _Parts) -> _Parts | None:
        """The folder a dotted name no root on the path answers is read from, for a file Python may run with a folder
        above it on its path, one whose own folder is no package, or a test: the nearest folder above that holds the
        name's whole path. adk-review's rule (amb #720, #726), measured on six repositories; a single name is never
        looked for above, as inside a package it is nearly always an installed package's (measured on LiteLLM). A
        script there reads it (the golden case `archive/v1/data/proof/verify.py`). The one file that alone answered
        the name anywhere in the tree, adk-review's second rule, is read no more: no run of the file reaches it
        (0.4.0, against CPython: `returns.maybe` in arjancodes-examples' emre/05_functional_python read
        2024/returns/maybe.py)."""
        if len(parts) < 2 or (folder.parts in self.packages and importer not in self.tests):
            return None
        for parent in (folder, *folder.parents):
            if parent.parts + parts in self.exact:
                return parent.parts
        return None

    def _packages(self, importer: str, level: int, named: _Parts, target: str) -> tuple[str, ...]:
        """The packages' `__init__.py` an import runs on the way to `target`: each above what it names."""
        if level:
            folder = PurePosixPath(importer).parent.parts
            whole, root = folder[: len(folder) - (level - 1)] + named, ()
        else:
            held = module_parts(target)
            whole, root = named, held[: len(held) - len(named)]
        found = (self.exact.get(root + whole[:depth], "") for depth in range(1, len(whole)))
        # Never the importer: a package's `__init__.py` importing its own module runs no other, and read as its own
        # package a test package's `__init__.py` was among its own tests (the audit of v0.2.5).
        return tuple(one for one in found if one and one not in (target, importer) and stem_of(one) == "__init__")

    def _on_the_way(self, importer: str, named: _Parts, line: int) -> tuple[str, ...]:
        """The packages an absolute import outside the repository runs here on the way: where its longest leading parts
        the run path resolves here are a package, that package's `__init__.py` and each above it, as Python runs them
        before it loads the rest, a compiled or unlisted module, or raises (0.4.1, adk-review's proposal P1, against
        CPython 3.14: `from pkg.fast._native import encode` runs pkg/__init__.py and pkg/fast/__init__.py; 7 imports
        of eight repositories read as running none, 4 of adk-review's tests, 2 of arjancodes-examples', 1 of ruview's).
        None where those parts are a plain module, which holds no submodule (Python raises at it), or two copies
        answer them, as which runs is not known; and only by the run-path rule, so a package that runs under another
        run alone is none: arjancodes-examples' skypulse app/core/config.py, `from core.logging import ...`, reaches
        app/core/ only run from inside the package `app`."""
        for depth in range(len(named) - 1, 0, -1):
            status, target = self.one(importer, 0, named[:depth], line)
            if status == "local" and stem_of(target) == "__init__":
                ran = (*self._packages(importer, 0, named[:depth], target), target)
                return tuple(one for one in ran if one != importer)
            if status != "external":
                return ()
        return ()

    def _follow(self, path: str, name: str, depth: int) -> _Found | None:
        """Where `name`, as the module at `path` holds it, is defined: in it, or on through what it imports. A file
        not parsed stops the following: a floor, never a guess. Each answer is kept by its depth too, as a name too
        deep to follow from one place may be found from a nearer one: unkept, star imports that pass names on to each
        other were followed once for every path through them (the audit of v0.2: 20 a module, 4 deep, 0.27 s for one
        name no module defines)."""
        key = (path, name, depth)
        if key not in self._followed:
            self._followed[key] = self._find(path, name, depth)
        return self._followed[key]

    def _find(self, path: str, name: str, depth: int) -> _Found | None:
        """`_follow`'s answer, unkept. A name the module defines is its own. Otherwise every import that may bind it is
        asked, its own import's and each star's (`from x import *`: a literal `__all__`, else every public name), and
        where two answer differently it is unknown, as a name two imports bind: Python keeps the last, but which runs
        last is not followed (the audit of v0.2: the first star's was taken, where Python binds the second's). One that
        cannot know, a file not read or a star from outside the repository, makes it unknown too, `_UNKNOWN`: it may
        pass the name on (the code review of 0.2.5: a withheld file's star was passed over, another's answer taken).
        Past `PASSED_ON` modules a name is not passed on, None, so star imports of each other stay answerable."""
        held = self.facts.get(path)
        if depth > PASSED_ON or held is None:
            return None
        if not held.file.parsed:
            return _UNKNOWN
        if "." not in name and (symbol := self.defined[path].get(name)):
            return _UNKNOWN if self._bound_again(path, symbol) else (path, symbol.id)
        answers = {self._starred(path, raw, name, depth) for raw in self._stars_of(path, typing=True)}
        if name in (bound := self._bindings(path)):
            answers.add(self._bound_to(bound[name], depth))
        answers.discard(None)
        if len(answers) == 1:
            return answers.pop()
        return _UNKNOWN if answers else None

    def _bound_to(self, bound: _Bound | None, depth: int) -> _Found | None:
        """Where a name an import binds leads: the module itself, or the name in it, followed on; unknown where it binds
        to nothing here or two ways."""
        if bound is None:
            return _UNKNOWN
        target, inner = bound
        return (target, "") if inner is None else self._follow(target, inner, depth + 1)

    def _starred(self, path: str, raw: RawImport, name: str, depth: int) -> _Found | None:
        """What a star import passes on as `name`: unknown from a module that is no file here, or one not read, which
        may pass on any name, a private one its `__all__` lists among them (adk-review, amb #776: `_token` from a
        withheld file was passed over, and another import's taken)."""
        if (held := self._star_source(path, raw)) is None:
            return _UNKNOWN
        return self._follow(held.file.path, name, depth + 1) if _passes(held, name) else None

    def _bound_again(self, path: str, symbol: Symbol, before: int = sys.maxsize) -> bool:
        """Whether a name the module at `path` defines, `symbol`, is bound again at its top, so that which binds it
        last is not followed: by an import of it that runs, or by a star run after the definition that may pass it
        on (the code review of 0.2.10: `def f` then `from x import *` read as the module's `f`, where Python binds
        `x`'s). A class's base asks it as the class statement reads it, of a star run `before` it alone (the audit of
        0.2.11: `class Base`, a star, then `class Sub(Base)` read the module's Base, where Python reads the star's).
        A star is asked as `_star_holds` asks it, of what runs alone and never followed: followed, a chain past
        `PASSED_ON` read as passing nothing, and one through a `TYPE_CHECKING` import as passing the name (the review
        of 0.2.11-0.2.12). A limit, measured and kept: the star is set against the first definition, as extract
        keeps it, so `def f`, a star, then `def f` again reads unknown, where Python binds the second; that shape is
        none over the standard library, site-packages, litellm, sympy, adk-spec and adk-review."""
        name = symbol.qualname
        if name in self._names_imported(path):
            return True
        later = (raw for raw in self._stars_of(path) if symbol.first <= raw.line < before)
        return any(self._star_holds(path, raw, name) for raw in later)

    def _stars_of(self, path: str, *, typing: bool = False) -> list[RawImport]:
        """`_stars` of the module at `path`, read once: asked of every name and base, a scan of its imports each time
        grew with their square (the code review of 0.2.11-0.2.12: 20,000 imports and as many classes, 2.8 s)."""
        if (path, typing) not in self._star_lists:
            self._star_lists[path, typing] = _stars(self.facts[path], typing=typing)
        return self._star_lists[path, typing]

    def _star_source(self, path: str, raw: RawImport) -> FileFacts | None:
        """The module a star import takes its names from, where it is a file here that was read; None where it may
        pass on any name. Kept by the module as written, as a star is asked of every name a module defines and every
        base it reads: 2,000 names after 200 stars took 1.1 s (the review of 0.2.11-0.2.12)."""
        key = (path, raw.line, raw.level, raw.module)
        if key not in self._sources:
            status, target = self.one(path, raw.level, _dotted(raw.module), raw.line)
            self._sources[key] = self.facts[target] if status == "local" and self.facts[target].file.parsed else None
        return self._sources[key]

    def _base(self, path: str, dotted: str, qualname: str, line: int) -> str:
        """A base's definition: in its own module, or through a name an import binds there (`m.Base`, `a.b.Base`); the
        module's own definition of the class's own name is the class, not yet bound as its base is read. Where the
        module defined that name before the class, the base is unknown: the earlier one shares the class's id, and an
        import of the name is no longer what it binds (the code review of 0.2.5). Each is a lookup: a scan of the
        file's definitions for each base took 6.3 s for 20,000 classes named as their bases (adk-review, amb #776)."""
        defined = self.defined.get(path, {})
        if (enclosed := _enclosed(defined, dotted, qualname, line)) is not None:
            return enclosed
        if dotted == qualname:
            if (earlier := defined.get(dotted)) is not None and earlier.last < line:
                return ""
        elif (symbol := defined.get(dotted)) is not None and symbol.first < line:
            # A dotted base is bound again with its first name: a star rebinding `A` changes `A.B` (the review of
            # 0.2.11-0.2.12: `class A: class B`, a star, then `class Sub(A.B)` read the module's, Python the star's).
            # One the module defines after the class is not bound yet as the base is read (the code review of
            # 0.2.11-0.2.12: `class Sub(Base)` before `class Base` read it, where Python read the star's).
            head = defined.get(dotted.partition(".")[0], symbol)
            return "" if self._bound_again(path, head, line) else symbol.id
        parts, bound = dotted.split("."), self._bindings(path)
        # A first name a star rebinds, or one the module defines beside its import (`import ctypes` and `ctypes =
        # None`), is bound two ways, so a use of `ctypes.Structure` is unknown (`_Uses._top`); a base read through the
        # import alone took the package's class (found building classes inside functions, 0.5.0). Which binding runs
        # last is not followed, here as there.
        if (parts[0] in bound and self._star_rebinds(path, parts[0], line)) or (len(parts) > 1 and parts[0] in defined):
            return ""
        for cut in range(len(parts), 0, -1):
            hit = bound.get(".".join(parts[:cut]))
            if hit is None:
                continue
            target, inner = hit
            rest = parts[cut:]
            if inner is not None and not rest:
                found = self._follow(target, inner, 1)
            elif inner is None and len(rest) == 1:
                found = self._follow(target, rest[0], 1)
            else:
                return ""
            return found[1] if found else ""
        return ""

    def _star_rebinds(self, path: str, name: str, line: int) -> bool:
        """Whether a star run after the module's import of `name` and before `line` passes it on otherwise than the
        import does, as the class statement at `line` reads it (the code review of 0.2.11-0.2.12: `from y import
        Base`, `from x import *`, then `class Sub(Base)` read y's, where Python reads x's). A star before the import
        is rebound by it, as Python runs them: `_ast_unparse` stars `_ast`, then imports NodeVisitor from `ast` (the
        corpus diff); one on the import's own line is not known to be before it, `from y import Base; from x import *`
        (the review of 0.2.14). The import it starts from is the last that runs before the class, never one after it or
        one only the type checker runs (the Gemini audit's pass 11, 1.4n: either hid the star). Two lookups by line:
        each base scanning the module's imports and stars made 5,000 stars and classes take 7.5 s (the same review).
        A limit, named in the guide: an import in a class body is read as the module's, and a star and an import in two
        branches, `try:` and `except ImportError:` or an `if` and its `else`, as both running, so the later stands."""
        imports, stars = self._rebinders(path, name)
        at = bisect_left(imports, line)
        bound = imports[at - 1] if at else 0
        first = bisect_left(stars, bound)
        return first < len(stars) and stars[first] < line

    def _rebinders(self, path: str, name: str) -> tuple[list[int], list[int]]:
        """The lines of the module's imports that run and bind `name`, and of its stars that pass `name` on otherwise
        than its imports bind it, each in order; kept by module and name."""
        key = (path, name)
        if key not in self._rebinding:
            mine = self._bound_to(self._bindings(path)[name], 0)
            stars = [
                raw.line for raw in self._stars_of(path) if self._star_passing(path, raw, name) not in (None, mine)
            ]
            self._rebinding[key] = (self._import_lines(path).get(name, []), stars)
        return self._rebinding[key]

    def _import_lines(self, path: str) -> dict[str, list[int]]:
        """Each name the module's imports that run bind, to their lines in order; kept by module."""
        if path not in self._lines:
            lines: dict[str, list[int]] = defaultdict(list)
            for raw in self.facts[path].imports:
                if raw.name != "*" and _runs(raw):
                    lines[raw.bound].append(raw.line)
            self._lines[path] = lines
        return self._lines[path]

    def _star_passing(self, path: str, raw: RawImport, name: str) -> _Found | None:
        """What a star import passes on as `name` as the module runs: None where `_star_holds`, the one question of
        whether a star passes a name, finds it passes none; else the definition `_starred` follows it to, or unknown
        where that runs out of depth. Followed first, a chain of four stars read as passing nothing, and a name bound
        only for the type checker as passed on (the Gemini audit's pass 11, 1.4n; the review of 0.2.14). The module is
        depth 0, as `_base` follows its imports from 1: from 1, a chain four deep ran out here alone (the same review:
        an import of d's Base and a star passing it too read as unknown)."""
        if not self._star_holds(path, raw, name):
            return None
        return self._starred(path, raw, name, 0) or _UNKNOWN

    def _names_imported(self, path: str) -> frozenset[str]:
        """The names an import that runs binds at the module's top: never a function's, one under `TYPE_CHECKING`, or a
        star's. A name the module defines too is bound two ways, and which binds last is not followed: `try: from
        ._speedups import escape` beside `except ImportError: def escape(...)` takes the import where it runs (the code
        review of 0.2.5, the Graphify audit). A star's name stays the definition's where the module defines it after
        the star, over what it star-imports; a star after it binds it two ways, which `_bound_again` asks."""
        if path not in self._imported:
            self._imported[path] = frozenset(
                raw.bound for raw in self.facts[path].imports if raw.name != "*" and _runs(raw)
            )
        return self._imported[path]

    def _bindings(self, path: str) -> dict[str, _Bound | None]:
        """What each name a module's imports bind at its top refers to: `import a.b` binds `a.b` and `a`, as Python
        binds `a`; `from a import b` binds `b` to `a/b.py` where the tree holds it, else to `b` in `a`'s file. A name
        bound two different ways, or to nothing here, is None: unknown, never a guess, and kept, so that no star
        import answers for it."""
        if path not in self._bound:
            bound: dict[str, _Bound | None] = {}
            for raw in self.facts[path].imports:
                if not raw.lazy and raw.name != "*":
                    for name, target in self._binds(path, raw):
                        bound[name] = target if bound.get(name, target) == target else None
            self._bound[path] = bound
        return self._bound[path]

    def _binds(self, path: str, raw: RawImport) -> list[tuple[str, _Bound | None]]:
        named = _dotted(raw.module)
        if not raw.name:
            if _renamed(raw, named):
                return [(raw.bound, self._module(path, 0, named, raw.line))]
            return [
                (".".join(named[:depth]), self._module(path, 0, named[:depth], raw.line))
                for depth in range(1, len(named) + 1)
            ]
        status, base = self.one(path, raw.level, named, raw.line)
        sub = self._module(path, raw.level, (*named, raw.name), raw.line)
        if sub is not None and self._takes_submodule(path, status, base, raw.name, sub[0]):
            return [(raw.bound, sub)]
        return [(raw.bound, (base, raw.name) if status == "local" else None)]

    def _takes_submodule(self, importer: str, status: Status, module: str, name: str, sub: str) -> bool:
        """Whether `from module import name` in `importer` takes `sub`, the submodule of that name the tree holds, over
        what `module`, where it resolved here, binds the name to. A module that is no package holds no submodule,
        which Python refuses (the code review of 0.2.10): beside it `_through_module` already makes `a/b.py` none of
        `from a import b`'s, and `_past_folders` another root's `lib/a/b.py` beside the top's `a.py`, but beside
        `lib/a.py` another root's `other/a/b.py` is still answered by the tail. A
        package importing from itself takes its submodule, its own names not yet bound (the corpus diff of 0.2.10).
        Asked only where the submodule exists: asked of every such import, the scan of the package's imports ran
        44,884 times over sympy's 1,532 files, not 364, and `link` took 6% longer (the review of 0.2.10)."""
        if status != "local":
            return True
        if _plain(module):
            return False
        return module == importer or not self._binds_itself(module, name, sub)

    def _binds_itself(self, module: str, name: str, sub: str) -> bool:
        """Whether the package `module` binds `name` at its top to what is not its submodule `sub`: a definition, a
        name an import that runs takes from another module, or a name a star import may pass on. Python takes the
        package's own: `unittest/__init__.py` runs `from .main import main`, and `from unittest import main` is the
        function, the submodule never (the audit of v0.2.5, against CPython; 56 standard-library imports read the
        submodule); `from .cli import *` binds `cli`, a function, and `from other import thing as mod` or `import json
        as mod` another module (the code review of 0.2.10). Where it imports the submodule itself under the name, `from
        . import mod` or `dbm`'s `from dbm import ndbm` with `ndbm = None` as its fallback, that is what Python runs,
        and the submodule stands. What a package not read binds is unknown, never the submodule: that was a guess.
        Never following an import's binding: this is asked while a module's bindings are made, which following would
        ask again. A limit, measured and kept: where the package imports the submodule and also binds the name
        otherwise, the submodule stands, though Python takes the later where both run, `from . import mod` then `def
        mod` (the audit of 0.2.11). Telling that from a fallback in an `except`, where the import runs, needs the block
        a definition stands in; over the standard library, site-packages, adk-spec and adk-review that shape is none,
        and the fallback three, `dbm` and `importlib`, each right as it is read."""
        return not self.facts[module].file.parsed or self._holds(module, name, sub)

    def _star_holds(self, path: str, raw: RawImport, name: str, sub: str | None = None) -> bool:
        """Whether a star import in the module at `path` may pass `name` on: any name from a module that is no file
        here or was not read; else one its `__all__` or its public names pass that it binds (`_holds`). Never
        through an import's binding, as this is asked while bindings are made."""
        if (held := self._star_source(path, raw)) is None:
            return True
        return _passes(held, name) and self._holds(held.file.path, name, sub)

    def _holds(self, path: str, name: str, sub: str | None = None) -> bool:
        """Whether the module at `path` binds `name` at its top as it runs, itself or through its stars however deep,
        each module read once, so stars of each other end: cut at `PASSED_ON`, a longer chain read as passing nothing
        and the module's own definition stood (the code review of 0.2.11-0.2.12). For a package's submodule `sub`, a
        module binding the name by an import of that very submodule binds it to the submodule, never otherwise: a
        module the package star-imports running `from . import utils` left `from pkg import utils` no submodule (the
        same review). Kept by module, name and submodule."""
        if (path, name, sub) in self._holding:
            return self._holding[path, name, sub]
        seen, todo, found = {path}, [path], False
        while todo and not found:
            here = todo.pop()
            if (verdict := self._binds_here(here, name, sub)) is not None:
                found = verdict
                continue
            for raw in self._stars_of(here):
                if (held := self._star_source(here, raw)) is None:
                    found = True
                elif _passes(held, name) and held.file.path not in seen:
                    seen.add(held.file.path)
                    todo.append(held.file.path)
        self._holding[path, name, sub] = found
        return found

    def _binds_here(self, path: str, name: str, sub: str | None) -> bool | None:
        """Whether the module at `path` binds `name` itself: True by a definition, or by imports that run, none of the
        submodule `sub`; False where one is that submodule, which is what Python runs (`dbm`'s `from dbm import ndbm`
        beside `ndbm = None`; importlib's `from . import _bootstrap` beside `_frozen_importlib`); None where neither,
        and its stars are read."""
        if name in self._names_imported(path):
            named = (raw for raw in self.facts[path].imports if raw.bound == name and _runs(raw))
            return sub is None or all(self._imported_module(path, raw) != sub for raw in named)
        return True if name in self.defined[path] else None

    def _imported_module(self, path: str, raw: RawImport) -> str:
        """The file an import names as a module under its name: `from . import mod`'s, `import a.b as mod`'s, and `from
        x import y`'s where the tree holds `x/y.py`; empty where it names none here. Only compared with a submodule:
        sympy's `from .simplify import simplify` names `simplify/simplify.py`, not the package's `simplify/`, so
        `from sympy import simplify` is the function, as Python gives it (the corpus diff of 0.2.11)."""
        named = _dotted(raw.module)
        if raw.name:
            named = (*named, raw.name)
        elif not _renamed(raw, named):  # `import a.b` binds `a`
            named = named[:1]
        held = self._module(path, raw.level, named, raw.line)
        return held[0] if held else ""

    def _module(self, path: str, level: int, parts: _Parts, line: int = _EVERY) -> _Bound | None:
        status, target = self.one(path, level, parts, line)
        return (target, None) if status == "local" else None


def _split(folder: str) -> _Parts:
    return tuple(folder.split("/")) if folder else ()


def _nearest(held: Mapping[_Parts, tuple[_Parts, ...]], folder: _Parts) -> tuple[_Parts | None, tuple[_Parts, ...]]:
    """The folder nearest up from `folder`, itself first, that `held` holds, with what it holds; None and nothing
    where none is."""
    for size in range(len(folder), -1, -1):
        if (above := folder[:size]) in held:
            return above, held[above]
    return None, ()


def _dotted(module: str) -> _Parts:
    return tuple(module.split("."))[:PARTS_READ] if module else ()


def _plain(path: str) -> bool:
    """A module that is no package, Python's, never a stub, which Python never imports."""
    return path.endswith(".py") and path.rpartition("/")[2] != "__init__.py"  # no `PurePosixPath`: 3-4x cheaper


def _runs(raw: RawImport) -> bool:
    """Whether an import binds as the module's top runs: never a function's, nor one under `TYPE_CHECKING`. Whether a
    name is bound two ways is asked of these alone; where a name leads is followed through all of them."""
    return not (raw.lazy or raw.type_checking)


def _stars(held: FileFacts, *, typing: bool = False) -> list[RawImport]:
    """A module's star imports at its top that run, or with `typing` those under `TYPE_CHECKING` too: a name is
    followed through all of them (`_find`), and asked whether it is bound two ways of those that run alone."""
    return [raw for raw in held.imports if raw.name == "*" and not raw.lazy and (typing or not raw.type_checking)]


def _renamed(raw: RawImport, named: _Parts) -> bool:
    """Whether a plain import binds a name of its own to the whole module, `import a.b as c`; `import a.b` binds `a`."""
    return raw.bound != (named[0] if named else "")


def _passes(held: FileFacts, name: str) -> bool:
    """Whether a star import of the module passes `name` on, where it binds it: one its literal `__all__` lists, else
    any public name."""
    return name in held.exports if held.exports is not None else not name.startswith("_")


def _enclosed(defined: dict[str, Symbol], dotted: str, qualname: str, line: int) -> str | None:
    """A nested class's base as the body of the class around it binds it, where that body defined the base's first
    name before the class: the definition the whole name is there, by its id, else unknown; None where it did not,
    and the module's binding is read. Python reads a base in the body the class statement stands in, and a class
    body sees no other class's around it (adk-review, amb #776: `Outer.B(A)` took the module's `A`, CPython's
    `Outer.A`)."""
    owner = qualname.rpartition(".")[0]
    bound = defined.get(f"{owner}.{dotted.partition('.')[0]}") if owner else None
    if bound is None or bound.last >= line:
        return None
    found = defined.get(f"{owner}.{dotted}")
    return found.id if found is not None else ""


def _precedence(path: str) -> tuple[int, str]:
    """Which of two files naming one module wins, the last of this order: a stub, the module, the package."""
    name = PurePosixPath(path).name
    return ({"__init__.py": 3, "__init__.pyi": 1}.get(name, 0 if path.endswith(".pyi") else 2), path)


def _packages_of(paths: Iterable[str]) -> set[_Parts]:
    """The folders that are packages: each holding an `__init__` among the Python files at paths git lists, which
    alone link reads. One rule for link and for codegraph_rag's module names (`query._import_names`, the simplify pass
    of 0.3.3: it derived them by hand)."""
    return {
        PurePosixPath(path).parent.parts
        for path in paths
        if path.endswith(PYTHON) and stem_of(path) == "__init__" and listable(path)
    }


def _trie(packages: set[_Parts]) -> dict:
    trie: dict = {}
    for folder in packages:
        node = trie
        for part in folder:
            node = node.setdefault(part, {})
        node[None] = True
    return trie


def _first_package(trie: dict, parts: _Parts) -> int:
    """Where the first package on a file's path starts: a short name is looked up only from a root above it."""
    node = trie
    for start, part in enumerate(parts):
        if None in node:
            return start
        node = node.get(part, {})
    return len(parts)


def _covers(files: Sequence[File], imports: Sequence[Import]) -> tuple[Covers, ...]:
    tests = {one.path for one in files if one.test}
    found = {
        Covers(one.path, one.target, "imports")
        for one in imports
        if one.path in tests and one.local and one.target not in tests
    }
    stems: dict[str, list[str]] = {}
    for one in files:
        if not one.test and one.path.endswith(".py") and listable(one.path):
            stems.setdefault(stem_of(one.path), []).append(one.path)
    for one in files:  # by its name alone: a Python test that parsed, never a fixture or data file
        named = stems.get(tested_name(one.path), []) if one.path in tests and one.parsed else []
        if len(named) == 1 and Covers(one.path, named[0], "imports") not in found:
            found.add(Covers(one.path, named[0], "name"))
    return tuple(sorted(found))


#: Where a use's name leads, before its members: a definition's id and the parts read past it, a module's file and the
#: parts read past it, or an answer already (`_Reach`).
_Place = tuple[str, str, tuple[str, ...]]
#: What a use reaches, as its record holds it: status, target file, definition id, candidates, and dispatch. One whose
#: status is not `local` and that names a definition stopped there with parts of its name left (`_Uses._stop`): it
#: reads the definition, and the rest reaches what the status says; `_Uses.of` makes its records, never this as one.
_Reach = tuple[Status, str, str, tuple[str, ...], bool]
_NOWHERE: _Reach = ("unresolved", "", "", (), False)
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
_OUTSIDE: _Reach = ("external", "", "", (), False)
#: What `_Uses._python` gives for a member of an object of a type of Python's own: no use (`of`), and where it is read
#: for the class of an object it gives (`_object`: `x = d.get(k); x.run()`), an object of no class known.
_OWN_REACH: _Reach = ("unresolved", "\1", "", (), False)
#: What `_Uses._python` gives where a class here below a declared type of Python's own defines the member: a call is
#: kept, unresolved, a read no use (`of`), whatever the use's kind the answer is kept for. Marked by a target no file's
#: path is, which `_reach` keeps where it reads a use's dispatch again; where every such class is a test file's, its
#: `candidates` are those files, and the call is kept only where a way leads one's object to it (`_settled`).
_GUARD = "\0"
_GUARDED: _Reach = ("unresolved", _GUARD, "", (), False)
#: The targets of the two marks, which `_Uses.of` reads a use's reach again for.
_MARKED = (_GUARD, _OWN_REACH[1])
#: The kinds of definition whose call gives what their declared return names (`_Uses._value`).
_CALLABLE = frozenset({"function", "method"})
#: The standard library's decorators that make a generator function give a context manager of its own
#: (`_Uses._generated`), by their dotted names, and by their last ones; and those that may stand around one, which leave
#: what its call gives.
_GENERATORS = frozenset({"contextlib.contextmanager", "contextlib.asynccontextmanager"})
_GENERATING = frozenset(one.rpartition(".")[2] for one in _GENERATORS)
_BINDING = frozenset({"staticmethod", "classmethod", "abstractmethod", "override", "final"})
#: What `_Uses._value` and `_attribute` give: a class's id (one outside the repository by its name after
#: `_OUTSIDE_CLASS`, `_class_of`) and whether a subclass's object may be it, or None.
_Typed = tuple[str, bool] | None
#: What a class outside the repository's name follows where `_Uses._class_of` gives it: no id of a definition starts so.
_OUTSIDE_CLASS = "\0"
#: What the types of Python's own a value may be of follow, joined by `|`, where `_Uses._class_of` gives them (uses.py's
#: `python` root): no id of a definition starts so.
_PYTHON_CLASS = "\1"
#: What a class's name follows where `_Uses._class_of` gives a value that is that class itself, never its object (a
#: `type[C]` declaration, a class method's `cls`), and one that may be either: what `Use.on` says (codegraph 0.5.0,
#: amb #1271). Each comes before the marks above, and is taken off first (`_classness`).
_ITSELF, _EITHER = "\2", "\3"
#: What a module's file follows where `_Uses._class_of` gives a value that is a module, never an object: what a function
#: returns that returns `import_module` of a literal (uses.py's `dynamic` root of a `RawType`), its members read in the
#: module (`_on`). No id of a definition starts so.
_MODULE = "\4"
#: The standard library's classes a value declared of is of no class known, by the class's dotted name as the file
#: imports it: `types.ModuleType` (uses.py's `MODULE_TYPE`) says only "a module", which may be a file here, so read as
#: an object of a class outside each member's call was `external` (the read-only audit of 2026-12-23, P2; as
#: `importlib.import_module`'s result is, `_UNTYPED`, the owner's rule of 2026-12-17). A constructor's object,
#: `ModuleType("m")`, is a module of no file, outside as before. A function's or a fixture's value declared so is what
#: its returns give where they agree on one module here (`_Uses._module_returned`), and a test's or a fixture's
#: parameter declared so the fixture's value pytest passes (`_Uses._requested`): no guess, none where the returns name
#: no module or two, or a value of no class read here. Each asks whether a declaration is the standard library's by
#: `_Uses._called`, no file here answering it.
_DECLARED_UNTYPED = frozenset({".".join(MODULE_TYPE)})
#: What `Use.on` says of each, and of an object of the class: the value's members are looked up on it.
_ON = {_ITSELF: "class", _EITHER: "", "": "object"}
#: What a function of the standard library's `re` returns, a final type of Python's own (CPython 3.14: "type
#: 're.Pattern' is not an acceptable base type"), by the function's dotted name as the file imports it.
_FINAL = {"re.compile": "re.Pattern", "re.match": "re.Match", "re.search": "re.Match", "re.fullmatch": "re.Match"}
#: The standard library's functions whose result is of no class the callee says, by the function's dotted name as the
#: file imports it: `importlib.import_module` returns a module, which may be a file here (CPython 3.14), so its result
#: read as an object of a class outside the repository made each member's call `external` (29 of adk-review's calls;
#: the owner's approval of 2026-12-17); a name bound once to its call of a literal is the module (uses.py's
#: `dynamic`). So are those that return an object they are given (uses.py's `PASSING`), but `contextlib.closing`'s
#: object, where the argument's class is not read: bound by an alias of the function, by a function's own import, or a
#: name bound to two such calls.
_UNTYPED = frozenset({IMPORT_MODULE, *PASSING}) - {CLOSING}
#: The functions a call that may return what it is given is read as, by the file's imports (`_Uses._passing`).
_GIVING = (*PASSING, IMPORT_MODULE)
#: The standard library's functions whose call's result is read apart from a class's object (`_member`, `_called`).
_APART = frozenset({*_FINAL, *_UNTYPED})


class _Uses:
    """Each use a file's code makes, resolved through the index's own reading of its imports (`_bindings`, `_follow`
    through re-exports and stars, packages and submodules) and the graph's `lookup` for a member, never by a name
    matched across files: what is not reached so stays unresolved, by its name as written.

    A name the module binds is followed as an import's is (`_follow`, `PASSED_ON` modules deep), to none where it is
    bound two ways; one its import names outside the repository is external, and two files answering it ambiguous,
    each a candidate. Past a definition, a name's parts are read as a class's members (`lookup`) and stop at the
    deepest definition reached: past a function or a variable, whose value's type is not followed, or at a class
    that defines no such member here (an outside base may), the use reads it, and a call or a decorator is two
    records (`_stop`, `of`): a read of it, and the call as written, which reaches what no graph resolves, outside the
    repository where it stopped at a class with a base outside (`_outside`). Read as a call of what it stopped at,
    `f.cache_clear()` was a caller of `f`, pydantic's `Model.model_validate()` a call of the class, which it never
    calls (pydantic's own code may run its `__init__`, which is not followed: a golden case shows it), and
    `self.writer.run_async()` a call of the attribute, never a possible call of `Agent.run_async`
    (an outside report on 0.4.1; in 20 repositories, 8,149 calls went past what they reached, 7,876 past a variable,
    180 past a class and 93 past a function or a method, and 513 decorators). Past a module, each part is what the
    module binds, else its package's submodule of that name; where the module binds the part two ways, or not at
    all, or was not read, the use reaches the module's file. A member of an object is `lookup`'s on the object's
    class, its own or a base's, every one where a diamond gives several; where none is here, outside the repository
    if a base is (`_outside`), else unresolved, called or read (a read kept so since review round 2 of 0.4.1, so that a
    renamed method read, `return self.go`, is found broken); a member read on an object of no class known here is no
    use, as an untyped local's is. A name bound once to `import_module` of a literal is the module the
    string names, read on as an import's binding (`_loaded`, amb #1176). A class's base reaches what `Inherit` resolves
    it to, so the two never disagree. Each answer is kept by file and what it asks, as one function's name is used at
    every call of it.

    A patch's target (uses.py's `patcher`, amb #1180, #1187) is a read only where its callee is a patch
    (`_patches`): `unittest.mock`'s `patch` or `patch.object`, or the `mock` package's from outside, by every import
    that binds it, or pytest's `monkeypatch` or pytest-mock's `mocker` where no fixture here answers the test's
    request. A dotted string is read as `mock.patch` reads it (`_patched`): its longest module an absolute import from
    the file, then its names and members. Where a module binds the next part no way, or a class here does not define
    it, the read is kept, unresolved (outside where a base is): entering the patch raises AttributeError (CPython
    3.14), and a comparison of the graphs before and after a change matches a use by its path, user, name and kind,
    so a dropped one could not be found broken. Past a function or a variable, it reads that, as any read does."""

    def __init__(self, index: _Index, graph: Graph, fixtures: _Fixtures) -> None:
        self.index = index
        self.graph = graph
        self.fixtures = fixtures
        self.kinds = graph._kinds
        self.patchers: dict[tuple[str, tuple[str, ...]], bool] = {}  # whether a callee is a patch, by file (`_patches`)
        # Each class's base by a string of its class, line and name: a string is no object the collector counts, as a
        # tuple key an `Inherit` is (measured for 0.4.0, as for `binders` below).
        self.bases = {f"{one.symbol}\0{one.line}\0{one.base}": one.target for one in graph.inherits}
        # Each file's imports by the line and the name they bind, made at a file's first use that asks: made for every
        # file at once, a key and a list an import, 40,000 imports of one module no use asked of made the garbage
        # collector run more than develop's whole build did (measured for 0.4.0).
        self.binders: dict[str, dict[tuple[int, str], list[Import]]] = {}
        self.raws: dict[str, dict[tuple[int, str], RawImport]] = {}
        self.done: dict[tuple, tuple[tuple[_Reach, ...], tuple[tuple[str, int], ...], str, bool]] = {}
        #: Each file's uses of a base, by user, line and name, for `inherit`.
        self.base_uses: dict[str, dict[tuple[str, int, str], RawUse]] = {}
        #: The classes each definition's value is declared or made of, by its id (uses.py's `RawType`), and what
        #: `_value` and `_attribute` made of them; each definition a use passes through to a member of its value's
        #: class, with how many parts of the use's name are left past it (`of`).
        self.typed: dict[str, list[tuple[str, RawType]]] = {}
        for path, held in index.facts.items():
            for one in held.types:
                self.typed.setdefault(f"{path}::{one.owner}", []).append((path, one))
        self.values: dict[str, _Typed] = {}
        #: Each function whose outermost decorator is named as `contextlib.contextmanager` is, with its file and the
        #: decorator as written (`_generated`).
        self.generators: dict[str, tuple[str, str]] = {}
        for path, held in index.facts.items():
            for shape in held.shapes:
                names = [one.name for one in shape.decorators if one.name.rpartition(".")[2] not in _BINDING]
                if names and names[0].rpartition(".")[2] in _GENERATING and not shape.again:
                    self.generators[f"{path}::{shape.qualname}"] = (path, names[0])
        #: The classes each type alias names, by the alias's id (`_aliased`), and whether one is being read now
        #: (`naming`), when no variable's value is read on the way: a chain is read by `_aliased`'s own stack.
        self.aliases: dict[str, tuple[tuple[str, bool], ...]] = {}
        self.naming = False
        #: While `_settle` reads values: the definitions whose reading waits on another's, read first, and the values
        #: a reading under way asked for that were not read yet (`_value`); None at any other time.
        self.waiting: set[str] | None = None
        self.needs: list[str] = []
        self.attributes: dict[tuple[str, str, bool], _Typed] = {}
        self.passed: list[tuple[str, int]] = []
        self.made: dict[str, bool] = {}  # whether a class's `__new__` is defined here, by its id (`_on`)
        #: Each class a `RawType` names, by the file and what it reads (`_class_of`): many name one class.
        self.classes: dict[tuple, _Typed] = {}
        #: Each builtin type and the classes here below it, by their bases on up (`_python`), made at the first ask.
        self.below: dict[str, list[str]] | None = None
        #: What the last member a use's name reads was looked up on, as `_reach` walks it (`_on`, `_members`), and,
        #: once `of` has read a use, what its call's `Use.on` is.
        self.on = ""
        self.told = ""
        #: Whether the use `of` read last may make a guarded row (`_python`), and, once `rows` has run, its guarded
        #: rows and those of a module a string imports, the ways `_settled` reads beside the fixtures' requests.
        self.marked = False
        self.held: set[tuple] = set()
        self.ways: list[tuple] = []

    def inherit(self, path: str, base: RawBase) -> Inherit:
        """A base of a class made in a function (extract.py's `outer.<locals>.Cls`): what the base's use reaches
        (uses.py), read where the class statement runs, in the function, as its code reads the name. A parameter's value
        or a local bound otherwise is no class here, the function's own import and a class it made before are read as
        theirs, and a name of the module's top as the module binds it once it has run, as a function runs after: one
        it defines after the function among them (CPython 3.14), where `_Index.inherit` reads a module's class's base as
        its statement runs. Only a definition the whole name ends at, no value's class read on the way, as `_Index`
        reads a base: a class reached through a local class's inherited member is read before local classes' bases are
        known, so it is none, "at least" (a limit, named). The base's use then reaches what this resolves (`of`)."""
        own = f"{path}::{base.qualname}"
        if (held := self.base_uses.get(path)) is None:
            raws = self.index.facts[path].uses
            held = self.base_uses[path] = {(one.user, one.line, one.name): one for one in raws if one.kind == "base"}
        target = ""
        if (raw := held.get((base.qualname, base.line, base.base))) is not None:
            self.passed = []
            reached = self._reach(path, raw)
            if len(reached) == 1 and reached[0][0] == "local" and reached[0][2] and not self.passed:
                target = reached[0][2]
        return Inherit(own, base.line, base.base, "" if target == own else target)

    def rows(self, facts: Sequence[FileFacts]) -> set[tuple]:
        """Every use, once, each a tuple of its fields, which `link` sorts and then makes a `Use`, as a dataclass orders
        by that tuple. A dataclass's own `__hash__` and `__lt__` are Python's: sorting 100,000 uses by them took 0.5 s
        of a build's 3.5, and hashing 40,000 more than a tenth of their link (measured). Each with the use's
        `arguments`, on a call alone (the read beside a call past a definition takes none), its `last` line, and what
        its last name was looked up on (`on`), on a call reaching a definition alone (codegraph 0.5.0, amb #1271)."""
        found: set[tuple] = set()
        for one in facts:
            path = one.file.path
            for raw in one.uses:
                rows = self.of(path, raw)
                last = raw.last or raw.line
                if raw.kind != "call":  # each row of its kind, or a read: no arguments, no `on`
                    made = [(*row, (), last, "") for row in rows]
                else:
                    on, arguments = self.told, raw.arguments
                    made = [
                        (*row, arguments, last, self._told(row, on) if on else "")
                        if row[4] == "call"
                        else (*row, (), last, "")
                        for row in rows
                    ]
                found.update(made)
                if self.marked:
                    self.held.update(row for row in made if row[6] == _GUARD)
                if raw.kind in _WAYS:
                    self.ways += made
        return found

    def _told(self, row: tuple, on: str) -> str:
        """A row's `on`: what its call's last name was looked up on, where the call reaches a definition, `local` or
        among an object's several classes' members; empty on any other record."""
        if not on or row[4] != "call":
            return ""
        status, symbol, candidates = row[5], row[7], row[8]
        if status == "local":
            return on if symbol else ""
        return on if status == "ambiguous" and all(one in self.kinds for one in candidates) else ""

    def of(self, path: str, raw: RawUse) -> list[tuple]:
        """The fields of each `Use` a use's name makes, as `Use` takes them; where it stopped at a definition with
        parts of its name left, each of `_past_rows`, or for a patch's target, of `_target`. A patch's target is a
        use only where its callee is a patch (`_patches`), and one that a module binds no way, or a class here does not
        define, is kept, unresolved (`_walk`'s `strict`): a target renamed is what a comparison of two graphs looks
        for (amb #1180)."""
        self.told, self.marked = "", False
        if raw.patcher and not self._patches(path, raw):
            return []
        base = self.bases.get(f"{path}::{raw.user}\0{raw.line}\0{raw.name}") if raw.kind == "base" else None
        if base:
            return [(path, raw.user, raw.line, raw.name, raw.kind, "local", "", base, (), False)]  # `Inherit`'s
        # a member read, not called: an object's (`members`), or a value's a name reaches past it (`Alias.__name__`)
        read = raw.kind == "read" and bool(raw.members or raw.chain[1:]) and not raw.patcher and raw.root != "super"
        user = raw.user if raw.root == "parameter" else ""  # a request is the user's own (`_requested`)
        patched = bool(raw.patcher)
        said = (raw.root, raw.chain, raw.members, raw.dispatch, raw.at, raw.classes, raw.on)
        key = (path, *said, patched, raw.lenient, read, user)
        if (held := self.done.get(key)) is None:
            self.passed, self.on = [], ""
            reached = tuple(self._reach(path, raw, read=read))
            guarded = any(one[1] in _MARKED for one in reached)  # asked once a key, as `reached` is
            held = self.done[key] = (reached, tuple(self.passed), self.on, guarded)
        reached, passed, on, guarded = held
        if raw.kind in _CALLS and not raw.members and len(reached) == 1 and (made := self._made(reached[0])):
            reached, passed = (made,), (*passed, (reached[0][2], 0))  # `Alias()`: the alias read, the class called
        if guarded:  # Python's own: no use; guarded, a call kept
            calls = raw.kind in _CALLS  # (`_python`), or where a test file's class is, weighed by `_settled`
            reached = tuple(
                _NOWHERE if one == _GUARDED else one
                for one in reached
                if one != _OWN_REACH and (calls or one[1] != _GUARD)
            )
        if raw.kind == "base":
            reached = _as_inherited(base, reached)
        elif raw.members and raw.kind != "call" and not read:  # an object's member no class here is known to hold,
            reached = tuple(one for one in reached if one[0] != "unresolved" or _past(one))  # not called: no use
        head = (path, raw.user, raw.line, raw.name, raw.kind)
        rows = [(*head, *one) for one in reached if not _past(one)]
        if len(rows) < len(reached):
            past = [one for one in reached if _past(one)]
            rows += [(*head, *self._target(one)) for one in past] if raw.patcher else _past_rows(head, past)
        # each definition passed to its value's member is read, by the name written up to it: `self.billing` beside
        # `self.billing.charge()`, so that two reads of one name never stand for two definitions
        if passed:
            rows += [(*head[:3], _written_up_to(raw.name, left), *_READ, one, (), False) for one, left in passed]
        rows = self._let_be(path, raw, rows) if raw.lenient else rows
        rows = _implied(rows, on) if raw.implied else rows
        self.told, self.marked = on, guarded
        return rows

    def _made(self, reached: _Reach) -> _Reach | None:
        """What a call of a variable that holds one class itself runs, as `_valued` reads its value past it: a type
        alias that is the class itself (`Alias()`, the owner's approval of 2026-12-17, the shape put to adk-review), or
        a name bound to a function's return of the class (`K = kind()`, review round 1 of 0.5.3: `K.create()` ran
        `Repo.create` and `K()` reached `K` alone); CPython 3.14: it makes the class's object, its arguments passed on
        whole. The class here, as a call of the class reaches it, so `callers`, a class call's `__init__`, `impact` and
        `diff`'s misfits read it as `Repo()`; outside the repository where the class is, as its direct call is
        (`Alias.m()` is read so). `of` reads the variable beside it, as the definition passed (`self.writer` beside
        `self.writer.run()`). None for any other value: an object, a class that may be a subclass (`T: type[Repo]`),
        an alias Python does not call (a `type` statement, a union, `Optional`: TypeError), whose call reaches its
        variable, as before."""
        status, _target, symbol, _candidates, _dispatch = reached
        if status != "local" or self.kinds.get(symbol) != "variable" or (typed := self._valued(symbol)) is None:
            return None
        cls, on = _classness(typed[0])
        if on != "class" or typed[1]:
            return None
        return self._stop(cls, False, past=False) if cls in self.kinds else _OUTSIDE

    def _let_be(self, path: str, raw: RawUse, rows: list[tuple]) -> list[tuple]:
        """A patch told to make a missing target or let it be (`RawUse.lenient`: `create=True`, `raising=False`), a
        `hasattr`, or a `getattr` given a default: no use where only its last part is missing, as it runs, its rows
        `unresolved` dropped; kept where a part before it, its owner, is missing too, as mock and pytest import or read
        that whatever they are told, and Python reads it first, and raise AttributeError or ImportError (review round 1
        of 0.4.1, pytest 9.2 and CPython 3.14). A call, `getattr(x, "m", default)()`, stays one no graph resolves, a
        lead (`Graph.possible_callers`), but where `x` is known to lack `m` (`_lacks`)."""
        if not any(one[5] == "unresolved" for one in rows) or not (raw.members or len(raw.chain) > 1):
            return rows
        held: list[_Reach] = []
        # the owner is the object, which exists (review rounds 2 and 4 of 0.5.1; `passed`, `cast(Repo, x)`'s object,
        # review round 1 of 0.5.2: read with no member, `build` raised IndexError)
        if len(raw.members) != 1 or raw.root not in ("parameter", "candidates", "passed"):
            owner = replace(raw, members=raw.members[:-1]) if raw.members else replace(raw, chain=raw.chain[:-1])
            held = self._reach(path, owner)
        if any(one[0] == "unresolved" for one in held):
            return rows
        if raw.kind == "call" and not self._lacks(path, raw, any(one[1] and not one[2] for one in held)):
            return rows
        return [one for one in rows if one[5] != "unresolved"]

    def _lacks(self, path: str, raw: RawUse, module: bool) -> bool:
        """Whether what a `getattr(x, "m", default)()` asks is known to lack `m`, read as a patch's target is
        (`strict`): `x` a `module` that binds the name no way, or of a class here that defines no such member, nor
        answers it as the code runs (`_late`), nor, where a subclass's object may be it, has a class below that defines
        it. Else the call is a lead: of an object of no class known, `getattr(self.client, "close", None)()`, of a
        proxy, and of a base's optional hook, `getattr(self, "setup", default)()`, which runs the subclass's (review
        round 1 of 0.5.6: each lost its record, CPython 3.14)."""
        name = (raw.members or raw.chain)[-1]
        asked = self._reach(path, replace(raw, patcher=("getattr",)), read=True)
        for status, _file, stop, _candidates, dispatch in asked:
            if status != "unresolved" or not (self.kinds.get(stop) == "class" if stop else module):
                return False
            if dispatch and any(self.graph.lookup(cls, name) for cls in self.graph._subclasses(stop)):
                return False
        return bool(asked)

    def _reach(self, path: str, raw: RawUse, *, read: bool = False) -> list[_Reach]:
        """What a use reaches; `read` for a member read, not called: an object's (`_object`), or past a variable a
        name reaches, its value's (`_on`)."""
        match raw.root:
            case "module" | "builtin" | "import" | "own" | "dynamic" | "patch":
                place = self._start(path, raw)
            case "super":
                return self._super(path, raw.chain, raw.members, raw.on)
            case "string":
                return [self._module_named(path, raw.chain)]
            case "parameter" if raw.members:
                return self._requested(path, raw, read=read)
            case "candidates":
                return self._among(path, raw, read=read)
            case "python":
                return self._python(raw.chain, raw.members, declared=raw.dispatch, read=read)
            case "passed":
                return self._from_passing(path, raw, read=read)
            case _:
                return [_NOWHERE]
        if place is None:
            return []
        if raw.members:
            return self._member(path, raw, place, read=read)
        # `cls()` in a class method: the class, or a subclass's, made
        walked = self._walk(place, strict=bool(raw.patcher), read=read, lenient=raw.lenient)
        return [(*one[:4], raw.dispatch and bool(one[2])) for one in walked]

    def _member(self, path: str, raw: RawUse, place: _Place | _Reach, *, read: bool) -> list[_Reach]:
        """`raw.members` of the object `place` names a class of: an object of a final type of Python's own where a call
        of `raw.chain` is `re`'s that returns one (`_FINAL`), the module a literal names where it is
        `importlib.import_module`'s (uses.py's `classes` one, `dynamic`: review round 1 of 0.5.2, read only so, never
        by the callee's last name), of no class known where it is the standard library's that says none (`_UNTYPED`: a
        member read is no use, a call unresolved), or where the object is declared `types.ModuleType`
        (`_DECLARED_UNTYPED`), else of the class (`_object`)."""
        if called := self._called(path, raw.chain, _APART, place):
            if called == IMPORT_MODULE and raw.classes:  # as a name bound to it is read (`_loaded`)
                one = raw.classes[0]
                chain = (*one.chain, *raw.members)[:PARTS_READ]
                return self._reach(path, replace(raw, root="dynamic", chain=chain, members=(), at=one.at, classes=()))
            if called in _UNTYPED:
                return [] if read else [_NOWHERE]
            return self._python((_FINAL[called],), raw.members, declared=False, read=read)
        if raw.dispatch and self._called(path, raw.chain, _DECLARED_UNTYPED, place):  # `m: ModuleType`, declared
            return [] if read else [_NOWHERE]
        return self._object(place, raw.members, raw.dispatch, strict=bool(raw.patcher), read=read, on=raw.on)

    def _from_passing(self, path: str, raw: RawUse, *, read: bool) -> list[_Reach]:
        """`raw.members` of what a call returns that may be the standard library's function returning an object it is
        given (uses.py's `passed`): where the callee, `raw.classes`' one's `via`, is that function (`_passing`), of the
        argument's class that `RawType` names (`_given_back`), `contextlib.closing`'s only past its `__enter__`; else
        of what the callee's call returns, as any call's object is read (`_member`), a `closing` object among them, a
        patch's target kept as one (`patcher`, `lenient`: review round 1 of 0.5.2, a function here named `replace`
        lost a missing target's record). With no member, the object itself, which exists: no record, nothing missing
        (`_let_be`'s owner; review round 1 of 0.5.2, `members[0]` raised IndexError)."""
        if not (members := raw.members):
            return []
        one = raw.classes[0]
        called = self._passing(path, one.via)
        if called == CLOSING and members[0] == ENTERED and len(members) > 1:
            members = members[1:]
        elif not called or called == CLOSING:
            return self._reach(path, replace(raw, root="module", chain=one.via, classes=(), on="object"), read=read)
        if (typed := self._given_back(path, replace(one, via=()), called)) is None:
            return [] if read else [_NOWHERE]
        return self._on(typed, members, strict=bool(raw.patcher), read=read)

    def _passing(self, path: str, via: tuple[str, ...]) -> str:
        """The standard library's function a call of `via` is, among those that return an object they are given
        (uses.py's `PASSING`) and `importlib.import_module` (`IMPORT_MODULE`, a function's `return` of it, uses.py's
        `_imported`), as `_called` reads one, of the last name written: uses.py read its arguments by it
        (`_Walk._argument`); "" for any other, a function or a method here of the name among them (review round 1 of
        0.5.2: `loader.import_module("m")` was read as importlib's)."""
        return self._called(path, via, [name for name in _GIVING if name.rpartition(".")[2] == via[-1]])

    def _given_back(self, path: str, one: RawType, called: str) -> _Typed:
        """The class of the object `called` returns, given one of the class `one` names: that class, of no class known
        where a class here on its way, or below it where a subclass's object may be it, defines a method by which
        `copy` gives back another (uses.py's `PASSING`: `Own.__copy__` returning a `Cfg`, CPython 3.14)."""
        if (typed := self._class_of(path, one)) is None or not PASSING.get(called):
            return typed
        cls = _classness(typed[0])[0]
        if self.kinds.get(cls) != "class":
            return typed
        held = [cls, *(self.graph._subclasses(cls) if typed[1] else ())]
        return None if any(self.graph.lookup(each, name) for each in held for name in PASSING[called]) else typed

    def _start(self, path: str, raw: RawUse) -> _Place | _Reach | None:
        """Where a use's name leads from where its root binds its first part, before its members."""
        match raw.root:
            case "module" | "builtin":
                return self._top(path, raw.chain, builtin=raw.root == "builtin")
            case "import":
                return self._imported(path, raw.at, raw.chain)
            case "own":
                return self._own(path, raw.chain)
            case "dynamic":
                return self._loaded(path, raw.chain, raw.at)
            case _:  # a patch's target, by its dotted string
                return self._patched(path, raw.chain)

    def _among(self, path: str, raw: RawUse, *, read: bool) -> list[_Reach]:
        """A member of an object of one of several classes (uses.py's `candidates`, adk-review's ask, amb #1234, its
        yes on the shape in #1240; codegraph 0.5.0): `members` read on each class as on an object of it (`_on`), then
        joined (`_between`). The object is of no class known, as it was, where one class is none here, or where a
        class's reading goes past an attribute's value or stops at a definition with parts left (`n.billing.charge()`,
        `n.cache.clear()`): two readings of one name are not joined part by part (none in the corpus of 0.5.0). A
        patch's target is read `strict`, as on one class's object (`_object`): a class that lacks the member adds none,
        its object raising, and where every class lacks it the target is kept, its stop at a class (`_target`), a base
        outside's first, which may hold it (review round 1 of 0.5.1: it left no record, so `diff` never found it)."""
        classes = (self._class_of(path, one) for one in raw.classes)  # each read as its turn comes, as before
        return self._joined(classes, raw.members, strict=bool(raw.patcher), read=read)

    def _joined(self, classes: Iterable[_Typed], members: tuple[str, ...], *, strict: bool, read: bool) -> list[_Reach]:
        """`members` read on an object of one of several classes, each as `_class_of` gives it, None for one of no
        class known (`_among`, and a type alias's union, `_through_alias`), joined as `_among` says."""
        kept = self.passed
        held: list[list[_Reach]] = []
        lacking: list[_Reach] = []
        on: set[str] = set()
        for typed in classes:
            if typed is None or (read_one := self._read_on(typed, members, strict=strict, read=read)) is None:
                self.passed = kept
                return [] if read else [_NOWHERE]
            answer, lacks = read_one
            if lacks:
                lacking += answer
                continue
            held.append(answer)
            on.add(self.on)
        self.passed = kept
        if lacking and not held:
            return [next((one for one in lacking if one[0] != "unresolved"), lacking[0])]
        self.on = on.pop() if len(on) == 1 else ""  # one class's object, another the class itself: not told
        return _between(held)

    def _read_on(
        self, typed: tuple[str, bool], members: tuple[str, ...], *, strict: bool, read: bool
    ) -> tuple[list[_Reach], bool] | None:
        """One class's reading of `members` for `_joined`, and whether it is a patch's member the class lacks; None
        where it leaves the object of no class known: the reading goes past an attribute's value (before a patch's
        lacking member is weighed, review round 3 of 0.5.1: one rule whether or not a class's attribute holds it) or
        stops with parts left, or the class lacks the member but may answer it as the code runs (`_answers_late`)."""
        self.passed = []
        answer = self._on(typed, members, strict=strict, read=read)
        if self.passed:
            return None
        if strict and answer and all(_past(reached) and self.kinds.get(reached[2]) == "class" for reached in answer):
            return answer, True
        if any(_past(reached) for reached in answer) or self._answers_late(typed, answer):
            return None
        return answer, False

    def _answers_late(self, typed: tuple[str, bool], answer: list[_Reach]) -> bool:
        """Whether a class whose reading reaches no definition may answer the member as the code runs (`_late`), for a
        call and a patch alike (review round 5 of 0.5.1: a patch read the other class's method as certain); never
        where the value is the class itself, whose lookup no instance's `__getattr__` answers."""
        if any(one[0] == "local" and one[2] for one in answer):
            return False
        cls, on = _classness(typed[0])
        return on != "class" and self._late(cls)

    def _late(self, cls: str) -> bool:
        """Whether an object of `cls`, whose class here defines no such member, may still answer it as the code runs:
        a `__getattr__` or `__getattribute__` here, its class's own or a base's (review rounds 3 and 4 of 0.5.1: read
        as lacking it, `x: A | B` gave `A.go` certain, and a patch of it was kept as missing though it runs). Named
        limits: a class's `__getattribute__` is read as answering only what the class lacks, its own members as
        defined; and a subclass here that defines the member is not weighed, as a test file's way (`_Ways`), a
        constructor's exactness and `__new__`'s dispatch would each need reading (review round 5 of 0.5.1)."""
        return any(self.graph.lookup(cls, name) for name in ("__getattr__", "__getattribute__"))

    def _requested(self, path: str, raw: RawUse, *, read: bool) -> list[_Reach]:
        """A member of a test's or a fixture's parameter pytest fills with a fixture's value (codegraph 0.5.0, item 1):
        of the class the fixture that answers the request (`_Fixtures._resolve`, as pytest 9.2 does) declares it
        returns or yields (`FIXTURE_VALUE`); outside the repository where pytest answers it with its own
        (`PYTEST_FIXTURES`: `capsys.readouterr()` runs pytest's code). A request no fixture here answers of another
        name may be a plugin's, or one `pytest_plugins` names here, which are not read, and reaches nothing; so does a
        parameter pytest fills with no fixture (ordinary code's), read as no use, called unresolved. A parameter
        declared `ModuleType` (uses.py's `classes`) is read by its declaration where that names a class, a class here
        among them, as any declared parameter is; else as an undeclared parameter is, by the fixture's value
        (`_DECLARED_UNTYPED`). uses.py keeps every request declared by a name so (`_Walk._declared_request`): one not
        `ModuleType` nor a type alias of it (`_declares_module`) is read as `_object` reads a declared local's, by the
        use that declaration makes (review round 1 of 0.5.5: `fx: Mod`, `Mod = ModuleType`, read the class outside)."""
        nowhere = [] if read else [_NOWHERE]
        strict = bool(raw.patcher)
        if raw.classes and not self._declares_module(path, one := raw.classes[0]):
            if one.root == "unknown":  # none: uses.py keeps a declaration it reads bound (`_candidate`)
                return nowhere
            return self._reach(path, replace(raw, root=one.root, chain=one.chain, at=one.at, classes=()), read=read)
        name = raw.chain[0]
        if not self.fixtures.asks(path, raw.user, name) or self.fixtures.unseen(path, raw.user, name):
            return nowhere
        if (held := self.fixtures._resolve(path, raw.user, name)) is None:
            return [_OUTSIDE] if name in PYTEST_FIXTURES else nowhere
        typed = self._value(f"{held}{FIXTURE_VALUE}") if held else None
        # a patch's target strict, as on any object (review round 3 of 0.5.1: a member the class lacks left no record)
        return nowhere if typed is None else self._on(typed, raw.members, strict=strict, read=read)

    # Python's own (codegraph 0.5.0, the owner's approval of 2026-12-15, amb #1257-#1262)

    def _python(self, types: tuple[str, ...], members: tuple[str, ...], *, declared: bool, read: bool) -> list[_Reach]:
        """A member of an object of a type of Python's own, one of `types`: no use, never outside, as `", ".join()`
        is; where the object may be a subclass's (`declared`), a call of a member a class here below one of the types
        defines, by its bases on up, stays as it was, unresolved (adk-review's rule, amb #1258: a
        `CaseInsensitiveDict(dict)` that defines `get`, passed where `dict[str, str]` is declared, runs its own)."""
        if read or not declared or not members:
            return [_OWN_REACH]
        if self.below is None:
            self.below = self._below()
        below = (one for name in types for one in self.below.get(name, ()))
        homes = {_file_of(one) for one in below if self.graph.lookup(one, members[0])}
        if not homes:
            return [_OWN_REACH]
        # a test file's class is weighed as a test's override is (`_settled`), any other's runs anywhere
        return [_GUARDED] if homes - self.index.tests else [(*_GUARDED[:3], tuple(sorted(homes)), False)]

    def _below(self) -> dict[str, list[str]]:
        """Each builtin type a class here has as a base, written by its bare name (`class C(dict)`), and every class
        below it here, through the bases each resolves to (`Graph._subclasses`), once each."""
        found: dict[str, list[str]] = {}
        for cls, bases in self.graph._bases.items():
            for target, written in bases:
                if not target and written in BUILTIN:
                    found.setdefault(written, []).append(cls)
        for name, held in found.items():
            found[name] = list(dict.fromkeys([*held, *(one for cls in held for one in self.graph._subclasses(cls))]))
        return found

    def _called(
        self, path: str, chain: tuple[str, ...], among: Collection[str], place: _Place | _Reach | None = None
    ) -> str:
        """The standard library's function among `among` a call of `chain` is, by its dotted name as the file imports
        it, where no file here answers it: what `chain` reaches from `place`, else from the module's top, is outside.
        One reading for a call whose result is read apart (`_member`'s `_APART`: a final type of Python's own,
        `_FINAL`, `re`'s, or of no class the callee says, `_UNTYPED`) and for one that may return its argument
        (`_passing`); "" for any other, a file here answering `import re` among them."""
        name = self.graph._imported_as(path, ".".join(chain))
        if name not in among or not self._of_stdlib(path, chain[0]):
            return ""
        if place is None:
            reached = self._reach(path, RawUse("", 0, "", "annotation", "module", chain))
        else:
            reached = self._walk(place)
        return name if reached == [_OUTSIDE] else ""

    def _of_stdlib(self, path: str, name: str) -> bool:
        """Whether the import binding `name` in `path` is of a standard library module, no file here answering it."""
        module = self.graph._imported_as(path, name).partition(".")[0]
        return module in _STDLIB

    def _top(self, path: str, chain: tuple[str, ...], *, builtin: bool) -> _Place | _Reach | None:
        """A name of the module's top: `import a.b` binds `a.b` as well as `a`, read first; else what `_follow` finds,
        the module's own definition, an import's or a star's."""
        bound = self.index._bindings(path) if len(chain) > 1 else {}  # asked only of a dotted name
        for cut in range(min(len(chain), PARTS_READ), 1, -1):
            if (key := ".".join(chain[:cut])) in bound:
                held = bound[key]
                if chain[0] in self.index.defined[path]:  # `import pkg.mod` and `pkg = None`: bound two ways
                    return _NOWHERE
                if held is None or bound.get(chain[0]) is None:
                    return self._unbound(path, 0, chain[0])
                return ("module", held[0], chain[cut:])
        found = self.index._follow(path, chain[0], 0)
        if found is not None and found != _UNKNOWN:
            return _placed(found, chain[1:])
        if found is None and builtin:  # Python's own: no star passes it on
            return None
        if chain[0] in self.index.defined[path]:  # defined, and imported or passed on by a star run after it
            return _NOWHERE
        return self._unbound(path, 0, chain[0])

    def _unbound(self, path: str, line: int, name: str) -> _Reach:
        """A name its imports bind to nothing `_follow` reaches: outside the repository where each names a module
        outside, ambiguous where each is the one import two files answer, the file it names where one import here binds
        it alone and no star may bind it too (a name that module binds two ways, or not, or a module not read); else
        nothing, as for a name two imports bind."""
        held = self._binders_of(path).get((line, name), [])
        statuses = {one.status for one in held}
        if held and statuses == {"external"}:
            return _OUTSIDE
        if len({(one.status, one.candidates) for one in held}) == 1 and held[0].status == "ambiguous":
            return ("ambiguous", "", "", held[0].candidates, False)
        targets = {one.target for one in held if one.local}
        alone = line or not self.index._stars_of(path, typing=True)  # a function's own, or no star may bind it too
        if statuses and statuses <= {"local", "missing"} and len(targets) == 1 and alone:  # `missing` where each is
            return ("missing" if statuses == {"missing"} else "local", targets.pop(), "", (), False)
        return _NOWHERE

    def _binders_of(self, path: str) -> dict[tuple[int, str], list[Import]]:
        """The file's imports, each by the line it stands at (0 for one at the module's top) and the name it binds, and
        the records they resolved to: why a name bound to nothing here reaches nothing, outside the repository or
        ambiguous, is said by them."""
        if (held := self.binders.get(path)) is None:
            held = self.binders[path] = defaultdict(list)
            for one in _imports_of(self.graph, path):
                if one.name != "*":
                    held[one.line if one.lazy else 0, one.bound].append(one)
        return held

    def _imported(self, path: str, line: int, chain: tuple[str, ...]) -> _Place | _Reach:
        """A name a function's own import binds, at `line`, read as the module's imports are (`_binds`)."""
        if (raws := self.raws.get(path)) is None:
            raws = self.raws[path] = {(one.line, one.bound): one for one in self.index.facts[path].imports}
        raw = raws.get((line, chain[0]))
        bound = dict(self.index._binds(path, raw)) if raw is not None else {}
        for cut in range(min(len(chain), PARTS_READ), 0, -1):
            if (key := ".".join(chain[:cut])) in bound:
                held = bound[key]
                if held is None:
                    return self._unbound(path, line, chain[0])
                return self._missed(path, line, chain[0], self._led(held, chain[cut:]))
        return _NOWHERE

    def _missed(self, path: str, line: int, name: str, reached: _Place | _Reach) -> _Place | _Reach:
        """What a function's own import of `name` leads to, `missing` where it reaches only the file of an import whose
        status is `missing`, as `_unbound` reads one at the module's top (codegraph 0.5.0, item 11)."""
        if len(reached) != 5 or reached[0] != "local" or reached[2]:
            return reached
        held = self._binders_of(path).get((line, name), [])
        if held and all(one.status == "missing" and one.target == reached[1] for one in held):
            return ("missing", *reached[1:])
        return reached

    def _led(self, held: _Bound, rest: tuple[str, ...]) -> _Place | _Reach:
        """Where an import's binding leads: the module itself, or the name in it followed on, else its module's file."""
        target, inner = held
        if inner is None:
            return ("module", target, rest)
        found = self.index._follow(target, inner, 1)
        return _placed(found, rest) if found is not None and found != _UNKNOWN else ("local", target, "", (), False)

    def _loaded(self, path: str, chain: tuple[str, ...], at: int) -> _Place | _Reach:
        """A name bound to `import_module` of a literal (`uses.Root`'s `dynamic`): the module its first `at` parts name,
        as the string's own use reads it (`_module_named`), then the parts read past it, as an import's binding of the
        module leads (`_led`); outside, ambiguous or nowhere as the string is (amb #1176, against CPython 3.14)."""
        reached = self._module_named(path, chain[:at])
        return ("module", reached[1], chain[at:]) if reached[0] == "local" else reached

    def _own(self, path: str, chain: tuple[str, ...]) -> _Place | _Reach:
        """A qualified name of the file's own definitions, its longest that is one, and the parts read past it."""
        for cut in range(len(chain), 0, -1):
            if (held := f"{path}::{'.'.join(chain[:cut])}") in self.kinds:
                return ("definition", held, chain[cut:])
        return _NOWHERE

    def _walk(
        self, place: _Place | _Reach, *, strict: bool = False, read: bool = False, lenient: bool = False
    ) -> list[_Reach]:
        """A place's parts read on: a module's, then a definition's, to the deepest reached; `strict` for a patch's
        target (`_in_module`). `lenient`, a name asked for by a string, is strict of a module alone: of a value, a
        strict stop reads its class, which `hasattr(lib.ENGINE, "old")` names nowhere."""
        for _ in range(PARTS_READ + 1):  # each step reads a part, and a chain holds `PARTS_READ`
            if len(place) == 5:
                return [place]
            how, here, rest = place
            if how == "definition":
                return self._members(here, rest, strict=strict, read=read)
            if not rest or not self.index.facts[here].file.parsed:
                return [("local", here, "", (), False)]
            loose = lenient and self._binds_as_it_runs(here, rest[0])
            place = self._in_module(here, rest, strict=strict or (lenient and not loose))
        return [_NOWHERE]

    def _binds_as_it_runs(self, path: str, name: str) -> bool:
        """Whether a module may bind `name` only as its code runs, as `_may_bind` asks of an import: a loop's or a
        `with`'s target, or a text naming `globals()` and its kin. A `hasattr(lib, "on_start")` is then a use of the
        module's file, as `lib.on_start` is (review round 1 of 0.5.6). Never a package's `__init__.py` for being one,
        nor a dunder: `getattr(lib, "__version__", None)` is no use once the name is gone."""
        held = self.index.facts[path]
        return held.dynamic or name in held.loose

    def _in_module(self, path: str, rest: tuple[str, ...], *, strict: bool = False) -> _Place | _Reach:
        """A module's name, as an importer of it reads it (`_follow`), else its package's submodule of that name; else
        the module's file, where it binds the name two ways, or not at all. With `strict`, a patch's target, a name the
        module binds no way, that its own `__getattr__` (PEP 562) could not answer and that is no builtin's, which
        `mock.patch` creates on a module, reaches nothing: patching it raises AttributeError as the patch starts
        (CPython 3.14), what a comparison of two graphs looks for (amb #1180)."""
        found = self.index._follow(path, rest[0], 1)
        if found is not None and found != _UNKNOWN:
            return _placed(found, rest[1:])
        parts = self.index.parts_of.get(path)
        package = found is None and parts is not None and stem_of(path) == "__init__"
        if package and parts is not None and (sub := self.index.exact.get((*parts, rest[0]), "")) and sub != path:
            return ("module", sub, rest[1:])
        if strict and found is None and rest[0] not in BUILTIN and f"{path}::__getattr__" not in self.kinds:
            return _NOWHERE  # `mock.patch` creates a builtin's name on a module, `"pkg.mod.open"`
        return ("local", path, "", (), False)

    def _members(
        self,
        here: str,
        rest: tuple[str, ...],
        dispatch: bool = False,
        *,
        strict: bool = False,
        read: bool = False,
        valued: bool = True,
    ) -> list[_Reach]:
        """A definition's parts read as a class's members, as `lookup` finds them, to the deepest reached: past a
        function or a variable, or a member no class here defines, the definition itself, the parts left past it
        (`_stop`); a diamond's several, each. `dispatch`, an object's member's (`_object`), stays where the use stops
        at `here` itself, as a subclass's object may hold its own. Past a variable whose value is of one class
        (`_value`), or is a class itself (a type alias, `_itself`), the rest are that object's members (`_on`), and the
        variable is read (`passed`); not `valued`, an object's attribute `here` is, whose class `_attribute` read
        already."""
        for at, part in enumerate(rest):
            if (at or valued) and self.kinds.get(here) == "variable" and (typed := self._valued(here)) is not None:
                self.passed.append((here, len(rest) - at))
                return self._on(typed, rest[at:], strict=strict, read=read)
            if self.kinds.get(here) != "class" or not (found := self.graph.lookup(here, part)):
                return [self._stop(here, dispatch and not at, past=True)]
            self.on = "class"  # the class itself, reached as a definition, holds the part (`C.m`, `obj.Inner.m`)
            if len(found) > 1 or at == len(rest) - 1:
                return [self._stop(one, False, past=at < len(rest) - 1) for one in found]
            here = found[0]
        return [self._stop(here, dispatch, past=False)]

    def _stop(self, symbol: str, dispatch: bool, *, past: bool) -> _Reach:
        """What a use reaches at the definition `symbol`: it, where the use's name ends there. Where parts are left past
        it, the use reads it, and what the rest reaches is the status, never `symbol`: what no class here defines is
        outside the repository where `symbol` is a class with a base outside (`_outside`, as `_object` reads an
        object's member), and otherwise no graph resolves it, as a function's or a variable's value's type is not
        followed. A class only by its kind, as the walk took it: a name a branch binds otherwise, `c_int = c_long`
        beside `class c_int(_SimpleCData)`, is a variable, whose bases `Inherit` still holds (23 calls of the standard
        library and site-packages, measured)."""
        if not past:
            return ("local", "", symbol, (), dispatch)
        status = self._outside(symbol)[0] if self.kinds.get(symbol) == "class" else "unresolved"
        return (status, "", symbol, (), dispatch)

    def _object(
        self,
        place: _Place | _Reach,
        members: tuple[str, ...],
        dispatch: bool,
        *,
        strict: bool = False,
        read: bool = False,
        on: str = "",
    ) -> list[_Reach]:
        """A member of an object of the class `place` names: `lookup`'s on that class, then read on; outside the
        repository where the class is, unresolved where it is no class here or defines no such member. A type whose
        name goes on past a definition is no class here, whatever that definition is: what `Model.model_validate()`
        or a classmethod returns has no type the code declares (a golden case), and `x: Model.Missing` names none
        `lookup` finds. Read as `Model`'s object, `asked.files` reached `Model.files` (the fix of calls past a
        definition found it: 159 sites in the standard library, site-packages and 6 repositories; pydantic's factories
        most). With `strict`, a patch's target, a member the class here does not define is a stop at the class with
        the member left (`_stop`), so that `of` keeps it apart from a member of an object of no class known, no use.

        With `read`, a member read, not called: one of an object of no class known here is no use, as an untyped
        local's is, and one the class here does not define, no base outside, is unresolved, kept as a patch's strict
        read is: a graph of the code after a change holds it, so a comparison with the graph before pairs it and finds a
        renamed method read, `return self.go`, broken (review round 2 of 0.4.1, CPython 3.14: AttributeError); where a
        base is outside, it is outside, as Python may find it there; a member every object holds (`_EVERY_OBJECT`), no
        base outside, is no use, as it was."""
        nowhere = [] if read else [_NOWHERE]
        # the class is read where the object was made or declared, by its own uses there: a definition its name
        # passes through (`self.repo` of `x = self.repo.make()`) is no read of this use's
        kept, self.passed = self.passed, []
        classes = self._walk(place)
        self.passed = kept
        if len(classes) != 1 or classes[0][0] != "local":
            kept = [one for one in classes[:1] if one[0] in ("external", "ambiguous") and not _past(one)]
            return kept or (nowhere if classes else [])
        cls = classes[0][2]
        itself = _ITSELF if on == "class" else "" if on == "object" else _EITHER  # what the bindings say (uses.py)
        if self.kinds.get(cls) == "variable" and (aliased := self._aliased(cls)):  # a type alias's class (uses.py)
            return self._through_alias(aliased, itself, members, dispatch, strict=strict, read=read)
        if self._generated(cls):  # contextlib's object: what its `__enter__` gives is what the function yields
            return nowhere if members[0] in ENTERING else [_OUTSIDE]
        if self.kinds.get(cls) != "class":  # a function's declared return, its object's class (`_value`)
            typed = self._value(cls) if self.kinds.get(cls) in _CALLABLE else None
            return nowhere if typed is None else self._on(typed, members, strict=strict, read=read)
        return self._on((f"{itself}{cls}", dispatch), members, strict=strict, read=read)

    def _generated(self, symbol: str) -> bool:
        """Whether a function's call gives `contextlib`'s own object: its outermost decorator, past `staticmethod` and
        its kin, is `contextlib.contextmanager` or `asynccontextmanager` by the file's imports. A `with` over it runs
        contextlib's `__enter__` and `__exit__`, outside the repository (review round 1 of 0.5.6: read as calls no
        graph resolves, a class made such a function left each `with` over it broken in `diff`, where CPython 3.14 runs
        it)."""
        if (held := self.generators.get(symbol)) is None:
            return False
        path, name = held
        return bool(self._called(path, tuple(name.split(".")), _GENERATORS))

    def _through_alias(
        self,
        aliased: tuple[tuple[str, bool], ...],
        itself: str,
        members: tuple[str, ...],
        dispatch: bool,
        *,
        strict: bool,
        read: bool,
    ) -> list[_Reach]:
        """`members` of an object a type alias names (`_aliased`): declared, `x: Alias`, each class's, a subclass's
        object maybe, as a declared union's members are read where the alias names two classes or more (`_joined`);
        made, `Alias()`, its one class's exactly, where the alias is the class itself, else of no class known, as
        Python calls no `type` statement, union or `Optional` (TypeError, CPython 3.14). Declared, an alias that names
        `types.ModuleType` is of no class known, as a declaration of it is (`_DECLARED_UNTYPED`; review round 1 of
        0.5.5: `x: Mod` read the class outside, each call `external`); made, `Mod("m")`, a module of no file,
        outside."""
        if dispatch and any(_module_type(cls) for cls, _only in aliased):
            return [] if read else [_NOWHERE]
        if dispatch and len(aliased) > 1:
            return self._joined(((f"{itself}{cls}", True) for cls, _only in aliased), members, strict=strict, read=read)
        if dispatch or not aliased[0][1]:
            return self._on((f"{itself}{aliased[0][0]}", dispatch), members, strict=strict, read=read)
        return [] if read else [_NOWHERE]

    def _on(self, typed: tuple[str, bool], members: tuple[str, ...], *, strict: bool, read: bool) -> list[_Reach]:
        """`members` read on an object of the class `typed` names, a subclass's where it dispatches: `lookup`'s on
        it, then read on; outside the repository where the class is (`_OUTSIDE_CLASS`, `_class_of`). Past an attribute
        or a class's variable whose value's class every assignment and declaration of it agree on (`_attribute`), the
        rest are that object's, and the attribute is read (`passed`). Each step reads a part, so at most
        `PARTS_READ` deep. A constructor's object of a class whose `__new__` is defined here, its own or a base's, may
        be a subclass's: anyio's `Event()` returns its backend's `Event` (codegraph 0.5.0, a hand check of item 1)."""
        cls, dispatch = typed
        cls, self.on = _classness(cls)
        if cls.startswith(_OUTSIDE_CLASS):
            return [_OUTSIDE]
        if cls.startswith(_MODULE):  # a module's names, as an import's binding of it reads them
            self.on = ""
            return self._walk(("module", cls[1:], members), strict=strict, read=read)
        if cls.startswith(_PYTHON_CLASS):
            return self._python(tuple(cls[1:].split("|")), members, declared=dispatch, read=read)
        if (
            members[0] in ENTERING
        ):  # what the object's `__enter__` (`__aenter__`) declares it returns: a `with`'s target
            name = members[0].removesuffix("()")
            entered = [one for one in self.graph.lookup(cls, name) if self.kinds.get(one) in _CALLABLE]
            if len(entered) != 1 or len(members) < 2 or (held := self._value(entered[0])) is None:
                return [] if read else [_NOWHERE]
            return self._on(held, members[1:], strict=strict, read=read)
        if not dispatch and (made := self.made.get(cls)) is None:
            made = self.made[cls] = bool(self.graph.lookup(cls, "__new__"))
        dispatch = dispatch or bool(made)
        if not (found := self.graph.lookup(cls, members[0])):
            if strict and (self.on == "class" or not self._late(cls)):  # a patch its object may answer runs
                return [self._stop(cls, dispatch, past=True)]
            reached = self._outside(cls)
            every = _EVERY_TYPE if self.on == "class" else _EVERY_OBJECT
            return [] if read and reached == _NOWHERE and members[0] in every else [reached]
        variable = len(found) == 1 and len(members) > 1 and self.kinds.get(found[0]) == "variable"
        if variable and (held := self._attribute(cls, members[0], dispatch)) is not None:
            self.passed.append((found[0], len(members) - 1))
            return self._on(held, members[1:], strict=strict, read=read)
        return [held for one in found for held in self._members(one, members[1:], dispatch, valued=False)]

    # What class a definition's value is of (codegraph 0.5.0, item 1, amb #1214/#1215)

    def _value(self, symbol: str) -> tuple[str, bool] | None:
        """The one class every declaration and assignment of `symbol`'s value gives (a variable's, a class's, a
        function's return), and whether a subclass's object may be it; None where none gives one, or two classes are
        given, or one is of no class read here (`RawType`'s `unknown`). A value whose class rests on itself is of none.
        Asked while another is read (`_settle`), a value not read yet is noted to be read first, None meanwhile."""
        if symbol in self.values:
            return self.values[symbol]
        if self.waiting is None:
            return self._settle(symbol)
        if symbol not in self.waiting:  # one waiting on its own reading rests on itself: none
            self.needs.append(symbol)
        return None

    def _settle(self, symbol: str) -> _Typed:
        """`symbol`'s value, each value its reading rests on read first, with an explicit stack, never by recursion: a
        function's undeclared return may rest on another's, as deep as the code goes (the owner's approval of
        2026-12-17: the prototype's 500 helpers, each returning the next one's call, raised RecursionError). A reading
        that asked for a value not read yet (`needs`) keeps nothing (`_once`), and runs again once those are read;
        one asked for while it waits rests on itself, and is of none, as a reading that asks for itself was."""
        stack, self.waiting = [symbol], set()
        try:
            while stack:
                top = stack[-1]
                if top in self.values:
                    self.waiting.discard(stack.pop())
                    continue
                self.waiting.add(top)
                self.needs = []
                held = self._agreed(self.typed.get(top, []))
                if held is None and f"{top}{MODULE_RETURN}" in self.typed:  # `-> ModuleType`: what its returns give
                    held = self._module_returned(top)
                if needs := [one for one in dict.fromkeys(self.needs) if one not in self.values]:
                    stack += reversed(needs)
                    continue
                self.values[top] = held
        finally:
            self.waiting, self.needs = None, []
        return self.values[symbol]

    def _module_returned(self, symbol: str) -> _Typed:
        """The module a function's or a fixture's value declared `types.ModuleType` is, where every return names the
        same one, read as an undeclared return is (uses.py's `MODULE_RETURN`, `_DECLARED_UNTYPED`); CPython 3.14
        passes the module `import_module` gives. None where the declaration is another (a class here named
        `ModuleType`, read as before)."""
        if not all(self._declares_module(path, one) for path, one in self.typed.get(symbol, [])):
            return None
        held = self._agreed(self.typed.get(f"{symbol}{MODULE_RETURN}", []))
        return held if held is not None and held[0].startswith(_MODULE) else None

    def _declares_module(self, path: str, one: RawType) -> bool:
        """Whether a `RawType` declares the standard library's `types.ModuleType` (`_DECLARED_UNTYPED`), asked as
        `_member` asks a use's (`_called`): one reading, so the two never part; or a type alias that names it alone,
        as deep as its chain goes (`_aliased`: `Mod = ModuleType`, `type TS = ModuleType`, review round 1 of 0.5.5)."""
        if one.exact:
            return False
        if self._called(path, one.chain, _DECLARED_UNTYPED):
            return True
        reached = self._one_reach(path, one, one.chain)
        if reached is None or reached[0] != "local" or self.kinds.get(reached[2]) != "variable":
            return False
        aliased = self._aliased(reached[2])
        return bool(aliased) and all(_module_type(cls) for cls, _only in aliased)

    def _valued(self, variable: str) -> tuple[str, bool] | None:
        """What a variable's value is, read past it (`_members`): an object of one class (`_value`), or the class
        itself a type alias is (`Alias.make()`, CPython 3.14: `Alias.make is Repo.make`); none while a type alias's own
        value is read (`naming`), so that no alias is read by recursion: an alias of an alias's or of a variable's
        value's member is not read (a limit, named)."""
        if self.naming:
            return None
        if (typed := self._value(variable)) is not None:
            return typed
        held = self._alias_class(variable, made=True)
        return None if held is None else (f"{_ITSELF}{held[0]}", False)

    def _aliased(self, symbol: str) -> tuple[tuple[str, bool], ...]:
        """The classes a type alias names (uses.py's `ALIASED`, the owner's approval of 2026-12-17), each with whether
        the alias is a declared type's alone, never the class itself (a `type` statement, a union, `Optional`, at any
        step of a chain): a class here or one outside the repository, read by its name alone, or each class another type
        alias it names gives, as deep as the chain goes. Each alias a part names is read first, with an explicit stack,
        never by recursion (no recursion over input: a chain of thousands builds), so each step holds the one-step
        alias's guards, bound once at its module's top, under no condition, no star or `global` binding it again
        (uses.py's `_aliased`); one that comes back to an alias being read names none, as Python raises NameError at the
        chain's first line. None where any part names neither: an alias of an alias's or of a variable's value's member
        is not read (`naming`, a limit, named). Each read once, and kept as read: an alias's reading rests on no value
        `_settle` waits for, as `naming` stops `_valued` and its `RawType`s name a module's names alone."""
        stack, steps = [] if symbol in self.aliases else [symbol], {}
        while stack:
            top = stack[-1]
            if top not in steps:
                steps[top] = self._alias_steps(top)
            waiting = next((one for one, _exact, alias in steps[top] if alias and one not in self.aliases), None)
            if waiting is not None and waiting not in steps:  # read first; one in `steps` is on the stack: a cycle
                stack.append(waiting)
                continue
            self.aliases[top] = self._alias_classes(steps[top])
            stack.pop()
        return self.aliases[symbol]

    def _alias_steps(self, alias: str) -> list[tuple[str, bool, bool]]:
        """What each part of a type alias's value names (uses.py's `ALIASED`: the one class, or a union's each), with
        whether it was written as the class itself (`RawType.exact`) and whether it is another type alias, read in its
        place (`_alias_classes`): read by its name alone, no variable's value read on the way (`naming`), a class here
        or outside (`_outside_class`, read as the class itself, so `types.ModuleType` is kept where a `type` statement
        or a union names it, for `_declares_module` and `_through_alias` to read, review round 1 of 0.5.5), never a
        function's return or a module; none where any names neither."""
        found: list[tuple[str, bool, bool]] = []
        naming, self.naming = self.naming, True
        try:
            for path, one in self.typed.get(f"{alias}{ALIASED}", ()):
                if (reached := self._one_reach(path, one, one.chain)) is None:
                    return []
                status, symbol = reached[0], reached[2]
                if status == "local" and f"{symbol}{ALIASED}" in self.typed:
                    found.append((symbol, one.exact, True))
                elif status == "local" and self.kinds.get(symbol) == "class":
                    found.append((symbol, one.exact, False))
                elif status == "external" and (held := self._outside_class(path, replace(one, exact=True))) is not None:
                    found.append((held[0], one.exact, False))
                else:
                    return []
        finally:
            self.naming = naming
        return found

    def _alias_classes(self, steps: list[tuple[str, bool, bool]]) -> tuple[tuple[str, bool], ...]:
        """A type alias's classes from its parts (`_alias_steps`), a class part its own, another alias's as read
        already: a class a declared type's alone where any step on its way was (`Kind = C` of `type C = Repo`), each
        once (`A | A` is `A`), none where an alias a part names names none or is still being read (a cycle)."""
        found: list[tuple[str, bool]] = []
        for one, exact, alias in steps:
            if not (held := self.aliases.get(one) if alias else ((one, False),)):
                return ()
            found += [(cls, only or not exact) for cls, only in held]
        return tuple(dict.fromkeys(found))

    def _alias_class(self, symbol: str, *, made: bool) -> tuple[str, bool] | None:
        """The class of an object a type alias declares (`self.repo: Alias`) or makes (`Alias()`), and whether a
        subclass's object may be it: the alias's one class; none for a union's, as for a declared union's value, nor
        for an object made by an alias Python does not call, nor for one an alias of `types.ModuleType` declares, as a
        declaration of it is (`_DECLARED_UNTYPED`, review round 1 of 0.5.5)."""
        aliased = self._aliased(symbol)
        if len(aliased) != 1 or (made and aliased[0][1]) or (not made and _module_type(aliased[0][0])):
            return None
        return aliased[0][0], not made

    def _once(self, cache: dict[Any, Any], key: object, read: Callable[..., Any], *args: Any) -> Any:
        """`cache[key]`, read once (`read(*args)`) and kept where no value the reading rests on waits to be read
        (`_settle`), else read again once those are. None stands for it while it is read, so a reading that rests on
        itself is none, and a reading not kept gives None. One rule for the readings `_settle` may run again: an
        attribute's class, a `RawType`'s."""
        if key in cache:
            return cache[key]
        asked = len(self.needs)
        cache[key] = None
        found = read(*args)
        if self.waiting is None or len(self.needs) == asked:
            cache[key] = found
            return found
        del cache[key]
        return None

    def _attribute(self, cls: str, name: str, dispatch: bool) -> tuple[str, bool] | None:
        """The one class an attribute `name` of an object of `cls` is of: every declaration and assignment of it in the
        class, the classes above it (whose methods run on it) and, where a subclass's object may be it, the classes
        below and theirs above agree (amb #1214/#1215: `self.x = Foo()` gives Foo where every method assigning it
        assigns Foo). An attribute a function outside the classes sets (`cart.billing = ...`) is not read: a limit."""
        return self._once(self.attributes, (cls, name, dispatch), self._attribute_read, cls, name, dispatch)

    def _attribute_read(self, cls: str, name: str, dispatch: bool) -> _Typed:
        """`_attribute`'s reading: what every record of the attribute on the classes it may be read on agrees on."""
        held = self._up([cls, *(self.graph._subclasses(cls) if dispatch else ())])
        return self._agreed([one for each in held for one in self.typed.get(f"{each}.{name}", [])])

    def _up(self, classes: list[str]) -> list[str]:
        """`classes` and every class above them here, in order, once each: each class's walk up
        (`Graph._superclasses`), one after another, as one walk from them all finds them."""
        return list(dict.fromkeys(one for cls in classes for one in self.graph._superclasses(cls)))

    def _agreed(self, given: list[tuple[str, RawType]]) -> tuple[str, bool] | None:
        """The one class all of `given` name, and whether a subclass's object may be it (any declared); None where
        none is given, or any names none or another (amb #1214/#1215: exactly one class, or none)."""
        classes: set[str] = set()
        itself: set[str] = set()
        dispatch = False
        for path, one in given:
            if (held := self._class_of(path, one)) is None:
                return None
            cls, on = _classness(held[0])
            classes.add(cls)
            itself.add(on)
            dispatch |= held[1]
        if len(classes) != 1:
            return None
        said = itself.pop() if len(itself) == 1 else ""  # one the class itself, another its object: not told
        mark = next(mark for mark, on in _ON.items() if on == said)
        return f"{mark}{classes.pop()}", dispatch

    def _class_of(self, path: str, one: RawType) -> tuple[str, bool] | None:
        """The class a `RawType` names, read as a use's name is from where it was written, and whether a subclass's
        object may be it: a class here by its id, one outside the repository by its name after `_OUTSIDE_CLASS`, as
        the file's import spells it (two classes outside agree only where they are spelled the same)."""
        if one.root == "unknown" and not one.via:
            return None
        return self._once(self.classes, (path, one.key), self._class_reading, path, one)

    def _class_reading(self, path: str, one: RawType) -> _Typed:
        """`_class_of`'s reading, by what the `RawType` names: what a call that may return its argument returns
        (`via`), a variable's value (`VALUE_OF`), else a class by its name."""
        if one.via:
            return self._passed_class(path, one)
        return self._named_value(path, one) if one.chain[-1:] == (VALUE_OF,) else self._class_read(path, one)

    def _named_value(self, path: str, one: RawType) -> _Typed:
        """The value a name of the module's top reaches (uses.py's `VALUE_OF`: `return PROVIDER`, a module's
        singleton, `_Walk._valued`): a variable's, read as a variable's value is read past it (`_valued`), an object of
        its one class or the class itself a type alias is; a class here itself (`return Repo`, `return Alias`, the
        owner's approval of 2026-12-17, CPython 3.14: `kind().create()` runs `Repo.create`, looked up on the class).
        None where the name reaches anything else: one outside the repository may be a function (`return loads`, a
        limit, named), and so may a variable whose value is a name outside itself (`L = loads; return L`, review round
        1 of 0.5.3: read as a class outside, `f().get()` was external), which is no class here. A limit, named: a name
        bound only under `TYPE_CHECKING` is read as bound, as every use reads it (review round 3 of 0.5.3)."""
        reached = self._one_reach(path, one, one.chain[:-1])
        if reached is None or reached[0] != "local":
            return None
        symbol = reached[2]
        if (kind := self.kinds.get(symbol)) == "class":
            return f"{_ITSELF}{symbol}", False
        if kind != "variable" or (typed := self._valued(symbol)) is None:
            return None
        cls, on = _classness(typed[0])
        return None if on == "class" and cls not in self.kinds else typed

    def _annotation(self, path: str, line: int, root: Root, chain: tuple[str, ...], at: int) -> list[_Reach]:
        """What a name reaches, read as an annotation of its line is, apart from the use being read: what that use
        passes through (`passed`) and what its last member is looked up on (`on`) kept as they were."""
        kept, on, self.passed = self.passed, self.on, []
        reached = self._reach(path, RawUse("", line, "", "annotation", root, chain, at=at))
        self.passed, self.on = kept, on
        return reached

    def _one_reach(self, path: str, one: RawType, chain: tuple[str, ...]) -> _Reach | None:
        """The one place a `RawType`'s name (`chain`, its parts) reaches, read as an annotation of its line is
        (`_annotation`); None where its root names nothing known, or where two places answer or none does."""
        if one.root == "unknown":
            return None
        reached = self._annotation(path, one.line, one.root, chain, one.at)
        return reached[0] if len(reached) == 1 else None

    def _passed_class(self, path: str, one: RawType) -> _Typed:
        """What a call returns that may be a standard library function's that returns its argument (uses.py's
        `RawType.via`): that argument's class where the callee is that function (`_passing`, `_given_back`), else the
        callee's call's result, as a constructor's object is read, a `closing` object among them."""
        called = self._passing(path, one.via)
        if called and called != CLOSING:
            return self._given_back(path, replace(one, via=()), called)
        return self._class_of(path, RawType(one.owner, one.line, "module", one.via, 0, True))

    def _class_read(self, path: str, one: RawType) -> tuple[str, bool] | None:
        """`_class_of`'s reading, the class itself (`type[C]`, uses.py's `CLASS_OF`) or either (`EITHER_OF`) marked
        before it (`_ITSELF`, `_EITHER`), as a declaration says, whatever the class reads as. A variable a type alias
        binds is read as its class (`_alias_class`)."""
        if one.chain and one.chain[-1] in (CLASS_OF, EITHER_OF):
            mark = _ITSELF if one.chain[-1] == CLASS_OF else _EITHER
            held = self._class_of(path, replace(one, chain=one.chain[:-1]))
            return None if held is None else (f"{mark}{_classness(held[0])[0]}", held[1])
        if one.root == "python":
            return f"{_PYTHON_CLASS}{'|'.join(one.chain)}", not one.exact
        reached = self._one_reach(path, one, one.chain)
        return None if reached is None else self._reached_class(path, one, reached)

    def _reached_class(self, path: str, one: RawType, reached: _Reach) -> _Typed:
        """`_class_read`'s reading of the one place a `RawType`'s name reaches: one outside (`_outside_class`), a
        function's return (`_value`, declared or not), a type alias's class (`_alias_class`), a class here; and a
        module, where `import_module` of a literal names one here (`dynamic`, `_MODULE`)."""
        status, target, symbol, _candidates, _dispatch = reached
        if status == "external":
            return self._outside_class(path, one)
        kind = self.kinds.get(symbol) if status == "local" else None
        if kind in _CALLABLE:  # its call's result: its return
            return self._value(symbol)
        if kind == "variable":  # a type alias's class
            return self._alias_class(symbol, made=one.exact)
        if kind == "class":
            return symbol, not one.exact
        module = status == "local" and not symbol and target and one.root == "dynamic"
        return (f"{_MODULE}{target}", False) if module else None

    def _outside_class(self, path: str, one: RawType) -> _Typed:
        """A `RawType`'s class outside the repository, by its name as the file's import spells it: a final type of
        Python's own (`_FINAL`), of no class known (`_UNTYPED`), else the class outside."""
        name = self.graph._imported_as(path, ".".join(one.chain))
        if name in _FINAL:
            return (f"{_PYTHON_CLASS}{_FINAL[name]}", False) if self._of_stdlib(path, one.chain[0]) else None
        if name in _UNTYPED:  # `self.m = importlib.import_module(...)`: of no class known, never outside
            return None
        if name in _DECLARED_UNTYPED and not one.exact:  # `m: ModuleType`: a module, which may be a file here
            return None
        return f"{_OUTSIDE_CLASS}{name}", not one.exact

    def _super(self, path: str, chain: tuple[str, ...], members: tuple[str, ...], on: str) -> list[_Reach]:
        """`super().m` in a method: `lookup`'s answer on each base of the method's class here, read on; looked up
        for what the method's first parameter is (`on`, uses.py's `_Scope.receives`): its object, or in a class
        method its class."""
        cls = f"{path}::{'.'.join(chain)}"
        bases = [base for base, _written in self.graph._bases.get(cls, ()) if base]
        if not (found := {held for base in bases for held in self.graph.lookup(base, members[0])}):
            return [self._outside(cls)]
        self.on = on
        return [held for one in sorted(found) for held in self._members(one, members[1:])]

    def _outside(self, cls: str) -> _Reach:
        """A member no class here defines for `cls`: outside the repository where a base up its walk is no class here,
        as Python finds it there, the reading `open_bases` gives (`self.assertEqual` of a `TestCase`, 5% of the call
        sites of codegraph, adk-spec and adk-review, measured); else unresolved, as a member set at run time may be."""
        return _OUTSIDE if self.graph.open_bases(cls) else _NOWHERE

    def _module_named(self, path: str, parts: tuple[str, ...]) -> _Reach:
        """A module a string names, imported at run time: read as an absolute import of it from the file."""
        status, target = self.index.one(path, 0, parts)
        if status == "local":
            return ("local", target, "", (), False)
        if status == "ambiguous":
            return ("ambiguous", "", "", tuple(sorted(self.index.found(path, parts))), False)
        return (status, "", "", (), False)

    def _patched(self, path: str, parts: tuple[str, ...]) -> _Place | _Reach:
        """A patch's target a dotted string names, as `mock.patch` finds it (`pkgutil.resolve_name`): its longest module
        before its last part, read as an absolute import of it from the file, then the names and members past it
        (`_walk`); outside the repository, or ambiguous, as that import is. pytest's `monkeypatch` takes each part as
        an attribute first and imports a submodule only where none is, which `_in_module` reads so too."""
        for cut in range(len(parts) - 1, 0, -1):
            status, target = self.index.one(path, 0, parts[:cut])
            if status == "local":
                return ("module", target, parts[cut:])
            if status == "ambiguous":
                return ("ambiguous", "", "", tuple(sorted(self.index.found(path, parts[:cut]))), False)
        return _OUTSIDE

    def _target(self, one: _Reach) -> _Reach:
        """A patch's target where its walk stopped at a definition with parts left (`_stop`): past a class that defines
        no such member here, nothing, outside the repository where a base is (`_outside`), as patching it raises
        AttributeError (CPython 3.14); past a function or a variable, whose value's type is not followed, a read of it,
        as any read past one is (`_as_read`)."""
        return (one[0], "", "", (), False) if self.kinds.get(one[2]) == "class" else _as_read(one)

    def _patches(self, path: str, raw: RawUse) -> bool:
        """Whether a patch's callee is a patch (amb #1180, #1187): `monkeypatch` or `mocker` where pytest passes its
        own or a plugin's (`_Fixtures.passed`); any other callee where every import that runs and binds its first name
        in the file names `unittest.mock`'s `patch` or `patch.object`, or the `mock` package's from outside the
        repository, and no star import may bind it otherwise (`_star_holds`). A name two imports bind differently, a
        helper here named `patch` or a local `mock.py`, is never one. Kept by file and callee."""
        if raw.patcher[0] in PATCHING:
            return self.fixtures.passed(path, raw.user, raw.patcher[0])
        key = (path, raw.patcher)
        if (held := self.patchers.get(key)) is None:
            held = self.patchers[key] = self._patcher(path, raw.patcher)
        return held

    def _patcher(self, path: str, patcher: tuple[str, ...]) -> bool:
        head = patcher[0]
        imports = [one for one in _imports_of(self.graph, path) if one.bound == head and one.name != "*"]
        imports = [one for one in imports if not one.type_checking]
        named = {".".join((_spelled(one), *patcher[1:])) for one in imports}
        if len(named) != 1 or (name := named.pop()) not in _PATCHERS:
            return False
        if not name.startswith("unittest.") and any(one.status != "external" for one in imports):
            return False  # a `mock` here is no package's
        return not any(self.index._star_holds(path, one, head) for one in self.index._stars_of(path))


def _imports_of(graph: Graph, path: str) -> tuple[Import, ...]:
    """A file's imports: the graph's are in order by file, so a file's are found by bisection."""
    imports = graph.imports
    start = bisect_left(imports, path, key=_path_of)
    return imports[start : bisect_right(imports, path, lo=start, key=_path_of)]


def _path_of(one: Import) -> str:
    return one.path


def _as_inherited(base: str | None, reached: tuple[_Reach, ...]) -> tuple[_Reach, ...]:
    """A class's base as `Inherit` resolves it, `base` its target, read where Python reads it: a definition only where
    it finds one."""
    if base is None:  # no `Inherit` holds it: a class defined again in one list, the earlier one's (`_forget`)
        return reached
    # `Inherit` found no definition: none is read, whether the base's name ends at one or goes on past it, or reaches
    # a module's file alone, through an import `missing` too (codegraph 0.5.0)
    return tuple(_NOWHERE if one[0] in ("local", "missing") or _past(one) else one for one in reached[:1])


#: A use's kind, status and target where it reads a definition: what `_Uses.of` writes before the definition's id.
_READ = ("read", "local", "")


def _between(held: list[list[_Reach]]) -> list[_Reach]:
    """What a member reaches on an object of one of several classes, each class's answer in `held`: every definition
    they reach, `ambiguous` between two or more, a "may" as an import two files answer is, else `local` (one class's
    method inherited by each). A class whose object lacks the member, no base outside, raises there (CPython 3.14:
    AttributeError) and adds none. Where no class here holds it, today's rule: outside where a class's answer is
    outside, else the first's (unresolved). It dispatches where a subclass's object may be any class's (a declared
    type, not a constructor's): each candidate's overrides may run. A candidate set holds this project's classes
    alone: where one class here holds the member, an outside class's answer beside it is not kept."""
    reached = [one for each in held for one in each if one[0] == "local" and one[2]]
    symbols = sorted({one[2] for one in reached})
    dispatch = any(one[4] for one in reached)
    if len(symbols) > 1:
        return [("ambiguous", "", "", tuple(symbols), dispatch)]
    if symbols:
        return [("local", "", symbols[0], (), dispatch)]
    outside = [one for each in held for one in each if one[0] == "external"]
    return outside[:1] or held[0]


def _written_up_to(name: str, left: int) -> str:
    """A use's name as written, without its last `left` parts: `self.billing` of `self.billing.charge`."""
    return name.rsplit(".", left)[0]


def _classness(cls: str) -> tuple[str, str]:
    """A class's id or name as `_Uses._class_of` gives it, without what marks its value the class itself or either
    (`_ITSELF`, `_EITHER`), and what `Use.on` says of a member looked up on that value."""
    mark = cls[:1] if cls[:1] in (_ITSELF, _EITHER) else ""
    return cls[len(mark) :], _ON[mark]


def _module_type(cls: str) -> bool:
    """Whether a class as `_Uses._outside_class` names one is one a declaration of says no class (`_DECLARED_UNTYPED`):
    the standard library's `types.ModuleType`, as a type alias names it (`_Uses._aliased`)."""
    return cls[:1] == _OUTSIDE_CLASS and cls[1:] in _DECLARED_UNTYPED


def _past(one: _Reach) -> bool:
    """Whether a use stopped at a definition with parts of its name left (`_Uses._stop`): no other reach that is not
    `local` names a definition."""
    return one[0] != "local" and bool(one[2])


def _as_read(one: _Reach) -> _Reach:
    """A reach as a read of what it reached: a stop with parts left, the definition it stopped at."""
    return ("local", "", one[2], (), one[4]) if _past(one) else one


def _past_rows(head: tuple, reached: list[_Reach]) -> list[tuple]:
    """The fields of the `Use`s of a use, `head` its path, user, line, name and kind, that stopped at each definition
    of `reached` with parts of its name left: a call or a decorator (`model._CALLS`) reads each, and is itself a call
    of what the rest reaches, which no graph resolves; any other kind reads each, as a read of a member past one
    always did (an attribute's `self.config.timeout`)."""
    if head[4] not in _CALLS:
        return [(*head, *_as_read(one)) for one in reached]
    reads = [(*head[:4], "read", *_as_read(one)) for one in reached]
    return reads + [(*head, one[0], "", "", (), False) for one in reached]


def _implied(rows: list[tuple], on: str) -> list[tuple]:
    """The rows of a call the code does not write (`RawUse.implied`): the calls alone, as the item a `with` manages is
    read by its own record, and none outside the repository, which says nothing the code does (codegraph 0.5.6, amb
    #1583, #1585). Python looks the method up on the object's class, so a class itself managed, `with Repo:`, runs none
    of its own: unresolved (CPython 3.14: TypeError)."""
    calls = [one for one in rows if one[4] == "call" and one[5] != "external"]
    return [(*one[:5], *_NOWHERE) for one in calls] if on == "class" else calls


def _placed(found: _Found, rest: tuple[str, ...]) -> _Place:
    file, ident = found
    return ("definition", ident, rest) if ident else ("module", file, rest)


#: The fixtures pytest 9.2 holds itself (`pytest --fixtures` in an empty folder), `request`, and those of its own
#: `pytester` plugin: a request of one reaches no code here, unless a fixture here of that name overrides it.
PYTEST_FIXTURES = frozenset(
    {
        "cache",
        "capfd",
        "capfdbinary",
        "caplog",
        "capsys",
        "capsysbinary",
        "capteesys",
        "doctest_namespace",
        "linecomp",
        "LineMatcher",
        "monkeypatch",
        "pytestconfig",
        "pytester",
        "record_property",
        "record_testsuite_property",
        "record_xml_attribute",
        "recwarn",
        "request",
        "subtests",
        "testdir",
        "tmp_path",
        "tmp_path_factory",
        "tmpdir",
        "tmpdir_factory",
    }
)


def _under(path: str, folder: str) -> bool:
    """Whether `path` is in `folder` or below it, `.` the root."""
    return folder == "." or path.startswith(f"{folder}/")


class _Fixtures:
    """pytest's fixtures, each request a `fixture` use, resolved as pytest 9.2 resolves it (checked with its own
    `--fixtures-per-test`): a fixture is a function a decorator marks that the module's imports make `pytest.fixture`
    or `pytest_asyncio.fixture`, which wraps it, with or without a call (one bound to a name at the module's top and
    applied by it among them), by its `name=` or the name its module binds it by (an import's `as` among them); a
    parameter of a test (a `test*` function in a file the caller's rule marks a test, at the top or in `Test*` classes)
    or of a fixture requests the fixture of its name, unless a `parametrize` mark of its class, a class around it or a
    base of either gives it as a value; a `pytest.mark.usefixtures` string, on a test, a test class, a class it inherits
    from or a test module's `pytestmark`, requests one too, a module's or a class's looked up from the class of each
    test below it (`_spread`), and so does a `parametrize` name it passes to a fixture (`indirect`), and
    `request.getfixturevalue` of a literal name in a test's or a fixture's code where pytest passes it its own `request`
    (`_requests`, uses.py's `_fixture_values`; amb #1247, yes in #1249). The nearest
    answers: the test's class and its bases, in Python's method order, each class around it with its bases, its
    module's namespace (what it defines, imports or star-imports, a star passing a fixture on by the name it is bound
    by), then conftest.py in its folder and in each folder above, up to the folder of the file that configures pytest;
    a fixture requesting its own name takes the next one up. A name the module binds two ways answers unknown, as does
    a name two classes define whose order may hang on a base not read (`_class_spaces`), and the request reads
    unresolved. pytest's own fixtures (`PYTEST_FIXTURES`) reach nothing; a name no fixture here answers is unresolved, a
    plugin's or one `pytest_plugins` names, which are not followed. The rules of the nested classes, of the configuring
    file and of `indirect` came from review round 1 of 0.4.0, those of pytest-asyncio, of a base's marks and of a name
    bound two ways from review round 2, and those of a base's `parametrize` mark, of a star import, of a module's and a
    class's marks, of the method order and of a mark or a `fixture` call bound to a name from review round 3, each
    checked with `--fixtures-per-test`.

    An autouse fixture runs for every test in its scope: it is one use for each test module in its scope, by the
    module's own code, at line 1, and for a test class, by the class, so that a use by a test module's or a test
    class's own code stands for every test in it. Limits, each named in the guide: a fixture's own requests are read
    from where it is defined, where pytest reads them from the requesting test, so a test module's override of a fixture
    a conftest.py fixture requests is not reached through it; `usefixtures` and `parametrize` are read by their names
    alone; a fixture's `name=` that is no literal is read as none, the fixture known by its function's name; the
    file that configures pytest is the nearest one up from the test, as config.py reads it, so a run pytest configures
    from a folder above reads more conftest.py files; `pytest_plugins` is not read at all, nor `request.getfixturevalue`
    of a name made as the code runs, in a helper pytest never calls or where `request` is bound again, nor pytest's
    `python_functions` and `python_classes` options: `test*` and `Test*` are its defaults. A
    parameter of a `unittest.TestCase` method is read as a request, which pytest never passes: 140 unresolved in the
    standard library, whose own helpers fill such parameters, none in codegraph, adk-spec, adk-review,
    arjancodes-examples, netlens, adk_audit or task-service (measured for 0.4.0). The limit of a fixture's own requests
    met none of those seven's 44 (measured). A `test*` method a test class inherits is read for the class defining it
    alone (review round 3 of 0.4.0, named, not followed): one a class that is no test class defines requests nothing,
    one a test class defines is looked up from that class, and a test class whose every test is inherited has no
    autouse use of its own; in those seven, ruview, adk and adk_review_demo, one instance, arjancodes-examples'
    `PaymentContract` (emre/07_oop_and_design_principles/01_inheritance_pitfalls/test_inheritance.py), whose four
    tests three test classes inherit, 12 requests of each class's own `method` not read."""

    def __init__(self, index: _Index, graph: Graph, facts: Sequence[FileFacts]) -> None:
        self.index = index
        self.graph = graph
        self.kinds = graph._kinds
        #: Each fixture by its id: the name pytest knows it by, whether `name=` gave it, and whether it is autouse. A
        #: `name=` that is no identifier gives the fixture's id for its name, which no request names (review round 2 of
        #: 0.4.0: read as none, it took the requests of its function's name).
        self.fixtures: dict[str, tuple[str, bool, bool]] = {}
        self.own: dict[str, dict[str, str]] = defaultdict(dict)  # each module's fixtures at its top, by name
        self.classes: dict[str, dict[str, str]] = defaultdict(dict)  # each class's own fixtures, by name
        self.marks: dict[str, list[str]] = defaultdict(list)  # each class's `usefixtures` names, for `_inherited`
        self.values: dict[str, set[str]] = {}  # the names each class's own `parametrize` marks give, for `_valued`
        #: Each class's bases, in the order written (`Inherit`s are sorted by name), for `_mro`: by id, empty for one
        #: that is no definition here; `object`, every class's last, left out.
        self.bases: dict[str, list[str]] = defaultdict(list)
        targets = {(one.symbol, one.line, one.base): one.target for one in graph.inherits}
        for one in facts:
            self._defined(one, targets)
        self.spaces: dict[str, dict[str, str]] = {}
        self.binds: dict[str, _Binds] = {}
        self.chains: dict[tuple[str, str], list[dict[str, str]]] = {}
        self.mros: dict[str, list[str]] = {}
        self.unsure: dict[str, bool] = {}  # whether a class of a class's order is `_unsure`, kept with its order
        self.tests: dict[str, dict[str, int]] = {}
        #: Each file's `parametrize` names, by the test, the class or the module (`""`) its mark marks, `UNREAD` where
        #: they are not read; the files that define a `pytest_generate_tests` hook; and what `unseen` found.
        self.parametrized: dict[str, dict[str, set[str]]] = defaultdict(dict)
        for one in facts:
            for raw in one.passed:
                self.parametrized[one.file.path].setdefault(raw.qualname, set()).add(raw.name)
        self.hooks = {one.path for one in graph.symbols if one.qualname.rpartition(".")[2] == "pytest_generate_tests"}
        self.seen: dict[tuple[str, str, str], bool] = {}
        self.served: dict[str, list[str]] = {}  # the files each fixture's file may serve (`_served`)
        self.back: dict[str, set[str]] | None = None  # each file and the files that import it, made at the first ask

    def unseen(self, path: str, user: str, name: str) -> bool:
        """Whether pytest may pass `user`'s parameter `name` a value codegraph does not read, in place of its fixture's
        (review round 1 of 0.5.0: pytest 9.2 runs `Fake.get` for `client.get()` where `pytest_generate_tests` calls
        `metafunc.parametrize("client", [Fake()])`, or a `parametrize` mark imported from another module gives it): a
        `pytest_generate_tests` hook in the file, a class of it, or a conftest.py in its folder or above, which may
        parametrize any name; or a mark of the test, a class around it or its module that gives `name` or whose names
        are not read (uses.py's `UNREAD`). A fixture's parameter is what each test it serves is passed, a test
        parametrizing the name directly among them, so a fixture is weighed by every file it may serve: its own, each
        reaching it by imports and each below a conftest.py among them (`_served`), any of their marks counting. Such
        a parameter is of no class (`_Uses._requested`); its request stays. Limits, named: a hook a plugin or
        `pytest_plugins` defines, and a mark a call returns (`@cases.mark()`), are not read."""
        key = (path, user, name)
        if (held := self.seen.get(key)) is None:
            fixture = f"{path}::{user}" in self.fixtures
            parts = user.split(".")
            held = self.seen[key] = any(
                self._hooked(file) or self._gives(file, name, None if fixture else parts)
                for file in (self._served(path) if fixture else (path,))
            )
        return held

    def _hooked(self, file: str) -> bool:
        """Whether a `pytest_generate_tests` hook may run for `file`'s tests: its own, or a conftest.py's above it (a
        folder's name as it is: `.ci/conftest.py` lost its dot, review round 2 of 0.5.0)."""
        folders = [str(one) for one in PurePosixPath(file).parents]
        return file in self.hooks or any(
            ("conftest.py" if one == "." else f"{one}/conftest.py") in self.hooks for one in folders
        )

    def _gives(self, file: str, name: str, parts: list[str] | None) -> bool:
        """Whether a mark in `file` may pass `name` as a value: to the test `parts` names, by its own, a class's
        around it or the module's; or, `parts` None, to any of its tests."""
        marks = self.parametrized.get(file, {})
        if parts is None:
            held = list(marks.values())
        else:
            held = [marks.get(".".join(parts[:size]), set()) for size in range(len(parts) + 1)]
        return any(name in one or UNREAD in one for one in held)

    def _served(self, path: str) -> list[str]:
        """The files a fixture in `path` may serve: its own, each that reaches it by imports, on up (a test module
        holds a fixture it imports, by name or by a star: `from helpers import client`, review round 2 of 0.5.0), and
        below each conftest.py among them, each file below its folder. Imports are weighed whatever they take, more
        than pytest reads, never less."""
        if (held := self.served.get(path)) is None:
            if self.back is None:
                self.back = defaultdict(set)
                for file, importers in self.graph._reaching.items():
                    self.back[file].update(importer for importer, _taken in importers)
            reached = {path}
            todo = [path]
            while todo:
                for one in self.back.get(todo.pop(), ()):
                    if one not in reached:
                        reached.add(one)
                        todo.append(one)
            folders = {str(PurePosixPath(one).parent) for one in reached if PurePosixPath(one).name == "conftest.py"}
            below = {one for one in self.index.facts if any(_under(one, folder) for folder in folders)}
            held = self.served[path] = sorted(reached | below)
        return held

    def _defined(self, facts: FileFacts, targets: dict[tuple[str, int, str], str]) -> None:
        """A file's fixtures, the `usefixtures` names and the `parametrize` values each of its classes' marks give, and
        each class's bases in order."""
        path = facts.file.path
        for raw in facts.values:
            self.values.setdefault(f"{path}::{raw.qualname}", set()).add(raw.name)
        for base in facts.bases:
            own = f"{path}::{base.qualname}"
            target = targets.get((own, base.line, base.base), "")
            if target or self.graph._imported_as(path, base.base) not in _EVERY_CLASS:
                self.bases[own].append(target)
        for raw in facts.fixtures:
            ident = f"{path}::{raw.qualname}"
            decorator = self._pytest(path, raw.decorator)
            if self.kinds.get(ident) not in ("function", "method") or decorator not in _FIXTURES:
                continue
            owner, _, own = raw.qualname.rpartition(".")
            name = ident if raw.name == NO_IDENTIFIER else raw.name or own
            self.fixtures[ident] = (name, bool(raw.name), raw.autouse)
            (self.classes[f"{path}::{owner}"] if owner else self.own[path])[name] = ident
        for raw in facts.requests:
            user = f"{path}::{raw.user}"
            if raw.mark and self.kinds.get(user) == "class" and self._pytest(path, raw.mark) == _USEFIXTURES:
                self.marks[user].append(raw.name)

    def rows(self, facts: Sequence[FileFacts]) -> set[tuple]:
        """Each request a test or a fixture makes, resolved, and each autouse fixture's use by the test modules and
        classes in its scope, as `Use` takes their fields."""
        found: set[tuple] = set()
        for one in facts:
            path = one.file.path
            for raw in one.requests:
                if self._requests(path, raw):
                    found |= self._request(path, raw)
            if path in self.index.tests and one.file.parsed:
                found |= self._autouse(path, one) | self._inherited(path, one)
        return {(*row, (), row[2]) for row in found}  # no arguments, and its last line its own

    def passed(self, path: str, user: str, name: str) -> bool:
        """Whether pytest passes `user` the fixture `name` from no code here, its own or a plugin's: a test's or a
        fixture's parameter it reads as a request (`_requests`) that no fixture here answers (`_resolve`), not even
        unknown. A patch by `monkeypatch` or `mocker` is read so (`_Uses._patches`, amb #1180, #1187)."""
        return self.asks(path, user, name) and self._resolve(path, user, name) is None

    def asks(self, path: str, user: str, name: str) -> bool:
        """Whether `user`'s parameter `name` is a request pytest answers (`_requests`): a test's or a fixture's, never
        a `parametrize` value."""
        held = (one for one in self.index.facts[path].requests if one.user == user and one.name == name)
        request = next((one for one in held if not one.mark), None)
        return request is not None and self._requests(path, request)

    def _request(self, path: str, raw: RawRequest) -> set[tuple]:
        """A request resolved: a `usefixtures` mark of a module (its `pytestmark`) or a class for each test below it,
        as pytest looks it up from each test (`_spread`)."""
        if raw.mark and (not raw.user or self.kinds.get(f"{path}::{raw.user}") == "class"):
            return self._spread(path, raw)
        return self._one(path, raw)

    def _spread(self, path: str, raw: RawRequest) -> set[tuple]:
        """A module's or a class's `usefixtures` mark, looked up from the class of each test below it, as pytest looks
        it up from each test: the module's or the class's request where the test's class finds what it finds, and that
        class's, at its first line, where it finds another; the module's or the class's alone where no test is below it.
        Review round 3 of 0.4.0: it was looked up from the module, or the class, so a fixture of its name on the test's
        class, a base of it or a class between was passed over, and the farther fixture read as used."""
        mine = self._resolve(path, raw.user, raw.name)
        found: set[tuple] = set()
        for owner, line in self._owners(path).items():
            if raw.user and owner != raw.user and not owner.startswith(f"{raw.user}."):
                continue
            same = self._resolve(path, owner, raw.name) == mine
            found |= self._one(path, raw if same else RawRequest(owner, line, raw.name, raw.mark))
        return found or self._one(path, raw)

    def _owners(self, path: str) -> dict[str, int]:
        """Each class of a test module that holds a test itself, by its qualified name, with its first line, and the
        module's own code ("", at line 1) where a test is at its top. Kept by file."""
        if (held := self.tests.get(path)) is not None:
            return held
        symbols = self.index.facts[path].symbols
        firsts = {one.qualname: one.first for one in symbols if one.kind == "class"}
        owners = (one.qualname.rpartition(".")[0] for one in symbols if self._test(path, one.qualname))
        self.tests[path] = held = {owner: firsts.get(owner, 1) for owner in owners}
        return held

    def _one(self, path: str, raw: RawRequest) -> set[tuple]:
        if held := self._resolve(path, raw.user, raw.name):
            return {(path, raw.user, raw.line, raw.name, "fixture", "local", "", held, (), False)}
        if held is None and raw.name in PYTEST_FIXTURES:
            return set()
        return {(path, raw.user, raw.line, raw.name, "fixture", "unresolved", "", "", (), False)}

    def _requests(self, path: str, raw: RawRequest) -> bool:
        """Whether a request is pytest's: a fixture's or a test's parameter; a `usefixtures` mark of a test, a test
        class or a test module; a `request.getfixturevalue` call of a test or a fixture whose `request` pytest passes
        its own (`passed`: a fixture here of that name makes it none, as pytest 9.2 refuses one, "'request' is a
        reserved word for fixtures"), never of a name a `parametrize` gives as a value, which the call returns (amb
        #1247, yes in #1249). Ordinary code's parameter of a fixture's name requests nothing."""
        if raw.mark == GETFIXTUREVALUE:
            return self.passed(path, raw.user, "request") and not self._valued(path, raw)
        if not raw.mark:
            held = f"{path}::{raw.user}" in self.fixtures or self._test(path, raw.user)
            return held and not self._valued(path, raw)
        if path not in self.index.tests or self._pytest(path, raw.mark) != _USEFIXTURES:
            return False
        return not raw.user or self._test(path, raw.user) or self._test_class(path, raw.user)

    def _valued(self, path: str, raw: RawRequest) -> bool:
        """Whether a `parametrize` mark of a base of a class around a function gives its parameter as a value: pytest
        gives a class's marks to each class below it, through the MRO, wherever the base is defined, so the function
        requests no fixture by that name, as for its own class's mark, which uses.py reads (review round 3 of 0.4.0:
        `class TestQ(TestP)` under `@pytest.mark.parametrize("x", ...) class TestP` read `x` as a request)."""
        classes = raw.user.split(".")[:-1]
        if not self.values or not classes:
            return False
        around = (f"{path}::{'.'.join(classes[:size])}" for size in range(1, len(classes) + 1))
        return any(raw.name in self.values.get(base, ()) for cls in around for base in self._mro(cls)[1:])

    def _inherited(self, path: str, facts: FileFacts) -> set[tuple]:
        """Each `usefixtures` name the marks of a test class's bases give it, as pytest gives a class's marks to each
        class below it, through the MRO, wherever the base is defined: the test class's request, by the class at its
        first line, looked up from it; once a name, and never one its own marks give, which it requests already
        (review round 2 of 0.4.0: a mark was kept only where its class is a test class, so a base's was lost)."""
        found: set[tuple] = set()
        for one in facts.symbols:
            if one.kind != "class" or not self._test_class(path, one.qualname):
                continue
            own = set(self.marks.get(one.id, ()))
            names = {name for base in self._mro(one.id)[1:] for name in self.marks.get(base, ())}
            for name in names - own:
                found |= self._request(path, RawRequest(one.qualname, one.first, name, _USEFIXTURES))
        return found

    def _test(self, path: str, qualname: str) -> bool:
        """A test pytest collects by its defaults: a `test*` function or method, in `Test*` classes, of a test file; one
        a test class inherits is read for the class defining it alone, a limit named above (review round 3 of 0.4.0)."""
        *classes, name = qualname.split(".")
        kind = self.kinds.get(f"{path}::{qualname}")
        held = path in self.index.tests and kind in ("function", "method") and name.startswith("test")
        return held and all(one.startswith("Test") for one in classes)

    def _test_class(self, path: str, qualname: str) -> bool:
        kind = self.kinds.get(f"{path}::{qualname}")
        return (
            path in self.index.tests and kind == "class" and all(one.startswith("Test") for one in qualname.split("."))
        )

    def _resolve(self, path: str, user: str, name: str) -> str | None:
        """The fixture `name` is, requested by `user` at `path`, nearest first; a fixture requesting its own name takes
        the next one up (pytest's override: `def db(db)`). A test class's request, its `usefixtures` mark or its own
        `pytestmark`, is looked up from the class itself, as pytest looks it up from each of its tests (review round 1
        of 0.4.0: it was read from the module, past the class's own fixture). Empty where the nearest namespace holding
        the name binds it two ways (`_space`), None where none holds it."""
        me = f"{path}::{user}"
        spaces = self._chain(path, user if self.kinds.get(me) == "class" else user.rpartition(".")[0])
        if me in self.fixtures and self.fixtures[me][0] == name:
            at = next((index for index, held in enumerate(spaces) if held.get(name) == me), -1)
            spaces = spaces[at + 1 :]
        return next((held[name] for held in spaces if name in held), None)

    def _chain(self, path: str, owner: str) -> list[dict[str, str]]:
        """The namespaces a request at `path`, in the class `owner` (empty for none), is looked up in, nearest first:
        the class and its bases here, each class around it with its bases, the module, and conftest.py in its folder
        and in each folder above, up to the folder of the file that configures pytest, its default `confcutdir`, or
        the top. Review round 1 of 0.4.0: the classes around a nested class were not read, where pytest 9.2 reads
        them, and a conftest.py above the configuring file was, where pytest reads none (`--fixtures-per-test`). Kept
        by file and class, as each request of a module asks it."""
        if (held := self.chains.get((path, owner))) is not None:
            return held
        classes = owner.split(".") if owner else []
        around = (f"{path}::{'.'.join(classes[:size])}" for size in range(len(classes), 0, -1))
        spaces = [space for cls in around for space in self._class_spaces(cls)]
        spaces.append(self._space(path))
        folder = PurePosixPath(path).parent.parts
        cut = _nearest(self.index.roots.pytest, folder)[0]
        sizes = range(len(folder), len(cut) - 1 if cut is not None else -1, -1)
        conftests = (self.index.conftests.get(folder[:size]) for size in sizes)
        spaces += [self._space(one) for one in conftests if one is not None and one != path]
        self.chains[path, owner] = spaces
        return spaces

    def _class_spaces(self, cls: str) -> list[dict[str, str]]:
        """A class's fixtures and its bases' here, nearest first, as pytest reads the class's attributes. Where a class
        up its hierarchy writes a base that is no class here before one that is, the order of the classes here may hang
        on that base's own bases, never read: a name two of them define, neither a base of the other, is unknown, held
        empty first, and its request reads unresolved (review round 3 of 0.4.0: C3 over the classes here alone took
        another's fixture in 2 of 2,000 random hierarchies, checked against CPython; none since)."""
        order = self._mro(cls)
        spaces = [self.classes.get(one, {}) for one in order]
        if not self.unsure[cls]:
            return spaces
        defined: dict[str, list[str]] = defaultdict(list)
        for one in order:
            for name in self.classes.get(one, {}):
                defined[name].append(one)
        unknown = {name: "" for name, held in defined.items() if any(one not in self._mro(held[0]) for one in held[1:])}
        return [unknown, *spaces] if unknown else spaces

    def _unsure(self, cls: str) -> bool:
        """Whether a class writes a base that is no class here before one that is: only then may Python's order of the
        classes here differ from C3's over them alone, as the bases' own, unread, may come between."""
        known = [self.kinds.get(one) == "class" for one in self.bases.get(cls, ())]
        return False in known and True in known[known.index(False) :]

    def _mro(self, cls: str) -> list[str]:
        """A class and its bases here, nearest first, in Python's method order (C3, from the bases as written), as
        pytest reads the class's attributes and its marks; a base that is no definition here is left out, its fixtures
        not read, and where it may change the order of those here, `_class_spaces` says so. Review round 3 of 0.4.0:
        read breadth first, and the bases on one line in the order of their names, `class TestD(B, C)` with `B(A)`
        took C's fixture, where Python takes A's. Each class's order is made once its bases' are, by an explicit stack,
        as a chain of bases may be thousands long; one Python cannot make, its bases contradicting, or a cycle no code
        makes, is the class alone. Kept by class, as its marks, its requests and its autouse fixtures each ask it:
        2,000 test classes each inheriting the one before build in 0.60 s, against 0.86 s breadth first (review round
        3 of 0.4.0, measured, best of three)."""
        todo, making = [(cls, False)], set()
        while todo:
            here, made = todo.pop()
            bases = list(dict.fromkeys(one for one in self.bases.get(here, ()) if one))
            if made:
                making.discard(here)
                cycle = any(one not in self.mros for one in bases)
                self.mros[here] = [here] if cycle else _c3(here, [self.mros[one] for one in bases], bases)
                self.unsure[here] = self._unsure(here) or any(self.unsure.get(one, False) for one in bases)
            elif here not in self.mros and here not in making:
                making.add(here)
                todo += [(here, True), *((one, False) for one in bases if one not in self.mros)]
        return self.mros[cls]

    def _space(self, path: str) -> dict[str, str]:
        """A module's fixtures by name, as pytest reads its namespace: those it defines at its top, and those its
        imports that run bind, by the name they bind (a star's, those it passes on), each module read once. A fixture
        by a name the module binds two ways, a definition and an import, or one and a star run after it, as link reads
        any name (`_Index._follow`), is unknown, held empty: which binds last is not followed (review round 2 of 0.4.0:
        the definition stood over a later `from helpers import db`, which pytest takes, as Python keeps the last)."""
        if (held := self.spaces.get(path)) is None:
            held = self.spaces[path] = {name: ident for name, (ident, _bound) in self._bound(path).items()}
        return held

    def _bound(self, path: str) -> _Binds:
        """`_space`'s fixtures, each with the name the module binds it by, the function's own or an import's: a star
        passes a fixture on by that name, as any of the module's names, never by the name pytest knows it by (review
        round 3 of 0.4.0: asked by `name=`'s, it passed `@pytest.fixture(name="db") def _db()` on, which pytest never
        sees, and held `name="_x"` on a public `x` back). Each module a star imports is read before the module goes
        on, on an explicit stack of `_binding`s, never by recursion: read by recursion, a chain of 1,000 modules each
        star-importing the next raised RecursionError in `link`, and the whole graph was lost (the read-only audit of
        2026-12-23). Kept by module where read first, as `_space` asks, and where read under a star whole; a reading
        cut, here or below, where the way comes back to a module on it (`seen`), holds that way's fixtures and is not
        kept. A reading cut nowhere is the same whichever way leads to it, as a way through a module below would have
        cut it. Review round 1 of 0.5.4: kept where asked alone, a lattice of star imports, each level's two modules
        star-importing both of the next, read each module again on every way down to it, twice as often a level (36
        files took 0.35 s, a few levels more minutes, measured). A limit, named: a lattice a star-import cycle runs
        through cuts each reading of it, so it is still read on every way (a way back from its bottom to its top, 32
        files took 0.27 s, measured)."""
        if (held := self.binds.get(path)) is not None:
            return held
        stack = [(path, self._binding(path, frozenset()))]
        passed: tuple[_Binds, bool] | None = None
        while True:
            here, reading = stack[-1]
            try:
                target, seen = reading.send(passed)
            except StopIteration as done:
                stack.pop()
                held, cut = passed = done.value
                if not stack or not cut:
                    self.binds[here] = held
                if not stack:
                    return held
                continue
            passed = None if (kept := self.binds.get(target)) is None else (kept, False)
            if passed is None:
                stack.append((target, self._binding(target, seen)))

    def _binding(
        self, path: str, seen: frozenset[str]
    ) -> Generator[tuple[str, frozenset[str]], Any, tuple[_Binds, bool]]:
        """One module's `_bound`, `seen` the modules whose stars led to it: each star's module asked of `_bound` as
        `(module, seen)`, and its fixtures, sent back with whether their reading was cut, taken where it passes them
        on; and whether this reading was cut: a star to a module on the way left unread, here or below."""
        held: _Binds = {}
        cut = False
        for name, ident in self.own.get(path, {}).items():
            bound = ident.partition("::")[2]
            held[name] = ("" if self._bound_twice(path, bound) else ident, bound)
        for one in _imports_of(self.graph, path):
            if one.lazy or one.type_checking:
                continue
            star = one.name == "*" and one.local and self.index.facts[one.target].file.parsed
            cut = cut or (star and one.target in seen)
            if star and one.target not in seen:
                passed, below = yield one.target, seen | {path}
                cut = cut or below
                source = self.index.facts[one.target]
                held.update(
                    {name: each for name, each in passed.items() if name not in held and _passes(source, each[1])}
                )
            elif one.symbol in self.fixtures:
                name, named, _auto = self.fixtures[one.symbol]
                key = name if named else one.bound
                twice = self._bound_twice(path, one.bound)
                held[key] = ("", one.bound) if twice else held.get(key, (one.symbol, one.bound))
        return held, cut

    def _bound_twice(self, path: str, name: str) -> bool:
        """Whether the module at `path` binds `name` at its top two ways, so that `_Index._follow` finds it unknown."""
        return self.index._follow(path, name, 0) == _UNKNOWN

    def _autouse(self, path: str, facts: FileFacts) -> set[tuple]:
        """Each autouse fixture in a test module's scope, by the module's own code at line 1, and in a test class's, by
        the class at its first line: the nearest fixture of its name, as pytest takes it."""
        tests = [one for one in facts.symbols if self._test(path, one.qualname)]
        if not tests:
            return set()
        found = {(path, "", 1, *one) for one in self._autouses(self._chain(path, ""))}
        for one in facts.symbols:
            if one.kind == "class" and any(test.qualname.startswith(f"{one.qualname}.") for test in tests):
                spaces = self._class_spaces(one.id)
                found |= {(path, one.qualname, one.first, *each) for each in self._autouses(spaces)}
        return found

    def _autouses(self, spaces: list[dict[str, str]]) -> set[tuple]:
        """The use of each autouse fixture in `spaces`: the nearest fixture of its name, unresolved where the nearest
        namespace binds it two ways; by its function's name where its `name=` is no identifier (review rounds 1 and 2
        of 0.4.0), so that no text of the string enters the graph."""
        found = set()
        for name in {name for held in spaces for name, ident in held.items() if ident and self.fixtures[ident][2]}:
            ident = next(held[name] for held in spaces if name in held)
            written = name if name.isidentifier() else name.rpartition("::")[2].rpartition(".")[2]
            found.add((written, "fixture", "local" if ident else "unresolved", "", ident, (), False))
        return found

    def _pytest(self, path: str, written: str) -> str:
        """A decorator's or a mark's full dotted name, by the import that binds its first part (`pytest.fixture` for
        `fixture` taken from pytest); empty where no import binds it, as a name bound by nothing is pytest's never."""
        if not self.graph._binders.get((path, written.partition(".")[0])):
            return ""
        return self.graph._imported_as(path, written)


def _c3(cls: str, orders: list[list[str]], bases: list[str]) -> list[str]:
    """Python's method order for `cls` (C3, as CPython's `mro_internal` makes it), from each base's order, in the order
    the bases are written: each step takes the first head, over those orders and the list of the bases, that is in no
    list's tail; the class alone where none is, an order Python refuses with `TypeError`, so the class is never made."""
    if len(orders) == 1:
        return [cls, *orders[0]]
    lists = [*orders, bases]
    found, at = [cls], [0] * len(lists)
    tails = Counter(name for one in lists for name in one[1:])
    while heads := [one[place] for one, place in zip(lists, at, strict=True) if place < len(one)]:
        if (pick := next((one for one in heads if not tails[one]), None)) is None:
            return [cls]
        found.append(pick)
        for index, one in enumerate(lists):
            if at[index] < len(one) and one[at[index]] == pick:
                at[index] += 1
                if at[index] < len(one):
                    tails[one[at[index]]] -= 1
    return found


#: The decorators that make a fixture: pytest's, and pytest-asyncio's, which wraps it for an async fixture and takes its
#: `name=` and `autouse=` (review round 2 of 0.4.0: its fixtures were passed over, and a farther one answered).
_FIXTURES = frozenset({"pytest.fixture", "pytest_asyncio.fixture"})
_USEFIXTURES = "pytest.mark.usefixtures"
