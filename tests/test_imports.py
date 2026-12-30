"""Each import: the name it binds, where it resolves, and whether it runs at import time."""

from __future__ import annotations

import time
import types
from textwrap import indent

import pytest
from conftest import graph

from codegraph import Graph, build, diff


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


def test_a_standard_library_name_lands_only_on_a_file_at_the_top() -> None:
    """adk-review's measured rule: a namespace package's `typing.py` was read as imported by 81 files where 7 import it.
    Only a file at the top of the tree stands in for the standard library's module."""
    g = graph(
        {"typing.py": "", "ns/json.py": "", "a.py": "import typing\nimport json.decoder\n", "ns/b.py": "import json\n"}
    )
    assert [(one.status, one.target) for one in _imports(g, "a.py")] == [("local", "typing.py"), ("external", "")]
    assert [(one.status, one.target) for one in _imports(g, "ns/b.py")] == [("external", "")]


def test_a_src_layout_resolves_by_the_paths_suffix_where_its_project_is_packaged() -> None:
    """CPython: with src on the path, as an install of the project puts it, pkg.mod is src/pkg/mod.py; a test's run
    alone, tests/ on the path, raises ModuleNotFoundError (0.4.0: read with no configuration, it took the copy)."""
    files = {
        "src/pkg/__init__.py": "",
        "src/pkg/mod.py": "def f(): pass\n",
        "tests/test_mod.py": "from pkg.mod import f\n",
    }
    packaged = '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'
    g = build(files, commit="c", config={"pyproject.toml": packaged})
    (held,) = _imports(g, "tests/test_mod.py")
    assert (held.target, held.symbol, held.status) == ("src/pkg/mod.py", "src/pkg/mod.py::f", "local")


# Guards RULE-002 in docs/project-records/HARD_RULES.md.
def test_a_name_two_files_could_be_is_ambiguous_never_guessed() -> None:
    """CPython: `python -m y.main` from x imports x/utils.py, `-m x.y.main` from the top utils.py."""
    g = graph({"utils.py": "", "x/utils.py": "", "x/y/main.py": "import utils\n"})
    (held,) = _imports(g, "x/y/main.py")
    assert (held.status, held.target, held.candidates) == ("ambiguous", "", ("utils.py", "x/utils.py"))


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


def test_a_relative_import_in_a_root_package_resolves_beside_it() -> None:
    """Found by the code review of v1: an ADK agent folder, `__init__.py` at the top, resolved its imports to itself."""
    g = graph({"__init__.py": "from . import agent\n", "agent.py": "from . import tools\n", "tools.py": ""})
    assert _imports(g, "__init__.py")[0].target == "agent.py" and _imports(g, "agent.py")[0].target == "tools.py"


def test_import_a_b_binds_a_the_package_as_python_does() -> None:
    """Found by the code review of v1: `a.Thing` after `import a.b` was read in `a/b.py`."""
    files = {"a/__init__.py": "class Thing: pass\n", "a/b.py": "class Thing: pass\n"}
    g = graph({**files, "m.py": "import a.b\nclass X(a.Thing): pass\n"})
    assert g.parents("m.py::X") == ("a/__init__.py::Thing",)


def test_a_star_without_all_passes_on_every_public_name() -> None:
    """Found by the code review of v1: `from .impl import *` in an `__init__.py`, the common shape, passed nothing."""
    files = {"lib/__init__.py": "from .impl import *\n", "lib/impl.py": "def run(): pass\ndef _hidden(): pass\n"}
    held = {
        one.name: one.symbol
        for one in _imports(graph({**files, "main.py": "from lib import run, _hidden\n"}), "main.py")
    }
    assert held == {"run": "lib/impl.py::run", "_hidden": ""}


def test_the_package_wins_over_a_module_of_the_same_name() -> None:
    """Found by the code review of v1: three spellings of one import gave three answers; Python imports the package."""
    files = {"pkg/__init__.py": "", "pkg/mod.py": "", "pkg/mod/__init__.py": "x = 1\n"}
    g = graph({**files, "pkg/u.py": "from . import mod\nfrom .mod import x\nimport pkg.mod\n"})
    assert {one.target for one in _imports(g, "pkg/u.py")} == {"pkg/mod/__init__.py"}


def test_an_import_names_its_module_and_the_definition_apart() -> None:
    """Found by the code review of v1: through a re-export the target became the defining file, and the package's
    `__init__.py` lost the import, so a change to the re-export found no test."""
    files = {"app/__init__.py": "from app.core import Engine\n", "app/core.py": "class Engine: pass\n"}
    g = graph({**files, "tests/test_e.py": "from app import Engine\n"})
    (held,) = _imports(g, "tests/test_e.py")
    assert (held.target, held.symbol) == ("app/__init__.py", "app/core.py::Engine")
    assert g.tests_for("app/__init__.py") == ("tests/test_e.py",)


def test_an_import_runs_every_package_on_the_way() -> None:
    g = graph({"pkg/__init__.py": "", "pkg/sub/__init__.py": "", "pkg/sub/x.py": "", "m.py": "import pkg.sub.x\n"})
    (held,) = _imports(g, "m.py")
    assert (held.target, held.packages) == ("pkg/sub/x.py", ("pkg/__init__.py", "pkg/sub/__init__.py"))


def test_an_import_of_a_submodule_the_tree_does_not_hold_runs_every_package_on_the_way() -> None:
    """adk-review's proposal P1, against CPython 3.14: `from pkg.fast._native import encode`, `_native` compiled or not
    listed, runs pkg/__init__.py and pkg/fast/__init__.py, then loads it or raises. Outside the repository, with both
    packages, so a change to either reaches the importer: it read as reaching none (7 imports of eight repositories,
    adk-review's tests/test_catalog.py:405 `adk_review.judge.rules` among them)."""
    files = {
        "pkg/__init__.py": "",
        "pkg/fast/__init__.py": "",
        "app.py": "from pkg.fast._native import encode\nimport pkg.fast._native\n",
        "tests/test_app.py": "import pkg.fast._native\n",
    }
    g = graph(files)
    on_the_way = ("external", "", ("pkg/__init__.py", "pkg/fast/__init__.py"))
    assert [(one.status, one.target, one.packages) for one in _imports(g, "app.py")] == [on_the_way, on_the_way]
    assert g.importers("pkg/fast/__init__.py") == ("app.py",)
    assert g.importers("pkg/__init__.py", tests=True) == ("app.py", "tests/test_app.py")
    assert g.tests_for("pkg/fast/__init__.py") == ("tests/test_app.py",)
    assert Graph.from_json(g.to_json()) == g


@pytest.mark.parametrize(
    ("files", "importer", "packages"),
    [
        ({"ns/pkg/__init__.py": "", "app.py": "import ns.pkg._native\n"}, "app.py", ("ns/pkg/__init__.py",)),
        ({"other/pkg/__init__.py": "", "tools/run.py": "import pkg._native\n"}, "tools/run.py", ()),
        ({"a.py": "", "m.py": "import a.b\n"}, "m.py", ()),
        ({"pkg/__init__.py": "import pkg._speedups\n"}, "pkg/__init__.py", ()),
        ({"a/m/__init__.py": "", "a/b/m/__init__.py": "", "a/b/c/run.py": "import m.x\n"}, "a/b/c/run.py", ()),
    ],
    ids=["namespace folder", "off the run path", "plain module", "own package", "ambiguous"],
)
def test_an_import_outside_runs_only_the_packages_its_run_path_resolves_here(files, importer, packages) -> None:
    """CPython 3.14 for each: a folder of no `__init__.py` runs nothing, only ns/pkg/__init__.py; a package in a folder
    no run of the file puts on its path runs under another run alone (arjancodes-examples' skypulse `core.logging`, left
    out so); a plain module holds no submodule, so Python raises at it ("'a' is not a package"); a package's
    `__init__.py` importing its own module runs no other (the importing file's own package aside, as for an import
    here); and where two copies answer the leading parts, which runs is not known, never guessed."""
    (held,) = _imports(graph(files), importer)
    assert (held.status, held.packages) == ("external", packages)


