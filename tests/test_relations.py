"""Which tests reach a file, what a class inherits, and the queries a tool asks."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import graph

from codegraph import Graph

FILES = {
    "app/__init__.py": "from app.core import Engine\n",
    "app/core.py": "class Base: pass\nclass Engine(Base):\n    def run(self): pass\n",
    "app/cli.py": "from app.core import Engine\nimport app.store as store\nclass Tool(store.Saver): pass\n",
    "app/store.py": "from app import core\nclass Saver: pass\n",
    "app/web.py": "from app import core\n",
    "tests/test_cli.py": "from app.cli import Tool\n",
    "tests/test_store.py": "x = 1\n",
}


def test_a_test_reaches_what_it_imports_and_a_file_its_name_names() -> None:
    covers = {(one.test, one.target, one.via) for one in graph(FILES).covers}
    assert ("tests/test_cli.py", "app/cli.py", "imports") in covers
    assert ("tests/test_store.py", "app/store.py", "name") in covers


def test_a_class_names_its_parents_resolved_through_its_imports() -> None:
    g = graph(FILES)
    assert g.parents("app/core.py::Engine") == ("app/core.py::Base",)
    assert g.parents("app/cli.py::Tool") == ("app/store.py::Saver",)


def test_a_class_named_as_its_base_inherits_the_name_as_it_stood_never_itself() -> None:
    """The Graphify audit: `class Request(Request)` read as its own parent, as CPython's own tests hold one. A base is
    read before the class's name is bound: the import's, and as written where that is no file here."""
    g = graph(
        {
            "base.py": "class Request:\n    pass\n",
            "wrappers.py": "from base import Request\nclass Request(Request):\n    pass\n",
            "outside.py": "from werkzeug.wrappers import Request\nclass Request(Request):\n    pass\n",
        }
    )
    assert g.parents("wrappers.py::Request") == ("base.py::Request",)
    assert g.parents("outside.py::Request") == ("Request",)


def test_a_class_named_as_an_earlier_one_of_its_module_has_an_unknown_base() -> None:
    """The code review of 0.2.5: `class Request(Request)` after a local `class Request` took the import the local class
    had shadowed, where Python's base is the local one, which shares the class's id."""
    files = {"base.py": "class Request:\n    a = 1\n"}
    g = graph(
        {**files, "m.py": "from base import Request\nclass Request:\n    pass\nclass Request(Request):\n    pass\n"}
    )
    assert [one.target for one in g.inherits if one.symbol == "m.py::Request"] == [""]
    assert g.lookup("m.py::Request", "a") == ()


def test_a_base_a_module_both_defines_and_imports_is_left_as_written() -> None:
    """The code review of 0.2.5: the module's own definition won, where an import binds the name too."""
    g = graph(
        {"base.py": "class B:\n    pass\n", "m.py": "class B:\n    pass\nfrom base import B\nclass X(B):\n    pass\n"}
    )
    assert g.parents("m.py::X") == ("B",)


def test_a_class_defined_again_holds_only_what_the_later_definition_holds() -> None:
    """adk-review's member cases (amb #764), against CPython: `class A: def run` then `class A: def go` gave `A.run`,
    where Python binds the later class, which has no `run`. Its bases and its methods' attributes go with it."""
    twice = "class A:\n    def run(self):\n        return 1\n\n\nclass A:\n    def go(self):\n        return 2\n"
    g = graph({"m.py": twice})
    assert (g.lookup("m.py::A", "run"), g.lookup("m.py::A", "go")) == ((), ("m.py::A.go",))
    based = "class B: pass\nclass C: pass\nclass A(B):\n    def __init__(self):\n        self.x = 1\n"
    based += "class A(C):\n    pass\n"
    g = graph({"n.py": based})
    assert (g.parents("n.py::A"), g.lookup("n.py::A", "x")) == (("n.py::C",), ())
    branches = "import sys\nif sys.platform == 'win32':\n    class A:\n        def win(self): pass\nelse:\n"
    g = graph({"o.py": branches + "    class A:\n        def posix(self): pass\n"})
    assert (g.lookup("o.py::A", "win"), g.lookup("o.py::A", "posix")) == (("o.py::A.win",), ("o.py::A.posix",))


