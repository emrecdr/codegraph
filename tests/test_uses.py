"""What each definition's code uses: the names it loads, resolved as its imports and Python's scopes bind them, never
by a name matched across files; and the queries over them (`callers`, `callees`, `overrides`, `used_by`)."""

from __future__ import annotations

from conftest import graph

from codegraph import Graph, OffPath, Use, build, looks_like_test


def sites(g: Graph, user: str, *kinds: str) -> list[tuple]:
    """A definition's uses, each `(line, name, kind, status, reached)`: the definition's id, else the file, else the
    candidates; of the kinds given, or all."""
    return [
        (one.line, one.name, one.kind, one.status, one.symbol or one.target or one.candidates or "")
        for one in g.uses
        if one.user_id == user and (not kinds or one.kind in kinds)
    ]


IMPORTED = {
    "pkg/__init__.py": "from .core import Engine\n",
    "pkg/core.py": (
        "from .util import helper\n"
        "import pkg.util\n"
        "import pkg.util as u\n"
        "def local():\n"
        "    return 1\n"
        "def run():\n"
        "    local()\n"
        "    helper()\n"
        "    pkg.util.helper()\n"
        "    u.helper()\n"
        "class Engine:\n"
        "    pass\n"
    ),
    "pkg/util.py": "def helper():\n    pass\n",
    "app.py": (
        "from pkg import Engine\nimport os\ndef main(x):\n"
        "    Engine()\n    os.path.join('a')\n    len(x)\n    ', '.join(x)\n"
    ),
}


def test_a_call_reaches_the_definition_its_module_or_its_import_binds() -> None:
    """The owner's question, who calls this function: a name of the module's own, one an import binds, a module's
    attribute through `import a.b` and `import a.b as c`, each to its definition."""
    assert sites(graph(IMPORTED), "pkg/core.py::run") == [
        (7, "local", "call", "local", "pkg/core.py::local"),
        (8, "helper", "call", "local", "pkg/util.py::helper"),
        (9, "pkg.util.helper", "call", "local", "pkg/util.py::helper"),
        (10, "u.helper", "call", "local", "pkg/util.py::helper"),
    ]


def test_a_call_through_a_package_s_re_export_reaches_the_definition_and_one_outside_is_external() -> None:
    """`from pkg import Engine`, Engine defined in pkg/core.py, reaches pkg/core.py's, as `Import.symbol` does; a
    builtin's call and a literal's method are Python's own and reach no code here, so they are no use at all."""
    assert sites(graph(IMPORTED), "app.py::main") == [
        (4, "Engine", "call", "local", "pkg/core.py::Engine"),
        (5, "os.path.join", "call", "external", ""),
    ]


def test_a_local_name_shadows_the_module_s_and_a_class_body_s_name_is_unseen_by_its_methods() -> None:
    """Python's scopes: a parameter, a comprehension's variable and an assignment in a function make the name local
    there; a class body's names are its own, read by the body alone, never by a method or a comprehension in it."""
    g = graph(
        {
            "m.py": (
                "def helper():\n    pass\n"
                "def f(helper):\n    helper()\n    [helper for helper in ()]\n"
                "def g():\n    helper = 1\n    helper()\n"
                "def h():\n    helper()\n"
            ),
            "c.py": (
                "def size():\n    return 1\n"
                "class A:\n"
                "    size = 2\n"
                "    width = size\n"
                "    def m(self):\n"
                "        return size()\n"
                "    doubled = [size for _ in range(2)]\n"
            ),
        }
    )
    assert sites(g, "m.py::f") == [(4, "helper", "call", "unresolved", "")]
    assert sites(g, "m.py::g") == [(8, "helper", "call", "unresolved", "")]
    assert sites(g, "m.py::h") == [(10, "helper", "call", "local", "m.py::helper")]
    assert sites(g, "c.py::A.width") == [(5, "size", "read", "local", "c.py::A.size")]
    assert sites(g, "c.py::A.m") == [(7, "size", "call", "local", "c.py::size")]
    assert sites(g, "c.py::A.doubled") == [(8, "size", "read", "local", "c.py::size")]


def test_a_name_bound_two_ways_reaches_nothing() -> None:
    """Never guess: `try: from fast import escape` beside `except ImportError: def escape` binds the name the way
    that runs last, which is not followed, as for an import (the code review of 0.2.5)."""
    g = graph(
        {
            "fast.py": "def escape(s):\n    return s\n",
            "m.py": "try:\n    from fast import escape\nexcept ImportError:\n"
            "    def escape(s):\n        return s\ndef run():\n    escape('x')\n",
        }
    )
    assert sites(g, "m.py::run") == [(7, "escape", "call", "unresolved", "")]


HIERARCHY = {
    "core.py": (
        "class Base:\n"
        "    def run(self):\n"
        "        return self.step()\n"
        "    def step(self):\n"
        "        return 1\n"
        "    @classmethod\n"
        "    def make(cls):\n"
        "        return cls()\n"
        "class Engine(Base):\n"
        "    def step(self):\n"
        "        return super().step()\n"
        "    def go(self):\n"
        "        return self.run()\n"
        "class Turbo(Engine):\n"
        "    def step(self):\n"
        "        return 3\n"
    )
}


def test_a_method_called_on_its_object_is_looked_up_as_python_does_and_its_overrides_may_run() -> None:
    """`self.m` is `lookup`'s answer for the method's class, through its bases; a subclass's override may run instead,
    so the use dispatches, and `overrides` lists what may (the prototype's measured "may also call")."""
    g = graph(HIERARCHY)
    (step,) = g.callees("core.py::Base.run")
    assert (step.name, step.symbol, step.dispatch) == ("self.step", "core.py::Base.step", True)
    assert g.overrides("core.py::Base.step") == ("core.py::Engine.step", "core.py::Turbo.step")
    (run,) = g.callees("core.py::Engine.go")
    assert (run.symbol, run.dispatch) == ("core.py::Base.run", True)
    assert [one.user_id for one in g.callers("core.py::Turbo.step")] == ["core.py::Base.run"]


def test_super_reaches_a_base_s_member_and_cls_makes_the_class_itself() -> None:
    """`super().m` is the bases' `lookup`, and runs no override; `cls()` in a class method calls the class, or a
    subclass's, so it dispatches."""
    g = graph(HIERARCHY)
    (base,) = g.callees("core.py::Engine.step")
    assert (base.name, base.symbol, base.dispatch) == ("super().step", "core.py::Base.step", False)
    (made,) = g.callees("core.py::Base.make")
    assert (made.name, made.symbol, made.dispatch) == ("cls", "core.py::Base", True)
    assert {one.user_id for one in g.callers("core.py::Base.step")} == {"core.py::Base.run", "core.py::Engine.step"}


TYPED = {
    "repo.py": "class Repo:\n    def save(self):\n        pass\n",
    "svc.py": (
        "from typing import Optional\n"
        "from repo import Repo\n"
        "def a(r: Repo):\n    r.save()\n"
        "def b(r: Optional[Repo]):\n    r.save()\n"
        "def c(r: Repo | None):\n    r.save()\n"
        "def d(r: 'Repo'):\n    r.save()\n"
        "def e():\n    r = Repo()\n    r.save()\n"
        "def f():\n    Repo().save()\n"
        "def g(r):\n    r.save()\n"
    ),
}


def test_a_method_called_on_an_object_of_a_declared_or_constructed_type_reaches_its_class_s_member() -> None:
    """A parameter's declared type (`Repo`, `Optional[Repo]`, `Repo | None`, `"Repo"`) may be a subclass's object, so
    its call dispatches; a local made by the class's constructor, or the constructor's result called at once, is the
    class's object exactly. An untyped parameter's is unresolved, with its name as written, never matched by name."""
    g = graph(TYPED)
    for user, line, dispatch in (("a", 4, True), ("b", 6, True), ("c", 8, True), ("d", 10, True), ("e", 13, False)):
        (save,) = [one for one in g.callees(f"svc.py::{user}") if one.name == "r.save"]
        assert (save.line, save.status, save.symbol, save.dispatch) == (line, "local", "repo.py::Repo.save", dispatch)
    assert sites(g, "svc.py::f", "call") == [
        (15, "Repo", "call", "local", "repo.py::Repo"),
        (15, "Repo().save", "call", "local", "repo.py::Repo.save"),
    ]
    assert sites(g, "svc.py::g") == [(17, "r.save", "call", "unresolved", "")]


