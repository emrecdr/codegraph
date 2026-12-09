"""What each definition's code uses, read from one file alone: every name its code loads, with where Python's scopes
bind it, for `link` to resolve into `model.Use` records. A definition's code is its body, its decorators, its
signature's annotations and defaults, a class's bases and keywords, a variable's value; code at the module's top that
is none of these is the module's own (`user` empty). A function or class inside a function is none of the module's
definitions, so its code is its enclosing definition's.

Expressions are walked as statements are, with an explicit stack, never by recursion, so no input the parser accepts
stops a walk: a chain of calls as deep as the parser takes on 3.14.10, whose depth follows the C stack, 20,000 calls
on an 8 MB one (macOS, Linux; 100,000 raised RecursionError in it) and 5,000 on Windows' 1-2 MB (measured). The
scopes are Python's: a function's names are those it binds anywhere in it, unless declared `global` or `nonlocal`; a
class body's are read by the body alone, from the line that binds them, never by a function or a comprehension in
it; a comprehension's and a lambda's are their own, and so are type parameters' (PEP 695). So each load is resolved
once the whole file is walked, as Python decides a function's names before it runs it.

What is no use, as it reaches no code of the repository: a builtin's name the module binds nowhere (unless a star
import may pass the name on), a literal's method (`", ".join`), a declared builtin type's (`x: str`), a local's
attribute read where its type is unknown, and a function's call of a function or class it defines itself. A call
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
is missing (review round 1 of 0.4.1).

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
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from typing import Literal

from .model import UseKind

#: Where a use's first name is bound, for `link`: `module`, the module's top, or nowhere a builtin's name is not;
#: `builtin`, a builtin's name the module binds nowhere, which a star import may pass on; `import`, the function's own
#: import at line `at`; `own`, `chain` is a qualified name of the file's own definitions (a class body's name, a
#: method's class); `super`, the bases of the class `chain` names; `string`, a module's absolute dotted name;
#: `dynamic`, a name bound once to `importlib.import_module` of a literal (`_module_of`), `chain` the module's dotted
#: name, its first `at` parts, then the parts read past it; `patch`, a patch's target a dotted string names
#: (`mock.patch("a.b.c")`), `chain` its parts. The rest are unresolved here, by cause: an untyped `parameter`'s member
#: or call, a `local` bound otherwise (a function's result, a loop, two ways), an `expression` that is no name (a call's
#: result, a subscript, a lambda).
Root = Literal[
    "module", "builtin", "import", "own", "super", "string", "dynamic", "patch", "parameter", "local", "expression"
]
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
_GETTERS = frozenset({"getattr", "hasattr"})
_IMPORTERS = frozenset({"import_module", "__import__"})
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
    part is missing (`_lets_be`), so it is a use only where that part is found (`link._Uses._let_be`)."""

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


#: A use's user, line, name as written and kind: what each of a load's records starts with.
_Head = tuple[str, int, str, UseKind]
#: Where a type's name is bound, as a use's root and chain, and its `at`: the line of the function's import binding
#: it, or how many parts of a `dynamic` chain name the module.
_TypeRoot = tuple[tuple[Root, tuple[str, ...]], int]
_How = tuple  # how a function binds a name: ("import", line), ("param",), ("receiver",), ("def",), ("other",),
# ("typed", chain, scope, line) for a declared type, ("made", chain, scope, line) for a constructor's object,
# ("module", chain, scope, line, parts) for `import_module` of a literal, the module's dotted name's parts


