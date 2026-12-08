"""Each question a workspace answers, end to end over real git repositories: who depends on what, what a change
reaches and when, how one file reaches another, and the code a question names."""

from __future__ import annotations

from pathlib import Path

import pytest
from rag_helpers import SHARED, commit, editable, git, repo, service, write

from codegraph_rag import Step, Workspace, context, dependents, find, impact, link, path
from codegraph_rag.cache import folder_of


def opened(tmp_path: Path) -> Workspace:
    return Workspace.open(editable(tmp_path))


def test_a_change_reaches_a_consumer_at_once_through_an_editable_source(tmp_path: Path) -> None:
    found = impact(opened(tmp_path), {"shared": ["src/shared/models.py"]})
    by_repo = {one.repo: one for one in found.repos}
    assert (by_repo["shared"].reach, by_repo["service"].reach) == ("changed", "now")
    files = {one.file: one for one in by_repo["service"].files}
    assert set(files) == {"service/service/orders.py", "service/service/api.py"}
    assert files["service/service/api.py"].via == (  # through shared's re-export, as Python binds it
        Step("service/service/orders.py", 1, "shared/src/shared/models.py", "shared/src/shared/models.py::Order"),
        Step("service/service/api.py", 1, "service/service/orders.py", "service/service/orders.py::Big"),
    )
    # test_models.py imports service.orders, which the change reaches: a test by import, never by its name.
    tests = ("service/tests/test_models.py", "service/tests/test_orders.py", "service/tests/test_shared.py")
    assert by_repo["service"].tests == tests
    assert "shared/tests/test_models.py" in by_repo["shared"].tests


def test_a_git_pin_takes_a_change_only_once_it_holds_its_commit(tmp_path: Path) -> None:
    shared = repo(tmp_path, "shared", SHARED)
    pinned = git(shared, "rev-parse", "HEAD")
    repo(tmp_path, "service", service(f"shared-lib @ git+https://example.invalid/shared@{pinned}"))
    later = commit(shared, {"src/shared/models.py": "class Order:\n    pass\n"})
    workspace = Workspace.open(tmp_path)
    reach = {one.repo: one.reach for one in impact(workspace, {"shared": ["src/shared/models.py"]}).repos}
    assert reach["service"] == "on the next pin bump"
    held = impact(workspace, {"shared": ["src/shared/models.py"]}, commit=pinned).repos
    assert {one.repo: one.reach for one in held}["service"] == "now"
    late = impact(workspace, {"shared": ["src/shared/models.py"]}, commit=later).repos
    assert {one.repo: one.reach for one in late}["service"] == "on the next pin bump"
    found, undeclared = dependents(workspace, "shared")
    assert [(one.repo, one.kind, one.rev, one.behind, one.changed) for one in found] == [
        ("service", "git", pinned, 1, ("src/shared/models.py",))
    ]
    assert undeclared == ()


def test_a_first_step_counts_only_where_it_takes_a_changed_definition(tmp_path: Path) -> None:
    repo(
        tmp_path,
        "r",
        {"m.py": "def f(): pass\ndef g(): pass\n", "a.py": "from m import f\n", "b.py": "from m import g\n"},
    )
    found = impact(Workspace.open(tmp_path), {"r": ["m.py"]}, symbols=["r/m.py::f"])
    assert [one.file for one in found.repos[0].files] == ["r/a.py"]


def test_how_one_file_reaches_another_across_repositories(tmp_path: Path) -> None:
    workspace = opened(tmp_path)
    assert path(workspace, "service/service/api.py", "shared/src/shared/models.py::Order") == (
        Step("service/service/api.py", 1, "service/service/orders.py", "service/service/orders.py::Big"),
        Step("service/service/orders.py", 1, "shared/src/shared/models.py", "shared/src/shared/models.py::Order"),
    )
    assert path(workspace, "shared/src/shared/models.py", "service/service/api.py") is None


