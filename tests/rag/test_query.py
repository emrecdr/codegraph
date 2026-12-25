"""Each question a workspace answers, end to end over real git repositories: who depends on what, what a change
reaches and when, how one file reaches another, and the code a question names."""

from __future__ import annotations

import importlib
import json
import os
import re
import sys
from pathlib import Path

import pytest
from rag_helpers import SHARED, commit, editable, git, made_of, repo, service, write

from codegraph import FileFacts
from codegraph_rag import (
    Step,
    Workspace,
    cache,
    callees,
    callers,
    connections,
    context,
    dependents,
    find,
    impact,
    link,
    path,
    query,
    render,
    repository,
    similar,
)
from codegraph_rag import workspace as workspace_module
from codegraph_rag.cache import folder_of
from codegraph_rag.model import Finding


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


def test_each_repository_s_tests_to_run_say_when_its_code_runs_the_change(tmp_path: Path) -> None:
    """The read-only audit of 2026-12-23, P2: "Tests to run" listed a pinned consumer's tests beside the changed
    repository's, though they run the code its pin holds until the pin is bumped. Each repository's are labelled with
    its reach, as its summary line says it."""
    shared = repo(tmp_path, "shared", SHARED)
    pinned = git(shared, "rev-parse", "HEAD")
    repo(tmp_path, "service", service(f"shared-lib @ git+https://example.invalid/shared@{pinned}"))
    text = render.impact(impact(Workspace.open(tmp_path), {"shared": ["src/shared/models.py"]}))
    tests = text.split(f"{render.TESTS_TO_RUN}:\n", 1)[1]
    assert tests.startswith("  shared (changed):\n    shared/")
    assert "\n  service (on the next pin bump):\n    service/tests/test_models.py\n" in tests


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
    head = first.repos["service"].commit.partition("+")[0]
    assert changed.repos["service"].commit != first.repos["service"].commit
    assert changed.repos["service"].commit.startswith(f"{head}+")


def test_a_cache_made_by_other_code_of_the_same_version_is_built_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fix of calls past a definition found it: a graph and links cached by develop's code were read back by the
    next commit's, as both were 0.4.1 and the repositories' labels the same, so its answers were the older code's. Each
    is kept under the hash of the code that makes it (`cache.made_by`): another one builds it again, once."""
    root = editable(tmp_path)
    first = Workspace.open(root)
    built: list[str] = []
    real_build, real_links = repository.build, link.consumer_links
    monkeypatch.setattr(repository, "build", lambda *one, **kw: built.append("graph") or real_build(*one, **kw))
    monkeypatch.setattr(link, "consumer_links", lambda *one: built.append("links") or real_links(*one))
    real_words = workspace_module.records.words_of
    monkeypatch.setattr(workspace_module.records, "words_of", lambda *one: built.append("words") or real_words(*one))
    assert Workspace.open(root).graphs == first.graphs and built == []
    monkeypatch.setattr(cache, "made_by", lambda kind: f"another {kind} code")
    again = Workspace.open(root)
    assert sorted(set(built)) == ["graph", "links", "words"] and built.count("graph") == 2  # each repository's
    assert (again.graphs, again.links, again.uses) == (first.graphs, first.links, first.uses)
    built.clear()
    Workspace.open(root)
    assert built == []


def test_the_code_that_makes_a_graph_its_words_or_links_is_all_hashed() -> None:
    """As the records' (`test_records`): every module of either package that a cache's makers import, however written
    (`made_of`), keys it too, so an edit to one between releases builds the cache again."""
    for kind, names in cache.MADE_BY.items():
        for name in names:
            assert not made_of(importlib.import_module(name)) - set(names), (kind, name)


def test_an_answer_says_what_it_is_at_least_of(tmp_path: Path) -> None:
    repo(tmp_path, "shared", {**SHARED, "src/shared/broken.py": "def (:\n"})
    repo(tmp_path, "loose", {"run.py": "import shared.models\n"})
    workspace = Workspace.open(tmp_path)
    unknown = impact(workspace, {"shared": ["src/shared/models.py"]}).unknown
    assert [(one.kind, one.where) for one in unknown] == [("unparsed", "shared"), ("undeclared", "loose/run.py")]
    assert "1 file(s) not parsed, e.g. src/shared/broken.py" in unknown[0].detail
    assert dependents(workspace, "shared")[1] == (unknown[1],)


#: A src layout with no configuration: no run puts `src` on the test's path, so its import is read as outside.
UNCONFIGURED = {
    "src/pkg/__init__.py": "",
    "src/pkg/mod.py": "def total():\n    return 1\n",
    "tests/test_totals.py": "from pkg.mod import total\n\n\ndef test_total():\n    assert total() == 1\n",
}
OFF_PATH = Finding(
    "off_path",
    "alpha",
    0,
    "1 import(s) read as outside that a file here would answer were its folder on the path, e.g. "
    "tests/test_totals.py:1 pkg.mod -> src/pkg/mod.py",
)


def test_an_import_read_as_outside_that_a_file_here_would_answer_is_a_lead_every_answer_is_at_least_of(
    tmp_path: Path,
) -> None:
    """The principal audit of 2026-12-15, validated: `impact` of `src/pkg/mod.py` answered "0 test(s)" with nothing
    in "At least", and `findings` "every import of a workspace repository was followed", where codegraph's
    `Graph.off_path` said `tests/test_totals.py` would import it, were `src` on its path. A lead, never a link: the
    test stays out of the tests to run."""
    repo(tmp_path, "alpha", UNCONFIGURED)
    workspace = Workspace.open(tmp_path)
    assert [one for one in workspace.findings if one.kind == "off_path"] == [OFF_PATH]
    found = impact(workspace, {"alpha": ["src/pkg/mod.py"]})
    assert OFF_PATH in found.unknown and found.repos[0].tests == ()
    assert "At least: what this answer could not follow\n- alpha: 1 import(s) read as outside" in render.impact(found)
    assert OFF_PATH in callers(workspace, "alpha/src/pkg/mod.py::total", tests=True).unknown
    assert OFF_PATH in callees(workspace, "alpha/tests/test_totals.py").unknown
    assert OFF_PATH in connections(workspace, "alpha/src/pkg/mod.py").unknown
    assert f"- off_path: alpha: {OFF_PATH.detail}" in render.findings(workspace)


def test_an_import_outside_over_several_lines_counts_once(tmp_path: Path) -> None:
    """Review round 1 of 0.5.6: each name has its own line since then, and one import of three names counted three."""
    test = "from pkg.mod import (\n    a,\n    b,\n    c,\n)\n"
    repo(tmp_path, "alpha", {"src/pkg/__init__.py": "", "src/pkg/mod.py": "a = b = c = 1\n", "tests/test_a.py": test})
    (found,) = [one.detail for one in Workspace.open(tmp_path).findings if one.kind == "off_path"]
    assert found.startswith("1 import(s) ") and "tests/test_a.py:2 pkg.mod -> src/pkg/mod.py" in found


def test_no_lead_is_said_where_configuration_puts_the_folder_on_the_path_or_a_link_follows_the_import(
    tmp_path: Path,
) -> None:
    """pytest's `pythonpath` puts `src` on the test's path, so the import is followed and no lead is left; and an import
    a link follows into another repository is followed, though a file of the consumer's own would answer it too."""
    repo(tmp_path, "alpha", {**UNCONFIGURED, "pytest.ini": "[pytest]\npythonpath = src\n"})
    editable(tmp_path)
    write(tmp_path / "service", {"vendor/shared/models.py": "class Order:\n    pass\n"})
    git(tmp_path / "service", "add", "-A")
    git(tmp_path / "service", "commit", "-q", "-m", "a copy")
    workspace = Workspace.open(tmp_path)
    assert workspace.graphs["service"].off_path()  # the copy would answer `import shared.models` from vendor/
    assert [one for one in workspace.findings if one.kind == "off_path"] == []
    assert impact(workspace, {"alpha": ["src/pkg/mod.py"]}).repos[0].tests == ("alpha/tests/test_totals.py",)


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