@dataclass(eq=False, slots=True)
class _Scope:
    """Where names are bound: a module's top (its names in `_Walk.top`), a class body (each name's first line), or a
    function, a lambda, a comprehension or type parameters (each name's ways). A method's scope names its class."""

    kind: Literal["module", "class", "function", "comprehension"]
    parent: _Scope | None
    owner: str = ""
    makes: bool = False
    names: dict[str, list[_How]] = field(default_factory=dict)
    lines: dict[str, int] = field(default_factory=dict)
    declared: dict[str, str] = field(default_factory=dict)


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
        #: an assignment or an import: a value of the module's code, as a function's local is of the function's.
        self.loose: set[str] = set()
        self.defined: set[str] = set()
        #: The module's names bound more than once at its top, or again by a function's `global`; and those an
        #: assignment binds to `importlib.import_module` of a literal, with the module's parts (`_loaded`).
        self.again: set[str] = set()
        self.modules: dict[str, tuple[str, ...]] = {}
        self.stars = False
        self.nodes: list[ast.AST] = []
        self.scopes: list[_Scope] = []
        self.users: list[str] = []
        self.typed: list[bool] = []
        #: Each name loaded, seven entries a load (`_named`'s arguments), flat: a tuple a load outlived the walk, and
        #: each such object is one the collector counts (with the resolver's own, 340 collections to develop's 120 for
        #: a module of 40,000 classes, 280 without them; measured for 0.4.0). The rare others, `super()`, `Cls().m`
        #: and a patch's target, a tuple each.
        self.named: list = []
        self.loads: list[tuple] = []
        #: Each dotted name loaded, one tuple a name however often it is loaded: a module names the same few many times.
        self.chains: dict[tuple[str, ...], tuple[str, ...]] = {}
        self.uses: list[RawUse] = []
        self.functions: list[_Scope] = []
        #: The body of each of the module's own definitions with a parameter named as a fixture that patches
        #: (`PATCHING`), by its qualified name: a patch by that fixture is read only there.
        self.bodies: dict[_Scope, str] = {}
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
            ast.ExceptHandler: self._captured,
            ast.MatchAs: self._captured,
            ast.MatchStar: self._captured,
            ast.MatchMapping: self._captured,
            ast.Load: _nothing,
            ast.Store: _nothing,
            ast.Del: _nothing,
        }

    def walk(self, tree: ast.Module) -> list[RawUse]:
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
            self.again |= bound
        self.loose -= self.defined
        held = self.named
        found = [one for at in range(0, len(held), 7) if (one := self._named(*held[at : at + 7])) is not None]
        resolve = (self._super, self._made, self._patch)
        found += [one for tag, *rest in self.loads if (one := resolve[tag](*rest)) is not None]
        return list(dict.fromkeys([*found, *self.uses]))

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
        if scope.kind == "module":
            if name in self.top:
                self.again.add(name)
            self.top.add(name)
            (self.loose if how[0] == "other" else self.defined).add(name)
        elif scope.kind == "class":
            scope.lines[name] = min(scope.lines.get(name, line), line)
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
        body = _Scope("function", outer)
        self.functions.append(body)
        receiver = self._receiver(node, scope, body)
        named = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs]
        if qualname != user and any(one.arg in PATCHING for one in named):  # the module's own, as `_qualname` names
            self.bodies[body] = qualname
        for one in named:
            self._bind(body, one.arg, ("receiver",) if one is receiver else _declared_how(one, outer), node.lineno)
        for one in (arguments.vararg, arguments.kwarg):
            if one is not None:
                self._bind(body, one.arg, ("param",), node.lineno)
        every = [*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs, arguments.vararg, arguments.kwarg]
        self._push([one.annotation for one in every if one is not None], outer, qualname, True)
        self._push([node.returns], outer, qualname, True)
        self._push(node.body, body, qualname, False)

    def _receiver(self, node: ast.FunctionDef | ast.AsyncFunctionDef, scope: _Scope, body: _Scope) -> ast.arg | None:
        """A method's first parameter, by which its object is named, where its class is one of the module's: never a
        static method's. `cls` of a class method, or of `__new__`, names the class itself."""
        if scope.kind != "class" or not scope.owner:
            return None
        decorators = {_last(one) for one in node.decorator_list}
        held = [*node.args.posonlyargs, *node.args.args]
        if "staticmethod" in decorators or not held:
            return None
        body.owner = scope.owner
        body.makes = "classmethod" in decorators or node.name in _MAKERS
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
        self._bind(scope, node.name, ("def",), node.lineno)
        qualname = self._qualname(scope, node.name, user)
        outer = self._parameters(node.type_params, scope, qualname)
        for one in node.decorator_list:
            self._decorator(one, scope, qualname, node.name)
        for one in node.bases:
            self._base(one, outer, qualname)
        self._push([one.value for one in node.keywords], outer, qualname, False)
        own = scope.kind == "module" or (scope.kind == "class" and bool(scope.owner))
        self._push(node.body, _Scope("class", outer, owner=qualname if own else ""), qualname, False)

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
            for one in targets:
                if isinstance(one, ast.Name):
                    self._bind(scope, one.id, _assigned_how(node, scope), node.lineno)
                else:
                    self._one(one, scope, user, False)
            self._push([node.value], scope, user, False)
            self._push([annotation], scope, user, True)
            return
        self._push(targets, scope, user, False)  # each name bound, an attribute's or a subscript's object read
        names = [one.id for target in targets for one in _names(target)]
        if scope.kind == "module":
            self.defined.update(names)
            if isinstance(node, ast.Assign) and (parts := _module_of(node.value)) is not None:
                self.modules.update((one.id, parts) for one in targets if isinstance(one, ast.Name))
        users = dict.fromkeys(self._qualname(scope, one, user) for one in names) if names else {user: None}
        for one in users if len(users) <= SHARED else (user,):
            self._push([node.value], scope, one, False)
            self._push([annotation], scope, one, True)

    def _alias(self, node: ast.TypeAlias, scope: _Scope, user: str, _typed: bool) -> None:
        self._bind(scope, node.name.id, ("def",), node.lineno)
        qualname = self._qualname(scope, node.name.id, user)
        self._one(node.value, self._parameters(node.type_params, scope, qualname), qualname, True)

    def _import(self, node: ast.Import | ast.ImportFrom, scope: _Scope, _user: str, _typed: bool) -> None:
        for alias in node.names:
            if alias.name == "*":
                self.stars = True
                continue
            plain = isinstance(node, ast.Import)
            bound = alias.asname or (alias.name.partition(".")[0] if plain else alias.name)
            self._bind(scope, bound, ("import", node.lineno), node.lineno)

    def _declare(self, node: ast.Global | ast.Nonlocal, scope: _Scope, _user: str, _typed: bool) -> None:
        for name in node.names:
            scope.declared[name] = "global" if isinstance(node, ast.Global) else "nonlocal"

    def _captured(self, node: ast.AST, scope: _Scope, user: str, typed: bool) -> None:
        """An exception's name or a pattern's capture, bound where it stands, and what it holds."""
        name = getattr(node, "rest", None) if isinstance(node, ast.MatchMapping) else getattr(node, "name", None)
        if name:
            self._bind(scope, name, ("other",), getattr(node, "lineno", 0))
        self._children(node, scope, user, typed)

    # Expressions

    def _name(self, node: ast.Name, scope: _Scope, user: str, typed: bool) -> None:
        if isinstance(node.ctx, ast.Load):
            self._load(scope, (node.id,), node.lineno, "annotation" if typed else "read", user, node.id, call=False)
        else:
            self._bind(scope, node.id, ("other",), node.lineno)

    def _attribute(self, node: ast.Attribute, scope: _Scope, user: str, typed: bool) -> None:
        if isinstance(node.ctx, ast.Load):
            self._reach(node, scope, user, "annotation" if typed else "read")
        else:
            self._one(node.value, scope, user, False)

    def _reach(self, node: ast.expr, scope: _Scope, user: str, kind: UseKind) -> None:
        """A name, or a member chain read or called: from a name, a dotted name; from `super()`, the bases' member; from
        a call of a dotted name, `Cls().m`, a member of the object it makes. A call of anything else is unresolved, by
        its name as written; what it holds is walked on."""
        members, root = _unwound(node)
        written = ".".join(members)
        if isinstance(root, ast.Name):
            chain = (root.id, *members)
            self._load(scope, chain, node.lineno, kind, user, ".".join(chain), call=kind == "call")
            return
        if isinstance(root, ast.Call) and members and (callee := _chain(root.func)) is not None:
            if callee == ("super",):
                self.loads.append((0, scope, members, node.lineno, kind, user, f"super().{written}"))
                self._push([*root.args, *(one.value for one in root.keywords)], scope, user, False)
            else:
                name = f"{'.'.join(callee)}().{written}"
                self.loads.append((1, scope, callee, members, node.lineno, kind, user, name))
                self._one(root, scope, user, False)
            return
        if kind == "call" and not isinstance(root, _LITERALS):  # a literal's method is Python's own
            self.uses.append(RawUse(user, node.lineno, _written(node), "call", "expression"))
        self._one(root, scope, user, False)

    def _call(self, node: ast.Call, scope: _Scope, user: str, typed: bool) -> None:
        func, arguments = node.func, list(node.args)
        if (held := _getattr(func)) is not None:  # `getattr(x, "m")(...)`: the member the string names, called
            chain, rest = held
            self._load(scope, chain, node.lineno, "call", user, ".".join(chain), call=True)
            self._push(rest, scope, user, False)
        else:
            self._reach(func, scope, user, "call")
        if (held := _getattr(node)) is not None:  # `getattr(x, "m")`: the member the string names, read
            chain, rest = held
            self._load(scope, chain, node.lineno, "read", user, ".".join(chain), call=False)
            arguments = []
            self._push(rest, scope, user, False)
        elif _last(func) in _IMPORTERS and arguments and (named := _dotted_text(arguments[0])):
            self.uses.append(RawUse(user, node.lineno, named, "import", "string", tuple(named.split("."))[:PARTS]))
        if (patched := _patch_target(node)) is not None:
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

    def _walrus(self, node: ast.NamedExpr, scope: _Scope, user: str, typed: bool) -> None:
        """`(x := ...)` binds `x` in the scope around its comprehensions (PEP 572)."""
        here = scope
        while here.kind == "comprehension" and here.parent is not None:
            here = here.parent
        self._bind(here, node.target.id, ("other",), node.lineno)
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
            self._load(scope, chain, node.lineno, "decorator", user, ".".join(chain), call=True)
        if isinstance(node, ast.Call):
            if (patched := _patch_target(node)) is not None:  # `@mock.patch("a.b.c")`: the decorated definition's
                self.loads.append((2, scope, *patched, node.lineno, user))
            self._push([*node.args, *(one.value for one in node.keywords)], scope, user, False)

    def _base(self, node: ast.expr, scope: _Scope, user: str) -> None:
        """A base's dotted name, past its subscripts (`Generic[T]`), as `Inherit` writes it; a call's callee a call."""
        while isinstance(node, ast.Subscript):
            self._one(node.slice, scope, user, False)
            node = node.value
        if (chain := _chain(node)) is not None:
            self._load(scope, chain, node.lineno, "base", user, ".".join(chain), call=False)
        else:
            self._one(node, scope, user, False)

    # Resolving each load, once every scope's names are known

    def _load(
        self, scope: _Scope, chain: tuple[str, ...], line: int, kind: UseKind, user: str, name: str, *, call: bool
    ) -> None:
        chain = self.chains.setdefault(chain[:PARTS], chain[:PARTS])
        self.named += (scope, chain, line, kind, user, name, call)

    def _named(
        self, scope: _Scope, chain: tuple[str, ...], line: int, kind: UseKind, user: str, name: str, call: bool
    ) -> RawUse | None:
        where, binder = self._where(scope, chain[0], line)
        head: _Head = (user, line, name, kind)
        if where == "module":
            if chain[0] in self.loose:
                return RawUse(*head, "local") if call else None
            if len(chain) > 1 and (parts := self._loaded(chain[0])) is not None:
                self.uses.append(RawUse(user, line, name, "read", "module", chain[:1]))  # the variable, read
                return RawUse(*head, "dynamic", (*parts, *chain[1:])[:PARTS], at=len(parts))
            if chain[0] in self.top or chain[0] not in BUILTIN:
                return RawUse(*head, "module", chain)
            return RawUse(*head, "builtin", chain) if self.stars else None
        if where == "class":  # a class body's name: the class's member, where the class is one of the module's
            if binder.owner:
                return RawUse(*head, "own", (*binder.owner.split("."), *chain))
            return RawUse(*head, "local") if call else None
        return self._local(head, chain, binder, call)

    def _local(self, head: _Head, chain: tuple[str, ...], binder: _Scope, call: bool) -> RawUse | None:
        """A name a function binds: through its own import, its object (`self`), a declared or a constructed type's
        object; else, where called, unresolved by why; a local's own read, or its own function's call, is no use."""
        ways = binder.names[chain[0]]
        if len(chain) == 1 and not call and ways[0][0] != "import":  # a local's own value read, as most loads are
            return None
        kinds = {how[0] for how in ways}
        if kinds == {"import"}:
            lines = {how[1] for how in ways}
            return RawUse(*head, "import", chain, at=lines.pop()) if len(lines) == 1 else RawUse(*head, "local")
        if kinds == {"receiver"} and binder.owner and len(chain) > 1:
            return RawUse(*head, "own", tuple(binder.owner.split(".")), members=chain[1:], dispatch=True)
        if kinds == {"receiver"} and binder.makes and call:
            return RawUse(*head, "own", tuple(binder.owner.split(".")), dispatch=True)
        if kinds <= {"def"}:
            return None
        if len(chain) > 1 and (parts := _module_bound(ways)) is not None:
            return RawUse(*head, "dynamic", (*parts, *chain[1:])[:PARTS], at=len(parts))
        if len(chain) > 1 and (typed := _typed(ways)) is not None:
            return self._object(head, *typed, chain[1:], call)
        if not call:
            return None
        return RawUse(*head, "parameter" if kinds <= {"param"} else "local")

    def _object(
        self, head: _Head, chain: tuple, scope: _Scope, line: int, dispatch: bool, members: tuple, call: bool
    ) -> RawUse | None:
        """A member of an object of the class `chain` names, read where the type was written."""
        root = self._type(scope, chain, line)
        if root is None:
            return RawUse(*head, "local") if call else None
        if isinstance(root, str):  # a builtin type's, Python's own
            return None
        held, at = root
        return RawUse(*head, held[0], held[1], members=members, dispatch=dispatch, at=at)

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
        if {how[0] for how in ways} == {"import"} and len({how[1] for how in ways}) == 1:
            return ("import", chain), ways[0][1]
        return None

    def _loaded(self, name: str) -> tuple[str, ...] | None:
        """The module a name of the module's top is, where its one binding there is an assignment of `import_module` of
        a literal and no function's `global` or star import may bind it again (amb #1176); None for any other."""
        return None if self.stars or name in self.again else self.modules.get(name)

    def _super(self, scope: _Scope, members: tuple, line: int, kind: UseKind, user: str, name: str) -> RawUse | None:
        here: _Scope | None = scope
        while here is not None and here.kind == "comprehension":
            here = here.parent
        if here is not None and here.owner:
            return RawUse(user, line, name, kind, "super", tuple(here.owner.split(".")), members[:PARTS])
        return RawUse(user, line, name, kind, "expression") if kind == "call" else None

    def _made(
        self, scope: _Scope, callee: tuple, members: tuple, line: int, kind: UseKind, user: str, name: str
    ) -> RawUse | None:
        """`Cls(...).m`: a member of the object a class makes, exactly that class's."""
        return self._object(
            (user, line, name, kind), callee[:PARTS], scope, line, False, members[:PARTS], kind == "call"
        )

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
        found = self._named(scope, chain[:PARTS], line, "read", user, name, False)
        return None if found is None else replace(found, patcher=patcher, lenient=lenient)

    def _patching(self, scope: _Scope, head: str, line: int, user: str) -> bool:
        """Whether a patch's callee is bound as one may be: `monkeypatch` or `mocker` as a parameter of the user's own,
        once, as pytest passes a fixture; any other name by imports alone, the module's once, a function's each, as
        `link` asks of the imports which module they name."""
        where, binder = self._where(scope, head, line)
        if head in PATCHING:
            ways = binder.names[head] if where == "local" else []
            return self.bodies.get(binder) == user and len(ways) == 1 and ways[0][0] in ("param", "typed")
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


