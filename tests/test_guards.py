"""Rules a wrong edit broke with every other test still passing: each found by making the edit (a guard dropped, `and`
for `or`, a comparison off by one) and looking for an input the two versions answer otherwise, on 2026-12-25. One small
input a rule, its answer CPython's, pytest's or the guide's."""

from __future__ import annotations

import pytest
from conftest import graph

from codegraph import Changed, Graph, Use, build, diff, impact, looks_like_test

REPO = "class Repo:\n    def save(self): pass\n"


def used(g: Graph, path: str, name: str) -> list[Use]:
    return [one for one in g.uses if one.path == path and one.name == name]


def target(g: Graph, path: str, module: str) -> tuple[str, str]:
    return next((one.status, one.target) for one in g.imports if one.path == path and one.module == module)


@pytest.mark.parametrize(
    "text",
    [
        "import copy\nclass A:\n    def go(self):\n        cfg = copy.copy(self.cfg)\n        cfg.run()\n",
        "class A: pass\n\nclass B: pass\ndef f(a):\n    x = A()\n    x = B()\n    return x\n    for i in a: x.run()\n",
        "from . import b\n__all__ = b.__all__ + ['y']\ny = 1\n",
        "# Databricks notebook source\ny = 1\n!ls \\",
    ],
    ids=["an attribute copied", "a loop after a return", "a computed __all__", "a shell line that ends the file"],
)
def test_a_shape_that_is_not_followed_leaves_its_file_read(text: str) -> None:
    held = graph({"a.py": text, "b.py": ""})
    assert not held.unparsed()
    assert "a.py" in {one.path for one in held.symbols}


def test_a_relative_import_above_the_top_folder_reaches_nothing() -> None:
    """CPython: ImportError, attempted relative import beyond top-level package."""
    held = graph({"a/__init__.py": "", "a/m.py": "from ... import b\n", "b.py": ""})
    assert target(held, "a/m.py", "...") == ("unresolved", "")


def test_a_patch_told_to_let_a_closed_object_s_missing_member_be_is_no_use() -> None:
    text = (
        "from contextlib import closing\nfrom unittest.mock import patch\nfrom lib import Repo\n\n"
        "def test_it():\n    with closing(Repo()) as y:\n        patch.object(y, 'missing', create=True)\n"
    )
    held = graph({"lib.py": REPO, "test_lib.py": text})
    assert not [one for one in held.uses if one.name.endswith("missing")]


def test_a_function_in_a_method_has_no_receiver() -> None:
    """Its first parameter is the caller's to give: read as `self`, each `item.save()` was a call of the class's."""
    text = f"{REPO}    def every(self, items):\n        def one(item): item.save()\n        return map(one, items)\n"
    held = graph({"lib.py": text})
    assert held.callers("lib.py::Repo.save") == ()
    assert [one.status for one in used(held, "lib.py", "item.save")] == ["unresolved"]


def test_a_graph_holding_a_positional_only_marker_reads_back() -> None:
    held = graph({"a.py": "def f(a, /): pass\ndef g(a, /, b, *, c): pass\n"})
    assert Graph.from_json(held.to_json()) == held


def test_a_call_of_cls_that_fits_a_subclass_alone_is_no_misfit() -> None:
    """`B.make()` runs `B(1, 2)`, which its own `__init__` takes."""
    lib = "class A:\n    def __init__(self, a{}): pass\n    @classmethod\n    def make(cls): return cls(1, 2)\n"
    more = "class B(A):\n    def __init__(self, a, b): pass\n"
    base, head = (graph({"lib.py": lib.format(one) + more}) for one in (", b", ""))
    assert diff(base, head).misfits == ()
    alone = (graph({"lib.py": lib.format(one)}) for one in (", b", ""))
    assert [one.why for one in diff(*alone).misfits] == ["too many"]


def test_a_call_through_super_that_no_longer_fits_is_a_misfit() -> None:
    lib = "class A:\n    def go(self{}): pass\nclass B(A):\n    def go(self): super().go(1)\n"
    base, head = (graph({"lib.py": lib.format(one)}) for one in (", a", ""))
    assert [(one.use.name, one.symbol, one.why) for one in diff(base, head).misfits] == [
        ("super().go", "lib.py::A.go", "too many")
    ]


