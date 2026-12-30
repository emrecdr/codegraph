"""What each definition's code uses, read from one file alone: every name its code loads, with where Python's scopes
bind it, for `link` to resolve into `model.Use` records. A definition's code is its body, its decorators, its
signature's annotations and defaults, a class's bases and keywords, a variable's value; code at the module's top that
is none of these is the module's own (`user` empty). A function inside a function is none of the module's definitions,
so its code is its enclosing definition's; a class made inside a function is one, named as CPython names it
(`outer.<locals>.Cls`, extract.py), and its code is its own, its name a local of the function (codegraph 0.5.0, item
5, amb #1214/#1215): called or read there, by the bindings that reach the load, as any local's.

Expressions are walked as statements are, with an explicit stack, never by recursion, so no input the parser accepts
stops a walk: a chain of calls as deep as the parser takes on 3.14.10, whose depth follows the C stack, 20,000 calls
on an 8 MB one (macOS, Linux; 100,000 raised RecursionError in it) and 5,000 on Windows' 1-2 MB (measured). The
scopes are Python's: a function's names are those it binds anywhere in it, unless declared `global` or `nonlocal`; a
class body's are read by the body alone, from the line that binds them, never by a function or a comprehension in
it; a comprehension's and a lambda's are their own, and so are type parameters' (PEP 695). So each load is resolved
once the whole file is walked, as Python decides a function's names before it runs it.

What is no use, as it reaches no code of the repository: a builtin's name the module binds nowhere (unless a star
import may pass the name on), a literal's method (`", ".join`), a declared builtin type's (`x: str`), a local's
attribute read where its type is unknown, and a function's call of a function it defines itself. A call
of what cannot be known (an untyped parameter's member, a local bound otherwise, a callee that is no name) is kept,
unresolved, by its name as written, so that a definition's calls are "at least" what the graph lists.

A string is read only where it is a dotted name, and only in these places: a module `import_module("a.b")` imports, a
member `getattr(x, "m")` reads, and a patch's target (`_patch_target`): `mock.patch("a.b.c")`, `mocker.patch("a.b.c")`,
`monkeypatch.setattr("a.b.c", v)` and `monkeypatch.delattr("a.b.c")`, a read of what the string names (root `patch`),
and `patch.object(x, "m")`'s, `monkeypatch.setattr(x, "m", v)`'s and `monkeypatch.delattr(x, "m")`'s, a read of
`x.m` (`_patched_member`), each by the name as written and kept with its callee (`patcher`) for
`link` to say whether the callee is a patch, by the imports or the request that bind it. A patch reads its target and
replaces it, never calls it; a test that patches a target a change renamed fails as it runs, which a comparison of two
graphs finds only where the graph holds the patch (adk-review, amb #1180; a read, no new kind, amb #1187). One told
to make a missing target or let it be, `create=True` or `raising=False`, is kept `lenient`: it runs where its last part
is missing (review round 1 of 0.4.1). So is a member `hasattr(x, "m")` asks for, or `getattr(x, "m", default)` reads:
Python gives False or the default, where `getattr(x, "m")` raises.

Measured at 0.4.0's HEAD (December 2026), built with no configuration, of 6,850, 14,214 and 27,227 calls and
decorators in codegraph, adk-spec and adk-review, 28%, 19% and 26% are Python's own or a function's own nested ones,
and no use; of the call sites kept, 17-33% are outside the repository, and of the rest 66%, 67% and 58% resolve to a
definition
(the prototype measured 62%, 64% and 51% before the imports' run path, 0.4.0). The walk is about 1.6 times the parse
on the standard library's top-level modules. A build takes 1.75 to 2.05 times as long as with no uses, best of seven
at a load of 9-14: 0.08 s, 0.20 s and 0.45 s, then 0.14 s, 0.36 s and 0.80 s; the standard library's 5.1 s, 10.6 s.
A cold `Workspace.open` of 22 clones of the playground's repositories (16 read) took 4.3-4.8 s, 7.2-7.4 s with uses,
a re-open after one edit 1.25-1.32 s, 2.7-2.8 s, most of it reading the other repositories' graphs back, and its
caches grew from 68 MB to 144 MB, the records from 24 MB to 47 MB. Handling the commonest node, a name, without the
stack, or leaving out the constants, saved nothing (measured)."""

from __future__ import annotations

import ast
import builtins
import re
import warnings
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator
from dataclasses import dataclass, field, replace
from typing import Any, Literal, overload

from .model import LOCALS, UseKind

#: The name every parse here is made under (`quiet_parse`), so that one warnings filter silences the parser's own
#: warnings (an invalid escape) for these parses alone. `warnings.catch_warnings` would do it, but it changes
#: process-wide state and is not safe where a caller parses on several threads, as adk-review does.
_PARSED_AS = "<codegraph>"
_QUIET = re.escape(_PARSED_AS)

#: Where a use's first name is bound, for `link`: `module`, the module's top, or nowhere a builtin's name is not;
#: `builtin`, a builtin's name the module binds nowhere, which a star import may pass on; `import`, the function's own
#: import at line `at`; `own`, `chain` is a qualified name of the file's own definitions (a class body's name, a
#: method's class); `super`, the bases of the class `chain` names; `string`, a module's absolute dotted name;
#: `dynamic`, a name bound once to `importlib.import_module` of a literal (`_module_of`), `chain` the module's dotted
#: name, its first `at` parts, then the parts read past it; `patch`, a patch's target a dotted string names
#: (`mock.patch("a.b.c")`), `chain` its parts; `passed`, a member of what a call returns that may be the standard
#: library's function returning an object it is given (`_PASSING`), `classes` the argument's class, its `via` the
#: callee (`_Walk._passed`). The rest are unresolved here, by cause: an untyped `parameter`'s member
#: or call, a `local` bound otherwise (a function's result, a loop, two ways), an `expression` that is no name (a call's
#: result, a subscript, a lambda). `python`, a member of an object declared of a type of Python's own, `chain` the
#: types (`_python`): no use, unless a class here subclasses one and defines the member (`link._Uses._python`).
Root = Literal[
    "module",
    "builtin",
    "import",
    "own",
    "super",
    "string",
    "dynamic",
    "patch",
    "passed",
    "parameter",
    "local",
    "expression",
    "candidates",
    "python",
]
#: Where the class a definition's value is of is named (`RawType`): as a use's first name is bound, or `unknown`, a
#: value of no class read here.
TypeRoot = Literal[Root, "unknown"]
#: A callee or a dotted name is read from its first parts this many, as `link` reads a module's and indexes a path by
#: its last (`link.PARTS_READ`): measured by adk-review, 100 files 1,000 folders deep took 20 s and 432 MB to index
#: with every tail of every path a key.
PARTS = 32
#: An assignment binding more names than this gives its value's uses to the code around it, not to each name: each
#: name's would make the uses grow with the names times the value's size, which no input may do.
SHARED = 32
#: How a base or a callee that is no name is written: a base that is a call by its callee's name, `namedtuple()`
#: (`extract._base_written`); anything else by this, `extract.EXPRESSION` too.
EXPRESSION = "<expression>"
#: The builtins that may bind a name in the module whose code reads them, by no statement: `exec`, and those that give
#: the module's own dictionary (`_Walk._writes`).
WRITING = frozenset({"exec", "globals", "locals", "vars"})
#: The names every module holds that no statement binds: Python's builtins, and the module's own attributes.
BUILTIN = frozenset(dir(builtins)) | {
    "__annotate__",
    "__annotations__",
    "__builtins__",
    "__cached__",
    "__class__",
    "__dict__",
    "__file__",
    "__firstlineno__",
    "__module__",
    "__path__",
    "__qualname__",
    "__static_attributes__",
}
#: The callees that read or import what a string names: `getattr(x, "m")`, `importlib.import_module("a.b")`.
_READERS = frozenset({"getattr", "hasattr"})
_IMPORTERS = frozenset({"import_module", "__import__"})
#: `contextlib.closing`, named once: its call gives a `closing` object, whose `__enter__` returns the argument (`with
#: closing(x) as y`), never the argument itself (`link._Uses._from_passing`).
CLOSING = "contextlib.closing"
_CLOSED = CLOSING.rpartition(".")[2]
#: The standard library's functions that return an object they are given (CPython 3.14), by the dotted name the file
#: imports each by, with the methods a class here on the object's way may define to give back another (`copy` calls
#: `__copy__`, or reduces the object and makes it again): `typing.cast(T, x)` returns `x`, declared a `T`;
#: `copy.copy(x)` and `copy.deepcopy(x)` an object of `x`'s class; `dataclasses.replace(x, ...)` one `x.__class__`
#: makes, as a constructor's object is read (`link._Uses._on`: one whose `__new__` is defined here may be a subclass's);
#: and `contextlib.closing(x)` a `closing` object (`CLOSING`). The walk reads the argument's class (`RawType.via`,
#: `_Walk._passed`), `link` the callee by its dotted name (`_Uses._passing`); read as an object of a class outside, a
#: member's call of what they return was `external` (the owner's approval of 2026-12-17: 36 `typing.cast` calls of
#: site-packages).
PASSING: dict[str, tuple[str, ...]] = {
    "typing.cast": (),
    "copy.copy": ("__copy__", "__reduce_ex__", "__reduce__"),
    "copy.deepcopy": ("__deepcopy__", "__reduce_ex__", "__reduce__"),
    "dataclasses.replace": (),
    CLOSING: (),
}
#: Their last names, by which the walk reads a call as one of theirs, as written (`_Walk._passed`, `_argument`).
_PASSING = frozenset(name.rpartition(".")[2] for name in PASSING)
#: `importlib.import_module`, whose call of a literal gives the module the literal names (`_module_of`): read so only
#: where its callee is bound by an import and `link` finds it importlib's by the file's imports (`_Uses._member`,
#: `_passing`), so a method or a function here of the name is no importlib's (`_Walk._made`, `_imported`; review round 1
#: of 0.5.2: `loader.import_module("m").run()`, a method of a class here, ran `m.run`).
IMPORT_MODULE = "importlib.import_module"
#: A method whose first parameter is its class, so calling that makes the class's object.
_MAKERS = frozenset({"__new__", "__init_subclass__", "__class_getitem__"})
#: The pytest fixtures whose methods patch what a dotted string names: pytest's own `monkeypatch`, and pytest-mock's
#: `mocker`. A patch by one is read only from a parameter of the definition's own, which `link` asks is a request no
#: fixture here answers (`_Uses._patches`); any other patch's callee is bound by imports (amb #1180, #1187).
PATCHING = frozenset({"monkeypatch", "mocker"})
#: The fixtures' methods that take their target from a dotted string, by how many arguments they are given then: pytest
#: 9.2 reads `setattr(target, value)` and `delattr(target)` so, and an object's member otherwise (`_patched_member`).
_BY_FIXTURE: dict[tuple[str, ...], int] = {("monkeypatch", "setattr"): 2, ("monkeypatch", "delattr"): 1}
#: Each node type's fields that may hold a node with a name in it, read once a type.
_FIELDS: dict[type, tuple[str, ...]] = {}
#: What a literal makes, whose methods are Python's own: `", ".join`, `[].append`, `f"{x}".strip`.
_LITERALS = (ast.Constant, ast.JoinedStr, ast.TemplateStr, ast.List, ast.Tuple, ast.Dict, ast.Set, ast.ListComp)
_LITERALS += (ast.SetComp, ast.DictComp)


@dataclass(frozen=True, slots=True)
class RawUse:
    """A name a definition's code uses, as `link` resolves it: `chain`, a dotted name read from where `root` binds its
    first part, then `members`, looked up on an object of the class `chain` names (`dispatch` where a subclass's
    object may be it, so an override may run instead). `patcher`, a patch's callee as written (`mock.patch`,
    `patch.object`, `monkeypatch.setattr`, `mocker.patch`), where the use is the target it reads: a use only where
    `link` finds the callee a patch; `lenient` where that patch is told to make its target or let it be where its last
    part is missing (`_lets_be`), and where the member is one `hasattr(x, "m")` asks for or `getattr(x, "m", default)`
    reads (`_getattr`), so it is a use only where that part is found (`link._Uses._let_be`)."""

    user: str
    line: int
    name: str
    kind: UseKind
    root: Root
    chain: tuple[str, ...] = ()
    members: tuple[str, ...] = ()
    dispatch: bool = False
    at: int = 0
    patcher: tuple[str, ...] = ()
    lenient: bool = False
    #: Where root is `candidates`: each class an object the bindings that reach it may be of, as `RawType`s with no
    #: owner, `members` read on each in `link` (`_Uses._among`; adk-review's ask, amb #1234, codegraph 0.5.0). Where
    #: root is `parameter`, a test's or a fixture's parameter declared by a name: that declaration, read in `link`
    #: (`_Walk._declared_request`, `MODULE_TYPE`).
    classes: tuple[RawType, ...] = ()
    #: A call's arguments, as `model.Use` writes them (`_arguments`), and the use's last line, 0 for its first: a call's
    #: to the end of its arguments (codegraph 0.5.0, items 3 and 13, amb #1247).
    arguments: tuple[str, ...] = ()
    last: int = 0
    #: Where `members` are read on an object: what that object is, `object` an instance, `class` a class itself (a
    #: class method's `cls`, a `type[C]` declaration), empty where the bindings do not say, as `model.Use.on` writes it
    #: once `link` reads the members (codegraph 0.5.0, amb #1271).
    on: str = ""
    #: A call the code does not write but Python runs, a `with`'s `__enter__` and `__exit__` (`_Walk._managed`): kept
    #: only where a class here is known to be the item's (`link._Uses._implied`).
    implied: bool = False


@dataclass(frozen=True, slots=True)
class RawType:
    """A class the code declares or makes a definition's value of (codegraph 0.5.0, item 1, amb #1214/#1215): the value
    of `owner`, a qualified name (an attribute a method sets on its object, a class's variable), is an object of the
    class `chain` names, read where `root` binds its first name as a use's is (`at` as `RawUse`'s); `exact` where a
    constructor made it, so no subclass's object is it, else declared. `unknown` where the value is of no class read
    here: a function's result, a literal, an untyped parameter, a loop's target. `link` gives the definition a class
    only where every such record of it gives the same one (`_Uses._agreed`): exactly one class, or none."""

    owner: str
    line: int
    root: TypeRoot
    chain: tuple[str, ...] = ()
    at: int = 0
    exact: bool = False
    #: Where the value is what a call returns that may be the standard library's function returning an object it is
    #: given (`_PASSING`): the callee's dotted name, bound at the module's top, and the rest the argument's class, read
    #: as that only where `link` finds the callee that function by the file's imports (`_Uses._passing`), else the
    #: callee's call's result, as a constructor's object is (the owner's approval of 2026-12-17).
    via: tuple[str, ...] = ()

    @property
    def key(self) -> tuple[TypeRoot, tuple[str, ...], int, bool, tuple[str, ...]]:
        """The class the record names, and how it is read: whatever definition's value it gives, on whichever line,
        two records alike name one class (`_Walk._classes`, `_passed_one`, `link._Uses._class_of`)."""
        return self.root, self.chain, self.at, self.exact, self.via


#: `RawType`'s root, chain, `at` and `exact`, as `_Walk` reads them for a value given.
_Given = tuple[TypeRoot, tuple[str, ...], int, bool]
#: A use's arguments, its last line, and which of `RawUse`'s marks it has: `lenient`, `implied`, or none.
_Shape = tuple[tuple[str, ...], int, Literal["", "lenient", "implied"]]
#: A use's user, line, name as written and kind: what each of a load's records starts with.
_Head = tuple[str, int, str, UseKind]
#: Where a type's name is bound, as a use's root and chain, and its `at`: the line of the function's import binding
#: it, or how many parts of a `dynamic` chain name the module.
_TypeRoot = tuple[tuple[Root, tuple[str, ...]], int]
_How = tuple  # how a function binds a name: ("import", line), ("param",), ("receiver",), ("def",), ("other",),
# ("class", parts) for a class it makes, `parts` the class's qualified name's,
# ("typed", chain, scope, line) for a declared type, ("union", chains, scope, line, kind) for a declared union of two
# classes or more (`_union`), `kind` "param" for a parameter's, ("made", chain, scope, line) for a constructor's object,
# ("module", chain, scope, line, parts) for `import_module` of a literal, the module's dotted name's parts,
# ("passed", chain, scope, line, call) for a call that may return its argument (`_PASSING`, `_Walk._passed`), and
# ("walrus", node) for `(x := ...)`, by its node, so that `_Flow` finds where it stands


@dataclass(eq=False, slots=True)
class _Scope:
    """Where names are bound: a module's top (its names in `_Walk.top`), a class body (each name's first line), or a
    function, a lambda, a comprehension or type parameters (each name's ways). A method's scope names its class."""

    kind: Literal["module", "class", "function", "comprehension"]
    parent: _Scope | None
    owner: str = ""
    makes: bool = False
    #: What a method's first parameter, and `super()` in it, is (`_Walk._receiver`): `object`, `class`, or empty where
    #: a decorator not read may make it either.
    receives: str = ""
    names: dict[str, list[_How]] = field(default_factory=dict)
    lines: dict[str, int] = field(default_factory=dict)
    declared: dict[str, str] = field(default_factory=dict)
    #: The names a class body binds to something that stays, no exception's name or one deleted alone (`_DELETED`).
    lasting: set[str] = field(default_factory=set)
    #: A function's own statement, whose blocks `_Flow` reads for which bindings reach each load, once a load asks.
    node: ast.FunctionDef | ast.AsyncFunctionDef | None = None
    flow: _Flow | None = None
    #: How many `yield`s and `yield from`s the function's own code holds: where any, its call gives a generator,
    #: whatever its annotation says; a fixture's undeclared value is read where each is a statement (`_yielded_by`).
    yields: int = 0
    #: `owner`'s parts, made once a method's scope asks (`_Walk._received`): `self.m` is a load in most methods.
    parts: tuple[str, ...] = ()
    #: The bindings of each name no flow reads, as none may give a class another does not (`_Walk._reaching`): one of
    #: each kind past `_REACHING` of them, as read whole at each load, a thousand lines of `x = x.y; x.go()` took the
    #: square of the lines (review round 1 of 0.5.7).
    settled: dict[str, list[_How]] | None = None
    #: Where a function's body's loads start in `_Walk.named`: they follow one another, its nested definitions' among
    #: them, as the walk takes the body whole once its statement is read.
    start: int = 0
    #: The qualified name's parts a class defined here is named under, as CPython's `__qualname__` names it: none at a
    #: module's top, a class body's own, a function's body's followed by `<locals>` (extract.py names them alike);
    #: None inside a class none of the module's definitions (`_made_as`).
    prefix: tuple[str, ...] | None = ()
    #: The names a function's own statements declare `global` (`declared_global`), read once a local class asks.
    globals: frozenset[str] | None = None

    def past_comprehensions(self) -> _Scope:
        """The first scope that is no comprehension, this one or one around it: where a `yield` or a walrus in a
        comprehension acts (PEP 572), a load in one runs (`_Walk._loads_of`), and `super()` finds its class."""
        here = self
        while here.kind == "comprehension" and here.parent is not None:
            here = here.parent
        return here