def walk(tree: ast.Module) -> list[RawUse]:
    """The uses of a parsed file, each by the definition whose code it stands in."""
    return _Walk().walk(tree)


def _nothing(*_args: object) -> None:
    return None


def _declared_how(argument: ast.arg, scope: _Scope) -> _How:
    """A parameter's way: of a declared type, or of none."""
    declared = _declared(argument.annotation)
    return ("typed", declared, scope, argument.lineno) if declared else ("param",)


def _assigned_how(node: ast.Assign | ast.AnnAssign | ast.AugAssign, scope: _Scope) -> _How:
    """A function's assignment to a name: a declared type, a constructor's object, or any other value."""
    if isinstance(node, ast.AnnAssign) and (declared := _declared(node.annotation)):
        return ("typed", declared, scope, node.lineno)
    if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and (callee := _chain(node.value.func)):
        if (parts := _module_of(node.value)) is not None:
            return ("module", callee, scope, node.lineno, parts)
        return ("made", callee, scope, node.lineno)
    return ("other",)


def _typed(ways: list[_How]) -> tuple[tuple[str, ...], _Scope, int, bool] | None:
    """The class a local's object is of: its one declared type, where it has one, whatever else binds it (a type
    checker's reading), so a subclass's object may be it; else the one class a constructor makes, where nothing else
    binds it, exactly that class's. None where two types are declared, or it is bound otherwise."""
    declared = {how[1]: how for how in ways if how[0] == "typed"}
    if declared:
        if len(declared) > 1:
            return None
        (_kind, chain, scope, line), *_ = declared.values()
        return chain, scope, line, True
    made = {how[1]: how for how in ways if how[0] in _MADE}
    if len(made) == 1 and all(how[0] in _MADE for how in ways):
        (_kind, chain, scope, line, *_rest), *_ = made.values()
        return chain, scope, line, False
    return None


