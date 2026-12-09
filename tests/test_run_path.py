"""An absolute import resolves only from the folders the importing file's run puts on its path: the folders above it
(its own a script's, a test's as pytest inserts it, a package's root, each a `python -m` run from there), the roots its
project's configuration declares, and the folders its `sys.path` edits add, built from `__file__`. A copy elsewhere in
the tree is no answer: measured for 0.4.0 against CPython over the standard library, the owner's three repositories,
arjancodes-examples and ruview, every one of the 50 wrong answers came from taking such a copy. Each expected answer
here was checked against CPython 3.14, its files written out and run as the test says."""

from __future__ import annotations

import pytest
from conftest import graph

from codegraph import build
from codegraph.extract import extract

UV_ROOT = '[tool.uv.build-backend]\nmodule-root = "lib"\n'
INSERT_LIB = "import sys, os\nsys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'lib'))\n"
PACKAGED = '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'


def _answers(g, path: str) -> list[tuple[str, str, tuple[str, ...]]]:
    return [(one.status, one.target, one.candidates) for one in g.imports if one.path == path]


# (a) the folders above the importing file


def test_a_script_reaches_no_lone_copy_in_a_folder_off_its_run_path() -> None:
    """arjancodes-examples' 2024/burn/stripe_api_helpers.py read `import stripe` as 2026/facade/stripe.py; CPython: no
    run of the script reaches it (`python burn/helpers.py`, `-m burn.helpers` from the top, `-m helpers` from burn)."""
    g = graph({"burn/helpers.py": "import stripe\n", "facade/stripe.py": ""})
    assert _answers(g, "burn/helpers.py") == [("external", "", ())]


def test_of_two_copies_the_one_in_a_folder_above_the_file_is_its_answer() -> None:
    """CPython: `python -m tools.run` from proj1 imports proj1/util.py; no run of it reaches proj2's copy, which was a
    candidate before."""
    g = graph({"proj1/tools/run.py": "import util\n", "proj1/util.py": "", "proj2/util.py": ""})
    assert _answers(g, "proj1/tools/run.py") == [("local", "proj1/util.py", ())]


def test_two_folders_above_the_file_that_both_hold_the_name_leave_it_ambiguous() -> None:
    """CPython: `-m c.run` from a/b imports a/b/m.py, `-m b.c.run` from a imports a/m.py: which runs is not known. A
    guard: 0.3.3 read it so too."""
    g = graph({"a/b/c/run.py": "import m\n", "a/m.py": "", "a/b/m.py": ""})
    assert _answers(g, "a/b/c/run.py") == [("ambiguous", "", ("a/b/m.py", "a/m.py"))]


def test_a_test_reaches_no_dotted_module_one_file_off_its_run_path_holds() -> None:
    """Golden case `a test reaches a dotted module one file alone holds anywhere`, changed: CPython raises
    ModuleNotFoundError with tests/ on the path, and with the top too; arjancodes-examples' emre/.../test_railway.py
    read `returns.maybe` as 2024/returns/maybe.py, which no run of it reaches."""
    g = graph(
        {
            "apps/__init__.py": "",
            "apps/app_01/support/__init__.py": "",
            "apps/app_01/support/lookup.py": "x = 1\n",
            "tests/test_app_01.py": "from app_01.support.lookup import x\n",
        }
    )
    assert _answers(g, "tests/test_app_01.py") == [("external", "", ())]


def test_a_copy_of_a_top_package_another_root_extends_stays_a_candidate() -> None:
    """Where some root's copy of the name's top package extends its `__path__`, distributions of one namespace are
    installed together, so which roots a run holds is not known: every root's copy stays a candidate, as before (the
    golden case `a top package another copy extends`). A guard: 0.3.3 read it so too."""
    g = graph(
        {
            "proj1/azure/__init__.py": "X = 1\n",
            "proj2/azure/__init__.py": "__path__ = __import__('pkgutil').extend_path(__path__, __name__)\nX = 2\n",
            "proj1/azure/blob.py": "from azure import X\n",
        }
    )
    assert _answers(g, "proj1/azure/blob.py") == [
        ("ambiguous", "", ("proj1/azure/__init__.py", "proj2/azure/__init__.py"))
    ]


# (b) the roots the configuration declares


SRC_LAYOUT = {
    "src/payments/__init__.py": "",
    "src/payments/charge.py": "def charge(): pass\n",
    "tests/test_charge.py": "from payments.charge import charge\n",
    "scripts/run.py": "import payments.charge\n",
}