class _Walk:
    """The walk: a stack of nodes, each with its scope, its user and whether it is read as an annotation, kept as four
    lists, not a tuple a node, and each load kept as one tuple to resolve once the scopes are known. Each object a
    walk makes is one the garbage collector counts, and its collections scan the file's whole tree: a tuple, a child
    generator and a closure a node made a module of 100,000 calls take 2.65 s, 0.53 s with the collector off
    (measured on 3.14.10); a library may not turn it off, as its callers parse on several threads."""

    def __init__(self) -> None:
        self.module = _Scope("module", None)
        self.top: set[str] = set()
        #: The module's names bound only as its code runs, a loop's, a `with`'s, an exception's, never by a definition,
        #: an assignment or an import: a value of the module's code, as a function's local is of the function's. An
        #: exception's name is read so past its handler too, where Python has deleted it, a limit: a use of a definition
        #: removed from a module that names an exception so stays unsaid in that module alone.
        self.loose: set[str] = set()
        #: Those something binds to stay, never a `del` or an exception's name alone, which Python deletes as its
        #: handler ends: what an import of the module may find (`FileFacts.loose`; codegraph 0.5.8, amb #1672).
        self.lasting: set[str] = set()
        self.defined: set[str] = set()
        #: The module's names bound more than once at its top, or again by a function's `global`; and those an
        #: assignment binds to `importlib.import_module` of a literal, with the module's parts (`_loaded`).
        self.again: set[str] = set()
        #: The names something but a definition binds to a value: the module's, a function's `global` among them, and a
        #: class body's bound again, by the member's qualified name (`_every_return`).
        self.valued: set[str] = set()
        #: The definitions an `if TYPE_CHECKING:` holds, by identity (`_if`).
        self.declaring: set[int] = set()
        #: What each loop's or `with`'s target is, by its source, its part and how deep it is read (`_element`).
        self.elements: dict[tuple[int, str, int], _How] = {}
        #: The names a function declares `global` and binds: the module's, once the function runs (`walk`).
        self.modules: dict[str, tuple[str, ...]] = {}
        self.stars = False
        #: Whether the code reads a builtin that may bind the module's names (`_writes`).
        self.writes = False
        #: The names the module's top binds to a `fixture(...)` call given no function (`_fixture_call`): a decorator of
        #: such a name makes a fixture (`_fixture`), as pytest_facts' `_marks` reads it.
        self.stored: set[str] = set()
        #: The names the module's top binds to a `TypeVar(...)` call (`_own_type`).
        self.variables: set[str] = set()
        self.nodes: list[ast.AST] = []
        self.scopes: list[_Scope] = []
        self.users: list[str] = []
        self.typed: list[bool] = []
        #: Each name loaded, eight entries a load (`_named`'s arguments), flat: a tuple a load outlived the walk, and
        #: each such object is one the collector counts (with the resolver's own, 340 collections to develop's 120 for
        #: a module of 40,000 classes, 280 without them; measured for 0.4.0). The rare others, `super()`, `Cls().m`
        #: and a patch's target, a tuple each.
        self.named: list = []
        self.loads: list[tuple] = []
        #: A load's arguments and last line (`_Shape`), by its place in `named`, or in `loads` (`load_shapes`): kept
        #: only where it has arguments, ends on a later line or is lenient, as most loads are a name on one line.
        self.shapes: dict[int, _Shape] = {}
        self.load_shapes: dict[int, _Shape] = {}
        #: The module's assignments and `type` statements that stand at its top, under no condition, by identity (a
        #: singleton's and a type alias's, `_types`).
        self.tops: set[int] = set()
        #: Each dotted name loaded, one tuple a name however often it is loaded: a module names the same few many times.
        self.chains: dict[tuple[str, ...], tuple[str, ...]] = {}
        self.uses: list[RawUse] = []
        self.functions: list[_Scope] = []
        #: The body of each of the module's own definitions with a parameter named as a fixture that patches
        #: (`PATCHING`), by its qualified name: a patch by that fixture is read only there.
        self.bodies: dict[_Scope, str] = {}
        #: Each value a definition is given, to read for its class once the scopes are known (`_types`), five entries
        #: each, flat as `named` is: the scope it is given in, the object's name (a method's receiver, empty for a class
        #: body's own name), the name it is given to, the statement, and the line; the statement None where the value
        #: is of no class read here.
        self.given: list = []
        self.handlers: dict[type, Callable[..., None]] = {
            ast.FunctionDef: self._function,
            ast.AsyncFunctionDef: self._function,
            ast.Lambda: self._lambda,
            ast.ClassDef: self._class,
            ast.Assign: self._assign,
            ast.AnnAssign: self._assign,
            ast.AugAssign: self._assign,
            ast.TypeAlias: self._alias,
            ast.Import: self._import,
            ast.ImportFrom: self._import,
            ast.Global: self._declare,
            ast.Nonlocal: self._declare,
            ast.Name: self._name,
            ast.Attribute: self._attribute,
            ast.Call: self._call,
            ast.Subscript: self._subscript,
            ast.Constant: self._constant,
            ast.ListComp: self._comprehension,
            ast.SetComp: self._comprehension,
            ast.GeneratorExp: self._comprehension,
            ast.DictComp: self._comprehension,
            ast.NamedExpr: self._walrus,
            ast.Yield: self._yield,
            ast.YieldFrom: self._yield,
            ast.For: self._for,
            ast.AsyncFor: self._for,
            ast.With: self._with,
            ast.AsyncWith: self._with,
            ast.If: self._if,
            ast.ExceptHandler: self._capture,
            ast.MatchAs: self._capture,
            ast.MatchStar: self._capture,
            ast.MatchMapping: self._capture,
            ast.Load: _nothing,
            ast.Store: _nothing,
            ast.Del: _nothing,
        }

    def walk(self, tree: ast.Module) -> list[RawUse]:
        self.tops = {id(one) for one in tree.body if isinstance(one, ast.Assign | ast.AnnAssign | ast.TypeAlias)}
        self._push(tree.body, self.module, "", False)
        nodes, scopes, users, typed, handlers = self.nodes, self.scopes, self.users, self.typed, self.handlers
        while nodes:
            node = nodes.pop()
            handler = handlers.get(type(node), self._children)
            handler(node, scopes.pop(), users.pop(), typed.pop())
        for one in self.functions:  # a name a function declares `global` and binds is the module's
            bound = {name for name, how in one.declared.items() if how == "global" and name in one.names}
            self.top |= bound
            self.loose |= bound
            self.lasting |= {name for name in bound if any(how is not _DELETED for how in one.names[name])}
            self.again |= bound
            self.valued |= bound
            _shared(one)
        self.loose -= self.defined
        held, shapes = self.named, self.shapes
        found = [
            one if (shape := shapes.get(at)) is None else _shaped(one, shape)
            for at in range(0, len(held), 8)
            if (one := self._named(*held[at : at + 8])) is not None
        ]
        resolve, shapes = (self._super, self._made, self._patch), self.load_shapes
        found += [
            one if (shape := shapes.get(at)) is None else _shaped(one, shape)
            for at, (tag, *rest) in enumerate(self.loads)
            if (one := resolve[tag](*rest)) is not None
        ]
        self.types = self._types()
        self.writes = self._writes()
        self._release()
        return list(dict.fromkeys([*found, *self.uses]))

    def _writes(self) -> bool:
        """Whether the code reads a builtin that may write its module's names (`WRITING`), called, or kept or passed on
        under another name: by Python's scopes, never a function's parameter or local of the name, nor an object's
        member, `self.vars`, `db.exec(...)`; `vars(o)` gives an object's names, not the module's. Read by a pattern over
        the text, two reviews of 0.5.7 in a row found a way to the builtin it lacked (`_exec = exec`, then `from
        builtins import exec as _exec`), each calling an import CPython runs `missing`, and the second `self.vars =
        vars`, a parameter's, read as one. A limit: a module that binds one of the names itself, `vars = {}`, is read so
        too, as what binds it may not have run (no such module in the standard library, site-packages, adk-spec,
        adk-review or codegraph, measured for 0.5.7)."""
        held = self.named
        for at, chain in enumerate(held[1::8]):
            if chain[0] not in WRITING or self._where(held[at * 8], chain[0], held[at * 8 + 2])[0] != "module":
                continue
            given = held[at * 8 + 6] and at * 8 in self.shapes and self.shapes[at * 8][0]
            if not given or chain[0] == "exec":
                return True
        return False

    def _types(self) -> list[RawType]:
        """The class each value a definition is given is of (`given`): a class body's name's, and an attribute's a
        method sets on its object (`self.x = ...`, `cls.x = ...`); a value of None is none, as a call on it raises."""
        found: list[RawType] = []
        returns: dict[str, list[tuple[_Scope, ast.FunctionDef | ast.AsyncFunctionDef]]] = {}
        held = self.given
        for scope, name, member, node, line in zip(*(held[at::5] for at in range(5)), strict=True):
            if name == _RETURNS:
                if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                    returns.setdefault(member, []).append((scope, node))
                continue
            if name == _SINGLETON:
                found += self._singleton(scope, node, member)
                continue
            if name == _ALIASED:
                found += self._aliased(scope, node, member)
                continue
            if name:
                where, binder = self._where(scope, name, line)
                ways = binder.names.get(name, ()) if where == "local" else ()
                if not binder.owner or not ways or any(how[0] != "receiver" for how in ways):
                    continue
                owner = f"{binder.owner}.{member}"
            else:
                owner = f"{scope.owner}.{member}"
            if (held := self._given(scope, node, line, owner)) is not None:
                found.append(held)
        for qualname, defined in returns.items():
            found += self._every_return(qualname, defined)
        return list(dict.fromkeys(found))

    def _every_return(
        self, qualname: str, defined: list[tuple[_Scope, ast.FunctionDef | ast.AsyncFunctionDef]]
    ) -> list[RawType]:
        """What each definition of one name returns (`_returned`). Where there are several, one whose return is not
        read is of a class not known (`unknown`), so that an earlier one never answers for it: click's `convert_type`
        read its first overload's class, where the last definition returned another (found on 2026-12-25 by comparing
        the graph with the calls that ran in its tests). A definition after its `@overload` stubs, or after the one an
        `if TYPE_CHECKING:` holds in its place (`declaring`), is declared by them, and one that gives no object a
        member could be read on is no evidence (`_gives_none`). A name something else binds too (`valued`: `make =
        other`) is of a class not known, a fixture's value too, as what the code calls is then no `def`'s to say (the
        simplify pass of 0.5.6: `make().go()` read `A.go` where CPython runs `B.go`); so is `make = cache(make)`, a
        limit, and so is a name its body declares beside the `def`, `make: object`, a limit too (four in the standard
        library's tests, none in site-packages, adk-spec, adk-review or codegraph, measured for 0.5.7)."""
        valued = qualname in self.valued
        if len(defined) == 1 and not valued:  # as most are
            return self._returned(*defined[0], qualname)
        owners = (qualname, f"{qualname}{FIXTURE_VALUE}")  # `link` reads the second of a fixture alone
        if valued:
            return [RawType(one, defined[0][1].lineno, *_UNKNOWN_TYPE) for one in owners]
        found: list[RawType] = []
        stubbed = False
        for body, node in sorted(defined, key=lambda one: one[1].lineno):  # the walk reads an `if`'s last one first
            said = self._returned(body, node, qualname)
            found += said
            stub = is_stub(node) or id(node) in self.declaring
            if (stub or not stubbed) and not _gives_none(node, body.yields):
                known = {one.owner for one in said}
                found += [RawType(one, node.lineno, *_UNKNOWN_TYPE) for one in owners if one not in known]
            stubbed = stub
        return found

    def _given(self, scope: _Scope, node: ast.stmt | None, line: int, owner: str) -> RawType | None:
        """The class of the value a statement gives `owner`: its declared type (`x: T = ...`), a constructor's object,
        what a call that may return its argument returns (`_passed`), a local's class where every binding that reaches
        it gives one; `unknown` for any other; None for None."""
        value = node.value if isinstance(node, ast.Assign) else None
        if (said := self._said(scope, node, value, line)) is not None:
            return RawType(owner, line, *said)
        if isinstance(value, ast.Constant) and value.value is None:
            return None
        if isinstance(value, ast.Call) and (callee := _chain(value.func)) is not None:
            return self._call_value(scope, value, callee, line, owner)
        if isinstance(value, ast.Name) and scope.kind == "function":
            return self._local_class(scope, value, line, owner)
        return RawType(owner, line, *_UNKNOWN_TYPE)

    def _call_value(self, scope: _Scope, call: ast.Call, callee: tuple[str, ...], line: int, owner: str) -> RawType:
        """The class of what a call gives `owner`: what a standard library function returns as it was given
        (`_passed`), else a constructor's object or a function's return (`_class_named`, `link` reads which). One
        reading for a statement's value (`_given`) and a `return`'s (`_valued`)."""
        passed = self._passed(scope, call, line, owner)
        return passed or RawType(owner, line, *self._class_named(scope, callee, line, exact=True))

    def _passed(self, scope: _Scope, call: ast.Call, line: int, owner: str = "") -> RawType | None:
        """What a call returns where it may be the standard library's function returning an object it is given, by its
        last name as written (`_PASSING`), bound at the module's top: the argument's class (`_argument`), `via` the
        callee, which `link` reads by the file's imports (the owner's approval of 2026-12-17: read as an object of a
        class outside, 36 calls of site-packages' `typing.cast(T, x).m()` were `external`); None for any other."""
        callee = _chain(call.func)
        if callee is None or not self._may_pass(scope, callee, line):
            return None
        return RawType(owner, line, *self._argument(scope, call, callee[-1], line), via=callee)

    def _may_pass(self, scope: _Scope, callee: tuple[str, ...], line: int) -> bool:
        """Whether a callee may be the standard library's function returning an object it is given (`_PASSING`): its
        last name as written one of theirs, its first a name the module's top binds, as `link` reads the file's imports
        that run there (`Graph._imported_as`)."""
        return callee[-1] in _PASSING and self._top_bound(scope, callee, line)

    def _imported(self, scope: _Scope, call: ast.Call, line: int, owner: str) -> RawType | None:
        """What a function's `return` of `import_module` of a literal gives (`_valued`), the module the literal names
        (`_module_of`, `dynamic`), where the callee may be importlib's (`IMPORT_MODULE`), as `_may_pass` reads theirs:
        its first name one the module's top binds, `via` the callee, which `link` reads by the file's imports
        (`_Uses._passing`); None for any other, a method or a function here of the name among them (review round 1 of
        0.5.2), and one a function's own import binds, a limit named. A name bound to it is read by its binding
        (`_module_bound`, `_loaded`), the callee by its last name alone, a limit named."""
        callee = _chain(call.func)
        if callee is None or (parts := _module_of(call)) is None or not self._top_bound(scope, callee, line):
            return None
        return RawType(owner, line, "dynamic", parts, len(parts), True, via=callee)

    def _top_bound(self, scope: _Scope, chain: tuple[str, ...], line: int) -> bool:
        """Whether a dotted name's first name, read from `scope` at `line`, is one the module's top binds, never a
        function's, a class body's or a builtin's: a callee `link` reads by the file's imports (`_may_pass`), a
        module's variable (`_valued`)."""
        return self._type(scope, chain, line) == (("module", chain), 0)

    def _as_made(self, ways: list[_How]) -> list[_How]:
        """`ways`, each binding to a call whose callee may not return its argument (`_may_pass`: one a function binds
        itself, `self.state.copy()`) read as a constructor's object, as it was before such a call was read
        (`_unpassed`)."""
        return _unpassed(ways, self._passes_on)

    def _passes_on(self, how: _How) -> bool:
        """Whether a binding to a call that may return its argument is kept so: its callee may be the standard library's
        function (`_may_pass`), read past what marks a `with`'s target (`_plain_call`)."""
        return self._may_pass(how[2], _plain_call(how[1]), how[3])

    def _argument(self, scope: _Scope, call: ast.Call, last: str, line: int) -> _Given:
        """The class of what `typing.cast`, `copy.copy`, `copy.deepcopy`, `dataclasses.replace` or `contextlib.closing`
        returns, by its arguments as CPython 3.14 reads them: `cast(T, x)`'s declared `T`, as an annotation is read;
        the others' one positional argument's class (`_argument_class`), `replace`'s with its keywords; `unknown` for
        any other shape, a star's, `deepcopy`'s `memo` (which may give back any object) among them."""
        args = call.args
        if any(isinstance(one, ast.Starred) for one in args):
            return _UNKNOWN_TYPE
        if last == "cast":
            declared = _declared(args[0]) or _subscripted(args[0]) if len(args) == 2 and not call.keywords else None
            return self._class_named(scope, declared, line, exact=False)
        if len(args) != 1 or (call.keywords and last != "replace"):
            return _UNKNOWN_TYPE
        return self._argument_class(scope, args[0], line)

    def _argument_class(self, scope: _Scope, value: ast.expr, line: int) -> _Given:
        """An argument's class, as a local's binding gives it: a literal's or a display's type of Python's own, a
        call's result (a constructor's object, a function's return), a local's (`_typed_local`), the method's own
        object (`self`, a subclass's maybe); `unknown` for any other, one a call that may return its own argument
        gives among them (one call read, never one inside another). Whether a binding is such a call is asked
        (`_passes_on`) before any binding is read: read first, the argument's class was read through every call before
        it by recursion, only to be dropped, and about 170 lines of `cfg = replace(cfg, a=i)` in one function raised
        RecursionError, so `build` lost the whole graph (the read-only audit of 2026-12-23). Past that guard no binding
        is such a call (`_passed` reads none), so the local's class is the one every binding gives (the simplify pass of
        0.5.4)."""
        if (made := _literal(value)) is not None:
            return ("python", (made,), 0, True)
        if isinstance(value, ast.Call) and (callee := _chain(value.func)) is not None:
            return self._class_named(scope, callee, line, exact=True)
        if not isinstance(value, ast.Name):
            return _UNKNOWN_TYPE
        where, binder = self._where(scope, value.id, line)
        if where != "local":
            return _UNKNOWN_TYPE
        if binder.receives == "object" and binder.names[value.id] == [("receiver",)]:
            return ("own", tuple(binder.owner.split(".")), 0, False)
        ways = self._resolved(self._reaching(binder, value.id, value))
        if any(how[0] == "passed" and self._passes_on(how) for how in ways):
            return _UNKNOWN_TYPE
        return self._typed_local(self._as_made(ways))

    def _returned(self, body: _Scope, node: ast.FunctionDef | ast.AsyncFunctionDef, qualname: str) -> list[RawType]:
        """The class a function's declared return names (`-> T`, `-> T | None`), read in the scope its signature is
        read in, as `RawType`s: what its call gives, where it is neither a generator's nor a coroutine's, whatever the
        annotation says; and for a fixture, what pytest passes (`FIXTURE_VALUE`): what it returns, or yields, read
        from `Iterator[T]`, `Generator[T, ...]` and their async kin. `-> Self` (typing's) is a method's own class, a
        subclass's object maybe. None named, no evidence; a function with no annotation, at the module's top, gives what
        every `return` gives (`_undeclared`), and one declared by a name that too, apart, for `link` to read where the
        name is `ModuleType` or a type alias of it (`MODULE_TYPE`)."""
        if node.returns is None:
            return self._undeclared(body, node, qualname)
        scope, line = body.parent or body, node.lineno
        chain = _yielded(node.returns) if body.yields else _declared(node.returns) or _subscripted(node.returns)
        own = bool(chain) and (_plain(chain)[-1:] == ("Self",) or self._own_type(body, node, chain))
        itself = own and "." in qualname
        if itself:  # `-> type[Self]`: the class itself
            held: _Given = ("own", (*qualname.split(".")[:-1], *chain[len(_plain(chain)) :]), 0, False)
        else:
            held = self._class_named(scope, chain, line, exact=False)
        if held[0] == "unknown":
            return []
        called = not body.yields and not isinstance(node, ast.AsyncFunctionDef)
        found = [RawType(qualname, line, *held)] if called else []
        if _fixture(node, self.stored):
            found.append(RawType(f"{qualname}{FIXTURE_VALUE}", line, *held))
        return found + self._module_returned(body, node, qualname, chain, held)

    def _own_type(self, body: _Scope, node: ast.FunctionDef | ast.AsyncFunctionDef, chain: tuple[str, ...]) -> bool:
        """Whether a method returns the type its first parameter is declared by, a type variable (`def __enter__(self:
        T) -> T`, `def make(cls: type[T]) -> T`), as code older than typing's `Self` says it (PEP 673): one the method
        declares, `[T]`, or the module's top binds once to a `TypeVar(...)` call. One imported is not read, a limit.
        Only of a parameter that receives the method's object, or a class method's its class (`_receiver`), named as
        Python's code names it (`_RECEIVED`): a static method's `T` is its caller's to give (the simplify pass of
        0.5.6: `Shop.same(Other()).go()` read `Shop.go`), and so is a plain function's in a class body, `def field(v: T)
        -> T`, which the body calls (review round 1 of 0.5.6: `store = field(Store())` read as the class's own object).
        A `cls: T` returned as `T` is the class, not an object of it."""
        name = _plain(chain)
        if not body.owner or len(name) != 1:
            return False
        receiver = [*node.args.posonlyargs, *node.args.args][0]
        first = _declared(receiver.annotation) or ()
        if receiver.arg not in _RECEIVED or _plain(first) != name or (CLASS_OF in first) != body.makes:
            return False
        own = any(isinstance(one, ast.TypeVar) and one.name == name[0] for one in node.type_params)
        return own or (name[0] in self.variables and name[0] not in self.again)

    def _module_returned(
        self,
        body: _Scope,
        node: ast.FunctionDef | ast.AsyncFunctionDef,
        qualname: str,
        chain: tuple[str, ...] | None,
        held: _Given,
    ) -> list[RawType]:
        """What a function at the module's top declared by a name returns, read as an undeclared return is
        (`_undeclared`, every guard of it), each record's owner marked `MODULE_RETURN`, for `link` to read where the
        declaration is `ModuleType` or a type alias of it (`MODULE_TYPE`): an alias is read there alone, one imported
        from another file among them (review round 1 of 0.5.5: `-> Mod`, `Mod = ModuleType`, read the class outside).
        None for a type of Python's own, for `type[...]`, and for a method, whose override may return another
        module."""
        if not chain or held[0] == "python" or _CLASSNESS.intersection(chain):
            return []
        return [replace(one, owner=f"{one.owner}{MODULE_RETURN}") for one in self._undeclared(body, node, qualname)]

    def _undeclared(self, body: _Scope, node: ast.FunctionDef | ast.AsyncFunctionDef, name: str) -> list[RawType]:
        """What a function at the module's top with no return annotation gives (the owner's approval of 2026-12-17):
        each value its `return`s give (`_valued`), a `return` of None or a bare one none, as `Optional` is read, so
        that `link` gives its call the one class every one agrees on (`_Uses._agreed`); for a fixture, what pytest
        passes, what it returns or, for a generator, each statement `yield` (`FIXTURE_VALUE`). None where its name is
        bound again (`again`), or a decorator may change what it returns (any but `staticmethod`, `classmethod`,
        `functools.cache` or `lru_cache`, by its name as written, and a fixture's own, `_KEEPING`), or its call gives a
        coroutine or a generator (a fixture's generator aside). A method's is not read: a subclass's override may
        return another, `return self` among them (a limit, named). Measured, built with their configuration: 118 calls
        of adk-spec and 311 of adk-review resolved, among them adk-review's `cli` fixture's module (`load_command`'s
        `import_module` of a literal)."""
        fixture = _fixture(node, self.stored)
        if "." in name or name in self.again or isinstance(node, ast.AsyncFunctionDef) or (body.yields and not fixture):
            return []
        if not all(_keeps(one, fixture, self.stored) for one in node.decorator_list):
            return []
        values = _yielded_by(node, body.yields) if body.yields else _returned_by(node)
        if values is None:
            return []
        owner = f"{name}{FIXTURE_VALUE}" if fixture else name
        found = [self._valued(body, one, one.lineno, owner) for one in values if not is_none(one, quoted=False)]
        return [] if any(one.root == "unknown" and not one.via for one in found) else found

    def _valued(self, scope: _Scope, value: ast.expr, line: int, owner: str) -> RawType:
        """The class of what a `return` (or a fixture's `yield`) gives, as `owner`'s, by the rules a binding is read
        by: a literal's or a display's type of Python's own; a call's result, the module `import_module` of a literal
        names (`_imported`), what a standard library function returns as given (`_passed`), a constructor's object or
        a function's return (`_class_named`, `link` reads which, a helper's undeclared return among them); a local's
        class (`_ways_class`), or the module it is bound once to (`_module_bound`); a name of the module's top, its
        value (`VALUE_OF`: a singleton's object, read in `link` as the variable's); `unknown` for any other."""
        if (made := _literal(value)) is not None:
            return RawType(owner, line, "python", (made,), 0, True)
        if isinstance(value, ast.Call) and (callee := _chain(value.func)) is not None:
            if (module := self._imported(scope, value, line, owner)) is not None:
                return module
            return self._call_value(scope, value, callee, line, owner)
        if not isinstance(value, ast.Name):
            return RawType(owner, line, *_UNKNOWN_TYPE)
        where, binder = self._where(scope, value.id, line)
        if where == "local":
            ways = self._resolved(self._reaching(binder, value.id, value))
            if (parts := _module_bound(ways)) is not None:
                return RawType(owner, line, "dynamic", parts, len(parts), True)
            return self._ways_class(ways, line, owner)
        if where == "module" and self._top_bound(scope, (value.id,), line):
            return RawType(owner, line, "module", (value.id, VALUE_OF), 0, True)
        return RawType(owner, line, *_UNKNOWN_TYPE)

    def _singleton(self, scope: _Scope, node: ast.stmt | None, name: str) -> list[RawType]:
        """`ENGINE = Engine()` at a module's top, as Graphify guards it (codegraph 0.5.0, item 1): the constructor a
        bare name the module binds once, the name one the module binds once, no function's `global` binding it again
        and no star import that may (`again`, `stars`), the statement under no condition (`tops`). Its object is
        exactly the class's, read as a constructor's is (`_class_named`)."""
        value = node.value if isinstance(node, ast.Assign | ast.AnnAssign) else None
        if self.stars or name in self.again or "," in name or node is None:
            return []
        callee = value.func.id if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) else ""
        if (own := self._own_once(scope, node, value, callee)) is not None and own[0] == "python":  # amb #1257-#1262
            return [RawType(name, node.lineno, *own)]
        if not callee or callee in self.again or callee not in self.top:
            return []
        held = self._class_named(scope, (callee,), node.lineno, exact=True)
        return [] if held[0] == "unknown" else [RawType(name, node.lineno, *held)]

    def _aliased(self, scope: _Scope, node: ast.stmt | None, name: str) -> list[RawType]:
        """A type alias at the module's top (the owner's approval of 2026-12-17): `Alias = Repo`, `Dep =
        Annotated[Service, Depends(get)]`, `Alias: TypeAlias = Repo` or `type Dep = Service` (`_aliasing`), as
        `RawType`s of `name` and `ALIASED`, for `link` to read where the alias annotates or is called
        (`_Uses._aliased`): the class its value names, as a declaration's is (`_declared`), or each class of a union
        (`_union`). `exact` where the alias is the class itself, its dotted name after `Annotated`, so that a call makes
        the class's object and a member is the class's (CPython 3.14: typing's alias passes both on); a `type`
        statement, a union and `Optional` are none Python calls (TypeError). Guarded as a singleton is: bound once,
        under no condition (`tops`), and no star import or function's `global` may bind it again; a value that names no
        class, a builtin's or a subscripted generic's (`list[Repo]`, `type[Repo]`), is none, as before."""
        value = getattr(node, "value", None)
        if self.stars or name in self.again or node is None or value is None:
            return []
        chain = _declared(value)
        chains = (chain,) if chain else _union(value)
        if not chains or CLASS_OF in chains[0]:  # `Alias = type[Repo]`: the class itself, a generic's subscript
            return []
        itself = not isinstance(node, ast.TypeAlias) and _chain(_unannotated(value)) is not None
        found: list[RawType] = []
        for one in chains:
            held = self._class_named(scope, one, node.lineno, exact=itself)
            if held[0] in ("unknown", "python"):  # a builtin's, Python's own type: as before
                return []
            found.append(RawType(f"{name}{ALIASED}", node.lineno, *held))
        return found

    def _own_once(self, scope: _Scope, node: ast.stmt, value: ast.expr | None, callee: str) -> _Given | None:
        """What a module's top binds a name to once where it may be of a type of Python's own: a builtin's
        declaration (`NAMES: list[str] = []`), a literal or a display (`_said`), or a builtin's call (`TABLE =
        dict()`, `callee` the bare name called); None for any other statement, a bare declaration among them, read
        as a constructor's object (`_singleton`)."""
        if value is None:
            return None
        if (said := self._said(scope, node, value, node.lineno)) is not None:
            return said
        if callee in BUILTIN and callee not in self.top:
            return self._class_named(scope, (callee,), node.lineno, exact=True)
        return None

    def _said(self, scope: _Scope, node: ast.stmt | None, value: ast.expr | None, line: int) -> _Given | None:
        """What a statement says its value is itself: its declared type's class (`x: T = ...`, read as `_class_named`
        reads a declaration), or the type of Python's own a literal or a display makes (`_literal`); None for any
        other. The head of `_given` and of `_own_once`, each of which reads the rest its own way."""
        if isinstance(node, ast.AnnAssign):
            declared = _declared(node.annotation) or _subscripted(node.annotation)
            return self._class_named(scope, declared, line, exact=False)
        if (made := _literal(value)) is not None:
            return ("python", (made,), 0, True)
        return None

    def _local_class(self, scope: _Scope, value: ast.Name, line: int, owner: str = "") -> RawType:
        """A local's class, as `owner`'s, where every binding that reaches the value gives one (`_typed`), read where
        each was written, or what the one call that may return its argument it is bound to returns (`_passed`);
        `unknown` for any other."""
        where, binder = self._where(scope, value.id, line)
        if where != "local":
            return RawType(owner, line, *_UNKNOWN_TYPE)
        return self._ways_class(self._resolved(self._reaching(binder, value.id, value)), line, owner)

    def _ways_class(self, ways: list[_How], line: int, owner: str) -> RawType:
        """`_local_class`'s reading of the bindings that reach a local, as `owner`'s: what the one call that may return
        its argument they stand for returns (`_passed_one`), else the class every one gives (`_typed_local`). Apart, so
        that a `return` of a local (`_valued`) reads the ways it already has once."""
        if (held := self._passed_one(ways, owner)) is not None and not held[1]:
            return held[0]
        return RawType(owner, line, *self._typed_local(self._as_made(ways)))

    def _typed_local(self, ways: list[_How]) -> _Given:
        """`_local_class`'s reading of the ways that reach a local: a type of Python's own each gives (`_own_of`), or
        the one class every one gives (`_typed`); `unknown` for any other."""
        if (own := self._own_of(ways)) is not None:
            return ("python", own[0] or own[1][:1], 0, not own[0])
        if (typed := _typed(ways)) is None:
            return _UNKNOWN_TYPE
        chain, places, dispatch = typed
        roots = {self._type(one, chain, at) for one, at in places}
        root = roots.pop() if len(roots) == 1 else None
        return (*root[0], root[1], not dispatch) if isinstance(root, tuple) else _UNKNOWN_TYPE

    def _class_named(self, scope: _Scope, chain: tuple[str, ...] | None, line: int, *, exact: bool) -> _Given:
        root = self._type(scope, chain, line) if chain else None
        if root == "" and chain and (own := _python(_plain(chain), declared=not exact)) is not None:  # Python's own
            return ("python", (own[0],), 0, own[1])
        return (*root[0], root[1], exact) if isinstance(root, tuple) else _UNKNOWN_TYPE

    def _release(self) -> None:
        """Let go of the walk's cycles, so that it is freed as soon as the walk returns, never left to the garbage
        collector: its handlers are its own bound methods, and a function's ways hold its scope. Left so, each file's
        walk, and the tree it held, waited for a collection, which scanned every one kept so: the standard library's
        extraction took 13.4 s, 11.9 s once the tree was let go, and develop's 10.9 s (measured for 0.5.0)."""
        self.named = []
        self.handlers = {}
        self.elements = {}
        for one in self.functions:
            one.node = one.flow = None
            one.names = {}

    def _one(self, node: ast.AST, scope: _Scope, user: str, typed: bool) -> None:
        self.nodes.append(node)
        self.scopes.append(scope)
        self.users.append(user)
        self.typed.append(typed)

    def _push(self, nodes: Iterable[ast.AST | None], scope: _Scope, user: str, typed: bool) -> None:
        for one in reversed(list(nodes)):
            if one is not None:
                self._one(one, scope, user, typed)

    def _children(self, node: ast.AST, scope: _Scope, user: str, typed: bool) -> None:
        """What a node holds, read from its fields, as `ast.iter_child_nodes` reads them, with no generator made and
        no operator or context, which hold no name."""
        if (names := _FIELDS.get(type(node))) is None:
            names = _FIELDS[type(node)] = tuple(one for one in node._fields if one not in ("ctx", "op", "ops"))
        nodes, scopes, users, types = self.nodes, self.scopes, self.users, self.typed
        for name in names:
            value = getattr(node, name, None)
            for one in value if isinstance(value, list) else (value,):
                if isinstance(one, ast.AST):
                    nodes.append(one)
                    scopes.append(scope)
                    users.append(user)
                    types.append(typed)

    def _bind(self, scope: _Scope, name: str, how: _How, line: int) -> None:
        value = how[0] != "def" and how is not _DELETED
        if how is not _DELETED and (scope.kind == "module" or scope.declared.get(name) == "global"):
            self.lasting.add(name)
        if scope.kind == "module":
            if name in self.top:
                self.again.add(name)
            self.top.add(name)
            if value:
                self.valued.add(name)
            (self.loose if how[0] == "other" else self.defined).add(name)
        elif scope.kind == "class" and scope.declared.get(name) == "global":
            # a class body's `global` binds the module's name as its code runs, as a function's does (`walk`): review
            # round 3 of 0.5.0, CPython 3.14 runs `from m import G` where only `class C: global G; G = 1` binds it
            self.top.add(name)
            self.loose.add(name)
            self.again.add(name)
            self.valued.add(name)
        elif scope.kind == "class":
            if value:
                self.valued.add(f"{scope.owner}.{name}")
            scope.lines[name] = min(scope.lines.get(name, line), line)
            if how is not _DELETED:
                scope.lasting.add(name)
        else:
            scope.names.setdefault(name, []).append(how)

    def _qualname(self, scope: _Scope, name: str, user: str) -> str:
        """The qualified name a definition at `scope` has among the module's, or the enclosing one's where none."""
        if scope.kind == "module":
            return name
        return f"{scope.owner}.{name}" if scope.kind == "class" and scope.owner else user

    # Statements

    def _function(self, node: ast.FunctionDef | ast.AsyncFunctionDef, scope: _Scope, user: str, _typed: bool) -> None:
        self._bind(scope, node.name, ("def",), node.lineno)
        qualname = self._qualname(scope, node.name, user)
        outer = self._parameters(node.type_params, scope, qualname)
        for one in node.decorator_list:
            self._decorator(one, scope, qualname, node.name)
        arguments = node.args
        self._push([*arguments.defaults, *arguments.kw_defaults], scope, qualname, False)
        inner = None if scope.prefix is None else (*scope.prefix, node.name, LOCALS)
        body = _Scope("function", outer, node=node, prefix=inner)
        self.functions.append(body)
        receiver = self._receiver(node, scope, body)
        named = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
        if qualname != user and any(one.arg in PATCHING for one in named):  # the module's own, as `_qualname` names
            self.bodies[body] = qualname
        for one, how in _parameter_hows(arguments, receiver, outer):
            self._bind(body, one.arg, how, node.lineno)
        every = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg]
        self._push([one.annotation for one in every if one is not None], outer, qualname, True)
        self._push([node.returns], outer, qualname, True)
        self._push(node.body, body, qualname, False)
        body.start = len(self.named)  # the body is walked next, its loads from here on (`_loads_of`)
        # the module's own, as `_qualname` names: its return's class, declared, or for a function at the module's top
        # what each `return` gives (`_undeclared`); every method, as one undeclared may be the one that runs
        # (`_every_return`)
        if qualname != user:
            self.given += (body, _RETURNS, qualname, node, node.lineno)

    def _receiver(self, node: ast.FunctionDef | ast.AsyncFunctionDef, scope: _Scope, body: _Scope) -> ast.arg | None:
        """A method's first parameter, by which its object is named, where its class is one of the module's: never a
        static method's. `cls` of a class method, or of `__new__`, names the class itself."""
        if scope.kind != "class" or not scope.owner:
            return None
        decorators = {_last(one.func if isinstance(one, ast.Call) else one) for one in node.decorator_list}
        held = [*node.args.posonlyargs, *node.args.args]
        if "staticmethod" in decorators or not held:
            return None
        body.owner = scope.owner
        body.makes = "classmethod" in decorators or node.name in _MAKERS
        if all(map(_receiving, node.decorator_list)):
            classed = {"classmethod", "abstractclassmethod"} & decorators or node.name in _MAKERS
            body.receives = "class" if classed else "object"
        return held[0]

    def _lambda(self, node: ast.Lambda, scope: _Scope, user: str, _typed: bool) -> None:
        self._push([*node.args.defaults, *node.args.kw_defaults], scope, user, False)
        body = _Scope("function", scope)
        self.functions.append(body)
        arguments = node.args
        for one in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg]:
            if one is not None:
                self._bind(body, one.arg, ("param",), node.lineno)
        self._one(node.body, body, user, False)

    def _class(self, node: ast.ClassDef, scope: _Scope, user: str, _typed: bool) -> None:
        """A class is a definition of the module's (extract.py), named under `scope`'s prefix; in a function, its name
        is bound to it (`("class", parts)`), so that the function's code reaches it. One none of the module's
        (`_made_as`) is its enclosing definition's code, as before codegraph 0.5.0."""
        parts = _made_as(scope, node.name)
        local = scope.kind == "function" and parts is not None
        self._bind(scope, node.name, ("class", parts) if local else ("def",), node.lineno)
        qualname = ".".join(parts) if parts is not None else user
        outer = self._parameters(node.type_params, scope, qualname)
        for one in node.decorator_list:
            self._decorator(one, scope, qualname, node.name)
        for one in node.bases:
            self._base(one, outer, qualname)
        self._push([one.value for one in node.keywords], outer, qualname, False)
        owner = qualname if parts is not None else ""
        self._push(node.body, _Scope("class", outer, owner=owner, prefix=parts), qualname, False)

    def _parameters(self, params: list[ast.type_param], scope: _Scope, user: str) -> _Scope:
        """The scope type parameters bind their names in, around a definition's signature and body (PEP 695)."""
        if not params:
            return scope
        held = _Scope("function", scope)
        for one in params:
            self._bind(held, getattr(one, "name", ""), ("other",), one.lineno)
            self._push([getattr(one, "bound", None), getattr(one, "default_value", None)], held, user, True)
        return held

    def _assign(self, node: ast.Assign | ast.AnnAssign | ast.AugAssign, scope: _Scope, user: str, _typed: bool) -> None:
        """An assignment's value is used by the names it binds at a module's or a class's top, each a definition;
        in a function, by the function, where a name it binds keeps how: a declared type, or a constructor's
        object."""
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        annotation = node.annotation if isinstance(node, ast.AnnAssign) else None
        if scope.kind not in ("module", "class"):
            self._assign_local(node, targets, scope, user)
            self._push([node.value], scope, user, False)
            self._push([annotation], scope, user, True)
            return
        self._push(targets, scope, user, False)  # each name bound, an attribute's or a subscript's object read
        names = [one.id for target in targets for one in _names(target)]
        if scope.kind == "class" and scope.owner:  # a class body's own name: its declared class, or its value's
            for one, alone in _named(node, targets):
                self.given += (scope, "", one.id, alone, node.lineno)
        if scope.kind == "module":
            self.defined.update(names)
            # the whole value a name's alone: a tuple's or a list's part is its own element's (`_at_top`), never the
            # whole's (review round 1 of 0.5.2: `(x,) = [Repo()]` read `x` as the list, `x.go()` as Python's own)
            whole = all(type(one) is ast.Name for one in targets)
            if id(node) in self.tops and whole and (_singly(node) or isinstance(node, ast.AnnAssign)):
                self.given += (scope, _SINGLETON, ",".join(names), node, node.lineno)
            if id(node) in self.tops:
                self._at_top(node, targets, names, scope)
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
                self._called(node.value, {one.id for one in targets if isinstance(one, ast.Name)})
        users = dict.fromkeys(self._qualname(scope, one, user) for one in names) if names else {user: None}
        for one in users if len(users) <= SHARED else (user,):
            self._push([node.value], scope, one, False)
            self._push([annotation], scope, one, True)

    def _called(self, value: ast.Call, names: set[str]) -> None:
        """The module's `names` an assignment binds to a call whose result is read by its callee: `import_module` of a
        literal (`modules`), a `fixture(...)` given no function (`stored`), a `TypeVar(...)` (`variables`)."""
        if (parts := _module_of(value)) is not None:
            self.modules.update((one, parts) for one in names)
        if _fixture_call(value):
            self.stored |= names
        if _last(value.func) == "TypeVar":
            self.variables |= names

    def _at_top(
        self, node: ast.Assign | ast.AnnAssign | ast.AugAssign, targets: list[ast.expr], names: list[str], scope: _Scope
    ) -> None:
        """What an assignment at the module's top, under no condition, gives its names besides a singleton's of the
        whole (`_assign`), for `_types` to read: each name a tuple's part binds to a bare name's call or a literal, as
        a singleton (`_unpacked`, `_singleton`), and a type alias (`_aliasing`, `_aliased`)."""
        for one, alone in _unpacked(node, targets):
            if _singly(alone):
                self.given += (scope, _SINGLETON, one.id, alone, node.lineno)
        if _aliasing(node):
            self.given += (scope, _ALIASED, names[0], node, node.lineno)

    def _assign_local(
        self, node: ast.Assign | ast.AnnAssign | ast.AugAssign, targets: list[ast.expr], scope: _Scope, user: str
    ) -> None:
        """A function's assignment: each name it binds keeps how, and each attribute it sets on an object by name
        (`self.x = ...`) the value it is given (`given`); any other target is walked, its object read. A tuple's or a
        list's part given its own element (`_paired`) is set as by an assignment of its own."""
        for one, alone in _pairs(node, targets):
            self._set(one, alone, scope, user)

    def _set(self, one: ast.expr, node: ast.Assign | ast.AnnAssign | ast.AugAssign, scope: _Scope, user: str) -> None:
        """What a function's assignment `node` does to one target (`_assign_local`)."""
        if isinstance(one, ast.Name):
            self._bind(scope, one.id, _assigned_how(node, scope), node.lineno)
        elif isinstance(one, ast.Attribute) and isinstance(one.value, ast.Name):
            self.given += (scope, one.value.id, one.attr, node, node.lineno)
            self._one(one.value, scope, user, False)
        else:
            self._one(one, scope, user, False)

    def _alias(self, node: ast.TypeAlias, scope: _Scope, user: str, _typed: bool) -> None:
        self._bind(scope, node.name.id, ("def",), node.lineno)
        if id(node) in self.tops and not node.type_params:  # a type alias at the module's top (`_aliased`)
            self.given += (scope, _ALIASED, node.name.id, node, node.lineno)
        qualname = self._qualname(scope, node.name.id, user)
        self._one(node.value, self._parameters(node.type_params, scope, qualname), qualname, True)

    def _import(self, node: ast.Import | ast.ImportFrom, scope: _Scope, _user: str, _typed: bool) -> None:
        self.stars = self.stars or any(one.name == "*" for one in node.names)
        for name, alias, how in _imports(node):
            self._bind(scope, name, how, alias.lineno)

    def _if(self, node: ast.If, scope: _Scope, user: str, typed: bool) -> None:
        """An `if`, the functions an `if TYPE_CHECKING:` holds noted (`declaring`): a type checker reads each in place
        of the one that runs."""
        if typing_only(node):
            self.declaring |= {id(one) for one in node.body}
        self._children(node, scope, user, typed)

    def _declare(self, node: ast.Global | ast.Nonlocal, scope: _Scope, _user: str, _typed: bool) -> None:
        for name in node.names:
            scope.declared[name] = "global" if isinstance(node, ast.Global) else "nonlocal"
            if scope.kind == "class" and isinstance(node, ast.Global) and name in scope.lines:
                # bound under one `if` or `try` with its `global`, a block's last statement walked first: Python refuses
                # a `global` after the binding (review round 1 of 0.5.10: the module's name was read as the class's)
                # An exception's name is gone as its handler ends (review round 2 of 0.5.10).
                self._bind(scope, name, _OTHER if name in scope.lasting else _DELETED, scope.lines.pop(name))

    def _capture(self, node: ast.AST, scope: _Scope, user: str, typed: bool) -> None:
        """An exception's name or a pattern's capture (`_captured`), bound where it stands, and what it holds."""
        if name := node.name if isinstance(node, ast.ExceptHandler) else _captured(node):
            how = _DELETED if isinstance(node, ast.ExceptHandler) else _OTHER
            self._bind(scope, name, how, getattr(node, "lineno", 0))
        self._children(node, scope, user, typed)

    # Expressions

    def _name(self, node: ast.Name, scope: _Scope, user: str, typed: bool) -> None:
        if isinstance(node.ctx, ast.Load):
            kind: UseKind = "annotation" if typed else "read"
            self._load(scope, (node.id,), node.lineno, kind, user, node.id, call=False, node=node)
        else:
            self._bind(scope, node.id, _DELETED if isinstance(node.ctx, ast.Del) else _OTHER, node.lineno)

    def _attribute(self, node: ast.Attribute, scope: _Scope, user: str, typed: bool) -> None:
        if isinstance(node.ctx, ast.Load):
            shape: _Shape = ((), node.end_lineno or node.lineno, "")
            self._reach(node, scope, user, "annotation" if typed else "read", shape)
            return
        if isinstance(node.ctx, ast.Store) and isinstance(node.value, ast.Name):  # unpacked, a loop's, a `with`'s
            self.given += (scope, node.value.id, node.attr, None, node.lineno)
        self._one(node.value, scope, user, False)

    def _reach(self, node: ast.expr, scope: _Scope, user: str, kind: UseKind, shape: _Shape) -> None:
        """A name, or a member chain read or called (`_member`), and what it holds, walked on."""
        self._push(self._member(node, scope, user, kind, shape), scope, user, False)

    def _member(self, node: ast.expr, scope: _Scope, user: str, kind: UseKind, shape: _Shape) -> list[ast.expr]:
        """A name, or a member chain, loaded from where it is read: from a name, a dotted name; from `super()`, the
        bases' member; from a call of a dotted name, `Cls().m`, a member of the object it makes. A call of anything else
        is unresolved, by its name as written, but a literal's, whose method is Python's own. What it holds that is
        still to be walked is returned. `shape`, the use's arguments, last line and mark (`_Shape`)."""
        members, root = _unwound(node)
        line = node.lineno
        if isinstance(root, ast.Name):
            chain = (root.id, *members)
            self._load(scope, chain, line, kind, user, ".".join(chain), call=kind == "call", node=root, shape=shape)
            return []
        if isinstance(root, ast.Call) and members and (callee := _chain(root.func)) is not None:
            self._shape(self.load_shapes, len(self.loads), line, shape)
            written = ".".join(members)
            if callee == ("super",):
                self.loads.append((0, scope, members, line, kind, user, f"super().{written}"))
                return [*root.args, *(one.value for one in root.keywords)]
            self.loads.append((1, scope, callee, members, line, kind, user, f"{'.'.join(callee)}().{written}", root))
        elif kind == "call" and not isinstance(root, _LITERALS):
            held = RawUse(user, line, _written(node), "call", "expression")
            self.uses.append(_shaped(held, shape) if _says(shape, line) else held)
        return [root]

    def _call(self, node: ast.Call, scope: _Scope, user: str, typed: bool) -> None:
        """A call: its callee reached, and where its callee's last name says so (asked once, as every call asks it),
        a member `getattr` reads, a module `import_module` imports, or a patch's target."""
        func, arguments = node.func, list(node.args)
        last = _last(func)
        end = node.end_lineno or node.lineno
        shape: _Shape = (_arguments(node), end, "")
        if type(func) is ast.Call and (held := _getattr(func)) is not None:  # `getattr(x, "m")(...)`, called
            chain, rest, _lenient = held  # a call given a default is kept as written, a limit (`_getattr`)
            self._load(scope, chain, node.lineno, "call", user, ".".join(chain), call=True, shape=shape)
            self._push(rest, scope, user, False)
        else:
            self._reach(func, scope, user, "call", shape)
        if last in _READERS and (held := _getattr(node)) is not None:  # `getattr(x, "m")`: the member, read
            chain, rest, lenient = held
            self._load(scope, chain, node.lineno, "read", user, ".".join(chain), call=False, shape=((), end, lenient))
            arguments = []
            self._push(rest, scope, user, False)
        elif last in _IMPORTERS and arguments and (named := _dotted_text(arguments[0])):
            parts = tuple(named.split("."))[:PARTS]
            self.uses.append(RawUse(user, node.lineno, named, "import", "string", parts, last=end))
        if last in _PATCH_LAST and (patched := _patch_target(node)) is not None:
            self.loads.append((2, scope, *patched, node.lineno, user))
        self._push([*arguments, *(one.value for one in node.keywords)], scope, user, typed)

    def _subscript(self, node: ast.Subscript, scope: _Scope, user: str, typed: bool) -> None:
        """In an annotation, `Literal[...]` holds values, never names, and `Annotated[T, ...]` a type and then any
        values: their strings are no annotations to read."""
        last = _last(node.value) if typed else ""
        if last not in ("Literal", "Annotated"):
            self._children(node, scope, user, typed)
            return
        self._one(node.value, scope, user, True)
        held = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
        typed_first = last == "Annotated"
        self._push(held[1:] if typed_first else held, scope, user, False)
        if typed_first and held:
            self._one(held[0], scope, user, True)

    def _constant(self, node: ast.Constant, scope: _Scope, user: str, typed: bool) -> None:
        """A string annotation, `"Repo"` or `Optional["Repo"]`, is read as the expression it holds, at its line."""
        if typed and isinstance(node.value, str) and (held := _expression(node.value)) is not None:
            ast.increment_lineno(held, node.lineno - 1)
            self._one(held, scope, user, True)

    def _comprehension(self, node: ast.expr, scope: _Scope, user: str, typed: bool) -> None:
        """A comprehension's own scope; its first iterable is read in the scope around it, as Python reads it."""
        generators: list[ast.comprehension] = getattr(node, "generators", [])
        inner = _Scope("comprehension", scope)
        self._one(generators[0].iter, scope, user, typed)
        for index, one in enumerate(generators):
            self._push([one.target, *one.ifs, one.iter if index else None], inner, user, typed)
        held = [node.key, node.value] if isinstance(node, ast.DictComp) else [getattr(node, "elt", None)]
        self._push(held, inner, user, typed)

    def _for(self, node: ast.For | ast.AsyncFor, scope: _Scope, user: str, _typed: bool) -> None:
        """A loop: each name its target binds, with its way (`_target_hows`), then its iterable, the objects its target
        sets members of, its body and its `else`."""
        for name, how in _target_hows(node, scope):
            self._bind(scope, name.id, how, name.lineno)
        target = node.target
        rest = [] if isinstance(target, ast.Name) else [one for one in _leaves([target]) if type(one) is not ast.Name]
        self._push([node.iter, *rest, *node.body, *node.orelse], scope, user, False)

    def _with(self, node: ast.With | ast.AsyncWith, scope: _Scope, user: str, _typed: bool) -> None:
        """A `with`: each name its items bind, with its way (`_target_hows`), then their context managers, the objects
        they set members of, and its body."""
        for name, how in _target_hows(node, scope):
            self._bind(scope, name.id, how, name.lineno)
        runs = _AMANAGING if isinstance(node, ast.AsyncWith) else _MANAGING
        for item in node.items:
            self._managed(item.context_expr, runs, scope, user)
        targets = [one.optional_vars for one in node.items if one.optional_vars is not None]
        rest = [one for one in _leaves(targets) if not isinstance(one, ast.Name)]
        self._push([*(one.context_expr for one in node.items), *rest, *node.body], scope, user, False)

    def _managed(self, item: ast.expr, runs: tuple[tuple[str, tuple[str, ...]], ...], scope: _Scope, user: str) -> None:
        """What a `with` runs on an item's object, its `__enter__` and its `__exit__`, each read as the call Python
        makes, `lock.__enter__()`, at the item's line, and `implied`, as the code does not write it (codegraph 0.5.6,
        amb #1583, #1585: a changed `__exit__` had no caller, and the shape was the one missed most often of the calls
        that ran in five projects' tests). What the item holds is walked by its own reading. None over `super()` itself:
        Python looks both up on the object's type, and `super` holds none (CPython 3.14: TypeError)."""
        if isinstance(item, ast.Call) and _chain(item.func) == ("super",):
            return
        for method, arguments in runs:
            run = ast.Attribute(item, method, ast.Load(), lineno=item.lineno, col_offset=item.col_offset)
            self._member(run, scope, user, "call", (arguments, item.end_lineno or item.lineno, "implied"))

    def _yield(self, node: ast.Yield | ast.YieldFrom, scope: _Scope, user: str, typed: bool) -> None:
        """A `yield` makes the function around it a generator's (`_Scope.yields`), and what it holds is read."""
        scope.past_comprehensions().yields += 1
        self._children(node, scope, user, typed)

    def _walrus(self, node: ast.NamedExpr, scope: _Scope, user: str, typed: bool) -> None:
        """`(x := ...)` binds `x` in the scope around its comprehensions (PEP 572)."""
        here = scope.past_comprehensions()
        self._bind(here, node.target.id, ("walrus", node) if here.kind == "function" else ("other",), node.lineno)
        self._one(node.value, scope, user, typed)

    def _decorator(self, node: ast.expr, scope: _Scope, user: str, decorated: str) -> None:
        """A decorator is the decorated definition's use, a call of it; `@x.setter` on a property `x` names the
        definition it defines again, one in the graph, and is none."""
        target = node.func if isinstance(node, ast.Call) else node
        chain = _chain(target)
        if chain is None:
            self._one(node, scope, user, False)
            return
        if chain[0] != decorated:
            root = _unwound(target)[1]
            named = root if isinstance(root, ast.Name) else None
            shape: _Shape = ((), node.end_lineno or node.lineno, "")
            self._load(
                scope, chain, node.lineno, "decorator", user, ".".join(chain), call=True, node=named, shape=shape
            )
        if isinstance(node, ast.Call):
            if (patched := _patch_target(node)) is not None:  # `@mock.patch("a.b.c")`: the decorated definition's
                self.loads.append((2, scope, *patched, node.lineno, user))
            self._push([*node.args, *(one.value for one in node.keywords)], scope, user, False)

    def _base(self, node: ast.expr, scope: _Scope, user: str) -> None:
        """A base's dotted name, past its subscripts (`Generic[T]`), as `Inherit` writes it; a call's callee a call.
        Its first name is given, so that in a function the bindings that reach the class statement are read (`_Flow`):
        `del B` after `class C(B)` binds nothing the base reads (CPython 3.14)."""
        while isinstance(node, ast.Subscript):
            self._one(node.slice, scope, user, False)
            node = node.value
        if (chain := _chain(node)) is not None:
            root = _unwound(node)[1]
            named = root if isinstance(root, ast.Name) else None
            shape: _Shape = ((), node.end_lineno or node.lineno, "")
            self._load(scope, chain, node.lineno, "base", user, ".".join(chain), call=False, node=named, shape=shape)
        else:
            self._one(node, scope, user, False)

    # Resolving each load, once every scope's names are known

    def _load(
        self,
        scope: _Scope,
        chain: tuple[str, ...],
        line: int,
        kind: UseKind,
        user: str,
        name: str,
        *,
        call: bool,
        node: ast.Name | None = None,
        shape: _Shape | None = None,
    ) -> None:
        """A dotted name loaded, `node` the name it starts from where `_Flow` may ask which bindings reach it; `shape`,
        its arguments and last line, where given."""
        chain = self.chains.setdefault(chain[:PARTS], chain[:PARTS])
        if shape is not None:
            self._shape(self.shapes, len(self.named), line, shape)
        self.named += (scope, chain, line, kind, user, name, call, node)

    @staticmethod
    def _shape(shapes: dict[int, _Shape], at: int, line: int, shape: _Shape) -> None:
        """A load's `_Shape`, kept by its place where it says more than a name on its line does."""
        if _says(shape, line):
            shapes[at] = shape

    def _named(
        self,
        scope: _Scope,
        chain: tuple[str, ...],
        line: int,
        kind: UseKind,
        user: str,
        name: str,
        call: bool,
        node: ast.AST | None,
    ) -> RawUse | None:
        where, binder = self._where(scope, chain[0], line)
        head: _Head = (user, line, name, kind)
        if where == "module":
            if chain[0] in self.loose:
                return RawUse(*head, "local") if call else None
            if len(chain) > 1 and (parts := self._loaded(chain[0])) is not None:
                self.uses.append(RawUse(user, line, chain[0], "read", "module", chain[:1]))  # the variable, read
                return RawUse(*head, "dynamic", (*parts, *chain[1:])[:PARTS], at=len(parts))
            if chain[0] in self.top or chain[0] not in BUILTIN:
                return RawUse(*head, "module", chain)
            # a builtin decorator is kept for what it makes of its definition (`Symbol.marks`, sign.py): no use, as
            # `link` reads a builtin no star passes on
            return RawUse(*head, "builtin", chain) if self.stars or kind == "decorator" else None
        if where == "class":  # a class body's name: the class's member, where the class is one of the module's
            if binder.owner:
                return RawUse(*head, "own", (*binder.owner.split("."), *chain))
            return RawUse(*head, "local") if call else None
        return self._local(head, chain, binder, call, node)

    def _local(
        self, head: _Head, chain: tuple[str, ...], binder: _Scope, call: bool, node: ast.AST | None
    ) -> RawUse | None:
        """A name a function binds, read by the bindings that may reach the load (`_reaching`): through its own
        import, its object (`self`), a declared or a constructed type's object; else, where called, unresolved by why;
        a local's own read, or its own function's call, is no use. Where no binding reaches it, it raises as it runs
        (`UnboundLocalError`), and reaches nothing."""
        ways = binder.names[chain[0]]
        if len(ways) == 1 and ways[0][0] != "item":  # bound once, as most names are: a read of its value is no use
            if len(chain) == 1 and not call and ways[0][0] not in _NAMING:
                return None
        elif (ways := self._ways(binder, chain, call, node)) is None:
            return None
        if ways and {how[0] for how in ways} - {"none"} == {"class"}:  # the class it made, as a call of None raises
            return RawUse(*head, "own", (*_made_here(ways), *chain[1:])[:PARTS])
        if not _passes(ways):  # as most are: no call that may return its argument to read (`_passed_use`, `_as_made`)
            return self._by_ways(head, chain, binder, call, ways)
        if len(chain) > 1 and (passed := self._passed_use(head, chain, ways)) is not None:
            return passed
        return self._by_ways(head, chain, binder, call, self._as_made(ways))

    def _by_ways(
        self, head: _Head, chain: tuple[str, ...], binder: _Scope, call: bool, ways: list[_How]
    ) -> RawUse | None:
        """A load of a local, by the ways of the bindings that may reach it (`_local`), a declared union's each of its
        members' (`_spread`); a parameter declared as a union no class settles is read as an undeclared one is, by a
        fixture's value or as a parameter (review round 1 of 0.5.1: `cfg: Config | dict` lost its fixture's value)."""
        if not ways:
            return RawUse(*head, "local") if call else None
        raw, ways = ways, _spread(ways)
        kinds = {how[0] for how in ways}
        if kinds == {"import"}:
            return _imported(head, chain, ways)
        if kinds == {"receiver"}:
            return self._received(head, chain, binder, call)
        if kinds <= {"def"}:
            return None
        if len(chain) > 1 and (parts := _module_bound(ways)) is not None:
            return RawUse(*head, "dynamic", (*parts, *chain[1:])[:PARTS], at=len(parts))
        if len(chain) > 1 and (own := self._own_of(ways)) is not None:
            return RawUse(*head, "python", own[0], members=chain[1:], dispatch=True) if call and own[0] else None
        if (
            len(chain) > 1
            and (found := self._classed(head, chain, binder, list(map(_as_builtin, ways)), call)) is not _UNCLASSED
        ):
            return found
        parameter = kinds == {"param"} or _union_parameter(raw)
        if parameter and len(chain) > 1 and _requests(binder, head[0], raw, self.stored):  # pytest's value
            return RawUse(*head, "parameter", chain[:1], members=chain[1:], dispatch=True)
        if not call:
            return None
        return RawUse(*head, "parameter" if parameter else "local")

    def _passed_use(self, head: _Head, chain: tuple[str, ...], ways: list[_How]) -> RawUse | None:
        """A member of what a local is bound to, where every binding that reaches it is a call that may return its
        argument and all give one class (`_passed_one`), `with closing(x) as y`'s `y` among them, whose `__enter__`
        returns `x` (`link._Uses._from_passing`); None for any other, two such calls giving two classes each then a
        candidate's (`_classes`)."""
        if (held := self._passed_one(ways)) is None:
            return None
        one, marker = held
        members = (marker, *chain[1:]) if marker else chain[1:]
        return RawUse(*head, "passed", members=members[:PARTS], classes=(one,))

    def _passed_one(self, ways: list[_How], owner: str = "") -> tuple[RawType, str] | None:
        """What every binding in `ways` gives, where each is a call that may return its argument (`_passed`) and all
        give one class (anyio's `stdin = cast(ByteSendStream, process.stdin)` on two branches), as `owner`'s, and the
        `with`'s `__enter__()` they stand for, if any; None for any other. A binding to None is none, as `_typed` reads
        it: a call on None raises."""
        if len(ways) > 1:
            ways = [how for how in ways if how != _NONE]
        if not ways or any(how[0] != "passed" for how in ways):
            return None
        found: dict[tuple, tuple[RawType, str]] = {}
        for _kind, callee, scope, line, call in ways:
            if (one := self._passed(scope, call, line, owner)) is None:
                return None
            marker = callee[-1] if callee[-1] in _ENTERING else ""
            found.setdefault((one.key, marker), (one, marker))
        return found.popitem()[1] if len(found) == 1 else None

    def _own_of(self, ways: list[_How]) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
        """Where every binding that may reach a use gives a value of a type of Python's own (a literal, a builtin's
        declaration, constructor or documented result, `_python`), the types a declaration may give a subclass's
        object of, then every type, each sorted; None where any gives another (codegraph 0.5.0, amb #1257-#1262)."""
        if len(ways) > 1:
            ways = [how for how in ways if how != _NONE]
        declared: set[str] = set()
        named: set[str] = set()
        for how in map(_as_builtin, ways):
            if how[0] == "literal":
                named.add(how[1][0])
                continue
            chain = _plain(how[1]) if how[0] in ("typed", "made") else ()
            if not chain or chain[0] not in BUILTIN or chain[-1] in _ENTERING:
                return None
            if self._type(how[2], chain, how[3]) != "" or (own := _python(chain, declared=how[0] == "typed")) is None:
                return None
            named.add(own[0])
            if not own[1]:
                declared.add(own[0])
        return (tuple(sorted(declared)), tuple(sorted(named))) if named else None

    def _declared_request(self, head: _Head, binder: _Scope, ways: list[_How]) -> RawType | None:
        """The declaration of a test's or a fixture's parameter declared by a name, where it is the one binding that
        reaches the load (`_requests`), its own signature's, never a local declared in the body: `link` reads the
        parameter by it, as `_object` would have, unless it is `ModuleType` or a type alias of it (`MODULE_TYPE`),
        where it takes the fixture's value (`_Uses._requested`). An alias is read in `link` alone, one imported from
        another file among them, so every such declaration is kept (review round 1 of 0.5.5: `fx: Mod`, `Mod =
        ModuleType`, read the class outside). None for any other, `type[...]` among them."""
        how = ways[0] if len(ways) == 1 else None
        if how is None or how[0] != "typed" or how[2] is not binder.parent or _MARKS.intersection(how[1]):
            return None
        return self._candidate(how) if _requests(binder, head[0], ways, self.stored) else None

    def _classed(
        self, head: _Head, chain: tuple[str, ...], binder: _Scope, ways: list[_How], call: bool
    ) -> RawUse | None:
        """A member of an object of the class every binding that reaches it gives (`_typed`), or, where each gives a
        declared class but they give two or more, of each (`_classes`); `_UNCLASSED` where any gives none. A test's or
        a fixture's parameter declared by a name is a request, its declaration kept (`_declared_request`), its object
        an object of the class where `link` reads it by that, as `_object` writes a plain declaration's (`on`)."""
        if (declared := self._declared_request(head, binder, ways)) is not None:
            return RawUse(
                *head, "parameter", chain[:1], members=chain[1:], dispatch=True, classes=(declared,), on="object"
            )
        if (typed := _typed(ways)) is not None:
            return self._object(head, *typed, chain[1:], call)
        if classes := self._classes(ways):
            return RawUse(*head, "candidates", members=chain[1:][:PARTS], classes=classes)
        return _UNCLASSED

    def _classes(self, ways: list[_How]) -> tuple[RawType, ...]:
        """The classes an object may be of where every binding that reaches it gives a declared class, but not one
        (adk-review's ask, amb #1234, its yes on the shape in #1240; codegraph 0.5.0): `n = Email()` on one branch,
        `n = Sms()` on the other, each read where it was written, as `RawType`s with no owner, in the order bound. None
        where any binding is neither a declaration nor a call (an undeclared parameter, a loop's target, a module's
        object: untyped, as agreed in amb #1226), or names what no import or definition binds (a builtin); `link` leaves
        the use untyped where one names no class here (`_Uses._among`: an undeclared function's result)."""
        ways = [how for how in ways if how != _NONE]
        if any(how[0] not in ("typed", "made", "passed") or how[1][-1] in _ENTERING for how in ways):
            return ()
        if len({(how[1], how[4] if how[0] == "passed" else None) for how in ways}) < 2:
            return ()
        found: dict[tuple, RawType] = {}
        for how in ways:
            if (one := self._candidate(how)) is None:
                return ()
            found.setdefault(one.key, one)
        return tuple(found.values()) if len(found) > 1 else ()

    def _candidate(self, how: _How) -> RawType | None:
        """One binding's class for `_classes`: a declared class's, a constructor's object's, or what a call that may
        return its argument returns (`_passed`: `parent = cast(FSCollector, x)` beside `parent: Collector`, pytest's
        `FSCollector.__init__`); None where its name is bound nowhere `_type` reads."""
        kind, chain, scope, line = how[:4]
        if kind == "passed":
            return self._passed(scope, how[4], line)
        if not isinstance(root := self._type(scope, chain, line), tuple):
            return None
        (base, held), at = root
        return RawType("", line, base, held, at, kind == "made")

    def _received(self, head: _Head, chain: tuple[str, ...], binder: _Scope, call: bool) -> RawUse | None:
        """A member of a method's object (`self.m`), or, in a class method or `__new__`, its class called (`cls()`): a
        member of the method's class, or a subclass's; any other call of it unresolved."""
        if binder.owner and not binder.parts:
            binder.parts = tuple(binder.owner.split("."))
        if binder.owner and len(chain) > 1:
            return RawUse(*head, "own", binder.parts, members=chain[1:], dispatch=True, on=binder.receives)
        if binder.makes and call:
            return RawUse(*head, "own", binder.parts, dispatch=True)
        return RawUse(*head, "local") if call else None

    def _ways(self, binder: _Scope, chain: tuple[str, ...], call: bool, node: ast.AST | None) -> list[_How] | None:
        """The ways of the bindings that may reach a load of `chain` (`_reaching`), where the name is bound other than
        once (`_local` reads a name bound once); None for a local's own value read, as most loads are, which is no use
        unless an import binds it, and is never read for its bindings unless one may."""
        ways = binder.names[chain[0]]
        alone = len(chain) == 1 and not call
        if alone and not any(how[0] in _NAMING for how in ways):
            return None
        if len(ways) > 1:
            ways = self._reaching(binder, chain[0], node)
        if alone and ways and not any(how[0] in _NAMING for how in ways):
            return None
        return self._resolved(ways)

    def _resolved(self, ways: list[_How], depth: int = 0) -> list[_How]:
        """`ways`, each of a loop's or a `with`'s target read for the class it gives (`_element`); more than `_REACHING`
        that may say two things, of no class, as one of no class known makes them all."""
        if len(ways) == 1:  # as most are
            return [self._element(ways[0], depth)] if ways[0][0] == "item" else ways
        if len(ways) > _REACHING:
            return [_OTHER]
        return [self._element(how, depth) if how[0] == "item" else how for how in ways]

    def _element(self, how: _How, depth: int) -> _How:
        """The way a loop's or a `with`'s target is bound (`_element_read`), read once a depth: read again on every way
        to it, 24 lines of `with lock as lock: pass` took 7.5 s, each target the one before it (the simplify pass of
        0.5.6, measured)."""
        key = (id(how[1]), how[2], depth)
        if (held := self.elements.get(key)) is None:
            held = self.elements[key] = self._element_read(how, depth)
        return held

    def _element_read(self, how: _How, depth: int) -> _How:
        """The way a loop's or a `with`'s target is bound, read from the bindings that reach its iterable or context
        manager, a name (codegraph 0.5.0, item 1): an element of the one container class they declare (`list[T]`,
        `dict[K, V]`'s keys, values or items), or what the one class they give declares `__enter__` returns
        (`_ENTERING`, read in `link`), and where it is bound once to `closing(x)`, `x`, as `with closing(x) as y` reads
        it (`_entered`, `_passed_use`; review round 1 of 0.5.2: `y = closing(Repo()); with y as z` read `z` as the
        `closing` object's, `z.go()` outside, where CPython 3.14 runs `Repo.go`); any other, a way of no class. A loop
        over a loop's target is read as deep as `_ITEMS`."""
        _kind, source, part, scope = how
        where, binder = self._where(scope, source.id, source.lineno)
        if depth >= _ITEMS or where != "local":
            return _OTHER
        ways = _unpassed(self._resolved(self._reaching(binder, source.id, source), depth + 1), _closing)
        if part in _ENTERING:
            if len(ways) == 1 and ways[0][0] == "passed":
                return ("passed", (*ways[0][1], part), *ways[0][2:])
            typed = _typed(ways)
            if typed is None or len(typed[1]) != 1:
                return _OTHER
            chain, ((at, line),), dispatch = typed
            return ("typed" if dispatch else "made", (*chain, part), at, line)
        found = {_element_of(one, part) for one in ways}
        held = found.pop() if len(found) == 1 else None
        return ("typed", *held) if held is not None else _OTHER

    def _reaching(self, binder: _Scope, name: str, node: ast.AST | None) -> list[_How]:
        """The ways of `binder`'s bindings of `name` that may reach the load at `node` (`_Flow`), where the function
        binds it two ways that may say two things; every way where the load is none `_Flow` reads (a closure's, which
        runs after any binding; a lambda's; an annotation's), or the name is one it cannot read alike (`_Flow.sure`)."""
        if binder.settled is not None and name in binder.settled:
            return binder.settled[name]
        ways = binder.names[name]
        if node is None or binder.node is None:
            return ways
        if binder.flow is None:
            if not _may_differ([_OTHER if self._hopeless(how) else how for how in ways]):
                if len(ways) > _REACHING:  # all that say what a value is say the same, so one of each kind says it
                    ways = list({how[0]: how for how in reversed(ways)}.values())
                binder.settled = {**(binder.settled or {}), name: ways}
                return ways
            binder.flow = _Flow(binder.node, binder, self._loads_of(binder))
        found = binder.flow.reaching(name, node)
        return ways if found is None else found

    def _hopeless(self, how: _How) -> bool:
        """Whether a binding is a call whose result is of no class read here whatever reaches the call: a member of an
        object a local names (`x = x.strip()`), as no type is read of such a call (`_type`). Bound so and otherwise
        only so, a name answers every load alike, and no flow is read for it: a third of the standard library's flows
        were of such names (measured for 0.5.0)."""
        if how[0] not in ("made", "passed") or len(how[1]) < 2:
            return False
        where, binder = self._where(how[2], how[1][0], how[3])
        kinds = {one[0] for one in binder.names.get(how[1][0], ())} if where == "local" else {"import"}
        return not kinds & {"import", "receiver", "module"}

    def _loads_of(self, binder: _Scope) -> list[ast.Name]:
        """The names `binder`'s code loads where they run, its comprehensions' among them, never a lambda's or an
        annotation's, read from the loads its body's walk kept, from `_Scope.start` to the first of no scope in it: a
        list a function, kept as the walk ran, made the collector run more (the standard library's extraction took 0.4 s
        more, measured for 0.5.0), and one pass over every load of the module took 0.05 s more on it."""
        held = self.named
        found: list[ast.Name] = []
        for at in range(binder.start, len(held), 8):
            scope = inner = held[at]
            while inner is not None and inner is not binder:
                inner = inner.parent
            if inner is None:
                break
            node = held[at + 7]
            if scope.past_comprehensions() is binder and node is not None and held[at + 3] != "annotation":
                found.append(node)
        return found

    def _object(
        self, head: _Head, chain: tuple, places: tuple, dispatch: bool, members: tuple, call: bool
    ) -> RawUse | None:
        """A member of an object of the class `chain` names, read at each place it was written, `(scope, line)`: where
        two of them read it as two classes (a name the function binds again between), it is of none. A chain that ends
        `_ENTERED` names what that class's `__enter__` returns, read in `link` as its first member."""
        on = _classness(chain)
        chain = _plain(chain)
        while chain and chain[-1] in _ENTERING:
            chain, members = chain[:-1], (chain[-1], *members)
        roots = {self._type(scope, chain, line) for scope, line in places}
        root = roots.pop() if len(roots) == 1 else None
        if root is None:
            return RawUse(*head, "local") if call else None
        if isinstance(root, str):  # a builtin's: Python's own type's object no use, any other builtin's result unknown
            return None if _own(chain, declared=dispatch) else RawUse(*head, "local") if call else None
        held, at = root
        return RawUse(*head, held[0], held[1], members=members, dispatch=dispatch, at=at, on=on)

    def _type(self, scope: _Scope, chain: tuple[str, ...], line: int) -> _TypeRoot | str | None:
        """Where a type's dotted name is bound, as a use's is: the module's top, a class body, or the function's own
        import; "" for a builtin's, None for any other way."""
        where, binder = self._where(scope, chain[0], line)
        if where == "module":
            if len(chain) > 1 and (parts := self._loaded(chain[0])) is not None:
                return ("dynamic", (*parts, *chain[1:])[:PARTS]), len(parts)
            if chain[0] in self.top or chain[0] not in BUILTIN:
                return ("module", chain), 0
            return (("builtin", chain), 0) if self.stars else ""
        if where == "class":
            return (("own", (*binder.owner.split("."), *chain)), 0) if binder.owner else None
        ways = binder.names[chain[0]]
        if len(chain) > 1 and (parts := _module_bound(ways)) is not None:
            return ("dynamic", (*parts, *chain[1:])[:PARTS]), len(parts)
        kinds = {how[0] for how in ways}
        if kinds == {"import"} and len({how[1] for how in ways}) == 1:
            return ("import", chain), ways[0][1]
        if kinds - {"none"} == {"class"}:  # a class the function made (`_local`)
            return ("own", (*_made_here(ways), *chain[1:])[:PARTS]), 0
        if kinds == {"receiver"} and binder.owner and len(chain) > 1:  # `self.make()`: the method's class's member
            return ("own", (*binder.owner.split("."), *chain[1:])[:PARTS]), 0
        return None

    def _loaded(self, name: str) -> tuple[str, ...] | None:
        """The module a name of the module's top is, where its one binding there is an assignment of `import_module` of
        a literal and no function's `global` or star import may bind it again (amb #1176); None for any other."""
        return None if self.stars or name in self.again else self.modules.get(name)

    def _super(self, scope: _Scope, members: tuple, line: int, kind: UseKind, user: str, name: str) -> RawUse | None:
        here = scope.past_comprehensions()
        if here.owner:
            owner = tuple(here.owner.split("."))
            return RawUse(user, line, name, kind, "super", owner, members[:PARTS], on=here.receives)
        return RawUse(user, line, name, kind, "expression") if kind == "call" else None

    def _made(
        self,
        scope: _Scope,
        callee: tuple,
        members: tuple,
        line: int,
        kind: UseKind,
        user: str,
        name: str,
        call: ast.Call,
    ) -> RawUse | None:
        """`Cls(...).m`: a member of the object a class makes, exactly that class's; `import_module("a.b").m`, a member
        of the module the literal names (`_module_of`, as `classes`' one), as a name bound once to it is, where the
        callee is bound by an import, the module's or the function's own, and `link` finds it importlib's by the file's
        imports (`_Uses._member`; the owner's approval of 2026-12-17: CPython 3.14 runs adk-review's
        `importlib.import_module("adk_review.judge.config").build_model()`, which read as an outside class's object's
        member; review round 1 of 0.5.2: a method or a function here of the name is no importlib's)."""
        if (passed := self._passed(scope, call, line)) is not None:
            return RawUse(user, line, name, kind, "passed", members=members[:PARTS], classes=(passed,))
        held = self._object(
            (user, line, name, kind), callee[:PARTS], ((scope, line),), False, members[:PARTS], kind == "call"
        )
        if held is None or held.root not in ("module", "import") or (parts := _module_of(call)) is None:
            return held
        return replace(held, classes=(RawType("", line, "dynamic", parts, len(parts), True),))

    def _patch(
        self,
        scope: _Scope,
        patcher: tuple[str, ...],
        chain: tuple[str, ...],
        string: bool,
        lenient: bool,
        line: int,
        user: str,
    ) -> RawUse | None:
        """A patch's target (`_patch_target`), read where its callee may be a patch's: a dotted string's, by its parts
        (`patch`); an object's member, as any member read is, `getattr(x, "m")`'s. Which callee is a patch is `link`'s
        to say, of the imports or the request that binds it (`_Uses._patches`)."""
        if not self._patching(scope, patcher[0], line, user):
            return None
        name = ".".join(chain)
        if string:
            return RawUse(user, line, name, "read", "patch", chain[:PARTS], patcher=patcher, lenient=lenient)
        found = self._named(scope, chain[:PARTS], line, "read", user, name, False, None)
        return None if found is None else replace(found, patcher=patcher, lenient=lenient)

    def _patching(self, scope: _Scope, head: str, line: int, user: str) -> bool:
        """Whether a patch's callee is bound as one may be: `monkeypatch` or `mocker` as a parameter of the user's own,
        once, as pytest passes a fixture; any other name by imports alone, the module's once, a function's each, as
        `link` asks of the imports which module they name."""
        where, binder = self._where(scope, head, line)
        if head in PATCHING:
            ways = binder.names[head] if where == "local" else []
            return self.bodies.get(binder) == user and len(ways) == 1 and ways[0][0] in ("param", "typed", "union")
        if where == "module":
            return head in self.top and head not in self.again and head not in self.loose
        return where == "local" and all(how[0] == "import" for how in binder.names[head])

    def _where(self, scope: _Scope, name: str, line: int) -> tuple[str, _Scope]:
        """Which scope binds `name` as read at `scope`: a class body only for its own code, from the line it binds the
        name; a function's unless it declares the name `global` (the module's) or `nonlocal` (an enclosing one's)."""
        here: _Scope | None = scope
        first = True
        while here is not None:
            if here.kind == "module":
                break
            if here.kind == "class":
                if first and here.lines.get(name, line) < line:
                    return "class", here
            elif (declared := here.declared.get(name)) == "global":
                break
            elif declared is None and name in here.names:
                return "local", here
            here, first = here.parent, False
        return "module", self.module


