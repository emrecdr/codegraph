"""What one file holds, read alone: its symbols, its imports as written, its classes' bases, a literal `__all__`.
The step a cache would keep by the file's content; `link` joins the files after it.

Statements are walked with an explicit stack, never by recursion, so no input the parser accepts can stop a walk;
expressions are not walked at all, past a base's dotted name and a literal `__all__`."""

from __future__ import annotations

import ast
import warnings
from dataclasses import dataclass, field
from typing import Literal

from .model import File, Kind, Symbol

PYTHON = (".py", ".pyi")
Scope = Literal["module", "class", "function"]


@dataclass(frozen=True, slots=True)
class RawImport:
    """An import as the file writes it: `level` leading dots, `module` after them, `name` imported from it (empty for
    `import x`, `*` for a star), the name it binds."""

    line: int
    level: int
    module: str
    name: str
    bound: str
    lazy: bool
    type_checking: bool


@dataclass(frozen=True, slots=True)
class RawBase:
    """A class's base as written, a dotted name, by the class's qualified name."""

    qualname: str
    line: int
    base: str


@dataclass(frozen=True, slots=True)
class FileFacts:
    file: File
    symbols: tuple[Symbol, ...] = ()
    imports: tuple[RawImport, ...] = ()
    bases: tuple[RawBase, ...] = ()
    exports: tuple[str, ...] | None = None


def extract(path: str, text: str, *, test: bool) -> FileFacts:
    """The facts of the file at `path`: unparsed, with why, where it is no Python or does not parse."""
    if not path.endswith(PYTHON):
        return FileFacts(File(path, test, parsed=False, why="not Python"))
    tree, why = _parsed(path, text)
    if tree is None:
        return FileFacts(File(path, test, parsed=False, why=why))
    walker = _Walker(path)
    walker.walk(tree)
    main = walker.main or path.endswith(("__main__.py", "__main__.pyi"))
    held = (tuple(walker.symbols), tuple(walker.imports), tuple(walker.bases), walker.exports)
    return FileFacts(File(path, test, parsed=True, main=main), *held)