def test_a_type_named_in_an_annotation_is_a_use_and_a_string_annotation_is_read() -> None:
    """A signature's annotations are the definition's uses of their names, `"Repo"` as `Repo`; `typing`'s
    `Optional` is outside the repository."""
    g = graph(TYPED)
    assert sites(g, "svc.py::b", "annotation") == [
        (5, "Optional", "annotation", "external", ""),
        (5, "Repo", "annotation", "local", "repo.py::Repo"),
    ]
    assert sites(g, "svc.py::d", "annotation") == [(9, "Repo", "annotation", "local", "repo.py::Repo")]


def test_a_call_on_an_object_of_no_known_type_is_unresolved_never_matched_by_its_name() -> None:
    """The owner's rule, never guess: `job.run()` on an untyped parameter is no `Job.run` though one file defines the
    only `run`; a callee that is no name is written with `()` and `[]`, as a base is."""
    g = graph(
        {
            "a.py": "class Job:\n    def run(self):\n        pass\n",
            "b.py": "def go(job):\n    job.run()\n    job.items[0].run()\n    make()()\n",
        }
    )
    assert sites(g, "b.py::go") == [
        (2, "job.run", "call", "unresolved", ""),
        (3, "job.items[].run", "call", "unresolved", ""),
        (4, "make", "call", "unresolved", ""),
        (4, "make()", "call", "unresolved", ""),
    ]
    assert g.callers("a.py::Job.run") == ()


def test_a_module_named_in_a_string_or_a_member_in_getattr_is_a_use() -> None:
    """`importlib.import_module("plugins.csv")` and `__import__` import a module a string names, and `getattr(mod,
    "load")` reads a member a string names: each a use of what it names, resolved as an import is."""
    g = graph(
        {
            "plugins/__init__.py": "",
            "plugins/csv.py": "def load():\n    pass\n",
            "m.py": (
                "import importlib\n"
                "import plugins.csv as csv_mod\n"
                "def run(name):\n"
                "    importlib.import_module('plugins.csv')\n"
                "    getattr(csv_mod, 'load')()\n"
                "    __import__('json')\n"
                "    importlib.import_module(name)\n"
            ),
        }
    )
    assert sites(g, "m.py::run") == [
        (4, "importlib.import_module", "call", "external", ""),
        (4, "plugins.csv", "import", "local", "plugins/csv.py"),
        (5, "csv_mod.load", "call", "local", "plugins/csv.py::load"),
        (6, "json", "import", "external", ""),
        (7, "importlib.import_module", "call", "external", ""),
    ]


LOADED = {
    "app/__init__.py": "",
    "app/plugins.py": "def handler():\n    pass\nclass Thing:\n    def run(self):\n        pass\n",
    "run.py": (
        "import importlib\n"
        "def go():\n"
        "    mod = importlib.import_module('app.plugins')\n"
        "    mod.handler()\n"
        "    mod.Thing().run()\n"
        "    mod.missing()\n"
        "    mod.handler.cache_clear()\n"
        "plugins = importlib.import_module('app.plugins')\n"
        "plugins.handler()\n"
        "def typed(x: plugins.Thing):\n"
        "    x.run()\n"
        "def package():\n"
        "    app = importlib.import_module('app')\n"
        "    app.plugins.handler()\n"
    ),
}


def test_a_name_bound_to_import_module_of_a_literal_reaches_the_module_it_names() -> None:
    """adk-review, amb #1176: after `mod = importlib.import_module("app.plugins")` in a function, `mod.handler()` read
    as a member of an object the callee made, outside the repository, though the string resolves to app/plugins.py;
    at the module's top it read as the variable's. CPython 3.14 calls `app.plugins.handler` both ways, and
    `app.plugins.Thing.run` on the object `mod.Thing()` makes. A name bound once so is the module, read on as an
    import's binding of it: its member, the module's file where the module binds none, a package's submodule; past a
    definition, as any call past one. At the module's top it is a variable too, which each such use reads, by the name
    written up to it, as any definition a name passes is (review round 1 of 0.5.7: by the whole name, `diff` paired
    that read with the head's other record of it)."""
    g = graph(LOADED)
    assert sites(g, "run.py::go", "call") == [
        (3, "importlib.import_module", "call", "external", ""),
        (4, "mod.handler", "call", "local", "app/plugins.py::handler"),
        (5, "mod.Thing", "call", "local", "app/plugins.py::Thing"),
        (5, "mod.Thing().run", "call", "local", "app/plugins.py::Thing.run"),
        (6, "mod.missing", "call", "local", "app/plugins.py"),
        (7, "mod.handler.cache_clear", "call", "unresolved", ""),
    ]
    assert (7, "mod.handler.cache_clear", "read", "local", "app/plugins.py::handler") in sites(g, "run.py::go")
    assert sites(g, "run.py") == [
        (9, "plugins", "read", "local", "run.py::plugins"),
        (9, "plugins.handler", "call", "local", "app/plugins.py::handler"),
    ]
    assert sites(g, "run.py::typed") == [
        (10, "plugins", "read", "local", "run.py::plugins"),
        (10, "plugins.Thing", "annotation", "local", "app/plugins.py::Thing"),
        (11, "x.run", "call", "local", "app/plugins.py::Thing.run"),
    ]
    assert (14, "app.plugins.handler", "call", "local", "app/plugins.py::handler") in sites(g, "run.py::package")
    assert [one.user_id for one in g.callers("app/plugins.py::handler")] == ["run.py", "run.py::go", "run.py::package"]


def test_a_name_import_module_may_not_bind_to_one_module_stays_as_it_was() -> None:
    """Never guess, as amb #1176 asked: a name bound twice (two bindings in a function that may both reach the call,
    at the module's top, or again by a function's `global`), to a name that is no literal, to a relative name, or
    beside a star import that may bind it again, is no one module: of no class known, its member's call unresolved,
    never outside (the owner's approval of 2026-12-17; it read as an outside class's object before); and
    `__import__("app.plugins")` is none of this rule's, as CPython returns the top package `app`: its result is no type
    of Python's own, so its member's call is kept, unresolved (codegraph 0.5.0; 0.4.1 dropped it). A binding a later
    one replaces reaches no call (codegraph 0.5.0, amb #1226): CPython runs `app.other`'s `handler` in `replaced`."""
    files = {
        "app/__init__.py": "",
        "app/plugins.py": "def handler():\n    pass\n",
        "app/other.py": "def handler():\n    pass\n",
        "run.py": (
            "import importlib\n"
            "def twice(flag):\n"
            "    if flag:\n"
            "        mod = importlib.import_module('app.plugins')\n"
            "    else:\n"
            "        mod = importlib.import_module('app.other')\n"
            "    mod.handler()\n"
            "def replaced():\n"
            "    mod = importlib.import_module('app.plugins')\n"
            "    mod = importlib.import_module('app.other')\n"
            "    mod.handler()\n"
            "def given(name):\n"
            "    mod = importlib.import_module(name)\n"
            "    mod.handler()\n"
            "def relative():\n"
            "    mod = importlib.import_module('.plugins', 'app')\n"
            "    mod.handler()\n"
            "def top_package():\n"
            "    mod = __import__('app.plugins')\n"
            "    mod.handler()\n"
        ),
        "again.py": (
            "import importlib\nplugins = importlib.import_module('app.plugins')\nif plugins is None:\n"
            "    plugins = importlib.import_module('app.other')\nplugins.handler()\n"
        ),
        "rebound.py": (
            "import importlib\nplugins = importlib.import_module('app.plugins')\ndef swap():\n    global plugins\n"
            "    plugins = importlib.import_module('app.other')\ndef go():\n    plugins.handler()\n"
        ),
        "star.py": "import importlib\nplugins = importlib.import_module('app.plugins')\nfrom app.other import *\n"
        "plugins.handler()\n",
    }
    g = graph(files)
    found = [
        (one.path, one.user, one.line, one.kind, one.status, one.symbol)
        for one in g.uses
        if one.name.endswith(".handler")
    ]
    assert found == [
        ("again.py", "", 5, "call", "unresolved", ""),
        ("again.py", "", 5, "read", "local", "again.py::plugins"),
        ("rebound.py", "go", 7, "call", "unresolved", ""),
        ("rebound.py", "go", 7, "read", "local", "rebound.py::plugins"),
        ("run.py", "given", 14, "call", "unresolved", ""),
        ("run.py", "relative", 17, "call", "unresolved", ""),
        ("run.py", "replaced", 11, "call", "local", "app/other.py::handler"),
        ("run.py", "top_package", 20, "call", "unresolved", ""),
        ("run.py", "twice", 7, "call", "unresolved", ""),
        ("star.py", "", 4, "call", "unresolved", ""),
        ("star.py", "", 4, "read", "local", "star.py::plugins"),
    ]
    assert g.callers("app/plugins.py::handler") == ()
    assert [one.user_id for one in g.callers("app/other.py::handler")] == ["run.py::replaced"]


