"""Python's own receivers (codegraph 0.5.0, the owner's approval of 2026-12-15, adk-review's yes on the shape in amb
#1257-#1262): a member of a value Python's own type holds is no use, never `external`; any other builtin's result is
of no class known, its member's call kept, unresolved, by its name as written."""

from __future__ import annotations

import pytest
from conftest import graph

JOB = "class Job:\n    def run(self):\n        pass\n"


def calls(code: str, user: str = "f") -> list[tuple[str, str]]:
    """Each call of a member in `user`'s code, by its name and status."""
    g = graph({"m.py": JOB + code})
    return sorted(
        (one.name, one.status) for one in g.uses if one.user == user and one.kind == "call" and "." in one.name
    )


def test_a_builtin_function_s_result_is_of_no_class_known() -> None:
    """`next(it)`, `getattr(o, "a")`, `max(items)` and `type(o)` may give an object of a class here (CPython 3.14:
    `next(iter([Job()])).run()` runs `Job.run`), and an object declared `object` or `type` may be any: a member's call
    on one is kept, unresolved, a lead of `possible_callers`, never dropped as Python's own (0.4.1 dropped them)."""
    code = (
        "def f(it, o, items, a: object, k: type):\n    x = next(it)\n    x.run()\n    y = getattr(o, 'a')\n"
        "    y.run()\n    z = max(items)\n    z.run()\n    t = type(o)\n    t.run(o)\n    a.run()\n    k.run(o)\n"
    )
    assert calls(code) == [(name, "unresolved") for name in ("a.run", "k.run", "t.run", "x.run", "y.run", "z.run")]
    g = graph({"m.py": JOB + code})
    assert len(g.possible_callers("m.py::Job.run")) == 6


def test_a_builtin_function_whose_result_python_documents_as_its_own_gives_no_use() -> None:
    """`open()` gives an `io` object, `sorted()` a new list, `vars(o)` an object's `__dict__` (CPython 3.14's documented
    results): Python's own, no use, as today, and so does a classmethod of a builtin type (`dict.fromkeys`)."""
    code = (
        "def f(p, items):\n    h = open(p)\n    h.read()\n    s = sorted(items)\n    s.index(1)\n"
        "    d = dict.fromkeys(items)\n    d.get(1)\n    with open(p) as w:\n        w.read()\n"
        "    v = vars(p)\n    v.items()\n"
    )
    assert calls(code) == []


def uses_of(files: dict[str, str], user: str, *, dotted: bool = True) -> list[tuple[str, str, str]]:
    """Each use in `user`'s code, of a member where `dotted`, by its name, kind and status, sorted."""
    g = graph(files)
    return sorted(
        (one.name, one.kind, one.status) for one in g.uses if one.user == user and ("." in one.name or not dotted)
    )


@pytest.mark.parametrize(
    "value",
    [
        *("[]", "[1, 2]", "{}", "{1: 2}", "{1}", "[x for x in n]", "{x: x for x in n}", "{x for x in n}", "'a'"),
        *("b'a'", "f'{n}'", "(1, 2)", "list()", "dict()", "set()", "tuple()", "frozenset()", "str()", "dict(n)"),
        "list(n)",
    ],
)
def test_a_member_of_a_literal_a_display_or_a_builtin_container_made_is_python_s_own(value: str) -> None:
    """A literal, a display or a comprehension holds an object of Python's own type exactly, whatever the module
    binds `list` to, and a builtin container's constructor gives one exactly, with or without an argument (CPython
    3.14: `dict(x)` is a new dict): its member is no use, never a call resolved nowhere."""
    code = f"def f(n):\n    x = {value}\n    x.index(1)\n    x.get\n"
    assert uses_of({"m.py": code}, "f") == []


def test_a_literal_is_python_s_own_whatever_the_module_binds_its_type_s_name_to() -> None:
    """`[]` is a list whatever `list` is bound to; `list()` calls the module's own `list` where it defines one."""
    code = (
        "class list:\n    def index(self, n):\n        pass\n"
        "def f():\n    x = []\n    x.index(1)\n    y = list()\n    y.index(1)\n"
    )
    assert uses_of({"m.py": code}, "f") == [("y.index", "call", "local")]


CI = "class Plain(dict):\n    pass\nclass CaseInsensitiveDict(Plain):\n    def get(self, key):\n        return 1\n"