def test_a_member_is_looked_up_through_the_bases_to_each_nearest_definition() -> None:
    """adk-spec's `_member_of` and Graphify's `_overridden_members` walk the bases by hand. The class's own, else the
    nearest up each base, every one where a diamond gives two (Python's order picks `Mid.stop`, never guessed here);
    an attribute a base's method sets counts; a base outside the repository stops its line; a cycle ends."""
    files = {
        "pkg/base.py": "class Base:\n    def run(self): pass\n    def stop(self): pass\n",
        "pkg/mid.py": "from pkg.base import Base\nclass Mid(Base):\n    def stop(self): pass\n",
        "pkg/left.py": "from pkg.base import Base\nclass Left(Base):\n"
        "    def __init__(self):\n        self.state = 1\n",
        "app.py": "from pkg.mid import Mid\nfrom pkg.left import Left\nfrom outside import Mixin\n"
        "class Sub(Mid, Left, Mixin):\n    def own(self): pass\n",
        "a.py": "from b import B\nclass A(B):\n    pass\n",
        "b.py": "from a import A\nclass B(A):\n    pass\n",
    }
    g = graph(files)
    assert g.lookup("app.py::Sub", "own") == ("app.py::Sub.own",)
    assert g.lookup("app.py::Sub", "run") == ("pkg/base.py::Base.run",)
    assert g.lookup("app.py::Sub", "stop") == ("pkg/base.py::Base.stop", "pkg/mid.py::Mid.stop")
    assert g.lookup("app.py::Sub", "state") == ("pkg/left.py::Left.state",)
    assert g.lookup("app.py::Sub", "missing") == ()
    assert g.lookup("a.py::A", "anything") == ()


def test_the_users_of_a_file_take_its_definitions_through_a_re_export_too() -> None:
    """adk-spec (amb #749, #755): `from pkg import Engine`, Engine in pkg/core.py, is no importer of pkg/core.py, so a
    reading's reach missed every caller behind a package's re-export. `importers` keeps its binding semantics."""
    files = {
        "pkg/__init__.py": "from .core import Engine\n",
        "pkg/core.py": "class Engine: pass\n",
        "app/cli.py": "from pkg import Engine\n",
        "app/direct.py": "from pkg.core import Engine\n",
        "tests/test_cli.py": "from pkg import Engine\n",
    }
    g = graph(files)
    assert g.importers("pkg/core.py") == ("app/direct.py", "pkg/__init__.py")
    assert g.users("pkg/core.py") == ("app/cli.py", "app/direct.py", "pkg/__init__.py")
    assert g.users("pkg/core.py", tests=True)[-1] == "tests/test_cli.py"


def test_the_open_bases_of_a_class_are_those_no_class_here_answers() -> None:
    """adk-spec (amb #752, #756): lookup gave nothing for a member a base outside the repository may define, or one
    the repository makes otherwise than as a class, `Base = declarative_base()`, and did not say so."""
    files = {
        "models.py": "from sqlalchemy.orm import declarative_base\nBase = declarative_base()\n"
        "class User(Base):\n    pass\n",
        "errors.py": "class AppError(Exception):\n    pass\n",
        "app.py": "from models import User\nfrom errors import AppError\nfrom pydantic import BaseModel\n"
        "class Admin(User, AppError):\n    pass\nclass Form(BaseModel):\n    pass\nclass Plain:\n    pass\n",
    }
    g = graph(files)
    assert g.open_bases("app.py::Admin") == ("Exception", "models.py::Base")
    assert g.open_bases("app.py::Form") == ("pydantic.BaseModel",)
    assert g.open_bases("app.py::Plain") == ()
    assert g.lookup("app.py::Admin", "query") == ()