def walk(tree: ast.Module) -> tuple[list[RawUse], list[RawType], tuple[str, ...], bool]:
    """The uses of a parsed file, each by the definition whose code it stands in, the classes its definitions' values
    are of (`RawType`), the names the module's top binds only as its code runs, sorted (`FileFacts.loose`): a
    loop's, a `with`'s, a match capture's or a walrus's target, and a name a function or a class body (review round 3
    of 0.5.0) declares `global` and binds, none by a definition, an assignment or an import, nor one only an exception
    or a `del` names (`_Walk.lasting`); and whether its code reads a builtin that may bind others (`_Walk._writes`,
    `FileFacts.dynamic`)."""
    walker = _Walk()
    found = walker.walk(tree)
    return found, walker.types, tuple(sorted(walker.loose & walker.lasting)), walker.writes


#: What `_Walk._classed` gives where no binding's class, nor several, is read: no `RawUse`, and never one a walk makes.
_UNCLASSED = RawUse("", 0, "", "read", "local")
#: Python's own types: a builtin class whose object's members are Python's code. Never `object`, `type` or `super`:
#: an object of `object` may be any class's, one of `type` is a class, and `super()`'s members are its bases'.
_OWN = frozenset(name for name in dir(builtins) if isinstance(getattr(builtins, name), type)) - {
    "object",
    "type",
    "super",
}
#: The builtin functions whose result is of a type of Python's own, as CPython 3.14 documents it: an `io` object, a
#: new list, an int, a str, a bool, a dict (`vars(o)`, an object's `__dict__`) or a code object. Any other builtin
#: function's result (`next(it)`, `getattr(o, "a")`, `max(items)`, `type(o)`) may be an object of a class here.
_OWN_RESULTS = frozenset(
    {"open", "sorted", "dir", "len", "hash", "id", "ord", "chr", "hex", "oct", "bin", "ascii", "input", "callable"}
    | {"isinstance", "issubclass", "hasattr", "all", "any", "globals", "locals", "compile", "vars", "repr", "format"}
)


