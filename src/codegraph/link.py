"""The files joined: each import resolved to a file, and to a definition through re-exports; each base to its class;
each test file to what it reaches.

Resolution needs no configuration. A module is found by its dotted name exactly, else by the paths that end with it
(`pkg.mod` is `src/pkg/mod.py` in a src layout); one found twice is ambiguous, never guessed between; a name of the
standard library is never a local file; a relative import resolves by the importing file's own package."""

from __future__ import annotations

import sys
from collections.abc import Iterable, Mapping, Sequence

from .extract import PYTHON, FileFacts, RawBase, RawImport
from .model import Covers, File, Graph, Import, Inherit, Status, module_of

#: How many modules a name is looked for in, through re-exports, before an import stops at the file it names: the
#: depth adk-review measured.
PASSED_ON = 4

_Found = tuple[str, str]  # a file, and the id of the definition in it, empty for the module itself


def link(facts: Sequence[FileFacts], *, commit: str) -> Graph:
    index = _Index(facts)
    imports = sorted(index.resolve(one.file.path, raw) for one in facts for raw in one.imports)
    bound: dict[tuple[str, str], Import] = {}
    for one in imports:
        if not one.lazy:
            bound.setdefault((one.path, one.bound), one)
    inherits = sorted(index.inherit(one.file.path, base, bound) for one in facts for base in one.bases)
    files = tuple(sorted(one.file for one in facts))
    symbols = tuple(sorted(symbol for one in facts for symbol in one.symbols))
    return Graph(commit, files, symbols, tuple(imports), tuple(inherits), _covers(files, imports))


class _Index:
    def __init__(self, facts: Sequence[FileFacts]) -> None:
        self.facts = {one.file.path: one for one in facts}
        self.modules: dict[str, list[str]] = {}
        self.by_last: dict[str, set[str]] = {}
        for path in self.facts:
            if path.endswith(PYTHON):
                name = module_of(path)
                self.modules.setdefault(name, []).append(path)
                self.by_last.setdefault(name.rsplit(".", 1)[-1], set()).add(name)
        self.defined = {
            path: {symbol.qualname: symbol.id for symbol in one.symbols if "." not in symbol.qualname}
            for path, one in self.facts.items()
        }
        self.bindings: dict[str, dict[str, RawImport]] = {}
        self.stars: dict[str, list[RawImport]] = {}
        for path, one in self.facts.items():
            for raw in one.imports:
                if not raw.lazy and raw.name == "*":
                    self.stars.setdefault(path, []).append(raw)
                elif not raw.lazy:
                    self.bindings.setdefault(path, {}).setdefault(raw.bound, raw)

    def resolve(self, path: str, raw: RawImport) -> Import:
        status, target, dotted = self._module(path, raw)
        symbol = ""
        if raw.name and raw.name != "*":
            status, target, symbol = self._member(status, target, dotted, raw)
        written = "." * raw.level + raw.module
        return Import(path, raw.line, written, raw.name, raw.bound, status, target, symbol, raw.lazy, raw.type_checking)

    def inherit(self, path: str, base: RawBase, bound: Mapping[tuple[str, str], Import]) -> Inherit:
        head, _, rest = base.base.partition(".")
        return Inherit(f"{path}::{base.qualname}", base.line, base.base, self._base(path, head, rest, bound))

    def _base(self, path: str, head: str, rest: str, bound: Mapping[tuple[str, str], Import]) -> str:
        if not rest and (symbol := self.defined.get(path, {}).get(head)):
            return symbol
        one = bound.get((path, head))
        if one is None or one.status != "local" or (rest and (one.symbol or "." in rest)):
            return ""
        if not rest:
            return one.symbol
        found = self._follow(one.target, rest, 1)
        return found[1] if found else ""

    def _module(self, path: str, raw: RawImport) -> tuple[Status, str, str]:
        """Where the module an import names is: its status, its file, and its dotted name."""
        if not raw.level:
            return (*self._find(raw.module), raw.module)
        dotted = _absolute(path, raw.level, raw.module)
        status, target = _one(self.modules.get(dotted, ())) if dotted is not None else ("external", "")
        return ("local", target, dotted or "") if status == "local" else ("unresolved", "", dotted or "")

    def _member(self, status: Status, target: str, dotted: str, raw: RawImport) -> tuple[Status, str, str]:
        """A name imported from a module: a definition, through re-exports, or a submodule of it; else the module."""
        if status == "local" and (found := self._follow(target, raw.name, 1)):
            return "local", *found
        if dotted and (sub := self._submodule(dotted, raw.name, relative=raw.level > 0)):
            return "local", sub, ""
        return status, target, ""

    def _follow(self, path: str, name: str, depth: int) -> _Found | None:
        """Where `name`, as the module at `path` holds it, is defined: in it, or on through what it imports."""
        if depth > PASSED_ON:
            return None
        if symbol := self.defined.get(path, {}).get(name):
            return path, symbol
        if (raw := self.bindings.get(path, {}).get(name)) is not None:
            return self._passed(path, raw, depth)
        for star in self.stars.get(path, ()):
            status, target, _dotted = self._module(path, star)
            if status == "local" and name in (self.facts[target].exports or ()):
                return self._follow(target, name, depth + 1)
        return None

    def _passed(self, path: str, raw: RawImport, depth: int) -> _Found | None:
        status, target, dotted = self._module(path, raw)
        if not raw.name:  # `import x as name`: the name is a module
            return (target, "") if status == "local" else None
        if status == "local" and (found := self._follow(target, raw.name, depth + 1)):
            return found
        if dotted and (sub := self._submodule(dotted, raw.name, relative=raw.level > 0)):
            return sub, ""
        return None

    def _submodule(self, dotted: str, name: str, *, relative: bool) -> str:
        whole = f"{dotted}.{name}"
        status, target = _one(self.modules.get(whole, ())) if relative else self._find(whole)
        return target if status == "local" else ""

    def _find(self, dotted: str) -> tuple[Status, str]:
        if not dotted or dotted.split(".")[0] in sys.stdlib_module_names:
            return "external", ""
        if dotted in self.modules:
            return _one(self.modules[dotted])
        last = dotted.rsplit(".", 1)[-1]
        near = [
            path for name in self.by_last.get(last, ()) if name.endswith(f".{dotted}") for path in self.modules[name]
        ]
        return _one(near)


