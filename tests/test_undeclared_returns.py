"""What a function at the module's top with no return annotation gives, and a fixture's value with none: the one class
every `return` (or a fixture's statement `yield`) gives by the rules a binding is read by (the owner's approval of
2026-12-17). Each layout was run under CPython 3.14, the fixtures under pytest 9.2 with `--fixtures-per-test`."""

from __future__ import annotations

import time

from conftest import graph

from codegraph import Graph, diff

MODELS = (
    "import functools\nimport importlib\n"
    "class Repo:\n    def save(self):\n        pass\n"
    "class Other:\n    def save(self):\n        pass\n"
    "PROVIDER = Repo()\n"
)
PKG = {"pkg/__init__.py": "", "pkg/mod.py": "def f():\n    pass\n"}


def reached(g: Graph, user: str) -> list[tuple[str, str]]:
    """Each call of `user` past a function's result, by its name, with what it reaches."""
    return [(one.name, one.symbol) for one in g.uses if one.user == user and one.kind == "call" and "()." in one.name]


def test_an_undeclared_function_s_call_gives_the_class_every_return_gives() -> None:
    """`make().save()` and `r = make(); r.save()` run `Repo.save` (CPython 3.14): every `return` gives a `Repo`, a
    constructor's object, a local's, a module's singleton (`return PROVIDER`) or another function's call; a `return` of
    None, a bare one or none at the end is none, as `Optional` is read. Two classes, or any value of no class read
    here, give none, as a declared union or a parameter would (at least: unresolved)."""
    g = graph(
        {
            "m.py": MODELS
            + "def make():\n    return Repo()\n"
            + "def maybe(flag):\n    if flag:\n        return None\n    if flag is None:\n        return\n"
            + "    return Repo()\n"
            + "def local():\n    made = Repo()\n    return made\n"
            + "def single():\n    return PROVIDER\n"
            + "def via():\n    return make()\n"
            + "def two(flag):\n    if flag:\n        return Repo()\n    return Other()\n"
            + "def given(x):\n    if x:\n        return x\n    return Repo()\n"
            + "def use():\n    r = make()\n    r.save()\n"
            + "    make().save()\n    maybe(0).save()\n    local().save()\n    single().save()\n    via().save()\n"
            + "    two(1).save()\n    given(1).save()\n"
        }
    )
    save = "m.py::Repo.save"
    assert [(one.name, one.symbol) for one in g.uses if one.user == "use" and one.name == "r.save"] == [
        ("r.save", save)
    ]
    assert reached(g, "use") == [
        ("make().save", save),
        ("maybe().save", save),
        ("local().save", save),
        ("single().save", save),
        ("via().save", save),
        ("two().save", ""),
        ("given().save", ""),
    ]


def test_an_undeclared_fixture_s_value_is_what_it_returns_or_each_statement_yield_gives() -> None:
    """pytest 9.2 passes `repo` the `Repo` the fixture returns, `prov` the module's singleton it yields, and `cli` the
    module `load` returns, `import_module` of a literal (adk-review's `cli` fixture, `load_command`'s); `sent`'s
    `yield` stands in an expression, which is not read, so its test's call stays unresolved (at least)."""
    g = graph(
        {
            **PKG,
            "m.py": MODELS + "def load():\n    module = importlib.import_module('pkg.mod')\n    return module\n",
            "tests/conftest.py": (
                "import pytest\nfrom m import PROVIDER, Repo, load\n"
                "@pytest.fixture\ndef repo():\n    return Repo()\n"
                "@pytest.fixture\ndef prov():\n    yield PROVIDER\n"
                "@pytest.fixture\ndef cli():\n    return load()\n"
                "@pytest.fixture\ndef sent():\n    got = yield Repo()\n"
            ),
            "tests/test_it.py": (
                "def test_it(repo, prov, cli, sent):\n    repo.save()\n    prov.save()\n    cli.f()\n    sent.save()\n"
            ),
        }
    )
    found = [(one.name, one.status, one.symbol) for one in g.uses if one.path == "tests/test_it.py" and "." in one.name]
    assert found == [
        ("repo.save", "local", "m.py::Repo.save"),
        ("prov.save", "local", "m.py::Repo.save"),
        ("cli.f", "local", "pkg/mod.py::f"),
        ("sent.save", "unresolved", ""),
    ]