def test_an_open_base_is_named_by_its_import_and_one_no_name_writes_is_still_a_base() -> None:
    """adk-spec (amb #766): `from requests.exceptions import ConnectionError` gave `ConnectionError`, read as Python's
    own; and `class Point(namedtuple(...))` recorded no base, so open_bases said none. A call is written by its
    callee, never its arguments; a name two imports bind differently stays as written."""
    source = (
        "from collections import namedtuple\nfrom requests.exceptions import ConnectionError\n"
        "import requests.exceptions as rex\nfrom pydantic import BaseModel as BM\nfrom a import X\nfrom b import X\n"
        "class Down(ConnectionError): pass\nclass H(rex.HTTPError): pass\nclass M(BM): pass\n"
        "class E(Exception): pass\nclass Two(X): pass\nclass P(namedtuple('P', 'x y')): pass\n"
        "class S(*mixins): pass\nclass D(Base[int][str]): pass\n"
    )
    g = graph({"m.py": source})
    found = {name: g.open_bases(f"m.py::{name}") for name in ("Down", "H", "M", "E", "Two", "P", "S", "D")}
    assert found == {
        "Down": ("requests.exceptions.ConnectionError",),
        "H": ("requests.exceptions.HTTPError",),
        "M": ("pydantic.BaseModel",),
        "E": ("Exception",),
        "Two": ("X",),
        "P": ("namedtuple()",),
        "S": ("<expression>",),
        "D": ("Base",),
    }
    assert g.parents("m.py::P") == ("namedtuple()",) and "x y" not in g.to_json()


def test_a_name_gives_every_definition_it_could_be() -> None:
    g = graph({**FILES, "other/core.py": "class Engine: pass\n"})
    assert [one.id for one in g.definition("Engine")] == ["app/core.py::Engine", "other/core.py::Engine"]
    assert [one.id for one in g.definition("Engine.run")] == ["app/core.py::Engine.run"]
    assert [one.id for one in g.definition("app.core.Engine")] == ["app/core.py::Engine"]


def test_importers_leave_tests_apart_and_may_be_followed_on() -> None:
    g = graph(FILES)
    assert g.importers("app/core.py") == ("app/__init__.py", "app/cli.py", "app/store.py", "app/web.py")
    assert "tests/test_cli.py" in g.importers("app/cli.py", tests=True)
    assert "tests/test_cli.py" not in g.importers("app/cli.py")
    assert set(g.importers("app/store.py", transitive=True)) == {"app/cli.py"}


def test_the_tests_for_a_file_are_those_that_import_or_name_it_and_on_through_other_files() -> None:
    g = graph(FILES)
    assert g.tests_for("app/cli.py") == ("tests/test_cli.py",)
    assert g.tests_for("app/core.py") == ()
    assert g.tests_for("app/core.py", transitive=True) == ("tests/test_cli.py",)
    assert g.tests_for("app/store.py", transitive=True) == ("tests/test_cli.py", "tests/test_store.py")


def test_importers_and_tests_for_count_an_ambiguous_imports_candidates_only_when_asked() -> None:
    """adk-review's proposal P2: an import two files answer is ambiguous, and binding semantics count it for neither,
    as adk-review asked and adk-spec reads; `candidates=True` counts it for each, a "may" answer. CPython 3.14: `-m
    c.run` from a/b imports a/b/m.py, `-m b.c.run` from a imports a/m.py, each candidate some run's (ruview's 36
    ambiguous imports: 22 importer edges more, 21 confirmed by some run, and 14 test importers, all confirmed)."""
    files = {"a/m.py": "", "a/b/m.py": "", "a/b/c/run.py": "import m\n", "a/b/c/test_run.py": "import m\n"}
    files |= {"a/b/c/user.py": "import run\n", "a/b/c/test_user.py": "import user\n"}
    g = graph(files)
    assert g.importers("a/m.py", tests=True) == () and g.tests_for("a/m.py", transitive=True) == ()
    assert g.importers("a/m.py", candidates=True) == ("a/b/c/run.py",)
    assert g.importers("a/b/m.py", tests=True, candidates=True) == ("a/b/c/run.py", "a/b/c/test_run.py")
    assert g.importers("a/m.py", transitive=True, candidates=True) == ("a/b/c/run.py", "a/b/c/user.py")
    assert g.tests_for("a/m.py", candidates=True) == ("a/b/c/test_run.py",)
    reached = g.tests_for("a/m.py", transitive=True, candidates=True)
    assert reached == ("a/b/c/test_run.py", "a/b/c/test_user.py")


