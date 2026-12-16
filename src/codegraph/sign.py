"""How a definition is called (codegraph 0.5.0, item 3, amb #1247, #1249, #1251, #1252; the owner's approvals of
2026-12-15): its parameters as Python writes them (`Symbol.params`), whether a call is checked against them
(`Symbol.signed`), and what a builtin's or the standard library's decorator or base, or pydantic's model, makes of it
(`Symbol.marks`). Two halves: what one file says, read alone, kept with its facts (`params_of`, `shape_of`, the `Raw*`
records), and what the files say together, each name read by the binding its file gives it (`Signs`, which `link`
runs once every use is resolved).

A name is a mark's, or a rule's, by its file's own bindings, never by its spelling alone: a decorator or a base by where
the walk of uses found its first name bound (uses.py's root: the module's top, read through the imports that run there,
or Python's builtins, no star passing it on), an annotation's or a value's name by the imports alone; `from typing
import Protocol` makes `Protocol` the mark, a local `property` none. A name re-exported through a module here is no
mark.

Signed, as each rule was checked against CPython 3.14 (`inspect.signature`, and a call that raises TypeError or runs)
and pydantic 2.14 (in the dev environment through mcp):

- a function or a method with no decorator, or only those that keep its signature (`_KEEPERS`), or a decorator here
  whose wrapper is `@functools.wraps(f)` and passes `*args, **kwargs` on whole to `f`, using them nowhere else
  (`_wrapper`); never one whose name its scope binds again (`RawShape.again`: a property's setter, `f = deco(f)`, a
  version's branch), or an import or a star binds too;
- a dataclass by `dataclasses.dataclass`: its fields in order, its base dataclasses' first (a name defined again keeps
  its first place), `field(init=False)` and `ClassVar` out (a base's field redeclared a `ClassVar` out of the class and
  each below it, as `dataclasses` keeps it among the fields), `InitVar` in, `_: KW_ONLY` no field and the fields after
  it keyword-only, as `kw_only=True` makes them; with `init=False`, the `__init__` its method order finds, a base's made
  one, else unsigned. A `__init__` on a plain base is no matter, as the dataclass makes its own over it (CPython 3.14:
  `OverPlain(1)` runs past `Plain.__init__(self)`): checked against that base's, a call would read as a misfit; a
  `__new__` anywhere up its order is, as it runs first, and so is its own `__init__`, which the dataclass keeps;
- a `typing.NamedTuple` class, its fields positional or by keyword;
- a pydantic model (`pydantic.BaseModel` by import, or a base here that is one): every field keyword-only, with
  `**data` unless its configuration, or a base's, says `extra="forbid"` as a literal (a class keyword, `model_config`
  as `ConfigDict(...)` or a dict); a field `X | None` or `Optional[X]` with no default counts as having one, as
  pydantic 1 and 2 differ there (2 requires it: a missed break, never a false one).

Unsigned, so never checked, for what is not read: an `overload`, any other decorator, a class decorator but the
dataclass's, a base outside that is none of `typing.Generic`, `abc.ABC` and `object`, a dataclass's on any class up its
method order too (review round 2 of 0.5.0, CPython 3.14: a plain class here over a dataclass outside passes its fields
on; pydantic 2.14 makes a plain mixin's annotations fields), a field under a statement of the body (an `if`, a `try`),
an annotation or a keyword not read as a literal, a call as a dataclass field's default that may make a `Field` (any but
`dataclasses.field`, a class here, Python's builtins and the standard library's: a helper returning
`field(kw_only=True)` moves the field, CPython 3.14), a `ClassVar` in a NamedTuple (TypeError as the class is made); for
pydantic, an alias (`alias`, `validation_alias`, an `alias_generator`), a before or wrap validator
(`model_validator(mode="before")`, `root_validator(pre=True)`), a `class Config`, a `model_config` not read as a
literal, a `pydantic.v1` model, and metadata no rule reads; attrs, a limit named in README's contract. And, found by
comparing every signed definition of site-packages with CPython 3.14's `inspect.signature` (10,139, 4 differing after: 3
`inspect` reading a default of `Parameter.empty` as none, 1 sse_starlette replacing uvicorn's `Server.handle_exit` from
outside, a limit): a method with a parameter Python mangles (`__x`), a definition that may not be the one that runs, or
one inside such a class (`_settled`), and a method or a made `__init__` of a class whose metaclass may make them
otherwise (`_metaclassed`)."""

from __future__ import annotations

import ast
import sys
from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Protocol

from .model import _EVERY_CLASS, _MAKER_MARKS, _STDLIB, Symbol, _owner, _param_name, _private, _spelled
from .uses import BUILTIN, _blocks, _dotted, _expression, _last, is_none

if TYPE_CHECKING:
    from collections.abc import Callable

    from .extract import FileFacts, RawImport
    from .model import Graph

    _Orders = Callable[[str], list[str]]