def test_a_decorator_a_generator_a_coroutine_or_a_name_bound_again_gives_no_undeclared_return() -> None:
    """Guards (the owner's approval of 2026-12-17), each checked under CPython 3.14: `functools.cache`,
    `functools.lru_cache` and `staticmethod` leave what a function returns, any other decorator may not (`wrap` here
    returns an `Other`); a generator's call gives a generator and a coroutine's a coroutine, whatever they return; a
    name the module binds again may be another function by the time it is called."""
    g = graph(
        {
            "m.py": MODELS
            + "@functools.cache\ndef cached():\n    return Repo()\n"
            + "@functools.lru_cache(maxsize=None)\ndef lru():\n    return Repo()\n"
            + "def wrap(f):\n    return lambda: Other()\n"
            + "@wrap\ndef wrapped():\n    return Repo()\n"
            + "def gen():\n    yield Repo()\n    return Repo()\n"
            + "async def coro():\n    return Repo()\n"
            + "def again():\n    return Repo()\nagain = wrap(again)\n"
            + "def use():\n    cached().save()\n    lru().save()\n    wrapped().save()\n    gen().save()\n"
            + "    coro().save()\n    again().save()\n"
        }
    )
    assert reached(g, "use") == [
        ("cached().save", "m.py::Repo.save"),
        ("lru().save", "m.py::Repo.save"),
        ("wrapped().save", ""),
        ("gen().save", ""),
        ("coro().save", ""),
        ("again().save", ""),
    ]


def test_a_method_s_undeclared_return_is_not_read_a_limit() -> None:
    """A method's undeclared return is not read, `return self` among them: a subclass's override may return another
    (a limit, named; the owner's approval of 2026-12-17 leaves it to a later item). A function at the module's top
    beside it is read."""
    g = graph(
        {
            "m.py": MODELS
            + "class Holder:\n    def me(self):\n        return self\n    def fresh(self):\n        return Repo()\n"
            + "    def save(self):\n        pass\n"
            + "def top():\n    return Repo()\n"
            + "def use(h: Holder):\n    h.fresh().save()\n    h.me().save()\n    top().save()\n"
        }
    )
    assert reached(g, "use") == [("h.fresh().save", ""), ("h.me().save", ""), ("top().save", "m.py::Repo.save")]


def test_import_module_returned_is_the_module_a_literal_names_or_of_no_class_never_outside() -> None:
    """A function that returns `import_module` of a literal gives that module, called at once or bound first; one of a
    name that is no literal gives no class, never an object of a class outside (CPython 3.14 runs `pkg.mod.f` each
    time)."""
    g = graph(
        {
            **PKG,
            "m.py": MODELS
            + "def loaded():\n    return importlib.import_module('pkg.mod')\n"
            + "def bound():\n    module = importlib.import_module('pkg.mod')\n    return module\n"
            + "def named(name):\n    return importlib.import_module(name)\n"
            + "def use():\n    loaded().f()\n    bound().f()\n    named('pkg.mod').f()\n",
        }
    )
    found = [(one.name, one.status, one.symbol) for one in g.uses if one.user == "use" and "()." in one.name]
    assert found == [
        ("loaded().f", "local", "pkg/mod.py::f"),
        ("bound().f", "local", "pkg/mod.py::f"),
        ("named().f", "unresolved", ""),
    ]


def test_an_undeclared_return_of_a_class_or_its_type_alias_is_the_class_itself() -> None:
    """`return Repo`, a class here, and `return Alias`, a type alias of it, give the class itself, never its object,
    each checked under CPython 3.14: `kind().create()` runs `Repo.create`, looked up on the class. `return Alias()`
    makes the class's object, a parameter the alias declares is its object, and a `type` statement's call raises
    TypeError, so `stmt()` gives no class. A name reaching something outside the repository stays unread, as it may be
    a function (`return loads`, a limit, named); so does a name the module binds two ways."""
    g = graph(
        {
            "m.py": "from json import JSONDecoder, loads\n"
            "class Repo:\n    def save(self):\n        pass\n    @classmethod\n    def create(cls):\n        pass\n"
            "class Other:\n    def save(self):\n        pass\n"
            "Alias = Repo\ntype Kind = Repo\nTwice = Repo\nTwice = Other\n"
            "def made():\n    return Alias()\n"
            "def kind():\n    return Repo\n"
            "def kind_alias():\n    return Alias\n"
            "def typed(x: Alias):\n    return x\n"
            "def stmt():\n    return Kind()\n"
            "def outside():\n    return JSONDecoder\n"
            "def function():\n    return loads\n"
            "def twice():\n    return Twice\n"
            "def use():\n    made().save()\n    kind().create()\n    kind_alias().create()\n    typed(1).save()\n"
            "    stmt().save()\n    outside().decode()\n    function().get()\n    twice().create()\n"
        }
    )
    assert reached(g, "use") == [
        ("made().save", "m.py::Repo.save"),
        ("kind().create", "m.py::Repo.create"),
        ("kind_alias().create", "m.py::Repo.create"),
        ("typed().save", "m.py::Repo.save"),
        ("stmt().save", ""),
        ("outside().decode", ""),
        ("function().get", ""),
        ("twice().create", ""),
    ]
    on = {one.name: one.on for one in g.uses if one.user == "use" and one.kind == "call" and one.symbol}
    assert (on["kind().create"], on["kind_alias().create"], on["made().save"]) == ("class", "class", "object")