def test_import_module_s_result_read_as_no_module_is_of_no_class_never_outside() -> None:
    """`importlib.import_module` returns a module, which may be a file here: CPython 3.14 runs `app/plugins.py`'s
    `handler` for each call below (checked). Read as an object of a class outside the repository, each call was
    `external` (the owner's approval of 2026-12-17: 29 of adk-review's calls); a result the literal rule does not read
    as one module (`given`, a name bound twice, a relative name, an attribute, a module's name bound by a call that is
    no literal) is of no class known, its member's call unresolved and its read no use; a call of a literal's result
    is a member of the module it names, as a name bound once to it is (`chained`)."""
    files = {
        "app/__init__.py": "",
        "app/plugins.py": "def handler():\n    pass\n",
        "app/other.py": "def handler():\n    pass\n",
        "run.py": (
            "import importlib\n"
            "from importlib import import_module\n"
            "def given(name):\n"
            "    mod = import_module(f'app.{name}')\n"
            "    mod.handler()\n"
            "def twice(flag):\n"
            "    if flag:\n"
            "        mod = importlib.import_module('app.plugins')\n"
            "    else:\n"
            "        mod = importlib.import_module('app.other')\n"
            "    mod.handler()\n"
            "def relative():\n"
            "    importlib.import_module('.plugins', 'app').handler()\n"
            "class Loader:\n"
            "    def __init__(self):\n"
            "        self.mod = importlib.import_module('app.plugins')\n"
            "    def go(self):\n"
            "        self.mod.handler()\n"
            "PLUGINS = import_module(NAME)\n"
            "def top():\n"
            "    PLUGINS.handler()\n"
            "def chained():\n"
            "    importlib.import_module('app.plugins').handler()\n"
        ),
    }
    g = graph(files)
    found = [(one.user, one.line, one.kind, one.status) for one in g.uses if one.name.endswith("handler")]
    assert found == [
        ("Loader.go", 18, "call", "unresolved"),
        ("Loader.go", 18, "read", "local"),
        ("chained", 23, "call", "local"),
        ("given", 5, "call", "unresolved"),
        ("relative", 13, "call", "unresolved"),
        ("top", 21, "call", "unresolved"),
        ("top", 21, "read", "local"),
        ("twice", 11, "call", "unresolved"),
    ]
    assert [one.user_id for one in g.callers("app/plugins.py::handler")] == ["run.py::chained"]


def test_a_method_or_a_function_here_named_import_module_is_no_importlib_s() -> None:
    """Review round 1 of 0.5.2, each checked under CPython 3.14: a call whose last name is `import_module` is
    importlib's only where an import binds its first name, the module's or the function's own, and the file's imports
    make it `importlib.import_module` (an alias among them); a method of the name (`ld.import_module`,
    `loader.import_module`) or a function here of the name is no importlib's, and its result is read as any call's (a
    typed parameter's method's return not read, a named limit). Each read as importlib's ran `app.plugins.handler`,
    where CPython runs `Plugin.handler` or raises AttributeError on None."""
    files = {
        "app/__init__.py": "",
        "app/plugins.py": "def handler():\n    pass\n",
        "run.py": (
            "import importlib as il\n"
            "class Plugin:\n    def handler(self):\n        pass\n"
            "class Loader:\n    def import_module(self, name) -> Plugin:\n        return Plugin()\n"
            "loader = Loader()\n"
            "def method(ld: Loader):\n    ld.import_module('app.plugins').handler()\n"
            "def top():\n    loader.import_module('app.plugins').handler()\n"
            "def made():\n    return loader.import_module('app.plugins')\n"
            "def aliased():\n    il.import_module('app.plugins').handler()\n"
            "def own():\n    import importlib\n    importlib.import_module('app.plugins').handler()\n"
            "def returned():\n    return il.import_module('app.plugins')\n"
            "def use():\n    made().handler()\n    returned().handler()\n"
        ),
        "other.py": "def import_module(name):\n    return None\ndef f():\n    import_module('app.plugins').handler()\n",
    }
    g = graph(files)
    found = [(one.path, one.user, one.status, one.symbol) for one in g.uses if one.name.endswith(").handler")]
    assert found == [
        ("other.py", "f", "unresolved", ""),
        ("run.py", "aliased", "local", "app/plugins.py::handler"),
        ("run.py", "method", "unresolved", ""),
        ("run.py", "own", "local", "app/plugins.py::handler"),
        ("run.py", "top", "local", "run.py::Plugin.handler"),
        ("run.py", "use", "local", "run.py::Plugin.handler"),
        ("run.py", "use", "local", "app/plugins.py::handler"),
    ]


def test_a_decorator_a_signature_a_base_a_variable_s_value_and_the_module_s_own_code_each_use_their_names() -> None:
    """Who uses what: a decorator and an annotation are the decorated definition's, a base its class's (as `Inherit`
    resolves it), a value the variable's it is assigned to, and code at the module's top the module's own, by its
    path. `__name__` is the module's own and no use."""
    g = graph(
        {
            "lib.py": "def deco(f):\n    return f\nclass Base:\n    pass\ndef make():\n    return 1\n",
            "m.py": (
                "from lib import Base, deco, make\n"
                "X = make()\n"
                "@deco\n"
                "def f(x: Base) -> Base:\n"
                "    return X\n"
                "class C(Base):\n"
                "    pass\n"
                "if __name__ == '__main__':\n"
                "    f(1)\n"
            ),
        }
    )
    assert sites(g, "m.py::X") == [(2, "make", "call", "local", "lib.py::make")]
    assert sites(g, "m.py::f") == [
        (3, "deco", "decorator", "local", "lib.py::deco"),
        (4, "Base", "annotation", "local", "lib.py::Base"),
        (5, "X", "read", "local", "m.py::X"),
    ]
    assert sites(g, "m.py::C") == [(6, "Base", "base", "local", "lib.py::Base")]
    assert sites(g, "m.py") == [(9, "f", "call", "local", "m.py::f")]


def test_a_function_s_own_import_and_a_global_it_declares_are_followed() -> None:
    """An import inside a function binds its name there, read through that import (`lazy`); `global X` reads the
    module's X."""
    g = graph(
        {
            "util.py": "def helper():\n    pass\n",
            "m.py": "def run():\n    from util import helper\n    helper()\nCACHE = None\n"
            "def fill():\n    global CACHE\n    CACHE = 1\n    return CACHE\n",
        }
    )
    assert sites(g, "m.py::run") == [(3, "helper", "call", "local", "util.py::helper")]
    assert sites(g, "m.py::fill") == [(8, "CACHE", "read", "local", "m.py::CACHE")]


def test_a_nested_function_s_code_is_its_enclosing_definition_s_and_its_call_no_use() -> None:
    """A function or class inside a function is none of the module's definitions: what it uses its enclosing one
    does, and calling it calls the enclosing one's own code."""
    g = graph({"m.py": "def helper():\n    pass\ndef outer():\n    def inner():\n        helper()\n    inner()\n"})
    assert sites(g, "m.py::outer") == [(5, "helper", "call", "local", "m.py::helper")]


def test_a_use_of_an_ambiguous_import_lists_its_candidates() -> None:
    """Two files answer `import utils` (CPython: `-m y.main` from x imports x/utils.py, `-m x.y.main` from the top
    utils.py): never a pick, each a candidate, as the import's."""
    g = graph({"utils.py": "def f():\n    pass\n", "x/utils.py": "def f():\n    pass\n", "x/y/main.py": SITE})
    assert sites(g, "x/y/main.py::go") == [(3, "utils.f", "call", "ambiguous", ("utils.py", "x/utils.py"))]


SITE = "import utils\ndef go():\n    utils.f()\n"


def test_a_module_used_whole_and_a_withheld_file_s_member_reach_the_file() -> None:
    """A module passed as a value reaches its file; so does a member of a file the caller withheld, which is never
    read: at least that file."""
    files = {
        "pkg/__init__.py": "",
        "pkg/mod.py": "X = 1\n",
        "keys.py": "SECRET = 1\n",
        "m.py": "import pkg.mod\nimport keys\ndef go():\n    print(pkg.mod)\n    keys.load()\n",
    }
    g = build(files, commit="c", unread={"keys.py": "holds a key"})
    assert sites(g, "m.py::go") == [
        (4, "pkg.mod", "read", "local", "pkg/mod.py"),
        (5, "keys.load", "call", "local", "keys.py"),
    ]


