"""The folders a file adds to `sys.path` itself, where its text builds each exactly from `__file__`:
`sys.path.insert(i, X)` and `sys.path.append(X)`, X a chain of `os.path` calls (`dirname`, `join` with literals,
`abspath`, `realpath`, `normpath`) or `pathlib` steps (`Path(...)`, `.parent`, `.parents[i]`, `.resolve()`, `/`
with a literal, `.joinpath`) from `__file__`, or a name the file binds once to one. Each step is taken as CPython
takes it (`_Step`): `dirname` and `.parent` drop the last part as written, a literal `..` among them, and only
`abspath`, `realpath`, `normpath` and `.resolve()` collapse one (review round 1 of 0.4.0). Read from the file alone,
as `extract` reads it; `link` applies each to the file's imports after it, and a conftest.py's to the tests below it.

Measured for 0.4.0 against CPython (the prototype's options.py): over the standard library, the owner's three
repositories, arjancodes-examples and ruview, every edit's folder an import then reached was built from `__file__`
this way. A literal folder is relative to the working directory, not to the file, so it names no folder of the tree,
nor does any other expression (an environment variable, a function's result): each is skipped, a named limit (two of
adk-spec's research scripts import `conftest` from the folder they are run in). Expressions are unwound as a chain, one
step at a time and at most `_STEPS` deep, never by recursion (CLAUDE.md)."""

from __future__ import annotations

import ast
from dataclasses import dataclass
from typing import Literal

from .uses import _blocks, _names

#: The most steps an edit's folder is followed through, `Path(__file__).resolve().parent / "x"` being four: a longer
#: chain is no folder known.
_STEPS = 64
#: A folder's parts from the tree's top: as written, `..`, `.` and empty parts among them, until a step collapses them.
_Folder = tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Step:
    """One step of a folder's chain, as CPython takes it: `up` drops the last `count` parts as written (`dirname`,
    `.parent`, `.parents[i]`), a literal `..` or `.` among them, where it collapses nothing; `join` adds `parts` as
    `os.path.join` does (pathlib's `/` and `joinpath` give no `.` or empty part); `pure` drops each `.` and empty
    part, as a path object does; `norm` collapses each `..` too. Review round 1 of 0.4.0: every step was read as if
    it collapsed `..`, so `dirname(join(dirname(__file__), '..'))` read one folder up from CPython's."""

    kind: Literal["up", "join", "pure", "norm"]
    parts: tuple[str, ...] = ()
    count: int = 1


#: The calls of one argument a chain is followed through, each with its step: `dirname` drops a part as written;
#: `abspath`, `realpath` and `normpath` collapse `..`, `.` and empty parts; a path object drops `.` and empty parts but
#: keeps `..`; `str` and `os.fspath` change nothing.
_ONE: dict[str, tuple[_Step, ...]] = {
    "os.path.dirname": (_Step("up"),),
    **dict.fromkeys(("os.path.abspath", "os.path.realpath", "os.path.normpath"), (_Step("norm"),)),
    **{f"pathlib.{one}": (_Step("pure"),) for one in ("Path", "PurePath", "PosixPath", "PurePosixPath", "WindowsPath")},
    "os.fspath": (),
    "str": (),
}


@dataclass(frozen=True, slots=True, order=True)
class PathEdit:
    """A folder the file puts on `sys.path` at `line`, from the tree's top, `/`-separated, `""` the top itself."""

    line: int
    folder: str


def path_edits(path: str, tree: ast.Module) -> tuple[PathEdit, ...]:
    """Each `sys.path.insert` or `.append` of the module at `path` whose folder its text builds from `__file__`, in
    any function or block, in order; a folder above the tree's top is none of the tree's and is left out."""
    statements = _statements(tree)
    names = _aliases(statements)
    bound = _bound(path, statements, names)
    added = ((node.lineno, _added(node, names)) for node in statements)
    found = ((line, _folder(one, path, bound, names)) for line, one in added if one is not None)
    folders = ((line, _normal(folder, ups=True)) for line, folder in found if folder is not None)
    return tuple(sorted(PathEdit(line, "/".join(folder)) for line, folder in folders if folder is not None))