def test_a_name_bound_two_ways_binds_nothing() -> None:
    """adk-review's rule: unknown, never a guess (Python keeps the last; a conditional import often binds two)."""
    files = {"a.py": "class B: pass\n", "b.py": "class B: pass\n"}
    g = graph({**files, "m.py": "from a import B\nfrom b import B\nclass X(B): pass\n"})
    assert g.parents("m.py::X") == ("B",)


def test_a_scripts_own_folder_comes_before_every_root() -> None:
    """adk-review measured 479 imports of a module beside the script read as ambiguous (arjancodes-examples):
    Python puts a script's folder first on its path, and pytest a test's."""
    files = {"2022/ab/main.py": "import gui\n", "2022/ab/gui.py": "", "2022/other/gui.py": ""}
    g = graph({**files, "tests/conftest.py": "", "tests/test_a.py": "import gui\n", "tests/gui.py": ""})
    assert [(one.path, one.target) for one in g.imports] == [
        ("2022/ab/main.py", "2022/ab/gui.py"),
        ("tests/test_a.py", "tests/gui.py"),
    ]


@pytest.mark.parametrize(
    ("init", "symbol"),
    [
        ("from .a import *\nfrom .b import *\n", ""),
        ("from .a import B\nfrom .c import *\n", ""),
        ("from .c import *\nfrom .a import B\nfrom .b import B\n", ""),
        ("from .a import B\nfrom .b import B\nfrom .c import *\n", ""),
        ("from .a import B\nfrom .a import *\n", "pkg/a.py::B"),
        ("from .a import *\nfrom .other import *\n", "pkg/a.py::B"),
        ("from .a import *\nclass B: pass\n", "pkg/__init__.py::B"),
    ],
    ids=[
        "two stars",
        "an import, then a star",
        "a star, then a name bound two ways",
        "a name bound two ways, then a star",
        "an import and a star that agree",
        "one star of two passes it",
        "the module's own definition",
    ],
)
def test_a_name_two_imports_pass_on_differently_reaches_no_definition(init: str, symbol: str) -> None:
    """The audit of v0.2: the first star's definition was taken where Python binds the second's, and a star answered
    for a name two imports bind. Python keeps the last, but which runs last is not followed: unknown, never a guess."""
    files = {"pkg/a.py": "class B: pass\n", "pkg/b.py": "class B: pass\n", "pkg/c.py": "class B: pass\n"}
    g = graph({**files, "pkg/other.py": "def f(): pass\n", "pkg/__init__.py": init, "m.py": "from pkg import B\n"})
    assert _imports(g, "m.py")[0].symbol == symbol


@pytest.mark.parametrize(
    ("init", "extra", "unread"),
    [
        ("from .a import *\nfrom .keys import *\n", {}, {"pkg/keys.py": "holds a private key"}),
        ("from .a import *\nfrom .broken import *\n", {"pkg/broken.py": "def (\n"}, {}),
        ("from .a import *\nfrom numpy import *\n", {}, {}),
        ("from .a import B\nfrom numpy import *\n", {}, {}),
    ],
    ids=[
        "a withheld file's star",
        "an unparsed file's star",
        "a star from outside",
        "an import, and a star from outside",
    ],
)
def test_a_star_that_cannot_be_read_leaves_a_name_unknown(init: str, extra: dict, unread: dict) -> None:
    """The code review of 0.2.5: a star from a file not read, or from outside the repository, may pass the name on as
    well; it was passed over, and the other import's answer taken, where an unparsed file stops the following."""
    files = {"pkg/a.py": "class B: pass\n", "pkg/__init__.py": init, "m.py": "from pkg import B\n", **extra}
    g = build(files, commit="c", unread=unread)
    assert _imports(g, "m.py")[0].symbol == ""


@pytest.mark.parametrize(
    ("text", "symbol"),
    [
        ("try:\n    from .fast import escape\nexcept ImportError:\n    def escape(s):\n        return s\n", ""),
        ("def escape(s):\n    return s\nfrom .fast import escape\n", ""),
        ("from .fast import escape\ndef escape(s):\n    return s\n", ""),
        (
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from .fast import escape\ndef escape(s):\n"
            "    return s\n",
            "pkg/text.py::escape",
        ),
        ("def escape(s):\n    from .fast import escape\n    return escape(s)\n", "pkg/text.py::escape"),
    ],
    ids=[
        "a try's import, an except's definition",
        "a definition, then an import",
        "an import, then a definition",
        "an import under TYPE_CHECKING",
        "an import inside a function",
    ],
)
def test_a_name_a_module_both_defines_and_imports_reaches_no_definition(text: str, symbol: str) -> None:
    """The code review of 0.2.5 and the Graphify audit: the module's own definition won, though Python takes the import
    where it runs, as an optional dependency's `try: ... except ImportError:` fallback does. A name bound two ways
    binds nothing; an import that never runs, under `TYPE_CHECKING` or in a function, binds none."""
    files = {"pkg/__init__.py": "", "pkg/fast.py": "def escape(s):\n    return s\n", "pkg/text.py": text}
    g = graph({**files, "use.py": "from pkg.text import escape\n"})
    assert _imports(g, "use.py")[0].symbol == symbol


def test_files_below_a_top_level_init_are_library_code_and_read_no_file_alone() -> None:
    """The code review of 0.2.5 asked: a top-level `__init__.py` makes the top a package, as an ADK agent's folder is,
    so no file below reads the one file that alone answers a name anywhere; an installed `openai` is outside."""
    g = graph({"__init__.py": "", "scripts/run.py": "import openai.types\n", "vendor/openai/types.py": ""})
    assert [(one.status, one.target) for one in g.imports] == [("external", "")]


def test_a_file_at_a_path_git_never_lists_answers_no_import_and_no_test_names_it() -> None:
    """The audit of v0.2: listed unparsed, such a file still answered `import a` and `tests/test_b.py`, and a tool
    reading a target would have read outside the project."""
    g = graph({"/abs/a.py": "x = 1\n", "a/../b.py": "", "m.py": "import a\nimport b\n", "tests/test_b.py": ""})
    assert [(one.status, one.target) for one in _imports(g, "m.py")] == [("external", ""), ("external", "")]
    assert g.covers == ()


def test_library_code_in_a_packages_plain_folder_reads_no_file_that_alone_answers_anywhere() -> None:
    """The audit of adk-review: `import openai.types` in `pkg/sub/client.py`, `sub/` no package, read as importing a
    test fixture, the one file that alone answers it, where Python imports the installed package. A script outside
    any package, and a test, read it too, as adk-review measured, until 0.4.0: CPython reaches it from no run of
    either (`python scripts/run.py`, `-m scripts.run` from the top, the test with the top on its path)."""
    files = {"pkg/__init__.py": "", "tests/__init__.py": "", "tests/fixtures/openai/types.py": ""}
    used = {"pkg/sub/client.py": "import openai.types\n", "scripts/run.py": "import openai.types\n"}
    g = graph({**files, **used, "tests/test_x.py": "import openai.types\n"})
    assert {one.path: (one.status, one.target) for one in g.imports} == {
        "pkg/sub/client.py": ("external", ""),
        "scripts/run.py": ("external", ""),
        "tests/test_x.py": ("external", ""),
    }


def test_from_a_package_two_folders_hold_a_submodule_is_ambiguous_with_both() -> None:
    """The code review of v0.2: `from shop import repo` read as outside the repository where two folders hold
    `shop/repo.py`, though `from shop.repo import f` was ambiguous. CPython: `-m app.main` from x imports
    x/shop/repo.py, `-m x.app.main` from the top shop/repo.py."""
    g = graph({"shop/repo.py": "", "x/shop/repo.py": "", "x/app/main.py": "from shop import repo\n"})
    (held,) = _imports(g, "x/app/main.py")
    assert (held.status, held.candidates) == ("ambiguous", ("shop/repo.py", "x/shop/repo.py"))