def test_a_question_finds_the_definition_and_hands_its_code(tmp_path: Path) -> None:
    workspace = opened(tmp_path)
    assert find(workspace, "customer order total", 1)[0].definitions[0] == "shared/src/shared/models.py::Order"
    entries, left = context(workspace, "customer order total", limit=1)
    assert entries[0].lines == "shared/src/shared/models.py:1-5"
    assert entries[0].code.startswith("class Order:\n") and left == 0
    small, cut = context(workspace, "order", limit=5, budget=10)
    assert len(small) == 1 and cut > 0


def test_each_repository_s_own_graph_is_built_as_it_is_never_under_its_name(tmp_path: Path) -> None:
    """Under a `<repo>/` prefix, codegraph's golden case "a standard library name lands only on a file at the top"
    answers otherwise (the review of the plan): `json.py` at the top would no longer shadow the standard library's."""
    repo(tmp_path, "r", {"json.py": "", "pkg/__init__.py": "", "pkg/a.py": "import json\n"})
    graph = Workspace.open(tmp_path).graphs["r"]
    assert {one.module: (one.status, one.target) for one in graph.imports} == {"json": ("local", "json.py")}


def test_the_cache_answers_alike_and_a_change_is_read_again(tmp_path: Path) -> None:
    first = opened(tmp_path)
    assert (folder_of(tmp_path) / "rag.service.graph.json").is_file()
    again = Workspace.open(tmp_path)
    assert (again.pins, again.links, again.findings) == (first.pins, first.links, first.findings)
    write(tmp_path / "service", {"service/api.py": "from service.orders import Big\nfrom shared.models import Order\n"})
    changed = Workspace.open(tmp_path)
    assert len(changed.links) == len(first.links) + 1
    assert changed.repos["service"].commit.startswith(first.repos["service"].commit + "+")


def test_an_answer_says_what_it_is_at_least_of(tmp_path: Path) -> None:
    repo(tmp_path, "shared", {**SHARED, "src/shared/broken.py": "def (:\n"})
    repo(tmp_path, "loose", {"run.py": "import shared.models\n"})
    workspace = Workspace.open(tmp_path)
    unknown = impact(workspace, {"shared": ["src/shared/models.py"]}).unknown
    assert [(one.kind, one.where) for one in unknown] == [("unparsed", "shared"), ("undeclared", "loose/run.py")]
    assert "1 file(s) not parsed, e.g. src/shared/broken.py" in unknown[0].detail
    assert dependents(workspace, "shared")[1] == (unknown[1],)


def test_a_definition_is_named_in_its_repository_and_a_repository_not_there_is_refused(tmp_path: Path) -> None:
    repo(
        tmp_path,
        "r",
        {"m.py": "def f(): pass\ndef g(): pass\n", "a.py": "from m import f\n", "b.py": "from m import g\n"},
    )
    workspace = Workspace.open(tmp_path)
    assert [one.file for one in impact(workspace, {"r": ["m.py"]}, symbols=["m.py::g"]).repos[0].files] == ["r/b.py"]
    with pytest.raises(ValueError, match="no repository 'nope'"):
        impact(workspace, {"nope": ["m.py"]})


def test_a_workspace_read_at_the_same_commits_is_the_one_held(tmp_path: Path) -> None:
    first = Workspace.open(editable(tmp_path))
    assert Workspace.open(tmp_path, previous=first) is first
    write(tmp_path / "shared", {"src/shared/models.py": "class Order:\n    pass\n"})
    assert Workspace.open(tmp_path, previous=first) is not first


def test_an_edit_elsewhere_leaves_a_consumer_s_links_as_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The review of 0.3.0: links keyed by every repository's commit made an edit anywhere rebuild every consumer's."""
    editable(tmp_path)
    repo(tmp_path, "other", {"other.py": ""})
    Workspace.open(tmp_path)
    built: list[str] = []
    real = link.consumer_links
    monkeypatch.setattr(link, "consumer_links", lambda consumer, *rest: built.append(consumer) or real(consumer, *rest))
    write(tmp_path / "other", {"other.py": "x = 1\n"})
    Workspace.open(tmp_path)
    assert built == []
    write(tmp_path / "shared", {"src/shared/models.py": "class Order:\n    pass\n"})
    Workspace.open(tmp_path)
    assert built == ["service"]