#: How a constructor's object is bound, and `import_module`'s value bound otherwise than once, read as one as before.
_MADE = frozenset({"made", "module"})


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
    """The one class a declared type names: `T`, `m.T`, `"T"`, `T | None`, `Optional[T]`, `Union[T, None]` or
    `type[T]`; None for any other. Unwrapped with a loop, never by recursion."""
    for _ in range(PARTS):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            node = _expression(node.value)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
            node = _without_none([node.left, node.right])
        elif isinstance(node, ast.Subscript) and _last(node.value) in ("Optional", "type", "Type"):
            node = node.slice
        elif isinstance(node, ast.Subscript) and _last(node.value) == "Union":
            node = _without_none(node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice])
        else:
            return _chain(node) if node is not None else None
    return None


def _without_none(held: list[ast.expr]) -> ast.expr | None:
    """The one type of a union with None, or None where it holds another."""
    rest = [one for one in held if not (isinstance(one, ast.Constant) and one.value is None)]
    return rest[0] if len(rest) == 1 else None


def _expression(text: str) -> ast.expr | None:
    """A string annotation's expression, or None where it holds none; parsed under the name whose warnings the parse of
    the file silences (`extract._parsed`)."""
    try:
        return ast.parse(text.strip(), filename="<codegraph>", mode="eval").body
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