def test_a_package_s_init_runs_no_package_of_its_own_on_the_way() -> None:
    """The audit of v0.2.5: `from .core import X` in `pkg/__init__.py` listed pkg/__init__.py among the packages it
    runs, and a test package's `__init__.py` was among its own tests."""
    files = {
        "pkg/__init__.py": "from .core import X\nfrom pkg.core import Y\n",
        "pkg/core.py": "X = Y = 1\n",
        "tests/unit/__init__.py": "from .helpers import f\n",
        "tests/unit/helpers.py": "def f(): pass\n",
    }
    g = graph(files)
    assert [one.packages for one in g.imports] == [(), (), ()]
    assert g.tests_for("tests/unit/__init__.py") == ()


@pytest.mark.parametrize(
    ("extra", "unread"),
    [({}, {"pkg/keys.py": "holds a private key"}), ({"pkg/keys.py": "def (\n"}, {})],
    ids=["a withheld file's star", "an unparsed file's star"],
)
def test_a_star_that_cannot_be_read_may_pass_on_a_private_name_too(extra: dict, unread: dict) -> None:
    """adk-review (amb #776), against CPython: a star passes on a private name its module's `__all__` lists, and
    `_token` from a withheld file's star was passed over, the other import's taken."""
    files = {
        "pkg/__init__.py": "from .impl import _token\nfrom .keys import *\n",
        "pkg/impl.py": "_token = 1\n",
        "m.py": "from pkg import _token\n",
        **extra,
    }
    g = build(files, commit="c", unread=unread)
    assert _imports(g, "m.py")[0].symbol == ""


OWN = {
    "pkg/__init__.py": "from typing import TYPE_CHECKING\nfrom .helper import helper\nfrom . import tool\n"
    "class Thing:\n    pass\nif TYPE_CHECKING:\n    from .other import typed\n"
    "def later():\n    from .other import lazy\n",
    "pkg/helper.py": "def helper():\n    return 1\n",
    "pkg/tool.py": "x = 1\n",
    "pkg/Thing.py": "x = 1\n",
    "pkg/other.py": "typed = lazy = 1\n",
    "pkg/typed.py": "x = 1\n",
    "pkg/lazy.py": "x = 1\n",
    "mid.py": "from pkg import helper\n",
    "m.py": "from pkg import helper, tool, Thing, typed, lazy\nfrom mid import helper as again\n",
    "db/__init__.py": "try:\n    from db import nd\nexcept ImportError:\n    nd = None\n",
    "db/nd.py": "x = 1\n",
    "n.py": "from db import nd\n",
}


def test_a_name_a_package_binds_itself_comes_before_its_submodule() -> None:
    """The audit of v0.2.5, each against CPython: `from unittest import main` read the submodule, where
    `unittest/__init__.py` runs `from .main import main` and Python takes the package's own, the function; 56 standard
    library imports read so. A name the package imports as a module, under `TYPE_CHECKING` or in a function is no
    binding of its own, and the submodule stands; a re-export of the name reaches the function too. Nor is a module
    the package imports itself, a fallback beside it (`dbm`'s `ndbm = None`), nor the package's own import of it,
    read before its names are bound (the corpus diff of 0.2.10)."""
    g = graph(OWN)
    paths = ("m.py", "mid.py", "n.py", "db/__init__.py")
    found = {(one.path, one.bound): (one.target, one.symbol) for one in g.imports if one.path in paths}
    assert found == {
        ("m.py", "helper"): ("pkg/__init__.py", "pkg/helper.py::helper"),
        ("m.py", "tool"): ("pkg/tool.py", ""),
        ("m.py", "Thing"): ("pkg/__init__.py", "pkg/__init__.py::Thing"),
        ("m.py", "typed"): ("pkg/typed.py", ""),
        ("m.py", "lazy"): ("pkg/lazy.py", ""),
        ("m.py", "again"): ("mid.py", "pkg/helper.py::helper"),
        ("mid.py", "helper"): ("pkg/__init__.py", "pkg/helper.py::helper"),
        ("n.py", "nd"): ("db/nd.py", ""),
        ("db/__init__.py", "nd"): ("db/nd.py", ""),
    }


@pytest.mark.parametrize(
    ("init", "extra", "found"),
    [
        ("from .cli import *\n", {"pkg/cli.py": "def cli(): pass\n"}, ("pkg/__init__.py", "pkg/cli.py::cli")),
        (
            "from .commands import *\n",
            {"pkg/commands.py": "def cli(): pass\n"},
            ("pkg/__init__.py", "pkg/commands.py::cli"),
        ),
        (
            "from .commands import *\n",
            {"pkg/commands.py": "from .impl import *\n", "pkg/impl.py": "def cli(): pass\n"},
            ("pkg/__init__.py", "pkg/impl.py::cli"),
        ),
        ("from numpy import *\n", {}, ("pkg/__init__.py", "")),
        ("from .cli import *\n", {"pkg/cli.py": "def other(): pass\n"}, ("pkg/cli.py", "")),
        (
            "from .cli import *\n",
            {"pkg/cli.py": "__all__ = ['other']\ndef cli(): pass\ndef other(): pass\n"},
            ("pkg/cli.py", ""),
        ),
        (
            "from .commands import *\n",
            {"pkg/commands.py": "from .impl import *\n", "pkg/impl.py": "def other(): pass\n"},
            ("pkg/cli.py", ""),
        ),
        (
            "from .a import *\n",
            {"pkg/a.py": "from .b import *\n", "pkg/b.py": "from .c import *\n", "pkg/c.py": "from numpy import *\n"},
            ("pkg/__init__.py", ""),
        ),
    ],
    ids=[
        "its own module's star passes it",
        "another module's star passes it",
        "a star of a star passes it",
        "a star from outside may pass it",
        "a star passing no such name",
        "a star whose __all__ leaves it out",
        "a star of a star passing no such name",
        "a star from outside four modules down",
    ],
)
def test_a_name_a_package_s_star_import_passes_on_comes_before_its_submodule(
    init: str, extra: dict, found: tuple
) -> None:
    """The code review of 0.2.10, each against CPython: `from .cli import *` in `pkg/__init__.py`, `pkg/cli.py`
    defining a function `cli`, made `from pkg import cli` the submodule, where Python takes the function the star
    binds, and with `from .commands import *` named a file the import never runs. A star from outside the repository
    may bind it too, so the submodule is no answer then either: the package the import runs stands."""
    files = {"pkg/__init__.py": init, "pkg/cli.py": "X = 1\n", **extra, "main.py": "from pkg import cli\n"}
    (held,) = _imports(graph(files), "main.py")
    assert (held.target, held.symbol) == found


@pytest.mark.parametrize(
    ("init", "found"),
    [
        ("from other import thing as mod\n", "pkg/__init__.py"),
        ("import json as mod\n", "pkg/__init__.py"),
        ("import other.thing as mod\n", "pkg/__init__.py"),
        ("from . import mod\n", "pkg/mod.py"),
        ("import pkg.mod as mod\n", "pkg/mod.py"),
    ],
    ids=[
        "a module of another package",
        "a module from outside",
        "another module, imported whole",
        "the submodule itself",
        "the submodule itself, imported whole",
    ],
)
def test_a_module_a_package_imports_under_a_submodule_s_name_is_the_package_s(init: str, found: str) -> None:
    """The code review of 0.2.10, each against CPython: `from other import thing as mod` or `import json as mod` in
    `pkg/__init__.py` made `from pkg import mod` the submodule `pkg/mod.py`, where Python takes `other.thing` or `json`:
    only an import of the submodule itself leaves it standing."""
    files = {"pkg/__init__.py": init, "pkg/mod.py": "", "other/__init__.py": "", "other/thing.py": ""}
    (held,) = _imports(graph({**files, "main.py": "from pkg import mod\n"}), "main.py")
    assert (held.target, held.symbol) == (found, "")