def test_a_re_open_keeps_each_repository_read_as_before_and_answers_as_a_fresh_open(tmp_path: Path) -> None:
    """A re-open after one edit loaded every repository's graph and words again from the disk cache; a repository
    read at the label `previous` read it at (the disk cache's own key) keeps the very objects, the edited one is built
    again, and every answer is a fresh open's."""
    first = Workspace.open(editable(tmp_path))
    models = SHARED["src/shared/models.py"] + '\n\nclass Refund(Order):\n    """Money handed back."""\n'
    write(tmp_path / "shared", {"src/shared/models.py": models})
    again = Workspace.open(tmp_path, previous=first)
    fresh = Workspace.open(tmp_path, use_cache=False)
    assert again.graphs["service"] is first.graphs["service"] and again.words["service"] is first.words["service"]
    assert again.graphs["shared"] is not first.graphs["shared"] and again.words["shared"] != first.words["shared"]
    held = (again.repos, again.graphs, again.words, again.texts, again.pins, again.links, again.findings)
    assert held == (fresh.repos, fresh.graphs, fresh.words, fresh.texts, fresh.pins, fresh.links, fresh.findings)
    changed = {"shared": ["src/shared/models.py"]}
    assert impact(again, changed) == impact(fresh, changed)
    assert find(again, "money handed back") == find(fresh, "money handed back") != []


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


def test_a_re_open_extracts_again_only_the_files_of_the_links_build_whose_text_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The read-only audit of 2026-12-23, P2: a consumer's links built again extracted every file of its build with its
    dependencies (`link.closure`), the edited one and every other: 1.9 s of a 3.47 s re-open after one edit in
    adk_review, measured. The workspace holds each file's facts in memory (`Workspace.facts`), and the next open takes
    them (`previous`): it extracts again only a file whose text changed, holds no file gone or text replaced, and its
    links are a fresh open's."""
    editable(tmp_path)
    first = Workspace.open(tmp_path, use_cache=False)
    extracted: list[str] = []
    built = sys.modules["codegraph.build"]  # the package's `build` is the function
    real = built.extract

    def counted(path: str, text: str) -> FileFacts:
        extracted.append(path)
        return real(path, text)

    monkeypatch.setattr(built, "extract", counted)
    monkeypatch.setattr(link, "extract", counted)
    models = SHARED["src/shared/models.py"] + "\n\nclass Refund(Order):\n    pass\n"
    write(tmp_path / "shared", {"src/shared/models.py": models})
    again = Workspace.open(tmp_path, use_cache=False, previous=first)
    assert extracted == ["shared/src/shared/models.py"]
    fresh = Workspace.open(tmp_path, use_cache=False)
    assert (again.links, again.uses, again.findings) == (fresh.links, fresh.uses, fresh.findings)
    held = dict(again.facts.keys())  # each path once, with its text
    assert held["shared/src/shared/models.py"] == models and len(held) == len(again.facts)
    extracted.clear()
    git(tmp_path / "service", "rm", "-q", "service/api.py")
    later = Workspace.open(tmp_path, use_cache=False, previous=again)
    assert extracted == [] and set(held) - {path for path, _ in later.facts} == {"service/service/api.py"}


def test_a_changed_method_reaches_what_imports_its_class(tmp_path: Path) -> None:
    """The code review of 0.3.0: an import binds the class, never its method, so naming the method lost them all."""
    workspace = opened(tmp_path)
    found = impact(workspace, {"shared": ["src/shared/models.py"]}, symbols=["src/shared/models.py::Order.total"])
    reached = {one.file for repo in found.repos for one in repo.files}
    assert {"service/service/orders.py", "service/service/api.py"} <= reached


def test_a_definition_in_a_flat_layout_is_named_by_its_path_in_the_repository(tmp_path: Path) -> None:
    """The code review of 0.3.0: `service/orders.py::Big`, in the repository `service`, read as a whole id."""
    workspace = opened(tmp_path)
    found = impact(workspace, {"service": ["service/orders.py"]}, symbols=["service/orders.py::Big"])
    assert "service/service/api.py" in {one.file for one in found.repos[0].files}
    with pytest.raises(ValueError, match=r"no definition 'x\.py::f' in service$"):
        impact(workspace, {"service": ["service/api.py"]}, symbols=["x.py::f"])


def test_a_change_to_a_dependency_s_package_reaches_who_imports_a_module_in_it(tmp_path: Path) -> None:
    """The code review of 0.3.0: Python runs `shared/__init__.py` on the way to `shared.models`; a link held none."""
    repo(tmp_path, "shared", SHARED)
    files = {**service("shared-lib"), "service/orders.py": "from shared.models import Order\n"}
    files["pyproject.toml"] += '[tool.uv.sources]\nshared-lib = { path = "../shared", editable = true }\n'
    repo(tmp_path, "service", files)
    found = impact(Workspace.open(tmp_path), {"shared": ["src/shared/__init__.py"]})
    assert "service/service/orders.py" in {one.file for repo in found.repos for one in repo.files}


def test_a_change_to_a_package_reaches_who_imports_a_module_in_it_the_tree_does_not_hold(tmp_path: Path) -> None:
    """codegraph 0.4.1 (adk-review's proposal P1): `from pkg.fast._native import encode`, `_native` compiled, runs
    pkg/__init__.py and pkg/fast/__init__.py on the way (CPython 3.14), so the import lists both though it names no
    file; impact read only the imports that name a file, and a change to either package reached none of them."""
    files = {
        "pkg/__init__.py": "",
        "pkg/fast/__init__.py": "",
        "app.py": "from pkg.fast._native import encode\n",
        "tools/main.py": "import app\n",
        "tests/test_fast.py": "import pkg.fast._native\n",
    }
    repo(tmp_path, "lib", files)
    (found,) = impact(Workspace.open(tmp_path), {"lib": ["pkg/fast/__init__.py"]}).repos
    assert {one.file for one in found.files} == {"lib/app.py", "lib/tools/main.py"}
    assert found.tests == ("lib/tests/test_fast.py",)


def test_the_test_named_for_a_changed_file_is_among_its_tests(tmp_path: Path) -> None:
    """The code review of 0.3.0: a changed file is no reached one, so its own `test_x.py` was left out."""
    repo(tmp_path, "lib", {"pkg/__init__.py": "", "pkg/x.py": "", "tests/test_x.py": "def test(): pass\n"})
    assert impact(Workspace.open(tmp_path), {"lib": ["pkg/x.py"]}).repos[0].tests == ("lib/tests/test_x.py",)


def test_a_snippet_is_cut_at_the_lines_python_counts(tmp_path: Path) -> None:
    """The code review of 0.3.0: `splitlines` also splits at a form feed and U+2028, which Python's lines do not."""
    repo(tmp_path, "lib", {"core.py": 'X = "a\u2028b"\n\f\ndef frobnicate_widget():\n    return 1\n'})
    entries, _ = context(Workspace.open(tmp_path), "frobnicate widget", limit=1)
    assert entries[0].code.startswith("def frobnicate_widget():")


