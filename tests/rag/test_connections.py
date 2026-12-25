"""Every connection of a file, a definition, a folder or a repository, typed, both ways and across repositories (the
owner's goal for 0.4.0: for the 30 most used definitions of each repository, today's tools needed one `impact` call and
5-25 `import_path` calls, bases and subclasses had none, and what a file imports had no typed answer); the tests that
reach a snippet's file, in `context`; and the definition each import takes, in `impact`'s chain."""

from __future__ import annotations

from pathlib import Path

import pytest
from rag_helpers import SHARED, editable, repo, service, write

from codegraph_rag import Connections, Edge, Entry, Group, Workspace, connections, context, impact, query, render
from codegraph_rag.model import Finding, name_of


def opened(tmp_path: Path) -> Workspace:
    return Workspace.open(editable(tmp_path))


def by_group(found: Connections) -> dict[str, tuple[Edge, ...]]:
    return {group.name: group.edges for group in found.groups}


def ends(edges: tuple[Edge, ...]) -> list[tuple[str, str, int, str, str]]:
    """Each edge as (here, other, line, the name it takes, how)."""
    return [(one.here, one.other, one.line, name_of(one.takes), one.how) for one in edges]


ORDER = "shared/src/shared/models.py::Order"
MODELS = "shared/src/shared/models.py"
INIT = "shared/src/shared/__init__.py"
ORDERS = "service/service/orders.py"
#: The groups of calls and uses every subject has (test_calls.py holds them).
CALLS = ["calls", "called by", "uses", "used by"]


def test_a_definition_s_connections_come_typed_both_ways_and_across_repositories(tmp_path: Path) -> None:
    found = connections(opened(tmp_path), ORDER)
    assert (found.subject, found.kind) == (ORDER, "definition")
    groups = by_group(found)
    assert list(groups) == ["imports", "imported by", "tests", "bases", "subclasses", *CALLS]
    # Who takes it, through the package's re-export too, in its repository and across; never a test, listed apart.
    assert ends(groups["imported by"]) == [(MODELS, ORDERS, 1, "Order", ""), (MODELS, INIT, 2, "Order", "")]
    assert ends(groups["tests"]) == [
        (MODELS, "service/tests/test_shared.py", 1, "", "binds its module"),
        (MODELS, "shared/src/shared/tests/test_inside.py", 1, "Order", ""),
        (MODELS, "shared/tests/test_models.py", 1, "Order", ""),
    ]
    assert ends(groups["subclasses"]) == [(ORDER, f"{ORDERS}::Big", 4, "", "")]
    assert groups["imports"] == groups["bases"] == ()
    text = render.connections(found)
    assert text.startswith(f"Connections of {ORDER}, a definition:")
    assert "imported by: 2 (1 across repositories)" in text and "subclasses: 1 (1 across repositories)" in text
    assert f"  {ORDERS}:1, takes Order" in text and f"  {ORDERS}:4 Big" in text
    assert "  service/tests/test_shared.py:1, binds its module" in text


def test_a_file_s_connections_say_what_it_imports_and_what_each_import_takes(tmp_path: Path) -> None:
    found = connections(opened(tmp_path), ORDERS)
    groups = by_group(found)
    assert found.kind == "file"
    assert ends(groups["imports"]) == [(ORDERS, INIT, 1, "Order", ""), (ORDERS, MODELS, 1, "Order", "")]
    assert ends(groups["imported by"]) == [(ORDERS, "service/service/api.py", 1, "Big", "")]
    assert ends(groups["tests"]) == [
        (ORDERS, "service/tests/test_models.py", 1, "", ""),
        (ORDERS, "service/tests/test_orders.py", 1, "Big", ""),
    ]
    # The base is another repository's: the consumer's own graph leaves it as written, the link resolves it.
    assert ends(groups["bases"]) == [(f"{ORDERS}::Big", ORDER, 4, "", "")]
    text = render.connections(found)
    assert f"  line 1 -> {MODELS}, takes Order" in text and f"  line 4 Big -> {ORDER}" in text


