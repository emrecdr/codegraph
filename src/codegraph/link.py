"""The files joined: each import resolved to the file it names and, through re-exports, to a definition; each base
to its class; each test file to what it names.

Resolution follows the rules adk-review measured (its `core/blast.py`, ported with its tests as shared golden cases):

- a relative import resolves by the importing file's own folder, exactly;
- an absolute one by the last parts of a file's path, and only where the folder above those parts is a root: a
  folder holding `__init__.py` is a package, never a root, nor is any folder inside one, so `from types import` lands
  on no `rules/types.py`. The importing file's own folder is searched first where Python searches it: a script's
  outside any package, and a test's, which pytest puts on the path;
- a dotted name of two parts or more that no root answers, from a file whose own folder is no package or a test, is
  read from the nearest folder above the file that holds its whole path, else, for a file no package holds or a test,
  from the one file that alone answers it (adk-review's rule, its d68ea53: a script importing `src.hardware.csi` from
  a folder above it read as importing nothing). A single name is never looked for above, and library code inside a
  package keeps its roots: in a package's plain folder, `import openai.types` read a test fixture as the one file;
- a name of the standard library lands only on a file at the top of the tree, which stands in for it;
- where two files answer, the import is ambiguous, each file listed as a candidate, and never picked among;
- one module named by two files is the package's `__init__.py`, as Python imports it, then the `.py`, then a stub;
- a name a package binds itself, a definition, a name it imports or one a star import may pass on, is the package's
  before a submodule of that name, as Python takes it: `from unittest import main` is `unittest/__init__.py`'s
  `main`, the function; what a package not read binds is unknown, never the submodule; a module that is no package,
  `a.py` beside a folder `a/`, holds no submodule;
- a module the tree holds once is the one Python imports, so a submodule it lacks is none of another folder's, though
  two hold one: `from shop import repo` beside `shop/__init__.py` alone is no `other/shop/repo.py`;
- an import depends on every package on the way to what it names, as Python runs each package's `__init__.py`, the
  importing file's own package aside;
- a file at a path git never lists is no import's answer, nor a test's by its name: listed, never read;
- a name taken from a module is followed to its definition through what that module imports, `PASSED_ON` modules
  deep, and to none where two of its imports pass it on differently (two star imports, or an import and a star), as
  for a name two imports bind, or a star run after the module defines it passes it on: Python keeps the last, but
  which runs last is not followed."""

from __future__ import annotations

import sys
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import PurePosixPath

from .extract import PYTHON, FileFacts, RawBase, RawImport
from .model import Covers, File, Graph, Import, Inherit, Status, Symbol, listable, module_parts, stem_of, tested_name

#: How many modules a name is looked for in, through re-exports, before an import stops at the file it names.
PASSED_ON = 4
#: A dotted name is read to its first parts, and a path indexed by its last, this many: measured by adk-review, 100
#: files 1,000 folders deep took 20 s and 432 MB to index with every tail of every path a key.
PARTS_READ = 32
_STDLIB = frozenset(sys.stdlib_module_names)

_Parts = tuple[str, ...]
_Bound = tuple[str, str | None]  # a file, and the name taken from it; None for the module itself
_Found = tuple[str, str]  # a file, and a definition's id in it
#: What a re-export's following gives where it cannot know, beside a definition found and None, which no import
#: passes on: a file not read, a star from outside the repository, a name bound two ways (the code review of 0.2.5).
_UNKNOWN: _Found = ("", "")


def link(facts: Sequence[FileFacts], *, commit: str, tests: Callable[[str], bool]) -> Graph:
    if not isinstance(commit, str):  # the audit of 0.2.11: written as given, it made a graph from_json refuses
        raise TypeError(f"a graph's commit is a string, not {type(commit).__name__}")
    files = tuple(sorted(replace(one.file, test=tests(one.file.path)) for one in facts))
    index = _Index(facts, {one.path for one in files if one.test})
    imports = tuple(sorted(index.resolve(one.file.path, raw) for one in facts for raw in one.imports))
    inherits = tuple(sorted(index.inherit(one.file.path, base) for one in facts for base in one.bases))
    symbols = tuple(sorted(symbol for one in facts for symbol in one.symbols))
    return Graph(commit, files, symbols, imports, inherits, _covers(files, imports))


