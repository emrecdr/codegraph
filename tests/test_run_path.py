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
from codegraph.config import declared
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


EXTENDS = "__path__ = __import__('pkgutil').extend_path(__path__, __name__)\n"


@pytest.mark.parametrize(
    ("files", "answer"),
    [
        ({"ns/a.py": "", "lib/ns/__init__.py": "", "lib/ns/a.py": ""}, ("local", "lib/ns/a.py", ())),
        (
            {"r1/ns/__init__.py": "", "r1/ns/a.py": "", "r2/ns/__init__.py": "", "r2/ns/a.py": "", "r3/ns/a.py": ""},
            ("ambiguous", "", ("r1/ns/a.py", "r2/ns/a.py")),
        ),
        ({"r1/ns/sub/a.py": "", "r2/ns/sub/__init__.py": "", "r2/ns/sub/a.py": ""}, ("local", "r2/ns/sub/a.py", ())),
        ({"r1/ns.py": "", "r1/ns/a.py": "", "r2/ns/a.py": ""}, ("external", "", ())),
        (
            {"r1/ns/a.py": "", "r2/ns/__init__.py": EXTENDS, "r2/ns/a.py": ""},
            ("ambiguous", "", ("r1/ns/a.py", "r2/ns/a.py")),
        ),
    ],
    ids=["regular", "two regular", "below namespace parents", "a module", "extends its path"],
)
def test_a_regular_package_or_a_module_comes_before_a_namespace_portion_in_any_order(files, answer) -> None:
    """CPython 3.14, each root first in turn: namespace portions (folders of no `__init__.py`) are taken only where no
    root holds the name as a regular package or a module, so lib/ns/a.py, ns/a.py never; of two regular copies the
    first on the path, which is not known, r3's never; below parents that are portions, the regular `sub` at any
    depth; r1's module `ns`, which then raises ("'ns' is not a package"); and a regular copy that extends its
    `__path__` holds r1's folder too, as it held it before. It was ambiguous, or the script's own folder's copy where
    that was a portion; 0 such imports in eight repositories (the study of codegraph against adk-review)."""
    roots = sorted({path.partition("/")[0] for path in files} - {"ns"})  # the top's own ns/ is the script's folder's
    named = "ns.sub.a" if any("/sub/" in path for path in files) else "ns.a"
    g = build({**files, "run.py": f"import {named}\n"}, commit="c", installed=roots)
    assert _answers(g, "run.py") == [answer]


def test_a_regular_package_on_pytests_pythonpath_comes_before_the_tests_portion_but_never_a_scripts() -> None:
    """The study's scenario, against CPython 3.14: with `pythonpath = . lib`, pytest imports lib/ns/a.py for the test
    in either order (it was ambiguous); `python run.py` has the top alone on its path, and imports ns/a.py."""
    files = {"ns/a.py": "", "lib/ns/__init__.py": "", "lib/ns/a.py": ""}
    files |= {"tests/test_n.py": "import ns.a\n", "run.py": "import ns.a\n"}
    g = build(files, commit="c", config={"pytest.ini": "[pytest]\npythonpath = . lib\n"})
    assert _answers(g, "tests/test_n.py") == [("local", "lib/ns/a.py", ())]
    assert _answers(g, "run.py") == [("local", "ns/a.py", ())]


@pytest.mark.parametrize(
    ("files", "named", "packages"),
    [
        ({"ns/a.py": "", "lib/ns/__init__.py": ""}, "ns.a", ("lib/ns/__init__.py",)),
        ({"mod/b.py": "", "lib/mod.py": ""}, "mod.b", ()),
    ],
    ids=["a regular package lacking the module", "a module at another root"],
)
def test_a_namespace_portion_s_file_is_no_answer_where_a_regular_name_is_on_every_run_s_path(files, named, packages):
    """CPython 3.14, lib on the path first or last: lib/ns/__init__.py runs and `import ns.a` raises
    ModuleNotFoundError; lib/mod.py runs and `import mod.b` raises ("'mod' is not a package"); the top's portion is
    never imported. Both read the portion's file, a wrong binding; now none, as an import behind a plain module is,
    with the packages Python runs on the way. A script whose path holds the top alone still takes the portion's."""
    g = build({**files, "run.py": f"import {named}\n"}, commit="c", installed=["lib"])
    assert [(one.status, one.target, one.packages) for one in g.imports] == [("external", "", packages)]
    tested = build(
        {**files, "tests/test_n.py": f"import {named}\n", "run.py": f"import {named}\n"},
        commit="c",
        config={"pytest.ini": "[pytest]\npythonpath = . lib\n"},
    )
    assert _answers(tested, "tests/test_n.py") == [("external", "", ())]
    assert _answers(tested, "run.py") == [("local", next(path for path in files if not path.startswith("lib/")), ())]


