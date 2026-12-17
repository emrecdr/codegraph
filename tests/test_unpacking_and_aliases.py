"""What a tuple unpacking binds each name to, and what `Annotated` and a type alias declare (the owner's approval of
2026-12-17), read as CPython 3.14 runs the code and `typing.get_type_hints` reads it."""

from __future__ import annotations

import time

import pytest
from conftest import graph

from codegraph import Changed, Graph, diff, impact

MODELS = (
    "from typing import Annotated, Optional, TypeAlias, Union\n\n\n"
    "class Repo:\n    def save(self):\n        return 1\n\n\n"
    "class Other:\n    def save(self):\n        return 2\n\n    def run(self):\n        return 3\n\n\n"
)
REPO, OTHER = "m.py::Repo.save", "m.py::Other.save"


def reached(g: Graph, name: str, path: str = "m.py") -> tuple[str, str | tuple[str, ...]]:
    """What the one call written `name` in `path` reaches: its status, and its definition or its candidates."""
    (call,) = [one for one in g.uses if (one.path, one.name, one.kind) == (path, name, "call")]
    return call.status, call.candidates or call.symbol


@pytest.mark.parametrize(
    ("code", "name", "expected"),
    [
        ("def use():\n    a, b = Repo(), Other()\n    b.run()\n", "b.run", ("local", "m.py::Other.run")),
        ("def use():\n    [a, b] = [Repo(), Other()]\n    a.save()\n", "a.save", ("local", REPO)),
        ("def use():\n    (a, b), c = (Other(), Repo()), Other()\n    b.save()\n", "b.save", ("local", REPO)),
        ("def use():\n    x = a, b = Repo(), Other()\n    a.save()\n", "a.save", ("local", REPO)),
        (
            "class H:\n    def __init__(self, repo: Repo):\n        self.a, self.b = repo, Other()\n\n"
            "    def go(self):\n        self.a.save()\n",
            "self.a.save",
            ("local", REPO),
        ),
        (
            "class K:\n    a, b = Repo(), Other()\n\n\ndef use():\n    K.b.run()\n",
            "K.b.run",
            ("local", "m.py::Other.run"),
        ),
        ("A, B = Repo(), Other()\n\n\ndef use():\n    B.run()\n", "B.run", ("local", "m.py::Other.run")),
        ("def use():\n    a = Other()\n    a, b = Repo(), Other()\n    a.save()\n", "a.save", ("local", REPO)),
        (
            "def use(flag):\n    a = Other()\n    if flag:\n        a, b = Repo(), Other()\n    a.save()\n",
            "a.save",
            ("ambiguous", (OTHER, REPO)),
        ),
        ("def use():\n    a, a = Repo(), Other()\n    a.save()\n", "a.save", ("local", OTHER)),
    ],
    ids=[
        "a function's names",
        "a list target given a list display",
        "nested pairs",
        "a second target beside a name",
        "a method's attributes, a declared parameter among the values",
        "a class body's names",
        "a module's names",
        "a binding before it replaced",
        "a binding on one branch beside one before it",
        "one name twice, the last part binding it",
    ],
)
def test_a_tuple_given_a_display_of_as_many_parts_binds_each_part_to_its_element(
    code: str, name: str, expected: tuple[str, str | tuple[str, ...]]
) -> None:
    """`a, b = A(), B()` binds `a` to the `A` and `b` to the `B` (CPython 3.14), so each is read as `a = A()` and `b =
    B()` would be, a function's, a class body's, a module's or an attribute's on an object; 0.5.1 read each as bound
    otherwise, its object of no class. The flow that reads which binding reaches a load finds the same bindings: one
    before the statement is replaced, one on another branch still reaches, and a name given twice is bound by its last
    part, as Python binds the parts left to right."""
    assert reached(graph({"m.py": MODELS + code}), name) == expected