@pytest.mark.parametrize(
    ("config", "answer"),
    [
        ({"tox.ini": "[tox]\n", "setup.cfg": "[tool:pytest]\npythonpath = lib\n"}, "local"),
        ({"pytest.ini": "[pytest\npythonpath = lib\n"}, "external"),
        ({"pytest.ini": "[pytest]\npythonpath = ./other/../lib\n"}, "local"),
        ({"pytest.ini": "[pytest]\npythonpath = /lib\n"}, "external"),
        ({"pytest.ini": "[pytest]\npythonpath = 'lib\n"}, "external"),
    ],
    ids=["no section in the first file", "a file that does not parse", "a folder up and down", "absolute", "one quote"],
)
def test_pytest_s_path_is_read_from_the_file_pytest_takes(config: dict[str, str], answer: str) -> None:
    files = {"lib/mod.py": "", "tests/test_mod.py": "import mod\n"}
    held = build(files, commit="c", tests=looks_like_test, config=config)
    assert target(held, "tests/test_mod.py", "mod")[0] == answer


def test_a_uv_workspace_takes_no_member_of_another_folder() -> None:
    """`two/packages/b` matches `packages/*` of `two`, never of `one`."""
    project = "[project]\nname = '{0}'\nversion = '1'\n[build-system]\nrequires = ['hatchling']\n"
    config = {
        "one/pyproject.toml": "[tool.uv.workspace]\nmembers = ['packages/*']\n",
        "one/packages/a/pyproject.toml": project.format("a"),
        "two/packages/b/pyproject.toml": project.format("b"),
    }
    files = {"one/packages/a/src/a/__init__.py": "import b\n", "two/packages/b/src/b/__init__.py": ""}
    held = build(files, commit="c", config=config)
    assert target(held, "one/packages/a/src/a/__init__.py", "b") == ("external", "")


def test_a_regular_package_wins_over_a_folder_of_its_name_unless_another_copy_extends_its_path() -> None:
    """`pkgutil.extend_path` takes each folder of the name on the path, so `ns.a` may be either file."""
    files = {"s.py": "import ns.a\n", "one/ns/__init__.py": "", "one/ns/a.py": "", "two/ns/a.py": ""}
    extends = "from pkgutil import extend_path\n__path__ = extend_path(__path__, __name__)\n"
    installed = ("one", "two")
    assert target(build(files, commit="c", installed=installed), "s.py", "ns.a") == ("local", "one/ns/a.py")
    held = build({**files, "three/ns/__init__.py": extends}, commit="c", installed=installed)
    assert target(held, "s.py", "ns.a") == ("ambiguous", "")


def test_a_class_named_as_its_base_takes_no_import_s_base_where_a_class_before_it_may_be_it() -> None:
    text = "try:\n    class A: pass\nexcept ImportError:\n    from lib import A\n    class A(A): pass\n"
    held = graph({"lib.py": "class A: pass\n", "a.py": text})
    assert [(one.symbol, one.target) for one in held.inherits] == [("a.py::A", "")]


def test_a_base_imported_after_a_star_is_the_import_s() -> None:
    text = "from x import *\nfrom y import Base\nclass C(Base): pass\n"
    held = graph({"x.py": "class Base: pass\n", "y.py": "class Base: pass\n", "a.py": text})
    assert [(one.symbol, one.target) for one in held.inherits] == [("a.py::C", "y.py::Base")]


def test_a_regular_package_beside_a_script_hides_a_folder_of_its_name_above() -> None:
    """`python x/s.py`: ModuleNotFoundError, No module named 'ns.sub.a'."""
    held = graph({"x/s.py": "import ns.sub.a\n", "x/ns/sub/__init__.py": "", "ns/sub/a.py": ""})
    assert target(held, "x/s.py", "ns.sub.a") == ("external", "")


def test_a_dataclass_decorator_defined_here_is_not_the_library_s() -> None:
    text = "from dataclasses import dataclass\ndef dataclass(cls): return cls\n@dataclass\nclass P:\n    x: int\n"
    held = graph({"a.py": text})
    assert [(one.signed, one.marks) for one in held.symbols if one.qualname == "P"] == [(False, ())]