def test_a_class_called_is_a_call_of_its_init() -> None:
    """Calling a class runs its `__init__` and `__new__`, its own or a base's, as `lookup` gives them."""
    g = graph(
        {
            "m.py": "class A:\n    def __init__(self):\n        pass\n"
            "class B(A):\n    pass\ndef make():\n    return B()\n"
        }
    )
    assert [(one.user_id, one.line, one.name) for one in g.callers("m.py::A.__init__")] == [("m.py::make", 7, "B")]


def test_used_by_follows_every_use_to_the_definitions_a_change_reaches() -> None:
    """The owner's question, what a change affects: the definitions whose code uses a definition, of any kind, and with
    `transitive` those that use them, tests left apart unless asked for, as `importers` leaves them."""
    files = {
        "m.py": "def a():\n    pass\ndef b():\n    a()\ndef c():\n    b()\nX = c()\n",
        "tests/test_m.py": "from m import c\ndef test_c():\n    c()\n",
    }
    g = graph(files)
    assert g.used_by("m.py::a") == ("m.py::b",)
    assert g.used_by("m.py::a", transitive=True) == ("m.py::X", "m.py::b", "m.py::c")
    assert g.used_by("m.py::a", transitive=True, tests=True)[-1] == "tests/test_m.py::test_c"


def test_type_parameters_and_lambda_parameters_are_their_own_names() -> None:
    """PEP 695's `def f[T](x: T)` binds T for its signature and body, and a lambda's parameters its body's: neither is
    the module's name, nor unresolved."""
    g = graph({"m.py": "T = 1\ndef f[T](x: T) -> T:\n    g = lambda T: T\n    return x\n"})
    assert sites(g, "m.py::f") == []


def test_a_literal_in_literal_is_no_annotation() -> None:
    """`Literal["fast", "slow"]` holds values, never names: read as a string annotation, each would be a name."""
    g = graph({"m.py": "from typing import Literal\ndef f(mode: Literal['fast', 'slow']):\n    pass\n"})
    assert sites(g, "m.py::f") == [(2, "Literal", "annotation", "external", "")]


def test_a_use_is_a_record_of_the_graph_that_reads_back() -> None:
    """`Use` is a frozen, sorted record like the others, written and read back whole."""
    g = graph(HIERARCHY | TYPED)
    assert g.uses and all(isinstance(one, Use) for one in g.uses) and list(g.uses) == sorted(g.uses)
    assert Graph.from_json(g.to_json()) == g


def test_a_call_past_a_function_reads_it_and_calls_what_no_graph_resolves() -> None:
    """An outside report on 0.4.1: `f.cache_clear()` read as a call of `f`, so `reset` was among `f`'s callers. It
    reads `f`, and calls a member of the object `f` names, which no class here holds: who uses `f` keeps it, who calls
    `f` does not, and the call stays, unresolved, in what `reset`'s calls are at least of."""
    g = graph(
        {
            "m.py": (
                "import functools\n@functools.cache\ndef f():\n    return 1\n"
                "def reset():\n    f.cache_clear()\ndef run():\n    f()\n"
            )
        }
    )
    assert sites(g, "m.py::reset") == [
        (6, "f.cache_clear", "call", "unresolved", ""),
        (6, "f.cache_clear", "read", "local", "m.py::f"),
    ]
    assert [one.user_id for one in g.callers("m.py::f")] == ["m.py::run"]
    assert g.used_by("m.py::f") == ("m.py::reset", "m.py::run")
    assert [(one.name, one.status) for one in g.callees("m.py::reset")] == [("f.cache_clear", "unresolved")]


def test_a_call_past_a_class_is_no_call_of_its_init_and_is_outside_where_a_base_is() -> None:
    """The outside report on 0.4.1: pydantic's `Report.model_validate()` reached the class `Report`, so it read as a
    call of the class, running its `__init__`. It calls `BaseModel.model_validate`, never the class; pydantic 2.14.4
    runs an overridden `__init__` from it, outside code that is not followed, so those callers are at least (a golden
    case shows it). A member no class here defines is outside the repository where a base up the class's walk is
    (`open_bases`), as `_object` reads an object's; else unresolved."""
    g = graph(
        {
            "schemas.py": (
                "from pydantic import BaseModel\n"
                "class Report(BaseModel):\n    def __init__(self):\n        pass\n"
                "class Plain:\n    pass\n"
            ),
            "use.py": (
                "from schemas import Plain, Report\n"
                "def load(text):\n    return Report.model_validate(text)\n"
                "def make():\n    return Report()\n"
                "def odd():\n    Plain.missing()\n"
            ),
        }
    )
    assert sites(g, "use.py::load") == [
        (3, "Report.model_validate", "call", "external", ""),
        (3, "Report.model_validate", "read", "local", "schemas.py::Report"),
    ]
    assert [one.user_id for one in g.callers("schemas.py::Report.__init__")] == ["use.py::make"]
    assert sites(g, "use.py::odd") == [
        (7, "Plain.missing", "call", "unresolved", ""),
        (7, "Plain.missing", "read", "local", "schemas.py::Plain"),
    ]
    assert g.callers("schemas.py::Plain") == ()
    # A name one branch binds to a class and another otherwise is a variable, as the walk takes it: ctypes' `c_int`
    aliased = "import sys\nfrom _ctypes import _SimpleCData\nif sys.maxsize:\n    c_int = int\nelse:\n"
    aliased += "    class c_int(_SimpleCData):\n        pass\ndef go():\n    c_int.in_dll()\n"
    assert sites(graph({"ct.py": aliased}), "ct.py::go") == [
        (9, "c_int.in_dll", "call", "unresolved", ""),
        (9, "c_int.in_dll", "read", "local", "ct.py::c_int"),
    ]


def test_a_member_read_that_the_object_s_known_class_lacks_is_kept_unresolved() -> None:
    """Review round 2 of 0.4.1 (its probe's third finding): `self.go` read, never called, where `C` defines no `go`, was
    no use, so a graph diff had nothing to pair the base's read with and a renamed method read went unreported. On an
    object of a class here (`self`, a declared type, a constructor's object) that defines no such member, the read is
    kept, unresolved, as a patch's strict read is (CPython 3.14: AttributeError); outside where a base is, as Python may
    find it there; and an untyped object's member, one of an object whose type is no class here, or one every object
    holds (`self.__class__`), is no use still. A type alias is its class (the owner's approval of 2026-12-17)."""
    code = (
        "from json import JSONDecoder\n\n\nclass C:\n    def run(self, other: 'C', loose):\n"
        "        made = C()\n        return self.go, other.go, made.go, loose.go, self.run, self.__class__\n\n\n"
        "class D(JSONDecoder):\n    def run(self):\n        return self.go\n\n\n"
        "def f(x: int, y: 'Alias', z: 'Made'):\n    return x.real, y.go, z.go\n\n\nAlias = C\nMade = C()\n"
    )
    g = graph({"m.py": code})
    assert sites(g, "m.py::C.run", "read") == [
        (7, "made.go", "read", "unresolved", ""),
        (7, "other.go", "read", "unresolved", ""),
        (7, "self.go", "read", "unresolved", ""),
        (7, "self.run", "read", "local", "m.py::C.run"),
    ]
    assert sites(g, "m.py::D.run", "read") == [(12, "self.go", "read", "external", "")]
    assert sites(g, "m.py::f", "read") == [(16, "y.go", "read", "unresolved", "")]


def test_a_member_every_class_holds_read_on_the_class_itself_is_no_use() -> None:
    """Review round 1 of 0.5.3: a member every class holds from `type` (`__name__`, `__qualname__`, `__mro__`), read on
    a value that is the class itself (a class method's `cls`, `c: type[C]`, a type alias, a function returning the
    class), was kept unresolved, as a member the class lacks; CPython 3.14 gives 'C', so it is no use, as one every
    object holds is. Kept: the same read on the class's object (AttributeError), `__abstractmethods__`, which a class
    defining none lacks (AttributeError), and a call (`C.mro()` stays as a call of a member every object holds does).
    The alias's variable is read beside its member, as any value's is."""
    code = (
        "class C:\n    @classmethod\n    def make(cls):\n        return cls.__name__\n\n\n"
        "Alias = C\n\n\ndef kind():\n    return C\n\n\n"
        "def f(c: type[C], o: C):\n    return (c.__qualname__, c.__mro__, Alias.__name__, kind().__bases__,\n"
        "            o.__name__, Alias.__abstractmethods__, c.mro())\n"
    )
    g = graph({"m.py": code})
    assert sites(g, "m.py::C.make", "read") == []
    assert [one[:4] for one in sites(g, "m.py::f", "read", "call")] == [
        (15, "Alias", "read", "local"),
        (15, "kind", "call", "local"),
        (16, "Alias", "read", "local"),
        (16, "Alias.__abstractmethods__", "read", "unresolved"),
        (16, "c.mro", "call", "unresolved"),
        (16, "o.__name__", "read", "unresolved"),
    ]