def test_a_folder_adds_up_its_files_connections_and_leaves_out_those_inside_it(tmp_path: Path) -> None:
    workspace = opened(tmp_path)
    found = connections(workspace, "shared/src/shared/")
    assert found == connections(workspace, "shared/src/shared")
    groups = by_group(found)
    assert (found.subject, found.kind) == ("shared/src/shared", "folder")
    assert groups["imports"] == ()  # the package's own imports are inside it
    assert ends(groups["imported by"]) == [(INIT, ORDERS, 1, "Order", ""), (MODELS, ORDERS, 1, "Order", "")]
    inside = "shared/src/shared/tests/test_inside.py"
    assert all(inside not in (one.here, one.other) for edges in groups.values() for one in edges)
    assert ends(groups["tests"]) == [
        (INIT, "service/tests/test_shared.py", 1, "", "runs it on the way"),
        (MODELS, "service/tests/test_shared.py", 1, "", ""),
        (INIT, "shared/tests/test_models.py", 1, "", "runs it on the way"),
        (MODELS, "shared/tests/test_models.py", 1, "Order", ""),
    ]
    assert f"  {ORDERS}:1 -> {MODELS}, takes Order" in render.connections(found)


def test_a_repository_adds_its_pins_both_ways(tmp_path: Path) -> None:
    workspace = opened(tmp_path)
    shared, service = connections(workspace, "shared"), connections(workspace, "service")
    assert (shared.kind, service.kind) == ("repository", "repository")
    assert ends(by_group(shared)["depended on by"]) == [("shared", "service", 0, "", "by editable ../shared")]
    assert by_group(shared)["depends on"] == ()
    assert ends(by_group(service)["depends on"]) == [("service", "shared", 0, "", "by editable ../shared")]
    assert ends(by_group(service)["bases"]) == [(f"{ORDERS}::Big", ORDER, 4, "", "")]
    assert [one.other for one in by_group(service)["imports"]] == [INIT, MODELS, INIT, MODELS]
    assert "  shared, by editable ../shared" in render.connections(service)


def test_a_method_s_overrides_are_found_by_lookup_across_repositories(tmp_path: Path) -> None:
    editable(tmp_path)
    models = SHARED["src/shared/models.py"] + "\n    def __hidden(self):\n        return 0\n"
    write(tmp_path / "shared", {"src/shared/models.py": models})
    orders = (
        "from shared import Order\n\n\nclass Big(Order):\n    def total(self):\n        return 1\n\n"
        "    def __hidden(self):\n        return 1\n\n\nclass Bigger(Big):\n    pass\n\n\n"
        "class Biggest(Bigger):\n    def total(self):\n        return 2\n"
    )
    write(tmp_path / "service", {"service/orders.py": orders})
    workspace = Workspace.open(tmp_path)
    big = by_group(connections(workspace, f"{ORDERS}::Big.total"))
    assert list(big) == ["imports", "imported by", "tests", "overrides", "overridden in", *CALLS]
    assert ends(big["overrides"]) == [(f"{ORDERS}::Big.total", f"{ORDER}.total", 0, "", "")]
    assert ends(big["overridden in"]) == [(f"{ORDERS}::Big.total", f"{ORDERS}::Biggest.total", 17, "", "")]
    order = by_group(connections(workspace, f"{ORDER}.total"))
    assert [one.other for one in order["overridden in"]] == [f"{ORDERS}::Big.total", f"{ORDERS}::Biggest.total"]
    assert [one.other for one in order["imported by"]] == [ORDERS, INIT]  # each takes its class, never a method
    # A private name is the class's own: Python mangles it by the class that writes it.
    hidden = by_group(connections(workspace, f"{ORDERS}::Big.__hidden"))
    assert hidden["overrides"] == hidden["overridden in"] == ()