def test_two_folders_above_the_file_stay_alternatives_whichever_holds_a_regular_package() -> None:
    """Two folders above a script are each a run's start, never on one path: CPython 3.14, `-m c.run` from a/b imports
    a/b/ns/x.py, `-m b.c.run` from a imports a/ns/x.py. 0.4.1's rule read a/ns/x.py alone, as if both were on the
    path; it is ambiguous. Where a/ns holds no x.py, `-m c.run` from a/b still imports a/b/ns/x.py: at least that."""
    g = graph({"a/ns/__init__.py": "", "a/ns/x.py": "", "a/b/ns/x.py": "", "a/b/c/run.py": "import ns.x\n"})
    assert _answers(g, "a/b/c/run.py") == [("ambiguous", "", ("a/b/ns/x.py", "a/ns/x.py"))]
    g = graph({"a/ns/__init__.py": "", "a/b/ns/x.py": "", "a/b/c/run.py": "import ns.x\n"})
    assert _answers(g, "a/b/c/run.py") == [("local", "a/b/ns/x.py", ())]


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
def test_pytests_pythonpath_reaches_a_test_never_a_script_no_test_imports(config: dict[str, str]) -> None:
    """pytest puts `pythonpath` on the path for its own run, a test's: arjancodes-examples' 2024/dataroast/after/tests
    read `events` as 2026/webhook/v3/events.py, where CPython, src on the path, imports after/src/events.py. A script
    of the project runs with no such entry: CPython raises ModuleNotFoundError."""
    files = {"src/events.py": "", "tests/test_events.py": "import events\n", "tools/run.py": "import events\n"}
    g = build(files, commit="c", config=config)
    assert _answers(g, "tests/test_events.py") == [("local", "src/events.py", ())]
    assert _answers(g, "tools/run.py") == [("external", "", ())]


SESSION = {"pytest.ini": "[pytest]\npythonpath = src apps\n"}
AGENT = {
    "src/_shared/__init__.py": "",
    "apps/app/__init__.py": "",
    "apps/app/agent.py": "import _shared\n",
    "tools/run.py": "import _shared\n",
}


def test_pytests_pythonpath_reaches_the_library_code_a_test_imports_but_no_script() -> None:
    """adk-review measured it (amb #1190): adk's pyproject.toml says `pythonpath = ["src", "apps"]`, and its
    apps/app_03_pr_reviewer/pr_review_orchestrator/agent.py:51 `import _shared` read as outside, though pytest puts
    src on the path for the whole session (64 such imports in adk). pytest 9.2:
    tests/test_a.py imports apps/app/agent.py, whose `import _shared` binds src/_shared/__init__.py; `python
    tools/run.py`, `python apps/app/agent.py` and `-m app.agent` from apps raise ModuleNotFoundError, so a script no
    test imports keeps the run it has."""
    g = build({**AGENT, "tests/test_a.py": "from app import agent\n"}, commit="c", config=SESSION)
    assert _answers(g, "apps/app/agent.py") == [("local", "src/_shared/__init__.py", ())]
    assert _answers(g, "tools/run.py") == [("external", "", ())]
    alone = build(AGENT, commit="c", config=SESSION)
    assert _answers(alone, "apps/app/agent.py") == [("external", "", ())]