def test_a_test_file_is_no_bridge_to_what_it_imports() -> None:
    """Measured on adk-spec: every test imports conftest.py, which imports the CLI, and so every test reached every
    file."""
    bridged = {**FILES, "tests/conftest.py": "import app.web\n", "tests/test_other.py": "from conftest import x\n"}
    reached = graph(bridged).tests_for("app/core.py", transitive=True)
    assert "tests/conftest.py" in reached and "tests/test_other.py" not in reached


def test_words_find_the_names_that_share_them_most_first() -> None:
    found = [(symbol.id, shared) for symbol, shared in graph(FILES).matching("Run the engine's saver")]
    assert found == [("app/core.py::Engine.run", 2), ("app/core.py::Engine", 1), ("app/store.py::Saver", 1)]


def test_matching_is_a_plain_lookup_that_counts_the_files_own_name() -> None:
    """Weighing words, and leaving tests out, are the caller's policy (the owner's call, 27 November 2026)."""
    g = graph({**FILES, "tests/test_engine_runs.py": "def test_the_engine_runs(): pass\n"})
    assert any(symbol.path.startswith("tests/") for symbol, _shared in g.matching("the engine runs"))
    assert "app/store.py::Saver" in {symbol.id for symbol, _shared in g.matching("the store")}


def test_a_name_link_comes_only_from_a_python_test_never_a_fixture() -> None:
    """Found by the code review of v1: `tests/test_data.json` "tested" `data.py`."""
    g = graph({"app/data.py": "x = 1\n", "tests/test_data.json": "{}", "tests/fixtures/test_data.txt": ""})
    assert g.covers == () and g.tests_for("app/data.py") == ()


NESTED = """\
class A:
    def m(self): pass
class R:
    def m(self): pass
class Outer:
    class A:
        def m(self): pass
    class B(A): pass
class Later:
    class B(A): pass
    class A:
        def m(self): pass
class Deep:
    class A:
        def m(self): pass
    class Mid:
        class C(A): pass
class Dotted:
    class Inner:
        class X:
            def m(self): pass
    class Sub(Inner.X): pass
class Again:
    class R:
        def m(self): pass
    class R(R): pass
"""


def test_a_nested_class_s_base_is_read_in_the_body_around_it_first() -> None:
    """adk-review (amb #776), each against CPython: `Outer.B(A)` took the module's `A`, where Python reads a base in
    the body the class statement stands in. A name that body defines only later, or one another class's body around
    it defines, is the module's, as Python reads it; a nested class named as its own base is the earlier one, which
    shares its id, so unknown, never the module's."""
    g = graph({"m.py": NESTED})
    found = {name: g.parents(f"m.py::{name}") for name in ("Outer.B", "Later.B", "Deep.Mid.C", "Dotted.Sub", "Again.R")}
    assert found == {
        "Outer.B": ("m.py::Outer.A",),
        "Later.B": ("m.py::A",),
        "Deep.Mid.C": ("m.py::A",),
        "Dotted.Sub": ("m.py::Dotted.Inner.X",),
        "Again.R": ("R",),
    }
    assert g.lookup("m.py::Outer.B", "m") == ("m.py::Outer.A.m",)


def test_a_private_name_is_the_class_s_own_alone_as_python_mangles_it() -> None:
    """adk-review (amb #776), against CPython: `lookup(Sub, "__secret")` gave the base's, where Python reads
    `self.__secret` in Sub as `_Sub__secret`, which no class defines. A dunder name is no private one."""
    source = "class Base:\n    def __init__(self): pass\n    def __secret(self): pass\nclass Sub(Base):\n    pass\n"
    g = graph({"m.py": source})
    assert g.lookup("m.py::Sub", "__secret") == ()
    assert g.lookup("m.py::Base", "__secret") == ("m.py::Base.__secret",)
    assert g.lookup("m.py::Sub", "__init__") == ("m.py::Base.__init__",)