def test_a_returned_alias_of_a_name_outside_is_not_read_as_a_class_outside() -> None:
    """Review round 1 of 0.5.3: `L = loads; def through(): return L` read `through()` as the class outside `loads` is
    taken for (`through().get()` external), where `return loads` stays unread, as a name outside may be a function. A
    returned variable whose value is a class outside itself is not read either; an alias of a class here, and a
    module's object of a class outside (`return DECODER`, `DECODER = JSONDecoder()`), are read as before."""
    g = graph(
        {
            "m.py": "from json import JSONDecoder, loads\n"
            "class Repo:\n    @classmethod\n    def create(cls):\n        pass\n"
            "L = loads\nDec = JSONDecoder\nAlias = Repo\nDECODER = JSONDecoder()\n"
            "def through():\n    return L\n"
            "def through_alias():\n    return Dec\n"
            "def here():\n    return Alias\n"
            "def made():\n    return DECODER\n"
            "def use():\n    through().get()\n    through_alias().decode()\n    here().create()\n"
            "    made().decode()\n"
        }
    )
    found = [(one.name, one.status, one.symbol) for one in g.uses if one.user == "use" and "()." in one.name]
    assert found == [
        ("through().get", "unresolved", ""),
        ("through_alias().decode", "unresolved", ""),
        ("here().create", "local", "m.py::Repo.create"),
        ("made().decode", "external", ""),
    ]


def test_a_name_bound_only_under_type_checking_is_read_as_bound_a_limit() -> None:
    """A limit, named (review round 3 of 0.5.3): an import under `if TYPE_CHECKING:` never runs, so a function
    returning a name it alone binds raises NameError when called (CPython 3.14); the name is read as bound all the
    same, as every use reads it, a call, a member read and a function's returned class alike: `kind().create()`,
    `kind_alias().create()`, `single().create()` and `K()` read as with the import that runs. Review round 2's guard
    for the returned class alone read a star import or a function's `global` import that binds it at runtime as none,
    a class defined under `TYPE_CHECKING` as bound, and changed no record of the corpora (measured)."""
    repo = "class Repo:\n    @classmethod\n    def create(cls):\n        pass\nAlias = Repo\nREPO = Repo()\n"
    body = (
        "def kind():\n    return Repo\ndef kind_alias():\n    return Alias\ndef single():\n    return REPO\n"
        "K = kind()\n"
        "def go(r: Repo):\n    kind().create()\n    K()\n    kind_alias().create()\n    single().create()\n"
        "    r.create()\n    Repo.create()\n"
    )
    checking = "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from repo import Alias, REPO, Repo\n"
    found = {}
    for name, head in (("checking", checking), ("running", "from repo import Alias, REPO, Repo\n")):
        g = graph({"repo.py": repo, "m.py": head + body})
        found[name] = [(one.name, one.kind, one.symbol) for one in g.uses if one.user == "go" and one.kind == "call"]
    create = "repo.py::Repo.create"
    assert found["checking"] == found["running"]
    assert [one for one in found["checking"] if "." in one[0] or one[0] == "K"] == [
        ("kind().create", "call", create),
        ("K", "call", "repo.py::Repo"),
        ("kind_alias().create", "call", create),
        ("single().create", "call", create),
        ("r.create", "call", create),
        ("Repo.create", "call", create),
    ]


