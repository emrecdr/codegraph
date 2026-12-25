"""codegraph_rag's rules a wrong edit broke with every other test still passing, as `tests/test_guards.py` holds
codegraph's: one small workspace a rule."""

from __future__ import annotations

from pathlib import Path

import pytest
from rag_helpers import SHARED, commit, repo, service, write

from codegraph_rag import Workspace, callees, callers, context, impact, impact_of_diff
from codegraph_rag.query import CANDIDATES

PROJECT = '[project]\nname = "{0}"\ndependencies = [{1}]\n[build-system]\nrequires = ["hatchling"]\n'
LIBA = '[tool.uv.sources]\nliba = { path = "../liba", editable = true }\n'


def test_lines_added_at_the_top_of_a_file_are_in_its_change(tmp_path: Path) -> None:
    root = repo(tmp_path, "one", {"a.py": "def last():\n    return 1\n"})
    write(root, {"a.py": "def first():\n    return 0\n\n\ndef last():\n    return 1\n"})
    (found,) = impact_of_diff(Workspace.open(tmp_path), "one").files
    assert found.definitions == ("one/a.py::first",)


def test_a_file_whose_old_text_does_not_parse_is_followed_whole(tmp_path: Path) -> None:
    root = repo(tmp_path, "one", {"a.py": "def go(:\n    return 1\n", "b.py": "import a\n"})
    write(root, {"a.py": "def go():\n    return 1\n"})
    (found,) = impact_of_diff(Workspace.open(tmp_path), "one").files
    assert (found.file, bool(found.whole)) == ("one/a.py", True)


def test_a_repository_git_cannot_list_is_said(tmp_path: Path) -> None:
    repo(tmp_path, "one", {"a.py": "x = 1\n"})
    broken = repo(tmp_path, "two", {"b.py": "y = 1\n"})
    (broken / ".git" / "index").write_bytes(b"no index")
    workspace = Workspace.open(tmp_path)
    assert list(workspace.repos) == ["one"] or not workspace.texts["two"]
    assert [one.detail for one in workspace.findings if one.where == "two"] == ["git could not list its files"]


@pytest.mark.parametrize("names", [("order_total", "lines"), ("lines", "order_total")], ids=["first", "last"])
def test_context_shows_both_of_two_functions_with_no_line_between(tmp_path: Path, names: tuple[str, str]) -> None:
    """The one that answers best first, then the other, whichever stands above."""
    repo(tmp_path, "one", {"a.py": "".join(f"def {one}(): return 1\n" for one in names)})
    shown, _left = context(Workspace.open(tmp_path), "order total lines")
    assert [one.definition for one in shown] == ["one/a.py::order_total", "one/a.py::lines"]


def test_a_change_reaches_through_a_git_pin_that_passes_it_on_at_no_known_time(tmp_path: Path) -> None:
    """app takes libb by git, and libb gives it liba's `Order`: which liba app installs, no pin of app's says."""
    repo(tmp_path, "liba", {"pyproject.toml": PROJECT.format("liba", ""), "liba/__init__.py": "class Order: pass\n"})
    files = {
        "pyproject.toml": PROJECT.format("libb", '"liba"') + LIBA,
        "libb/__init__.py": "from liba import Order\n",
    }
    root = repo(tmp_path, "libb", files)
    pinned = commit(root, {"README.md": "libb\n"})
    app = {"pyproject.toml": PROJECT.format("app", f'"libb @ git+https://example.invalid/libb@{pinned}"')}
    repo(tmp_path, "app", {**app, "app/__init__.py": "", "app/run.py": "from libb import Order\n\nmade = Order()\n"})
    found = impact(Workspace.open(tmp_path), {"liba": ["liba/__init__.py"]})
    assert {one.repo: one.reach for one in found.repos}["app"] == "unknown"


def test_a_git_dependency_with_no_commit_named_says_no_pin_bump(tmp_path: Path) -> None:
    repo(tmp_path, "shared", SHARED)
    repo(tmp_path, "service", service("shared-lib @ git+https://example.invalid/shared"))
    found = impact(Workspace.open(tmp_path), {"shared": ["src/shared/models.py"]})
    assert {one.repo: one.reach for one in found.repos}["service"] == "unknown"


def test_a_call_in_a_test_is_counted_only_where_tests_are_asked_for(tmp_path: Path) -> None:
    files = {
        "a.py": "class A:\n    def go(self): pass\n    def run(self, x): return self.go()\n",
        "tests/test_other.py": "def test_it(x): x.go()\n",
    }
    repo(tmp_path, "one", files)
    workspace = Workspace.open(tmp_path)
    said = [
        [one.detail for one in callers(workspace, "one/a.py::A.go", tests=tests).unknown if "more call" in one.detail]
        for tests in (False, True)
    ]
    assert [len(one) for one in said] == [0, 1]


def test_callees_count_the_unresolved_calls_of_the_code_they_walk_alone(tmp_path: Path) -> None:
    text = "def one(x): return two(x)\ndef two(x): return x.loose()\n"
    repo(tmp_path, "one", {"a.py": text})
    workspace = Workspace.open(tmp_path)
    counted = [
        [one.detail for one in callees(workspace, "one/a.py::one", transitive=deep).unknown] for deep in (False, True)
    ]
    assert [len(one) for one in counted] == [0, 1]


def test_a_fixture_of_another_repository_leaves_no_way_unknown(tmp_path: Path) -> None:
    """The consumer's own graph finds no fixture `order`, which may lead anywhere; the link finds it in shared. So no
    way leads `Fake`, which `test_fake.py` alone holds, to `summary`'s call."""
    fixture = "import pytest\n\nfrom .models import Order\n\n\n@pytest.fixture\ndef order():\n    return Order()\n"
    repo(tmp_path, "shared", {**SHARED, "src/shared/fixtures.py": fixture})
    files = service("shared-lib")
    files["pyproject.toml"] += '[tool.uv.sources]\nshared-lib = { path = "../shared", editable = true }\n'
    files["service/report.py"] = "from shared import Order\n\n\ndef summary(one: Order):\n    return one.total()\n"
    files["tests/conftest.py"] = "from shared.fixtures import order\n"
    fake = "from shared import Order\n\n\nclass Fake(Order):\n    def total(self):\n        return 1\n\n\n"
    files["tests/test_fake.py"] = f"{fake}def test_it(order):\n    Fake().total()\n"
    repo(tmp_path, "service", files)
    found = callers(Workspace.open(tmp_path), "service/tests/test_fake.py::Fake.total", tests=True)
    assert [one.definition for one in found.callers] == ["service/tests/test_fake.py::test_it"]


def test_a_refusal_counts_only_the_names_it_leaves_out(tmp_path: Path) -> None:
    names = [f"order_{one}" for one in "abcdefgh"[:CANDIDATES]]
    repo(tmp_path, "one", {"a.py": "".join(f"def {one}(): pass\n" for one in names)})
    with pytest.raises(ValueError, match="did you mean") as refused:
        callers(Workspace.open(tmp_path), "one/a.py::order_")
    assert "more)" not in str(refused.value)