def _getattr(node: ast.expr) -> tuple[tuple[str, ...], list[ast.expr]] | None:
    """`getattr(x, "m")` or `hasattr`, `x` a dotted name and `"m"` a name: the member as a chain, and the arguments
    left to read (a default). The graph holds no source text, so a string that is no name is never one."""
    if not (isinstance(node, ast.Call) and _last(node.func) in _GETTERS and len(node.args) >= 2):
        return None
    held, name = _chain(node.args[0]), _identifier(node.args[1])
    if held is None or not name:
        return None
    return (*held, name), [*node.args[2:], *(one.value for one in node.keywords)]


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


def _blocks(node: ast.stmt) -> list[ast.stmt]:
    """The statements a compound statement holds, in order: a branch's, a loop's, a `with`'s, a `try`'s and its
    handlers', a `match`'s cases'."""
    held: list[ast.stmt] = []
    for name in ("body", "handlers", "orelse", "finalbody", "cases"):
        for one in getattr(node, name, None) or ():
            held.extend(one.body if isinstance(one, ast.ExceptHandler | ast.match_case) else [one])
    return held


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


# pytest's fixtures: what a test or a fixture requests, read by statements alone, as pytest reads a module's top and its
# classes' bodies. Which of these are pytest's, and which functions are tests, `link` decides (`_Fixtures`): a
# decorator by the import that binds its name, a test by the caller's rule of test files.