def test_a_call_of_a_name_bound_to_a_class_a_function_returns_is_a_call_of_the_class() -> None:
    """Review round 1 of 0.5.3: `K = kind()`, `kind` returning `Repo`, binds the class itself, so `K.create()` ran
    `Repo.create` while `K()` reached the variable `K` alone, and `callers` of `Repo` and of its `__init__`, `impact`
    and misfits missed it. `K()` is now read as `Alias()` is: a read of `K` beside the call of the class. Checked under
    CPython 3.14: `K()` makes a `Repo`, and `K(a=2)` raises TypeError once `__init__` takes `b`. A variable declared
    `type[Repo]` may hold a subclass, so its call stays one call reaching the variable."""
    files = {
        "m.py": "class Repo:\n    def __init__(self, a=1):\n        self.a = a\n"
        "def kind():\n    return Repo\n"
        "K = kind()\nT: type[Repo] = Repo\n"
        "def use():\n    K(a=2)\n    T()\n"
    }
    g = graph(files)
    found = sorted((one.name, one.kind, one.status, one.symbol) for one in g.uses if one.user == "use")
    assert found == [
        ("K", "call", "local", "m.py::Repo"),
        ("K", "read", "local", "m.py::K"),
        ("T", "call", "local", "m.py::T"),
    ]
    assert [one.user for one in g.callers("m.py::Repo.__init__")] == ["use"]
    head = graph({"m.py": files["m.py"].replace("a=1):\n        self.a = a", "b=1):\n        self.b = b")})
    assert [(one.use.name, one.why, one.name) for one in diff(g, head).misfits] == [("K", "unknown keyword", "a")]


def test_a_long_chain_of_helpers_is_read_without_recursion_and_a_cycle_gives_none() -> None:
    """Each helper returns the next one's call, as deep as the code goes, read with an explicit stack (link's
    `_settle`): the prototype read them by recursion, and 500 raised RecursionError. Two helpers that return each
    other's call give no class, as a value resting on itself does."""
    n = 3_000
    chain = "".join(f"def f{i}():\n    return f{i - 1}()\n" for i in range(1, n))
    cycle = "def ping():\n    return pong()\ndef pong():\n    return ping()\n"
    use = f"def use():\n    f{n - 1}().save()\n    ping().save()\n"
    started = time.process_time()
    g = graph({"m.py": MODELS + "def f0():\n    return Repo()\n" + chain + cycle + use})
    assert time.process_time() - started < 5.0
    assert reached(g, "use") == [(f"f{n - 1}().save", "m.py::Repo.save"), ("ping().save", "")]


def test_a_function_or_fixture_declared_module_type_is_the_module_its_returns_name() -> None:
    """The read-only audit of 2026-12-23, P2: `-> ModuleType` says only "a module", so a fixture or a function at the
    module's top declared so (`from types import ModuleType`, `types.ModuleType`, `ModuleType | None`, a generator
    fixture's `Iterator[ModuleType]`) is read as an undeclared one is: the module `import_module` of a literal names on
    every return. Checked under CPython 3.14 and pytest 9.2: each call runs `pkg.m.run`. Read as an object of the
    class outside, each call was `external`."""
    g = graph(
        {
            "pkg/__init__.py": "",
            "pkg/m.py": "def run():\n    return 1\n",
            "pkg/load.py": "import importlib\nimport types\nfrom types import ModuleType\n"
            "def load() -> ModuleType:\n    return importlib.import_module('pkg.m')\n"
            "def dotted() -> types.ModuleType:\n    module = importlib.import_module('pkg.m')\n    return module\n"
            "def maybe(flag) -> ModuleType | None:\n    if flag:\n        return None\n"
            "    return importlib.import_module('pkg.m')\n"
            "def through() -> ModuleType:\n    return load()\n"
            "def use():\n    load().run()\n    dotted().run()\n    maybe(0).run()\n    through().run()\n",
            "tests/conftest.py": "",
            "tests/test_a.py": "import importlib\nfrom collections.abc import Iterator\nfrom types import ModuleType\n"
            "import pytest\n"
            "@pytest.fixture\ndef declared() -> ModuleType:\n    return importlib.import_module('pkg.m')\n"
            "@pytest.fixture\ndef held() -> Iterator[ModuleType]:\n    yield importlib.import_module('pkg.m')\n"
            "def test_it(declared, held):\n    declared.run()\n    held.run()\n",
        }
    )
    found = [(one.name, one.status, one.symbol) for one in g.uses if one.kind == "call" and one.name.endswith(".run")]
    run = "pkg/m.py::run"
    assert found == [
        ("load().run", "local", run),
        ("dotted().run", "local", run),
        ("maybe().run", "local", run),
        ("through().run", "local", run),
        ("declared.run", "local", run),
        ("held.run", "local", run),
    ]
    assert sorted(one.user for one in g.callers(run, tests=True)) == ["test_it", "test_it", "use", "use", "use", "use"]