def test_a_pydantic_configuration_taken_from_another_is_not_read() -> None:
    """`ConfigDict(BASE, title="x")` may hold any key of `BASE`, `extra="forbid"` among them."""
    text = "from pydantic import BaseModel, ConfigDict\nfrom outside import BASE\n\nclass P(BaseModel):\n"
    read = graph({"a.py": f"{text}    model_config = ConfigDict(title='x')\n    x: int\n"})
    held = graph({"a.py": f"{text}    model_config = ConfigDict(BASE, title='x')\n    x: int\n"})
    assert [[one.signed for one in g.symbols if one.qualname == "P"] for g in (read, held)] == [[True], [False]]


def test_a_name_a_module_s_getattr_may_answer_is_a_lead_never_broken() -> None:
    use = "import lib\n\ndef go(): return lib.Old().run()\n"
    base = graph({"lib.py": "class Old:\n    def run(self): pass\n", "use.py": use})
    head = graph({"lib.py": "def __getattr__(name): return print\n", "use.py": use})
    found = diff(base, head)
    assert found.broken_uses == ()
    assert [one.name for one in found.possibly_broken] == ["lib.Old", "lib.Old().run"]


def test_a_class_that_lacks_a_protocol_s_method_is_no_lead_and_an_attribute_set_on_one_line_no_member() -> None:
    shapes = (
        "from typing import Protocol\nclass Sized(Protocol):\n    def size(self): self.cache = 1\n"
        "    {0}\nclass Box:\n    def size(self): pass\ndef total(one: Sized): return one.size()\n"
    )
    leads = [
        graph({"a.py": shapes.format(one)}).protocol_callers("a.py::Box.size") for one in ("", "def go(self): ...")
    ]
    assert [[one.user for one in found] for found in leads] == [["total"], []]


@pytest.mark.parametrize(("mark", "creators"), [("", ["make"]), ("@mark\n", [])], ids=["a dataclass", "one marked too"])
def test_a_class_below_a_changed_one_is_created_with_its_field_only_where_its_call_is_read(
    mark: str, creators: list[str]
) -> None:
    """`mark`, from outside, may give `Q` another `__init__`."""
    lib = "from dataclasses import dataclass\nfrom outside import mark\n@dataclass\nclass P:\n    x: int{0}\n"
    lib += f"{mark}@dataclass\nclass Q(P):\n    y: int = 0\ndef make(): return Q(1)\n"
    base, head = (graph({"a.py": lib.format(one)}) for one in ("", " = 0"))
    found = impact(base, head, {"a.py": Changed(((5, 5),), ((5, 5),))})
    assert [one.definition.partition("::")[2] for one in found.creators] == creators


def test_a_test_s_override_no_dispatching_call_may_run_is_not_listed() -> None:
    lib = "class A:\n    def go(self): return 1\ndef run(): return A().go()\n"
    test = "from lib import A\nclass Fake(A):\n    def go(self): return 2\ndef test_it(fake: Fake): fake.go()\n"
    held = graph({"lib.py": lib, "test_lib.py": test})
    assert impact(held, held, {"lib.py": Changed(((2, 2),), ((2, 2),))}, tests=True).overrides == ()


def test_a_module_variable_passed_on_reads_the_variable_alone() -> None:
    text = "from importlib import import_module\nmod = import_module('lib')\ndef go(f): return f(mod)\n"
    held = graph({"lib.py": "", "a.py": text})
    assert [(one.target, one.symbol) for one in used(held, "a.py", "mod")] == [("", "a.py::mod")]


@pytest.mark.parametrize("bound", ["fn = cast(Repo, x)", "fn: dict = x"])
def test_a_call_of_an_object_itself_is_kept_unresolved(bound: str) -> None:
    text = f"from typing import cast\nfrom lib import Repo\ndef go(x):\n    {bound}\n    return fn()\n"
    assert [one.status for one in used(graph({"lib.py": REPO, "a.py": text}), "a.py", "fn")] == ["unresolved"]


def test_one_class_made_on_two_branches_is_still_an_object() -> None:
    """`on` says how a call binds; empty, a call with one argument too many was no misfit."""
    text = "from lib import Repo\ndef go(a):\n    if a: x = Repo()\n    else: x = Repo()\n    x.save()\n"
    assert [one.on for one in used(graph({"lib.py": REPO, "a.py": text}), "a.py", "x.save")] == ["object"]


def test_a_call_on_no_name_is_written_as_an_expression() -> None:
    held = graph({"a.py": "def go(a, b): return (a or b).run()\n"})
    assert [one.name for one in held.uses if one.kind == "call"] == ["<expression>.run"]