@pytest.mark.parametrize("declared", ["dict", "dict[str, str]", "Optional[dict]", "'dict[str, str]'"])
def test_a_declared_builtin_whose_subclass_here_defines_the_member_keeps_its_call(declared: str) -> None:
    """adk-review's rule (amb #1258): where a class here subclasses the builtin a value is declared (by its bases, on
    up) and defines the member called, the object may be it (CPython 3.14: `f(CaseInsensitiveDict())` runs its `get`),
    so the call stays as it was, unresolved, a lead; a member no such class defines is Python's own, no use. A literal
    or a constructor's object is exactly the builtin's, never the subclass's."""
    code = (
        f"from typing import Optional\n{CI}def f(d: {declared}):\n    d.get('a')\n    d.keys()\n"
        "    e = {}\n    e.get('a')\n    g = dict()\n    g.get('a')\n"
    )
    assert uses_of({"m.py": code}, "f") == [("d.get", "call", "unresolved")]


def test_a_declared_builtin_with_no_subclass_here_defining_the_member_is_python_s_own() -> None:
    """With no class here subclassing `dict`, or none defining the member, a declared dict's call is no use."""
    code = "class Other:\n    def get(self):\n        pass\ndef f(d: dict, e: dict[str, int], s: str):\n"
    code += "    d.get(1)\n    e.get(1)\n    s.upper()\n"
    assert uses_of({"m.py": code}, "f") == []


def test_an_attribute_every_assignment_gives_python_s_own_type_is_python_s_own() -> None:
    """`self.items = []` in one method and `self.items = list(x)` in another: each read of `self.items` reads the
    attribute, and its member's call is no use; an assignment of another class's object anywhere in the classes
    leaves it unknown, a call resolved nowhere, as before."""
    code = (
        "class Holder:\n    def __init__(self):\n        self.items = []\n        self.names: dict[str, int] = {}\n"
        "    def reset(self, x):\n        self.items = list(x)\n    def run(self):\n        self.items.append(1)\n"
        "        self.names.get('a')\n"
        "class Mixed:\n    def __init__(self, other):\n        self.items = []\n        self.other = other\n"
        "    def swap(self, x):\n        self.items = x\n    def run(self):\n        self.items.append(1)\n"
    )
    assert uses_of({"m.py": code}, "Holder.run") == [("self.items", "read", "local"), ("self.names", "read", "local")]
    assert ("self.items.append", "call", "unresolved") in uses_of({"m.py": code}, "Mixed.run")


def test_a_pattern_the_standard_library_s_re_compiles_or_matches_is_python_s_own() -> None:
    """`re.Pattern` and `re.Match` are final types (CPython 3.14: "type 're.Pattern' is not an acceptable base
    type"): a member of what `re.compile`, `re.match`, `re.search` and `re.fullmatch` give is no use, never outside;
    where a file here answers `import re`, it is that file's function, read as any."""
    code = (
        "import re\nfrom re import compile\ndef f(s):\n    p = re.compile('a')\n    p.match(s)\n"
        "    q = re.match('a', s)\n    q.group(0)\n    compile('b').search(s)\n    re.fullmatch('a', s).span()\n"
    )
    assert uses_of({"m.py": code}, "f") == [
        ("re.compile", "call", "external"),
        ("re.fullmatch", "call", "external"),
        ("re.match", "call", "external"),
    ]


@pytest.mark.parametrize("declared", ["bytes", "dict[str, int]", "Optional[str]"])
def test_a_function_declared_to_return_a_builtin_gives_python_s_own(declared: str) -> None:
    """`def make() -> bytes`: `make().decode()` and `r = make(); r.decode()` are no use, as a declared builtin is."""
    code = (
        f"from typing import Optional\ndef make() -> {declared}:\n    return None\n"
        "def f():\n    make().decode()\n    r = make()\n    r.decode()\n"
    )
    assert uses_of({"m.py": code}, "f") == []