def test_a_test_functions_import_takes_library_code_into_the_session() -> None:
    """pytest 9.2: a test function's `from app import agent` runs as the test runs, in the session, and agent.py's
    `import _shared` binds src/_shared/__init__.py, as from the module's top."""
    test = "def test_l():\n    from app import agent\n"
    g = build({**AGENT, "tests/test_l.py": test}, commit="c", config=SESSION)
    assert _answers(g, "apps/app/agent.py") == [("local", "src/_shared/__init__.py", ())]


def test_an_import_only_the_type_checker_reads_takes_no_file_into_a_session() -> None:
    """pytest 9.2 never imports apps/app/agent.py for a test that imports it under `if TYPE_CHECKING:`, and agent.py
    run alone raises ModuleNotFoundError."""
    test = "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from app import agent\n"
    g = build({**AGENT, "tests/test_t.py": test}, commit="c", config=SESSION)
    assert _answers(g, "apps/app/agent.py") == [("external", "", ())]


def test_the_files_a_session_imports_are_followed_through_imports_its_path_alone_resolves() -> None:
    """pytest 9.2, `pythonpath = src lib`: tests/test_a.py imports src/first.py, its `import second` binds
    lib/second.py, and that one's `import third` src/third.py; each run alone raises ModuleNotFoundError, so the
    second step is found only once the first is read with pytest's path, and the third once the second is."""
    files = {
        "src/first.py": "import second\n",
        "lib/second.py": "import third\n",
        "src/third.py": "",
        "tests/test_a.py": "import first\n",
    }
    g = build(files, commit="c", config={"pytest.ini": "[pytest]\npythonpath = src lib\n"})
    assert _answers(g, "src/first.py") == [("local", "lib/second.py", ())]
    assert _answers(g, "lib/second.py") == [("local", "src/third.py", ())]


def test_a_package_a_session_runs_on_the_way_reads_pytests_path() -> None:
    """pytest 9.2, `pythonpath = src lib`: tests/test_p.py's `import pkg.mod` runs src/pkg/__init__.py first, whose
    `import helper` binds lib/helper.py; `-m pkg.mod` from src raises ModuleNotFoundError."""
    files = {
        "src/pkg/__init__.py": "import helper\n",
        "src/pkg/mod.py": "",
        "lib/helper.py": "",
        "tests/test_p.py": "import pkg.mod\n",
    }
    g = build(files, commit="c", config={"pytest.ini": "[pytest]\npythonpath = src lib\n"})
    assert _answers(g, "src/pkg/__init__.py") == [("local", "lib/helper.py", ())]


def test_where_a_session_and_a_plain_run_answer_apart_the_import_is_ambiguous() -> None:
    """A file's runs are a union: pytest 9.2, `pythonpath = lib apps`, binds lib/util.py for apps/app/agent.py's
    `import util`, and `-m app.agent` from apps binds apps/util.py. Which runs is not known; neither is picked."""
    files = {
        "apps/app/__init__.py": "",
        "apps/app/agent.py": "import util\n",
        "apps/util.py": "",
        "lib/util.py": "",
        "tests/test_a.py": "from app import agent\n",
    }
    g = build(files, commit="c", config={"pytest.ini": "[pytest]\npythonpath = lib apps\n"})
    assert _answers(g, "apps/app/agent.py") == [("ambiguous", "", ("apps/util.py", "lib/util.py"))]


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


WORKSPACE = {
    "pyproject.toml": (
        '[project]\nname = "uv_workspace"\ndependencies = ["core"]\n\n'
        "[tool.uv.sources]\ncore = { workspace = true }\n\n"
        '[tool.uv.workspace]\nmembers = ["packages/*"]\nexclude = ["packages/old"]\n'
    ),
    "packages/core/pyproject.toml": '[project]\nname = "core"\n',
    "packages/api/pyproject.toml": '[project]\nname = "api_example"\n',
    "packages/lib2/pyproject.toml": '[project]\nname = "lib2"\n' + PACKAGED,
    "packages/virt/pyproject.toml": '[project]\nname = "virt"\n',
    "packages/old/pyproject.toml": '[project]\nname = "old"\n' + PACKAGED,
    "other/pyproject.toml": '[project]\nname = "other"\n',
}
SHARED = "from core.news import X\nimport lib2.m\nimport virt.m\nimport old.m\n"
MEMBERS = {
    "packages/core/src/core/news.py": "X = 1\n",
    "packages/lib2/src/lib2/__init__.py": "",
    "packages/lib2/src/lib2/m.py": "",
    "packages/virt/src/virt/m.py": "",
    "packages/old/src/old/m.py": "",
    "packages/api/main.py": SHARED,
    "run.py": SHARED,
    "other/app.py": SHARED,
}