def test_a_slotted_class_s_missing_weak_reference_and_dict_read_as_every_value_s_a_limit() -> None:
    """A limit, named (review round 3 of 0.5.3): a class whose `__slots__` name neither gives objects with no
    `__dict__` or `__weakref__` and is itself without `__weakref__` (CPython 3.14: AttributeError), and their reads are
    no use all the same, as for every object and class (`_EVERY_OBJECT`, `_EVERY_TYPE`). Review round 2 took
    `__weakref__` out of `_EVERY_TYPE`, which kept every class's read unresolved, an ordinary class's too, where CPython
    gives the descriptor, and changed no record of the corpora (measured)."""
    code = (
        "class Repo:\n    __slots__ = ()\n\n\nclass Plain:\n    pass\n\n\nAlias = Repo\nOther = Plain\n\n\n"
        "def f(o: Repo):\n    return Alias.__weakref__, Other.__weakref__, o.__dict__, o.__weakref__\n"
    )
    g = graph({"m.py": code})
    assert [one[1:4] for one in sites(g, "m.py::f", "read")] == [
        ("Alias", "read", "local"),
        ("Other", "read", "local"),
    ]


AGENTS = {
    "agent.py": (
        "class Agent:\n    def run_async(self):\n        pass\n    def step(self):\n        pass\n"
        "def make():\n    return MADE[-1]\nMADE = [Agent()]\nAGENT = make()\n"
    ),
    "orch.py": (
        "from agent import AGENT, Agent, make\n"
        "class Orch:\n"
        "    def __init__(self):\n"
        "        self.writer = make()\n"
        "    def by_attribute(self):\n"
        "        self.writer.run_async()\n"
        "        return self.writer.size\n"
        "def by_singleton():\n"
        "    AGENT.run_async()\n"
        "def by_method(a: Agent):\n"
        "    a.step.__name__.upper()\n"
    ),
}


def test_a_call_through_an_attribute_or_a_module_s_object_reads_it_and_calls_what_no_graph_resolves() -> None:
    """The outside report on 0.4.1: `self.writer.run_async()` reached the attribute `Orch.writer`, `AGENT.run_async()`
    the variable `AGENT`, and `a.step.__name__.upper()` the method `Agent.step`, each read as a call of what it reached,
    whose value's class nothing the code declares gives (a function's result no `return` of which gives a class read
    here): so they read it, as a plain read of a member past it does, and the call reaches nothing a graph resolves,
    never `Agent.run_async` by its name. A constructor's object would give one (codegraph 0.5.0, item 1:
    test_types.py), and so would an undeclared function returning one (the owner's approval of 2026-12-17)."""
    g = graph(AGENTS)
    assert sites(g, "orch.py::Orch.by_attribute") == [
        (6, "self.writer.run_async", "call", "unresolved", ""),
        (6, "self.writer.run_async", "read", "local", "orch.py::Orch.writer"),
        (7, "self.writer.size", "read", "local", "orch.py::Orch.writer"),
    ]
    (read, _size) = [one for one in g.uses if one.user == "Orch.by_attribute" and one.kind == "read"]
    assert read.dispatch  # a subclass may set its own `writer`, as for the read alone
    assert sites(g, "orch.py::by_singleton") == [
        (9, "AGENT.run_async", "call", "unresolved", ""),
        (9, "AGENT.run_async", "read", "local", "agent.py::AGENT"),
    ]
    assert sites(g, "orch.py::by_method", "call", "read") == [
        (11, "a.step.__name__.upper", "call", "unresolved", ""),
        (11, "a.step.__name__.upper", "read", "local", "agent.py::Agent.step"),
    ]
    assert g.callers("orch.py::Orch.writer") == g.callers("agent.py::AGENT") == g.callers("agent.py::Agent.step") == ()
    assert g.callers("agent.py::Agent.run_async") == ()  # at least: no graph tells what `writer` holds
    assert g.used_by("agent.py::AGENT") == ("orch.py::by_singleton",)


def test_an_object_whose_type_goes_past_a_class_is_of_no_known_class() -> None:
    """The fix of calls past a definition found it: `asked = Draft.model_validate(d)` was read as an object `Draft`'s
    constructor made, so `asked.files` reached `Draft.files` and `asked.save()` the outside base's: a call past the
    class read as a call of it. Never guess: what an outside factory or a classmethod returns, or a type named past a
    class (`Draft.Missing`), has no class here, so its members reach nothing a graph resolves, and only a call of one
    is kept. A class's own constructor, and a factory defined here, read as before."""
    g = graph(
        {
            "m.py": (
                "from pydantic import BaseModel\n"
                "class Draft(BaseModel):\n"
                "    files: list = []\n"
                "    @classmethod\n"
                "    def make(cls):\n"
                "        return cls()\n"
                "def load(d):\n"
                "    asked = Draft.model_validate(d)\n"
                "    asked.files\n"
                "    asked.save()\n"
                "    Draft.model_validate(d).files\n"
                "    made = Draft.make()\n"
                "    made.files\n"
                "    ok = Draft()\n"
                "    ok.files\n"
                "    typed: Draft.Missing = d\n"
                "    typed.files\n"
            )
        }
    )
    objects = [one for one in sites(g, "m.py::load") if one[1].split(".")[0] in ("asked", "made", "ok", "typed")]
    assert objects == [
        (10, "asked.save", "call", "unresolved", ""),
        (15, "ok.files", "read", "local", "m.py::Draft.files"),
    ]
    assert not [one for one in sites(g, "m.py::load") if one[1] == "Draft.model_validate().files"]


def test_a_decorator_past_a_variable_or_a_function_reads_it_and_calls_what_no_graph_resolves() -> None:
    """The outside report on 0.4.1: `@app.get("/")` was a use of the variable `app` as a decorator, and `@cli.group()`
    a call of the function `cli`: each reads what it reaches. What decorates past the function is unresolved; past
    `app`, made by an outside class's constructor at the module's top, it is that class's, outside the repository
    (codegraph 0.5.0, item 1), and `app` is read by the name written up to it."""
    g = graph(
        {
            "web.py": (
                "import click\nfrom fastapi import FastAPI\napp = FastAPI()\n"
                "@click.group()\ndef cli():\n    pass\n"
                "@app.get('/')\ndef index():\n    return 1\n"
                "@cli.group()\ndef sub():\n    pass\n"
            )
        }
    )
    assert sites(g, "web.py::index") == [
        (7, "app", "read", "local", "web.py::app"),
        (7, "app.get", "decorator", "external", ""),
    ]
    assert sites(g, "web.py::sub") == [
        (10, "cli.group", "decorator", "unresolved", ""),
        (10, "cli.group", "read", "local", "web.py::cli"),
    ]
    assert g.callers("web.py::cli") == g.callers("web.py::app") == ()


def test_a_call_past_several_members_a_class_s_bases_give_reads_each() -> None:
    """Where `lookup` gives several definitions and parts of the name are left past them, each is read, and the call
    reaches nothing a graph resolves, once."""
    g = graph(
        {
            "m.py": (
                "class B:\n    def k(self):\n        pass\n"
                "class C:\n    def k(self):\n        pass\n"
                "class D(B, C):\n    pass\n"
                "def go():\n    D.k.cache_clear()\n"
            )
        }
    )
    assert sites(g, "m.py::go") == [
        (10, "D.k.cache_clear", "call", "unresolved", ""),
        (10, "D.k.cache_clear", "read", "local", "m.py::B.k"),
        (10, "D.k.cache_clear", "read", "local", "m.py::C.k"),
    ]