def test_a_module_s_name_declared_or_made_python_s_own_once_at_its_top_is_python_s_own() -> None:
    """A module's name a builtin's declaration, a literal or a builtin container's constructor binds once at its
    top, under no condition, as Graphify guards a module's object (item 1): its member's call is no use, in the
    module's code and a function's; bound twice, it is unknown, as before."""
    code = (
        "NAMES: list[str] = []\nPLAIN = []\nTABLE = dict()\nTWICE = []\nTWICE = None\n"
        "def f():\n    NAMES.append('a')\n    PLAIN.append('a')\n    TABLE.get('a')\n    TWICE.append('a')\n"
        "PLAIN.append('b')\n"
    )
    assert uses_of({"m.py": code}, "f", dotted=False) == [
        ("NAMES", "read", "local"),
        ("PLAIN", "read", "local"),
        ("TABLE", "read", "local"),
        ("TWICE.append", "call", "unresolved"),
        ("TWICE.append", "read", "local"),
    ]
    assert uses_of({"m.py": code}, "", dotted=False) == [("PLAIN", "read", "local")]


def test_what_is_never_python_s_own() -> None:
    """Never a logger, which `logging.setLoggerClass` may make a class here's; never an object declared `Mapping`,
    `Iterable` or `Sequence`, which a class here may implement; never a value a function outside returns."""
    code = (
        "import logging\nfrom typing import Mapping, Sequence\nimport json\n"
        "def f(m: Mapping, s: Sequence):\n    log = logging.getLogger()\n    log.info('a')\n    m.get(1)\n"
        "    s.index(1)\n    d = json.loads('{}')\n    d.get(1)\n"
    )
    assert uses_of({"m.py": code}, "f") == [
        ("d.get", "call", "external"),
        ("json.loads", "call", "external"),
        ("log.info", "call", "external"),
        ("logging.getLogger", "call", "external"),
        ("m.get", "call", "external"),
        ("s.index", "call", "external"),
    ]


def test_a_str_made_of_a_value_is_guarded_as_a_declared_builtin() -> None:
    """`str(x)` may give a subclass's object, what `x.__str__` returns (CPython 3.14): read as a declared `str`, no use
    unless a class here subclasses `str` and defines the member, its call then kept, unresolved; `str()` is read so too,
    the call's arguments not being kept with its binding, a call kept where it need not be. `dict(x)` is exactly a
    dict whatever its argument."""
    loud = "class Loud(str):\n    def upper(self):\n        return self\n"
    loud += "class Big(dict):\n    def get(self):\n        pass\n"
    code = "def f(n):\n    o = str(n)\n    o.upper()\n    o.lower()\n    e = str()\n    e.upper()\n"
    code += "    d = dict(n)\n    d.get(1)\n"
    assert uses_of({"m.py": code}, "f") == []
    assert uses_of({"m.py": loud + code}, "f") == [("e.upper", "call", "unresolved"), ("o.upper", "call", "unresolved")]


def test_a_guarded_member_read_not_called_is_no_use() -> None:
    """Where a class here below `dict` defines `pop`, a module's declared dict's `pop` called stays unresolved, and read
    (handed to `addCleanup`) is no use, as a declared dict's member read always was; the name is read either way."""
    files = {
        "lib.py": "REGISTRY: dict[str, int] = {}\nclass Popper(dict):\n    def pop(self, k):\n        pass\n",
        "t.py": "import lib\ndef test_it(held):\n    held.append(lib.REGISTRY.pop)\n    lib.REGISTRY.pop('a')\n",
    }
    g = graph(files)
    assert sorted((one.line, one.name, one.kind, one.status) for one in g.uses if one.name.startswith("lib.")) == [
        (3, "lib.REGISTRY", "read", "local"),
        (4, "lib.REGISTRY", "read", "local"),
        (4, "lib.REGISTRY.pop", "call", "unresolved"),
    ]


def test_what_a_member_of_python_s_own_object_returns_is_of_no_class_known() -> None:
    """`self.jobs.get(name)` is a call of Python's own, no use, and what it returns may be an object of a class here
    (CPython 3.14: a `dict[str, Job]`'s value is a `Job`): a call on it stays as it was, unresolved, a lead; and a
    definition the object's class is read through (`self.code` of `stripped = self.code.rstrip()`) is read where the
    object is made, never again at a use of it."""
    code = (
        "class Parser:\n    def __init__(self, code: str, jobs: dict[str, Job]):\n        self.code = code\n"
        "        self.jobs = jobs\n    def parse(self, name):\n        stripped = self.code.rstrip()\n"
        "        stripped.endswith('a')\n        x = self.jobs.get(name)\n        x.run()\n"
        "        self.jobs.get(name).run()\n"
    )
    g = graph({"m.py": JOB + code})
    assert sorted((one.line, one.name, one.kind, one.status) for one in g.uses if one.user == "Parser.parse") == [
        (9, "self.code", "read", "local"),
        (10, "stripped.endswith", "call", "unresolved"),
        (11, "self.jobs", "read", "local"),
        (12, "x.run", "call", "unresolved"),
        (13, "self.jobs", "read", "local"),
        (13, "self.jobs.get().run", "call", "unresolved"),
    ]