def test_a_value_declared_module_type_is_of_no_class_known_never_outside() -> None:
    """The read-only audit of 2026-12-23, P2, as `importlib.import_module`'s result is (the owner's rule of 2026-12-17):
    a value declared the standard library's `types.ModuleType` is a module, which may be a file here, so it is of no
    class known, a member's call unresolved and a member read no use, never `external`: a parameter, a variable, a
    `typing.cast`, an attribute, a method's declared return (an override may return another module), and a function's
    whose returns name two modules or a name that is no literal (no guess). Checked under CPython 3.14: each runs a
    module's function. A constructor's object, `ModuleType("x")`, is a module of no file, outside as before; and where
    `ModuleType` is a class here, a file's own or one an import of a file here binds, the declaration is that class."""
    g = graph(
        {
            "pkg/__init__.py": "",
            "pkg/m.py": "def run():\n    return 1\nNAME = 'm'\n",
            "pkg/n.py": "def run():\n    return 2\n",
            "pkg/kinds.py": "class ModuleType:\n    def run(self):\n        pass\n",
            "pkg/load.py": "import importlib\nfrom types import ModuleType\nfrom typing import cast\n"
            "def two(flag) -> ModuleType:\n    if flag:\n        return importlib.import_module('pkg.m')\n"
            "    return importlib.import_module('pkg.n')\n"
            "def named(name) -> ModuleType:\n    return importlib.import_module(name)\n"
            "class Loader:\n    def __init__(self, mod: ModuleType):\n        self.mod = mod\n"
            "    def load(self) -> ModuleType:\n        return importlib.import_module('pkg.m')\n"
            "    def use(self):\n        self.load().run()\n        self.mod.run()\n"
            "def use(given: ModuleType):\n    two(1).run()\n    named('pkg.m').run()\n    given.run()\n"
            "    print(given.NAME)\n"
            "    held: ModuleType = importlib.import_module('pkg.m')\n    held.run()\n"
            "    cast(ModuleType, importlib.import_module('pkg.m')).run()\n    ModuleType('x').run()\n",
            "pkg/here.py": "import importlib\nfrom pkg.kinds import ModuleType\n"
            "def load() -> ModuleType:\n    return importlib.import_module('pkg.m')\n"
            "def use(given: ModuleType):\n    load().run()\n    given.run()\n",
        }
    )
    found = [
        (one.path, one.name, one.status, one.symbol) for one in g.uses if one.kind == "call" and ".run" in one.name
    ]
    run = "pkg/kinds.py::ModuleType.run"
    assert not [one for one in g.uses if one.name == "given.NAME"]
    assert found == [
        ("pkg/here.py", "load().run", "local", run),
        ("pkg/here.py", "given.run", "local", run),
        ("pkg/load.py", "self.load().run", "unresolved", ""),
        ("pkg/load.py", "self.mod.run", "unresolved", ""),
        ("pkg/load.py", "two().run", "unresolved", ""),
        ("pkg/load.py", "named().run", "unresolved", ""),
        ("pkg/load.py", "given.run", "unresolved", ""),
        ("pkg/load.py", "held.run", "unresolved", ""),
        ("pkg/load.py", "cast().run", "unresolved", ""),
        ("pkg/load.py", "ModuleType().run", "external", ""),
    ]