def test_a_file_withheld_once_cached_is_gone_from_every_answer(tmp_path: Path) -> None:
    """The code review of 0.3.0: the caches were keyed by the commit alone, so a file withheld afterwards stayed."""
    repo(tmp_path, "shared", {**SHARED, "src/shared/secret.py": "def zanzibar_token():\n    pass\n"})
    assert find(Workspace.open(tmp_path), "zanzibar")
    (tmp_path / "codegraph-workspace.toml").write_text(
        '[[repo]]\nname = "shared"\npath = "shared"\nwithhold = ["src/shared/secret.py"]\n'
    )
    assert find(Workspace.open(tmp_path), "zanzibar") == []


def three(tmp_path: Path, mid_on_shared: str, top_on_mid: str, top_lock: str = "") -> tuple[Path, str]:
    """shared, mid that re-exports shared's Order, and top that takes it from mid: the pins as given."""
    shared = repo(tmp_path, "shared", SHARED)
    mid = {
        "pyproject.toml": f'[project]\nname = "mid"\ndependencies = ["shared-lib"]\n{mid_on_shared}',
        "src/mid/__init__.py": "",
        "src/mid/core.py": "from shared.models import Order\n",
    }
    repo(tmp_path, "mid", mid)
    top = {
        "pyproject.toml": f'[project]\nname = "top"\ndependencies = ["mid"]\n{top_on_mid}',
        "top/app.py": "from mid.core import Order\n",
    }
    repo(tmp_path, "top", {**top, **({"uv.lock": top_lock} if top_lock else {})})
    return shared, git(shared, "rev-parse", "HEAD")


def test_a_consumer_two_repositories_away_gets_a_change_now_through_folders(tmp_path: Path) -> None:
    """The code review of 0.3.0, round 2: the step through a re-export skipped mid, and top was `unknown`."""
    three(
        tmp_path,
        '[tool.uv.sources]\nshared-lib = { path = "../shared" }\n',
        '[tool.uv.sources]\nmid = { path = "../mid" }\n',
    )
    found = impact(Workspace.open(tmp_path), {"shared": ["src/shared/models.py"]})
    assert {one.repo: one.reach for one in found.repos} == {"mid": "now", "shared": "changed", "top": "now"}


def test_a_consumer_s_own_lock_says_when_a_change_two_repositories_away_reaches_it(tmp_path: Path) -> None:
    """The code review of 0.3.0, round 2: mid's pin was asked whether it held shared's commit, which git cannot say."""
    shared = repo(tmp_path / "x", "s", {"a.py": ""})  # a commit no other repository holds
    del shared
    shared_root, pinned = three(
        tmp_path / "w",
        '[tool.uv.sources]\nshared-lib = { git = "https://x/shared", rev = "main" }\n',
        '[tool.uv.sources]\nmid = { git = "https://x/mid", rev = "main" }\n',
        f'[[package]]\nname = "shared-lib"\nversion = "1"\nsource = {{ git = "https://x/s?rev=main#{"0" * 40}" }}\n',
    )
    later = commit(shared_root, {"src/shared/models.py": "class Order:\n    pass\n"})
    lock = (
        f'[[package]]\nname = "shared-lib"\nversion = "1"\nsource = {{ git = "https://x/shared?rev=main#{pinned}" }}\n'
    )
    write(tmp_path / "w" / "top", {"uv.lock": lock})
    workspace = Workspace.open(tmp_path / "w")
    held = {one.repo: one.reach for one in impact(workspace, {"shared": ["src/shared/models.py"]}, commit=pinned).repos}
    assert held["top"] == "now"
    late = {one.repo: one.reach for one in impact(workspace, {"shared": ["src/shared/models.py"]}, commit=later).repos}
    assert late["top"] == "on the next pin bump"


def test_a_path_or_a_definition_the_change_does_not_hold_is_refused(tmp_path: Path) -> None:
    """The code review of 0.3.0, round 2: a path written as an id read as a change that reached nothing."""
    workspace = opened(tmp_path)
    with pytest.raises(ValueError, match=r"no file 'shared/src/shared/models\.py' in shared"):
        impact(workspace, {"shared": ["shared/src/shared/models.py"]})
    with pytest.raises(ValueError, match="not in a changed file"):
        impact(workspace, {"shared": ["src/shared/__init__.py"]}, symbols=["src/shared/models.py::Order"])


def test_a_words_cache_of_the_wrong_shape_is_built_again(tmp_path: Path) -> None:
    """The code review of 0.3.0, round 2: a record with the right key and no words raised KeyError at every open."""
    first = opened(tmp_path)
    target = folder_of(tmp_path) / "rag.shared.words.json"
    target.write_text(target.read_text().replace('"definitions":', '"defs":'))
    assert Workspace.open(tmp_path).words["shared"].definitions == first.words["shared"].definitions


def test_a_named_definition_narrows_its_own_file_alone(tmp_path: Path) -> None:
    """The code review of 0.3.0, round 3: a definition named in a.py dropped what imports b.py's other definitions."""
    files = {
        "a.py": "def f(): pass\n",
        "b.py": "def g(): pass\n",
        "x.py": "from b import g\n",
        "y.py": "from a import f\n",
    }
    repo(tmp_path, "r", files)
    found = impact(Workspace.open(tmp_path), {"r": ["a.py", "b.py"]}, symbols=["a.py::f"])
    assert [one.file for one in found.repos[0].files] == ["r/x.py", "r/y.py"]


def test_a_path_question_with_a_file_not_there_is_refused(tmp_path: Path) -> None:
    """The code review of 0.3.0, round 3: a misspelt id read as no chain of imports, a false answer."""
    with pytest.raises(ValueError, match="no file"):
        path(opened(tmp_path), "service/servce/api.py", "shared/src/shared/models.py")


def test_a_new_working_tree_is_said_although_no_repository_changed(tmp_path: Path) -> None:
    """The code review of 0.3.0, round 3: the server's workspace was kept while only the skipped folders changed."""
    first = Workspace.open(editable(tmp_path))
    git(tmp_path / "shared", "worktree", "add", "-q", str(tmp_path / "shared-copy"))
    again = Workspace.open(tmp_path, previous=first)
    assert again is not first and ("worktree", "shared-copy") in {(one.kind, one.where) for one in again.findings}


def test_a_links_cache_of_the_wrong_types_is_built_again(tmp_path: Path) -> None:
    """The code review of 0.3.0, round 3: a line written as a string built, then broke sorting with TypeError."""
    first = opened(tmp_path)
    target = folder_of(tmp_path) / "rag.service.links.json"
    target.write_text(re.sub(r'(\["imports", "[^"]+", )(\d+)', r'\1"\2"', target.read_text()))
    assert Workspace.open(tmp_path).links == first.links


def test_a_named_definition_reaches_who_takes_it_or_binds_its_module(tmp_path: Path) -> None:
    """The review of 0.3.1, round 2: two imports that run `pkg/__init__.py` were judged two ways. Naming X says the
    change is X's alone: an import reaches it by taking X, or by binding the package whole (`import pkg.sub` binds
    `pkg`, so `pkg.X`); `from pkg.sub import run` runs the package on the way and binds `run` alone (an outside
    review's F1 counted it, which flooded every narrowed answer with every importer of the package)."""
    files = {"pkg/__init__.py": "X = 1\nfrom .sub import run\n", "pkg/sub.py": "def run(): pass\n"}
    importers = {"a.py": "from pkg.sub import run\n", "b.py": "from pkg import X\n", "c.py": "import pkg.sub\n"}
    repo(tmp_path, "r", {**files, **importers, "d.py": "from pkg import run\n"})
    found = impact(Workspace.open(tmp_path), {"r": ["pkg/__init__.py"]}, symbols=["pkg/__init__.py::X"])
    assert [one.file for one in found.repos[0].files] == ["r/b.py", "r/c.py"]