def test_object_is_no_open_base_as_every_class_has_it() -> None:
    """adk-review (amb #776): `class A(object)` read as open where `class A:` is closed, 4,631 standard-library
    classes among them. A base an import binds is another module's, whatever its name, and stays."""
    source = (
        "import builtins\nfrom compat import object as legacy\n"
        "class A(object): pass\nclass B(builtins.object): pass\nclass C(A): pass\nclass D(legacy): pass\n"
    )
    g = graph({"m.py": source})
    assert [g.open_bases(f"m.py::{name}") for name in "ABCD"] == [(), (), (), ("compat.object",)]


def test_the_tests_for_a_file_take_its_definitions_through_a_re_export_too() -> None:
    """The Graphify reading: `from pkg import Engine`, Engine defined in pkg/core.py, reaches pkg/core.py, as `users`
    reads it; adk-spec took such tests from `users` by hand, and 13 were missed across the three repositories."""
    files = {
        "pkg/__init__.py": "from .core import Engine\n",
        "pkg/core.py": "class Engine: pass\n",
        "tests/test_app.py": "from pkg import Engine\n",
    }
    assert graph(files).tests_for("pkg/core.py") == ("tests/test_app.py",)


def test_a_package_s_definitions_match_by_its_name_never_by_init() -> None:
    """The Graphify reading: every definition in an `__init__.py` shared the word `init` with a request, 38 in
    adk-spec; a package's module is its folder."""
    g = graph({"payments/__init__.py": "def refund(): pass\n", "app/core.py": "def start(): pass\n"})
    assert g.matching("init the engine") == ()
    found = [(symbol.id, shared) for symbol, shared in g.matching("payments refund")]
    assert found == [("payments/__init__.py::refund", 2)]


def test_a_package_s_main_module_matches_by_its_package_never_by_main() -> None:
    """adk-spec's finding on 0.5.2 (amb #1370): `python -m pkg` runs `pkg/__main__.py`, the package's as its
    `__init__.py` is; read by its stem, a request saying "the main database connection" matched every one."""
    g = graph(
        {"pkg/__main__.py": "def run(): pass\n", "__main__.py": "def go(): pass\n", "app/db.py": "def x(): pass\n"}
    )
    assert g.matching("the main database connection") == ()
    found = [(symbol.id, shared) for symbol, shared in g.matching("pkg run")]
    assert found == [("pkg/__main__.py::run", 2)]


def test_a_definition_at_the_top_of_the_tree_has_no_module_name_before_it() -> None:
    """The audit of v0.2.5: `.Thing` named the root `__init__.py`'s `Thing`, its module's name being empty."""
    g = graph({"__init__.py": "class Thing: pass\n"})
    assert ([one.id for one in g.definition("Thing")], g.definition(".Thing")) == (["__init__.py::Thing"], ())


@pytest.mark.parametrize(
    ("text", "parents"),
    [
        ("class Base:\n    pass\nfrom other import *\nclass Sub(Base):\n    pass\n", ("Base",)),
        ("from other import *\nclass Base:\n    pass\nclass Sub(Base):\n    pass\n", ("m.py::Base",)),
        ("class Base:\n    pass\nclass Sub(Base):\n    pass\nfrom other import *\n", ("m.py::Base",)),
        ("class Base:\n    pass\nfrom quiet import *\nclass Sub(Base):\n    pass\n", ("m.py::Base",)),
    ],
    ids=["a star between", "a star before the definition", "a star after the class", "a star passing no such name"],
)
def test_a_star_run_between_a_base_s_definition_and_its_class_leaves_the_base_unknown(
    text: str, parents: tuple
) -> None:
    """The audit of 0.2.11, against CPython: `class Base`, `from other import *` and then `class Sub(Base)` read the
    module's own Base, where Python reads the star's, `other.Base`; `_find` already read the name as bound two ways,
    and a base now reads it so too, up to the class statement, where Python reads it."""
    files = {"m.py": text, "other.py": "class Base:\n    pass\n", "quiet.py": "class Other:\n    pass\n"}
    assert graph(files).parents("m.py::Sub") == parents