def test_a_request_declared_module_type_takes_the_fixture_s_value_as_an_undeclared_one_does() -> None:
    """The read-only audit of 2026-12-23, P2: adk-review declares each request of its module fixtures `azure:
    ModuleType`. A `types.ModuleType` declaration says no class, so a test's or a fixture's parameter so declared is
    read as an undeclared one: pytest passes the fixture's value, the module its `import_module` of a literal gives,
    declared or not (pytest 9.2 with `--fixtures-per-test`, CPython 3.14: each call runs `pkg.m.run`). A parameter
    pytest fills with no fixture (a `parametrize` argument, a helper's) is of no class known; a body's own declaration
    is no request; and a request declared a class here named `ModuleType` is read by that class, as before."""
    g = graph(
        {
            "pkg/__init__.py": "",
            "pkg/m.py": "def run():\n    return 1\n",
            "pkg/kinds.py": "class ModuleType:\n    def run(self):\n        pass\n",
            "tests/conftest.py": "import importlib\nfrom types import ModuleType\nimport pytest\n"
            "@pytest.fixture\ndef declared() -> ModuleType:\n    return importlib.import_module('pkg.m')\n"
            "@pytest.fixture\ndef plain():\n    return importlib.import_module('pkg.m')\n",
            "tests/test_a.py": "import importlib\nimport types\nfrom types import ModuleType\nimport pytest\n"
            "from pkg import kinds\n"
            "@pytest.fixture\ndef row(declared: ModuleType):\n    return declared.run()\n"
            "def helper(declared: ModuleType):\n    declared.run()\n"
            "class TestIt:\n    def test_m(self, declared: types.ModuleType, plain: ModuleType):\n"
            "        declared.run()\n        plain.run()\n"
            "@pytest.mark.parametrize('given', [importlib.import_module('pkg.m')])\n"
            "def test_given(given: ModuleType):\n    given.run()\n"
            "def test_body(declared):\n    other: ModuleType = declared\n    other.run()\n"
            "def test_here(declared: kinds.ModuleType):\n    declared.run()\n",
        }
    )
    found = [(one.user, one.name, one.status, one.symbol) for one in g.uses if one.name.endswith(".run")]
    run = "pkg/m.py::run"
    assert found == [
        ("TestIt.test_m", "declared.run", "local", run),
        ("TestIt.test_m", "plain.run", "local", run),
        ("helper", "declared.run", "unresolved", ""),
        ("row", "declared.run", "local", run),
        ("test_body", "other.run", "unresolved", ""),
        ("test_given", "given.run", "unresolved", ""),
        ("test_here", "declared.run", "local", "pkg/kinds.py::ModuleType.run"),
    ]


def test_a_type_alias_of_module_type_declares_as_module_type_does() -> None:
    """Review round 1 of 0.5.5: a type alias of `types.ModuleType` (`Mod = ModuleType`, `TA: TypeAlias = ModuleType`,
    `type TS = ModuleType`, an alias of one, one imported from another file) declares what `ModuleType` itself does:
    a value of no class known, a member's call unresolved and a member read no use, never `external`; a function at the
    module's top declared so gives the module its returns name; a test's or a fixture's parameter declared so takes the
    fixture's value. Read as the class outside, each call was `external` where CPython 3.14 and pytest 9.2 run
    `pkg.m.run`, a file here. `Mod("x")` makes a module of no file, outside as `ModuleType("x")` is; a `type`
    statement is none Python calls."""
    aliases = "Mod = ModuleType\nTA: TypeAlias = ModuleType\ntype TS = ModuleType\nAgain = Mod\n"
    g = graph(
        {
            "pkg/__init__.py": "",
            "pkg/m.py": "def run():\n    return 1\nNAME = 'm'\n",
            "pkg/kinds.py": "from types import ModuleType\nfrom typing import TypeAlias\n" + aliases,
            "pkg/load.py": "import importlib\nfrom types import ModuleType\nfrom typing import TypeAlias\n"
            + aliases
            + "def mod() -> Mod:\n    return importlib.import_module('pkg.m')\n"
            "def ta() -> TA:\n    return importlib.import_module('pkg.m')\n"
            "def ts() -> TS:\n    return importlib.import_module('pkg.m')\n"
            "def again() -> Again | None:\n    return importlib.import_module('pkg.m')\n"
            "def a(x: Mod, y: TA, z: TS, w: Again):\n    x.run()\n    y.run()\n    z.run()\n    w.run()\n"
            "    print(x.NAME)\n"
            "def use():\n    mod().run()\n    ta().run()\n    ts().run()\n    again().run()\n"
            "    Mod('x').run()\n    TS('x').run()\n",
            "pkg/here.py": "import importlib\nfrom pkg.kinds import Mod, TS\n"
            "def load() -> Mod:\n    return importlib.import_module('pkg.m')\n"
            "def use(given: Mod, typed: TS):\n    load().run()\n    given.run()\n    typed.run()\n",
            "tests/conftest.py": "import importlib\nimport pytest\nfrom pkg.kinds import Mod, TS\n"
            "@pytest.fixture\ndef fx() -> Mod:\n    return importlib.import_module('pkg.m')\n"
            "@pytest.fixture\ndef st() -> TS:\n    return importlib.import_module('pkg.m')\n",
            "tests/test_a.py": "from pkg.kinds import Mod, TS\n"
            "def test_it(fx: Mod, st: TS):\n    fx.run()\n    st.run()\n",
        }
    )
    found = [
        (one.path, one.name, one.status, one.symbol) for one in g.uses if one.kind == "call" and ".run" in one.name
    ]
    run = "pkg/m.py::run"
    assert not [one for one in g.uses if one.name == "x.NAME"]
    assert found == [
        ("pkg/here.py", "load().run", "local", run),
        ("pkg/here.py", "given.run", "unresolved", ""),
        ("pkg/here.py", "typed.run", "unresolved", ""),
        ("pkg/load.py", "x.run", "unresolved", ""),
        ("pkg/load.py", "y.run", "unresolved", ""),
        ("pkg/load.py", "z.run", "unresolved", ""),
        ("pkg/load.py", "w.run", "unresolved", ""),
        ("pkg/load.py", "mod().run", "local", run),
        ("pkg/load.py", "ta().run", "local", run),
        ("pkg/load.py", "ts().run", "local", run),
        ("pkg/load.py", "again().run", "local", run),
        ("pkg/load.py", "Mod().run", "external", ""),
        ("pkg/load.py", "TS().run", "unresolved", ""),
        ("tests/test_a.py", "fx.run", "local", run),
        ("tests/test_a.py", "st.run", "local", run),
    ]