def _statements(tree: ast.Module) -> list[ast.stmt]:
    """Every statement of the module, at any depth, in the order of the text: walked with a stack, never by
    recursion, and through no expression."""
    found: list[ast.stmt] = []
    stack: list[ast.stmt] = list(reversed(tree.body))
    while stack:
        node = stack.pop()
        found.append(node)
        stack.extend(reversed(_blocks(node)))
    return sorted(found, key=lambda one: (one.lineno, one.col_offset))


def _aliases(statements: list[ast.stmt]) -> dict[str, str]:
    """What each name an import binds stands for, by its full dotted name: `osp` for `os.path`, `up` for
    `os.path.dirname`, `Path` for `pathlib.Path`. A module's own name stands for itself where nothing rebinds it."""
    names: dict[str, str] = {}
    for node in statements:
        if isinstance(node, ast.Import):
            for one in node.names:
                names[one.asname or one.name.partition(".")[0]] = one.name if one.asname else one.name.partition(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for one in node.names:
                names[one.asname or one.name] = f"{node.module}.{one.name}"
    return names


def _dotted(node: ast.expr, names: dict[str, str]) -> str:
    """A function's full dotted name, its first part read through the file's imports (`str` stands for itself); empty
    where it is no plain name."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return ""
    return ".".join([names.get(node.id, node.id), *reversed(parts)])


def _bound(path: str, statements: list[ast.stmt], names: dict[str, str]) -> dict[str, _Folder]:
    """The names the file binds exactly once, in any scope, to a folder built from `__file__`, in the order of the
    text, so one may be built from another (`ROOT = HERE.parent`). A name bound twice, or by anything but a plain
    assignment, is none: which binding a use sees is not followed."""
    count: dict[str, int] = {}
    for node in statements:
        for name in _targets(node):
            count[name] = count.get(name, 0) + 1
    bound: dict[str, _Folder] = {}
    for node in statements:
        if (assigned := _assigned(node)) is None or count[assigned[0]] != 1:
            continue
        if (folder := _folder(assigned[1], path, bound, names)) is not None:
            bound[assigned[0]] = folder
    return bound


def _assigned(node: ast.stmt) -> tuple[str, ast.expr] | None:
    """The one plain name a plain assignment binds, and its value."""
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
        return node.targets[0].id, node.value
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
        return node.target.id, node.value
    return None


def _targets(node: ast.stmt) -> list[str]:
    """The plain names a statement binds: an assignment's, a loop's, a `with`'s, a definition's, an import's."""
    match node:
        case ast.Assign(targets=targets):
            held = targets
        case (
            ast.AnnAssign(target=target)
            | ast.AugAssign(target=target)
            | ast.For(target=target)
            | ast.AsyncFor(target=target)
        ):
            held = [target]
        case ast.With(items=items) | ast.AsyncWith(items=items):
            held = [one.optional_vars for one in items if one.optional_vars is not None]
        case ast.FunctionDef(name=name) | ast.AsyncFunctionDef(name=name) | ast.ClassDef(name=name):
            return [name]
        case ast.Import(names=aliases) | ast.ImportFrom(names=aliases):
            return [one.asname or one.name.partition(".")[0] for one in aliases]
        case _:
            return []
    return [name.id for one in held for name in _names(one)]


def _added(node: ast.stmt, names: dict[str, str]) -> ast.expr | None:
    """The folder a statement `sys.path.insert(i, X)` or `sys.path.append(X)` adds, as written."""
    if not (isinstance(node, ast.Expr) and isinstance(call := node.value, ast.Call) and not call.keywords):
        return None
    if not isinstance(call.func, ast.Attribute) or _dotted(call.func.value, names) != "sys.path":
        return None
    wanted = {"insert": 2, "append": 1}.get(call.func.attr)
    return call.args[-1] if wanted == len(call.args) else None


def _folder(node: ast.expr, path: str, bound: dict[str, _Folder], names: dict[str, str]) -> _Folder | None:
    """The folder an expression builds from `__file__`, from the tree's top, its parts as written: its steps read from
    the outside in, one at a time, then applied from `__file__` out; None where any step is no exact one, or the
    folder leaves the tree."""
    steps: list[_Step] = []
    for _ in range(_STEPS):
        match node:
            case ast.Name(id="__file__"):
                return _applied(tuple(path.split("/")), steps)
            case ast.Name(id=name) if name in bound:
                return _applied(bound[name], steps)
            case _:
                if (inner := _step(node, names, steps)) is None:
                    return None
                node = inner
    return None


def _step(node: ast.expr, names: dict[str, str], steps: list[_Step]) -> ast.expr | None:
    """One step of a folder's chain: what it is built from, the step noted in `steps`; None where the step is no exact
    one."""
    match node:
        case ast.Attribute(value=inner, attr="parent"):
            steps.append(_Step("up"))
            return inner
        case ast.Subscript(value=ast.Attribute(value=inner, attr="parents"), slice=ast.Constant(value=int() as up)):
            steps.append(_Step("up", count=up + 1))
            return inner
        case ast.BinOp(left=inner, op=ast.Div(), right=ast.Constant(value=str() as part)):
            steps.append(_Step("join", _parts(part)))
            return inner if not part.startswith("/") else None
        case ast.Call(func=func, args=[*args], keywords=[]):
            return _called(func, args, names, steps)
    return None


def _called(func: ast.expr, args: list[ast.expr], names: dict[str, str], steps: list[_Step]) -> ast.expr | None:
    """A call's step: `dirname` up, `join` and `joinpath` down by literals, `abspath`, `.resolve()` and the like
    collapsing, `Path(...)` dropping `.`, `str`, `os.fspath` and `.absolute()` none; None for any other call."""
    if isinstance(func, ast.Attribute) and func.attr in ("resolve", "absolute") and not args:
        steps += [_Step("norm")] if func.attr == "resolve" else []
        return func.value
    if isinstance(func, ast.Attribute) and func.attr == "joinpath":
        head, parts, pathlib = func.value, args, True
    elif (name := _dotted(func, names)) == "os.path.join" and args:
        head, parts, pathlib = args[0], args[1:], False
    elif len(args) == 1 and name in _ONE:
        steps += _ONE[name]
        return args[0]
    else:
        return None
    literal = [one.value for one in parts if isinstance(one, ast.Constant) and isinstance(one.value, str)]
    if len(literal) != len(parts) or any(one.startswith("/") for one in literal):
        return None
    steps += [_Step("join", _parts(one) if pathlib else tuple(one.split("/"))) for one in reversed(literal)]
    return head


def _parts(written: str) -> tuple[str, ...]:
    """A literal's parts as a path object holds them: no `.` and no empty part."""
    return tuple(one for one in written.split("/") if one not in ("", "."))


def _applied(start: _Folder, steps: list[_Step]) -> _Folder | None:
    """`start` with each step applied, the innermost first, its parts kept as written; None where one leaves the
    tree's top."""
    held = list(start)
    for step in reversed(steps):
        if step.kind == "up":
            found = _up(held, step.count)
        elif step.kind == "join":  # `os.path.join("a/", "b")` is "a/b"
            found = [*(held[:-1] if held and not held[-1] else held), *step.parts]
        else:
            found = _normal(held, ups=step.kind == "norm")
        if found is None:
            return None
        held = found
    return tuple(held)


def _up(held: list[str], count: int) -> list[str] | None:
    """`held` with its last `count` parts dropped as `os.path.dirname` drops one, as written, then the empty parts it
    ends with (`dirname("a/b/")` is "a/b"); None where that leaves the tree's top. An index past the parts is checked
    first, so no count makes a step per part (an index too large for a tuple made the build raise OverflowError)."""
    if count > len(held):
        return None
    held = list(held)
    for _ in range(count):
        if not held:
            return None
        held.pop()
        while held and not held[-1]:
            held.pop()
    return held


def _normal(held: _Folder | list[str], *, ups: bool) -> list[str] | None:
    """The parts with each `.` and empty one dropped and, with `ups`, each `..` taking off the part before it, as
    `os.path.normpath` does (a path object keeps `..`); None where a `..` leaves the tree's top."""
    found: list[str] = []
    for part in held:
        if part == ".." and ups:
            if not found:
                return None
            found.pop()
        elif part not in ("", "."):
            found.append(part)
    return found