def test_a_call_whose_name_reaches_its_definition_whole_stays_a_call_of_it() -> None:
    """A guard for the rule above, right before it too: `self.handler()` calls what the attribute holds, and `f()` the
    function, as before; a stop at a module, `keys.load()` of a withheld one, still reaches its file (above)."""
    g = graph(
        {
            "m.py": (
                "class A:\n    def __init__(self, handler):\n        self.handler = handler\n"
                "    def go(self):\n        self.handler()\n"
                "def f():\n    pass\n"
                "def g():\n    f()\n"
            )
        }
    )
    assert sites(g, "m.py::A.go") == [(5, "self.handler", "call", "local", "m.py::A.handler")]
    assert [one.user_id for one in g.callers("m.py::A.handler")] == ["m.py::A.go"]
    assert [one.user_id for one in g.callers("m.py::f")] == ["m.py::g"]


def test_a_dotted_name_whose_first_part_the_module_also_assigns_reaches_nothing() -> None:
    """`import pkg.mod` binds `pkg`, and `pkg = None` binds it again: which runs last is not followed, so `pkg.mod.f`
    is unknown, as the plain name is (found reviewing `_Uses._top`: the dotted name read the import's file)."""
    files = {"pkg/__init__.py": "", "pkg/mod.py": "def f():\n    pass\n"}
    g = graph(files | {"m.py": "import pkg.mod\npkg = None\ndef g():\n    pkg.mod.f()\n"})
    assert sites(g, "m.py::g") == [(4, "pkg.mod.f", "call", "unresolved", "")]


POSSIBLE = {
    "repo.py": (
        "class Repo:\n"
        "    def __init__(self):\n"
        "        pass\n"
        "    def get_user(self):\n"
        "        pass\n"
        "class Config:\n"
        "    pass\n"
    ),
    "service.py": (
        "from repo import Repo\n\n"
        "def load(r):\n"
        "    return r.get_user()\n\n"
        "def make(factory):\n"
        "    return factory.Repo()\n\n"
        "def known(r: Repo):\n"
        "    return r.get_user()\n"
    ),
    "web.py": "import service\n\ndef page(s):\n    return s.get_user()\n",
    "other.py": "from repo import Config\n\ndef fetch(x):\n    return x.get_user()\n",
    "far.py": "def fetch(x):\n    return x.get_user()\n",
    "tests/test_service.py": "import service\n\ndef test_load(r):\n    r.get_user()\n",
}


def test_possible_callers_are_the_unresolved_calls_named_like_it_in_the_files_that_reach_it() -> None:
    """adk-review (amb #1180, the owner's approval of 2026-12-09): codegraph_rag's possible callers, in the core. A
    call no graph resolves whose name as written ends in the definition's (an untyped parameter's method) may run it:
    listed where its file reaches the definition's by imports, on through each importer (web.py through service.py),
    never where an import of the definition's file takes another of its definitions alone (other.py takes Config), nor
    in a file that reaches it not at all (far.py). A resolved call is a caller, never a possible one; a class's
    `__init__` is called by the class's name. Tests left apart unless asked."""
    g = graph(POSSIBLE)
    found = g.possible_callers("repo.py::Repo.get_user")
    assert [(one.path, one.user, one.line, one.name) for one in found] == [
        ("service.py", "load", 4, "r.get_user"),
        ("web.py", "page", 4, "s.get_user"),
    ]
    assert all(one.status == "unresolved" for one in found)
    assert [one.path for one in g.possible_callers("repo.py::Repo.get_user", tests=True)] == [
        "service.py",
        "tests/test_service.py",
        "web.py",
    ]
    assert [(one.user, one.name) for one in g.possible_callers("repo.py::Repo.__init__")] == [("make", "factory.Repo")]
    assert [one.user_id for one in g.callers("repo.py::Repo.get_user")] == ["service.py::known"]


def test_possible_callers_are_leads_never_callers_nor_uses() -> None:
    """They are listed apart: nothing tells what object such a call is on, so `callers`, `used_by` and `uses_of` keep
    none of them (amb #1180)."""
    g = graph(POSSIBLE)
    leads = set(g.possible_callers("repo.py::Repo.get_user", tests=True))
    assert leads
    assert not leads & set(g.callers("repo.py::Repo.get_user", tests=True))
    assert not leads & set(g.uses_of("repo.py::Repo.get_user", tests=True))
    assert "service.py::load" not in g.used_by("repo.py::Repo.get_user", tests=True)


def test_possible_callers_reach_a_file_that_holds_a_caller_though_it_imports_none_of_its_file() -> None:
    """A call that dispatches to a base's method may run a subclass's override, in a file the caller never imports:
    the file holding that caller is in scope, as codegraph_rag scopes them (`callers`' files)."""
    g = graph(
        {
            "base.py": "class Base:\n    def step(self):\n        pass\n",
            "sub.py": "from base import Base\n\nclass Sub(Base):\n    def step(self):\n        pass\n",
            "run.py": "from base import Base\n\ndef go(b: Base, x):\n    b.step()\n    x.step()\n",
        }
    )
    assert [one.user_id for one in g.callers("sub.py::Sub.step")] == ["run.py::go"]
    assert [(one.path, one.name) for one in g.possible_callers("sub.py::Sub.step")] == [("run.py", "x.step")]


#: A src layout with no configuration: no run of the test puts `src` on its path, so its imports read as outside.
SRC = {
    "src/pkg/__init__.py": "",
    "src/pkg/mod.py": "def total():\n    return 1\n",
    "tests/test_mod.py": "from pkg.mod import total\nfrom pkg import mod\nimport pkg.mod\n",
}
#: What makes `src` an install root: a packaged project's.
PACKAGED = {"pyproject.toml": '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'}


def test_an_import_outside_that_a_file_here_would_answer_off_the_path_is_a_lead_its_status_kept() -> None:
    """adk-review (amb #1237 item 8, #1247, yes in #1249; the owner's approval of 2026-12-15): with no configuration,
    `src/pkg/mod.py` is on no test's path, so `from pkg.mod import total` is `external`, and stays so; `off_path` says
    apart which files would answer it, were their folder on the path, a package by its `__init__.py`. Each import once,
    by its path, line and module as written; derived from the records, never kept in the graph's JSON."""
    g = graph(SRC)
    assert {one.status for one in g.imports} == {"external"}
    assert g.off_path() == (
        OffPath("tests/test_mod.py", 1, "pkg.mod", ("src/pkg/mod.py",)),
        OffPath("tests/test_mod.py", 2, "pkg", ("src/pkg/__init__.py",)),
        OffPath("tests/test_mod.py", 3, "pkg.mod", ("src/pkg/mod.py",)),
    )
    assert Graph.from_json(g.to_json()).off_path() == g.off_path()


def test_every_file_that_would_answer_is_listed_but_one_not_parsed_and_a_stub() -> None:
    """Each file that would answer, a package's `__init__.py` too; never one not parsed (a syntax error, a withheld
    file), nor a stub, `.pyi`, which no run imports. An import of two names from one module is one lead."""
    files = {
        "src/pkg/mod.py": "def total():\n    return 1\n",
        "vendor/pkg/mod/__init__.py": "",
        "build/lib/pkg/mod.py": "def total():\n    return 2\n",
        "old/pkg/mod.py": "def (:\n",
        "kept/pkg/mod.py": "",
        "stubs/pkg/mod.pyi": "def total() -> int: ...\n",
        "tests/test_mod.py": "from pkg.mod import total, total as again\n",
    }
    g = build(files, commit="abc123", tests=looks_like_test, unread={"kept/pkg/mod.py": "holds a key"})
    answers = ("build/lib/pkg/mod.py", "src/pkg/mod.py", "vendor/pkg/mod/__init__.py")
    assert g.off_path() == (OffPath("tests/test_mod.py", 1, "pkg.mod", answers),)


#: At each folder, CPython 3.14's path finder takes a package's `__init__.py`, else a module, else a folder of neither.
PASSED_OVER = {
    "same/pkg/mod.py": "",
    "same/pkg/mod/__init__.py": "",
    "loose/pkg/mod.py": "",
    "loose/pkg/mod/other.py": "",
    "shadow/pkg.py": "",
    "shadow/pkg/mod.py": "",
    "regular/pkg.py": "",
    "regular/pkg/__init__.py": "",
    "regular/pkg/mod.py": "",
    "tests/test_mod.py": "import pkg.mod\nimport mod\n",
}