def _own(chain: tuple[str, ...], *, declared: bool) -> bool:
    """Whether a value a builtin's name gives is of a type of Python's own: declared or made by one of its types, or
    by one of their class methods (`dict.fromkeys`), or a call of a builtin function `_OWN_RESULTS` names. 0.4.1 read
    every builtin's so, and dropped `x = next(it); x.run()`, a call that may run a method here."""
    return chain[0] in _OWN or (not declared and len(chain) == 1 and chain[0] in _OWN_RESULTS)


#: What a call of a builtin gives where it may be a subclass's object, by the type: `str(x)` what `x.__str__` returns,
#: `repr(x)` and `format(x)` a str of `__repr__` or `__format__`, `bytes`, `int`, `float` and `complex` the same of
#: their own (CPython 3.14). Read as a declared type is (`_python`); any other builtin type's constructor gives its
#: type's object exactly, with or without an argument (`dict(x)` is a new dict).
_LOOSE = {"str": "str", "bytes": "bytes", "int": "int", "float": "float", "complex": "complex"} | dict.fromkeys(
    ("repr", "format"), "str"
)


def _python(chain: tuple[str, ...], *, declared: bool) -> tuple[str, bool] | None:
    """The type of Python's own a value a builtin's name gives is of (`_own`), and whether it is exactly that type's
    (codegraph 0.5.0, the owner's approval of 2026-12-15, amb #1257-#1262): a declared one may be a subclass's, as may
    what `_LOOSE` names; a constructor's object, a class method's (`dict.fromkeys`) or a builtin function's documented
    result is exactly its own. None for any other."""
    if not _own(chain, declared=declared):
        return None
    if declared:
        return chain[0], False
    if len(chain) == 1 and chain[0] in _LOOSE:
        return _LOOSE[chain[0]], False
    return chain[0], True