def test_a_src_layout_is_reached_where_its_project_is_packaged() -> None:
    """CPython: with src on the path, as an install puts it, payments.charge is src/payments/charge.py; with tests/
    (pytest's insertion) or the top alone, ModuleNotFoundError. A project with no [build-system] is never installed."""
    alone = build(SRC_LAYOUT, commit="c")
    assert _answers(alone, "tests/test_charge.py") == [("external", "", ())]
    packaged = build(SRC_LAYOUT, commit="c", config={"pyproject.toml": PACKAGED})
    assert _answers(packaged, "tests/test_charge.py") == [("local", "src/payments/charge.py", ())]
    assert _answers(packaged, "scripts/run.py") == [("local", "src/payments/charge.py", ())]
    unpackaged = build(SRC_LAYOUT, commit="c", config={"pyproject.toml": '[project]\nname = "p"\n'})
    assert _answers(unpackaged, "tests/test_charge.py") == [("external", "", ())]


@pytest.mark.parametrize(
    "config",
    [
        {"pyproject.toml": PACKAGED + '[tool.setuptools.package-dir]\n"" = "lib"\n'},
        {"pyproject.toml": PACKAGED + '[tool.setuptools.packages.find]\nwhere = ["lib"]\n'},
        {"pyproject.toml": PACKAGED + '[tool.hatch.build.targets.wheel]\npackages = ["lib/payments"]\n'},
        {"pyproject.toml": PACKAGED + '[tool.poetry]\npackages = [{include = "payments", from = "lib"}]\n'},
        {"pyproject.toml": '[build-system]\nbuild-backend = "uv_build"\n' + UV_ROOT},
        {"setup.py": "from setuptools import setup\nsetup(package_dir={'': 'lib'})\n"},
        {"setup.py": "from setuptools import setup\nsetup()\n", "setup.cfg": "[options]\npackage_dir =\n    = lib\n"},
    ],
    ids=["package-dir", "find-where", "hatch", "poetry", "uv_build", "setup.py", "setup.cfg"],
)
def test_each_build_backend_names_its_install_root(config: dict[str, str]) -> None:
    """CPython: with lib on the path, payments.charge is lib/payments/charge.py."""
    files = {
        "lib/payments/__init__.py": "",
        "lib/payments/charge.py": "",
        "tests/test_charge.py": "import payments.charge\n",
    }
    g = build(files, commit="c", config=config)
    assert _answers(g, "tests/test_charge.py") == [("local", "lib/payments/charge.py", ())]


@pytest.mark.parametrize(
    "config",
    [
        {"pyproject.toml": '[tool.pytest.ini_options]\npythonpath = ["src"]\n'},
        {"pyproject.toml": '[tool.pytest.ini_options]\npythonpath = "src"\n'},
        {"pyproject.toml": '[tool.pytest]\npythonpath = ["src"]\n'},
        {"pytest.ini": "[pytest]\npythonpath = src\n"},
        {"tox.ini": "[pytest]\npythonpath = src\n"},
        {"setup.cfg": "[tool:pytest]\npythonpath = src\n"},
    ],
    ids=["ini_options", "ini_options-string", "tool.pytest", "pytest.ini", "tox.ini", "setup.cfg"],
)
def test_pytests_pythonpath_reaches_a_test_and_nothing_else(config: dict[str, str]) -> None:
    """pytest puts `pythonpath` on the path for its own run, a test's: arjancodes-examples' 2024/dataroast/after/tests
    read `events` as 2026/webhook/v3/events.py, where CPython, src on the path, imports after/src/events.py. A script
    of the project runs with no such entry: CPython raises ModuleNotFoundError."""
    files = {"src/events.py": "", "tests/test_events.py": "import events\n", "tools/run.py": "import events\n"}
    g = build(files, commit="c", config=config)
    assert _answers(g, "tests/test_events.py") == [("local", "src/events.py", ())]
    assert _answers(g, "tools/run.py") == [("external", "", ())]


def test_a_projects_roots_reach_its_own_files_alone() -> None:
    """Two projects in one tree, each with its own environment: CPython, with p1/src on the path, imports p1's shop;
    p2's test runs with p1 never installed, and raises ModuleNotFoundError."""
    files = {
        "p1/src/shop/__init__.py": "",
        "p1/tests/test_a.py": "import shop\n",
        "p2/tests/test_b.py": "import shop\n",
    }
    g = build(files, commit="c", config={"p1/pyproject.toml": PACKAGED, "p2/pyproject.toml": PACKAGED})
    assert _answers(g, "p1/tests/test_a.py") == [("local", "p1/src/shop/__init__.py", ())]
    assert _answers(g, "p2/tests/test_b.py") == [("external", "", ())]