@pytest.mark.parametrize(
    "fallback",
    ["try:\n    import ctypes\nexcept ImportError:\n    ctypes = None\n", "ctypes = None\nimport ctypes\n"],
    ids=["an import with a fallback", "a value, then an import"],
)
def test_a_dotted_base_whose_first_name_the_module_binds_two_ways_is_unknown_as_its_use_is(fallback: str) -> None:
    """Found building classes inside functions (0.5.0): `import ctypes` and `ctypes = None` bind the module's name
    two ways, so `ctypes.Structure()` in a function is unresolved (`link._Uses._top`), but `class C(ctypes.Structure)`
    read the import alone and took the package's class. Which binding runs last is not followed, so the base is
    unknown too: never guessed, and the same answer the name gives everywhere in the module."""
    files = {
        "ctypes/__init__.py": "class Structure:\n    pass\n",
        "a.py": fallback + "\n\nclass C(ctypes.Structure):\n    pass\n\n\ndef f():\n    return ctypes.Structure()\n",
    }
    g = graph(files)
    assert g.parents("a.py::C") == ("ctypes.Structure",)
    assert [(one.kind, one.status) for one in g.uses if one.name == "ctypes.Structure"] == [
        ("base", "unresolved"),
        ("call", "unresolved"),
    ]


def test_an_open_base_in_a_file_whose_path_holds_a_double_colon_is_named_by_its_import() -> None:
    """The audit of 0.2.11: open_bases split a class's id at its first `::`, so in `d/a::b.py`, a path git lists on
    POSIX, `ConnectionError` was looked for in `d/a` and named as written, not by its import's full name."""
    g = graph({"d/a::b.py": "from requests.exceptions import ConnectionError\nclass Sub(ConnectionError):\n    pass\n"})
    assert g.open_bases("d/a::b.py::Sub") == ("requests.exceptions.ConnectionError",)


@pytest.mark.parametrize(
    ("text", "parents"),
    [
        ("class A:\n    class B:\n        pass\nfrom x import *\nclass Sub(A.B):\n    pass\n", ("A.B",)),
        ("from x import *\nclass A:\n    class B:\n        pass\nclass Sub(A.B):\n    pass\n", ("m.py::A.B",)),
    ],
    ids=["a star between", "a star before the class it names"],
)
def test_a_dotted_base_is_bound_again_with_its_first_name(text: str, parents: tuple) -> None:
    """The review of 0.2.11-0.2.12, against CPython: a star rebinding `A` changes `A.B`, but a dotted base was never
    asked whether its first name is bound again: `class Sub(A.B)` after `from x import *` read the module's `A.B`, where
    Python reads `x.A.B`."""
    files = {"m.py": text, "x.py": "class A:\n    class B:\n        pass\n"}
    assert graph(files).parents("m.py::Sub") == parents