def test_a_file_a_run_passes_over_at_its_folder_is_no_answer() -> None:
    """Never guessed, as CPython 3.14 takes them at one folder: a package's `__init__.py` before a module of its name,
    so `same/pkg/mod.py` is none for `pkg.mod` or `mod`, the package alone, nor where the package does not parse, as a
    run still takes it, and fails; a module before a folder of no `__init__.py`, so `shadow/pkg/mod.py` is none for
    `pkg.mod`, `pkg` being `shadow/pkg.py` and no package, though for `mod`, from `shadow/pkg`, it is. A folder of no
    `__init__.py` beside a module of its name stands in for nothing (`loose/pkg/mod.py`), nor does a module beside a
    package of its name (`regular/pkg.py`)."""
    assert graph(PASSED_OVER).off_path() == (
        OffPath(
            "tests/test_mod.py", 1, "pkg.mod", ("loose/pkg/mod.py", "regular/pkg/mod.py", "same/pkg/mod/__init__.py")
        ),
        OffPath(
            "tests/test_mod.py",
            2,
            "mod",
            ("loose/pkg/mod.py", "regular/pkg/mod.py", "same/pkg/mod/__init__.py", "shadow/pkg/mod.py"),
        ),
    )
    broken = {
        "broken/pkg/mod.py": "",
        "broken/pkg/mod/__init__.py": "def (:\n",
        "tests/test_mod.py": "import pkg.mod\n",
    }
    assert [one.status for one in graph(broken).imports] == ["external"]
    assert graph(broken).off_path() == ()


def test_a_resolved_import_a_relative_one_the_standard_library_s_and_one_through_a_package_here_are_no_leads() -> None:
    """An import a file here answers is no lead, nor a relative one, never outside; nor one whose top name is the
    standard library's, as link reads it (delta's `_standard`): for `import json`, `tools/json.py` is noise. Nor one
    through a package here on its path (a compiled `fast._native`): a copy elsewhere answers it only as a regular
    package put first on the path, never as a namespace copy (CPython 3.14)."""
    files = {
        **SRC,
        **PACKAGED,
        "tools/json.py": "",
        "tools/email/mime.py": "",
        "app/__init__.py": "",
        "app/fast/__init__.py": "",
        "app/run.py": "import json\nfrom email.mime import text\nfrom .gone import total\nimport app.fast._native\n",
        "build/app/fast/_native.py": "",
        "lib.py": "",
        "main.py": "import lib\n",
    }
    g = build(files, commit="abc123", tests=looks_like_test, config=PACKAGED)
    statuses = {(one.path, one.line): (one.status, bool(one.packages)) for one in g.imports}
    assert statuses[("tests/test_mod.py", 1)] == ("local", True)
    assert statuses[("main.py", 1)] == ("local", False)
    assert statuses[("app/run.py", 1)] == statuses[("app/run.py", 2)] == ("external", False)
    assert statuses[("app/run.py", 3)] == ("unresolved", False)
    assert statuses[("app/run.py", 4)] == ("external", True)
    assert g.off_path() == ()


#: A repository's interface, a source override of it, and test files, each test's parameter a fixture here: one defining
#: a fake beside its own test, one holding a fake the others take, a contract test that reaches no fake, and the ways a
#: fake may reach a call (a helper imported, a fixture requested, a test passing it into the code that calls it).
FAKES = {
    "repo.py": "class Repo:\n    def add(self):\n        pass\n\n    def store(self):\n        self.add()\n",
    "sql.py": "from repo import Repo\n\n\nclass SqlRepo(Repo):\n    def add(self):\n        pass\n",
    "svc.py": "from repo import Repo\n\n\ndef save(r: Repo):\n    r.add()\n",
    "tests/test_r.py": (
        "import pytest\nfrom repo import Repo\n\n\nclass FakeRepo(Repo):\n    def add(self):\n        pass\n\n\n"
        "@pytest.fixture\ndef repo():\n    return FakeRepo()\n\n\ndef test_own(repo: Repo):\n    repo.add()\n"
    ),
    "tests/fakes.py": "from repo import Repo\n\n\nclass Fake(Repo):\n    def add(self):\n        pass\n",
    "tests/helpers.py": "from fakes import Fake\n\n\ndef made():\n    return Fake()\n",
    "tests/test_contract.py": (
        "import pytest\nfrom repo import Repo\nfrom sql import SqlRepo\n\n\n@pytest.fixture\ndef repo():\n"
        "    return SqlRepo()\n\n\ndef test_x(repo: Repo):\n    repo.add()\n"
    ),
    "tests/test_helped.py": (
        "import helpers\nfrom repo import Repo\n\n\ndef test_h():\n    r: Repo = helpers.made()\n    r.add()\n"
    ),
    "tests/conftest.py": (
        "import pytest\nfrom fakes import Fake\n\n\n@pytest.fixture\ndef faked():\n    return Fake()\n"
    ),
    "tests/test_fixture.py": "from repo import Repo\n\n\ndef test_f(faked: Repo):\n    faked.add()\n",
    "tests/test_svc.py": "from fakes import Fake\nfrom svc import save\n\n\ndef test_s():\n    save(Fake())\n",
}


def test_a_test_file_s_override_is_no_dispatch_target_of_a_call_that_cannot_reach_it() -> None:
    """codegraph 0.5.0, adk-review's code map (amb #1214/#1215): adk-review's one wrong caller of 40 sampled was a
    contract test's `repo.add(...)` linked to another test file's `FakeRepo.add` (task-service 57d8b00950,
    tests/contract/test_task_repository_interface.py:50), as a dispatching call ran every override wherever it was.
    A test file's override runs only where its object can come: a file that reaches both the call's file and the
    override's, by imports and fixture requests (the call's own, the fake's own, or a test handing one to the other).
    A source file's override is untouched."""
    g = graph(FAKES)
    fake = "tests/test_r.py::FakeRepo.add"
    assert {one.user_id for one in g.callers(fake, tests=True)} == {"tests/test_r.py::test_own", "repo.py::Repo.store"}
    assert "tests/test_contract.py::test_x" not in {one.user_id for one in g.uses_of(fake, tests=True)}
    assert "tests/test_contract.py::test_x" not in g.used_by(fake, tests=True)
    assert "tests/test_contract.py::test_x" in {one.user_id for one in g.callers("sql.py::SqlRepo.add", tests=True)}


def test_a_fake_reached_through_a_helper_a_fixture_or_a_test_handing_it_on_still_runs() -> None:
    """The same rule keeps every way a fake may come: the call's file imports a helper that imports it (on through
    each file), requests a fixture whose file reaches it, or the fake's file, or a test, reaches the call's code and
    may hand the fake to it (`save(Fake())`, `Repo.store`'s `self.add()` on a fake's object)."""
    g = graph(FAKES)
    callers = {one.user_id for one in g.callers("tests/fakes.py::Fake.add", tests=True)}
    assert callers == {
        "repo.py::Repo.store",
        "svc.py::save",
        "tests/test_fixture.py::test_f",
        "tests/test_helped.py::test_h",
    }


def test_a_test_file_s_override_is_kept_where_the_call_s_ways_are_unknown() -> None:
    """Never guessed: where the call's file reaches a file not parsed, or requests a fixture no fixture here answers (a
    plugin's, or one `pytest_plugins` names, which are not followed), what it may be handed is unknown, and every
    override stays a target."""
    files = {
        **FAKES,
        "tests/test_contract.py": FAKES["tests/test_contract.py"].replace(
            "import pytest\n", "import pytest\nimport broken\n"
        ),
        "tests/broken.py": "def (:\n",
        "tests/test_plugin.py": "from repo import Repo\n\n\ndef test_p(plugged: Repo):\n    plugged.add()\n",
    }
    g = graph(files)
    callers = {one.user_id for one in g.callers("tests/test_r.py::FakeRepo.add", tests=True)}
    assert {"tests/test_contract.py::test_x", "tests/test_plugin.py::test_p"} <= callers


# A call's arguments and a use's last line (codegraph 0.5.0, items 3 and 13, amb #1247)


def _shaped(g: Graph, user: str) -> list[tuple]:
    return [(one.line, one.last, one.name, one.kind, one.arguments) for one in g.uses if one.user_id == user]


def test_a_call_keeps_its_arguments_as_written_in_order() -> None:
    """`""` positional, a keyword's name, `*` and `**`; a keyword before `*rest` stays where written, as Python takes
    it (CPython 3.14: `f(x=1, *[2, 3])` passes `(2, 3)` and `x`)."""
    text = (
        "def f(*a, **k): pass\n"
        "class C:\n"
        "    def m(self, *a, **k): pass\n"
        "def go(x, opts, rest):\n"
        "    f(1, x, key=2, **opts)\n"
        "    f(key=1, *rest)\n"
        "    C().m(1)\n"
        "    x.run(*rest)\n"
        "    f()\n"
    )
    assert [
        (line, name, kind, arguments)
        for line, _last, name, kind, arguments in _shaped(graph({"m.py": text}), "m.py::go")
    ] == [
        (5, "f", "call", ("", "", "key", "**")),
        (6, "f", "call", ("key", "*")),
        (7, "C", "call", ()),
        (7, "C().m", "call", ("",)),
        (8, "x.run", "call", ("*",)),
        (9, "f", "call", ()),
    ]