@pytest.mark.parametrize(
    "other",
    [
        "a, *b = Repo(), Other(), Other()",
        "*b, a = Other(), Other(), Repo()",
        "a, b = Repo(), Other(), Other()",
        "a, b = pair()",
        "a, b = (Repo(), Other())[0]",
    ],
    ids=["a star in the target", "a star first", "a display of more parts", "a call's result", "a subscript"],
)
def test_any_other_unpacking_binds_its_names_as_before(other: str) -> None:
    """Only a tuple or list display of as many parts, no star on either side, is read part by part: a star gives a
    list, a display of more parts raises ValueError (CPython 3.14), and any other value's parts are not read, so each
    name is bound otherwise, its object of no class known, as before; the display beside them is read."""
    code = (
        f"def pair():\n    return Repo(), Other()\n\n\ndef use():\n    p, q = Repo(), Other()\n    q.run()\n"
        f"    {other}\n    a.save()\n"
    )
    g = graph({"m.py": MODELS + code})
    assert (reached(g, "q.run"), reached(g, "a.save")) == (("local", "m.py::Other.run"), ("unresolved", ""))


def test_a_tuple_given_literals_binds_each_name_to_python_s_own_type() -> None:
    """`seen, out = set(), []` binds a set and a list, whose methods are Python's own: no use, as `seen = set()` is."""
    g = graph({"m.py": "def use():\n    seen, out = set(), []\n    seen.add(1)\n    out.append(1)\n"})
    assert g.uses == ()


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("(x,) = [Repo()]\n", ("local", REPO)),
        ("[x] = (Repo(),)\n", ("local", REPO)),
        ("(x,) = make()\n", ("unresolved", "")),
        ("[x] = make()\n", ("unresolved", "")),
    ],
    ids=["a list display", "a tuple display", "a call's list", "a call's list, a list target"],
)
def test_a_tuple_target_at_the_module_s_top_is_never_the_whole_value(
    code: str, expected: tuple[str, str | tuple[str, ...]]
) -> None:
    """Review round 1 of 0.5.2 (CPython 3.14 runs `Repo.save` each time): a tuple's or a list's part at the module's top
    is its own element's, never the whole value's. `(x,) = [Repo()]` read `x` as the list, and `(x,) = make()` (a list
    of `Repo`s) too, so `x.save()` was dropped as Python's own; 0.5.1 kept the second unresolved."""
    g = graph({"m.py": MODELS + "def make():\n    return [Repo()]\n" + code + "def use():\n    x.save()\n"})
    assert reached(g, "x.save") == expected


@pytest.mark.parametrize(
    ("declared", "expected"),
    [
        ('Annotated[Repo, "x"]', ("local", REPO)),
        ('Annotated["Repo", "x"]', ("local", REPO)),
        ('Optional[Annotated[Repo, "x"]]', ("local", REPO)),
        ('Annotated[Repo | None, "x"]', ("local", REPO)),
        ('Annotated[Annotated[Repo, "x"], "y"]', ("local", REPO)),
        ('Annotated[Repo | Other, "x"]', ("ambiguous", (OTHER, REPO))),
        ('Annotated[Repo, "x"] | Other', ("ambiguous", (OTHER, REPO))),
        ('Union[Annotated[Repo, "x"], "None"]', ("local", REPO)),
    ],
)
def test_annotated_declares_the_type_it_holds(declared: str, expected: tuple[str, str | tuple[str, ...]]) -> None:
    """`Annotated[T, ...]` declares `T` (PEP 593; `typing.get_type_hints` gives `T`), so a parameter declared so is
    read as one declared `T` is, a union inside or around it among them; 0.5.1 read it as of no class."""
    g = graph({"m.py": f"{MODELS}def use(r: {declared}):\n    r.save()\n"})
    assert reached(g, "r.save") == expected