def test_an_answer_says_what_it_is_at_least_of(tmp_path: Path) -> None:
    repo(tmp_path, "shared", {**SHARED, "src/shared/broken.py": "def (:\n"})
    repo(tmp_path, "loose", {"run.py": "import shared.models\n"})
    # two folders above run.py hold m.py: `-m c.run` from a/b and `-m b.c.run` from a import different ones (0.4.0)
    repo(tmp_path, "r", {"a/m.py": "", "a/b/m.py": "", "a/b/c/run.py": "import m\n"})
    workspace = Workspace.open(tmp_path)
    unknown = connections(workspace, MODELS).unknown
    assert [(one.kind, one.where) for one in unknown] == [("unparsed", "shared"), ("undeclared", "loose/run.py")]
    broken = connections(workspace, "shared/src/shared/broken.py").unknown
    assert ("unparsed", "shared/src/shared/broken.py") in [(one.kind, one.where) for one in broken]
    found = connections(workspace, "r/a/m.py")
    assert [(one.other, one.ambiguous) for one in by_group(found)["imported by"]] == [("r/a/b/c/run.py", True)]
    assert found.unknown == (Finding("ambiguous", "r/a/b/c/run.py", 1, "may import r/a/m.py, one of several answers"),)
    text = render.connections(found)
    assert (
        "  r/a/b/c/run.py:1 (one of several answers)" in text and "At least: what this answer could not follow" in text
    )


def test_an_id_that_is_not_exact_is_refused_naming_its_candidates(tmp_path: Path) -> None:
    """Never a pick, as codegraph never guesses: a name, a loose path or a folder given without its repository is
    refused, naming what it may be."""
    editable(tmp_path)
    repo(tmp_path, "other", {"m.py": "class Order:\n    pass\n"})
    workspace = Workspace.open(tmp_path)
    with pytest.raises(ValueError, match=rf"did you mean: other/m\.py::Order, {ORDER}$"):
        connections(workspace, "Order")
    with pytest.raises(ValueError, match=rf"did you mean: {MODELS}$"):
        connections(workspace, "models.py")
    with pytest.raises(ValueError, match=r"did you mean: shared/src/shared$"):
        connections(workspace, "src/shared")
    with pytest.raises(ValueError, match=r"^no file 'nosuch' in the workspace: give "):
        connections(workspace, "nosuch")