def test_a_conftests_folder_is_on_the_path_of_the_tests_below_it() -> None:
    """pytest's rootdir insertion puts each conftest.py's first folder upward with no `__init__.py` on the path before
    the tests below it run: CPython, pkg/ns/tests on the path, imports pkg/ns/tests/helpers.py, though pkg is a
    package and no root."""
    files = {
        "pkg/__init__.py": "",
        "pkg/ns/tests/conftest.py": "",
        "pkg/ns/tests/helpers.py": "",
        "pkg/ns/tests/unit/test_a.py": "import helpers\n",
    }
    assert _answers(graph(files), "pkg/ns/tests/unit/test_a.py") == [("local", "pkg/ns/tests/helpers.py", ())]


def test_folders_an_environment_installs_are_on_every_files_path() -> None:
    """codegraph_rag builds a consumer with its dependencies' library files under their repositories' names: each
    dependency's root is on the consumer's path, as its environment installs it."""
    files = {"dep/src/lib/__init__.py": "", "app/main.py": "import lib\n"}
    assert _answers(build(files, commit="c"), "app/main.py") == [("external", "", ())]
    g = build(files, commit="c", installed=["dep/src"])
    assert _answers(g, "app/main.py") == [("local", "dep/src/lib/__init__.py", ())]


def test_a_configuration_that_does_not_parse_declares_nothing_and_text_must_be_text() -> None:
    files = {"src/events.py": "", "tests/test_events.py": "import events\n"}
    g = build(files, commit="c", config={"pyproject.toml": "[tool.pytest.ini_options\n", "/abs/pytest.ini": ""})
    assert _answers(g, "tests/test_events.py") == [("external", "", ())]
    with pytest.raises(TypeError):
        build(files, commit="c", config={"pyproject.toml": b"[build-system]"})  # type: ignore[dict-item]
    with pytest.raises(TypeError):
        build(files, commit="c", installed=[b"src"])  # type: ignore[list-item]


# (c) the file's own sys.path edits


def test_a_sys_path_edit_built_from_file_is_read_exactly() -> None:
    text = (
        "import os, sys\n"
        "from pathlib import Path\n"
        "from os.path import dirname as up\n"
        "ROOT = Path(__file__).resolve().parents[1]\n"
        "sys.path.insert(0, str(ROOT / 'lib'))\n"
        "sys.path.append(os.path.join(up(os.path.abspath(__file__)), '..', 'shared'))\n"
        "def main():\n"
        "    here = Path(__file__).parent\n"
        "    sys.path.insert(0, str(here.parent.parent))\n"
        "sys.path.insert(0, 'relative/to/the/working/directory')\n"
        "sys.path.insert(0, str(Path(__file__).parents[5]))\n"
        "sys.path.insert(0, os.environ['X'])\n"
    )
    from codegraph.syspath import PathEdit  # here, so the other tests run on the commit before (validate-change)

    held = extract("app/tools/run.py", text).path_edits
    assert held == (PathEdit(5, "app/lib"), PathEdit(6, "app/shared"), PathEdit(9, ""))


def test_a_name_bound_twice_is_no_folder_and_no_edit_is_read_without_sys_path() -> None:
    text = "import sys\nfrom pathlib import Path\nR = Path(__file__).parent\nR = R.parent\nsys.path.insert(0, str(R))\n"
    assert extract("a/b/run.py", text).path_edits == ()
    assert extract("a/b/run.py", "import os\nX = os.path.dirname(__file__)\n").path_edits == ()


def test_a_sys_path_edit_reaches_its_folder_for_the_imports_after_it() -> None:
    """ruview's scripts insert their sibling folders from `__file__` (`sys.path.insert(0, str(Path(__file__).parent
    ...))`). CPython: before the edit runs, `import util` raises ModuleNotFoundError; after it, lib/util.py."""
    files = {
        "tools/run.py": (
            "import sys\nfrom pathlib import Path\nimport util\n"
            "sys.path.insert(0, str(Path(__file__).parent.parent / 'lib'))\nimport util\n"
        ),
        "lib/util.py": "",
    }
    assert _answers(graph(files), "tools/run.py")[2:] == [("external", "", ()), ("local", "lib/util.py", ())]


def test_a_conftests_sys_path_edit_reaches_the_tests_below_it() -> None:
    """A conftest.py runs before the tests below it: CPython, its `sys.path.insert` of the project's lib in place,
    imports lib/util.py from tests/unit/test_a.py; a test elsewhere is not below it."""
    files = {
        "tests/conftest.py": INSERT_LIB,
        "tests/unit/test_a.py": "import util\n",
        "other/test_b.py": "import util\n",
        "lib/util.py": "",
    }
    g = graph(files)
    assert _answers(g, "tests/unit/test_a.py") == [("local", "lib/util.py", ())]
    assert _answers(g, "other/test_b.py") == [("external", "", ())]