def test_the_members_of_a_uv_workspace_read_each_installed_members_roots() -> None:
    """adk-review measured it (amb #1190): arjancodes-examples' 2025/workspaces/packages/api/main.py:3 `from core.news
    import fetch_headlines` read as outside, as each member read its own roots alone, though uv installs the members
    together (uv.lock:113 `editable = "packages/core"`). uv 0.13.13 on this tree: it builds core, which declares no
    build system, as the root depends on it (a dependency on a member must name it `{ workspace = true }`, or uv
    refuses), and lib2, which declares one, with `--all-packages`; virt, neither depended on nor packaged, is virtual
    and never installed, and old is excluded. CPython 3.14, each installed root first on the path as uv's `.pth`
    puts it: `python packages/api/main.py` and `python run.py` import core.news and lib2.m, and raise
    ModuleNotFoundError for virt.m and old.m. A project no member's glob matches has an environment of its own."""
    g = build(MEMBERS, commit="c", config=WORKSPACE)
    shared = [
        ("local", "packages/core/src/core/news.py", ()),
        ("local", "packages/lib2/src/lib2/m.py", ()),
        ("external", "", ()),
        ("external", "", ()),
    ]
    assert _answers(g, "packages/api/main.py") == shared
    assert _answers(g, "run.py") == shared
    assert _answers(g, "other/app.py") == [("external", "", ())] * 4
    projects = declared(WORKSPACE, MEMBERS).projects
    installed = (("packages", "core", "src"), ("packages", "lib2", "src"))
    assert projects[("packages", "virt")] == projects[()] == installed
    assert projects[("packages", "old")] == (("packages", "old", "src"),)
    assert projects[("other",)] == ()


@pytest.mark.parametrize(
    "dependency",
    [
        '[project]\nname = "api_example"\noptional-dependencies = { db = ["virt>=0.1"] }\n',
        '[project]\nname = "api_example"\n\n[dependency-groups]\ndev = ["Virt"]\n',
        '[project]\nname = "api_example"\n\n[tool.uv]\ndev-dependencies = ["virt ; python_version > \'3\'"]\n',
    ],
    ids=["an extra", "a dependency group", "uv's dev-dependencies"],
)
def test_a_member_a_workspace_project_depends_on_by_any_list_is_installed(dependency: str) -> None:
    """uv 0.13.13 locks a member any workspace project requires `editable`, by its normalized name, whichever list
    asks for it: an extra, a dependency group or uv's own dev-dependencies, each synced by some `uv sync`."""
    sources = "\n[tool.uv.sources]\nvirt = { workspace = true }\n"
    config = WORKSPACE | {"packages/api/pyproject.toml": dependency + sources}
    g = build(MEMBERS, commit="c", config=config)
    assert _answers(g, "packages/api/main.py")[2] == ("local", "packages/virt/src/virt/m.py", ())