def test_a_plain_module_beside_a_folder_of_its_name_holds_no_submodule() -> None:
    """The code review of 0.2.10, against CPython: `from a import b` beside `a.py` and a folder `a/` holding `b.py`
    read the folder's file, where Python imports `a.py`, a module and no package, and raises ImportError; a folder
    alone, a namespace package, still holds its submodule. The Gemini audit's pass 11: `import a.b`, `from a.b import
    X` and, in a package, `from .a.b import X` still read it, where Python raises "'a' is not a package"."""
    files = {
        "a.py": "x = 1\n",
        "a/b.py": "X = 1\n",
        "n/c.py": "",
        "main.py": "from a import b\n",
        "use.py": "from n import c\n",
        "dotted.py": "import a.b\nfrom a.b import X\n",
        "pkg/__init__.py": "",
        "pkg/a.py": "",
        "pkg/a/b.py": "X = 1\n",
        "pkg/m.py": "from .a.b import X\n",
    }
    g = graph(files)
    assert {(one.path, one.line): (one.status, one.target, one.symbol) for one in g.imports} == {
        ("main.py", 1): ("missing", "a.py", ""),  # ImportError: `a.py` binds no `b` (codegraph 0.5.0)
        ("use.py", 1): ("local", "n/c.py", ""),
        ("dotted.py", 1): ("external", "", ""),
        ("dotted.py", 2): ("external", "", ""),
        ("pkg/m.py", 1): ("unresolved", "", ""),
    }


def test_a_plain_module_holds_no_submodule_another_folder_holds() -> None:
    """The code review of 0.2.10, against CPython: from library code, `from a import b` beside `lib/a.py` reads no
    `other/a/b.py`, which a root's tail answers: Python imports `lib/a.py`, a module and no package, and raises
    ImportError. `_takes_submodule` decides it, as neither the top nor that file's own root holds a module `a` (the
    code review of #13 and #14, round 2: no test reached its check). lib and other are installed, so on the path
    (CPython, in either order: ImportError, cannot import name 'b' from lib/a.py)."""
    files = {"lib/a.py": "x = 1\n", "other/a/b.py": "", "pkg/__init__.py": "", "pkg/m.py": "from a import b\n"}
    (held,) = _imports(build(files, commit="c", installed=["lib", "other"]), "pkg/m.py")
    assert (held.status, held.target, held.symbol) == ("missing", "lib/a.py", "")  # binds no `b` (codegraph 0.5.0)


def test_library_code_s_own_root_holds_a_dotted_name_s_first_part_over_another_root_s_folder() -> None:
    """The code review of #13 and #14, against CPython: library code's own root is on the path whenever it runs, so
    beside `shop/__init__.py` and `a.py` there, `from shop import repo`, `import shop.repo` and `import a.b` in
    `pkg/m.py` read a lone `other/shop/repo.py` or `lib/a/b.py`, folders of no `__init__.py`, which Python never
    imports over a module or a package, in any order (it raises with `other` or `lib` first too)."""
    files = {"shop/__init__.py": "", "other/shop/repo.py": "", "a.py": "", "lib/a/b.py": "", "pkg/__init__.py": ""}
    held = _imports(graph({**files, "pkg/m.py": "from shop import repo\nimport shop.repo\nimport a.b\n"}), "pkg/m.py")
    assert [(one.status, one.target) for one in held] == [
        # ImportError, as the package binds no `repo`; never `missing`, as an unlisted submodule may answer it (review
        # round 1 of 0.5.0)
        ("local", "shop/__init__.py"),
        ("external", ""),
        ("external", ""),
    ]


def test_library_code_below_a_folder_of_no_init_reads_its_imports_from_any_folder_above() -> None:
    """The code review of #13 and #14, round 2, against CPython: `src/company/product` runs as `company.product` from
    `src` too (PEP 420), so its first package's folder is no certain root: `import foo.bar` read as outside and `from
    foo import bar` as `src/company/foo/__init__.py`, which is `company.foo`, where Python imports `src/foo/bar.py`."""
    files = {"src/company/product/__init__.py": "", "src/company/foo/__init__.py": "", "src/foo/bar.py": ""}
    text = "import foo.bar\nfrom foo import bar\n"
    held = _imports(graph({**files, "src/company/product/m.py": text}), "src/company/product/m.py")
    assert [(one.status, one.target) for one in held] == [("local", "src/foo/bar.py"), ("local", "src/foo/bar.py")]


def test_the_folder_above_is_read_past_library_code_s_top_as_its_roots_are() -> None:
    """The code review of #13 and #14, round 2, against CPython: once the top's `shop` left out `other/shop/repo.py`,
    `_above` read `pkg/sub/shop/repo.py`, a folder of no `__init__.py` the top's `shop` beats as well; Python raises
    with either first."""
    files = {"shop/__init__.py": "", "other/shop/repo.py": "", "pkg/__init__.py": "", "pkg/sub/shop/repo.py": ""}
    (held,) = _imports(graph({**files, "pkg/sub/run.py": "import shop.repo\n"}), "pkg/sub/run.py")
    assert (held.status, held.target) == ("external", "")


@pytest.mark.parametrize(
    ("lib", "status", "candidates"),
    [({}, "external", ()), ({"lib/a/__init__.py": ""}, "ambiguous", ("a/b.py", "lib/a/b.py"))],
    ids=["another root's folder", "another root's package"],
)
def test_a_dotted_name_behind_a_plain_module_picks_no_other_root_s_file_alone(
    lib: dict, status: str, candidates: tuple
) -> None:
    """The code review of #13 and #14, against CPython: beside `a.py`, `import a.b` in library code answered by `a/b.py`
    and `lib/a/b.py` read `lib/a/b.py` once `a/b.py` was left out, where Python raises whatever the path's order, the
    top's `a.py` beating a folder of no `__init__.py`; and where `lib/a` is a package, either may run first. lib is
    installed, so on the path (CPython: lib first, lib/a/b.py where lib/a is a package; the top first, it raises)."""
    files = {"a.py": "", "a/b.py": "X = 1\n", "lib/a/b.py": "X = 1\n", "pkg/__init__.py": "", **lib}
    files["pkg/m.py"] = "import a.b\nfrom a.b import X\n"
    held, taken = _imports(build(files, commit="c", installed=["lib"]), "pkg/m.py")
    assert (held.status, held.target, held.candidates) == (status, "", candidates)
    assert (taken.status, taken.symbol) == (status, "")


def test_a_dotted_name_no_root_answers_past_a_plain_module_is_read_from_the_folder_above() -> None:
    """The code review of #13 and #14: `_above`, the folder above for code in a package's plain folder, was not asked
    where the only roots that answered were left out behind a plain module, and the import read as outside."""
    files = {"x/__init__.py": "", "x/a/__init__.py": "", "x/a/b.py": "", "a.py": "", "a/b.py": ""}
    (held,) = _imports(graph({**files, "x/y/run.py": "import a.b\n"}), "x/y/run.py")
    assert (held.status, held.target) == ("local", "x/a/b.py")


@pytest.mark.parametrize(
    ("importer", "target"),
    [
        ("m.py", "shop/__init__.py"),
        ("tests/test_m.py", "tests/shop/__init__.py"),
        ("scripts/m.py", "shop/__init__.py"),
    ],
    ids=["a script", "a test", "a script elsewhere"],
)
def test_a_dotted_name_s_first_part_beside_a_script_is_the_one_python_imports(importer: str, target: str) -> None:
    """The Gemini audit's pass 11, against CPython: beside `shop/__init__.py`, `from shop import repo` in a script read
    a lone `other/shop/repo.py`, where Python imports the script's own `shop`, first on the path, and raises
    ImportError; a test's own folder is first too. A script elsewhere reads the top's, as its one run that finds
    `shop`, `-m scripts.m` from the top, does (CPython: ImportError, cannot import name 'repo'); it kept the lone
    copy before 0.4.0, a limit, which no run of it reaches."""
    files = {
        "shop/__init__.py": "",
        "tests/conftest.py": "",
        "tests/shop/__init__.py": "",
        "other/shop/repo.py": "",
        "pkg/__init__.py": "",
        importer: "from shop import repo\nimport shop.repo\n",
    }
    held, dotted = _imports(graph(files), importer)
    # the package binds no `repo`, but an unlisted submodule may answer it: never `missing` (review round 1 of 0.5.0)
    assert (held.status, held.target) == ("local", target)
    assert dotted.target == ("" if target.endswith("__init__.py") else target)