def test_a_request_declared_by_a_class_reads_its_declaration_as_before() -> None:
    """Review round 1 of 0.5.5: a test's or a fixture's parameter declared by a name is kept a request, so that `link`
    reads a type alias of `ModuleType` by the fixture's value; any other declaration reads as before, by its class: a
    class here (a subclass's override dispatched), an alias of one, a union alias (each class's), a class outside,
    and a name bound nowhere (no class known); a patch of a member the class defines reads it, and one told to let a
    missing target be runs, no use. A guard: the same before and after."""
    g = graph(
        {
            "pkg/__init__.py": "",
            "pkg/repo.py": "class Repo:\n    def save(self):\n        pass\nclass Sub(Repo):\n    def save(self):\n"
            "        pass\nclass Other:\n    def save(self):\n        pass\nAlias = Repo\nBoth = Repo | Other\n",
            "tests/conftest.py": "import pytest\nfrom pkg.repo import Repo\n"
            "@pytest.fixture\ndef repo() -> Repo:\n    return Repo()\n",
            "tests/test_a.py": "import json\nfrom pkg.repo import Repo, Alias, Both\n"
            "def test_it(repo: Repo, alias: Alias, both: Both, outside: json.JSONDecoder, nowhere: Missing):\n"
            "    repo.save()\n    alias.save()\n    both.save()\n    outside.decode()\n    nowhere.go()\n"
            "def test_patch(repo: Repo, monkeypatch):\n    monkeypatch.setattr(repo, 'gone', 1, raising=False)\n"
            "    monkeypatch.setattr(repo, 'save', 1)\n",
        }
    )
    found = [
        (one.user, one.name, one.kind, one.status, one.symbol, one.candidates, one.dispatch, one.on)
        for one in g.uses
        if one.path == "tests/test_a.py" and "." in one.name and one.kind in ("call", "read")
    ]
    save, other = "pkg/repo.py::Repo.save", "pkg/repo.py::Other.save"
    assert found == [
        ("test_it", "repo.save", "call", "local", save, (), True, "object"),
        ("test_it", "alias.save", "call", "local", save, (), True, "object"),
        ("test_it", "both.save", "call", "ambiguous", "", (other, save), True, "object"),
        ("test_it", "outside.decode", "call", "external", "", (), False, ""),
        ("test_it", "nowhere.go", "call", "unresolved", "", (), False, ""),
        ("test_patch", "monkeypatch.setattr", "call", "external", "", (), False, ""),
        ("test_patch", "monkeypatch.setattr", "call", "external", "", (), False, ""),
        ("test_patch", "repo.save", "read", "local", save, (), True, ""),
    ]