def _literal(value: ast.expr | None) -> str | None:
    """The type of Python's own a literal, a display or a comprehension makes exactly, whatever the module binds the
    type's name to: a list, a dict, a set, a tuple, a str (an f-string's too) or bytes; None for any other value."""
    match value:
        case ast.List() | ast.ListComp():
            return "list"
        case ast.Dict() | ast.DictComp():
            return "dict"
        case ast.Set() | ast.SetComp():
            return "set"
        case ast.Tuple():
            return "tuple"
        case ast.JoinedStr() | ast.Constant(value=str()):
            return "str"
        case ast.Constant(value=bytes()):
            return "bytes"
    return None


def _singly(node: ast.Assign | ast.AnnAssign | ast.AugAssign) -> bool:
    """Whether a module's top binds a name by a bare name's call (`ENGINE = Engine()`) or to a literal (`NAMES = []`),
    a value `_Walk._singleton` reads."""
    value = node.value
    return (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)) or _literal(value) is not None


def _subscripted(node: ast.expr | None) -> tuple[str, ...] | None:
    """A builtin container's subscript a declaration names (`dict[str, int]`), as the builtin's bare name, read as
    `d: dict` is (`_as_builtin`); None for any other."""
    held = _container(node)
    if held is None or not isinstance(held.value, ast.Name) or held.value.id not in _BUILTIN_CONTAINERS:
        return None
    return (held.value.id,)


#: `RawType`'s root, chain, `at` and `exact` for a value of no class read here.
_UNKNOWN_TYPE: _Given = ("unknown", (), 0, False)


def _nothing(*_args: object) -> None:
    return None


def _declared_how(argument: ast.arg, scope: _Scope) -> _How:
    """A parameter's way: by its annotation (`_annotated_how`), or of none."""
    return _annotated_how(argument.annotation, scope, argument.lineno, "param") or ("param",)


def _annotated_how(annotation: ast.expr | None, scope: _Scope, line: int, kind: str) -> _How | None:
    """A parameter's or an annotated variable's way by its annotation: a declared type's; a declared union's
    (`_union`), one declared type's where it names one class (`A | A`), as `_local_class` and `_element` read a way
    unspread (`_spread`); a declared container's of `kind`, kept with its annotation, for a loop over it
    (`_element_of`); None for any other."""
    if annotation is None:  # nothing to read: 3,668 of site-packages' parameters (the 0.5.1 simplify pass)
        return None
    if declared := _declared(annotation):
        return ("typed", declared, scope, line)
    if classes := _union(annotation):
        return ("typed", classes[0], scope, line) if len(classes) == 1 else ("union", classes, scope, line, kind)
    if _container(annotation) is not None:
        return (kind, "contains", annotation, scope, line)
    return None


def _narrowed(how: _How, value: ast.expr | None) -> _How:
    """An annotated variable's way, a declared union's narrowed to the class its value constructs, as a type checker
    narrows on assignment: `x: A | B = A()` holds an `A` (review round 3 of 0.5.1: read as the union, `callers(B.go)`
    listed it), read as `x: A = A()` is, a declared type (review round 4 of 0.5.1); any other value keeps the union."""
    if how[0] != "union" or not isinstance(value, ast.Call) or (callee := _chain(value.func)) not in how[1]:
        return how
    return ("typed", callee, how[2], how[3])


def _assigned_how(node: ast.Assign | ast.AnnAssign | ast.AugAssign, scope: _Scope) -> _How:
    """A function's assignment to a name: a declared type, a constructor's object, or any other value."""
    if isinstance(node, ast.AnnAssign) and (how := _annotated_how(node.annotation, scope, node.lineno, "other")):
        return _narrowed(how, node.value)
    if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant) and node.value.value is None:
        return _NONE
    if isinstance(node, ast.Assign) and (made := _literal(node.value)) is not None:
        return ("literal", (made,), scope, node.lineno)
    if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and (callee := _chain(node.value.func)):
        if (parts := _module_of(node.value)) is not None:
            return ("module", callee, scope, node.lineno, parts)
        if callee[-1] in _PASSING:
            return ("passed", callee, scope, node.lineno, node.value)
        return ("made", callee, scope, node.lineno)
    return ("other",)


def _unpassed(ways: list[_How], keep: Callable[[_How], bool] | None = None) -> list[_How]:
    """`ways`, each binding to a call that may return its argument read as a constructor's object (`made`), as it was
    before such a call was read, but one `keep` keeps: with `_closing`, every one but `closing(x)`'s, for a `with` or a
    loop over a name bound so (`_Walk._element`: `link` reads the standard library's others as of no class known,
    `_UNTYPED`); with `_Walk._as_made`'s, each whose callee may be no such function, for a local's class."""
    if not _passes(ways):  # as most are
        return ways
    return [("made", *how[1:4]) if how[0] == "passed" and not (keep and keep(how)) else how for how in ways]


def _closing(how: _How) -> bool:
    """Whether a binding to a call that may return its argument is `contextlib.closing`'s by its last name as written,
    whose `__enter__` returns it, kept so for a `with` over the name (`_Walk._element`); `link` reads which callee it
    is by the file's imports (`_Uses._from_passing`)."""
    return how[1][-1] == _CLOSED


def _passes(ways: list[_How]) -> bool:
    """Whether any of `ways` is a call that may return its argument (`passed`): asked of every load of a local
    (`_Walk._local`), most holding none, so a plain loop, which makes no generator as `any` of one does (the simplify
    pass over 0.5.2)."""
    for how in ways:
        if how[0] == "passed":
            break
    else:
        return False
    return True


#: The decorators, by their dotted name as written, that leave what a function returns as it is: its undeclared
#: return is read through them (`_Walk._undeclared`); any other may wrap it in what returns another.
_KEEPING = frozenset(
    {
        ("staticmethod",),
        ("classmethod",),
        ("functools", "cache"),
        ("functools", "lru_cache"),
        ("cache",),
        ("lru_cache",),
    }
)


def _keeps(decorator: ast.expr, fixture: bool, stored: Collection[str]) -> bool:
    """Whether a decorator leaves what the function returns as it is (`_KEEPING`), or, on a fixture, makes it one
    (`_fixture`'s reading): pytest passes what the function returns."""
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    if (chain := _chain(target)) in _KEEPING:
        return True
    return fixture and chain is not None and (chain[-1] == "fixture" or (len(chain) == 1 and chain[0] in stored))


def typing_only(node: ast.If) -> bool:
    """Whether an `if` is `if TYPE_CHECKING:`, by its test's last name as written: a body that never runs."""
    return _dotted(node.test).rpartition(".")[2] == "TYPE_CHECKING"