@pytest.mark.parametrize(
    ("text", "symbol"),
    [
        ("def f(): pass\nfrom x import *\n", ""),
        ("from x import *\ndef f(): pass\n", "m.py::f"),
        ("def f(): pass\nfrom y import *\n", "m.py::f"),
    ],
    ids=["a star after the definition", "a star before it", "a later star passing no such name"],
)
def test_a_star_after_a_definition_binds_its_name_two_ways(text: str, symbol: str) -> None:
    """The code review of 0.2.10, against CPython: `def f` and then `from x import *`, `x` defining `f`, reached the
    module's own `f`, where Python binds the star's, run after it. A name bound two ways reaches no definition; a star
    before the definition is what the module defines over, and one passing no such name binds none."""
    files = {"m.py": text, "x.py": "def f(): pass\n", "y.py": "def g(): pass\n", "u.py": "from m import f\n"}
    (held,) = _imports(graph(files), "u.py")
    assert held.symbol == symbol


@pytest.mark.parametrize(
    ("extra", "unread"),
    [({}, {"pkg/__init__.py": "withheld"}), ({"pkg/__init__.py": "def (\n"}, {})],
    ids=["a withheld package", "an unparsed package"],
)
def test_a_package_not_read_never_gives_way_to_its_submodule(extra: dict, unread: dict) -> None:
    """The code review of 0.2.10: as a package's own name comes before its submodule, what a package not read binds
    decides `from pkg import mod`, and it read as the submodule, a guess (read, `from .impl import mod` makes it
    `impl`'s). The package the import runs stands, the name unknown, and the submodule is none of its importers'."""
    files = {"pkg/__init__.py": "from .impl import mod\n", "pkg/impl.py": "mod = 1\n", "pkg/mod.py": "", **extra}
    g = build({**files, "main.py": "from pkg import mod\n"}, commit="c", unread=unread)
    (held,) = _imports(g, "main.py")
    assert (held.target, held.symbol, g.importers("pkg/mod.py")) == ("pkg/__init__.py", "", ())


@pytest.mark.parametrize(
    ("extra", "symbol"),
    [
        (
            {
                "x.py": "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from y import f\n",
                "y.py": "def f(): pass\n",
            },
            "m.py::f",
        ),
        (
            {
                "x.py": "from x2 import f\n",
                "x2.py": "from x3 import f\n",
                "x3.py": "from x4 import f\n",
                "x4.py": "from x5 import f\n",
                "x5.py": "def f(): pass\n",
            },
            "",
        ),
    ],
    ids=["its module imports the name for the type checker alone", "a chain of imports past PASSED_ON"],
)
def test_a_star_after_a_definition_is_asked_of_what_runs_and_never_followed(extra: dict, symbol: str) -> None:
    """The review of 0.2.11-0.2.12, against CPython: whether a star after `def f` binds `f` again was asked by
    following the star. Through `x`'s `TYPE_CHECKING` import that read `f` as passed on, where Python runs `m`'s own;
    and a chain of imports past `PASSED_ON` read as passing nothing, where Python binds `x5`'s, so `f` is two ways."""
    files = {"m.py": "def f(): pass\nfrom x import *\n", "u.py": "from m import f\n", **extra}
    (held,) = _imports(graph(files), "u.py")
    assert held.symbol == symbol


def test_a_name_is_followed_through_a_star_under_type_checking() -> None:
    """Where a name leads is followed through every import, those under `TYPE_CHECKING` among them, as a type checker
    reads it; whether it is bound two ways is asked of those that run alone (the review of 0.2.11-0.2.12 pinned this:
    no test told the two star filters apart)."""
    files = {
        "t.py": "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from x2 import *\n",
        "x2.py": "def g(): pass\n",
        "v.py": "from t import g\n",
    }
    (held,) = _imports(graph(files), "v.py")
    assert held.symbol == "x2.py::g"


@pytest.mark.parametrize(
    ("api", "found"),
    [("from . import utils\n", "pkg/utils.py"), ("import json as utils\n", "pkg/__init__.py")],
    ids=["the star's module imports the submodule itself", "the star's module imports another module as it"],
)
def test_a_submodule_a_package_s_star_passes_on_is_the_submodule(api: str, found: str) -> None:
    """The code review of 0.2.11-0.2.12, against CPython: `from .api import *` in the package, api.py running `from .
    import utils`, made `from pkg import utils` the package's own, though what the star passes on is the submodule
    itself; another module under the name is the package's own, `json`."""
    files = {"pkg/__init__.py": "from .api import *\n", "pkg/api.py": api, "pkg/utils.py": "x = 1\n"}
    (held,) = _imports(graph({**files, "main.py": "from pkg import utils\n"}), "main.py")
    assert (held.target, held.symbol) == (found, "")


def test_a_star_chain_however_deep_binds_a_name_again_and_stars_of_each_other_end() -> None:
    """The code review of 0.2.11-0.2.12, against CPython: read no deeper than `PASSED_ON`, a chain of four stars
    passing `f` on read as passing nothing, so `def f` before it stood, a confident wrong answer, where Python binds
    d's; and a package's star chain passing `cli` left the submodule. Each module is read once instead, so stars of
    each other, binding no `f`, still leave the module's own. And a definition four modules down, `d.py`'s `def f`
    then `from e import *`, is asked as at the top: asked at the depth it was reached, its star went unread and
    `d.py::f` stood, where Python binds e's (the Gemini audit's pass 10, 1.4m, on f458c70)."""
    chain = {
        "a.py": "from b import *\n",
        "b.py": "from c import *\n",
        "c.py": "from d import *\n",
        "d.py": "def f(): pass\n",
    }
    g = graph({**chain, "m.py": "def f(): pass\nfrom a import *\n", "u.py": "from m import f\n"})
    assert [one.symbol for one in _imports(g, "u.py")] == [""]
    cycle = {"a.py": "from b import *\n", "b.py": "from a import *\n"}
    g = graph({**cycle, "m.py": "def f(): pass\nfrom a import *\n", "u.py": "from m import f\n"})
    assert [one.symbol for one in _imports(g, "u.py")] == ["m.py::f"]
    package = {f"pkg/{one}": text.replace("from ", "from .") for one, text in chain.items() if one != "d.py"}
    files = {**package, "pkg/d.py": "def cli(): pass\n", "pkg/__init__.py": "from .a import *\n", "pkg/cli.py": ""}
    (held,) = _imports(graph({**files, "main.py": "from pkg import cli\n"}), "main.py")
    assert (held.target, held.symbol) == ("pkg/__init__.py", "")
    deep = {**chain, "d.py": "def f(): pass\nfrom e import *\n", "e.py": "def f(): pass\n", "z.py": "from a import f\n"}
    assert [one.symbol for one in _imports(graph(deep), "z.py")] == [""]


TWO_PROJECTS = {
    "proj1/app/__init__.py": "",
    "proj1/app/database/__init__.py": "",
    "proj1/app/database/engine.py": "engine = 1\n",
    "proj2/app/__init__.py": "",
    "proj2/app/database/__init__.py": "",
    "proj2/app/database/engine.py": "engine = 2\n",
}


def test_library_code_takes_its_own_package_s_copy_over_another_in_the_tree() -> None:
    """A limit re-measured on the owner's workspace on 2026-12-08, against CPython 3.14: a file runs as part of its
    package only where its own package is the one imported, so `app.database.engine` is its own copy; it read as
    ambiguous (283 imports, all in arjancodes-examples, a repository of projects that each hold an `app`)."""
    files = {**TWO_PROJECTS, "proj1/app/database/tables.py": "from app.database.engine import engine\nimport app\n"}
    first, whole = _imports(graph(files), "proj1/app/database/tables.py")
    assert (first.status, first.target, first.symbol) == (
        "local",
        "proj1/app/database/engine.py",
        "proj1/app/database/engine.py::engine",
    )
    assert (whole.status, whole.target) == ("local", "proj1/app/__init__.py")