def test_a_definition_an_object_s_class_is_read_through_is_read_where_the_object_is_made() -> None:
    """`x = self.repo.make()`, `make` declaring `-> Job`: the line that makes `x` reads `self.repo`; `x.run()` calls
    `Job.run` and reads nothing else (item 1 read `self.repo` again at each use of `x`, named `x`: 721 such reads over
    the standard library, site-packages and five repositories)."""
    code = (
        "class Repo:\n    def make(self) -> Job:\n        return Job()\n"
        "class Holder:\n    def __init__(self):\n        self.repo = Repo()\n"
        "    def go(self):\n        x = self.repo.make()\n        x.run()\n"
    )
    g = graph({"m.py": JOB + code})
    assert sorted((one.line, one.name, one.kind, one.symbol) for one in g.uses if one.user == "Holder.go") == [
        (11, "self.repo", "read", "m.py::Holder.repo"),
        (11, "self.repo.make", "call", "m.py::Repo.make"),
        (12, "x.run", "call", "m.py::Job.run"),
    ]


SOURCE = "def count(d: dict[str, int]):\n    return d.items()\n"
SLOW = "class SlowDict(dict):\n    def items(self):\n        return []\n"


def items_call(files: dict[str, str]) -> list[str]:
    """The status of `d.items()` in `count`, or nothing where it is no use."""
    return [one.status for one in graph(files).uses if one.name == "d.items" and one.kind == "call"]


def test_a_test_file_s_subclass_of_a_builtin_counts_only_where_a_way_leads_its_object_to_the_call() -> None:
    """A test file's `SlowDict(dict)` that defines `items`, in a test function as codegraph's own test_concurrency.py
    holds one, may run for `d.items()` only where its object can reach the call: where one file reaches both the
    call's file and the test's, by imports and fixture requests, as a test's override is weighed for a dispatching
    call (`model._Ways`, `Graph._may_run`). Reaching none, the call is Python's own, no use; reaching the source, by
    an import or a fixture conftest.py makes of it, it stays unresolved (CPython 3.14: `count(SlowDict())` runs
    `SlowDict.items`). A source file's subclass counts everywhere, as before."""
    local = "def test_slow():\n    class SlowDict(dict):\n        def items(self):\n            return []\n"
    alone = {"app/core.py": SOURCE, "tests/test_slow.py": local}
    assert items_call(alone) == []
    used = f"from app.core import count\n{SLOW}def test_slow():\n    count(SlowDict())\n"
    imported = {**alone, "tests/test_slow.py": used}
    assert items_call(imported) == ["unresolved"]
    by_fixture = {
        **alone,
        "tests/conftest.py": "import pytest\nfrom app import core\n@pytest.fixture\ndef counter():\n    return core\n",
        "tests/test_slow.py": f"{SLOW}def test_slow(counter):\n    counter.count(SlowDict())\n",
    }
    assert items_call(by_fixture) == ["unresolved"]
    assert items_call({"app/core.py": SOURCE, "app/slow.py": SLOW}) == ["unresolved"]


def test_a_call_a_test_file_s_subclass_guards_keeps_its_arguments_and_last_line() -> None:
    """SCHEMA 4 (codegraph 0.5.0): the call kept unresolved where a way leads the test's subclass to it holds its
    arguments and last line, as every call does."""
    source = "def count(d: dict[str, int]):\n    return d.items(\n        1, key=2)\n"
    used = f"from app.core import count\n{SLOW}def test_slow():\n    count(SlowDict())\n"
    held = [one for one in graph({"app/core.py": source, "tests/test_slow.py": used}).uses if one.name == "d.items"]
    assert [(one.status, one.arguments, one.line, one.last) for one in held] == [("unresolved", ("", "key"), 2, 3)]