#: The literal values a decorator's, a call's or a configuration's keyword is read as (`_word`); any other is `?`.
_WORDS = frozenset({"before", "after", "wrap", "plain", "forbid", "allow", "ignore"})
#: The decorators that keep a function's signature, by their full dotted names (amb #1247).
_KEEPERS = frozenset(
    {
        "builtins.staticmethod",
        "builtins.classmethod",
        "abc.abstractmethod",
        "typing.override",
        "functools.cache",
        "functools.lru_cache",
    }
)
#: What each decorator makes of its definition, by its full dotted name; `abc`'s three deprecated ones are each a
#: builtin's subclass, abstract.
_DECORATED = {
    "builtins.property": ("property",),
    "functools.cached_property": ("cached_property",),
    "builtins.staticmethod": ("staticmethod",),
    "builtins.classmethod": ("classmethod",),
    "abc.abstractmethod": ("abstract",),
    "abc.abstractproperty": ("abstract", "property"),
    "abc.abstractclassmethod": ("abstract", "classmethod"),
    "abc.abstractstaticmethod": ("abstract", "staticmethod"),
    "typing.overload": ("overload",),
    "dataclasses.dataclass": ("dataclass",),
}
_NAMEDTUPLE = "typing.NamedTuple"
_PROTOCOL = "typing.Protocol"
_PYDANTIC = frozenset({"pydantic.BaseModel", "pydantic.main.BaseModel"})
_PYDANTIC_V1 = frozenset({"pydantic.v1.BaseModel", "pydantic.v1.main.BaseModel"})
#: The bases outside that make no field and no `__init__` or `__new__` taking arguments (CPython 3.14, probed).
_NEUTRAL = frozenset({"typing.Generic", "abc.ABC"})
#: The bases outside a class up a dataclass's method order may have, passing it no field and no `__init__`: the
#: neutral ones and `typing.Protocol`, which defines `__init_subclass__` alone (CPython 3.14), never the dataclass's own
#: base, as a protocol is never made (`Protocols cannot be instantiated`).
_PASSES_NOTHING = _NEUTRAL | {"typing.Protocol"}
_CLASSVAR, _INITVAR, _KW_ONLY = "typing.ClassVar", "dataclasses.InitVar", "dataclasses.KW_ONLY"
#: The names a dataclass reads in its body's annotations, which must be read by their binding where written so.
_SPECIAL = frozenset({"ClassVar", "InitVar", "KW_ONLY"})
_FIELD = "dataclasses.field"
_PYDANTIC_FIELD = frozenset({"pydantic.Field", "pydantic.fields.Field"})
_CONFIG_DICT = frozenset({"pydantic.ConfigDict", "pydantic.config.ConfigDict"})


@dataclass(frozen=True, slots=True)
class RawCall:
    """A decorator, a value, a class's `model_config` or an annotation's metadata, as written: `name`, its dotted name,
    a call's callee's, empty where it is none, `{}` for a dict literal, `class` for a `class Config`, `?` for what is
    not read; `called` where a call; its positional arguments and keywords (`name=value`, `**` for `**x`), each value a
    literal of `_WORDS`, `True`, `False`, `None` or `...`, else `?`, and `*` for `*x` (`_word`): no source text."""

    line: int
    name: str
    called: bool = False
    args: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RawField:
    """A name a class body annotates, `x: int = 0`, as a dataclass, a NamedTuple and a pydantic model read it for the
    `__init__` they make: `annotation`, the annotation's dotted name past its subscripts (`ClassVar` of `ClassVar[int]`,
    a string's as the expression it holds, the first argument's of `Annotated[...]`), `?` where none; `optional` where
    it admits None as written (`X | None`, `Optional[X]`, `Union[X, None]`); `value`, the value given, None for none;
    `meta`, each call in `Annotated[...]`'s metadata; `nested` under a statement of the body (an `if`, a `try`)."""

    name: str
    line: int
    annotation: str
    optional: bool = False
    value: RawCall | None = None
    meta: tuple[RawCall, ...] = ()
    nested: bool = False


@dataclass(frozen=True, slots=True)
class RawShape:
    """What a definition's statement says of how it is called, by its qualified name: its decorators, in order;
    `again` where its scope binds its name again, a definition's or an assignment's, so the one kept may not be the
    one that runs; `wraps`, a function's, the name its inner function is decorated with where it is a decorator passing
    `*args, **kwargs` on whole (`_wrapper`); a class's keywords, its `model_config` and its fields."""

    qualname: str
    decorators: tuple[RawCall, ...] = ()
    again: bool = False
    wraps: str = ""
    keywords: tuple[str, ...] = ()
    config: RawCall | None = None
    fields: tuple[RawField, ...] = ()


# What one file says


def params_of(node: ast.arguments) -> tuple[str, ...]:
    """A function's parameters as Python writes them, names only (`Symbol.params`): `def f(a, /, b=1, *args, c, d=2,
    **kw)` gives `("a", "/", "b=", "*args", "c", "d=", "**kw")`."""
    positional = [*node.posonlyargs, *node.args]
    first = len(positional) - len(node.defaults)
    held = [f"{one.arg}=" if at >= first else one.arg for at, one in enumerate(positional)]
    if node.posonlyargs:
        held.insert(len(node.posonlyargs), "/")
    if node.vararg is not None:
        held.append(f"*{node.vararg.arg}")
    elif node.kwonlyargs:
        held.append("*")
    held += [
        one.arg if default is None else f"{one.arg}="
        for one, default in zip(node.kwonlyargs, node.kw_defaults, strict=True)
    ]
    if node.kwarg is not None:
        held.append(f"**{node.kwarg.arg}")
    return tuple(held)


def shape_of(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, qualname: str) -> RawShape | None:
    """What a definition's statement says of how it is called: its decorators; a function's wrapper (`_wrapper`); a
    class's keywords, configuration and fields (`_body`); None where it says nothing, as most functions do."""
    decorators = tuple(map(call_of, node.decorator_list))
    if not isinstance(node, ast.ClassDef):
        wraps = _wrapper(node)
        return RawShape(qualname, decorators, wraps=wraps) if decorators or wraps else None
    keywords = tuple(_keyword(one) for one in node.keywords)
    fields, config = _body(node)
    if not (decorators or keywords or config or fields):
        return None
    return RawShape(qualname, decorators, keywords=keywords, config=config, fields=fields)


def _keyword(node: ast.keyword) -> str:
    """A class statement's keyword as `RawCall` writes one, but `metaclass`'s value by its dotted name, which `Signs`
    reads by the file's bindings (`_metaclassed`)."""
    if node.arg == "metaclass":
        return f"metaclass={_dotted(node.value) or '?'}"
    return "**" if node.arg is None else f"{node.arg}={_word(node.value)}"