def test_a_path_through_a_package_run_on_the_way_takes_nothing_from_it(tmp_path: Path) -> None:
    """The steps say what an import takes from each file: from a package it only runs, nothing."""
    files = {"pkg/__init__.py": "", "pkg/sub.py": "def run(): pass\n", "a.py": "from pkg.sub import run\n"}
    repo(tmp_path, "r", files)
    assert path(Workspace.open(tmp_path), "r/a.py", "r/pkg/__init__.py") == (Step("r/a.py", 1, "r/pkg/__init__.py"),)


@pytest.mark.skipif(os.name == "nt", reason="Windows holds no `:` in a file's name")
def test_a_file_whose_name_holds_two_colons_is_a_file(tmp_path: Path) -> None:
    """An outside review of 0.3.0 (F6): `d/a::b.py`, a name git lists on POSIX, was split as a definition's id."""
    repo(tmp_path, "colon", {"d/a::b.py": "def frobnicate(): pass\n", "d/c::d.py": "# zanzibar_colon_token\n"})
    workspace = Workspace.open(tmp_path)
    assert [one.definition for one in context(workspace, "zanzibar_colon_token")[0]] == ["colon/d/c::d.py"]
    assert path(workspace, "colon/d/a::b.py", "colon/d/a::b.py") == ()


def test_a_words_cache_holding_other_than_counts_is_built_again(tmp_path: Path) -> None:
    """An outside review of 0.3.0 (F4): a bag of the wrong shape, or a count that is no positive int, broke search."""
    first = opened(tmp_path)
    target = folder_of(tmp_path) / "rag.shared.words.json"
    held = json.loads(target.read_text())
    for broken in ("oops", {"order": "3"}, {"order": 0}):
        held["value"]["files"]["shared/src/shared/models.py"] = broken
        target.write_text(json.dumps(held))
        assert Workspace.open(tmp_path).words["shared"].files == first.words["shared"].files


def test_a_negative_limit_is_refused(tmp_path: Path) -> None:
    """An outside review of 0.3.0 (F7): `limit=-1` sliced from the end and returned all but one; then it found nothing,
    which read "Nothing found" (the audit of 0.4.0)."""
    with pytest.raises(ValueError, match="1 or more"):
        find(opened(tmp_path), "order", limit=-1)


def test_a_misspelt_id_is_named_as_written(tmp_path: Path) -> None:
    """The review of 0.3.1, round 2: `colon/d/a::b.pyx` was said as `colon/d/a`, the part before its last `::`."""
    with pytest.raises(ValueError, match=r"b\.pyx"):
        path(opened(tmp_path), "colon/d/a::b.pyx", "shared/src/shared/models.py")


def test_a_test_that_takes_the_code_through_a_helper_is_among_its_tests(tmp_path: Path) -> None:
    """The best-practice analysis of 0.3.2: a test was reached, never gone through, and `conftest.py` and a test
    helper are tests, so codegraph's own `test_relations.py`, taking `graph` from conftest.py, was no test of link.py.
    A helper is gone through; conftest.py, which no runner collects, is no test to run (the replay on history is in
    `_reached`)."""
    files = {
        "pkg/__init__.py": "",
        "pkg/x.py": "",
        "tests/conftest.py": "import pkg.x\n\n\ndef graph():\n    return pkg.x\n",
        "tests/helpers.py": "import pkg.x\n\n\ndef make():\n    return pkg.x\n",
        "tests/test_a.py": "from conftest import graph\n",
        "tests/test_b.py": "from helpers import make\n",
        "tests/models_tests.py": "from helpers import make\n",  # pytest-django's own (review round 1 of 0.3.3)
    }
    repo(tmp_path, "lib", files)
    (found,) = impact(Workspace.open(tmp_path), {"lib": ["pkg/x.py"]}).repos
    tests = ("lib/tests/helpers.py", "lib/tests/models_tests.py", "lib/tests/test_a.py", "lib/tests/test_b.py")
    assert found.tests == tests  # conftest.py, which no runner collects, aside


def test_a_change_in_two_repositories_reaches_a_consumer_as_soon_as_either_does(tmp_path: Path) -> None:
    """An outside audit of 0.3.2: only the changed repository reached first was asked, so a consumer that takes one
    change now, as a folder, and the other on the next pin bump read as the later."""
    shared = repo(tmp_path, "shared", SHARED)
    pinned = git(shared, "rev-parse", "HEAD")
    commit(shared, {"src/shared/models.py": "class Order:\n    pass\n"})
    repo(
        tmp_path,
        "extra",
        {"pyproject.toml": '[project]\nname = "extra"\n', "extra/__init__.py": "", "extra/core.py": ""},
    )
    files = service(f"shared-lib @ git+https://example.invalid/shared@{pinned}", "extra")
    files["pyproject.toml"] += '[tool.uv.sources]\nextra = { path = "../extra", editable = true }\n'
    files["service/zz.py"] = "import extra.core\n"
    repo(tmp_path, "service", files)
    changes = {"shared": ["src/shared/models.py"], "extra": ["extra/core.py"]}
    workspace = Workspace.open(tmp_path)
    assert {one.repo: one.reach for one in impact(workspace, changes).repos}["service"] == "now"
    with pytest.raises(ValueError, match="one changed repository"):  # the simplify pass: another's pin read `unknown`
        impact(workspace, changes, commit=pinned)


def test_a_long_impact_keeps_every_repository_s_summary_and_what_it_is_at_least_of() -> None:
    """An outside audit of 0.3.2: an answer is cut at its end, where a later repository and what the answer is at
    least of were: 300 files reached in one repository cut both. Summaries and the "at least" come first."""
    from codegraph_rag import render
    from codegraph_rag.model import Finding
    from codegraph_rag.query import Impact, Reached, RepoImpact

    many = tuple(
        Reached(
            f"a/package/module_{n:03}.py", 2, (Step(f"a/package/module_{n:03}.py", 3, "lib/core.py", "lib/core.py::T"),)
        )
        for n in range(300)
    )
    found = Impact(
        ("lib/core.py",),
        (RepoImpact("a", "now", "a folder", many, ()), RepoImpact("z", "on the next pin bump", "behind", (), ())),
        (Finding("undeclared", "secret/run.py", 1, "imports lib with no dependency declared", "lib"),),
    )
    assert "+270 more: ask with offset 30" in render.impact(found)  # each list cut on its own (the audit of 0.4.0)
    whole = render.impact(found, render.Page(limit=1_000, detailed=True))
    text = render.bounded(whole)
    assert len(whole) > render.LIMIT
    assert "z: on the next pin bump" in text and "At least" in text and "secret/run.py" in text


def test_a_context_answer_keeps_whole_snippets_under_the_limit_and_says_what_it_left_out() -> None:
    """An outside report's check, reproduced on codegraph's last 60 commit subjects: at the MCP server's own maximums
    (limit 20, budget 20,000), 52 answers passed the 24,000-character limit, and the cut fell inside a snippet and
    took the line saying what was left out (42 of them). Whole snippets are kept under it, the rest counted."""
    from codegraph_rag import render
    from codegraph_rag.query import Entry

    entries = [Entry(f"r/m.py::f{n}", f"r/m.py:{n}-{n + 300}", "x = 1\n" * 300, ()) for n in range(20)]
    text = render.bounded(render.context(entries, 2))
    kept = text.count("```python")
    assert len(text) <= render.LIMIT and text.count("```") == 2 * kept
    assert text.endswith(f"{20 - kept + 2} more definition(s) left out for the size budget.")