def test_annotated_is_read_wherever_a_declared_type_is() -> None:
    """A container's element (`list[Annotated[T, ...]]`, `Annotated[list[T], ...]`), a return, an attribute declared in
    the class body and a fixture's declared value are read past `Annotated` too; `Annotated[T]` alone raises TypeError
    as it is evaluated (CPython 3.14), so it declares nothing."""
    code = (
        'def items(rs: list[Annotated[Repo, "x"]], ts: Annotated[list[Repo], "x"]):\n'
        "    for r in rs:\n        r.save()\n    for t in ts:\n        t.save()\n\n\n"
        'def make() -> Annotated[Repo, "x"]:\n    return Repo()\n\n\n'
        'class S:\n    held: Annotated[Repo, "x"]\n\n'
        "    def go(self):\n        self.held.save()\n        make().save()\n\n\n"
        "def alone(s: Annotated[Repo]):\n    s.save()\n"
    )
    files = {
        "m.py": MODELS + code,
        "tests/conftest.py": "import pytest\nfrom m import Repo\nfrom typing import Annotated, Iterator\n\n\n"
        '@pytest.fixture\ndef repo() -> Annotated[Iterator[Repo], "x"]:\n    yield Repo()\n',
        "tests/test_m.py": "def test_save(repo):\n    repo.save()\n",
    }
    g = graph(files)
    found = [reached(g, name) for name in ("r.save", "t.save", "self.held.save", "make().save", "s.save")]
    assert found == [("local", REPO)] * 4 + [("unresolved", "")]
    assert reached(g, "repo.save", "tests/test_m.py") == ("local", REPO)


ALIASES = {
    "a class's name": "Alias = Repo",
    "Annotated": 'Alias = Annotated[Repo, "dep"]',
    "TypeAlias": "Alias: TypeAlias = Repo",
    "a type statement": "type Alias = Repo",
    "Optional": "Alias = Optional[Repo]",
    "a type statement of one class or None": "type Alias = Repo | None",
}
#: Whether CPython 3.14 calls the alias, making the class's object, and passes its members on: the class's own name,
#: and typing's `Annotated` alias, do; a `type` statement and a union (`Optional`) raise TypeError and AttributeError.
CALLED = {"a class's name": True, "Annotated": True, "TypeAlias": True}


@pytest.mark.parametrize("form", ALIASES)
def test_a_type_alias_declares_its_class(form: str) -> None:
    """A type alias bound once at a module's top reads as its class where it annotates, here or through an import, as
    a type checker reads it (`typing.get_type_hints` gives the class but for a `type` statement's alias, which it
    keeps); 0.5.1 read a parameter declared so as of no class."""
    files = {
        "m.py": f"{MODELS}{ALIASES[form]}\n\n\ndef use(r: Alias):\n    r.save()\n",
        "n.py": "from m import Alias\n\n\ndef use(r: Alias):\n    r.save()\n",
    }
    g = graph(files)
    assert (reached(g, "r.save"), reached(g, "r.save", "n.py")) == (("local", REPO), ("local", REPO))
    assert {one.on for one in g.uses if one.name == "r.save"} == {"object"}


@pytest.mark.parametrize("form", ALIASES)
def test_a_call_of_a_type_alias_makes_its_class_s_object_where_python_calls_it(form: str) -> None:
    """`Alias()` makes the class's object, and `Alias.save` is the class's own (CPython 3.14), where the alias is the
    class's name or typing's `Annotated` alias of it, so its call is a call of the class (the owner's approval of
    2026-12-17); a `type` statement's alias and a union raise TypeError when called and AttributeError for a member,
    so their calls read no class, as before, though each declares the class: the call reaches the alias's variable."""
    code = (
        f"{MODELS}{ALIASES[form]}\n\n\ndef use(r: Repo, declared: Alias):\n    declared.save()\n    Alias().save()\n"
        "    made = Alias()\n    made.save()\n    Alias.save(r)\n"
    )
    g = graph({"m.py": code})
    called = CALLED.get(form, False)
    expected = ("local", REPO) if called else ("unresolved", "")
    assert reached(g, "declared.save") == ("local", REPO)
    assert [reached(g, name) for name in ("Alias().save", "made.save", "Alias.save")] == [expected] * 3
    assert {(one.status, one.symbol) for one in g.uses if (one.name, one.kind) == ("Alias", "call")} == {
        ("local", "m.py::Repo" if called else "m.py::Alias")
    }
    assert [(one.name, one.line) for one in g.callers("m.py::Repo")] == (
        [("Alias", 22), ("Alias", 23)] if called else []
    )
    assert [one.on for one in g.uses if one.name == "Alias.save" and one.kind == "call"] == ["class" if called else ""]


