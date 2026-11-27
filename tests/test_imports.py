"""Each import: the name it binds, where it resolves, and whether it runs at import time."""

from __future__ import annotations

from conftest import graph


def _imports(g, path: str):
    return [held for held in g.imports if held.path == path]


def test_an_import_binds_its_name_and_resolves_to_a_file() -> None:
    g = graph({"app/main.py": "import app.util as u\nimport app.util\n", "app/util.py": "", "app/__init__.py": ""})
    first, second = _imports(g, "app/main.py")
    assert (first.bound, first.target, first.status) == ("u", "app/util.py", "local")
    assert (second.bound, second.target) == ("app", "app/util.py"), "`import a.b` binds `a`"


def test_a_relative_import_resolves_by_the_files_own_package() -> None:
    g = graph(
        {
            "pkg/__init__.py": "",
            "pkg/sub/__init__.py": "from . import leaf\n",
            "pkg/sub/leaf.py": "",
            "pkg/sub/user.py": "from ..core import Engine\nfrom .leaf import *\n",
            "pkg/core.py": "class Engine: pass\n",
        }
    )
    (leaf,) = _imports(g, "pkg/sub/__init__.py")
    assert (leaf.target, leaf.status) == ("pkg/sub/leaf.py", "local")
    engine, star = _imports(g, "pkg/sub/user.py")
    assert (engine.target, engine.symbol, engine.module) == ("pkg/core.py", "pkg/core.py::Engine", "..core")
    assert (star.name, star.target) == ("*", "pkg/sub/leaf.py")


def test_an_import_inside_a_function_is_lazy_and_one_under_type_checking_is_marked() -> None:
    g = graph(
        {
            "a.py": "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    import b\ndef f():\n    import c\n",
            "b.py": "",
            "c.py": "",
        }
    )
    held = {one.bound: one for one in _imports(g, "a.py")}
    assert (held["b"].type_checking, held["b"].lazy) == (True, False)
    assert (held["c"].type_checking, held["c"].lazy) == (False, True)
    assert held["TYPE_CHECKING"].status == "external"


def test_a_standard_library_name_is_never_read_as_a_local_file() -> None:
    g = graph({"typing.py": "", "a.py": "import typing\nimport json.decoder\n"})
    assert [(one.status, one.target) for one in _imports(g, "a.py")] == [("external", ""), ("external", "")]


def test_a_src_layout_resolves_by_the_paths_suffix() -> None:
    g = graph(
        {"src/pkg/__init__.py": "", "src/pkg/mod.py": "def f(): pass\n", "tests/test_mod.py": "from pkg.mod import f\n"}
    )
    (held,) = _imports(g, "tests/test_mod.py")
    assert (held.target, held.symbol, held.status) == ("src/pkg/mod.py", "src/pkg/mod.py::f", "local")


def test_a_name_two_files_could_be_is_ambiguous_never_guessed() -> None:
    g = graph({"a/utils.py": "", "b/utils.py": "", "main.py": "import utils\n"})
    (held,) = _imports(g, "main.py")
    assert (held.status, held.target) == ("ambiguous", "")


def test_a_name_imported_from_a_package_may_be_its_submodule() -> None:
    g = graph({"pkg/__init__.py": "", "pkg/mod.py": "", "main.py": "from pkg import mod\n"})
    (held,) = _imports(g, "main.py")
    assert (held.target, held.symbol) == ("pkg/mod.py", "")


def test_a_re_export_is_followed_four_files_deep_and_no_further() -> None:
    chain = {
        "p/__init__.py": "from p.a import Thing\n",
        "p/a.py": "from p.b import Thing\n",
        "p/b.py": "from p.c import Thing\n",
        "p/c.py": "from p.d import Thing\n",
        "p/d.py": "class Thing: pass\n",
    }
    g = graph({**chain, "near.py": "from p.a import Thing\n", "far.py": "from p import Thing\n"})
    assert _imports(g, "near.py")[0].symbol == "p/d.py::Thing", "found in the fourth module looked in"
    far = _imports(g, "far.py")[0]
    assert (far.target, far.symbol) == ("p/__init__.py", ""), "it would take a fifth: the file, not a guess"


def test_a_star_import_re_exports_a_literal_all() -> None:
    g = graph(
        {
            "lib/__init__.py": "from lib.impl import *\n",
            "lib/impl.py": "__all__ = ['run']\ndef run(): pass\ndef _hidden(): pass\n",
            "main.py": "from lib import run\n",
        }
    )
    assert _imports(g, "main.py")[0].symbol == "lib/impl.py::run"


def test_a_module_that_matches_nothing_here_is_external() -> None:
    (held,) = _imports(graph({"a.py": "import requests\n"}), "a.py")
    assert (held.status, held.target) == ("external", "")