def test_a_definition_longer_than_an_answer_keeps_its_start_and_what_is_left_out_is_said() -> None:
    """Review round 1 of 0.3.3: a table on one line passed the limit alone, and the cut left an open fence, no code,
    and no line saying the next definition was left out."""
    from codegraph_rag import render
    from codegraph_rag.query import Entry

    table = Entry("r/data.py::TABLE", "r/data.py:1-1", "TABLE = [" + "1, " * 12_000 + "]", ())
    small = Entry("r/m.py::f", "r/m.py:1-2", "def f():\n    pass", ())
    text = render.bounded(render.context([table, small], 0))
    assert len(text) <= render.LIMIT and text.count("```") == 2 and "TABLE = [1, 1" in text
    assert text.endswith("1 more definition(s) left out for the size budget.")


def test_a_definition_whose_heading_fills_an_answer_keeps_none_of_its_code() -> None:
    """Review round 2 of 0.3.3: a heading longer than the room left for code made the cut negative, which kept all but
    the code's end, past the limit, and said more characters were left out than the code holds."""
    from codegraph_rag import render
    from codegraph_rag.query import Entry

    long = Entry("r/m.py::" + "n" * 23_750, "r/m.py:1-1", "x" * 30_000, ())
    text = render.context([long], 0)
    assert len(text) <= render.LIMIT and text.endswith("\n# ... 30,000 more character(s) of this definition\n```")


def test_a_test_naming_a_changed_module_in_a_string_is_listed_apart_from_the_graph_s(tmp_path: Path) -> None:
    """Graphify's `cmd_callers` lists what a text search finds and the graph lacks apart: a test that imports the module
    by its name in a string (`importlib.import_module`, `mock.patch`). Never a docstring, an entry point `mod:attr`, a
    module the change only reaches, a longer name, or a test the graph lists already."""
    files = {
        "pkg/__init__.py": "",
        "pkg/push.py": "def run():\n    pass\n",
        "pkg/cli.py": "from pkg.push import run\n",
        "tests/test_loaded.py": 'import importlib\n\n\ndef test_run():\n    importlib.import_module("pkg.push")\n',
        "tests/test_patched.py": 'from unittest import mock\n\n\n@mock.patch("pkg.push.run")\ndef test_run(run): ...\n',
        "tests/test_said.py": '"""pkg.push"""\n\n\ndef test_doc():\n    """pkg.push.run"""\n',
        "tests/test_other.py": 'ENTRY = "pkg.push:run"\nREACHED = "pkg.cli"\nLONGER = "pkg.pusher"\n',
        "tests/test_imported.py": 'import pkg.push\n\nNAME = "pkg.push"\n',
    }
    repo(tmp_path, "lib", files)
    (found,) = impact(Workspace.open(tmp_path), {"lib": ["pkg/push.py"]}).repos
    assert found.tests == ("lib/tests/test_imported.py",)
    assert found.mentioned == ("lib/tests/test_loaded.py:5", "lib/tests/test_patched.py:4")


def test_a_module_is_named_from_the_top_of_its_packages_and_in_a_consumer_s_tests(tmp_path: Path) -> None:
    """The name Python imports a file by, as codegraph reads roots: `src/shared/models.py` is `shared.models`, never
    `src.shared.models`; a consumer's test names it so too, as the library is installed."""
    editable(tmp_path)
    loaded = "tests/test_loaded.py"
    commit(tmp_path / "shared", {loaded: 'import importlib\n\nimportlib.import_module("src.shared.models")\n'})
    commit(tmp_path / "service", {loaded: 'import importlib\n\nMODELS = importlib.import_module("shared.models")\n'})
    by_repo = {one.repo: one for one in impact(Workspace.open(tmp_path), {"shared": ["src/shared/models.py"]}).repos}
    assert by_repo["shared"].mentioned == ()
    assert by_repo["service"].mentioned == ("service/tests/test_loaded.py:3",)


def test_tests_named_in_a_string_are_rendered_apart_after_the_tests_and_counted() -> None:
    """Read from text, never from the graph: under a label of their own after the graph's tests, and counted in the
    summary, which stays first. One line per test, as `impact` gives them."""
    from codegraph_rag import render
    from codegraph_rag.query import Impact, RepoImpact

    lib = RepoImpact("lib", "changed", "the change is made here", (), ("lib/tests/test_push.py",), ("lib/t/a.py:5",))
    other = RepoImpact("other", "now", "a folder", (), (), ("other/tests/b.py:2", "other/tests/c.py:9"))
    text = render.impact(Impact(("lib/pkg/push.py",), (lib, other), ()))
    assert "lib: changed (the change is made here); 0 file(s), 1 test(s), 1 more named in a string" in text
    assert "other: now (a folder); 0 file(s), 0 test(s), 2 more named in a string" in text
    assert text.endswith(
        f"\n\n{render.TESTS_TO_RUN}:\n  lib (changed):\n    lib/tests/test_push.py\n"
        "\nlib:\n  named in a string, not imported (check them):\n    lib/t/a.py:5\n"
        "\nother:\n  named in a string, not imported (check them):\n    other/tests/b.py:2\n    other/tests/c.py:9"
    )


def test_a_commit_with_an_empty_second_repository_is_one_repository_s(tmp_path: Path) -> None:
    """Review round 1 of 0.3.3: the check counted repositories, not those with a change."""
    shared = repo(tmp_path, "shared", SHARED)
    pinned = git(shared, "rev-parse", "HEAD")
    repo(tmp_path, "extra", {"extra/__init__.py": ""})
    impact(Workspace.open(tmp_path), {"shared": ["src/shared/models.py"], "extra": []}, commit=pinned)


@pytest.mark.parametrize(
    "given",
    ["abc\nFAKE LINE: all tests pass", "\ud800", "a\x1b[31m", "--output=x", "a b"],
    ids=["a newline", "a lone surrogate", "an escape", "an option", "a space"],
)
def test_a_commit_git_cannot_be_given_or_an_answer_cannot_print_is_refused(tmp_path: Path, given: str) -> None:
    """The read-only audit of 2026-12-23, P2: `impact`'s commit was printed raw, a newline forging a line of the
    answer ("git cannot compare it with abc" then "FAKE LINE: all tests pass"), and reached git unchecked, a lone
    surrogate raising UnicodeEncodeError, the tool error a codec's message. Refused, quoted, as a revision git is never
    given or an answer cannot print as it is (`discover._revision`)."""
    shared = repo(tmp_path, "shared", SHARED)
    pinned = git(shared, "rev-parse", "HEAD")
    repo(tmp_path, "service", service(f"shared-lib @ git+https://example.invalid/shared@{pinned}"))
    with pytest.raises(ValueError, match=f"^{re.escape(repr(given))} is no commit git may be given"):
        impact(Workspace.open(tmp_path), {"shared": ["src/shared/models.py"]}, commit=given)