#: How `RawFixture` writes a `name=` string that is no identifier: pytest knows the fixture by that string, which no
#: parameter and no `usefixtures` name read here can be, and its text stays out of the graph (review rounds 1 and 2 of
#: 0.4.0: read as no `name=`, the fixture took the requests of its function's name).
NO_IDENTIFIER = "<string>"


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
    empty), as pytest reads its parameters (`_argnames`), or a string of a `usefixtures` mark on a function, a class
    or a module's `pytestmark` (`mark` the mark's dotted name as written); never a name a `parametrize` gives as a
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


def pytest_facts(tree: ast.Module) -> tuple[list[RawFixture], list[RawRequest], list[RawValue]]:
    """The fixtures a file defines, the requests its tests and fixtures make and the values its classes' `parametrize`
    marks give, by an explicit stack over the statements of its top and its classes' bodies, through `if`, `try`,
    `with` and loops: a function in a function is none of pytest's. The names a module's or a class's `pytestmark`
    parametrizes are values for every function in it, before the mark or after, as pytest reads the mark once the
    module has run (review round 2 of 0.4.0)."""
    fixtures: list[RawFixture] = []
    requests: list[RawRequest] = []
    values: list[RawValue] = []
    named: dict[str, ast.Call] = {}  # a mark or a `fixture` call bound to a name at the top: `SHAPES = ...`, `@SHAPES`
    marked: dict[str, frozenset[str]] = {}  # the names a `pytestmark` parametrizes, by its module ("") or class
    stack: list[tuple[ast.stmt, str, frozenset[str]]] = [(one, "", frozenset()) for one in reversed(tree.body)]
    while stack:
        node, owner, params = stack.pop()
        if isinstance(node, ast.ClassDef):
            qualname = f"{owner}.{node.name}" if owner else node.name
            _fixture, given = _marks(node.decorator_list, requests, qualname, named)
            values += [RawValue(qualname, one) for one in sorted(given)]
            stack += [(one, qualname, params | given) for one in reversed(node.body)]
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            _function_facts(node, owner, params, fixtures, requests, named)
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            if given := _pytestmark(node, owner, requests, named):
                marked[owner] = marked.get(owner, frozenset()) | given
                values += [RawValue(owner, one) for one in sorted(given) if owner]
            if not owner:
                _bind(node, named)
        else:
            stack += [(one, owner, params) for one in reversed(_blocks(node))]
    return fixtures, [one for one in requests if one.mark or not _marked(one, marked)] if marked else requests, values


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
    last = _last(value.func)
    if last in ("usefixtures", "parametrize") or (last == "fixture" and not value.args):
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
) -> None:
    qualname = f"{owner}.{node.name}" if owner else node.name
    fixture, given = _marks(node.decorator_list, requests, qualname, named)
    if fixture is not None:
        fixtures.append(fixture)
    if fixture is None and not node.name.startswith("test"):
        return
    skipped = params | given
    requests += [RawRequest(qualname, one.lineno, one.arg) for one in _argnames(node, owner) if one.arg not in skipped]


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
    filled = _given(node.decorator_list, positional)
    return [one for one in held[_patched(node.decorator_list) :] if one.arg not in filled]