def _one(paths: Iterable[str]) -> tuple[Status, str]:
    """The one file of a module, a `.pyi` stub giving way to its `.py`; ambiguous where two remain."""
    held = sorted(set(paths))
    plain = [path for path in held if not (path.endswith(".pyi") and path[:-1] in held)]
    if len(plain) == 1:
        return "local", plain[0]
    return ("ambiguous", "") if plain else ("external", "")


def _absolute(path: str, level: int, module: str) -> str | None:
    """A relative import's dotted name, from the importing file's own package; None above the top."""
    package = [part for part in module_of(path).split(".") if part]
    if not path.endswith(("__init__.py", "__init__.pyi")):
        package = package[:-1]
    if level - 1 > len(package):
        return None
    return ".".join([*package[: len(package) - (level - 1)], *([module] if module else [])])


def _covers(files: Sequence[File], imports: Sequence[Import]) -> tuple[Covers, ...]:
    tests = {one.path for one in files if one.test}
    found = {
        Covers(one.path, one.target, "imports")
        for one in imports
        if one.path in tests and one.status == "local" and one.target and one.target not in tests
    }
    reached = {(one.test, one.target) for one in found}
    stems: dict[str, list[str]] = {}
    for one in files:
        if not one.test and one.path.endswith(".py"):
            stems.setdefault(_stem(one.path), []).append(one.path)
    for test in sorted(tests):
        named = stems.get(_tested(test), [])
        if len(named) == 1 and (test, named[0]) not in reached:
            found.add(Covers(test, named[0], "name"))
    return tuple(sorted(found))


def _stem(path: str) -> str:
    return path.rsplit("/", 1)[-1].rsplit(".", 1)[0]


def _tested(path: str) -> str:
    """The name a test file's own name gives what it tests: `x` for `test_x.py` or `x_test.py`."""
    stem = _stem(path)
    if stem.startswith("test_"):
        return stem.removeprefix("test_")
    return stem.removesuffix("_test") if stem.endswith("_test") else ""