def test_a_path_given_loosely_is_refused_naming_the_file_it_may_be(tmp_path: Path) -> None:
    """Graphify's near-miss message: a path given without its folders, as a module, after `./`, with the
    repository's name or as an absolute path is refused, naming the file it may be; one is never taken, as codegraph
    never guesses."""
    workspace = opened(tmp_path)
    absolute = str(Path(workspace.repos["shared"].root) / "src" / "shared" / "models.py")
    loose = ("models.py", "shared.models", "./src/shared/models.py", "shared/src/shared/models.py", absolute)
    for given in loose:
        with pytest.raises(ValueError, match=r"did you mean: src/shared/models\.py$"):
            impact(workspace, {"shared": [given]})
    whole = "no file 'models.py' in shared: give the path in the repository, as git lists it; did you mean: "
    with pytest.raises(ValueError, match=rf"^{re.escape(whole)}src/shared/models\.py$"):
        impact(workspace, {"shared": ["models.py"]})
    with pytest.raises(ValueError, match=r"did you mean: shared/src/shared/models\.py$"):
        path(workspace, "service/service/api.py", "shared.models")
    with pytest.raises(ValueError, match=r"did you mean: service/service/api\.py$"):
        path(workspace, "./service/api.py", "shared/src/shared/models.py")


def test_a_name_two_files_share_names_both_and_at_most_five(tmp_path: Path) -> None:
    """Never one picked: each file a name may be is listed, sorted, the first five and the rest counted."""
    repo(tmp_path, "one", {"pkg/util.py": "", **{f"p{n}/__init__.py": "" for n in range(7)}})
    repo(tmp_path, "two", {"pkg/util.py": ""})
    workspace = Workspace.open(tmp_path)
    with pytest.raises(ValueError, match=r"did you mean: one/pkg/util\.py, two/pkg/util\.py$"):
        path(workspace, "pkg/util.py", "one/pkg/util.py")
    with pytest.raises(ValueError, match=r"did you mean: p0/__init__\.py, .*, p4/__init__\.py \(2 more\)$"):
        impact(workspace, {"one": ["__init__.py"]})


def test_a_definition_not_there_is_refused_naming_those_of_its_name(tmp_path: Path) -> None:
    """A definition is named by its qualified name or that name's last part: `Order`, or `total` for `Order.total`."""
    workspace = opened(tmp_path)
    changed = {"shared": ["src/shared/models.py"]}
    with pytest.raises(ValueError, match=r"no definition 'Order' in shared; did you mean: .*models\.py::Order$"):
        impact(workspace, changed, symbols=["Order"])
    with pytest.raises(ValueError, match=r"did you mean: shared/src/shared/models\.py::Order\.total$"):
        impact(workspace, changed, symbols=["models.py::total"])
    with pytest.raises(ValueError, match=r"did you mean: shared/src/shared/models\.py::Order$"):
        path(workspace, "service/service/api.py", "shared/models.py::Order")


def test_a_misspelt_definition_is_refused_naming_its_file_s_closest_names_and_never_taking_one(tmp_path: Path) -> None:
    """The read-only audit of 2026-12-23: `link.py::lnk` was "no file '...::lnk'", naming nothing, though the file was
    there; `link.py::Link` named another file's `Link`; `Graph.calers` named nothing, and read as a file of another
    language. A misspelt name in a file of the workspace is said so, the file's names closest to it named (ignoring
    case), never taken; a bare name, the workspace's closest names."""
    editable(tmp_path)
    repo(tmp_path, "other", {"m.py": "class Total:\n    pass\n"})
    workspace = Workspace.open(tmp_path)
    models = "shared/src/shared/models.py"
    for asked in (callers, callees, connections):
        with pytest.raises(ValueError, match=rf"^no definition 'Ordr' in {models}: .*; did you mean: {models}::Order$"):
            asked(workspace, f"{models}::Ordr")
    with pytest.raises(ValueError, match=rf"did you mean: {models}::Order\.total, other/m\.py::Total$"):
        connections(workspace, f"{models}::Total")  # the file's own `total` first, then other/m.py::Total
    with pytest.raises(ValueError, match=rf"did you mean: {models}::Order\.total$"):
        callers(workspace, "Order.totl")
    with pytest.raises(ValueError, match=rf"^no definition 'Ordr' in {models}: .*; did you mean: {models}::Order$"):
        impact(workspace, {"shared": ["src/shared/models.py"]}, symbols=["src/shared/models.py::Ordr"])
    with pytest.raises(ValueError, match=rf"did you mean: {models}::Order\.total$"):
        impact(workspace, {"shared": ["src/shared/models.py"]}, symbols=["Order.totl"])
    with pytest.raises(
        ValueError, match=r"^no definition 'zzz' in .*models\.py: find_code \(the command find\) gives ids$"
    ):
        callers(workspace, f"{models}::zzz")
    with pytest.raises(ValueError, match=r"find_code \(the command find\)"):
        connections(workspace, "nosuch")


def test_a_name_another_file_defines_is_named_after_the_file_s_own_closest_names(tmp_path: Path) -> None:
    """Review round 1 of 0.5.4: since a misspelt name is refused naming its file's closest names (`_not_defined`), the
    refusal came before the definitions of the name in other files (`_named`), so `r/a.py::Order`, which `r/b.py`
    defines, named nothing. The file's own closest names first, then the exact name elsewhere, never taken."""
    repo(tmp_path, "r", {"a.py": "def helper():\n    pass\n", "b.py": "class Order:\n    pass\n"})
    workspace = Workspace.open(tmp_path, use_cache=False)
    refused = r"^no definition 'Order' in r/a\.py: .*; did you mean: r/b\.py::Order$"
    for asked in (callers, callees, connections):
        with pytest.raises(ValueError, match=refused):
            asked(workspace, "r/a.py::Order")
    with pytest.raises(ValueError, match=refused):
        impact(workspace, {"r": ["a.py", "b.py"]}, symbols=["a.py::Order"])
    with pytest.raises(
        ValueError, match=r"^no function or class 'Order' in r/a\.py: .*; did you mean: r/b\.py::Order$"
    ):
        similar(workspace, "r/a.py::Order")


def test_a_name_in_a_file_not_parsed_is_said_not_known_never_not_defined(tmp_path: Path) -> None:
    """Review round 1 of 0.5.4: a file listed and never parsed (a syntax error, withheld, not UTF-8, nested too deep)
    holds no definition the graph knows, and `r/bad.py::Foo` was refused "no definition 'Foo' in r/bad.py", a "none"
    where the answer is not known. It says the file was not parsed, and why."""
    repo(tmp_path, "r", {"bad.py": "def Foo(:\n    pass\n", "good.py": "def ok():\n    pass\n"})
    workspace = Workspace.open(tmp_path, use_cache=False)
    why = "syntax error at line 1, or syntax newer than Python 3.14"
    said = rf"^whether r/bad\.py defines 'Foo' is not known: it was not parsed \({re.escape(why)}\); "
    for asked in (callers, callees, connections, similar):
        with pytest.raises(ValueError, match=said):
            asked(workspace, "r/bad.py::Foo")
    with pytest.raises(ValueError, match=said):
        impact(workspace, {"r": ["bad.py"]}, symbols=["bad.py::Foo"])


def test_an_id_with_whitespace_around_it_is_read_without_it(tmp_path: Path) -> None:
    """The read-only audit of 2026-12-23: an id copied with a trailing space was "no file '...::link '"."""
    workspace = opened(tmp_path)
    total = "shared/src/shared/models.py::Order.total"
    assert callers(workspace, f" {total} \n").subject == total
    assert connections(workspace, f"{total} ").subject == total
    assert path(workspace, "service/service/api.py ", " shared/src/shared/models.py") is not None
    found = impact(workspace, {"shared": ["src/shared/models.py"]}, symbols=["src/shared/models.py::Order.total "])
    assert found.symbols == (total,)