def test_its_own_copy_lacking_the_module_takes_none_of_another_copy_s() -> None:
    """Python imports its own `app` and raises there: another copy's `app.cache` is never the answer."""
    files = {**TWO_PROJECTS, "proj2/app/cache.py": "", "proj1/app/database/tables.py": "import app.cache\n"}
    (held,) = _imports(graph(files), "proj1/app/database/tables.py")
    assert (held.status, held.target, held.candidates) == ("external", "", ())


def test_another_package_s_copies_stay_ambiguous() -> None:
    """The rule is the importer's own package's alone: two copies of another package stay ambiguous, both projects
    installed (CPython: proj1 first, proj1's engine; proj2 first, proj2's)."""
    files = {**TWO_PROJECTS, "proj1/lib/__init__.py": "", "proj1/lib/m.py": "import app.database.engine\n"}
    (held,) = _imports(build(files, commit="c", installed=["proj1", "proj2"]), "proj1/lib/m.py")
    assert held.status == "ambiguous"


def test_inside_a_package_or_below_a_tree_top_that_is_one_the_rule_says_nothing() -> None:
    """A folder inside a package is no root (the module's rule), so a package's top is its first package, through
    plain folders: `a/b/c/m.py` runs as `a.b.c.m`, and `import c.x` raises (CPython 3.14), as 0.3.1 read it. A
    top-level `__init__.py` makes the tree one package of no name, as an ADK agent's folder is, run from the folder
    above: `pkg` there is no top package, and `import pkg.x` stays outside, as before (the simplify pass and review
    round 1 of 0.3.2; each read as the nested copy)."""
    trees = {
        "a/b/c/m.py": {"a/__init__.py": "", "a/b/c/__init__.py": "", "a/b/c/x.py": "", "a/b/c/m.py": "import c.x\n"},
        "pkg/m.py": {"__init__.py": "", "pkg/__init__.py": "", "pkg/m.py": "import pkg.x\n", "pkg/x.py": ""},
        "plain/pkg/m.py": {
            "__init__.py": "",
            "plain/pkg/__init__.py": "",
            "plain/pkg/x.py": "",
            "plain/pkg/m.py": "import pkg.x\n",
        },
    }
    for importer, files in trees.items():
        (held,) = _imports(graph(files), importer)
        assert (held.status, held.target) == ("external", ""), importer


def test_a_root_above_the_own_one_that_holds_the_name_leaves_it_as_before() -> None:
    """Review round 1 of 0.3.2, against CPython 3.14: `examples/app/m.py` runs as `app.m` from `examples/`, taking
    `examples/app/x.py`, and as `examples.app.m` from the top (a namespace package), taking `app/x.py`; both stay
    candidates, as in 0.3.1. Without `examples/app/x.py`, the top's is the one, not none."""
    files = {
        "app/__init__.py": "",
        "app/x.py": "",
        "examples/app/__init__.py": "",
        "examples/app/x.py": "",
        "examples/app/m.py": "import app.x\n",
    }
    (held,) = _imports(graph(files), "examples/app/m.py")
    assert (held.status, held.candidates) == ("ambiguous", ("app/x.py", "examples/app/x.py"))
    del files["examples/app/x.py"]
    (held,) = _imports(graph(files), "examples/app/m.py")
    assert (held.status, held.target) == ("local", "app/x.py")


def test_a_top_package_that_extends_its_path_or_is_not_read_leaves_it_as_before() -> None:
    """Review round 1 of 0.3.2, against CPython 3.14: two copies of `azure` that each extend `__path__`
    (`pkgutil.extend_path`, as the Azure SDK's repository holds them) are one package, so blob's
    `from azure.core.exceptions import E` imports azure-core's, whichever root is first; it read as none. A top
    whose `__init__.py` was not read may extend it too."""
    extends = '__path__ = __import__("pkgutil").extend_path(__path__, __name__)\n'
    client = "sdk/storage/blob/azure/storage/blob/client.py"
    files = {
        "sdk/core/azure-core/azure/__init__.py": extends,
        "sdk/core/azure-core/azure/core/__init__.py": "",
        "sdk/core/azure-core/azure/core/exceptions.py": "class E(Exception): pass\n",
        "sdk/storage/blob/azure/__init__.py": extends,
        "sdk/storage/blob/azure/storage/__init__.py": "",
        "sdk/storage/blob/azure/storage/blob/__init__.py": "",
        client: "from azure.core.exceptions import E\n",
    }
    others = (
        "import pkgutil\n__path__ += pkgutil.extend_path(__path__, __name__)[1:]\n",  # review round 2, CPython-checked
        "import os\n__path__.append(os.path.join(os.path.dirname(__file__), 'more'))\n",
        "__import__('pkg_resources').declare_namespace(__name__)\n",
    )
    for top in (extends, *others, "(\n"):
        (held,) = _imports(graph({**files, "sdk/storage/blob/azure/__init__.py": top}), client)
        assert (held.status, held.target) == ("local", "sdk/core/azure-core/azure/core/exceptions.py"), top


def test_a_package_on_the_way_that_extends_its_path_leaves_it_as_before() -> None:
    """Review round 2 of 0.3.2, against CPython 3.14: a package below the top that appends another root's folder to
    its `__path__` takes that folder's modules, so proj1's `app.plugins.extra`, which only proj2 holds, imports
    proj2's; it read as none. 0.3.1's answer stands."""
    appends = 'import os\n__path__.append(os.path.join(os.path.dirname(__file__), "../../../proj2/app/plugins"))\n'
    files = {
        **TWO_PROJECTS,
        "proj1/app/plugins/__init__.py": appends,
        "proj2/app/plugins/__init__.py": "",
        "proj2/app/plugins/extra.py": "",
        "proj1/app/m.py": "import app.plugins.extra\n",
    }
    (held,) = _imports(graph(files), "proj1/app/m.py")
    assert (held.status, held.target) == ("local", "proj2/app/plugins/extra.py")


def test_which_copy_of_a_top_package_runs_is_for_the_other_copy_s_path_to_say() -> None:
    """Against CPython 3.14: proj1's `azure/blob.py` runs as `azure.blob` under whichever copy of `azure` is first on
    the path, so its `from azure import X` binds proj1's, or proj2's where proj2's copy extends its `__path__` to take
    proj1's folder; where proj2's is plain and first, `azure.blob` is no module. It read as proj1's where both extend
    or proj1's was not read, as the package the import names was not asked whether it extends its path (an outside
    audit of 0.3.2); then that package alone was asked, which says nothing of which copy is imported (review round 1
    of 0.3.3). The golden file holds these cases, and a package below the top (`app.plugins`)."""
    extends = "__path__ = __import__('pkgutil').extend_path(__path__, __name__)\n"
    unread = "(\n"
    importer = "proj1/azure/blob.py"
    rows = (  # proj1's copy, proj2's, the answer
        (extends, extends, "ambiguous"),
        (unread, extends, "ambiguous"),
        (extends, "", "local"),
        ("", extends, "ambiguous"),
        ("", "", "local"),
    )
    for own, other, answer in rows:
        files = {"proj1/azure/__init__.py": own + "X = 1\n", "proj2/azure/__init__.py": other + "X = 2\n"}
        (held,) = _imports(graph({**files, importer: "from azure import X\n"}), importer)
        if answer == "ambiguous":
            assert held.candidates == ("proj1/azure/__init__.py", "proj2/azure/__init__.py"), (own, other)
        else:
            assert held.symbol == "proj1/azure/__init__.py::X", (own, other)
        assert held.status == answer, (own, other)


# `missing` (codegraph 0.5.0, item 11, amb #1247/#1248): each case checked against CPython 3.14 (schema4 probes)