def test_an_edit_and_the_files_own_folder_that_both_hold_the_name_leave_it_ambiguous() -> None:
    """CPython: `sys.path.insert(0, ...)` puts lib before the script's own folder, so lib/util.py; `append` puts it
    after, so tools/util.py: which, an edit's place and whether it runs first, is not followed."""
    files = {
        "tools/edited.py": INSERT_LIB + "import util\n",
        "tools/util.py": "",
        "lib/util.py": "",
    }
    g = graph(files)
    assert _answers(g, "tools/edited.py")[-1] == ("ambiguous", "", ("lib/util.py", "tools/util.py"))


#: Each edit of a/b/m.py with the folder CPython 3.14 puts on the path, run as a script: `os.path.dirname` and
#: `.parent` drop the last part as written, a literal `..`, `.` or empty one among them, where `abspath`, `normpath`,
#: `realpath` and `.resolve()` collapse them first, and `Path` drops `.` and empty parts but keeps `..`.
LEXICAL = [
    ("", "os.path.dirname(os.path.join(os.path.dirname(__file__), '..'))", "a/b"),
    ("", "str((Path(__file__).parent / '..').parent)", "a/b"),
    ("", "str((Path(__file__).parent / '..').parents[0])", "a/b"),
    ("", "str(Path(__file__).parent.joinpath('..').parent)", "a/b"),
    ("", "str((Path(__file__).parent / '..').absolute().parent)", "a/b"),
    ("", "os.path.dirname(str(Path(__file__).parent / '..'))", "a/b"),
    ("", "os.path.dirname(os.path.dirname(os.path.join(os.path.dirname(__file__), '..', '..')))", "a/b"),
    ("", "os.path.dirname(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), '..'))", ""),
    ("", "os.path.dirname(os.path.join(os.path.dirname(__file__), 'x/..'))", "a/b/x"),
    ("", "str((Path(__file__).parent / 'x/..').parent)", "a/b/x"),
    ("", "os.path.dirname(os.path.join(os.path.dirname(__file__), '.'))", "a/b"),
    ("", "os.path.dirname(os.path.join(os.path.dirname(__file__), ''))", "a/b"),
    ("", "os.path.dirname(os.path.join(os.path.dirname(__file__), 'x/'))", "a/b/x"),
    ("", "os.path.dirname(os.path.join(os.path.dirname(__file__), 'x', ''))", "a/b/x"),
    ("", "os.path.dirname(os.path.join(os.path.dirname(__file__), 'x//y'))", "a/b/x"),
    ("HERE = os.path.join(os.path.dirname(__file__), '..')\n", "os.path.dirname(HERE)", "a/b"),
    ("HERE = Path(__file__).parent / '..'\n", "str(HERE.parent)", "a/b"),
    ("HERE = os.path.join(os.path.dirname(__file__), '.')\n", "os.path.dirname(HERE)", "a/b"),
    ("", "os.path.dirname(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))", ""),
    ("", "os.path.dirname(os.path.realpath(os.path.join(os.path.dirname(__file__), '..')))", ""),
    ("", "str((Path(__file__).parent / '..').resolve().parent)", ""),
    ("", "str(Path(os.path.join(os.path.dirname(__file__), '.')).parent)", "a"),
    ("", "str((Path(__file__).parent / './x/').parent)", "a/b"),
    ("", "os.path.join(os.path.dirname(__file__), '..')", "a"),
]


@pytest.mark.parametrize(("bound", "edit", "folder"), LEXICAL)
def test_dirname_and_parent_drop_the_last_part_as_written(bound: str, edit: str, folder: str) -> None:
    """Review round 1 of 0.4.0 (F9): each step was read as if it collapsed `..`, so `os.path.dirname` after a literal
    `..` read one folder up from where CPython stands, and after a literal `.` or a trailing `/` too."""
    text = f"import os, sys\nfrom pathlib import Path\n{bound}sys.path.insert(0, {edit})\n"
    assert [one.folder for one in extract("a/b/m.py", text).path_edits] == [folder]


def test_a_parents_index_past_the_tree_s_top_is_no_folder() -> None:
    """`Path(__file__).parents[i]` past the tree's top is none of its folders; an index too large for a tuple of that
    many steps raised OverflowError from the whole build (found fixing F9 of review round 1 of 0.4.0)."""
    edit = "import sys\nfrom pathlib import Path\nsys.path.insert(0, str(Path(__file__).parents[{}]))\n"
    assert extract("a/b/m.py", edit.format(1_000)).path_edits == ()
    assert extract("a/b/m.py", edit.format(10**20)).path_edits == ()