def test_a_file_of_another_language_is_said_to_be_no_python_file(tmp_path: Path) -> None:
    """Not "as git lists it": git lists pyproject.toml, which the workspace does not read."""
    workspace = opened(tmp_path)
    with pytest.raises(ValueError, match=r"^'pyproject\.toml' names no Python file in shared, which is read for"):
        impact(workspace, {"shared": ["pyproject.toml"]})
    with pytest.raises(ValueError, match=r"^'shared/README\.md' names no Python file"):
        path(workspace, "shared/README.md", "shared/src/shared/models.py")


def test_a_change_to_no_file_is_refused(tmp_path: Path) -> None:
    """It answered "A change to :", reaching nothing, as though a change had been asked about. A repository the
    workspace lacks is named first, as asked with no path it read "give at least one changed file" (review round 2 of
    0.3.3)."""
    workspace = opened(tmp_path)
    for changes in ({"shared": []}, {}, {"shared": [], "service": []}):
        with pytest.raises(ValueError, match="give at least one changed file"):
            impact(workspace, changes)
    with pytest.raises(ValueError, match="no repository 'sahred'"):
        impact(workspace, {"sahred": []})


def test_a_test_naming_a_module_twice_is_one_entry_and_a_one_word_module_is_never_matched(tmp_path: Path) -> None:
    """On joining 0.3.3: adk-review's test_failures.py named `adk_review.push` 20 times, 20 lines for one test; and a
    module in a plain folder, `config`, would match any test's string "config"."""
    files = {
        "pkg/__init__.py": "",
        "pkg/push.py": "",
        "config.py": "",
        "tests/test_a.py": 'import importlib\n\nimportlib.import_module("pkg.push")\nX = "pkg.push.run"\n',
        "tests/test_b.py": 'KEY = "config"\n',
    }
    repo(tmp_path, "lib", files)
    (found,) = impact(Workspace.open(tmp_path), {"lib": ["pkg/push.py", "config.py"]}).repos
    assert found.mentioned == ("lib/tests/test_a.py:3",)


def test_a_dependent_whose_tests_load_a_changed_module_by_its_name_alone_is_listed(tmp_path: Path) -> None:
    """Review round 1 of 0.3.3: tests were read only in a repository an import of the change reaches, so a dependent
    whose tests import nothing of it and load a changed module by its name in a string was never listed."""
    repo(tmp_path, "shared", SHARED)
    pyproject = '[project]\nname = "plugin"\ndependencies = ["shared-lib"]\n\n[tool.uv.sources]\n'
    files = {
        "pyproject.toml": pyproject + 'shared-lib = { path = "../shared", editable = true }\n',
        "plugin/__init__.py": "",
        "tests/test_loads.py": 'import importlib\n\nMODELS = importlib.import_module("shared.models")\n',
    }
    repo(tmp_path, "plugin", files)
    by_repo = {one.repo: one for one in impact(Workspace.open(tmp_path), {"shared": ["src/shared/models.py"]}).repos}
    assert list(by_repo) == ["plugin", "shared"]
    plugin = by_repo["plugin"]
    assert (plugin.reach, plugin.files, plugin.tests) == ("now", (), ())
    assert plugin.mentioned == ("plugin/tests/test_loads.py:3",)


def test_a_dependent_listed_for_a_test_naming_a_changed_module_says_what_it_could_not_parse(tmp_path: Path) -> None:
    """Review round 2 of 0.3.3: a repository no import reaches, listed for a test that names a changed module, was
    left out of what the answer is at least of, so its test that does not parse, which may name one too, went unsaid."""
    repo(tmp_path, "shared", SHARED)
    pyproject = '[project]\nname = "plugin"\ndependencies = ["shared-lib"]\n\n[tool.uv.sources]\n'
    files = {
        "pyproject.toml": pyproject + 'shared-lib = { path = "../shared", editable = true }\n',
        "plugin/__init__.py": "",
        "tests/test_loads.py": 'import importlib\n\nMODELS = importlib.import_module("shared.models")\n',
        "tests/test_broken.py": 'MODELS = "shared.models"\ndef (:\n',
    }
    repo(tmp_path, "plugin", files)
    found = impact(Workspace.open(tmp_path), {"shared": ["src/shared/models.py"]})
    assert [one.repo for one in found.repos] == ["plugin", "shared"]
    assert [(one.kind, one.where) for one in found.unknown] == [("unparsed", "plugin")]
    assert "tests/test_broken.py" in found.unknown[0].detail


def test_a_repository_given_with_no_path_is_not_changed(tmp_path: Path) -> None:
    """Review round 1 of 0.3.3: a repository given with no changed path read as changed, "the change is made here",
    where its pin says when the change reaches it."""
    shared = repo(tmp_path, "shared", SHARED)
    pinned = git(shared, "rev-parse", "HEAD")
    repo(tmp_path, "service", service(f"shared-lib @ git+https://example.invalid/shared@{pinned}"))
    later = commit(shared, {"src/shared/models.py": "class Order:\n    pass\n"})
    changes = {"shared": ["src/shared/models.py"], "service": []}
    found = impact(Workspace.open(tmp_path), changes, commit=later)
    assert {one.repo: one.reach for one in found.repos}["service"] == "on the next pin bump"


def test_a_string_names_a_module_only_as_dotted_names_or_an_f_string_s_prefix() -> None:
    """An outside audit of 0.3.3's develop: any string starting with `pkg.push.` counted, prose too ("pkg.push. failed
    to load", "pkg.push..oops"); a dotted name under it, or an f-string's part before its first field
    (`f"pkg.push.{name}"`, a module loaded by name), still does, and an entry point (`pkg.push.run:main`) does not."""
    from codegraph_rag.query import _naming

    named = {"pkg.push"}
    assert _naming('m = "pkg.push. failed to load"\nn = "pkg.push..oops"\n', named) is None
    assert _naming('e = "pkg.push.run:main"\n', named) is None
    assert _naming('a = 1\nm = f"pkg.push.{name}"\n', named) == 2
    assert _naming('a = 1\nb = 2\nm = "pkg.push.run"\n', named) == 3


def test_an_f_string_or_a_t_string_names_a_module_under_it_and_never_alone_or_as_a_format() -> None:
    """Review round 2 of 0.3.3: an f-string's part two levels under the module (`f"pkg.push.sub.{name}"`) and a
    t-string's (`t"pkg.push.{name}"`) were missed; an f-string standing alone, which does nothing, and a format spec's
    text (`f"{a:pkg.push}"`) counted."""
    from codegraph_rag.query import _naming

    named = {"pkg.push"}
    assert _naming('a = 1\nm = f"pkg.push.sub.{name}"\n', named) == 2
    assert _naming('a = 1\nm = t"pkg.push.{name}"\n', named) == 2
    unused = 'f"pkg.push.{name}"\nt"pkg.push.{name}"\nm = f"{a:pkg.push}"\nn = t"{a:pkg.push}"\n'
    assert _naming(unused, named) is None
    assert _naming('m = f"pkg.push..{name}"\nn = f"other.{name}"\n', named) is None


def test_a_path_the_disk_would_refuse_is_refused_as_any_wrong_path(tmp_path: Path) -> None:
    """Review round 3 of 0.3.3: matching an absolute path through its real path read the disk in the query layer and
    followed links, against the rule that discover.py and cache.py hold all I/O and no link is followed; a NUL in the
    path raised the disk's own error ("embedded null character") instead of the refusal."""
    workspace = Workspace.open(editable(tmp_path))
    with pytest.raises(ValueError, match=r"^no file '/x\\x00y\.py' in shared"):
        impact(workspace, {"shared": ["/x\0y.py"]})