MISSING_FILES = {
    "lib.py": "def kept(): pass\n",
    "user.py": (
        "from lib import gone\nfrom lib import kept\ndef go():\n    from lib import also\n    gone()\n    also(1)\n"
    ),
}


def test_an_import_of_a_name_its_module_binds_no_way_is_missing_and_each_use_through_it() -> None:
    """Python runs lib.py, then raises ImportError: the import reaches lib.py and no definition, and its importers
    count it as before; a use through it, at the module's top or a function's own import, is `missing` too."""
    g = graph(MISSING_FILES)
    assert [(one.name, one.status, one.target, one.symbol) for one in _imports(g, "user.py")] == [
        ("gone", "missing", "lib.py", ""),
        ("kept", "local", "lib.py", "lib.py::kept"),
        ("also", "missing", "lib.py", ""),
    ]
    assert g.importers("lib.py") == ("user.py",)
    assert {(one.name, one.status, one.target) for one in g.uses if one.user == "go"} == {
        ("gone", "missing", "lib.py"),
        ("also", "missing", "lib.py"),
    }
    assert Graph.from_json(g.to_json()) == g


@pytest.mark.parametrize(
    ("lib", "extra"),
    [
        ("from other import *\n", {}),
        ("def __getattr__(name): return name\n", {}),
        ("x = 1\n", {"lib/gone/m.py": ""}),
        ("globals().update(gone=1)\n", {}),
        ("def init():\n    global gone\n    gone = 1\ninit()\n", {}),
        ("import enum\n@enum.global_enum\nclass F(enum.IntFlag):\n    gone = 1\n", {}),
        ("import sys\nsys.modules[__name__].gone = 1\n", {}),
        ("import builtins\nbuiltins.globals()['gone'] = 1\n", {}),
        ("import builtins\nbuiltins.exec('gone = 1')\n", {}),
        ("import builtins as _b\n_b.exec('gone = 1')\n", {}),
        ("exec('gone = 1')\n", {}),
        ("_exec = exec\n_exec('gone = 1')\n", {}),
        ("from builtins import exec as _exec\n_exec('gone = 1')\n", {}),
        ("__builtins__['exec']('gone = 1')\n", {}),
        ("def run(tool): tool('gone = 1', globals())\nrun(exec)\n", {}),
        ("for each in (exec,):\n    each('gone = 1')\n", {}),
        ("getattr(__import__('builtins'), 'exec')('gone = 1')\n", {}),
        ("names = vars\nnames()['gone'] = 1\n", {}),
        ("class Held: locals\ndef run(held=globals): held()['gone'] = 1\nrun()\n", {}),
        ("import sys as _sys\n_sys.modules[__name__].gone = 1\n", {}),
        ("import sys as s\ns.modules[__name__].gone = 1\n", {}),
        ("from sys import modules\nmodules[__name__].gone = 1\n", {}),
        ("from sys import path, modules as held\nheld[__name__].gone = 1\n", {}),
        ("from sys import (\n    modules,\n)\nmodules[__name__].gone = 1\n", {}),
        ("from sys import \\\n    modules\nmodules[__name__].gone = 1\n", {}),
        ("from sys import (\n    path,  # searched (first)\n    modules,\n)\nmodules[__name__].gone = 1\n", {}),
        ("def init():\n    try:\n        global gone\n        gone = 1\n    finally: pass\ninit()\n", {}),
        ("class C:\n    if True:\n        global gone\n        gone = 1\n", {}),
        ("import enum\nenum.IntEnum._convert_('gone', 'lib', lambda name: False)\n", {}),
    ],
    ids=[
        "a star",
        "its own getattr",
        "a folder of the name",
        "globals",
        "a global",
        "global_enum",
        "sys.modules",
        "builtins.globals",
        "builtins.exec",
        "an alias of builtins",
        "exec",
        "an alias of exec",
        "exec imported under another name",
        "exec of __builtins__",
        "exec passed on",
        "exec looped over",
        "exec asked for by name",
        "an alias of vars",
        "a default of globals",
        "an alias of sys",
        "another alias of sys",
        "modules imported from sys",
        "modules imported under another name",
        "modules imported over several lines",
        "modules imported past a backslash",
        "modules imported past a comment",
        "a global in a function's block",
        "a global in a class's block",
        "_convert_",
    ],
)
def test_a_name_its_module_may_bind_after_all_is_never_missing(lib: str, extra: dict[str, str]) -> None:
    """CPython 3.14 runs each: a star may pass it on, `__getattr__` answers it (PEP 562), a folder of the name is a
    namespace subpackage, and a module may write its own globals by no statement `_binds_not` reads (the refinement of
    2026-12-15: about 30 of the standard library's 35 imports read missing ran so)."""
    path = "lib/__init__.py" if extra else "lib.py"
    g = graph({path: lib, "user.py": "from lib import gone\n", **extra})
    assert [one.status for one in _imports(g, "user.py")] == ["local"]


def test_a_text_full_of_what_may_give_sys_modules_is_read_in_time() -> None:
    """A pattern over the text looked from each `sys as s` to the end of the file, and from each parenthesis left open
    (review round 1 of 0.5.10: 8,000 comments took 13.8 s, measured)."""
    text = "def f():\n    import sys as s\n" * 8000 + "# from sys import (path\n" * 8000
    began = time.process_time()
    assert build({"lib.py": text}, commit="c").unparsed() == ()
    assert time.process_time() - began < 5.0


@pytest.mark.parametrize(
    "lib",
    [
        "def _try_to_convert_date(x): return x\n",
        "class S:\n    def vars(self): return self.source_vars()\n    def source_vars(self): return 1\n",
        "class S:\n    def go(self, shell): return shell.vars()\n",
        "def run(db): return db.exec('select 1')\n",
        "async def run(): return await create_subprocess_exec('ls')\n",
        "held = vars(object)\n",
        "class S:\n    def __init__(self, vars): self.vars = vars\n",
        "def go(run, locals): return run(vars=locals)\n",
        "def go(one, vars): return one == vars\n",
        "import builtins\ndef go(): return builtins.open\n",
        "import builtins\ndef source_vars(): return builtins.open\n",
        "def php_builtins(vars): return vars\n",
        "from sys import path\ndef modules(): return path\n",
        "import sys as s\ndef go(): return s.path\n",
    ],
    ids=[
        "a longer name with _convert_",
        "a longer name with vars",
        "a method vars",
        "a method exec",
        "a longer exec",
        "the names of an object",
        "a parameter vars kept",
        "a keyword vars",
        "a parameter vars compared",
        "another builtin",
        "another builtin beside a longer name",
        "a longer name than builtins",
        "another name of sys",
        "another member of sys under an alias",
    ],
)
def test_a_longer_name_or_a_method_that_holds_a_builtin_s_name_writes_no_module(lib: str) -> None:
    """The pattern had no word boundary, so `from click.types import nope` went unnamed for `_try_to_convert_date`
    alone (adk-review's planted changes, amb #1589; CPython 3.14: ImportError)."""
    held = types.ModuleType("lib")
    exec(lib, held.__dict__)
    assert not hasattr(held, "gone")
    g = graph({"lib.py": lib, "user.py": "from lib import gone\n"})
    assert [one.status for one in _imports(g, "user.py")] == ["missing"]


def test_a_dunder_and_an_import_that_never_runs_are_never_missing() -> None:
    """`from lib import __file__` runs, as every module has one; an import under `TYPE_CHECKING` never runs."""
    text = "import typing\nfrom lib import __file__\nif typing.TYPE_CHECKING:\n    from lib import gone\n"
    g = graph({"lib.py": "x = 1\n", "user.py": text})
    assert [one.status for one in _imports(g, "user.py")] == ["external", "local", "local"]


def test_a_submodule_the_package_does_not_bind_is_the_submodule_never_missing() -> None:
    g = graph({"pkg/__init__.py": "", "pkg/sub.py": "", "user.py": "from pkg import sub\n"})
    assert [(one.status, one.target) for one in _imports(g, "user.py")] == [("local", "pkg/sub.py")]