@pytest.mark.parametrize(
    ("text", "parents"),
    [
        ("from y import Base\nfrom x import *\nclass Sub(Base):\n    pass\n", ("Base",)),
        ("from y import Base\nfrom y import *\nclass Sub(Base):\n    pass\n", ("y.py::Base",)),
        ("from x import *\nclass Sub(Base):\n    pass\nclass Base:\n    pass\n", ("Base",)),
        ("class Base:\n    pass\nfrom a import *\nclass Sub(Base):\n    pass\n", ("Base",)),
        ("from y import Base\nfrom a import *\nclass Sub(Base):\n    pass\n", ("Base",)),
        ("from y import Base\nfrom x import *\nclass Sub(Base):\n    pass\nfrom y import Base\n", ("Base",)),
        (
            "from typing import TYPE_CHECKING\nfrom y import Base\nfrom x import *\nclass Sub(Base):\n    pass\n"
            "if TYPE_CHECKING:\n    from y import Base\n",
            ("Base",),
        ),
        ("from y import Base\nfrom z import *\nclass Sub(Base):\n    pass\n", ("y.py::Base",)),
        ("from d import Base\nfrom a import *\nclass Sub(Base):\n    pass\n", ("d.py::Base",)),
        ("from a import Base\nfrom d import *\nclass Sub(Base):\n    pass\n", ("d.py::Base",)),
        ("from y import Base; from x import *\nclass Sub(Base):\n    pass\n", ("Base",)),
        (
            "from typing import TYPE_CHECKING\nfrom y import Base\nfrom x import *\nif TYPE_CHECKING:\n"
            "    from y import Base\nclass Sub(Base):\n    pass\n",
            ("Base",),
        ),
    ],
    ids=[
        "an import, then a star passing another",
        "an import, then a star passing the same",
        "a definition after the class",
        "a star chain four deep",
        "an import, then a star chain four deep",
        "an import, a star, the class, the import again",
        "the import again only for the type checker",
        "a star passing the name only for the type checker",
        "an import, then a star chain four deep passing the same",
        "an import through the chain, then a star passing the same",
        "an import and a star on one line",
        "the import again for the type checker, before the class",
    ],
)
def test_a_base_is_read_as_the_class_statement_reads_it(text: str, parents: tuple) -> None:
    """The code review of 0.2.11-0.2.12, each against CPython: an import of the base and a star run after it read the
    import's, where Python reads the star's (x.Base); a module's definition after the class read it, not bound yet
    as the base is read; a star chain four deep read as passing nothing. Each is unknown now; a star passing the very
    definition the import binds agrees with it. The Gemini audit's pass 11 (1.4n): after an import, a star chain four
    deep was followed past its depth and read as passing nothing (Python reads d.Base); and an import of the name after
    the class, or one only the type checker runs, hid the star before the class (Python reads x.Base); and a star
    passing the name only for the type checker passed it on, where Python reads the import's (the review of 0.2.14).
    The code review of 0.2.14: a star chain four deep passing the very definition the import binds read as unknown, as
    both were followed a module too deep (Python reads d.Base); a star on the import's own line was passed over, where
    Python runs it after the import (x.Base), unknown now; an import for the type checker alone between the star and
    the class rebinds nothing (x.Base: unknown, never y's)."""
    chain = {
        "a.py": "from b import *\n",
        "b.py": "from c import *\n",
        "c.py": "from d import *\n",
        "d.py": "class Base:\n    pass\n",
    }
    typed = "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from x import Base\n"
    files = {"m.py": text, "x.py": "class Base:\n    pass\n", "y.py": "class Base:\n    pass\n", "z.py": typed, **chain}
    assert graph(files).parents("m.py::Sub") == parents


def test_the_readme_s_library_example_answers_what_it_says() -> None:
    """The read-only audit of 2026-12-23, P2: README's library example built an `Engine` that defined no `run`, so
    `lookup`, `callers` and the rest of what it asked of `Engine.run` answered nothing. It defines `run` and calls it
    now: each query shown that its code gives a fact for answers it, and an id the graph does not hold gives `()`."""
    text = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    example = text.split("## The library: codegraph", 1)[1].split("```python\n", 1)[1].split("```", 1)[0]
    held: dict[str, object] = {}
    exec(example, held)  # every line of the example, as README gives it
    built = held["graph"]
    assert isinstance(built, Graph)
    run = "pkg/core.py::Engine.run"
    assert built.importers("pkg/core.py") == built.users("pkg/core.py") == ("pkg/app.py",)
    assert built.lookup("pkg/core.py::Engine", "run") == (run,)
    assert [(one.path, one.user, one.symbol) for one in built.callers(run)] == [("pkg/app.py", "start", run)]
    assert {one.symbol for one in built.callees("pkg/app.py::start")} == {"pkg/core.py::Engine", run}
    assert built.used_by("pkg/core.py::Engine", transitive=True) == ("pkg/app.py::start",)
    assert built.callers("pkg/core.py::Nothing") == () and "a path or an id the graph does not hold gives ()" in example