def is_stub(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> bool:
    """Whether a definition is an `@overload` stub, by its decorator's name as written: extract.py keeps the definition
    after it, whose return its stubs declare (`_Walk._every_return`)."""
    return any(_last(one) == "overload" for one in node.decorator_list)


def _gives_none(node: ast.FunctionDef | ast.AsyncFunctionDef, yields: int) -> bool:
    """Whether a definition gives no object its name's use could read a member on: declared to return None, or with no
    annotation and only None returned, or nothing. A generator's and a coroutine's call gives an object of its own."""
    if node.returns is not None:
        return is_none(node.returns, quoted=True)
    if yields or isinstance(node, ast.AsyncFunctionDef):
        return False
    return all(is_none(one, quoted=False) for one in _returned_by(node))


def _returned_by(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[ast.expr]:
    """What each `return` of a function's own code gives, in order, a bare one left out (None)."""
    return [one.value for one in _own_statements(node) if isinstance(one, ast.Return) and one.value is not None]


def _yielded_by(node: ast.FunctionDef | ast.AsyncFunctionDef, yields: int) -> list[ast.expr] | None:
    """What each `yield` of a generator fixture gives, a bare one left out (None), where each of the `yields` its own
    code holds is a statement (`yield store`), as pytest passes the first one's value; None where any is a `yield
    from` or stands in an expression (`x = yield y`), not read."""
    held = [
        one.value for one in _own_statements(node) if isinstance(one, ast.Expr) and isinstance(one.value, ast.Yield)
    ]
    return [one.value for one in held if one.value is not None] if len(held) == yields else None


def _own_statements(function: ast.FunctionDef | ast.AsyncFunctionDef) -> Iterator[ast.stmt]:
    """Each statement of a function's own code, in order, a nested function's or class's never (its statement given,
    its body not entered), with an explicit stack, never by recursion: one walk for what its `return`s give
    (`_returned_by`), its statement `yield`s (`_yielded_by`) and the names it declares `global` (`declared_global`)."""
    stack: list[ast.stmt] = list(reversed(function.body))
    while stack:
        one = stack.pop()
        yield one
        if not isinstance(one, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            stack += reversed(_blocks(one))


def _plain_call(chain: tuple[str, ...]) -> tuple[str, ...]:
    """A callee's dotted name without what marks a `with`'s target, `__enter__()` (`_entered`)."""
    return chain[:-1] if chain[-1:] and chain[-1] in _ENTERING else chain


def _typed(ways: list[_How]) -> tuple[tuple[str, ...], tuple[tuple[_Scope, int], ...], bool] | None:
    """The class a local's object is of, where every binding that may reach the use gives one and the same (amb #1226):
    a declared type, so a subclass's object may be it (it dispatches), or a constructor's object, exactly that class's
    where none is declared; with each place the class is written, `(scope, line)`, for `_object` to read it at each.
    None where any binding gives another class or none: a declared parameter bound again by a loop types no use the
    loop's binding reaches (adk-review, amb #1223: a type checker's reading, the one declared type whatever else binds
    the name, made `for bill in others: bill.charge()` a caller of `Billing.charge`)."""
    if len(ways) > 1 and _NONE in ways:  # None is no class, as a declared Optional's other half is not
        ways = [how for how in ways if how != _NONE]
    if len(ways) == 1:  # as most are
        how = ways[0]
        return (how[1], ((how[2], how[3]),), how[0] == "typed") if how[0] in _CLASSED else None
    if any(how[0] not in _CLASSED for how in ways) or len({_plain(how[1]) for how in ways}) != 1:
        return None
    places = tuple(dict.fromkeys((how[2], how[3]) for how in ways))
    return _agreeing([how[1] for how in ways]), places, any(how[0] == "typed" for how in ways)


#: What follows a fixture's qualified name in a `RawType`'s owner for the value pytest passes a test that requests it:
#: what it returns, or what it yields (`_Walk._returned`).
FIXTURE_VALUE = ".<fixture>"
#: The standard library's class whose declaration says only "a module", by its dotted name's parts, read here by its
#: last name as written and in `link` by the file's imports (`link._DECLARED_UNTYPED`), a type alias of it too
#: (`Mod = ModuleType`, `type TS = ModuleType`, review round 1 of 0.5.5): a value declared so is of no class known
#: there, and a function at the module's top declared `-> ModuleType` gives what its returns give, read as an
#: undeclared return is (`_Walk._module_returned`, `link._Uses._module_returned`), as does a test's or a fixture's own
#: parameter declared so, which takes the fixture's value pytest passes (`_Walk._declared_request`,
#: `link._Uses._requested`). Here an alias is not known, so each function declared by a name keeps what its returns
#: give, and each request declared by a name its declaration, for `link` to read. The read-only audit of 2026-12-23,
#: P2: adk-review's module fixtures, each declared so and each request of them too, read every call `external`, where
#: the same fixture with no annotation reached the module.
MODULE_TYPE = ("types", "ModuleType")
#: What follows a function's or a fixture value's owner in a `RawType`'s owner for what its returns give where it is
#: declared by a name, read where that is `ModuleType` or an alias of it (`MODULE_TYPE`). No qualified name holds it.
MODULE_RETURN = ".<module>"
#: The generators' types whose first argument is what a generator yields: what pytest passes from a yield fixture.
_YIELDING = frozenset({"Iterator", "Iterable", "Generator", "AsyncIterator", "AsyncIterable", "AsyncGenerator"})
#: The containers a loop over which gives its element (`_element_of`), and the mappings, whose keys it gives, or values.
_SEQUENCES = frozenset(
    {"list", "List", "Sequence", "MutableSequence", "Iterable", "Iterator", "Collection", "set", "Set", "frozenset"}
    | {"FrozenSet", "AbstractSet", "MutableSet", "deque", "Deque"}
)
_MAPPINGS = frozenset({"dict", "Dict", "Mapping", "MutableMapping", "defaultdict", "DefaultDict", "OrderedDict"})


#: What follows a class's name in a chain for what its object's `__enter__` returns, or its `__aenter__` (an `async
#: with`'s): no name can be either. `link` reads the method of that name past the parentheses.
_ENTERED = "__enter__()"
_AENTERED = "__aenter__()"
_ENTERING = frozenset({_ENTERED, _AENTERED})
#: What a `with` and an `async with` run on an item's object, with the arguments CPython passes (`Use.arguments`): the
#: exception's type, value and traceback, three Nones where none is raised.
_MANAGING = (("__enter__", ()), ("__exit__", ("", "", "")))
_AMANAGING = (("__aenter__", ()), ("__aexit__", ("", "", "")))
#: Their names alone, for codegraph_rag.
MANAGED = frozenset(name for name, _arguments in (*_MANAGING, *_AMANAGING))
#: What a method names the parameter that receives its object, or its class (`_Walk._own_type`).
_RECEIVED = frozenset({"self", "cls"})
#: What ends a type's chain whose value is the class itself, never its object (`type[C]`), and one whose bindings
#: disagree on that (`_agreeing`), read by `link` for `Use.on`; no name is either.
CLASS_OF, EITHER_OF = "<class>", "<class?>"
#: What ends a type's chain that names a variable whose value is the object (`return PROVIDER`, `_Walk._valued`):
#: `link` reads the variable's own value's class, never the name as a class; no name can be it.
VALUE_OF = "<value>"
_CLASSNESS = frozenset({CLASS_OF, EITHER_OF})
#: What a declared type's chain may hold past its dotted name: what its value is, or a `with`'s `__enter__` (a
#: declared request's is read by its dotted name alone, `_Walk._declared_request`).
_MARKS = _CLASSNESS | _ENTERING
#: The decorators, by their last name as written, that leave a method's first parameter what it is: its object, or for
#: `classmethod` its class (`_Scope.receives`). Any other may make it either (a class property, a hybrid method).
_RECEIVING = frozenset(
    {"property", "cached_property", "setter", "getter", "deleter", "abstractmethod", "abstractproperty", "override"}
    | {"cache", "lru_cache", "overload", "final", "classmethod", "abstractclassmethod", "contextmanager"}
    | {"asynccontextmanager", "deprecated", "fixture"}
)
#: How deep a loop's target is read through loops over loops' targets (`_Walk._element`).
_ITEMS = 8
#: The most bindings that may reach a use of a name and say two things read for its class (`_Walk._resolved`,
#: `_Flow.reaching`): a thousand lines of `with lock as lock` in a loop reach each other, and took the square of the
#: lines, a level of `_ITEMS` at a time, 2.7 s (measured for 0.5.7).
_REACHING = 64
_OTHER: _How = ("other",)
#: A name deleted, by a `del` or, an exception's, as its handler ends: bound no more once the statement has run, so
#: never to another value (`_Walk.valued`), nor to one an import may find (`_Walk.lasting`).
_DELETED: _How = ("other", "deleted")
#: How a function binds a name to None: no class, so a call on it raises (`_typed` reads past it).
_NONE: _How = ("none",)
#: `_Walk.given`'s name of the object for a function's return, for a module's singleton, and for a module's type alias
#: (`_Walk._aliased`): no name can be any of them.
_RETURNS = "()"
_SINGLETON = "=()"
_ALIASED = "=type"
#: What follows a type alias's name in a `RawType`'s owner for the classes the alias names (`_Walk._aliased`), which
#: `link` reads where the alias annotates or is called: no qualified name holds it.
ALIASED = ".<alias>"
#: How a binding gives a class: declared, a constructor's object, and `import_module`'s value bound otherwise than
#: once, read as a constructor's, whose result `link` reads as of no class known (`_UNTYPED`).
_CLASSED = frozenset({"typed", "made", "module"})


# Which of a function's bindings of a name may reach a load of it

#: The ways of binding a name that say what its value is: where a name is bound so and another way too, which of them
#: reach a load is read (`_Flow`); any set of the other ways gives no class, so none is read for them.
_RESOLVING = frozenset({"import", "receiver", "typed", "union", "made", "module", "passed", "def", "class", "item"})
#: The ways whose binding's value, read alone, is a use: an import's module or name, and a class the function made.
_NAMING = frozenset({"import", "class"})


def _place(line: int, column: int) -> int:
    """Where a node stands, as one number that orders as `(line, column)` does: no tuple a place, each one the
    collector would count."""
    return line << 32 | column


def _may_differ(ways: list[_How]) -> bool:
    """Whether some of `ways` may say what the others do not: two ways, one of which may say what a value is
    (`_RESOLVING`), and not all saying the same (one class's constructor twice: a third of the standard library's
    functions read so read nothing new, measured)."""
    if len(ways) < 2 or not any(how[0] in _RESOLVING for how in ways):
        return False
    return len({(how[0], how[1], how[4]) if how[0] in ("module", "passed") else how[:2] for how in ways}) > 1


def _shared(scope: _Scope) -> None:
    """Each name `scope`'s function declares `nonlocal` and binds, bound in the function that holds it by `_OTHER`
    too: the inner function may bind it whenever it is called, so no binding of the outer types it (amb #1226)."""
    for name, how in scope.declared.items():
        if how != "nonlocal" or name not in scope.names:
            continue
        here = scope.parent
        while here is not None and here.kind != "module":
            if here.kind == "function" and name in here.names and name not in here.declared:
                here.names[name].append(_OTHER)  # by the inner function, whenever it is called
                break
            here = here.parent


#: A state of the reading: each name read and the bindings that may reach the point, one bit a binding; None where no
#: run reaches the point (after a `return`, a `raise`, a `break`, a `continue`).
_State = dict[str, int] | None
#: What a statement's reading does next: a step of `_Flow`, the node it reads, and what the statement keeps meanwhile.
_Step = tuple[Callable[..., None], ast.AST, list]
#: What a statement's reading keeps where it keeps nothing: one list, never changed.
_NOTHING: list = []
#: A binding a node makes that may or may not run, so that it adds itself to what reaches and replaces nothing: a
#: walrus (in a condition or a comprehension, it may not run) and a pattern's capture (a case that fails may have bound
#: it, CPython 3.14).
_MAYBE = (ast.NamedExpr, ast.MatchAs, ast.MatchStar, ast.MatchMapping)


class _Flow:
    """Which of a function's bindings of a name may reach each load of it, read over the function's blocks in the
    order Python runs them (codegraph 0.5.0, item 1, amb #1214/#1215/#1223-#1226): a binding replaces the ones before
    it, and where two paths meet, the bindings of each may reach. A loop's body is reached by its own bindings too,
    from the turn before, and so is what follows it (Python keeps the last turn's, or the earlier value where the loop
    ran no turn); an exception may leave a `try`'s body, or a `with`'s whose context manager swallows it, after any of
    its lines, so its handlers and what follows read every binding in it; a `finally` is reached from all of them.
    For these the bindings a statement holds anywhere (`_region`) are taken, never followed turn by turn: a loop read
    again until nothing changes costs twice its body a level of nesting, and 100 levels parse. Read only for the names a
    function binds two ways that may say two things (`_may_differ`), and only where a load of one asks for more than its
    own value: 2,016 of the standard library's 71,180 functions (measured).

    Python's bindings are found again here, by statements (`_collect`), and read so only where they are exactly those
    the walk found (`sure`): a name bound in a way not read here, as an inner function's `nonlocal` binding (`_shared`),
    keeps every way the walk found. The loads are those the walk kept for the function (`_Walk._load`), each placed by
    where it stands in the statement read: no expression is walked again (walked again, the reading took 17% of the
    walk on the standard library, measured). A load in a nested function's or a lambda's body, or a class's, runs when
    it is called, after any binding: the walk keeps none of them here, and each takes every way (`_reaching`)."""

    def __init__(self, function: ast.FunctionDef | ast.AsyncFunctionDef, body: _Scope, loads: list[ast.Name]) -> None:
        self.body = body
        self.hows: dict[str, list[_How]] = {}
        self.found: dict[str, list[tuple[int, int, ast.AST, _How]]] = {}
        self.tracked = {name for name, ways in body.names.items() if _may_differ(ways)}
        #: Each binding node's name and bit, the bits in the order the bindings stand, so that those a statement holds
        #: are a run of bits (`_region`).
        self.bits: dict[int, tuple[str, int]] = {}
        self.at: dict[str, list[int]] = {}
        #: Where each load of a name read here stands (`_place`), and each binding that may or may not run, in order,
        #: and what stands there (`what`): a load's node, or the name and bit a binding may add.
        self.points: list[int] = []
        self.what: list[ast.Name | tuple[str, int]] = []
        self.reach: dict[int, int] = {}
        #: The last answer of `reaching` for each name, one alone, as a list a load would hold the square of the lines.
        self.held: dict[str, tuple[int, list[_How]]] = {}
        self.state: _State = {}
        self.todo: list[_Step] = []
        self.loops: list[list] = []
        self.extras: list[_State] = []
        self.sure: set[str] = set()
        if not self.tracked:
            return
        self._collect(function)
        self.sure = {name for name in self.tracked if Counter(self.hows[name]) == Counter(body.names[name])}
        if self.sure:
            self._stand(loads)
            self._run(function)

    def reaching(self, name: str, node: ast.AST) -> list[_How] | None:
        """The ways of the bindings that may reach the load at `node`; None where it is no load read here."""
        mask = self.reach.get(id(node)) if name in self.sure else None
        if mask is None:
            return None
        last, held = self.held.get(name, (0, []))
        if mask == last:  # each load in a loop is reached by the same ones
            return held
        hows, found = self.hows[name], []
        self.held[name] = (mask, found)
        if mask.bit_count() > _REACHING:  # of no class, whatever each says (`_Walk._resolved`)
            found.append(_OTHER)
            return found
        while mask:  # each binding that reaches, never each there is: a name bound again at each of 4,000 lines
            low = mask & -mask
            found.append(hows[low.bit_length() - 1])
            mask ^= low
        return found

    # The bindings, found by statements, and the loads, by where they stand

    def _collect(self, function: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        arguments = function.args
        held = [*arguments.posonlyargs, *arguments.args]
        receiver = held[0] if self.body.owner and held else None
        outer = self.body.parent or self.body  # a function's body always has the scope its signature is read in
        for one, how in _parameter_hows(arguments, receiver, outer):
            self._found(one.arg, one, how)
        stack: list[ast.AST] = list(reversed(function.body))
        while stack:
            node = stack.pop()
            for name, binder, how in _bound_by(node, self.body):
                self._found(name, binder, how)
            stack.extend(reversed(_inner(node)))
        for name in self.tracked:
            for how in self.body.names[name]:
                if how[0] == "walrus":
                    self._found(name, how[1], how)
        for name in self.tracked:
            ordered = self.found[name] = sorted(self.found.get(name, ()), key=lambda one: one[:2])
            self.hows[name] = [how for _line, _column, _node, how in ordered]
            self.at[name] = [_place(line, column) for line, column, _node, _how in ordered]
            self.bits.update((id(node), (name, bit)) for bit, (_line, _column, node, _how) in enumerate(ordered))

    def _found(self, name: str, node: ast.AST, how: _How) -> None:
        if name in self.tracked:
            place = (getattr(node, "lineno", 0), getattr(node, "col_offset", 0), node, how)
            self.found.setdefault(name, []).append(place)

    def _stand(self, loads: list[ast.Name]) -> None:
        """Each load of a name read here, and each binding that may or may not run (`_MAYBE`), by where it stands."""
        held: list[tuple[int, int, ast.Name | tuple[str, int]]] = [
            (one.lineno, one.col_offset, one) for one in loads if one.id in self.sure
        ]
        for name in self.sure:
            held += [
                (line, column, (name, bit))
                for bit, (line, column, node, _how) in enumerate(self.found[name])
                if isinstance(node, _MAYBE)
            ]
        held.sort(key=lambda one: one[:2])
        self.points = [_place(line, column) for line, column, _what in held]
        self.what = [what for _line, _column, what in held]

    def _region(self, first: ast.stmt, last: ast.stmt) -> dict[str, int]:
        """Every binding that stands from `first`'s start to `last`'s end, by name, as a state's bits."""
        start = _place(first.lineno, first.col_offset)
        end = _place(last.end_lineno or 0, last.end_col_offset or 0)
        found: dict[str, int] = {}
        for name, places in self.at.items():
            low, high = bisect_left(places, start), bisect_left(places, end)
            if high > low:
                found[name] = (1 << high) - (1 << low)
        return found

    # The reading, statement by statement, with an explicit stack of steps

    def _run(self, function: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        state = self.state = {}
        arguments = function.args
        for one in [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg]:
            if one is not None and (held := self.bits.get(id(one))) is not None:
                state[held[0]] = 1 << held[1]
        self._then(function.body)
        todo = self.todo
        while todo:
            step, node, kept = todo.pop()
            step(self, node, kept)

    def _then(self, statements: list[ast.stmt], *after: _Step) -> None:
        """`statements`, then `after`, as the next steps."""
        self.todo += reversed(after)
        self.todo += [(_Flow._statement, one, _NOTHING) for one in reversed(statements)]

    def _statement(self, node: ast.AST, _kept: list) -> None:
        _STATEMENTS.get(type(node), _Flow._simple)(self, node)

    def _simple(self, node: ast.stmt) -> None:
        """A statement that binds nothing: its loads; past a `return`, a `raise` or a `continue`, no run goes on."""
        self._evaluate([node])
        if isinstance(node, ast.Return | ast.Raise | ast.Continue):
            self.state = None

    def _break(self, _node: ast.AST) -> None:
        if self.loops:
            self.loops[-1][1] = True
        self.state = None

    def _assign(self, node: ast.Assign | ast.AnnAssign | ast.AugAssign) -> None:
        """Its value first, then each target, left to right; a declaration with no value binds nothing (`x: T`), as
        Python runs it."""
        self._evaluate([node.value])
        if isinstance(node, ast.Assign):
            self._targets(node.targets)
        elif not isinstance(node.target, ast.Name):
            self._evaluate([node.target])
        elif node.value is not None:
            self._bind(node.target)

    def _delete(self, node: ast.Delete) -> None:
        self._targets(node.targets)

    def _import(self, node: ast.Import | ast.ImportFrom) -> None:
        for one in node.names:
            self._bind(one)

    def _define(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef | ast.TypeAlias) -> None:
        """A nested definition: its decorators, defaults and bases run here, its body when it is called."""
        if isinstance(node, ast.ClassDef):
            self._evaluate([*node.decorator_list, *node.bases, *(one.value for one in node.keywords)])
        elif not isinstance(node, ast.TypeAlias):
            self._evaluate([*node.decorator_list, *node.args.defaults, *node.args.kw_defaults])
        self._bind(node)

    def _if(self, node: ast.If) -> None:
        self._evaluate([node.test])
        kept = [_copy(self.state)]
        self._then(node.body, (_Flow._else, node, kept))

    def _else(self, node: ast.If, kept: list) -> None:
        kept.append(self.state)
        self.state = kept[0]
        self._then(node.orelse, (_Flow._joined, node, kept))

    def _joined(self, _node: ast.AST, kept: list) -> None:
        self.state = _join(self.state, kept[1])

    def _loop(self, node: ast.For | ast.AsyncFor | ast.While) -> None:
        """A loop's head, reached from before it and from each turn, so by every binding the loop holds."""
        if not isinstance(node, ast.While):
            self._evaluate([node.iter])
        head = _with_bits(self.state, self._region(node, node))
        kept = [head, False]
        self.loops.append(kept)
        self.state = _copy(head)
        if isinstance(node, ast.While):
            self._evaluate([node.test])
        else:
            self._targets([node.target])
        self._then(node.body, (_Flow._loop_else, node, kept))

    def _loop_else(self, node: ast.For | ast.AsyncFor | ast.While, kept: list) -> None:
        """Past the last turn, from the head; a `break` leaves from a point the head's bindings cover."""
        self.loops.pop()
        self.state = _copy(kept[0])
        self._then(node.orelse, (_Flow._loop_end, node, kept))

    def _loop_end(self, _node: ast.AST, kept: list) -> None:
        if kept[1]:
            self.state = _join(self.state, kept[0])

    def _with(self, node: ast.With | ast.AsyncWith) -> None:
        """Its items in turn, each binding before the next runs; what follows is reached from the body's end and, where
        a context manager swallows an exception, from any point from before its items on (one may swallow a later
        item's failed `__enter__`)."""
        entry = _copy(self.state)
        for one in node.items:
            self._evaluate([one.context_expr])
            if one.optional_vars is not None:
                self._targets([one.optional_vars])
        self._then(node.body, (_Flow._joined, node, [None, _with_bits(entry, self._region(node, node))]))

    def _try(self, node: ast.Try | ast.TryStar) -> None:
        kept: list = [_copy(self.state), None, None, None]  # entry, the body's end, the ends that go on, handlers'
        steps: list[_Step] = [(_Flow._body_end, node, kept)]
        for one in node.handlers:
            steps += [(_Flow._handler, one, kept)]
            steps += [(_Flow._statement, held, _NOTHING) for held in one.body]
            steps += [(_Flow._handled, one, kept)]
        steps += [(_Flow._try_else, node, kept)]
        self._then(node.body, *steps)

    def _body_end(self, node: ast.Try | ast.TryStar, kept: list) -> None:
        kept[1] = self.state
        kept[3] = _with_bits(kept[0], self._region(node.body[0], node.body[-1]))

    def _handler(self, node: ast.ExceptHandler, kept: list) -> None:
        self.state = _copy(kept[3])
        self._evaluate([node.type])
        self._bind(node)

    def _handled(self, _node: ast.AST, kept: list) -> None:
        kept[2] = _join(kept[2], self.state)

    def _try_else(self, node: ast.Try | ast.TryStar, kept: list) -> None:
        self.state = kept[1]
        self._then(node.orelse, (_Flow._finally, node, kept))

    def _finally(self, node: ast.Try | ast.TryStar, kept: list) -> None:
        """Reached from the ends that go on, and, for its loads, from any line of the statement (a `return`, an
        exception, a `break`), which none of those ends holds."""
        self.state = _join(self.state, kept[2])
        if node.finalbody:
            self.extras.append(_with_bits(kept[0], self._region(node, node)))
            self._then(node.finalbody, (_Flow._finished, node, kept))

    def _finished(self, _node: ast.AST, _kept: list) -> None:
        self.extras.pop()

    def _match(self, node: ast.Match) -> None:
        self._evaluate([node.subject])
        kept: list = [_copy(self.state), None, {}]  # the subject's, the cases' ends, the captures so far
        steps: list[_Step] = []
        for one in node.cases:
            steps += [(_Flow._case, one, kept)]
            steps += [(_Flow._statement, held, _NOTHING) for held in one.body]
            steps += [(_Flow._handled_case, one, kept)]
        self._then([], *steps, (_Flow._matched, node, kept))

    def _case(self, node: ast.match_case, kept: list) -> None:
        """A case is tried after each before it failed, whose captures may stand."""
        self.state = _with_bits(kept[0], kept[2])
        kept[2] = _with_bits(kept[2], self._evaluate([node.pattern])) or {}
        self._evaluate([node.guard])

    def _handled_case(self, _node: ast.AST, kept: list) -> None:
        kept[1] = _join(kept[1], self.state)

    def _matched(self, _node: ast.AST, kept: list) -> None:
        self.state = _join(kept[1], _with_bits(kept[0], kept[2]))

    # Targets and expressions

    def _targets(self, targets: list[ast.expr]) -> None:
        """Each name a target binds, left to right, and the objects an attribute's or a subscript's target reads."""
        for one in _leaves(targets):
            if isinstance(one, ast.Name):
                self._bind(one)
            else:
                self._evaluate([one])

    def _bind(self, node: ast.AST) -> None:
        """A binding that replaces each before it."""
        if (held := self.bits.get(id(node))) is not None and self.state is not None:
            self.state[held[0]] = 1 << held[1]

    def _evaluate(self, nodes: list) -> dict[str, int]:
        """Each load of a name read here that stands in `nodes`, expressions run now, with the bindings that reach it;
        a walrus or a capture among them may bind before any load of it (a comprehension's element runs after its
        condition), so it is taken as reaching each, and the point after. What may bind so is given back, by name."""
        found: list[ast.Name] = []
        maybe: dict[str, int] = {}
        points, what = self.points, self.what
        for node in nodes:
            if node is None or not points:
                continue
            low = bisect_left(points, _place(node.lineno, node.col_offset))
            high = bisect_left(points, _place(node.end_lineno or 0, node.end_col_offset or 0), low)
            for index in range(low, high):
                if isinstance(held := what[index], tuple):
                    maybe[held[0]] = maybe.get(held[0], 0) | 1 << held[1]
                else:
                    found.append(held)
        if maybe:
            self.state = _with_bits(self.state, maybe)
        if found:
            state = self.state or {}
            extra = (_with_bits({}, *self.extras) or {}) if self.extras else {}
            for one in found:
                self.reach[id(one)] = state.get(one.id, 0) | extra.get(one.id, 0)
        return maybe


_STATEMENTS: dict[type, Callable[[_Flow, Any], None]] = {
    ast.Assign: _Flow._assign,
    ast.AnnAssign: _Flow._assign,
    ast.AugAssign: _Flow._assign,
    ast.Delete: _Flow._delete,
    ast.Import: _Flow._import,
    ast.ImportFrom: _Flow._import,
    ast.FunctionDef: _Flow._define,
    ast.AsyncFunctionDef: _Flow._define,
    ast.ClassDef: _Flow._define,
    ast.TypeAlias: _Flow._define,
    ast.If: _Flow._if,
    ast.For: _Flow._loop,
    ast.AsyncFor: _Flow._loop,
    ast.While: _Flow._loop,
    ast.With: _Flow._with,
    ast.AsyncWith: _Flow._with,
    ast.Try: _Flow._try,
    ast.TryStar: _Flow._try,
    ast.Match: _Flow._match,
    ast.Break: _Flow._break,
}


def _bound_by(node: ast.AST, scope: _Scope) -> list[tuple[str, ast.AST, _How]]:
    """The names a statement binds itself, not those of the statements it holds, each with its node and its way, as
    `_Walk` binds them: an assignment's names its value's way, a name unpacked or a loop's, a `with`'s or a capture's
    `other`, and so one deleted, an exception's name among them (`_DELETED`); an import's; a definition's."""
    match node:
        case ast.Assign() | ast.AnnAssign() | ast.AugAssign():
            return _assigned_names(node, scope)
        case ast.For() | ast.AsyncFor() | ast.With() | ast.AsyncWith():
            return [(one.id, one, how) for one, how in _target_hows(node, scope)]
        case ast.Delete():
            return [(one.id, one, _DELETED) for target in node.targets for one in _names(target)]
        case ast.Import() | ast.ImportFrom():
            return [*_imports(node)]
        case ast.FunctionDef() | ast.AsyncFunctionDef():
            return [(node.name, node, ("def",))]
        case ast.ClassDef():
            parts = _made_as(scope, node.name) if scope.kind == "function" else None
            return [(node.name, node, ("def",) if parts is None else ("class", parts))]
        case ast.TypeAlias():
            return [(node.name.id, node, ("def",))]
        case ast.ExceptHandler(name=str() as name):
            return [(name, node, _DELETED)]
        case ast.match_case():
            return [(name, one, ("other",)) for one in ast.walk(node.pattern) if (name := _captured(one))]
    return []


def _assigned_names(node: ast.Assign | ast.AnnAssign | ast.AugAssign, scope: _Scope) -> list[tuple[str, ast.AST, _How]]:
    """The names an assignment binds, each with its node and its way, as `_Walk._assign_local` binds them: a name
    target its value's way, a tuple's or a list's part given its own element (`_paired`) that element's, and any other
    name unpacked `other`."""
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    found: list[tuple[str, ast.AST, _How]] = []
    for one, alone in _pairs(node, targets):
        if isinstance(one, ast.Name):
            found.append((one.id, one, _assigned_how(alone, scope)))
        else:
            found += [(held.id, held, _OTHER) for held in _names(one)]
    return found


def _pairs(
    node: ast.Assign | ast.AnnAssign | ast.AugAssign, targets: list[ast.expr]
) -> Iterator[tuple[ast.expr, ast.Assign | ast.AnnAssign | ast.AugAssign]]:
    """Each target of an assignment with the assignment it stands for: itself, or each part of a tuple or list given its
    own element with an assignment of its own (`_paired`). The walk (`_Walk._assign_local`) and the flow
    (`_assigned_names`) loop over it alike, each reading a pair its own way, so both find the same bindings."""
    for target in targets:
        yield from _paired(node, target) or ((target, node),)


def _parameter_hows(arguments: ast.arguments, receiver: ast.arg | None, outer: _Scope) -> list[tuple[ast.arg, _How]]:
    """Each parameter of a function, in order, and the way it binds its name: a method's receiver its object or class
    (`self`), a named one its declared type's, read in `outer`, the scope its signature is read in (`_declared_how`),
    and `*args` and `**kwargs` a parameter of no class. The walk's (`_Walk._function`) and the flow's (`_Flow`)."""
    named = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
    found = [(one, ("receiver",) if one is receiver else _declared_how(one, outer)) for one in named]
    return found + [(one, ("param",)) for one in (arguments.vararg, arguments.kwarg) if one is not None]


def _bound_name(node: ast.Import | ast.ImportFrom, alias: ast.alias) -> str:
    """The name an import binds, as `_Walk._import` reads it."""
    return alias.asname or (alias.name.partition(".")[0] if isinstance(node, ast.Import) else alias.name)


def _captured(pattern: ast.AST) -> str:
    """The name a pattern captures, as `_Walk._capture` reads it; empty for none."""
    if isinstance(pattern, ast.MatchMapping):
        return pattern.rest or ""
    return getattr(pattern, "name", None) or "" if isinstance(pattern, ast.MatchAs | ast.MatchStar) else ""


def _inner(node: ast.AST) -> list[ast.AST]:
    """The statements a statement holds, a `try`'s handlers and a `match`'s cases as themselves, for the bindings
    they make; a definition's body is its own."""
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return []
    held: list[ast.AST] = []
    for name in _BLOCK_FIELDS:
        held += getattr(node, name, None) or ()
    return held


def _copy(state: _State) -> _State:
    return None if state is None else dict(state)


def _join(one: _State, other: _State) -> _State:
    """Where two paths meet: the bindings of each may reach; a path no run takes adds none."""
    if one is None or other is None:
        return _copy(other if one is None else one)
    return _with_bits(one, other)


def _with_bits(state: _State, *more: _State | dict[str, int]) -> _State:
    """`state` with the bits of `more` added, as a new state; None where no run reaches `state`."""
    if state is None:
        return None
    found = dict(state)
    for held in more:
        for name, bits in (held or {}).items():
            found[name] = found.get(name, 0) | bits
    return found


def _module_bound(ways: list[_How]) -> tuple[str, ...] | None:
    """The module a function's local is, where its one binding is an assignment of `import_module` of a literal; None
    where it is bound otherwise, or twice, as which binding runs last is not followed."""
    return ways[0][4] if len(ways) == 1 and ways[0][0] == "module" else None


def _module_of(value: ast.expr | None) -> tuple[str, ...] | None:
    """The module `import_module("a.b")` returns, by its dotted name's parts, the callee read by its last name as the
    string use reads it (`_IMPORTERS`): a literal absolute name alone. None for a name that is no literal, for a
    relative one (its package is not read), and for `__import__`, which returns the top package `a` (CPython 3.14)."""
    if not (isinstance(value, ast.Call) and value.args and _last(value.func) == "import_module"):
        return None
    named = _dotted_text(value.args[0])
    return tuple(named.split("."))[:PARTS] if named else None


def _declared(node: ast.expr | None) -> tuple[str, ...] | None:
    """The one class a declared type names: `T`, `m.T`, `"T"`, `T | None`, `Optional[T]`, `Union[T, None]`,
    `Annotated[T, ...]` (`_annotated`) or `type[T]`, the last ending `CLASS_OF`, as its value is the class itself, never
    its object (codegraph 0.5.0, amb #1271: `Use.on`); None for any other. Unwrapped with a loop, never by recursion."""
    itself = False
    for _ in range(PARTS):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            node = _expression(node.value)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            node = _without_none([node.left, node.right], quoted=False)
        elif isinstance(node, ast.Subscript) and _last(node.value) in ("Optional", "type", "Type"):
            itself = itself or _last(node.value) != "Optional"
            node = node.slice
        elif isinstance(node, ast.Subscript) and _last(node.value) == "Union":
            node = _without_none(node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice], quoted=True)
        elif (inner := _annotated(node)) is not None:
            node = inner
        else:
            chain = _chain(node) if node is not None else None
            return (*chain, CLASS_OF) if chain and itself else chain
    return None


def _annotated(node: ast.expr | None) -> ast.expr | None:
    """The type `Annotated[T, ...]` declares, `T`, as PEP 593 and `typing.get_type_hints` read it (the owner's approval
    of 2026-12-17); None for any other node, `Annotated[T]` among them, which raises TypeError."""
    if not (isinstance(node, ast.Subscript) and _last(node.value) == "Annotated"):
        return None
    held = node.slice
    return held.elts[0] if isinstance(held, ast.Tuple) and len(held.elts) > 1 else None


def _unannotated(node: ast.expr) -> ast.expr:
    """`node` past every `Annotated[...]` around it (`_annotated`), unwound with a loop."""
    for _ in range(PARTS):
        if (inner := _annotated(node)) is None:
            break
        node = inner
    return node


#: Where a union's member stands (`_union`): the annotation itself, or a quoted one's text; beside a bar; in
#: `Optional[...]` or `Union[...]`, whose members typing reads as forward references.
_TOP, _BAR, _SUBSCRIPT = 0, 1, 2


def _union(node: ast.expr | None) -> tuple[tuple[str, ...], ...]:
    """The classes a declared union names, where `_declared` reads none: `A | B`, `Union[A, B]`, `Optional[Union[A,
    B]]`, `A | A`, a quoted one or a quoted member, each once, in written order, None left out as `_declared` leaves it
    (adk-review, amb #1294: CPython runs `A.m` or `B.m` as the object is, where `_declared` read the parameter as of no
    class). Empty where a member is no class's name (`list[A]`, `Callable[...]`, a literal), `type[A]`, whose value
    is the class itself, or typing's `Self` or `Any`, which name no class read here (review round 1 of 0.5.1: read as
    classes outside, they dropped beside a class here, which then read as certain); where a quoted "None" stands
    beside a bar or `Optional` holds two (`_members`); or where the union holds more than `PARTS` nodes. Unwound with
    a stack, never by recursion; each member held with where it stands, `_TOP`, `_BAR` or `_SUBSCRIPT`."""
    found: list[tuple[str, ...]] = []
    held: list[tuple[ast.expr | None, int]] = [(node, _TOP)]
    for _ in range(PARTS + 1):  # each node a turn, and one to find none left
        if not held:
            return tuple(dict.fromkeys(found))
        one, stands = held.pop()
        if one is None:
            return ()
        if (members := _members(one, stands)) is not None:
            held += members
        elif (chain := _chain(one)) is not None and chain[-1] not in _UNCLASSED_NAMES:
            found.append(chain)
        else:
            return ()
    return ()


#: typing's names a union may hold that name no class `_union` reads: the method's own class, and any.
_UNCLASSED_NAMES = frozenset({"Self", "Any"})


def _members(one: ast.expr, stands: int) -> list[tuple[ast.expr | None, int]] | None:
    """What a union's member unwinds to for `_union`, each with where it stands: nothing for None (`is_none`), a
    quoted one's expression, a bar's two sides, `Annotated[T, ...]`'s type, `Optional[...]`'s one member or
    `Union[...]`'s; None where it is no union, a class's name or no class's. A quoted "None" beside a bar is no None,
    `is_none`'s one rule for every declared type (`_declared` reads `A | "None"` as of no class), and `Optional` holds
    one member (`_declared` reads two as none): each unwinds to a member that names no class, which `_union` refuses. A
    quoted class beside a bar is read, as `_declared` reads `"A" | None` (review round 3 of 0.5.1: the rule is
    `_declared`'s, not a TypeError's)."""
    if is_none(one, quoted=stands == _SUBSCRIPT):
        return []
    if isinstance(one, ast.Constant) and isinstance(one.value, str):
        text = _expression(one.value)
        return [(None if stands == _BAR and text is not None and is_none(text, quoted=False) else text, _TOP)]
    if isinstance(one, ast.BinOp) and isinstance(one.op, ast.BitOr):
        return [(one.right, _BAR), (one.left, _BAR)]
    if (inner := _annotated(one)) is not None:  # its type, a type expression of its own, as the annotation itself is
        return [(inner, _TOP)]
    if isinstance(one, ast.Subscript) and _last(one.value) in ("Optional", "Union"):
        members = one.slice.elts if isinstance(one.slice, ast.Tuple) else [one.slice]
        if _last(one.value) == "Optional" and len(members) != 1:
            return [(None, _TOP)]
        return [(member, _SUBSCRIPT) for member in reversed(members)]
    return None


def _union_parameter(ways: list[_How]) -> bool:
    """Whether a load's one binding is a parameter's declared union (`_annotated_how`'s `kind`)."""
    return len(ways) == 1 and ways[0][0] == "union" and ways[0][4] == "param"


def _spread(ways: list[_How]) -> list[_How]:
    """`ways`, each declared union's (`_union`) as one declared type's way a member, as two bindings on two branches
    give two classes: the rules for those read it, candidates, a member a class lacks, None, Python's own types and
    classes outside alike (adk-review, amb #1294). A plain loop looks for one, as it runs at each load of a local: a
    generator's scan cost a site-packages build about 9 ms more (the 0.5.1 simplify pass, measured)."""
    for how in ways:
        if how[0] == "union":
            break
    else:  # as most are
        return ways
    spread: list[_How] = []
    for how in ways:
        spread += [("typed", chain, how[2], how[3]) for chain in how[1]] if how[0] == "union" else [how]
    return spread


def _receiving(node: ast.expr) -> bool:
    """Whether a method's decorator leaves its first parameter what it is, by its name as written (`_RECEIVING`), or
    a pytest mark (`pytest.mark.parametrize(...)`), which keeps the function and marks it: a test method's `self`."""
    held = _chain(node.func if isinstance(node, ast.Call) else node) or ()
    return bool(held) and (held[-1] in _RECEIVING or held[-2:-1] == ("mark",))


def _plain(chain: tuple[str, ...]) -> tuple[str, ...]:
    """A type's dotted name without the marks of what its value is (`_declared`, `_agreeing`)."""
    return tuple(one for one in chain if one not in _CLASSNESS) if _CLASSNESS.intersection(chain) else chain


def _classness(chain: tuple[str, ...]) -> str:
    """What a value of a type's chain is, as `RawUse.on` writes it: `class` for the class itself (`type[C]`), empty
    where the bindings disagree (`EITHER_OF`), `object` for any other."""
    return "class" if CLASS_OF in chain else "" if EITHER_OF in chain else "object"


def _agreeing(chains: list[tuple[str, ...]]) -> tuple[str, ...]:
    """One type's chains, the same but for what their value is: the chain they agree on, marked `EITHER_OF` where one
    is the class itself and another its object."""
    if len(set(chains)) == 1:
        return chains[0]
    return (*_plain(chains[0]), EITHER_OF)


def _yielded(node: ast.expr | None) -> tuple[str, ...] | None:
    """The one class a generator's declared type says it yields: `Iterator[T]`, `Generator[T, ...]` and their async
    kin, past `Annotated` (`_annotated`); None for any other."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        node = _expression(node.value)
    node = _annotated(node) or node
    if not isinstance(node, ast.Subscript) or _last(node.value) not in _YIELDING:
        return None
    held = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
    return _declared(held[0]) if held else None


def _target_hows(node: ast.For | ast.AsyncFor | ast.With | ast.AsyncWith, scope: _Scope) -> list[tuple[ast.Name, _How]]:
    """Each name a loop's or a `with`'s target binds, with its way: in a function, a target that is a name, or a pair
    of names over `.items()`, is bound to an element of its iterable, or to what its context manager's `__enter__`
    returns, a way read where a load asks (`_Walk._element`); any other `other`. `_Flow` finds them so too."""
    if isinstance(node, ast.With | ast.AsyncWith):
        found: list[tuple[ast.Name, _How]] = []
        for item in node.items:
            if item.optional_vars is not None:
                named = isinstance(item.optional_vars, ast.Name) and scope.kind == "function"
                marker = _AENTERED if isinstance(node, ast.AsyncWith) else _ENTERED
                how = _entered(item.context_expr, scope, marker) if named else _OTHER
                found += [(one, how) for one in _names(item.optional_vars)]
        return found
    names = [node.target] if isinstance(node.target, ast.Name) else _names(node.target)
    source, part = _iterable(node.iter) if scope.kind == "function" else (None, "")
    if source is None:
        return [(one, _OTHER) for one in names]
    if part != "items":
        return [(node.target, ("item", source, part, scope))] if isinstance(node.target, ast.Name) else _others(names)
    pair = isinstance(node.target, ast.Tuple) and len(node.target.elts) == 2 and len(names) == 2
    return (
        [(names[0], ("item", source, "keys", scope)), (names[1], ("item", source, "values", scope))]
        if pair
        else (_others(names))
    )


def _others(names: list[ast.Name]) -> list[tuple[ast.Name, _How]]:
    return [(one, _OTHER) for one in names]


def _iterable(node: ast.expr) -> tuple[ast.Name | None, str]:
    """What a loop iterates, where a name holds it: the name itself (`iter`), or its `.keys()`, `.values()` or
    `.items()`."""
    if isinstance(node, ast.Name):
        return node, "iter"
    called = isinstance(node, ast.Call) and not node.args and not node.keywords
    func = node.func if isinstance(node, ast.Call) else None
    if called and isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        return (func.value, func.attr) if func.attr in ("keys", "values", "items") else (None, "")
    return None, ""


def _entered(node: ast.expr, scope: _Scope, marker: str) -> _How:
    """The way a `with`'s target is bound by its context manager: a constructor's object's `__enter__`'s return, or
    an `async with`'s `__aenter__`'s (`marker` after the class's name), or a name's object's, read where a load asks;
    any other `other`."""
    if isinstance(node, ast.Call) and (callee := _chain(node.func)) is not None:
        if callee[-1] in _PASSING:  # `with closing(x) as y`: `y` is `x` (`_Walk._passed_use`)
            return ("passed", (*callee, marker), scope, node.lineno, node)
        return ("made", (*callee, marker), scope, node.lineno)
    return ("item", node, marker, scope) if isinstance(node, ast.Name) else _OTHER


def _container(node: ast.expr | None) -> ast.Subscript | None:
    """A declared container, `list[T]` or `dict[K, V]` and their kin, past a string, `| None`, `Optional` and
    `Annotated`."""
    for _ in range(PARTS):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            node = _expression(node.value)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            node = _without_none([node.left, node.right], quoted=False)
        elif isinstance(node, ast.Subscript) and _last(node.value) == "Optional":
            node = node.slice
        elif (inner := _annotated(node)) is not None:
            node = inner
        else:
            break
    if isinstance(node, ast.Subscript) and _last(node.value) in _SEQUENCES | _MAPPINGS | {"tuple", "Tuple"}:
        return node
    return None


#: The builtin containers whose subscript is read as the builtin itself (`_as_builtin`).
_BUILTIN_CONTAINERS = frozenset({"dict", "list", "set", "frozenset", "tuple"})


def _as_builtin(how: _How) -> _How:
    """A binding of a builtin container's subscript, `dict[str, int]`, read for its object's members as one of the
    builtin, `dict`, as a plain annotation of it is (`_declared`): Python's own, no use, or a module's own `dict`'s
    member where it binds the name (an outside audit of item 1, the lead's probe on 6567b51: the subscript's members
    were kept unresolved). Its container stays the binding's way, for a loop over it (`_element_of`)."""
    if len(how) != 5 or how[1] != "contains" or (node := _container(how[2])) is None:
        return how
    if not isinstance(node.value, ast.Name) or node.value.id not in _BUILTIN_CONTAINERS:
        return how
    return ("typed", (node.value.id,), how[3], how[4])


def _element_of(how: _How, part: str) -> tuple | None:
    """The class, the scope and the line of an element a binding's declared container holds (`_container`): a
    sequence's or a set's, a `tuple[T, ...]`'s, a mapping's key (`iter`, `keys`) or value (`values`)."""
    if len(how) < 5 or how[1] != "contains" or (node := _container(how[2])) is None:
        return None
    held = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
    kind = _last(node.value)
    if kind in _MAPPINGS and len(held) == 2:
        chosen = held[1] if part == "values" else held[0] if part in ("iter", "keys") else None
    elif kind in ("tuple", "Tuple"):
        ellipsis = len(held) == 2 and isinstance(held[1], ast.Constant) and held[1].value is Ellipsis
        chosen = held[0] if ellipsis and part == "iter" else None
    else:
        chosen = held[0] if len(held) == 1 and part == "iter" else None
    chain = _declared(chosen) if chosen is not None else None
    return (chain, how[3], how[4]) if chain else None


def _made_as(scope: _Scope, name: str) -> tuple[str, ...] | None:
    """The qualified name's parts CPython names a class `name` made at `scope` by (extract.py names it alike); None
    where it is none of the module's definitions: one whose name the function declares `global`, which CPython binds at
    the module's top and names by its name alone (`C`, `C.m`), and all inside it (`prefix` None)."""
    if scope.prefix is None:
        return None
    if scope.kind == "function" and scope.node is not None:
        if scope.globals is None:
            scope.globals = declared_global(scope.node)
        if name in scope.globals:
            return None
    return (*scope.prefix, name)


def declared_global(function: ast.FunctionDef | ast.AsyncFunctionDef) -> frozenset[str]:
    """The names a function's own statements declare `global`, never a nested definition's: a class it makes under one
    of them is bound at the module's top, as CPython 3.14 names it (`__qualname__` `C`, never `f.<locals>.C`).
    extract.py reads it too, so the two name the same classes."""
    return frozenset(name for one in _own_statements(function) if isinstance(one, ast.Global) for name in one.names)


def _made_here(ways: list[_How]) -> tuple[str, ...]:
    """The qualified name's parts of the class a function made, which every binding of `ways` but None's names: one
    name's are always one class's, as CPython names two class statements of a name in a function alike."""
    return next(how[1] for how in ways if how[0] == "class")


def _arguments(node: ast.Call) -> tuple[str, ...]:
    """A call's arguments as written, in order (`model.Use.arguments`): `""` positional, a keyword's name, `*` for `*x`,
    `**` for `**x`. Python takes a keyword before `*x` (`f(a=1, *rest)`), so the two lists are put in their written
    order where both are given."""
    if not node.keywords:
        return tuple("*" if type(one) is ast.Starred else "" for one in node.args)
    keywords = [(one.lineno, one.col_offset, "**" if one.arg is None else one.arg) for one in node.keywords]
    if not node.args:
        return tuple(one[2] for one in keywords)
    held = [(one.lineno, one.col_offset, "*" if type(one) is ast.Starred else "") for one in node.args]
    return tuple(one[2] for one in sorted([*held, *keywords]))


def _says(shape: _Shape, line: int) -> bool:
    """Whether a use's shape says more than a name on its line does."""
    return bool(shape[0] or shape[1] != line or shape[2])


def _shaped(one: RawUse, shape: _Shape) -> RawUse:
    """A use with its arguments, on a call alone, its last line and its `lenient`: made by its constructor, as
    `replace` took a tenth of the standard library's walk, a quarter of a million uses (measured for 0.5.0)."""
    arguments = shape[0] if one.kind == "call" else ()
    return RawUse(
        one.user,
        one.line,
        one.name,
        one.kind,
        one.root,
        one.chain,
        one.members,
        one.dispatch,
        one.at,
        one.patcher,
        one.lenient or shape[2] == "lenient",
        one.classes,
        arguments,
        shape[1],
        one.on,
        shape[2] == "implied",
    )


def _imported(head: _Head, chain: tuple[str, ...], ways: list[_How]) -> RawUse:
    """A name a function's own import binds: read as that import's binding where one statement binds it alone."""
    lines = {how[1] for how in ways}
    return RawUse(*head, "import", chain, at=lines.pop()) if len(lines) == 1 else RawUse(*head, "local")


def _imports(node: ast.Import | ast.ImportFrom) -> list[tuple[str, ast.alias, _How]]:
    """The names an import binds but a star's, each with its alias and its way: the line of the last alias that binds
    the name, as one statement binds it once (`import p.a, \\`, `p.b` on the next line, binds `p` at both)."""
    held = [(_bound_name(node, one), one) for one in node.names if one.name != "*"]
    lines = {name: one.lineno for name, one in held}
    return [(name, one, ("import", lines[name])) for name, one in held]


def _requests(binder: _Scope, user: str, ways: list[_How], stored: Collection[str]) -> bool:
    """Whether a parameter may be a pytest fixture's request, its value the fixture's (`link._Uses._requested`): one
    binding, a parameter of the user's own function, a test's (`test*`) or a fixture's. A lambda's or an inner
    function's parameter is never one."""
    node = binder.node
    if node is None or len(ways) != 1 or node.name != user.rpartition(".")[2]:
        return False
    return node.name.startswith("test") or _fixture(node, stored)


def _fixture(node: ast.FunctionDef | ast.AsyncFunctionDef, stored: Collection[str]) -> bool:
    """Whether a decorator may make the function a pytest fixture, by its name, as `_marks` reads one: `@pytest.fixture`
    or `@fixture(...)`, or a name the module's top binds to a `fixture(...)` call given no function (`stored`:
    `module_fixture = pytest.fixture(scope="module")`, then `@module_fixture`; review round 1 of 0.5.0, the simplify
    pass: by the last name alone, such a fixture's parameters were no requests). `link` tells which are
    (`_Fixtures`)."""
    return any(
        _last(one.func if isinstance(one, ast.Call) else one) == "fixture"
        or (isinstance(one, ast.Name) and one.id in stored)
        for one in node.decorator_list
    )


def _fixture_call(value: ast.expr | None) -> bool:
    """Whether a value is a `fixture(...)` call given no function, which makes a fixture of the function it decorates
    where a name the module binds it to is applied (`_bind`, `_Walk.stored`); `fixture(f)` makes one of no decorator."""
    return isinstance(value, ast.Call) and _last(value.func) == "fixture" and not value.args


def _without_none(held: list[ast.expr], *, quoted: bool) -> ast.expr | None:
    """The one type of a union with None (`is_none`), or None where it holds another."""
    rest = [one for one in held if not is_none(one, quoted=quoted)]
    return rest[0] if len(rest) == 1 else None


def is_none(node: ast.expr, *, quoted: bool) -> bool:
    """Whether a union's member is None: the constant, and, `quoted` in `Optional[...]` or `Union[...]`, whose members
    typing evaluates as forward references, the string "None" (CPython 3.14: `typing.get_type_hints` gives `int | None`
    for `Union[int, "None"]`); never beside a bar, `X | "None"`, which raises TypeError where it is evaluated (pydantic
    2.14 refuses the class). One rule for a declared type here and sign.py's `_optional` (review round 1 of 0.5.0: the
    two read a quoted None apart)."""
    return isinstance(node, ast.Constant) and (node.value is None or (quoted and node.value == "None"))


@overload
def quiet_parse(text: str, mode: Literal["exec"] = "exec") -> ast.Module: ...
@overload
def quiet_parse(text: str, mode: Literal["eval"]) -> ast.Expression: ...
def quiet_parse(text: str, mode: Literal["exec", "eval"] = "exec") -> ast.Module | ast.Expression:
    """Every parse of codegraph's, a file's text (`extract._parse`) and a string annotation's (`_expression`) alike, so
    that the filter and the name it is keyed to never drift apart (the simplify pass of 0.5.5: each wrote both): the
    parser's warnings silenced for these parses alone (`_PARSED_AS`), the filter put first at each parse. One
    installed once is not among a caller's own where warnings are kept per context, as `-X context_aware_warnings`, a
    free-threaded 3.14's default, keeps them (the code review of v0.2: a file with an invalid escape read as
    unparsed), nor first where the caller's own filters came since; and `facts_of` reads a tree its caller parsed, so
    a string annotation's parse cannot rest on a parse of codegraph's before it (the read-only audit of 2026-12-23,
    P2: adk-review's call printed the parser's warnings, and lost the annotation's use where warnings are errors). The
    filter costs 0.4 µs a parse, measured, and takes the warnings module's lock. The parser's errors are the caller's
    to read."""
    warnings.filterwarnings("ignore", category=SyntaxWarning, module=_QUIET)
    if mode == "eval":  # each mode's own call, so a type checker reads each one's tree
        return ast.parse(text, filename=_PARSED_AS, mode="eval")
    return ast.parse(text, filename=_PARSED_AS)


def _expression(text: str) -> ast.expr | None:
    """A string annotation's expression, or None where it holds none; parsed as the file is (`quiet_parse`)."""
    try:
        return quiet_parse(text.strip(), "eval").body
    except SyntaxError, ValueError, RecursionError, MemoryError:
        return None


def _unwound(node: ast.expr) -> tuple[tuple[str, ...], ast.expr]:
    """A member chain's members, in order, and what they are read from, unwound with a loop."""
    members: list[str] = []
    while isinstance(node, ast.Attribute):
        members.append(node.attr)
        node = node.value
    return tuple(reversed(members)), node


def _chain(node: ast.expr | None) -> tuple[str, ...] | None:
    """A name or a member chain from a name, as its parts; None for anything else."""
    if node is None:
        return None
    members, root = _unwound(node)
    return (root.id, *members) if isinstance(root, ast.Name) else None


def _dotted(node: ast.expr | None) -> str:
    """A name or a member chain from a name as dotted text (`a.b.C`); empty for anything else."""
    return ".".join(_chain(node) or ())


def _last(node: ast.expr) -> str:
    """A name's, or a member chain's last part; empty for anything else."""
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def _written(node: ast.expr) -> str:
    """A callee that is no dotted name as written, from its last `PARTS` parts: members, `()` after a call, `[]` after
    a subscript, from a name or `EXPRESSION` (`job.items[].run`, `make()`). Only the last parts, so a chain of calls is
    not unwound again at each of them."""
    parts: list[str] = []
    for _ in range(PARTS):
        if isinstance(node, ast.Attribute):
            parts.append(f".{node.attr}")
            node = node.value
        elif isinstance(node, ast.Call):
            parts.append("()")
            node = node.func
        elif isinstance(node, ast.Subscript):
            parts.append("[]")
            node = node.value
        elif isinstance(node, ast.Name):
            return node.id + "".join(reversed(parts))
        else:
            break
    return EXPRESSION + "".join(reversed(parts))


def _getattr(node: ast.expr) -> tuple[tuple[str, ...], list[ast.expr], Literal["", "lenient"]] | None:
    """`getattr(x, "m")` or `hasattr`, `x` a dotted name and `"m"` a name: the member as a chain, the arguments left to
    read (a default), and `lenient` where the call runs though the member is missing: `hasattr`, or `getattr` given a
    default (never a star's, which may be empty). The graph holds no source text, so a string that is no name is never
    one. A limit, named: what a `getattr` given a default gives, called on the spot, `getattr(x, "m", default)()`, is
    the call `x.m()`, a lead where nothing here defines `m`, and broken in `diff` once `m` is gone, though Python calls
    the default: whether a subclass, a proxy or another repository answers `m` is not told apart (review rounds 1 and 2
    of 0.5.6; measured on 2026-12-25: one such call in eleven code bases)."""
    if not (isinstance(node, ast.Call) and _last(node.func) in _READERS and len(node.args) >= 2):
        return None
    held, name = _chain(node.args[0]), _identifier(node.args[1])
    if held is None or not name:
        return None
    rest = node.args[2:]
    lenient = _last(node.func) == "hasattr" or (bool(rest) and type(rest[0]) is not ast.Starred)
    return (*held, name), [*rest, *(one.value for one in node.keywords)], "lenient" if lenient else ""


def _patch_target(node: ast.Call) -> tuple[tuple[str, ...], tuple[str, ...], bool, bool] | None:
    """A call that may be a patch, by its callee's parts as written: the callee, its target's dotted parts, whether
    a string gives them whole, and whether it is told to let a missing last part be (`_lets_be`). A string:
    `patch("a.b.c")` and `mocker.patch("a.b.c")`, as `unittest.mock` takes it (`pkgutil.resolve_name`), and
    `monkeypatch.setattr("a.b.c", value)` or `monkeypatch.delattr("a.b.c")`, as pytest 9.2 takes it with no name given;
    or an object and its member's name (`_patched_member`). A string must be a dotted name of two parts or more, as both
    refuse a single name (`TypeError`), and no text of another enters the graph. None for any other call, as for one
    whose target is no literal (amb #1180, #1187). Its last name is asked first: this is asked of every call."""
    if _last(node.func) not in _PATCH_LAST or (callee := _chain(node.func)) is None:
        return None
    if (member := _patched_member(node, callee)) is not None:
        return callee, member, False, _lets_be(node, callee)
    args = node.args
    if callee[-1] == "patch" and (callee[0] not in PATCHING or callee == ("mocker", "patch")):
        given = bool(args)
    else:  # pytest takes a string where no name or value follows it
        named = any(one.arg in ("name", "value") for one in node.keywords)
        given = _BY_FIXTURE.get(callee) == len(args) and not named
    parts = tuple(_dotted_text(args[0]).split(".")) if given else ()
    return (callee, parts, True, _lets_be(node, callee)) if len(parts) >= 2 else None


def _lets_be(node: ast.Call, callee: tuple[str, ...]) -> bool:
    """Whether a patch is told to make its target where its last part is missing (mock's `create`) or to let it be
    (pytest's `monkeypatch`, `raising`): so given anything but the default's literal, `create=False` or `raising=True`,
    a value not known among them, or `**` keywords, which may hold one. Each such patch runs where the target's last
    part is missing (review round 1 of 0.4.1, pytest 9.2 and CPython 3.14), so a renamed target breaks nothing."""
    word, default = ("raising", True) if callee[0] == "monkeypatch" else ("create", False)
    return any(
        one.arg is None
        or (one.arg == word and not (isinstance(one.value, ast.Constant) and one.value.value is default))
        for one in node.keywords
    )


def _patched_member(node: ast.Call, callee: tuple[str, ...]) -> tuple[str, ...] | None:
    """An object's member a patch names, as the object's dotted name and the member's: `patch.object(Cls, "m")` and
    `mocker.patch.object`'s, and pytest's `monkeypatch.setattr(obj, "m", value)` and `monkeypatch.delattr(obj, "m")`,
    which pytest 9.2 reads as the member of the object where it is given one (adk-review's only patch form, 393 times,
    amb #1180). None where the first argument is no dotted name, a string among them, or the second no name."""
    fixture = callee[0] in PATCHING
    by_object = callee[-2:] == ("patch", "object") and (not fixture or callee == ("mocker", "patch", "object"))
    if not (by_object or callee in _BY_FIXTURE) or len(node.args) < 2:
        return None
    held, member = _chain(node.args[0]), _identifier(node.args[1])
    return (*held, member) if held is not None and member else None


#: The last names of the callees `_patch_target` reads.
_PATCH_LAST = frozenset({"patch", "object", "setattr", "delattr"})


def _identifier(node: ast.expr) -> str:
    """A string literal that is a name, as `getattr(x, "m")` and `patch.object(x, "m")` take one; empty for any other.
    The graph holds no source text, so a string that is no name is never one."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.isidentifier():
        return node.value
    return ""


def _dotted_text(node: ast.expr) -> str:
    """A string that is an absolute module's dotted name, `"a.b"`; empty for any other, a relative one among them."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        parts = node.value.split(".")
        return node.value if all(one.isidentifier() for one in parts) else ""
    return ""


# Walks of statements and of assignments' targets, each by an explicit stack: extract.py and syspath.py read them
# from here, the lowest of the three modules, so each is written once (the simplify pass of 0.4.0).


#: The fields of a compound statement that hold its statements, or its handlers or cases, which hold their own.
_BLOCK_FIELDS = ("body", "handlers", "orelse", "finalbody", "cases")


def _blocks(node: ast.stmt) -> list[ast.stmt]:
    """The statements a compound statement holds, in order: a branch's, a loop's, a `with`'s, a `try`'s and its
    handlers', a `match`'s cases'."""
    return [one for branch in _branches(node) for one in branch]


def _branches(node: ast.stmt) -> list[list[ast.stmt]]:
    """A compound statement's lists of statements, each the tree's own, in order: its body, each handler's, its
    `else`, its `finally`, each case's; an empty one left out."""
    found: list[list[ast.stmt]] = []
    for name in _BLOCK_FIELDS:
        if held := getattr(node, name, None):
            found += [one.body for one in held] if name in ("handlers", "cases") else [held]
    return found


def _leaves(targets: list[ast.expr]) -> list[ast.expr]:
    """What `targets` set, in order, unpacked through tuples, lists and starred names by an explicit stack."""
    found: list[ast.expr] = []
    stack = list(reversed(targets))
    while stack:
        one = stack.pop()
        if isinstance(one, ast.Tuple | ast.List):
            stack.extend(reversed(one.elts))
        elif isinstance(one, ast.Starred):
            stack.append(one.value)
        else:
            found.append(one)
    return found


def _names(target: ast.expr) -> list[ast.Name]:
    """The names an assignment's target binds, nested or starred among them: `(a, (b, *c)) = ...` binds each (the
    audit of v0.2.5: only `a` was read, and a star import's `b` could answer for the module's own)."""
    return [one for one in _leaves([target]) if isinstance(one, ast.Name)]


def _paired(node: ast.stmt, target: ast.expr) -> list[tuple[ast.expr, ast.Assign]] | None:
    """`a, b = A(), B()`: each part a tuple or list target sets, with the assignment of its own it stands for, `a =
    A()` and `b = B()`, where the value is a tuple or list display of as many parts and no star stands on either side,
    nested ones alike, as CPython 3.14 binds each part to its element (the owner's approval of 2026-12-17: 0.5.1 read
    each as bound otherwise); None for any other target or value, any other unpacking, read as before. The walk
    (`_Walk._assign`, `_assign_local`) and the flow (`_bound_by`) read it alike, so both find the same bindings.
    Unwound with a stack, never by recursion."""
    if not isinstance(node, ast.Assign) or (parts := _parts(target, node.value)) is None:
        return None
    found: list[tuple[ast.expr, ast.Assign]] = []
    stack = parts[::-1]
    while stack:
        one, value = stack.pop()
        if (inner := _parts(one, value)) is not None:
            stack += inner[::-1]
        else:
            found.append((one, ast.copy_location(ast.Assign(targets=[one], value=value), node)))
    return found


def _parts(target: ast.expr, value: ast.expr) -> list[tuple[ast.expr, ast.expr]] | None:
    """Each part of a tuple or list target with its element of a tuple or list display of as many parts, no star on
    either side (`_paired`); None for any other target or value."""
    if not (isinstance(target, ast.Tuple | ast.List) and isinstance(value, ast.Tuple | ast.List)):
        return None
    if len(target.elts) != len(value.elts) or any(type(one) is ast.Starred for one in (*target.elts, *value.elts)):
        return None
    return list(zip(target.elts, value.elts, strict=True))


def _unpacked(node: ast.stmt, targets: list[ast.expr]) -> list[tuple[ast.Name, ast.Assign]]:
    """Each name a tuple or list target binds to its own element (`_paired`), with the assignment it stands for."""
    return [(one, alone) for target in targets for one, alone in _paired(node, target) or () if type(one) is ast.Name]


def _named(node: ast.stmt, targets: list[ast.expr]) -> list[tuple[ast.Name, ast.stmt]]:
    """Each name an assignment's targets bind to a value of its own, with the statement that gives it: a name target
    the assignment itself, a tuple's or a list's part its own element's (`_unpacked`)."""
    return [(one, node) for one in targets if isinstance(one, ast.Name)] + _unpacked(node, targets)


def _aliasing(node: ast.Assign | ast.AnnAssign | ast.AugAssign) -> bool:
    """Whether a statement at a module's top may bind a type alias (`_Walk._aliased`): one name given a dotted name, a
    subscript or a bar (`Alias = Repo`, `Dep = Annotated[Service, Depends(get)]`), never a string, which binds a str
    (`Alias = "Repo"`), nor a call, whose result is an object; or one declared `TypeAlias` (PEP 613) given a value."""
    if isinstance(node, ast.AnnAssign):
        return node.value is not None and isinstance(node.target, ast.Name) and _last(node.annotation) == "TypeAlias"
    if not isinstance(node, ast.Assign) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
        return False
    return isinstance(node.value, ast.Name | ast.Attribute | ast.Subscript | ast.BinOp)


# pytest's fixtures: what a test or a fixture requests, read by statements alone, as pytest reads a module's top and its
# classes' bodies. Which of these are pytest's, and which functions are tests, `link` decides (`_Fixtures`): a
# decorator by the import that binds its name, a test by the caller's rule of test files.

#: How `RawFixture` writes a `name=` string that is no identifier: pytest knows the fixture by that string, which no
#: parameter and no `usefixtures` name read here can be, and its text stays out of the graph (review rounds 1 and 2 of
#: 0.4.0: read as no `name=`, the fixture took the requests of its function's name).
NO_IDENTIFIER = "<string>"
#: The `mark` of a request a test or a fixture makes by calling `request.getfixturevalue("name")`, the callee as
#: written, which no mark read here is (amb #1247, yes in #1249): `link` keeps it only where pytest passes the
#: definition its own `request` (`_Fixtures.passed`), and resolves it as a parameter of that name.
GETFIXTUREVALUE = "request.getfixturevalue"
#: What `RawValue.name` holds where a mark may pass a test any name as a value, its names not read (`_marks`).
UNREAD = "*"
#: pytest's own fixture whose `getfixturevalue` requests a fixture by its name.
_REQUEST = "request"


@dataclass(frozen=True, slots=True)
class RawFixture:
    """A function a decorator whose name ends in `fixture` marks, by its qualified name: `decorator` that decorator's
    dotted name as written (the callee's, for a call bound to a name the function's decorator applies: `_bind`), `name`
    its `name=` (empty where none or no literal, `NO_IDENTIFIER` where it is no identifier), `autouse` its
    `autouse=True`."""

    qualname: str
    decorator: str
    name: str = ""
    autouse: bool = False


@dataclass(frozen=True, slots=True)
class RawRequest:
    """A fixture a definition requests by `name`: a parameter of a function named `test*` or of a fixture (`mark`
    empty), as pytest reads its parameters (`_argnames`), a string of a `usefixtures` mark on a function, a class
    or a module's `pytestmark` (`mark` the mark's dotted name as written), or a name such a function's code gives
    `request.getfixturevalue` (`mark` `GETFIXTUREVALUE`, `_fixture_values`); never a name a `parametrize` gives as a
    value (`_direct`)."""

    user: str
    line: int
    name: str
    mark: str = ""


@dataclass(frozen=True, slots=True)
class RawValue:
    """A name a class's own `parametrize` mark, a decorator or its `pytestmark`, gives its functions as a value
    (`_direct`), by the class's qualified name. pytest gives a class's marks to each class below it, through the MRO,
    so a function of a class that inherits it requests no fixture by that name either, which `link` reads, as a class
    below may be in another file (review round 3 of 0.4.0: such a parameter read as a request)."""

    qualname: str
    name: str


def pytest_facts(
    tree: ast.Module,
) -> tuple[list[RawFixture], list[RawRequest], list[RawValue], list[RawValue]]:
    """The fixtures a file defines, the requests its tests and fixtures make, the values its classes' `parametrize`
    marks give, and the names each mark of a test, a class or the module (`""`) may pass as values (`UNREAD` where
    its names are not read), by an explicit stack over the statements of its top and its classes' bodies, through
    `if`, `try`, `with` and loops: a function in a function is none of pytest's. The names a module's or a class's
    `pytestmark` parametrizes are values for every function in it, before the mark or after, as pytest reads the mark
    once the module has run (review round 2 of 0.4.0)."""
    fixtures: list[RawFixture] = []
    requests: list[RawRequest] = []
    values: list[RawValue] = []
    passed: list[RawValue] = []
    named: dict[str, ast.Call] = {}  # a mark or a `fixture` call bound to a name at the top: `SHAPES = ...`, `@SHAPES`
    marked: dict[str, frozenset[str]] = {}  # the names a `pytestmark` parametrizes, by its module ("") or class
    stack: list[tuple[ast.stmt, str, frozenset[str]]] = [(one, "", frozenset()) for one in reversed(tree.body)]
    while stack:
        node, owner, params = stack.pop()
        if isinstance(node, ast.ClassDef):
            qualname = f"{owner}.{node.name}" if owner else node.name
            _fixture, given, may = _marks(node.decorator_list, requests, qualname, named, node.name.startswith("Test"))
            values += [RawValue(qualname, one) for one in sorted(given)]
            passed += [RawValue(qualname, one) for one in sorted(may)]
            stack += [(one, qualname, params | given) for one in reversed(node.body)]
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            _function_facts(node, owner, params, fixtures, requests, named, passed)
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            given, may = _pytestmark(node, owner, requests, named)
            passed += [RawValue(owner, one) for one in sorted(may)]
            if given:
                marked[owner] = marked.get(owner, frozenset()) | given
                values += [RawValue(owner, one) for one in sorted(given) if owner]
            if not owner:
                _bind(node, named)
        else:
            stack += [(one, owner, params) for one in reversed(_blocks(node))]
    kept = [one for one in requests if one.mark not in ("", GETFIXTUREVALUE) or not _marked(one, marked)]
    return fixtures, kept if marked else requests, values, passed


def _bind(node: ast.Assign | ast.AnnAssign, named: dict[str, ast.Call]) -> None:
    """A `usefixtures` or a `parametrize` mark, or a `fixture` call that is given no function, bound to a name at the
    module's top (`USE_DB = pytest.mark.usefixtures("db")`, `module_fixture = pytest.fixture(scope="module")`), read
    where the name is applied as if written there (`_marks`). Review round 3 of 0.4.0: only a `parametrize` mark was
    read so, so a `usefixtures` one's request was lost, and a function a stored `fixture` call marks was no fixture,
    its requests going to a farther fixture of its name. `fixture(f)`, given the function, makes a fixture of no
    decorator."""
    value = node.value
    if not isinstance(node, ast.Assign) or not isinstance(value, ast.Call):
        return
    if _last(value.func) in ("usefixtures", "parametrize") or _fixture_call(value):
        named.update({one.id: value for one in node.targets if isinstance(one, ast.Name)})


def _marked(request: RawRequest, marked: dict[str, frozenset[str]]) -> bool:
    """Whether a parameter's request names a value the `pytestmark` of its module, or of a class around it, gives."""
    owners = request.user.split(".")[:-1]
    return any(request.name in marked.get(".".join(owners[:size]), ()) for size in range(len(owners) + 1))


def _function_facts(
    node: ast.FunctionDef | ast.AsyncFunctionDef,
    owner: str,
    params: frozenset[str],
    fixtures: list[RawFixture],
    requests: list[RawRequest],
    named: dict[str, ast.Call],
    passed: list[RawValue],
) -> None:
    qualname = f"{owner}.{node.name}" if owner else node.name
    tested = node.name.startswith("test")
    fixture, given, may = _marks(node.decorator_list, requests, qualname, named, tested)
    passed += [RawValue(qualname, one) for one in sorted(may) if tested]  # a fixture's marks pass nothing
    if fixture is not None:
        fixtures.append(fixture)
    if fixture is None and not node.name.startswith("test"):
        return
    skipped = params | given
    asked = [one for one in _argnames(node, owner) if one.arg not in skipped]
    requests += [RawRequest(qualname, one.lineno, one.arg) for one in asked]
    if any(one.arg == _REQUEST for one in asked):
        requests += [
            RawRequest(qualname, line, name, GETFIXTUREVALUE)
            for line, name in _fixture_values(node)
            if name not in skipped
        ]


def _fixture_values(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[tuple[int, str]]:
    """Each `request.getfixturevalue("name")` in a test's or a fixture's code, by its line and the name, which pytest
    9.2 runs as the definition's request of that fixture: a function nested in it among its code, as the use is its
    own. Only where `request` is the parameter throughout, so none where the code binds the name again, there or in a
    scope inside it (an assignment, an import, a nested function's parameter), as which binding a call reads is not
    followed; and only a string literal that is a name, by position or as `argname=`, as the graph holds no text and a
    name made as the code runs is not read: adk-review's three calls, each of a parameter `clone`, stay as they were,
    and adk-spec and codegraph make none (counted for 0.5.0)."""
    found: list[tuple[int, str]] = []
    for one in (each for statement in node.body for each in ast.walk(statement)):
        if _binds_request(one):
            return []
        if isinstance(one, ast.Call) and (name := _fixture_value(one)):
            found.append((one.lineno, name))
    return found


def _binds_request(one: ast.AST) -> bool:
    """Whether a node binds the name `request`: a target, an import, a parameter, a definition, an `except` or a
    `match` capture, or a `global` or `nonlocal` statement naming it."""
    if isinstance(one, ast.Name):
        return one.id == _REQUEST and not isinstance(one.ctx, ast.Load)
    if isinstance(one, ast.alias):
        return (one.asname or one.name.partition(".")[0]) == _REQUEST
    if isinstance(one, ast.Global | ast.Nonlocal):
        return _REQUEST in one.names
    if isinstance(one, ast.arg):
        return one.arg == _REQUEST
    if isinstance(one, ast.MatchMapping):
        return one.rest == _REQUEST
    return getattr(one, "name", None) == _REQUEST  # a def, a class, an `except ... as`, a capture, a type parameter


def _fixture_value(call: ast.Call) -> str:
    """The name `request.getfixturevalue(...)` is given, a string literal that is a name and its one argument; empty
    for any other call."""
    func = call.func
    if not (isinstance(func, ast.Attribute) and func.attr == "getfixturevalue" and isinstance(func.value, ast.Name)):
        return ""
    given = [*call.args, *(one.value for one in call.keywords if one.arg == "argname")]
    whole = len(call.args) + len(call.keywords) == 1
    return _identifier(given[0]) if func.value.id == _REQUEST and whole and len(given) == 1 else ""


def _argnames(node: ast.FunctionDef | ast.AsyncFunctionDef, owner: str) -> list[ast.arg]:
    """The parameters pytest reads as requests, as its `getfuncargnames` does (9.2): those with no default, a
    positional-only one never; a method's first dropped, its object's, but a static method's or where one is
    positional-only; then the first those `mock.patch` decorators inject that give no `new`."""
    arguments = node.args
    positional = [*arguments.posonlyargs, *arguments.args]
    held = [one for one in positional[: len(positional) - len(arguments.defaults)] if one not in arguments.posonlyargs]
    held += [one for one, default in zip(arguments.kwonlyargs, arguments.kw_defaults, strict=True) if default is None]
    static = any(_last(one) == "staticmethod" for one in node.decorator_list)
    if owner and not static and not arguments.posonlyargs:
        held = held[1:]
    filled = _hypothesis_given(node.decorator_list, positional)
    return [one for one in held[_patched(node.decorator_list) :] if one.arg not in filled]


def _hypothesis_given(decorators: list[ast.expr], positional: list[ast.arg]) -> set[str]:
    """The parameters Hypothesis's `@given` fills, which it hides from pytest: those it names by keyword, and for its
    positional strategies the rightmost positional ones (Hypothesis's documented rule, not run here:
    arjancodes-examples' hypothesis tests read 22 such as fixture requests, all unresolved)."""
    for one in decorators:
        if isinstance(one, ast.Call) and _last(one.func) == "given":
            count = len(one.args)
            return {each.arg for each in one.keywords if each.arg} | {
                each.arg for each in positional[len(positional) - count :] if count
            }
    return set()


def _patched(decorators: list[ast.expr]) -> int:
    """How many arguments `mock.patch` and `mock.patch.object` decorators inject: each that gives no `new`."""
    count = 0
    for one in decorators:
        if not isinstance(one, ast.Call) or any(each.arg == "new" for each in one.keywords):
            continue
        written = _dotted(one.func)
        plain = written.rpartition(".")[2] == "patch" and len(one.args) < 2
        if plain or (written.endswith("patch.object") and len(one.args) < 3):
            count += 1
    return count


def _marks(
    decorators: list[ast.expr],
    requests: list[RawRequest],
    user: str,
    named: dict[str, ast.Call],
    tested: bool = True,
) -> tuple[RawFixture | None, frozenset[str], frozenset[str]]:
    """A definition's decorators as pytest reads them: the fixture one marks (with `user` its qualified name), each
    `usefixtures` string as a request, and the names a `parametrize` gives, which are no requests; a mark or a `fixture`
    call bound to a name at the module's top is read where the name is applied (`_bind`), its requests at that line. A
    `name=` string that is no identifier is written `NO_IDENTIFIER`, so that no text of it enters the graph (review
    round 1 of 0.4.0: an autouse fixture's put it in `to_json()`) and no request reaches the fixture (review round 2:
    read as none, it took its function's name's); one that is no literal is read as none, the fixture by its function's
    name, a limit named in the guide. Last, the names the marks may pass as values, for the class a parameter is of
    (link's `_Fixtures.unseen`): a `parametrize`'s, each it may not pass to a fixture (`indirect`), and `UNREAD` where
    its names are no literal (`*cases`, a constant) or, on a test or a `Test*` class (`tested`), a decorator may be a
    mark not read (`@CASES`, a name or a module's attribute imported, no call and nothing through `mark.`; review
    round 1 of 0.5.0): a helper's `@functools.cache` is none of pytest's."""
    fixture, given, may = None, set(), set()
    for applied in decorators:
        one = named[applied.id] if isinstance(applied, ast.Name) and applied.id in named else applied
        call = one if isinstance(one, ast.Call) else None
        written = _dotted(call.func if call else one)
        last = written.rpartition(".")[2]
        if last == "fixture" and fixture is None:
            keywords = {each.arg: each.value for each in call.keywords} if call else {}
            auto = keywords.get("autouse")
            spelled = _fixture_name(keywords.get("name"))
            fixture = RawFixture(user, written, spelled, isinstance(auto, ast.Constant) and auto.value is True)
        elif last == "usefixtures" and call:
            line = applied.lineno
            requests += [RawRequest(user, line, name, written) for arg in call.args for name in _strings(arg)]
        elif last == "parametrize" and call:
            names = call.args[0] if call.args else next((k.value for k in call.keywords if k.arg == "argnames"), None)
            direct = _direct(call, _strings(names))
            given |= direct
            may |= (direct if _indirect_read(call) else set(_strings(names))) if _literal_names(names) else {UNREAD}
        elif tested and call is None and applied is one and ".mark." not in f".{written}" and written not in BUILTIN:
            may.add(UNREAD)  # a mark stored elsewhere, maybe a `parametrize`
    return fixture, frozenset(given), frozenset(may)


def _literal_names(names: ast.expr | None) -> bool:
    """Whether a `parametrize`'s names are written as a literal: a string, or a list or a tuple of strings."""
    if isinstance(names, ast.Constant):
        return isinstance(names.value, str)
    held = names.elts if isinstance(names, ast.List | ast.Tuple) else []
    return bool(held) and all(isinstance(one, ast.Constant) and isinstance(one.value, str) for one in held)


def _indirect_read(call: ast.Call) -> bool:
    """Whether a `parametrize`'s `indirect` is read as `_direct` reads it, so that the names it does not pass to a
    fixture are known: left out, a bool, or a literal list or tuple of strings, and no `**` mapping."""
    if any(one.arg is None for one in call.keywords):
        return False
    indirect = next((one.value for one in call.keywords if one.arg == "indirect"), None)
    if indirect is None or (isinstance(indirect, ast.Constant) and isinstance(indirect.value, bool)):
        return True
    return isinstance(indirect, ast.List | ast.Tuple) and _literal_names(indirect)


def _fixture_name(name: ast.expr | None) -> str:
    """A fixture's `name=` as `RawFixture` holds it: an identifier as it is, any other string `NO_IDENTIFIER`, and
    none, an empty string (which pytest reads as none) or what is no literal, empty."""
    spelled = name.value if isinstance(name, ast.Constant) and isinstance(name.value, str) else ""
    return spelled if spelled.isidentifier() or not spelled else NO_IDENTIFIER


def _direct(call: ast.Call, names: list[str]) -> set[str]:
    """The names a `parametrize` passes to the test as values: all where its `indirect` is left out or `False`, none
    where it is `True`, those its literal list or tuple leaves out; a name it passes to the fixture of that name, which
    pytest then runs, stays a request (review round 1 of 0.4.0: `indirect=True` dropped it). An `indirect` written
    any other way (a name, a `**` mapping), or a list holding anything but strings, may make any name a fixture's: none
    is taken for a value, so each request is kept and the answer stays "at least". pytest 9.2 takes `indirect` by
    keyword alone (9.1 made it so)."""
    if any(one.arg is None for one in call.keywords):
        return set()
    indirect = next((one.value for one in call.keywords if one.arg == "indirect"), None)
    if indirect is None or (isinstance(indirect, ast.Constant) and indirect.value is False):
        return set(names)
    if isinstance(indirect, ast.List | ast.Tuple):
        held = [one.value for one in indirect.elts if isinstance(one, ast.Constant) and isinstance(one.value, str)]
        return set(names) - set(held) if len(held) == len(indirect.elts) else set()
    return set()


def _pytestmark(
    node: ast.Assign | ast.AnnAssign, owner: str, requests: list[RawRequest], named: dict[str, ast.Call]
) -> tuple[frozenset[str], frozenset[str]]:
    """`pytestmark = pytest.mark.usefixtures("a")`, or a list or a tuple of marks, read as decorators are (`_marks`):
    the module's, or the class's, requests, and the names its `parametrize` marks give, which are no requests (review
    round 2 of 0.4.0: its `usefixtures` marks alone were read, so `pytestmark = pytest.mark.parametrize("x", ...)` left
    `x` a request of a conftest.py's `x`)."""
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    if not any(isinstance(one, ast.Name) and one.id == "pytestmark" for one in targets) or node.value is None:
        return frozenset(), frozenset()
    marks = node.value.elts if isinstance(node.value, ast.List | ast.Tuple) else [node.value]
    return _marks(marks, requests, owner, named)[1:]


def _strings(node: ast.expr | None) -> list[str]:
    """The names a string gives, comma-separated (`"a, b"`), or a list's or a tuple's strings: each a name, no text."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [one.strip() for one in node.value.split(",") if one.strip().isidentifier()]
    if isinstance(node, ast.List | ast.Tuple):
        return [name for one in node.elts for name in _strings(one) if isinstance(one, ast.Constant)]
    return []