def call_of(node: ast.expr) -> RawCall:
    """A decorator or a value as `RawCall` writes it."""
    if isinstance(node, ast.Call):
        args = tuple("*" if isinstance(one, ast.Starred) else _word(one) for one in node.args)
        keywords = tuple("**" if one.arg is None else f"{one.arg}={_word(one.value)}" for one in node.keywords)
        return RawCall(node.lineno, _dotted(node.func), True, args, keywords)
    return RawCall(node.lineno, _dotted(node))


def _word(node: ast.expr) -> str:
    """A literal as `RawCall` keeps it: one of a few words, a constant, or `?`; never other text of the file."""
    if isinstance(node, ast.Constant):
        value = node.value
        if value is None or isinstance(value, bool):
            return str(value)
        if value is Ellipsis:
            return "..."
        if isinstance(value, str) and value in _WORDS:
            return value
    return "?"


def _body(node: ast.ClassDef) -> tuple[tuple[RawField, ...], RawCall | None]:
    """A class body's annotated names, in order, and its `model_config` or `class Config`, walked with an explicit
    stack into its statements' blocks, never into a definition."""
    fields: list[RawField] = []
    config: RawCall | None = None
    stack: list[tuple[ast.stmt, bool]] = [(one, False) for one in reversed(node.body)]
    while stack:
        one, nested = stack.pop()
        if isinstance(one, ast.AnnAssign) and isinstance(one.target, ast.Name):
            if one.target.id == "model_config":
                config = RawCall(one.lineno, "?") if nested or one.value is None else _config(one.value)
            else:
                fields.append(_field(one, one.target.id, nested))
        elif isinstance(one, ast.Assign) and any(_named(target, "model_config") for target in one.targets):
            config = RawCall(one.lineno, "?") if nested or len(one.targets) > 1 else _config(one.value)
        elif isinstance(one, ast.ClassDef):
            config = RawCall(one.lineno, "class") if one.name == "Config" else config
        elif not isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef):
            stack += [(held, True) for held in reversed(_blocks(one))]
    return tuple(fields), config