def test_a_group_added_to_the_list_is_answered_and_rendered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The list of groups is where more kinds of connection slot in (a definition's calls, its callers)."""
    calls = ("calls", True, lambda _workspace, subject: [Edge(subject.id, f"{ORDERS}::Big", 5)])
    monkeypatch.setattr(query, "GROUPS", (*query.GROUPS, calls))
    found = connections(opened(tmp_path), ORDER)
    assert found.groups[-1] == Group("calls", True, (Edge(ORDER, f"{ORDERS}::Big", 5),))
    assert "calls: 1 (1 across repositories)" in render.connections(found)


def test_a_long_answer_keeps_every_group_s_count_and_what_it_is_at_least_of() -> None:
    """As `impact`'s: an answer is cut at its end, so the counts and the "at least" come first; and each list is cut
    on its own first (the audit of 0.4.0), so only one asked whole passes the limit."""
    many = tuple(Edge("r/core.py", f"r/package/module_{n:04}.py", 3, "r/core.py::T") for n in range(3_000))
    unparsed = Finding("unparsed", "r", 0, "1 file(s) not parsed, e.g. r/bad.py (syntax)")
    found = Connections(
        "r/core.py", "file", (Group("imported by", False, many), Group("tests", False, ())), (unparsed,)
    )
    assert "+2970 more: ask with offset 30" in render.connections(found)
    whole = render.connections(found, render.Page(limit=3_000))
    text = render.bounded(whole)
    assert len(whole) > render.LIMIT >= len(text)
    assert "imported by: 3000" in text and "tests: 0" in text and "r/bad.py" in text


def test_context_names_the_tests_that_reach_each_snippet_s_file_four_at_most(tmp_path: Path) -> None:
    """Measured on 176 commits of three repositories: the changed tests an answer names rose by 0.59 [0.53, 0.65]
    for commit subjects, the changed code files it holds fell by 0.002. Tests as impact counts them: `conftest.py`,
    which no runner collects, is none."""
    tests = {f"tests/test_w{n}.py": "from pkg.widget import frobnicate_widget\n" for n in range(6)}
    widget = 'def frobnicate_widget():\n    """Frobnicate a widget."""\n'
    files = {"pkg/__init__.py": "", "pkg/widget.py": widget, "tests/conftest.py": "import pkg.widget\n", **tests}
    repo(tmp_path, "lib", files)
    entries, _ = context(Workspace.open(tmp_path), "frobnicate widget", limit=1)
    assert entries[0].definition == "lib/pkg/widget.py::frobnicate_widget"
    assert entries[0].tests == tuple(f"lib/tests/test_w{n}.py" for n in range(6))
    shown = ", ".join(f"lib/tests/test_w{n}.py" for n in range(4))
    assert f"\ntests: {shown} (2 more)\n```python\n" in render.context(entries, 0)


def test_context_says_a_file_s_neighbours_and_tests_once_and_each_snippet_s_lines_by_number() -> None:
    """The read-only audit of 2026-12-23, P2: answers repeated themselves, 17-27% of their characters. `near:` and
    `tests:` were said again for each snippet of one file, and each heading wrote its file twice, in the id and in its
    lines (`::X (path:68-68)`). Each file's are said at its first snippet, and a heading's lines by number alone."""
    near, tests = ("r/b.py",), ("r/tests/test_a.py",)
    entries = [
        Entry("r/a.py::f", "r/a.py:1-2", "def f():\n    pass", near, tests),
        Entry("r/a.py::G", "r/a.py:5-5", "G = 1", near, tests),
        Entry("r/b.py::h", "r/b.py:3-4", "def h():\n    pass", ("r/a.py",)),
    ]
    assert render.context(entries, 0) == (
        "## r/a.py::f (lines 1-2)\nnear: r/b.py\ntests: r/tests/test_a.py\n```python\ndef f():\n    pass\n```\n\n"
        "## r/a.py::G (line 5)\n```python\nG = 1\n```\n\n"
        "## r/b.py::h (lines 3-4)\nnear: r/a.py\n```python\ndef h():\n    pass\n```"
    )


def test_context_s_tests_stay_in_the_snippet_s_repository(tmp_path: Path) -> None:
    entries, _ = context(opened(tmp_path), "customer order total", limit=1)
    assert entries[0].tests == ("shared/src/shared/tests/test_inside.py", "shared/tests/test_models.py")


def test_impact_s_chain_says_the_definition_each_import_takes(tmp_path: Path) -> None:
    """`Step.takes` was kept and never printed: which definition an importer takes was an `import_path` call each. A
    line gives the import that reaches its file, the chain whole where detailed (the audit of 0.4.0)."""
    found = impact(opened(tmp_path), {"shared": ["src/shared/models.py"]})
    text = render.impact(found, render.Page(detailed=True))
    chain = f"{MODELS} <- {ORDERS}:1 (takes Order) <- service/service/api.py:1 (takes Big)"
    assert f"service/service/api.py, 2 imports away: {chain}" in text
    # the read-only audit of 2026-12-23, P2: the file was named twice, `api.py, ...: orders.py <- api.py:1 (takes Big)`
    last = f"service/service/api.py:1, 2 imports away: takes Big from {ORDERS}"
    assert f"\n    {last}\n" in render.impact(found) + "\n"
    assert f"\n    {ORDERS}:1, 1 import away: takes Order from {MODELS}\n" in render.impact(found) + "\n"


def test_an_import_taking_several_names_is_one_line_naming_each(tmp_path: Path) -> None:
    """On codegraph's own model.py, `from .model import (...)` in its `__init__.py` was nine lines, one per name."""
    files = {"m.py": "def f(): pass\ndef g(): pass\n", "a.py": "from m import f, g\n"}
    repo(tmp_path, "r", files)
    found = connections(Workspace.open(tmp_path), "r/m.py")
    assert len(by_group(found)["imported by"]) == 2
    assert "\n  r/a.py:1, takes f, g" in render.connections(found)


def test_an_import_over_several_lines_is_one_line_and_runs_its_package_once(tmp_path: Path) -> None:
    """Review round 1 of 0.5.6: each name has its own line since then, and an import in brackets was a line a name, its
    package run on the way as often; an import of another line stays its own."""
    app = "from p.m import (\n    f,\n    g,\n)\nimport os\n\n\ndef late():\n    from p.m import f\n    return f\n"
    files = {"p/__init__.py": "", "p/m.py": "def f(): pass\ndef g(): pass\n", "a.py": app}
    repo(tmp_path, "r", files)
    workspace = Workspace.open(tmp_path)
    coming = render.connections(connections(workspace, "r/p/m.py"))
    assert "\n  r/a.py:2-3, takes f, g\n  r/a.py:9, takes f" in coming
    going = connections(workspace, "r/a.py")
    assert [one.how for one in by_group(going)["imports"]].count(query.RAN) == 1
    said = "\n  line 2 -> r/p/__init__.py, runs it on the way\n  lines 2-3 -> r/p/m.py, takes f, g\n  line 9 -> "
    assert said in render.connections(going)


def test_an_import_of_a_name_its_module_binds_no_way_says_so_both_ways(tmp_path: Path) -> None:
    """codegraph 0.5.0's `missing`: the import still connects the two files, as Python runs the module before it raises
    ImportError, and its edge says why in words, from either end."""
    repo(
        tmp_path,
        "solo",
        {"pyproject.toml": "[project]\nname = 'solo'\n", "lib.py": "x = 1\n", "user.py": "from lib import gone\n"},
    )
    workspace = Workspace.open(tmp_path)
    out = by_group(connections(workspace, "solo/user.py"))["imports"]
    back = by_group(connections(workspace, "solo/lib.py"))["imported by"]
    said = "a name it binds no way, ImportError"
    assert ends(out) == [("solo/user.py", "solo/lib.py", 1, "", said)]
    assert ends(back) == [("solo/lib.py", "solo/user.py", 1, "", said)]
    assert f"-> solo/lib.py, {said}" in render.connections(connections(workspace, "solo/user.py"))


def test_an_import_of_a_name_another_repository_s_module_binds_no_way_says_so_both_ways(tmp_path: Path) -> None:
    """Review round 1 of 0.5.0 (finding 2): codegraph 0.5.0's `missing` across repositories. The consumer's build with
    its dependencies finds `from shared.models import gone` reaching shared's models.py, which binds `gone` no way; the
    link kept the file and lost the status, so the edge said nothing of the ImportError Python raises there."""
    repo(tmp_path, "shared", SHARED)
    files = service("shared-lib")
    files["pyproject.toml"] += '[tool.uv.sources]\nshared-lib = { path = "../shared", editable = true }\n'
    files["service/bad.py"] = "from shared.models import gone\n"
    repo(tmp_path, "service", files)
    workspace = Workspace.open(tmp_path)
    said = "a name it binds no way, ImportError"
    out = by_group(connections(workspace, "service/service/bad.py"))["imports"]
    back = by_group(connections(workspace, "shared/src/shared/models.py"))["imported by"]
    assert ends(out) == [
        ("service/service/bad.py", "shared/src/shared/__init__.py", 1, "", "runs it on the way"),
        ("service/service/bad.py", "shared/src/shared/models.py", 1, "", said),
    ]
    assert ("shared/src/shared/models.py", "service/service/bad.py", 1, "", said) in ends(back)