class _Index:
    def __init__(self, facts: Sequence[FileFacts], tests: set[str]) -> None:
        self.facts = {one.file.path: one for one in facts}
        self.tests = tests
        # A file at a path git never lists is listed, never read, and no import's answer: `/abs/a.py` answered
        # `import a` (the audit of v0.2), and a tool reading a target would have read outside the project.
        python = sorted((path for path in self.facts if path.endswith(PYTHON) and listable(path)), key=_precedence)
        self.packages = {PurePosixPath(path).parent.parts for path in python if stem_of(path) == "__init__"}
        self.exact: dict[_Parts, str] = {module_parts(path): path for path in python}  # the last, by precedence
        self.by_tail: dict[_Parts, set[str]] = defaultdict(set)
        self.tails: dict[_Parts, set[str]] = defaultdict(set)  # every dotted tail, packages or not: for `_above`
        trie = _trie(self.packages)
        for parts, path in self.exact.items():
            low = max(0, len(parts) - PARTS_READ)
            for start in range(low, _first_package(trie, parts)):
                self.by_tail[parts[start:]].add(path)
            for start in range(low, len(parts) - 1):
                self.tails[parts[start:]].add(path)
        self.defined: dict[str, dict[str, Symbol]] = {
            path: {symbol.qualname: symbol for symbol in one.symbols} for path, one in self.facts.items()
        }
        self._bound: dict[str, dict[str, _Bound | None]] = {}
        self._followed: dict[tuple[str, str, int], _Found | None] = {}
        self._imported: dict[str, frozenset[str]] = {}
        self._holding: dict[tuple[str, str, int], bool] = {}

    def resolve(self, path: str, raw: RawImport) -> Import:
        named = _dotted(raw.module)
        status, target = self.one(path, raw.level, named)
        symbol = ""
        if raw.name and raw.name != "*":
            sub_status, sub = self.one(path, raw.level, (*named, raw.name))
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
        packages = self._packages(path, raw.level, named, target) if status == "local" else ()
        candidates = tuple(sorted(self.found(path, named))) if status == "ambiguous" else ()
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

    def one(self, importer: str, level: int, parts: _Parts) -> tuple[Status, str]:
        """The one file a module's dotted parts name from `importer`, `level` dots before them."""
        if level:
            folder = PurePosixPath(importer).parent.parts
            if level - 1 > len(folder):
                return "unresolved", ""
            key = folder[: len(folder) - (level - 1)] + parts
            return ("local", self.exact[key]) if key in self.exact else ("unresolved", "")
        found = self.found(importer, parts)
        if len(found) == 1:
            return "local", next(iter(found))
        return ("ambiguous", "") if found else ("external", "")

    def found(self, importer: str, parts: _Parts) -> set[str]:
        """Every file an absolute import's dotted parts could name from `importer`: one where it resolves, several where
        it is ambiguous (run from `examples/`, Python takes `examples/shop`: "the top wins" was a guess)."""
        if not parts:
            return set()
        if parts[0] in _STDLIB:  # the standard library's, unless a file at the top stands in for it
            return {self.exact[parts]} if parts in self.exact else set()
        folder = PurePosixPath(importer).parent
        below = importer not in self.tests and any(parent.parts in self.packages for parent in folder.parents)
        if not (folder.parts in self.packages or below) and (own := folder.parts + parts) in self.exact:
            return {self.exact[own]}  # first on the path: a script's folder, or a test's (adk-review measured)
        found = set(self.by_tail.get(parts, ()))
        if not found and (above := self._above(importer, folder, parts, below)) is not None:
            return {self.exact[above + parts]}
        return found

    def _above(self, importer: str, folder: PurePosixPath, parts: _Parts, below: bool) -> _Parts | None:
        """The folder a dotted name no root answers is read from, for a file Python may run with a folder above it on
        its path, one whose own folder is no package, or a test: the nearest folder above that holds the name's whole
        path, else the one whose file alone answers it. adk-review's rule (amb #720, #726), measured on six
        repositories; a single name is never looked for above, as inside a package it is nearly always an installed
        package's (measured on LiteLLM). That one file is never looked for from a file `below` a package, as library
        code in a package's plain folder is (the audit of adk-review: `import openai.types` in `pkg/sub/client.py`
        read as importing `tests/fixtures/openai/types.py`); the nearest folder above still is, as a script there
        reads it (the golden case `archive/v1/data/proof/verify.py`). A top-level `__init__.py` makes the top a
        package, as an ADK agent's folder is, so every file below is library code and none reads that one file (the
        code review of 0.2.5 asked; `vendor/openai/types.py` for an installed `openai` was a guess)."""
        if len(parts) < 2 or (folder.parts in self.packages and importer not in self.tests):
            return None
        for parent in (folder, *folder.parents):
            if parent.parts + parts in self.exact:
                return parent.parts
        alone = self.tails.get(parts, set())
        if len(alone) == 1 and not below:
            whole = module_parts(next(iter(alone)))
            return whole[: len(whole) - len(parts)]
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
            return _UNKNOWN if self._bound_again(path, symbol, depth) else (path, symbol.id)
        answers = {self._starred(path, raw, name, depth) for raw in held.imports if raw.name == "*" and not raw.lazy}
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

    def _bound_again(self, path: str, symbol: Symbol, depth: int, before: int | None = None) -> bool:
        """Whether a name the module at `path` defines, `symbol`, is bound again at its top, so that which binds it
        last is not followed: by an import of it that runs, or by a star run after the definition that may pass it
        on (the code review of 0.2.10: `def f` then `from x import *` read as the module's `f`, where Python binds
        `x`'s). A class's base asks it as the class statement reads it, of a star run `before` it alone (the audit of
        0.2.11: `class Base`, a star, then `class Sub(Base)` read the module's Base, where Python reads the star's)."""
        name = symbol.qualname
        if name in self._names_imported(path):
            return True
        stars = _stars(self.facts[path])
        later = (raw for raw in stars if raw.line >= symbol.first and (before is None or raw.line < before))
        return any(self._starred(path, raw, name, depth) is not None for raw in later)

    def _star_source(self, path: str, raw: RawImport) -> FileFacts | None:
        """The module a star import takes its names from, where it is a file here that was read; None where it may
        pass on any name."""
        status, target = self.one(path, raw.level, _dotted(raw.module))
        return self.facts[target] if status == "local" and self.facts[target].file.parsed else None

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
        elif symbol := defined.get(dotted):
            return "" if "." not in dotted and self._bound_again(path, symbol, 1, line) else symbol.id
        parts, bound = dotted.split("."), self._bindings(path)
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

    def _names_imported(self, path: str) -> frozenset[str]:
        """The names an import that runs binds at the module's top: never a function's, one under `TYPE_CHECKING`, or a
        star's. A name the module defines too is bound two ways, and which binds last is not followed: `try: from
        ._speedups import escape` beside `except ImportError: def escape(...)` takes the import where it runs (the code
        review of 0.2.5, the Graphify audit). A star's name stays the definition's where the module defines it after
        the star, over what it star-imports; a star after it binds it two ways, which `_find` asks."""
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
            if raw.bound != (named[0] if named else ""):  # `import a.b as c`
                return [(raw.bound, self._module(path, 0, named))]
            return [
                (".".join(named[:depth]), self._module(path, 0, named[:depth])) for depth in range(1, len(named) + 1)
            ]
        status, base = self.one(path, raw.level, named)
        sub = self._module(path, raw.level, (*named, raw.name))
        if sub is not None and self._takes_submodule(path, status, base, raw.name, sub[0]):
            return [(raw.bound, sub)]
        return [(raw.bound, (base, raw.name) if status == "local" else None)]

    def _takes_submodule(self, importer: str, status: Status, module: str, name: str, sub: str) -> bool:
        """Whether `from module import name` in `importer` takes `sub`, the submodule of that name the tree holds, over
        what `module`, where it resolved here, binds the name to. A module that is no package holds no submodule:
        beside `a.py`, `a/b.py` is none of `from a import b`'s, which Python refuses (the code review of 0.2.10). A
        package importing from itself takes its submodule, its own names not yet bound (the corpus diff of 0.2.10).
        Asked only where the submodule exists: asked of every such import, the scan of the package's imports ran
        44,884 times over sympy's 1,532 files, not 364, and `link` took 6% longer (the review of 0.2.10)."""
        if status != "local":
            return True
        if module.endswith(".py") and stem_of(module) != "__init__":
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
        held = self.facts[module]
        if not held.file.parsed:
            return True
        if name in self._names_imported(module):
            named = (raw for raw in held.imports if raw.bound == name and _runs(raw))
            return all(self._imported_module(module, raw) != sub for raw in named)
        return name in self.defined[module] or any(self._star_holds(module, raw, name, 1) for raw in _stars(held))

    def _star_holds(self, path: str, raw: RawImport, name: str, depth: int) -> bool:
        """Whether a star import in the module at `path`, `depth` modules from where the name is asked, may pass `name`
        on: any name from a module that is no file here or one not read; else one its `__all__` lists, or any public
        one, that it defines, imports, or star-imports in turn, `PASSED_ON` modules deep as `_find` follows it. Read
        a module at a time, never an import's binding, and each answer kept by its depth, as `_follow` keeps them."""
        if (held := self._star_source(path, raw)) is None:
            return True
        if not _passes(held, name):
            return False
        target, deeper = held.file.path, depth + 1
        if (target, name, deeper) not in self._holding:
            inside = name in self.defined[target] or name in self._names_imported(target)
            stars = _stars(held) if deeper < PASSED_ON else []
            self._holding[target, name, deeper] = inside or any(
                self._star_holds(target, one, name, deeper) for one in stars
            )
        return self._holding[target, name, deeper]

    def _imported_module(self, path: str, raw: RawImport) -> str:
        """The file an import names as a module under its name: `from . import mod`'s, `import a.b as mod`'s, and `from
        x import y`'s where the tree holds `x/y.py`; empty where it names none here. Only compared with a submodule:
        sympy's `from .simplify import simplify` names `simplify/simplify.py`, not the package's `simplify/`, so
        `from sympy import simplify` is the function, as Python gives it (the corpus diff of 0.2.11)."""
        named = _dotted(raw.module)
        if raw.name:
            status, target = self.one(path, raw.level, (*named, raw.name))
        else:
            status, target = self.one(path, 0, named if raw.bound != named[0] else named[:1])
        return target if status == "local" else ""

    def _module(self, path: str, level: int, parts: _Parts) -> _Bound | None:
        status, target = self.one(path, level, parts)
        return (target, None) if status == "local" else None


def _dotted(module: str) -> _Parts:
    return tuple(module.split("."))[:PARTS_READ] if module else ()


def _runs(raw: RawImport) -> bool:
    """Whether an import binds as the module's top runs: never a function's, nor one under `TYPE_CHECKING`. Whether a
    name is bound two ways is asked of these alone; where a name leads is followed through all of them."""
    return not (raw.lazy or raw.type_checking)


def _stars(held: FileFacts) -> list[RawImport]:
    """A module's star imports that run at its top."""
    return [raw for raw in held.imports if raw.name == "*" and _runs(raw)]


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