def test_a_base_through_a_missing_import_reaches_nothing_as_any_base_reaching_a_file() -> None:
    """The corpus diff of 0.5.0: pygments' `class CplintLexer(PrologLexer)` read `missing` where `link` reads a base
    that reaches a module's file alone as unresolved."""
    g = graph({"lib.py": "x = 1\n", "user.py": "from lib import Gone\nclass C(Gone):\n    pass\n"})
    assert [(one.kind, one.status) for one in g.uses if one.user == "C"] == [("base", "unresolved")]


@pytest.mark.parametrize(
    ("files", "importer"),
    [
        ({"pkg/__init__.py": "x = 1\n", "user.py": "from pkg import _speedups\n"}, "user.py"),
        ({"pkg/__init__.py": "from . import _speedups\n"}, "pkg/__init__.py"),
        ({"m.pyi": "def a() -> int: ...\n", "user.py": "from m import b\n"}, "user.py"),
        (
            {
                "loopmod.py": "import os\nfor VALUE in (1, 2):\n    pass\nwith open(os.devnull) as HANDLE:\n    pass\n"
                "match 3:\n    case CAP:\n        pass\nif (W := 5):\n    pass\n",
                "user.py": "from loopmod import VALUE, HANDLE, CAP, W\n",
            },
            "user.py",
        ),
        (
            {
                "pkg/__init__.py": "",
                "pkg/_lazy.py": "def __getattr__(name):\n    return name.upper()\n",
                "pkg/mod.py": "from ._lazy import __getattr__\n",
                "user.py": "from pkg.mod import anything\n",
            },
            "user.py",
        ),
        ({"m.py": "class C:\n    global G\n    G = 1\n", "user.py": "from m import G\n"}, "user.py"),
        (
            {"m.py": "class C:\n    global G\n    for G in (1,):\n        pass\n", "user.py": "from m import G\n"},
            "user.py",
        ),
        (
            {"m.py": "def f():\n    class C:\n        global G\n        G = 1\nf()\n", "user.py": "from m import G\n"},
            "user.py",
        ),
    ],
    ids=[
        "a package's submodule",
        "a package's own",
        "a stub",
        "a loop, a with, a capture, a walrus",
        "an imported getattr",
        "a class body's global",
        "a class body's global loop",
        "a class body's global in a function",
    ],
)
def test_a_name_a_module_may_bind_by_what_no_statement_here_reads_is_never_missing(
    files: dict[str, str], importer: str
) -> None:
    """Review round 1 of 0.5.0, each run under CPython 3.14: a package's `__init__.py`, as Python then tries the name
    as its submodule, which a file the caller does not list may answer (`_speedups` compiled, present as a `.pyc`
    alone, runs); a stub, `.pyi`, whose compiled module may define more (`from m import b` runs); a name a loop, a
    `with`, a match capture or a walrus binds at the module's top (`2 True`, `3 5`); a module whose `__getattr__` an
    import binds (`ANYTHING`); review round 3 of 0.5.0, a name a class body declares `global` and binds, by an
    assignment or a loop, in a class at the top or in a function the module calls (each prints `1`). Each stays as it
    was, reaching its file and no definition."""
    statuses = [one.status for one in _imports(graph(files), importer)]
    assert statuses and set(statuses) == {"local"}


#: A module that binds `gone` by a statement that also takes it away, and whether something else there binds it to stay.
CAUGHT = "try: raise ValueError\nexcept ValueError as gone: pass\n"
TAKEN = {
    "an exception's name": (CAUGHT, False),
    "a group's exception's name": ("try: raise ValueError\nexcept* ValueError as gone: pass\n", False),
    "a function's global": (f"def go():\n    global gone\n{indent(CAUGHT, '    ')}go()\n", False),
    "a class body's global": (f"class C:\n    global gone\n{indent(CAUGHT, '    ')}", False),
    "a deletion that never runs": ("if False: del gone\n", False),
    "a function's global deleted": ("def go():\n    global gone\n    del gone\n", False),
    "an exception's name, then a loop": (f"{CAUGHT}for gone in (1,): pass\n", True),
    "a loop, then an exception's name that never binds": (
        "for gone in (1,): pass\n" + CAUGHT.replace("raise ", ""),
        True,
    ),
    "a function's global by both": (
        f"def go():\n    global gone\n{indent(CAUGHT, '    ')}    for gone in (1,): pass\ngo()\n",
        True,
    ),
    "a class body's global under one block with its handler": (
        f"class C:\n    if True:\n        global gone\n{indent(CAUGHT, '        ')}",
        False,
    ),
    "a class body's global by both, under one block": (
        f"class C:\n    if True:\n        global gone\n{indent(CAUGHT, '        ')}        def gone(): pass\n",
        True,
    ),
    "a class body's global by both": (
        f"class C:\n    global gone\n{indent(CAUGHT, '    ')}    def gone(): pass\n",
        True,
    ),
}


@pytest.mark.parametrize(("lib", "stays"), TAKEN.values(), ids=TAKEN)
def test_a_name_python_deletes_as_its_handler_ends_binds_nothing_to_import(lib: str, stays: bool) -> None:
    """Python deletes an exception's name as its handler ends, so no import finds it (adk-review's set of planted
    changes, amb #1672; codegraph 0.5.8), nor one a `del` alone names; one bound another way too may stay."""
    held = types.ModuleType("lib")
    exec(lib, held.__dict__)
    assert hasattr(held, "gone") == stays
    g = graph({"lib.py": lib, "user.py": "from lib import gone\n"})
    assert [one.status for one in _imports(g, "user.py")] == ["local" if stays else "missing"]


def test_an_exception_s_name_is_its_value_inside_its_handler() -> None:
    """The handler's own code holds the exception, as a function holds a local, though no import finds the name: its
    call is of no class known, and a read of it is no use of the module's."""
    lib = "try: raise ValueError\nexcept ValueError as gone:\n    print(gone.args)\n    gone.add_note('x')\n"
    assert [(one.name, one.status) for one in graph({"lib.py": lib}).uses] == [("gone.add_note", "unresolved")]


def test_an_import_s_line_is_its_name_s_own() -> None:
    """In an import over several lines each name stands on its own line, where a reader looks for it and where Python
    marks it (adk-review keeps one finding a line, so a break on the statement's first line was told twice, beside the
    name's own; found on 2026-12-25). The statement's line, for a name on it."""
    lib = "class Repo:\n    def save(self): pass\ndef old(): pass\n"
    use = "from lib import (\n    Repo,\n    old as gone,\n)\nimport os, \\\n    lib\nfrom lib \\\n    import *\n"
    held = graph({"lib.py": lib, "use.py": use})
    assert [(one.line, one.bound) for one in held.imports if one.path == "use.py"] == [
        (2, "Repo"),
        (3, "gone"),
        (5, "os"),
        (6, "lib"),
        (8, "*"),
    ]


def test_a_name_a_function_s_own_import_binds_over_several_lines_is_followed() -> None:
    """The line is the key a function's own import is found by: the three modules that read it must agree on it."""
    lib = "class Repo:\n    def save(self): pass\ndef make(): return Repo()\n"
    use = (
        "def run():\n    from lib import (\n        Repo,\n        make,\n    )\n    Repo().save()\n    make().save()\n"
    )
    held = graph({"lib.py": lib, "use.py": use})
    assert [one.line for one in held.callers("lib.py::Repo.save")] == [6, 7]
    assert [one.line for one in held.callers("lib.py::make")] == [7]


def test_a_broken_import_is_said_at_the_name_s_own_line() -> None:
    use = "from lib import (\n    keep,\n    old,\n)\n"
    base = graph({"lib.py": "def keep(): pass\ndef old(): pass\n", "use.py": use})
    head = graph({"lib.py": "def keep(): pass\n", "use.py": use})
    assert [one.head.line for one in diff(base, head).broken_imports] == [3]