ALIAS_CALLS = {
    "m.py": "from json import JSONDecoder\nfrom typing import Annotated\n\n\n"
    "class Repo:\n    def __init__(self, a=1):\n        self.a = a\n\n\n"
    'Alias = Repo\nDep = Annotated[Repo, "x"]\nB = Alias\ntype Kind = Repo\nUni = Repo | None\n'
    "Decoder = JSONDecoder\n\n\n"
    "def use():\n    Repo()\n    Alias(a=2)\n    Dep()\n    B()\n    Kind()\n    Uni()\n    Decoder()\n"
    "    JSONDecoder()\n",
    "n.py": "from m import Alias\nimport m\n\n\ndef far():\n    Alias()\n    m.B()\n",
}


def test_a_call_through_a_type_alias_is_a_call_of_the_class() -> None:
    """`Alias()` gives the records `Alias.save()` gives (the owner's approval of 2026-12-17, the shape put to
    adk-review): a `read` of the alias's variable, the definition passed by the name written up to it, and the call
    reaching the class as `Repo()`'s does, with `Repo()`'s `on` and the call's arguments; so `callers` of the class
    and of its `__init__` list it, and its caller's `callees` the class; through a chain, `Annotated` and an import
    too. An alias of a class outside is read as a direct call of the class is, `external`, beside the read, as
    `Alias.m()` is. A `type` statement's or a union's call is one call reaching the variable, as before. Checked under
    CPython 3.14: `Alias(a=2).a == 2`, `Dep()`, `B()` and `Decoder()` make the class's object, and `Kind()` and
    `Uni()` raise TypeError."""
    g = graph(ALIAS_CALLS)
    found = {
        (one.path, one.name, one.kind): (one.status, one.symbol, one.on, one.arguments)
        for one in g.uses
        if one.user in ("use", "far") and one.kind in ("call", "read")
    }
    repo = ("local", "m.py::Repo", "", ())
    assert found == {
        ("m.py", "Repo", "call"): repo,
        ("m.py", "Alias", "call"): ("local", "m.py::Repo", "", ("a",)),
        ("m.py", "Alias", "read"): ("local", "m.py::Alias", "", ()),
        ("m.py", "Dep", "call"): repo,
        ("m.py", "Dep", "read"): ("local", "m.py::Dep", "", ()),
        ("m.py", "B", "call"): repo,
        ("m.py", "B", "read"): ("local", "m.py::B", "", ()),
        ("m.py", "Kind", "call"): ("local", "m.py::Kind", "", ()),
        ("m.py", "Uni", "call"): ("local", "m.py::Uni", "", ()),
        ("m.py", "Decoder", "call"): ("external", "", "", ()),
        ("m.py", "Decoder", "read"): ("local", "m.py::Decoder", "", ()),
        ("m.py", "JSONDecoder", "call"): ("external", "", "", ()),
        ("n.py", "Alias", "call"): repo,
        ("n.py", "Alias", "read"): ("local", "m.py::Alias", "", ()),
        ("n.py", "m.B", "call"): repo,
        ("n.py", "m.B", "read"): ("local", "m.py::B", "", ()),
    }
    callers = [(one.user, one.name) for one in g.callers("m.py::Repo")]
    assert callers == [
        ("use", "Repo"),
        ("use", "Alias"),
        ("use", "Dep"),
        ("use", "B"),
        ("far", "Alias"),
        ("far", "m.B"),
    ]
    assert [(one.user, one.name) for one in g.callers("m.py::Repo.__init__")] == callers
    assert [one.name for one in g.callees("m.py::use") if one.symbol == "m.py::Repo"] == ["Repo", "Alias", "Dep", "B"]
    assert "m.py::use" in g.used_by("m.py::Alias")