def _named(node: ast.expr, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


def _config(node: ast.expr) -> RawCall:
    """A `model_config` value: a dict literal by its keys, a call as `call_of` reads one, else `?`."""
    if isinstance(node, ast.Dict):
        keywords = tuple(
            f"{key.value}={_word(value)}"
            if isinstance(key, ast.Constant) and isinstance(key.value, str) and key.value.isidentifier()
            else "**"
            for key, value in zip(node.keys, node.values, strict=True)
        )
        return RawCall(node.lineno, "{}", False, (), keywords)
    return call_of(node) if isinstance(node, ast.Call) else RawCall(node.lineno, "?")


def _field(node: ast.AnnAssign, name: str, nested: bool) -> RawField:
    """A class body's annotated name. A quoted annotation is read as the expression it holds, but one naming
    `ClassVar`, `InitVar` or `KW_ONLY` is not read: CPython 3.14 reads `'ClassVar[int]'` as one in a module without
    `from __future__ import annotations`, and as a field in one with it, where it is quoted again (probed); a union,
    `X | None`, is a field's (`|`)."""
    annotation: ast.expr | None = node.annotation
    quoted = isinstance(annotation, ast.Constant) and isinstance(annotation.value, str)
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        annotation = _expression(annotation.value)
    value = None if node.value is None else call_of(node.value)
    if annotation is None:
        return RawField(name, node.lineno, "?", value=value, nested=nested)
    meta: tuple[RawCall, ...] = ()
    if isinstance(annotation, ast.Subscript) and _last(annotation.value) == "Annotated":
        held = annotation.slice.elts if isinstance(annotation.slice, ast.Tuple) else [annotation.slice]
        meta = tuple(call_of(one) for one in held[1:] if isinstance(one, ast.Call))
        annotation = held[0]
    head = annotation
    while isinstance(head, ast.Subscript):
        head = head.value
    written = _dotted(head) or ("|" if isinstance(head, ast.BinOp) and isinstance(head.op, ast.BitOr) else "?")
    if (meta or quoted) and written.rpartition(".")[2] in _SPECIAL:  # `Annotated[ClassVar[int], ...]`: not read
        written = "?"
    return RawField(name, node.lineno, written, _optional(annotation), value, meta, nested)


def _optional(node: ast.expr) -> bool:
    """Whether an annotation admits None as written: `X | None`, `Optional[X]`, `Union[X, None]`, each member read as a
    declared type here reads it (uses.py's `is_none`: `Union[X, "None"]` too, never `X | "None"`). By the name alone,
    as it only lets a field go unpassed, so a misread one misses a break, never makes one."""
    if isinstance(node, ast.Subscript):
        last = _last(node.value)
        held = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        return last == "Optional" or (last == "Union" and any(is_none(one, quoted=True) for one in held))
    stack = [node]
    while stack:
        one = stack.pop()
        if isinstance(one, ast.BinOp) and isinstance(one.op, ast.BitOr):
            stack += [one.left, one.right]
        elif is_none(one, quoted=False):
            return True
    return False


def _wrapper(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """The name `node`'s inner function is decorated with, where `node` is a decorator that keeps the signature of the
    function it takes (the owner's decision, amb #1245): one parameter, `f`; a body of an inner function decorated with
    `X(f)` alone, then `return` of it, a docstring before them allowed; the inner function taking `*args, **kwargs`
    alone and passing both on whole to `f` (`_passes_whole`). Empty for any other; `link` reads whether X is
    `functools.wraps` by the file's bindings."""
    arguments = node.args
    if arguments.posonlyargs or arguments.kwonlyargs or arguments.vararg or arguments.kwarg or len(arguments.args) != 1:
        return ""
    wrapped = arguments.args[0].arg
    body = node.body[1:] if _docstring(node.body[0]) else node.body
    if len(body) != 2 or not isinstance(inner := body[0], ast.FunctionDef | ast.AsyncFunctionDef):
        return ""
    back = body[1]
    if not (isinstance(back, ast.Return) and back.value is not None and _named(back.value, inner.name)):
        return ""
    if len(inner.decorator_list) != 1 or not isinstance(applied := inner.decorator_list[0], ast.Call):
        return ""
    if applied.keywords or len(applied.args) != 1 or not _named(applied.args[0], wrapped):
        return ""
    name = _dotted(applied.func)
    if not name or name.partition(".")[0] in (wrapped, inner.name):
        return ""
    return name if _passes_whole(inner, wrapped) else ""


def _docstring(node: ast.stmt) -> bool:
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)


def _passes_whole(inner: ast.FunctionDef | ast.AsyncFunctionDef, wrapped: str) -> bool:
    """Whether a wrapper takes `*args, **kwargs` alone and uses them only in `wrapped(*args, **kwargs)`, at least once,
    never binding `wrapped` again: a wrapper that pops a keyword, `kwargs.pop("timeout")`, takes one the function does
    not, so it is none. Walked with an explicit stack."""
    held = inner.args
    if held.posonlyargs or held.args or held.kwonlyargs or held.vararg is None or held.kwarg is None:
        return False
    rest, keywords = held.vararg.arg, held.kwarg.arg
    passed = False
    stack: list[ast.AST] = [*inner.body]
    while stack:
        one = stack.pop()
        if isinstance(one, ast.Call) and _passes_on(one, wrapped, rest, keywords):
            passed = True
            continue
        if isinstance(one, ast.Name) and (
            one.id in (rest, keywords) or (one.id == wrapped and type(one.ctx) is not ast.Load)
        ):
            return False
        stack.extend(ast.iter_child_nodes(one))
    return passed


def _passes_on(call: ast.Call, wrapped: str, rest: str, keywords: str) -> bool:
    """`wrapped(*rest, **keywords)`, exactly."""
    if not (_named(call.func, wrapped) and len(call.args) == 1 and len(call.keywords) == 1):
        return False
    starred, keyword = call.args[0], call.keywords[0]
    return (
        isinstance(starred, ast.Starred)
        and _named(starred.value, rest)
        and keyword.arg is None
        and _named(keyword.value, keywords)
    )


# What the files say together


@dataclass(frozen=True, slots=True)
class _Field:
    """A field as a class's made `__init__` takes it: `init` where it is a parameter, `default` where it may be left
    out, `kw_only` where only by its name."""

    name: str
    init: bool = True
    default: bool = False
    kw_only: bool = False


@dataclass(frozen=True, slots=True)
class _Made:
    """What a class here is, as a call of it is checked: `kind`, the maker of its `__init__` (`dataclass`,
    `namedtuple`, `pydantic`, or `plain`); `params` and `signed` as `Symbol` holds them; `marks`; `fields`, a
    dataclass's own or a pydantic model's every one, None where they are not read; `init`, a dataclass's own made
    `__init__`; `forbid`, a pydantic model's `extra="forbid"`, None where not read."""

    kind: str = "plain"
    params: tuple[str, ...] = ()
    signed: bool = False
    marks: frozenset[str] = frozenset()
    fields: tuple[_Field, ...] | None = None
    init: bool = True
    forbid: bool | None = None


_UNREAD = _Made()


class Signs:
    """Each definition's `params`, `signed` and `marks`, from the files' facts and the graph `link` made: a decorator's
    and a base's binding by the walk of uses (`roots`), a decorator here by the use `link` resolved (`rows`), a class's
    bases in the order written and its method order by `link`'s own (`mro`, pytest's fixtures' `_mro`)."""

    def __init__(self, index: _Index, graph: Graph, rows: Iterable[tuple], mro: _Orders) -> None:
        self.index = index
        self.graph = graph
        self.mro = mro
        self.kinds = graph._kinds
        self.shapes = {(path, one.qualname): one for path, held in index.facts.items() for one in held.shapes}
        #: Each class's methods' shapes, by the class's file and qualified name, for a pydantic model's validators.
        self.methods: dict[tuple[str, str], list[RawShape]] = defaultdict(list)
        for (path, qualname), one in self.shapes.items():
            self.methods[path, qualname.rpartition(".")[0]].append(one)
        #: Where the walk of uses found each decorator's and base's first name bound, by file, user, line, name, kind.
        self.roots = {
            (path, one.user, one.line, one.name, one.kind): one.root
            for path, held in index.facts.items()
            for one in held.uses
            if one.kind in ("decorator", "base")
        }
        #: Each decorator's resolved uses, by file, user, line and name: status and definition.
        self.reached: dict[tuple, set[tuple[str, str]]] = defaultdict(set)
        for row in rows:
            if row[4] == "decorator":
                self.reached[row[:4]].add((row[5], row[7]))
        #: Each class's bases in the order written: its id where here, empty otherwise; as written; and the line.
        targets = {(one.symbol, one.line, one.base): one.target for one in graph.inherits}
        self.bases: dict[str, list[tuple[str, str, int]]] = defaultdict(list)
        for path, held in index.facts.items():
            for base in held.bases:
                own = f"{path}::{base.qualname}"
                self.bases[own].append((targets.get((own, base.line, base.base), ""), base.base, base.line))
        self.made: dict[str, _Made] = {}
        self.metaclassed: dict[str, bool] = {}

    def symbols(self) -> tuple[Symbol, ...]:
        """The graph's definitions, each with its parameters, whether it is signed, and its marks."""
        return tuple(self._signed(one) for one in self.graph.symbols)

    def _signed(self, one: Symbol) -> Symbol:
        if one.kind == "variable":
            return one
        shape = self.shapes.get((one.path, one.qualname))
        if one.kind == "class":
            made = self._made(one.id)
            return _as(one, made.params, made.signed, tuple(sorted(made.marks)))
        decorators = shape.decorators if shape is not None else ()
        origins = [self._decorated(one.path, one.qualname, call) for call in decorators]
        marks = tuple(sorted({mark for origin in origins for mark in _DECORATED.get(origin, ())}))
        signed = self._keeps(one, origins)
        return one if not (signed or marks) else _as(one, one.params, signed, marks)

    # Names, by their bindings

    def origin(self, path: str, name: str, root: str | None = "module") -> str:
        """`name`'s full dotted name by the binding its file gives its first part: Python's builtins (`builtins.x`)
        where the walk of uses found it bound nowhere and no star passes it on (`root` `builtin`); else, at the
        module's top, by the imports that run there alone (`Graph._imported_as`), each of a module outside, where no
        definition there and no star that may pass it on binds it too; empty where neither, or two imports bind it
        differently. A name an import of a module here binds is that module's, read through the use `link` resolved
        (`_decorated`)."""
        head, _, rest = name.partition(".")
        if root == "builtin":
            return f"builtins.{name}" if self.index._follow(path, head, 0) is None else ""
        if root != "module" or not name or head in self.index.defined[path]:
            return ""
        held = self.graph._binders.get((path, head))
        if not held or any(one.status != "external" for one in held):  # a module here's name is no outside one
            return ""
        if any(self.index._star_holds(path, raw, head) for raw in self.index._stars_of(path)):
            return ""
        spelled = {_spelled(one) for one in held}
        if len(spelled) != 1:
            return ""
        prefix = spelled.pop()
        return f"{prefix}.{rest}" if rest else prefix

    def _decorated(self, path: str, qualname: str, call: RawCall) -> str:
        """A decorator's full dotted name (`origin`), by where the walk of uses found it bound; else `here:` and the id
        of the one definition here it resolved to, applied as it is, never called."""
        if not call.name:
            return ""
        if origin := self.origin(path, call.name, self.roots.get((path, qualname, call.line, call.name, "decorator"))):
            return origin
        reached = self.reached.get((path, qualname, call.line, call.name), set())
        if call.called or len(reached) != 1:
            return ""
        status, symbol = next(iter(reached))
        return f"here:{symbol}" if status == "local" and symbol else ""

    def _keeps(self, one: Symbol, origins: list[str]) -> bool:
        """Whether a function's or a method's own signature is what a call of it is checked against: no decorator but
        those that keep it, it and what holds it each the one that runs (`_settled`), and for a method, no parameter
        Python mangles (`__x` is `_Cls__x`, as `inspect.signature` gives it) and a class of no metaclass that may make
        its methods otherwise (`_metaclassed`)."""
        if not self._settled(one.path, one.qualname):
            return False
        owner = _owner(one.id)
        mangled = any(_private(_param_name(param)) for param in one.params)
        if self.kinds.get(owner) == "class" and (mangled or self._metaclassed(owner)):
            return False
        return all(origin in _KEEPERS or self._wraps(origin) for origin in origins)

    def _settled(self, path: str, qualname: str) -> bool:
        """Whether the definition kept for `qualname`, and for each definition holding it, is the one that runs: none
        bound again in its scope or kept under `TYPE_CHECKING` (`RawShape.again`), none at the module's top bound again
        by an import or a star after it (`_bound_again`). The corpus of 0.5.0, against CPython 3.14: `class ParamSpec`
        beside `ParamSpec = typing.ParamSpec`, cffi's `class NativeIO` beside `NativeIO = io.StringIO` and httpcore's
        `class AnyIOBackend` under `except ImportError` each ran another's methods."""
        parts = qualname.split(".")
        for at in range(1, len(parts) + 1):
            shape = self.shapes.get((path, ".".join(parts[:at])))
            if shape is not None and shape.again:
                return False
        top = self.index.defined[path].get(parts[0])
        return top is None or not self.index._bound_again(path, top)

    def _metaclassed(self, cls: str) -> bool:
        """Whether a class's metaclass may make its methods, or its call, otherwise than `type` does: a `metaclass=`
        that is not `abc.ABCMeta` by its file's bindings, on it or a class up its order here, or an `enum` base, whose
        `EnumType` makes members and calls `__new__` its own way. The corpus of 0.5.0, against CPython 3.14: pygments'
        `LexerMeta` makes `analyse_text` a static method; httpx's `codes(IntEnum)` defines a `__new__` no call of the
        class runs. A limit, named: a base outside whose own metaclass does so is not read."""
        if (held := self.metaclassed.get(cls)) is not None:
            return held
        found = False
        for here in self.mro(cls):
            path, _, qualname = here.rpartition("::")
            shape = self.shapes.get((path, qualname))
            named = [value for key, value in _pairs(shape.keywords if shape else ()) if key == "metaclass"]
            if any(self.origin(path, one) != "abc.ABCMeta" for one in named) or any(
                origin.startswith("enum.") for origin in self._outside(here)
            ):
                found = True
                break
        self.metaclassed[cls] = found
        return found

    def _wraps(self, origin: str) -> bool:
        """Whether a decorator here, `here:` and its id, is a wrapper that keeps a signature (`_wrapper`), its inner
        function decorated with `functools.wraps` by its file's bindings, its own name bound once."""
        if not origin.startswith("here:"):
            return False
        path, _, qualname = origin.removeprefix("here:").rpartition("::")
        shape = self.shapes.get((path, qualname))
        return (
            shape is not None
            and bool(shape.wraps)
            and not shape.again
            and self.origin(path, shape.wraps) == "functools.wraps"
        )

    # Classes

    def _made(self, cls: str) -> _Made:
        """A class's `_Made`, each of its bases' here made first, by an explicit stack, as a chain of bases may be long;
        one in a cycle no code makes is unread."""
        todo, making = [(cls, False)], set()
        while todo:
            here, done = todo.pop()
            bases = self._here(here)
            if done:
                making.discard(here)
                self.made[here] = self._make(here) if all(one in self.made for one in bases) else _UNREAD
            elif here not in self.made and here not in making:
                making.add(here)
                todo += [(here, True), *((one, False) for one in bases if one not in self.made)]
        return self.made[cls]

    def _make(self, cls: str) -> _Made:
        path, _, qualname = cls.rpartition("::")
        shape = self.shapes.get((path, qualname)) or RawShape(qualname)
        origins = [self._decorated(path, qualname, call) for call in shape.decorators]
        marks = {mark for origin in origins for mark in _DECORATED.get(origin, ())}
        outside = self._outside(cls)
        pydantic = bool(outside & (_PYDANTIC | _PYDANTIC_V1)) or any(
            self.made[one].kind == "pydantic" for one in self._here(cls)
        )
        marks |= {"namedtuple"} if _NAMEDTUPLE in outside else set()
        marks |= {"protocol"} if _PROTOCOL in outside else set()
        marks |= {"pydantic"} if pydantic else set()
        makers = sorted(_MAKER_MARKS & marks)
        if len(makers) != 1 or not self._settled(path, qualname) or (makers != ["pydantic"] and self._metaclassed(cls)):
            return replace(_UNREAD, marks=frozenset(marks))
        if makers == ["dataclass"]:
            made = self._dataclass(cls, shape, origins)
        elif makers == ["namedtuple"]:
            made = self._namedtuple(cls, shape, outside)
        else:
            made = self._pydantic(cls, shape, outside)
        return replace(made, marks=frozenset(marks))

    def _outside(self, cls: str) -> set[str]:
        """The full dotted names of a class's bases that are no class here, by where the walk of uses found each bound;
        `?` for one not read, `object` left out, as every class's."""
        path, _, qualname = cls.rpartition("::")
        found: set[str] = set()
        for target, written, line in self.bases.get(cls, ()):
            if self.kinds.get(target) == "class" or written in _EVERY_CLASS:
                continue
            root = self.roots.get((path, qualname, line, written, "base"))
            found.add(self.origin(path, written, root) or "?" if not target and root else "?")
        return found

    def _here(self, cls: str) -> list[str]:
        return [one for one, _written, _line in self.bases.get(cls, ()) if self.kinds.get(one) == "class"]

    def _defines(self, cls: str, name: str) -> bool:
        """Whether a def of `name` is found up a class's bases here (`Graph.lookup`)."""
        return bool(self.graph.lookup(cls, name))

    def _order(self, cls: str) -> list[str] | None:
        """A class's method order over its bases here, as Python makes it (C3); None where it cannot be made."""
        order = self.mro(cls)
        return None if len(order) == 1 and self._here(cls) else order

    # A dataclass

    def _dataclass(self, cls: str, shape: RawShape, origins: list[str]) -> _Made:
        """A dataclass's made `__init__` (`dataclasses.dataclass`, CPython 3.14): its fields read up its method order,
        each base's here that is a dataclass, then its own; signed where it is made and nothing runs before it or
        in its place, a `__new__` up the order or its own `__init__`."""
        path = cls.rpartition("::")[0]
        flags = _flags(shape.decorators[origins.index("dataclasses.dataclass")])
        own = self._own_fields(path, shape, kw_only=flags.get("kw_only") is True, dataclass=True)
        if len(origins) != 1 or own is None or None in flags.values() or self._outside(cls) - _NEUTRAL:
            return _UNREAD
        init = flags.get("init", True) is not False
        order = self._order(cls)
        # a class up the order with a base outside but those that pass nothing may pass fields on, or an `__init__`,
        # that no reading here sees (review round 2 of 0.5.0, CPython 3.14: `class Mid(LibDC)` here, `LibDC` a
        # dataclass outside, gives `D(Mid)` its field `a`; annotated_types' `Interval` below a protocol stays signed)
        if (
            order is None
            or any(self._outside(one) - _PASSES_NOTHING for one in order[1:])
            or any(self.made[one].fields is None for one in order[1:] if self.made[one].kind == "dataclass")
        ):
            return replace(_UNREAD, kind="dataclass")
        made = _Made("dataclass", fields=own, init=init)
        if f"{cls}.__init__" in self.kinds or self._defines(cls, "__new__"):
            return made
        if not init:
            return replace(made, **self._inherited_init(order))
        fields = self._merged(order, own, "dataclass")
        return replace(made, params=_positional(fields.values()), signed=True)

    def _merged(self, order: list[str], own: tuple[_Field, ...], kind: str = "") -> dict[str, _Field]:
        """The fields a class's made `__init__` takes, by name: its bases' up its method order, farthest first, only
        those of a base of `kind` where given (a dataclass takes a dataclass base's), then its own (`own`); a name
        defined again keeps its first place and takes the later field, as `dataclasses` and pydantic merge them."""
        fields: dict[str, _Field] = {}
        for one in reversed(order[1:]):
            if not kind or self.made[one].kind == kind:
                fields.update((field.name, field) for field in self.made[one].fields or ())
        fields.update((field.name, field) for field in own)
        return fields

    def _inherited_init(self, order: list[str]) -> dict:
        """A dataclass that makes no `__init__` (`init=False`): the `__init__` its method order finds, a base's made one
        taken as it is, else unsigned, one defined here checked in its place."""
        for one in order[1:]:
            if f"{one}.__init__" in self.kinds:
                return {}
            made = self.made[one]
            if made.kind == "dataclass" and made.init:
                return {"params": made.params, "signed": made.signed}
        return {}

    def _own_fields(self, path: str, shape: RawShape, *, kw_only: bool, dataclass: bool) -> tuple[_Field, ...] | None:
        """A dataclass's or a NamedTuple's own fields, in order, a dataclass's `ClassVar` one its `__init__` does not
        take, as `dataclasses` keeps it among the fields, so one redeclared so over a base's field takes that field out
        of the made `__init__` of the class and each below it (review round 2 of 0.5.0, CPython 3.14: `Shadow(seed=1)`
        runs), and `KW_ONLY` making those after it keyword-only; None where any is not read (`_reading`), or a
        NamedTuple holds a `ClassVar` (CPython 3.14: TypeError as the class is made)."""
        found: list[_Field] = []
        after = kw_only
        for one in shape.fields:
            reading = self._reading(path, shape.qualname, one, dataclass=dataclass)
            if reading is None or (reading == _CLASSVAR and not dataclass):
                return None
            if reading == _KW_ONLY:
                after = True
            elif reading == _CLASSVAR:
                found.append(_Field(one.name, init=False))
            elif (field := self._as_field(path, one, kw_only=after, dataclass=dataclass)) is None:
                return None
            else:
                found.append(field)
        return tuple(found)

    def _reading(self, path: str, cls: str, one: RawField, *, dataclass: bool) -> str | None:
        """What a field's annotation makes of it, by its file's bindings: `ClassVar`; for a dataclass, `InitVar` (a
        parameter, no field) and `KW_ONLY`; otherwise a field (`""`). None where not read: under a statement of the
        body, no dotted name, a name the class body binds, or one written as one of the three that the file binds
        otherwise (CPython 3.14: `'ClassVar[int]'` with `ClassVar` unbound is a field)."""
        if one.nested or one.annotation == "?" or f"{path}::{cls}.{one.annotation.partition('.')[0]}" in self.kinds:
            return None
        origin = self.origin(path, one.annotation)
        if origin == _CLASSVAR or (dataclass and origin in (_INITVAR, _KW_ONLY)):
            return origin
        if one.annotation.rpartition(".")[2] in _SPECIAL and origin not in (_INITVAR, _KW_ONLY):
            return None
        return ""

    def _as_field(self, path: str, one: RawField, *, kw_only: bool, dataclass: bool) -> _Field | None:
        """A field as a dataclass's or a NamedTuple's made `__init__` takes it, an `InitVar` keyword-only as a field
        is (CPython 3.14's `_get_field`); None where its value is not read."""
        value = one.value
        if value is None or not value.called:
            return _Field(one.name, default=value is not None, kw_only=kw_only)
        if not dataclass:
            return _Field(one.name, default=True)
        if self.origin(path, value.name) != _FIELD:
            return _Field(one.name, default=True, kw_only=kw_only) if self._plain(path, value.name) else None
        keywords = dict(_pairs(value.keywords))
        if value.args or "**" in keywords or "?" in (keywords.get("init"), keywords.get("kw_only")):
            return None
        default = "default" in keywords or "default_factory" in keywords
        held = keywords.get("kw_only")
        return _Field(one.name, keywords.get("init") != "False", default, kw_only if held is None else held == "True")

    def _plain(self, path: str, name: str) -> bool:
        """Whether a call's callee makes no `Field`: Python's builtin, the standard library's but `dataclasses`', or a
        class here (CPython 3.14: a helper returning `field(kw_only=True)` moves the field it is the default of)."""
        if not name:
            return False
        if "." not in name:
            if (found := self.index._follow(path, name, 0)) is None:
                return name in BUILTIN
            if found != ("", "") and self.kinds.get(found[1]) == "class":
                return True
        origin = self.origin(path, name)
        return bool(origin) and origin.partition(".")[0] in _STDLIB and not origin.startswith("dataclasses.")

    # A NamedTuple

    def _namedtuple(self, cls: str, shape: RawShape, outside: set[str]) -> _Made:
        """A `typing.NamedTuple` class's made `__new__`: its own fields, positional or by keyword; no other base but
        `Generic`, no decorator, no `__init__` of its own (Python calls it too)."""
        path = cls.rpartition("::")[0]
        own = self._own_fields(path, shape, kw_only=False, dataclass=False)
        made = _Made("namedtuple", fields=own)
        if own is None or shape.decorators or self._here(cls) or outside - {_NAMEDTUPLE, "typing.Generic"}:
            return made
        if f"{cls}.__init__" in self.kinds:
            return made
        return replace(made, params=_positional(own), signed=True)

    # A pydantic model

    def _pydantic(self, cls: str, shape: RawShape, outside: set[str]) -> _Made:
        """A pydantic model's `__init__` (pydantic 2.14): every field keyword-only, its bases' first, and `**data`
        unless `extra="forbid"`; unsigned where anything that changes what it takes is not read (the module's
        docstring), or a `__init__` or `__new__` is defined here up its bases, which runs instead."""
        path = cls.rpartition("::")[0]
        here = self._here(cls)
        forbid = self._forbid(path, shape, here)
        own = self._model_fields(path, shape)
        readable = (
            own is not None
            and forbid is not None
            and not shape.decorators
            and not outside & _PYDANTIC_V1
            and not outside - _PYDANTIC - _NEUTRAL
            and all(self.made[one].fields is not None for one in here)
            and not any(map(self._before, self.methods.get((path, shape.qualname), ())))
        )
        order = self._order(cls) if readable else None
        if order is None or own is None:
            return replace(_UNREAD, kind="pydantic")
        fields = self._merged(order, own)
        made = _Made("pydantic", fields=tuple(fields.values()), forbid=forbid)
        if self._defines(cls, "__init__") or self._defines(cls, "__new__"):
            return made
        named = tuple(field.name if not field.default else f"{field.name}=" for field in fields.values())
        params = (("*", *named) if named else ()) + (() if forbid else ("**data",))
        return replace(made, params=params, signed=True)

    def _forbid(self, path: str, shape: RawShape, here: list[str]) -> bool | None:
        """Whether a model's configuration says `extra="forbid"`: its class keywords or its `model_config` (a dict,
        or pydantic's `ConfigDict`), each a literal, else its bases' here, which must agree; None where not read."""
        keywords = dict(_pairs(shape.keywords))
        config = shape.config
        if config is not None:
            if config.name == "{}" or (config.called and self.origin(path, config.name) in _CONFIG_DICT):
                if config.args:
                    return None
                keywords |= dict(_pairs(config.keywords))
            else:
                return None
        if {"**", "metaclass", "alias_generator"} & keywords.keys():
            return None
        if (extra := keywords.get("extra")) is not None:
            return None if extra not in ("forbid", "allow", "ignore") else extra == "forbid"
        held = {self.made[one].forbid for one in here}
        return held.pop() if len(held) == 1 else False if not held else None

    def _model_fields(self, path: str, shape: RawShape) -> tuple[_Field, ...] | None:
        """A model's own fields, keyword-only: never a `ClassVar`, a private `_x` or `model_config`; None where any is
        not read (`_model_field`)."""
        found: list[_Field] = []
        for one in shape.fields:
            if one.name.startswith("_"):
                continue
            reading = self._reading(path, shape.qualname, one, dataclass=False)
            if reading is None:
                return None
            if reading == _CLASSVAR:
                continue
            if (field := self._model_field(path, one)) is None:
                return None
            found.append(field)
        return tuple(found)

    def _model_field(self, path: str, one: RawField) -> _Field | None:
        """A model's field: required unless given a default, by a value or pydantic's `Field` (in its value or its
        `Annotated` metadata), or it admits None; None where an alias may name it, or a value or metadata is not
        read."""
        calls = [*one.meta, *([one.value] if one.value is not None and one.value.called else [])]
        fields = [call for call in calls if self.origin(path, call.name) in _PYDANTIC_FIELD]
        if len(fields) > 1 or any(call not in fields and not self._no_field(path, call.name) for call in calls):
            return None
        default = one.value is not None and not one.value.called
        if fields:
            held = fields[0]
            keywords = dict(_pairs(held.keywords))
            if "*" in held.args or {"**", "alias", "validation_alias"} & keywords.keys():
                return None
            given = held.args[0] if held.args else keywords.get("default")
            default = default or "default_factory" in keywords or (given is not None and given != "...")
        elif one.value is not None and one.value.called:
            default = True
        return _Field(one.name, default=default or one.optional, kw_only=True)

    def _no_field(self, path: str, name: str) -> bool:
        """Whether a call in a model's field makes no `FieldInfo`: as `_plain` reads one, or pydantic's other
        metadata and annotated_types', which constrain or validate a value, never name it."""
        if self._plain(path, name):
            return True
        origin = self.origin(path, name)
        return origin.partition(".")[0] in ("pydantic", "annotated_types") and origin not in _PYDANTIC_FIELD

    def _before(self, method: RawShape) -> bool:
        """Whether a model's method is a validator that runs before its fields are read, or around them: pydantic's
        `model_validator` in a mode not `after`, or `root_validator` with `pre` not False; one named so that is not
        pydantic's by its file's bindings is not read, so taken as one."""
        for call in method.decorators:
            last = call.name.rpartition(".")[2]
            if last not in ("model_validator", "root_validator"):
                continue
            keywords = dict(_pairs(call.keywords))
            if last == "model_validator" and keywords.get("mode") != "after":
                return True
            if last == "root_validator" and (keywords.get("pre", "False") != "False" or "**" in keywords):
                return True
        return False


class _Index(Protocol):
    """What `Signs` reads of `link`'s index, each name as link reads it: the files' facts, each module's definitions,
    and where a name a module binds leads (`_follow`), its star imports, and whether a name is bound again. Named
    here, as this module, part of what makes a record, never imports `link`."""

    @property
    def facts(self) -> Mapping[str, FileFacts]: ...

    @property
    def defined(self) -> Mapping[str, Mapping[str, Symbol]]: ...

    def _follow(self, path: str, name: str, depth: int) -> tuple[str, str] | None: ...

    def _stars_of(self, path: str, *, typing: bool = False) -> list[RawImport]: ...

    def _star_holds(self, path: str, raw: RawImport, name: str, sub: str | None = None) -> bool: ...

    def _bound_again(self, path: str, symbol: Symbol, before: int = sys.maxsize) -> bool: ...


def _as(one: Symbol, params: tuple[str, ...], signed: bool, marks: tuple[str, ...]) -> Symbol:
    """A definition with its signature, made by its constructor: `replace` took a fifth of `Signs`' time over the
    standard library's 57,000 functions and methods (measured for 0.5.0)."""
    return Symbol(one.path, one.qualname, one.kind, one.first, one.head, one.last, params, signed, marks)


def _pairs(keywords: Iterable[str]) -> Iterable[tuple[str, str]]:
    """`RawCall`'s keywords as names and values, `**` its own."""
    for one in keywords:
        name, _, value = one.partition("=")
        yield name, value


def _flags(call: RawCall) -> Mapping[str, bool | None]:
    """A `@dataclass(...)`'s `init` and `kw_only`, each True, False, or None where not read; positional arguments or
    `**` make both unread."""
    keywords = dict(_pairs(call.keywords))
    if call.args or "**" in keywords:
        return {"init": None, "kw_only": None}
    found: dict[str, bool | None] = {}
    for name in ("init", "kw_only"):
        if (value := keywords.get(name)) is not None:
            found[name] = True if value == "True" else False if value == "False" else None
    return found


def _positional(fields: Iterable[_Field]) -> tuple[str, ...]:
    """A made `__init__`'s parameters without `self`, as CPython writes them: those taken by position or keyword in
    order, then `*` and those by keyword alone."""
    held = [one for one in fields if one.init]
    first = [one.name if not one.default else f"{one.name}=" for one in held if not one.kw_only]
    last = [one.name if not one.default else f"{one.name}=" for one in held if one.kw_only]
    return (*first, "*", *last) if last else tuple(first)