def test_a_setup_py_inside_a_package_is_a_module_of_it_and_no_project() -> None:
    """netlens's src/netlens/geoip/setup.py is a module of its package, and was read as a project whose install root,
    its own folder, was on the path of each file there: CPython 3.14, src on the path as the project's install puts
    it, `import helper` in src/pkg/geo/m.py raises ModuleNotFoundError, and `import pkg.geo.setup` imports the module.
    A setup.py in a folder of no `__init__.py` still declares its project (`test_each_build_backend_...`)."""
    files = {
        "src/pkg/__init__.py": "",
        "src/pkg/geo/__init__.py": "",
        "src/pkg/geo/setup.py": "def download():\n    pass\n",
        "src/pkg/geo/m.py": "import helper\n",
        "src/pkg/geo/helper.py": "",
        "tests/test_m.py": "import pkg.geo.m\n",
    }
    config = {"pyproject.toml": PACKAGED, "src/pkg/geo/setup.py": files["src/pkg/geo/setup.py"]}
    g = build(files, commit="c", config=config)
    assert _answers(g, "src/pkg/geo/m.py") == [("external", "", ())]
    assert _answers(g, "tests/test_m.py") == [("local", "src/pkg/geo/m.py", ())]
    assert dict(declared(config, files).projects) == {(): (("src",),)}


def test_a_setup_py_beside_an_init_py_that_calls_setup_still_declares_its_project() -> None:
    """ruview's archive/v1 holds an `__init__.py` and a setup.py calling setuptools' `setup(package_dir={"": "."},
    packages=find_packages(include=["src", "src.*"]))`: installed so, archive/v1 is on the path, and CPython 3.14
    imports `src.database.models` from archive/v1/src/database/models.py. Read as no project, its 139 imports of `src`
    read as outside (the corpus diff of 0.4.1); a setup.py is a module of its package only where it calls no `setup`."""
    setup = "from setuptools import setup, find_packages\nsetup(package_dir={'': '.'}, packages=find_packages())\n"
    files = {
        "archive/v1/__init__.py": "",
        "archive/v1/setup.py": setup,
        "archive/v1/src/__init__.py": "",
        "archive/v1/src/models.py": "",
        "archive/v1/src/app.py": "import src.models\n",
    }
    g = build(files, commit="c", config={"archive/v1/setup.py": setup})
    assert _answers(g, "archive/v1/src/app.py") == [("local", "archive/v1/src/models.py", ())]


TOOLS = ["src/app/__init__.py", "src/app/tools/__init__.py", "src/app/tools/setup.py", "src/app/tools/m.py"]


@pytest.mark.parametrize(
    ("text", "project"),
    [
        ("import django\n\n\ndef main():\n    django.setup()\n", False),
        ("class A:\n    def run(self):\n        self.setup()\n", False),
        ("def setup():\n    pass\n\n\nsetup()\n", False),
        ("from app.config import setup\n\nsetup()\n", False),
        ("import setuptools\n\nsetuptools.find_packages()\n", False),
        ("from setuptools import setup\n\nsetup()\n", True),
        ("from setuptools import setup as make\n\nmake()\n", True),
        ("import setuptools\n\nsetuptools.setup()\n", True),
        ("import setuptools as st\n\nst.setup()\n", True),
        ("from distutils.core import setup\n\nsetup()\n", True),
        ("import distutils.core\n\ndistutils.core.setup()\n", True),
        ("from distutils import core\n\ncore.setup()\n", True),
    ],
)
def test_a_setup_py_beside_an_init_py_is_a_project_only_where_it_calls_setuptools_or_distutils_setup(
    text: str, project: bool
) -> None:
    """Review round 1 of 0.4.1: any call whose last name was `setup` made a project of a package's setup.py:
    `django.setup()` made src/app/tools a project root, on the path of each file there, where CPython 3.14, src on the
    path as the project's install puts it, imports no module of src/app/tools by a single name. Only setuptools' or
    distutils' `setup`, by a name an import binds to it, makes one."""
    config = {"pyproject.toml": PACKAGED, "src/app/tools/setup.py": text}
    folders = {(): (("src",),)} | ({("src", "app", "tools"): (("src", "app", "tools"),)} if project else {})
    assert dict(declared(config, TOOLS).projects) == folders
    files = dict.fromkeys(TOOLS, "") | {"src/app/tools/setup.py": text, "src/app/tools/m.py": "import helper\n"}
    g = build({**files, "src/app/tools/helper.py": ""}, commit="c", config=config)
    assert _answers(g, "src/app/tools/m.py") == [
        ("local", "src/app/tools/helper.py", ()) if project else ("external", "", ())
    ]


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