def test_a_decorator_through_a_type_alias_is_read_as_a_call_of_it() -> None:
    """A decorator is a call (`model._CALLS`): `@Alias` calls the class with the function, as `@Repo` does (CPython
    3.14), so it is among the class's callers, the alias's variable read beside it; `@cache` of `cache =
    functools.cache` is read as `@functools.cache` is, outside, beside the read. The definitions each decorates are
    signed as before: none but the one `functools.cache` decorates by its own name (sign.py reads the name)."""
    g = graph(
        {
            "m.py": "import functools\n\n\nclass Repo:\n    def __init__(self, f):\n        self.f = f\n\n\n"
            "Alias = Repo\ncache = functools.cache\n\n\n@Alias\ndef wrapped():\n    pass\n\n\n"
            "@cache\ndef cached(a):\n    pass\n\n\n@functools.cache\ndef straight(a):\n    pass\n"
        }
    )
    decorated = ("cached", "straight", "wrapped")
    found = [(one.user, one.kind, one.status, one.symbol) for one in g.uses if one.user in decorated]
    assert found == [
        ("cached", "decorator", "external", ""),
        ("cached", "read", "local", "m.py::cache"),
        ("straight", "decorator", "external", ""),
        ("wrapped", "decorator", "local", "m.py::Repo"),
        ("wrapped", "read", "local", "m.py::Alias"),
    ]
    assert [one.user for one in g.callers("m.py::Repo")] == ["wrapped"]
    assert [(one.qualname, one.signed) for one in g.symbols if one.kind == "function"] == [
        ("cached", False),
        ("straight", True),
        ("wrapped", False),
    ]


def test_a_change_reads_a_call_through_a_type_alias_as_a_call_of_the_class() -> None:
    """`diff` checks `Alias(a=1)` against the class's made signature as it checks `Repo(a=1)` (CPython 3.14: TypeError,
    unexpected keyword argument 'a', once `__init__` takes `b`); finds nothing broken where the alias names the class
    renamed and its call is unchanged (CPython 3.14 runs it), and the call broken where the alias is removed (its read,
    paired with the head's call, lost the variable: ImportError); and `impact` of a changed `__init__` reaches the
    alias's caller."""
    files = {
        "m.py": "class Repo:\n    def __init__(self, a=1):\n        self.a = a\n\n\nAlias = Repo\n",
        "u.py": "from m import Alias\n\n\ndef run():\n    return Alias(a=1)\n",
    }
    taking_b = files["m.py"].replace("a=1):\n        self.a = a", "b=1):\n        self.b = b")
    delta = diff(graph(files), graph({**files, "m.py": taking_b}))
    misfits = [(one.use.user, one.use.name, one.symbol, one.why, one.name) for one in delta.misfits]
    assert misfits == [("run", "Alias", "m.py::Repo.__init__", "unknown keyword", "a")]
    renamed = files["m.py"].replace("Repo", "Store")
    delta = diff(graph(files), graph({**files, "m.py": renamed}))
    assert (delta.broken_uses, delta.broken_imports, delta.ambiguous, delta.possibly_broken) == ((), (), (), ())
    delta = diff(graph(files), graph({**files, "m.py": files["m.py"].replace("Alias = Repo\n", "")}))
    assert [(one.head.name, one.head.kind, one.lost) for one in delta.broken_uses] == [("Alias", "call", "m.py::Alias")]
    base, head = graph(files), graph({**files, "m.py": files["m.py"].replace("self.a = a", "self.a = a + 1")})
    found = impact(base, head, {"m.py": Changed(base=((3, 3),), head=((3, 3),))})
    assert [one.definition for one in found.users] == ["u.py::run"]