def _given(decorators: list[ast.expr], positional: list[ast.arg]) -> set[str]:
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
        written = ".".join(_chain(one.func) or ())
        plain = written.rpartition(".")[2] == "patch" and len(one.args) < 2
        if plain or (written.endswith("patch.object") and len(one.args) < 3):
            count += 1
    return count


def _marks(
    decorators: list[ast.expr], requests: list[RawRequest], user: str, named: dict[str, ast.Call]
) -> tuple[RawFixture | None, frozenset[str]]:
    """A definition's decorators as pytest reads them: the fixture one marks (with `user` its qualified name), each
    `usefixtures` string as a request, and the names a `parametrize` gives, which are no requests; a mark or a `fixture`
    call bound to a name at the module's top is read where the name is applied (`_bind`), its requests at that line. A
    `name=` string that is no identifier is written `NO_IDENTIFIER`, so that no text of it enters the graph (review
    round 1 of 0.4.0: an autouse fixture's put it in `to_json()`) and no request reaches the fixture (review round 2:
    read as none, it took its function's name's); one that is no literal is read as none, the fixture by its function's
    name, a limit named in the guide."""
    fixture, given = None, set()
    for applied in decorators:
        one = named[applied.id] if isinstance(applied, ast.Name) and applied.id in named else applied
        call = one if isinstance(one, ast.Call) else None
        written = ".".join(_chain(call.func if call else one) or ())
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
            given |= _direct(call, _strings(names))
    return fixture, frozenset(given)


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
) -> frozenset[str]:
    """`pytestmark = pytest.mark.usefixtures("a")`, or a list or a tuple of marks, read as decorators are (`_marks`):
    the module's, or the class's, requests, and the names its `parametrize` marks give, which are no requests (review
    round 2 of 0.4.0: its `usefixtures` marks alone were read, so `pytestmark = pytest.mark.parametrize("x", ...)` left
    `x` a request of a conftest.py's `x`)."""
    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
    if not any(isinstance(one, ast.Name) and one.id == "pytestmark" for one in targets) or node.value is None:
        return frozenset()
    marks = node.value.elts if isinstance(node.value, ast.List | ast.Tuple) else [node.value]
    return _marks(marks, requests, owner, named)[1]


def _strings(node: ast.expr | None) -> list[str]:
    """The names a string gives, comma-separated (`"a, b"`), or a list's or a tuple's strings: each a name, no text."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [one.strip() for one in node.value.split(",") if one.strip().isidentifier()]
    if isinstance(node, ast.List | ast.Tuple):
        return [name for one in node.elts for name in _strings(one) if isinstance(one, ast.Constant)]
    return []