def test_only_a_call_holds_arguments_and_the_read_beside_one_past_a_definition_takes_none() -> None:
    """`f.cache_clear(1)` reads `f` and calls what no graph resolves: the read is no call; a decorator's call is the
    decorated definition's use, a call Python makes with the definition, and holds none."""
    text = "import functools\n@functools.cache\ndef f(): pass\n"
    text += "@functools.lru_cache(maxsize=2)\ndef g(): f.cache_clear(1)\n"
    g = graph({"m.py": text})
    assert [(name, kind, arguments) for _line, _last, name, kind, arguments in _shaped(g, "m.py::g")] == [
        ("functools.lru_cache", "decorator", ()),
        ("f.cache_clear", "call", ("",)),
        ("f.cache_clear", "read", ()),
    ]


def test_a_use_s_last_line_is_where_its_expression_ends() -> None:
    """A call to its closing parenthesis, a dotted name read over lines to its last part, a name on its own line."""
    text = "import os\ndef go(a):\n    os.path.join(\n        a,\n        'b',\n    )\n    return (os\n        .sep)\n"
    assert [
        (line, last, name) for line, last, name, _kind, _arguments in _shaped(graph({"m.py": text}), "m.py::go")
    ] == [
        (3, 6, "os.path.join"),
        (7, 8, "os.sep"),
    ]


def test_two_calls_of_one_name_on_one_line_are_two_records() -> None:
    """Each keeps its own arguments: before 0.5.0 they were one record."""
    g = graph({"m.py": "def f(*a): pass\ndef go():\n    f(1) + f(1, 2)\n"})
    assert [arguments for _line, _last, _name, _kind, arguments in _shaped(g, "m.py::go")] == [("",), ("", "")]


def test_a_fixture_request_and_a_string_s_import_end_on_their_line() -> None:
    files = {
        "conftest.py": "import pytest\n@pytest.fixture\ndef db(): return 1\n",
        "test_m.py": "import importlib\ndef test_x(db):\n    importlib.import_module(\n        'json')\n",
    }
    held = {(one.name, one.kind): (one.line, one.last) for one in graph(files).uses if one.path == "test_m.py"}
    assert held[("db", "fixture")] == (2, 2) and held[("json", "import")] == (3, 4)


#: A property with a setter, a cached_property, a plain method, and a subclass's property over the base's.
PROPERTIES = {
    "lib.py": (
        "from functools import cached_property\n\n\nclass C:\n    @property\n    def size(self):\n        return 1\n\n"
        "    @size.setter\n    def size(self, value):\n        pass\n\n    @cached_property\n    def total(self):\n"
        "        return 2\n\n    def plain(self):\n        return self.size\n\n\n"
        "class D(C):\n    @property\n    def size(self):\n        return 3\n"
    ),
    "app.py": (
        "from lib import C\n\n\ndef read(c: C):\n    return c.size + c.total\n\n\n"
        "def write(c: C):\n    c.size = 3\n\n\ndef passed(c: C):\n    return c.plain\n"
    ),
}


def test_a_read_of_a_property_or_a_cached_property_is_a_call_of_its_getter() -> None:
    """amb #1247, #1249 (codegraph 0.5.0, part B2): reading `c.size` runs the getter of a property or a
    cached_property (CPython 3.14), so each `read` reaching one is among its `callers`, as a call is, an override's
    by dispatch too, and the getter among the reader's `callees`; the record stays a `read`. A plain method read is
    a value, never a call; a setter's write is no use (a limit named in the guide)."""
    g = graph(PROPERTIES)
    assert sorted(one.user_id for one in g.callers("lib.py::C.size")) == ["app.py::read", "lib.py::C.plain"]
    assert sorted(one.user_id for one in g.callers("lib.py::D.size")) == ["app.py::read", "lib.py::C.plain"]
    assert [one.user_id for one in g.callers("lib.py::C.total")] == ["app.py::read"]
    assert {one.kind for one in g.callers("lib.py::C.size")} == {"read"}
    assert g.callers("lib.py::C.plain") == ()
    assert {one.symbol for one in g.callees("app.py::read")} == {"lib.py::C.size", "lib.py::C.total"}
    assert not [one for one in g.uses if one.user == "write" and one.symbol == "lib.py::C.size"]


#: A protocol of a method and an annotated attribute; a class that has both, one that lacks the attribute, one that
#: names the protocol as its base, and calls through the protocol, one in a test.
PROTOCOLS = {
    "shapes.py": (
        "from typing import Protocol\n\n\nclass Sized(Protocol):\n    name: str\n\n    def size(self) -> int: ...\n\n\n"
        "class Box:\n    def __init__(self):\n        self.name = 'box'\n\n    def size(self):\n        return 1\n\n\n"
        "class Partial:\n    def size(self):\n        return 2\n\n\n"
        "class Nominal(Sized):\n    name = 'n'\n\n    def size(self):\n        return 3\n\n\n"
        "class Named(Protocol):\n    name: str\n\n    def size(self) -> int: ...\n"
    ),
    "app.py": "from shapes import Sized\n\n\ndef measure(s: Sized):\n    return s.size()\n",
    "tests/test_app.py": "from shapes import Sized\n\n\ndef test_m(s: Sized):\n    assert s.size()\n",
}


def test_protocol_callers_are_the_calls_through_a_protocol_a_class_meets_by_its_members_leads_never_callers() -> None:
    """amb #1247, #1249 (part B2): a call through a `typing.Protocol`'s method runs the method of whatever object it is
    given, so where a class defines, by `lookup`, every member the protocol declares, its methods and its annotated
    attributes, each call reaching the protocol's method may run the class's: leads, never callers, as nothing says the
    object is of that class (CPython 3.14 runs `Box.size` for `measure(Box())`). One that lacks a member meets it not;
    one that names the protocol as its base is reached by dispatch already, a caller; a protocol meeting another runs
    nothing of its own. Tests apart unless asked."""
    g = graph(PROTOCOLS)
    leads = g.protocol_callers("shapes.py::Box.size")
    assert [(one.path, one.user, one.line, one.name) for one in leads] == [("app.py", "measure", 5, "s.size")]
    assert [one.path for one in g.protocol_callers("shapes.py::Box.size", tests=True)] == [
        "app.py",
        "tests/test_app.py",
    ]
    assert g.callers("shapes.py::Box.size") == ()
    assert g.protocol_callers("shapes.py::Partial.size") == ()
    assert [one.user_id for one in g.callers("shapes.py::Nominal.size")] == ["app.py::measure"]
    assert g.protocol_callers("shapes.py::Nominal.size") == ()
    assert g.protocol_callers("shapes.py::Sized.size") == ()
    assert g.protocol_callers("shapes.py::Named.size") == ()
    assert g.protocol_callers("shapes.py::Box.__init__") == ()


def test_a_quoted_none_in_a_union_is_none_as_typing_reads_it_and_none_in_a_bar_union() -> None:
    """Review round 1 of 0.5.0 (one rule with sign.py's `_optional`): `Union[Repo, "None"]` is `Repo | None`, as
    `typing.get_type_hints` evaluates a union's members as forward references (CPython 3.14), so a parameter declared
    so is a `Repo`; `Repo | "None"` raises TypeError where evaluated, and declares no class."""
    text = (
        "from typing import Union\n"
        "class Repo:\n    def save(self): pass\n"
        "def kept(r: Union[Repo, 'None']):\n    r.save()\n"
        "def bar(r: 'Repo | \"None\"'):\n    r.save()\n"
        "def plain(r):\n    r.save()\n"
    )
    g = graph({"m.py": text})
    assert [(one.status, one.symbol) for one in g.uses if one.user == "kept" and one.kind == "call"] == [
        ("local", "m.py::Repo.save")
    ]
    calls = {
        user: [(one.status, one.symbol) for one in g.uses if one.user == user and one.kind == "call"]
        for user in ("bar", "plain")
    }
    assert calls["bar"] == calls["plain"] == [("unresolved", "")]  # as an undeclared parameter's