@pytest.mark.parametrize(
    "union",
    [
        "Alias = Repo | Other",
        "Alias = Union[Repo, Other]",
        "type Alias = Repo | Other",
        'Alias = Annotated[Repo | Other, "x"]',
    ],
)
def test_a_type_alias_of_a_union_declares_each_class(union: str) -> None:
    """An alias of a union reads as the union declared in its place: the object is of each class (adk-review, amb
    #1294), the call ambiguous between their members, a container's element so declared too; a call of the alias raises
    TypeError (CPython 3.14), and an attribute or a return declared so is of no one class, as one declared `Repo |
    Other` is."""
    code = (
        f"{MODELS}{union}\n\n\ndef use(r: Alias, rs: list[Alias]):\n    r.save()\n    Alias().save()\n"
        "    for one in rs:\n        one.save()\n    make().save()\n\n\ndef make() -> Alias:\n    return Repo()\n\n\n"
        "class S:\n    held: Alias\n\n    def go(self):\n        self.held.save()\n"
    )
    g = graph({"m.py": code})
    assert (reached(g, "r.save"), reached(g, "one.save")) == (
        ("ambiguous", (OTHER, REPO)),
        ("ambiguous", (OTHER, REPO)),
    )
    unread = [reached(g, name) for name in ("Alias().save", "self.held.save", "make().save")]
    assert unread == [("unresolved", "")] * 3


@pytest.mark.parametrize(
    "other",
    [
        "Alias = Repo\nAlias = Other",
        "import sys\nif sys.maxsize:\n    Alias = Repo",
        "from os import *\nAlias = Repo",
        "Alias = Repo\n\n\ndef bind():\n    global Alias\n    Alias = Other",
        "Alias = list[Repo]",
        "Alias = type[Repo]",
        "Alias = dict",
        'Alias = "Repo"',
        "type Alias[T] = list[T]",
        "Alias = Repo()",
        "def Make():\n    return Repo()\n\n\nAlias = Make",
        "First = Repo\nFirst = Other\nAlias = First",
        "Alias = Loop\nLoop = Alias",
        "Made = Repo()\nAlias = Made.save",
    ],
    ids=[
        "bound twice",
        "under a condition",
        "beside a star import",
        "bound again by a function's global",
        "a subscripted generic",
        "the class itself",
        "a builtin container",
        "a string",
        "a type statement with a type parameter",
        "an object",
        "a function",
        "an alias of a name bound twice",
        "a cycle",
        "a variable's value's member",
    ],
)
def test_a_name_bound_otherwise_than_as_a_type_alias_is_read_as_before(other: str) -> None:
    """An alias is read only where its name is bound once at the module's top, under no condition, with no star import
    or `global` that may bind it again, to one class's dotted name past `Annotated`, or a union `_union` reads: any
    other is read as before, its object of no class known; at each step of a chain too, and a chain that comes back to
    itself names none (CPython 3.14 raises NameError at its first line). The alias in n.py beside it is read."""
    files = {
        "m.py": f"{MODELS}{other}\n\n\ndef use(r: Alias):\n    r.save()\n",
        "n.py": "class Mine:\n    def save(self):\n        return 4\n\n\nGood = Mine\n\n\n"
        "def use(r: Good):\n    r.save()\n",
    }
    g = graph(files)
    assert (reached(g, "r.save"), reached(g, "r.save", "n.py")) == (("unresolved", ""), ("local", "n.py::Mine.save"))


def test_a_value_a_type_alias_declares_or_makes_is_of_its_class() -> None:
    """An attribute declared by an alias or set to its call's object, a function's declared return and a fixture's
    value are of the alias's class, as one declared or made by the class itself is."""
    code = (
        'Alias = Annotated[Repo, "dep"]\n\n\nclass S:\n    held: Alias\n\n    def __init__(self):\n'
        "        self.made = Alias()\n\n    def go(self):\n        self.held.save()\n        self.made.save()\n"
        "        make().save()\n\n\ndef make() -> Alias:\n    return Repo()\n"
    )
    files = {
        "m.py": MODELS + code,
        "tests/conftest.py": "import pytest\nfrom m import Alias, Repo\n\n\n"
        "@pytest.fixture\ndef repo() -> Alias:\n    return Repo()\n",
        "tests/test_m.py": "def test_save(repo):\n    repo.save()\n",
    }
    g = graph(files)
    assert [reached(g, name) for name in ("self.held.save", "self.made.save", "make().save")] == [("local", REPO)] * 3
    assert reached(g, "repo.save", "tests/test_m.py") == ("local", REPO)