def _parsed(path: str, text: str) -> tuple[ast.Module | None, str]:
    """The file's tree, or why there is none. The parser's warnings (an invalid escape) are silenced: the caller's
    output is no place for them."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return ast.parse(text, filename=path), ""
    except SyntaxError as exc:  # newer syntax than the running Python's among them
        return None, f"syntax error at line {exc.lineno}: {exc.msg}"
    except RecursionError, MemoryError:  # checked on 3.14.10: a 200,000-term expression
        return None, "too deeply nested to parse"
    except ValueError as exc:
        return None, f"not parsed: {exc}"


@dataclass
class _Walker:
    path: str
    symbols: list[Symbol] = field(default_factory=list)
    imports: list[RawImport] = field(default_factory=list)
    bases: list[RawBase] = field(default_factory=list)
    exports: tuple[str, ...] | None = None
    main: bool = False
    _seen: set[str] = field(default_factory=set)

    def walk(self, tree: ast.Module) -> None:
        stack: list[tuple[ast.stmt, tuple[str, ...], Scope, bool]] = [(one, (), "module", False) for one in tree.body]
        stack.reverse()
        while stack:
            node, prefix, scope, typing = stack.pop()
            stack.extend(reversed(self._visit(node, prefix, scope, typing)))

    def _visit(self, node: ast.stmt, prefix: tuple[str, ...], scope: Scope, typing: bool) -> list:
        """The statements under `node` still to walk, each with its context, after taking what `node` says."""
        match node:
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                if scope != "function":
                    self._define(node, prefix, "function" if scope == "module" else "method")
                return [(one, prefix, "function", typing) for one in node.body]
            case ast.ClassDef():
                return self._class(node, prefix, scope, typing)
            case ast.Assign() | ast.AnnAssign():
                self._assigned(node, prefix, scope)
                return []
            case ast.Import() | ast.ImportFrom():
                self._imported(node, lazy=scope == "function", typing=typing)
                return []
            case ast.If():
                return self._if(node, prefix, scope, typing)
        return [(one, prefix, scope, typing) for one in _blocks(node)]

    def _class(self, node: ast.ClassDef, prefix: tuple[str, ...], scope: Scope, typing: bool) -> list:
        if scope == "function":  # a class made inside a function is none of the module's
            return [(one, prefix, "function", typing) for one in node.body]
        qualname = self._define(node, prefix, "class")
        for base in node.bases:
            if dotted := _dotted(base.value if isinstance(base, ast.Subscript) else base):
                self.bases.append(RawBase(qualname, base.lineno, dotted))
        return [(one, (*prefix, node.name), "class", typing) for one in node.body]

    def _if(self, node: ast.If, prefix: tuple[str, ...], scope: Scope, typing: bool) -> list:
        if scope == "module" and _is_main(node.test):
            self.main = True
        under = typing or _dotted(node.test).rsplit(".", 1)[-1] == "TYPE_CHECKING"
        return [(one, prefix, scope, under) for one in node.body] + [
            (one, prefix, scope, typing) for one in node.orelse
        ]

    def _define(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, prefix: tuple, kind: Kind) -> str:
        qualname = ".".join((*prefix, node.name))
        first = min([node.lineno, *(one.lineno for one in node.decorator_list)])
        head = max(node.lineno, node.body[0].lineno - 1)
        self._add(Symbol(self.path, qualname, kind, first, head, node.end_lineno or node.lineno))
        return qualname

    def _assigned(self, node: ast.Assign | ast.AnnAssign, prefix: tuple[str, ...], scope: Scope) -> None:
        if scope == "function":
            return
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        names = [one.id for target in targets for one in _names(target)]
        if scope == "module" and names == ["__all__"] and (listed := _literal_names(node.value)) is not None:
            self.exports = listed
        for name in names:  # a name, never its value
            self._add(
                Symbol(
                    self.path,
                    ".".join((*prefix, name)),
                    "variable",
                    node.lineno,
                    node.lineno,
                    node.end_lineno or node.lineno,
                )
            )

    def _imported(self, node: ast.Import | ast.ImportFrom, *, lazy: bool, typing: bool) -> None:
        for alias in node.names:
            if isinstance(node, ast.Import):
                held = (0, alias.name, "", alias.asname or alias.name.split(".")[0])
            else:
                held = (node.level, node.module or "", alias.name, alias.asname or alias.name)
            self.imports.append(RawImport(node.lineno, *held, lazy=lazy, type_checking=typing))

    def _add(self, symbol: Symbol) -> None:
        if symbol.qualname not in self._seen:  # redefined, as a property's setter: its first definition is kept
            self._seen.add(symbol.qualname)
            self.symbols.append(symbol)


def _blocks(node: ast.stmt) -> list[ast.stmt]:
    """The statements a compound statement holds, in order: a loop's, a `with`'s, a `try`'s and its handlers', a
    `match`'s cases'."""
    held: list[ast.stmt] = []
    for name in ("body", "handlers", "orelse", "finalbody", "cases"):
        for one in getattr(node, name, None) or ():
            held.extend(one.body if isinstance(one, ast.ExceptHandler | ast.match_case) else [one])
    return held


def _names(target: ast.expr) -> list[ast.Name]:
    if isinstance(target, ast.Name):
        return [target]
    if isinstance(target, ast.Tuple | ast.List):
        return [one for one in target.elts if isinstance(one, ast.Name)]
    return []


def _dotted(node: ast.expr | None) -> str:
    """A name or an attribute chain as dotted text (`a.b.C`), unwound without recursion; empty for anything else."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    return ".".join([node.id, *reversed(parts)])


def _literal_names(node: ast.expr | None) -> tuple[str, ...] | None:
    if isinstance(node, ast.List | ast.Tuple) and all(
        isinstance(one, ast.Constant) and isinstance(one.value, str) for one in node.elts
    ):
        return tuple(one.value for one in node.elts if isinstance(one, ast.Constant) and isinstance(one.value, str))
    return None


def _is_main(test: ast.expr) -> bool:
    """`__name__ == "__main__"`, either way round."""
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)):
        return False
    sides = [test.left, test.comparators[0]]
    names = [one.id for one in sides if isinstance(one, ast.Name)]
    texts = [one.value for one in sides if isinstance(one, ast.Constant)]
    return names == ["__name__"] and texts == ["__main__"]