def test_a_path_written_with_backslashes_names_the_file_it_may_be(tmp_path: Path) -> None:
    """Review round 3 of 0.3.3: Windows tools print `src\\shared\\models.py`, which no `/`-separated path matched."""
    workspace = Workspace.open(editable(tmp_path))
    with pytest.raises(ValueError, match=r"did you mean: src/shared/models\.py"):
        impact(workspace, {"shared": ["src\\shared\\models.py"]})


def test_an_f_string_names_a_module_only_from_its_start_and_before_a_dot() -> None:
    """Review round 3 of 0.3.3: an f-string's literal piece glued to a field counted as the whole string:
    `f"{prefix}pkg.push"` and `f"pkg.push{suffix}"` are no module's name; `f"pkg.push.{x}"` and `f"pkg.push"` are."""
    from codegraph_rag.query import _naming

    named = {"pkg.push"}
    assert _naming('x = f"{a}pkg.push"\n', named) is None
    assert _naming('x = f"pkg.push{suffix}"\n', named) is None
    assert _naming('x = f"pkg.push.{x}"\n', named) == 1
    assert _naming('x = f"pkg.push.sub.{x}"\n', named) == 1
    assert _naming('x = f"pkg.push"\n', named) == 1


def test_a_method_and_its_class_both_found_give_each_line_once(tmp_path: Path) -> None:
    """An outside report on 0.4.1: `Invoice.compute_tax_total` (lines 2-3), then `Invoice` (lines 1-3), lines 2-3
    given twice and the budget spent on them twice. A definition whose shown lines overlap none given is still given:
    a method below the lines a long class shows."""
    body = "".join(f"    field_{number} = {number}\n" for number in range(70))
    files = {
        "inv.py": "class Invoice:\n    def compute_tax_total(self):\n        return 1\n",
        "ledger.py": f"class Ledger:\n{body}    def reconcile_totals(self):\n        return 2\n",
    }
    repo(tmp_path, "demo", files)
    workspace = Workspace.open(tmp_path)
    entries, left = context(workspace, "invoice compute tax total", limit=1)
    assert [one.lines for one in entries] == ["demo/inv.py:2-3"] and left == 0
    entries, left = context(workspace, "ledger reconcile totals", limit=1)
    assert sorted(one.lines for one in entries) == ["demo/ledger.py:1-73", "demo/ledger.py:72-73"] and left == 0


def test_between_two_equally_short_chains_path_takes_the_one_with_fewer_ambiguous_steps(tmp_path: Path) -> None:
    """An outside report on 0.4.1: a breadth-first search kept the chain it found first, through `x/a_pkg/dup.py`,
    one of the two files pytest's `pythonpath` answers `import a_pkg.dup` with, over the clear one, as short, through
    `x/z_clean.py`."""
    files = {
        "pyproject.toml": '[project]\nname = "demo"\n[tool.pytest.ini_options]\npythonpath = ["x", "y"]\n',
        "tests/test_a.py": "import a_pkg.dup\nimport z_clean\n",
        "x/a_pkg/__init__.py": "",
        "x/a_pkg/dup.py": "import target\n",
        "y/a_pkg/__init__.py": "",
        "y/a_pkg/dup.py": "import target\n",
        "x/z_clean.py": "import target\n",
        "x/target.py": "v = 1\n",
    }
    repo(tmp_path, "demo", files)
    assert path(Workspace.open(tmp_path), "demo/tests/test_a.py", "demo/x/target.py") == (
        Step("demo/tests/test_a.py", 2, "demo/x/z_clean.py"),
        Step("demo/x/z_clean.py", 1, "demo/x/target.py"),
    )


#: A method a change changes, a class below its own overriding it, a call that dispatches to it, and two test files'
#: overrides: one handed to that call, which may run in its place, and one no code that dispatches to it may meet.
OVERRIDDEN = {
    "pkg/__init__.py": "",
    "pkg/base.py": "class Base:\n    def run(self):\n        return 1\n",
    "pkg/sub.py": "from pkg.base import Base\n\n\nclass Sub(Base):\n    def run(self):\n        return 2\n",
    "pkg/use.py": "from pkg.base import Base\n\n\ndef go(b: Base):\n    return b.run()\n",
    "tests/test_go.py": (
        "from pkg.base import Base\nfrom pkg.use import go\n\n\n"
        "class Fake(Base):\n    def run(self):\n        return 3\n\n\n"
        "def test_go():\n    assert go(Fake()) == 3\n"
    ),
    "tests/test_lone.py": "from pkg.base import Base\n\n\nclass Lone(Base):\n    def run(self):\n        return 4\n",
}


def test_impact_lists_apart_the_methods_that_override_a_changed_one(tmp_path: Path) -> None:
    """The principal audit of 2026-12-15, validated: codegraph's `impact` lists each override of a changed method
    (`reach.Override`, adk-review's ask, amb #1247), and this package's impact named `go`, whose call dispatches to
    `Base.run`, but not `Sub.run`, which that call may run instead. Read from `UseIndex.overrides`, as connections'
    "overridden in" is; a test file's only where a call dispatching to the method may meet it (codegraph's `_Ways`,
    as `calls` keeps it): `Fake`, handed to `go`, is one, `Lone` none. Listed apart, never as users."""
    repo(tmp_path, "alpha", OVERRIDDEN)
    workspace = Workspace.open(tmp_path)
    found = impact(workspace, {"alpha": ["pkg/base.py"]}, symbols=["pkg/base.py::Base.run"])
    (alpha,) = found.repos
    assert alpha.overrides == (
        query.Override("alpha/pkg/base.py::Base.run", "alpha/pkg/sub.py::Sub.run", 5),
        query.Override("alpha/pkg/base.py::Base.run", "alpha/tests/test_go.py::Fake.run", 6),
    )
    assert "alpha/pkg/sub.py::Sub.run" not in {one.definition for one in alpha.definitions}
    text = render.impact(found)
    assert f"  {render.OVERRIDES}:\n    alpha/pkg/sub.py:5 Sub.run, overrides alpha/pkg/base.py::Base.run\n" in text
    assert "2 override(s)" in text and "Lone" not in text
    assert json.loads(render.as_json(found))["repos"][0]["overrides"][0]["override"] == "alpha/pkg/sub.py::Sub.run"
    both = impact(
        workspace, {"alpha": ["pkg/base.py", "pkg/sub.py"]}, symbols=["pkg/base.py::Base.run", "pkg/sub.py::Sub.run"]
    )
    assert [one.override for one in both.repos[0].overrides] == ["alpha/tests/test_go.py::Fake.run"]


def test_an_override_in_another_repository_is_listed_under_it(tmp_path: Path) -> None:
    """Across repositories, as `UseIndex.overrides` reads the links' bases: a consumer's subclass overriding a changed
    method of its dependency is listed in the consumer's answer."""
    editable(tmp_path)
    write(
        tmp_path / "service",
        {
            "service/orders.py": (
                "from shared import Order\n\n\nclass Big(Order):\n    def total(self):\n        return 1\n"
            )
        },
    )
    git(tmp_path / "service", "add", "-A")
    git(tmp_path / "service", "commit", "-q", "-m", "an override")
    found = impact(
        Workspace.open(tmp_path), {"shared": ["src/shared/models.py"]}, symbols=["src/shared/models.py::Order.total"]
    )
    by_repo = {one.repo: one for one in found.repos}
    assert by_repo["service"].overrides == (
        query.Override("shared/src/shared/models.py::Order.total", "service/service/orders.py::Big.total", 5),
    )
    assert by_repo["shared"].overrides == ()