CHAINS = (
    'Alias = Repo\nB = Alias\nC = B\nDepB = Annotated[Alias, "y"]\nTyped: TypeAlias = C\ntype Kind = C\n'
    "Uni = Alias | Other\nPair = Repo | Other\nSame = Pair\n"
)


def test_a_chain_of_type_aliases_is_read_to_its_class() -> None:
    """An alias of an alias, as deep as the code goes, is read as the alias it names is, each step bound as a one-step
    alias is (the owner's approval of 2026-12-17), here or through an import, a union's or `Annotated`'s part too; each
    checked under CPython 3.14: `C()`, `DepB()` and `Typed()` make a `Repo`, `C.save is Repo.save`, a function
    returning `C` returns `Repo`, and `typing` reads `c: C` as `Repo`; `Kind()` (a `type` statement) and `Same()` (a
    union) raise TypeError, each still declaring its class or classes."""
    code = (
        f"{MODELS}{CHAINS}\n\ndef use(r: Repo, c: C, d: DepB, t: Typed, k: Kind, u: Uni, s: Same):\n"
        "    c.save()\n    d.save()\n    t.save()\n    k.save()\n    u.save()\n    s.save()\n"
        "    C().save()\n    DepB().save()\n    Typed().save()\n    Kind().save()\n    Same().save()\n    C.save(r)\n"
        "    kind().save(r)\n\n\ndef kind():\n    return C\n"
    )
    files = {
        "m.py": code,
        "n.py": "from m import C\nimport m\n\nD = C\nE = m.B\n\n\ndef use(r: D, e: E):\n    r.save()\n    e.save()\n",
    }
    g = graph(files)
    declared = [reached(g, name) for name in ("c.save", "d.save", "t.save", "k.save", "u.save", "s.save")]
    assert declared == [("local", REPO)] * 4 + [("ambiguous", (OTHER, REPO))] * 2
    made = [reached(g, name) for name in ("C().save", "DepB().save", "Typed().save", "Kind().save", "Same().save")]
    assert made == [("local", REPO)] * 3 + [("unresolved", "")] * 2
    assert (reached(g, "C.save"), reached(g, "kind().save")) == (("local", REPO), ("local", REPO))
    assert [one.on for one in g.uses if one.name in ("C.save", "kind().save") and one.kind == "call"] == ["class"] * 2
    assert (reached(g, "r.save", "n.py"), reached(g, "e.save", "n.py")) == (("local", REPO), ("local", REPO))


def test_chains_of_aliases_build_in_time_and_an_alias_s_member_is_not_read() -> None:
    """A chain of thousands of aliases is read to its class with an explicit stack, never by recursion (no recursion
    over input); an alias of an alias's member is not read, a limit, named: a variable's value's member is not read
    where an alias is (`_Uses.naming`)."""
    for written, last in (("A{0} = A{1}", ("local", REPO)), ("A{0} = A{1}.x", ("unresolved", ""))):
        lines = [MODELS, "A0 = Repo\n", *(written.format(at, at - 1) + "\n" for at in range(1, 3000))]
        lines += ["\n\ndef use(r: A0, s: A2999):\n    r.save()\n    s.save()\n    A2999().save()\n"]
        started = time.perf_counter()
        g = graph({"m.py": "".join(lines)})
        assert time.perf_counter() - started < 5.0
        assert (reached(g, "r.save"), reached(g, "s.save"), reached(g, "A2999().save")) == (("local", REPO), last, last)
