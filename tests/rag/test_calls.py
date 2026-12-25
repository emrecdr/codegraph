"""Who calls a definition, what it calls, and what a change to it affects, across repositories (the owner's questions of
2026-12-08): the uses that cross repositories, kept and cached as the links are; `connections`' groups of calls and
uses; `callers`; and `impact`'s answer by definition, beside the answer by file."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from rag_helpers import SHARED, editable, repo, service, write

from codegraph import Graph, Use
from codegraph_rag import (
    Affected,
    CountedStep,
    PossibleCall,
    Workspace,
    callees,
    callers,
    connections,
    impact,
    link,
    render,
)
from codegraph_rag.cache import folder_of
from codegraph_rag.calls import dispatches
from codegraph_rag.model import Finding

ORDER = "shared/src/shared/models.py::Order"
TOTAL = f"{ORDER}.total"
MODELS = "shared/src/shared/models.py"
ORDERS = "service/service/orders.py"


def billing(tmp_path: Path) -> Workspace:
    """shared, and a service that takes it as an editable folder, whose code calls Order's total in several ways."""
    repo(tmp_path, "shared", SHARED)
    files = service("shared-lib")
    files["pyproject.toml"] += '[tool.uv.sources]\nshared-lib = { path = "../shared", editable = true }\n'
    files["service/report.py"] = (
        "from shared import Order\n\n\n"
        "def summary(order: Order):\n    return order.total()\n\n\n"
        "def page():\n    return summary(Order())\n\n\n"
        "def loose(thing):\n    return thing.total()\n"
    )
    files["tests/test_report.py"] = "from service.report import page\n\n\ndef test_page():\n    page()\n"
    repo(tmp_path, "service", files)
    return Workspace.open(tmp_path)


def test_a_workspace_holds_the_uses_that_cross_and_its_cache_reads_them_back(tmp_path: Path) -> None:
    first = billing(tmp_path)
    report = "service/service/report.py"
    assert {(one.path, one.user, one.line, one.name, one.kind, one.symbol, one.dispatch) for one in first.uses} >= {
        (ORDERS, "Big", 4, "Order", "base", ORDER, False),
        (report, "summary", 4, "Order", "annotation", ORDER, False),
        (report, "summary", 5, "order.total", "call", TOTAL, True),
        (report, "page", 9, "Order", "call", ORDER, False),
    }
    again = Workspace.open(tmp_path)
    assert again.uses == first.uses and again.links == first.links


def test_a_links_cache_of_another_shape_is_linked_again(tmp_path: Path) -> None:
    """As a link's: a use written with a line as a string, or a cache from before uses were kept, is linked again."""
    root = editable(tmp_path)
    workspace = Workspace.open(root)
    target = folder_of(tmp_path) / "rag.service.links.json"
    held = json.loads(target.read_text())
    assert held["value"]["uses"] == [[ORDERS, "Big", 4, "Order", "base", "local", "", ORDER, [], False, [], 4, ""]]
    held["value"]["uses"][0][2] = "4"
    target.write_text(json.dumps(held))
    assert Workspace.open(root).uses == workspace.uses
    held["value"].pop("uses")
    target.write_text(json.dumps(held))
    assert (
        Workspace.open(root).uses
        == workspace.uses
        == (Use(ORDERS, "Big", 4, "Order", "base", "local", "", ORDER, last=4),)
    )
    held["value"]["uses"] = [[ORDERS, "Big", 4, "Order", "inherits", "local", "", ORDER, [], False, [], 4, ""]]
    target.write_text(json.dumps(held))
    assert Workspace.open(root).uses == workspace.uses


@pytest.mark.parametrize("kind", [["base"], {"base": 1}], ids=["a list", "a dict"])
def test_a_links_cache_whose_use_has_a_kind_of_no_string_is_linked_again(tmp_path: Path, kind: object) -> None:
    """The simplify pass over 0.4.0: a use's kind was looked up in a set outside the check of its type, so a cache
    holding a list there raised at `open`; it is linked again, as any record that does not read as written."""
    root = editable(tmp_path)
    workspace = Workspace.open(root)
    target = folder_of(tmp_path) / "rag.service.links.json"
    held = json.loads(target.read_text())
    held["value"]["uses"][0][4] = kind
    target.write_text(json.dumps(held))
    assert Workspace.open(root).uses == workspace.uses


@pytest.mark.parametrize(
    ("record", "field"),
    [("uses", 0), ("uses", 7), ("links", 1), ("links", 3)],
    ids=["a use's path", "a use's definition", "a link's source", "a link's target"],
)
def test_a_links_cache_naming_a_repository_outside_its_key_is_linked_again(
    tmp_path: Path, record: str, field: int
) -> None:
    """The read-only audit of 2026-12-23, P2: a links cache of the right types whose use named a repository outside the
    workspace was read back, and `impact` given a definition raised KeyError (`workspace.graphs[repo]`) at every open.
    A cache naming any repository but the consumer and those it depends on, its key's, is linked again."""
    root = editable(tmp_path)
    workspace = Workspace.open(root)
    target = folder_of(tmp_path) / "rag.service.links.json"
    held = json.loads(target.read_text())
    for one in held["value"][record]:
        one[field] = "ghost/" + one[field].partition("/")[2]
    target.write_text(json.dumps(held))
    again = Workspace.open(root)
    assert (again.uses, again.links) == (workspace.uses, workspace.links)
    impact(again, {"shared": ["src/shared/models.py"]}, symbols=["src/shared/models.py::Order"])


REPORT = "service/service/report.py"
SUMMARY, PAGE, LOOSE = f"{REPORT}::summary", f"{REPORT}::page", f"{REPORT}::loose"


def groups_of(workspace: Workspace, identifier: str) -> dict[str, list[tuple[str, str, int, str]]]:
    """Each group of calls and uses, its edges as (here, other, line, how)."""
    found = connections(workspace, identifier)
    return {
        group.name: [(one.here, one.other, one.line, one.how) for one in group.edges]
        for group in found.groups
        if group.name in ("calls", "called by", "uses", "used by")
    }


def test_a_definition_s_calls_and_callers_come_both_ways_across_repositories(tmp_path: Path) -> None:
    workspace = billing(tmp_path)
    assert groups_of(workspace, TOTAL) == {
        "calls": [],
        "called by": [(TOTAL, SUMMARY, 5, "as order.total")],  # no class overrides it
        "uses": [],
        "used by": [],
    }
    assert groups_of(workspace, PAGE) == {
        "calls": [(PAGE, SUMMARY, 9, "as summary"), (PAGE, ORDER, 9, "as Order")],
        "called by": [],  # a test's call is the tests group's, as an import is
        "uses": [],
        "used by": [],
    }
    assert groups_of(workspace, ORDER)["used by"] == [(ORDER, SUMMARY, 4, "annotates with Order")]
    assert groups_of(workspace, ORDER)["called by"] == [(ORDER, PAGE, 9, "as Order")]
    text = render.connections(connections(workspace, TOTAL))
    assert "  called by: 1 (1 across repositories)" in text
    assert f"called by:\n  {REPORT}:5 summary, as order.total\n" in f"{text}\n"


def test_a_file_adds_up_its_definitions_calls_and_leaves_out_those_inside_it(tmp_path: Path) -> None:
    found = groups_of(billing(tmp_path), REPORT)
    assert found["calls"] == [
        (PAGE, ORDER, 9, "as Order"),
        (SUMMARY, TOTAL, 5, "as order.total"),
    ]  # page's call of summary is inside the file
    assert found["uses"] == [(SUMMARY, ORDER, 4, "annotates with Order")]
    assert found["called by"] == found["used by"] == []


def test_an_override_s_callers_are_the_calls_that_dispatch_to_what_it_overrides(tmp_path: Path) -> None:
    billing(tmp_path)
    orders = "from shared import Order\n\n\nclass Big(Order):\n    def total(self):\n        return 1\n"
    write(tmp_path / "service", {"service/orders.py": orders})
    workspace = Workspace.open(tmp_path)
    assert groups_of(workspace, f"{ORDERS}::Big.total")["called by"] == [
        (
            f"{ORDERS}::Big.total",
            SUMMARY,
            5,
            "as order.total, reaching Order.total, which it overrides",
        )
    ]


def test_a_test_file_s_override_in_another_repository_runs_only_where_a_way_leads_to_the_call(tmp_path: Path) -> None:
    """codegraph 0.5.0, adk-review's code map (amb #1214/#1215): codegraph's rule for a test file's override
    (`codegraph.model._Ways`), read across repositories. service's `summary(order: Order)` dispatches to shared's
    `Order.total`: a fake in a test no way joins to `summary` is no target of it, one in a test that hands its fake to
    `summary` is; and shared's own `self.total()` may run either, as each test reaches shared's module."""
    models = SHARED["src/shared/models.py"] + "\n    def describe(self):\n        return self.total()\n"
    repo(tmp_path, "shared", {**SHARED, "src/shared/models.py": models})
    files = service("shared-lib")
    files["pyproject.toml"] += '[tool.uv.sources]\nshared-lib = { path = "../shared", editable = true }\n'
    files["service/report.py"] = "from shared import Order\n\n\ndef summary(order: Order):\n    return order.total()\n"
    files["tests/test_fakes.py"] = (
        "from shared import Order\n\n\nclass Fake(Order):\n    def total(self):\n        return 0\n"
    )
    files["tests/test_summary.py"] = (
        "from service.report import summary\nfrom shared import Order\n\n\nclass Cheap(Order):\n"
        "    def total(self):\n        return 1\n\n\ndef test_summary():\n    summary(Cheap())\n"
    )
    repo(tmp_path, "service", files)
    index = Workspace.open(tmp_path).calls

    def called(end: str) -> set[str]:
        return {ref.user for ref in index.into.get(end, ()) if ref.kind == "call"}

    describe = "shared/src/shared/models.py::Order.describe"
    assert called("service/tests/test_fakes.py::Fake.total") == {describe}
    assert called("service/tests/test_summary.py::Cheap.total") == {describe, "service/service/report.py::summary"}


def test_a_dispatching_call_says_how_many_overrides_may_run_instead_and_nothing_where_none_may(tmp_path: Path) -> None:
    """The read-only audit of 2026-12-23, P2: every dispatching call was said to dispatch, "an override may run
    instead", whether a class overrode the method or none did: the transitive callers of four definitions gave 1,476
    steps, 517 so, none with an override (measured). Said only where an override may run, with how many: a test
    file's only where a way leads its object to the call (codegraph's `_Ways`), as the walk reads it. JSON's
    `dispatch` stays codegraph's; each step's `instead` holds the count, made as the answer is built, never as it is
    rendered (the simplify pass of 0.5.5)."""
    alone = billing(tmp_path / "alone")
    assert groups_of(alone, TOTAL)["called by"] == [(TOTAL, SUMMARY, 5, "as order.total")]
    found = callers(alone, TOTAL)
    assert found.callers[0].via[0].dispatch
    assert "dispatches" not in render.callers(found)
    root = tmp_path / "fakes"
    models = SHARED["src/shared/models.py"] + "\n    def describe(self):\n        return self.total()\n"
    repo(root, "shared", {**SHARED, "src/shared/models.py": models})
    files = service("shared-lib")
    files["pyproject.toml"] += '[tool.uv.sources]\nshared-lib = { path = "../shared", editable = true }\n'
    files["service/report.py"] = "from shared import Order\n\n\ndef summary(order: Order):\n    return order.total()\n"
    files["tests/test_fakes.py"] = (
        "from shared import Order\n\n\nclass Fake(Order):\n    def total(self):\n        return 0\n"
    )
    files["tests/test_summary.py"] = (
        "from service.report import summary\nfrom shared import Order\n\n\nclass Cheap(Order):\n"
        "    def total(self):\n        return 1\n\n\ndef test_summary():\n    summary(Cheap())\n"
    )
    repo(root, "service", files)
    workspace = Workspace.open(root)
    describe = f"{ORDER}.describe"
    assert groups_of(workspace, TOTAL)["called by"] == [
        (TOTAL, SUMMARY, 5, "as order.total, dispatches: 1 override may run instead"),
        (TOTAL, describe, 8, "as self.total, dispatches: 2 overrides may run instead"),
    ]
    found = callers(workspace, TOTAL)
    assert [one.via[0].instead for one in found.callers] == [1, 2]  # counted as the answer is built
    text = render.callers(found)
    assert f"  {SUMMARY}, 1 call away: line 5 -> {TOTAL} (as order.total, {dispatches(1)})" in text
    assert f"  {describe}, 1 call away: line 8 -> {TOTAL} (as self.total, {dispatches(2)})" in text
    assert '"instead": 2' in render.as_json(found)  # JSON holds the count


def test_calls_that_resolve_to_nothing_are_counted_never_shown(tmp_path: Path) -> None:
    """codegraph keeps a call it cannot resolve by its name as written, so `callees` is "at least": such a call is said
    in what the answer is at least of, never an edge; one named like the subject may call it."""
    workspace = billing(tmp_path)
    loose = connections(workspace, LOOSE)
    assert all(not group.edges for group in loose.groups if group.name in ("calls", "uses"))
    assert (
        Finding(
            "unresolved",
            LOOSE,
            0,
            f"1 call(s) in its code resolve to no definition, e.g. {REPORT}:13 thing.total: it may call more",
        )
        in loose.unknown
    )
    total = connections(workspace, TOTAL)
    said = f"1 call(s) named total resolve to no definition, e.g. {REPORT}:13 thing.total: any may call it"
    assert Finding("unresolved", TOTAL, 0, said) in total.unknown
    assert said in render.connections(total)


def test_a_call_the_consumer_s_own_graph_resolves_nowhere_is_the_link_s_alone(tmp_path: Path) -> None:
    """A star import of a dependency: the consumer's own graph cannot tell what it binds, so `Order()` resolves nowhere
    there; the build with the dependency resolves it, and that record replaces the consumer's, never counted twice."""
    repo(tmp_path, "shared", SHARED)
    files = service("shared-lib")
    files["pyproject.toml"] += '[tool.uv.sources]\nshared-lib = { path = "../shared", editable = true }\n'
    files["service/star.py"] = "from shared import *\n\n\ndef go():\n    return Order()\n"
    repo(tmp_path, "service", files)
    workspace = Workspace.open(tmp_path)
    star = "service/service/star.py"
    assert groups_of(workspace, ORDER)["called by"] == [(ORDER, f"{star}::go", 5, "as Order")]
    assert not [one for one in connections(workspace, star).unknown if one.kind == "unresolved"]


def test_who_calls_a_definition_directly_or_on_through_its_callers_tests_in_or_out(tmp_path: Path) -> None:
    workspace = billing(tmp_path)
    direct = callers(workspace, TOTAL)
    assert direct.callers == (
        Affected(SUMMARY, 1, (CountedStep(SUMMARY, 5, TOTAL, "order.total", "call", dispatch=True),)),
    )
    # A call no graph resolves, named like it, in a file that reaches it by imports: a lead, never a caller.
    assert direct.possible == (PossibleCall(LOOSE, 13, "thing.total", TOTAL),)
    every = callers(workspace, TOTAL, transitive=True)
    assert [(one.definition, one.hops) for one in every.callers] == [(SUMMARY, 1), (PAGE, 2)]  # nearest first
    assert every.callers[1].via[1] == CountedStep(PAGE, 9, SUMMARY, "summary", "call")
    tested = callers(workspace, TOTAL, transitive=True, tests=True)
    test_page = "service/tests/test_report.py::test_page"
    assert [(one.definition, one.hops) for one in tested.callers] == [(SUMMARY, 1), (PAGE, 2), (test_page, 3)]
    text = render.callers(tested)
    assert text.startswith(f"Who calls {TOTAL}, a definition (and who calls them, tests in): 3 caller(s), 1 possible")
    assert f"  {SUMMARY}, 1 call away: line 5 -> {TOTAL} (as order.total)" in text  # dispatching to no override
    whole = render.callers(tested, render.Page(detailed=True))
    assert f"  {test_page}, 3 calls away: {TOTAL} <- {REPORT}:5 summary (as order.total) <- " in whole
    assert f"  {REPORT}:13 loose: thing.total, may be {TOTAL}" in text


def test_a_call_of_a_subclass_runs_its_base_s_init_in_another_repository(tmp_path: Path) -> None:
    """codegraph reads a call of a class as running its `__init__`, wherever `lookup` finds it up the bases: the
    consumer's own graph cannot follow its class's base into the dependency, the workspace can."""
    repo(
        tmp_path, "shared", {**SHARED, "src/shared/models.py": "class Order:\n    def __init__(self):\n        pass\n"}
    )
    files = service("shared-lib")
    files["pyproject.toml"] += '[tool.uv.sources]\nshared-lib = { path = "../shared", editable = true }\n'
    files["service/make.py"] = "from service.orders import Big\n\n\ndef make():\n    return Big()\n"
    repo(tmp_path, "service", files)
    found = callers(Workspace.open(tmp_path), f"{ORDER}.__init__")
    make = "service/service/make.py::make"
    assert found.callers == (
        Affected(make, 1, (CountedStep(make, 5, f"{ORDER}.__init__", "Big", "call", f"{ORDERS}::Big"),)),
    )
    assert f"  {make}, 1 call away: line 5 -> {ORDER}.__init__ (as Big, calling the class Big)" in render.callers(found)


def test_a_call_through_a_type_alias_of_another_repository_s_class_is_a_call_of_it(tmp_path: Path) -> None:
    """codegraph reads `Made()` of `Made = Order` as a call of the class beside a read of the alias (the owner's
    approval of 2026-12-17): the consumer's own graph finds the class outside, `external`, and the workspace reaches
    it in the dependency, so the class's `__init__` lists the call, the read of the alias standing as the consumer's
    own."""
    repo(
        tmp_path, "shared", {**SHARED, "src/shared/models.py": "class Order:\n    def __init__(self):\n        pass\n"}
    )
    files = service("shared-lib")
    files["pyproject.toml"] += '[tool.uv.sources]\nshared-lib = { path = "../shared", editable = true }\n'
    files["service/make.py"] = "from shared import Order\n\nMade = Order\n\n\ndef make():\n    return Made()\n"
    repo(tmp_path, "service", files)
    workspace = Workspace.open(tmp_path)
    make = "service/service/make.py::make"
    found = callers(workspace, f"{ORDER}.__init__")
    assert found.callers == (Affected(make, 1, (CountedStep(make, 7, f"{ORDER}.__init__", "Made", "call", ORDER),)),)
    made = [(one.kind, one.status, one.symbol) for one in workspace.uses if one.name == "Made"]
    assert made == [("call", "local", ORDER)]


def test_a_change_to_a_definition_reaches_what_may_run_or_use_it_beside_the_files(tmp_path: Path) -> None:
    """The owner's question of 2026-12-08, "if I change this function, which parts are affected": the definitions that
    may run or use it, in its repository and in each that depends on it, with the chain to each and the tests that
    reach them, beside the answer by file, which stays as it was."""
    workspace = billing(tmp_path)
    found = impact(workspace, {"shared": ["src/shared/models.py"]}, symbols=["src/shared/models.py::Order.total"])
    assert found.symbols == (TOTAL,)
    by_repo = {one.repo: one for one in found.repos}
    shared, service_ = by_repo["shared"], by_repo["service"]
    assert shared.definitions == ()
    assert [(one.definition, one.hops) for one in service_.definitions] == [(PAGE, 2), (SUMMARY, 1)]  # by id
    assert {one.file for one in service_.files} == {"service/service/api.py", ORDERS, REPORT}  # by file, as before
    # A test that calls one, or imports its file taking one of them, or the module whole; never one taking only Big.
    assert service_.definition_tests == ("service/tests/test_report.py", "service/tests/test_shared.py")
    assert "service/tests/test_orders.py" in service_.tests
    assert shared.definition_tests == ("shared/src/shared/tests/test_inside.py", "shared/tests/test_models.py")
    assert service_.possible == (PossibleCall(LOOSE, 13, "thing.total", TOTAL),)
    text = render.impact(found)
    assert "service: now (service takes shared by editable at ../shared); 3 file(s), 4 test(s); by definition: " in text
    assert "2 definition(s), 2 test(s), 1 possible caller(s)" in text
    assert f"    {PAGE}, 2 uses away: line 9 -> {SUMMARY} (as summary)" in text  # its last step
    assert (
        f"    {PAGE}, 2 uses away: {TOTAL} <- {REPORT}:5 summary (as order.total) <- {REPORT}:9 page"
        in render.impact(found, render.Page(detailed=True))
    )


@pytest.mark.parametrize(
    ("body", "reach", "why"),
    [
        ("outer()", "now", "service takes shared by editable at ../shared"),
        ("pass", "unknown", "no chain of uses says which changed repository service takes"),
    ],
    ids=["a test calls it", "a test imports it alone"],
)
def test_a_repository_the_answer_by_definition_reaches_through_tests_alone_says_when(
    tmp_path: Path, body: str, reach: str, why: str
) -> None:
    """Review round 1 of 0.4.0, F1: a repository reached by definition through test code alone, and by no import of the
    change, read when the change reaches it from its code's chains, of which it had none, and `min()` of nothing
    raised. A test's chain says it: the service takes shared by editable, so the change reaches it now. A test that
    imports an affected definition and uses it not holds no chain (`_tests_by_definition` finds it): unknown."""
    models = "def inner():\n    return 1\n\n\ndef outer():\n    return inner()\n"
    shared = {"pyproject.toml": SHARED["pyproject.toml"], "src/shared/__init__.py": "", "src/shared/models.py": models}
    repo(tmp_path, "shared", shared)
    pyproject = '[project]\nname = "service"\ndependencies = ["shared-lib"]\n\n[tool.uv.sources]\n'
    files = {
        "pyproject.toml": pyproject + 'shared-lib = { path = "../shared", editable = true }\n',
        "tests/test_x.py": f"from shared.models import outer\n\n\ndef test_outer():\n    {body}\n",
    }
    repo(tmp_path, "service", files)
    found = impact(Workspace.open(tmp_path), {"shared": [MODELS[7:]]}, symbols=[f"{MODELS[7:]}::inner"])
    service_ = next(one for one in found.repos if one.repo == "service")
    assert (service_.reach, service_.why) == (reach, why)
    assert (service_.files, service_.definitions) == ((), ())
    assert service_.definition_tests == ("service/tests/test_x.py",)


def test_a_change_named_by_file_alone_has_no_answer_by_definition(tmp_path: Path) -> None:
    found = impact(billing(tmp_path), {"shared": ["src/shared/models.py"]})
    assert found.symbols == () and all(not (one.definitions or one.possible) for one in found.repos)
    assert "by definition" not in render.impact(found)


def test_a_named_class_counts_its_methods_and_a_call_named_like_one_elsewhere_is_counted(tmp_path: Path) -> None:
    """Naming a class says its code changed, a method's among it, as an import of the class takes its methods
    (`query._takes`). A call named like a changed definition in a file no import of the change reaches may run it too,
    an object passed in: counted in what the answer is at least of."""
    workspace = billing(tmp_path)
    repo(tmp_path, "other", {"elsewhere.py": "def far(thing):\n    return thing.total()\n"})
    workspace = Workspace.open(tmp_path)
    found = impact(workspace, {"shared": ["src/shared/models.py"]}, symbols=["src/shared/models.py::Order"])
    service_ = next(one for one in found.repos if one.repo == "service")
    assert {one.definition for one in service_.definitions} >= {SUMMARY, PAGE, f"{ORDERS}::Big"}
    said = (
        "1 more call(s) named total resolve to no definition in files the change does not reach, e.g. "
        "other/elsewhere.py:2 thing.total: an object passed in may run a changed definition there too"
    )
    assert Finding("unresolved", "other", 0, said) in found.unknown


def test_who_uses_a_definition_in_its_repository_is_what_its_graph_answers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The coordinator's word of 2026-12-08: inside a repository, take whatever the graph gives (pytest's fixtures may
    join it in the core), never a reading of this package's: since the simplify pass over 0.4.0, `uses_of`, each
    record saying how. A use the graph answers is a use, whatever reads it."""
    real = Graph.uses_of
    read = Use("service/report.py", "loose", 13, "page", "read", "local", "", "service/report.py::page")

    def uses_of(graph: Graph, target: str, *, tests: bool = False) -> tuple[Use, ...]:
        found = real(graph, target, tests=tests)
        return tuple(sorted({*found, read})) if target == "service/report.py::page" else found

    monkeypatch.setattr(Graph, "uses_of", uses_of)
    workspace = billing(tmp_path)
    assert groups_of(workspace, PAGE)["used by"] == [(PAGE, LOOSE, 13, "reads page")]
    assert callers(workspace, PAGE).callers == ()  # a read runs nothing
    found = impact(workspace, {"service": ["service/report.py"]}, symbols=["service/report.py::page"])
    assert [one.definition for one in found.repos[0].definitions] == [LOOSE]


def test_an_attribute_a_changed_method_sets_changes_with_it(tmp_path: Path) -> None:
    """codegraph keeps `self.x = ...` as the class's attribute, a definition at the line that first sets it, inside
    the method: a definition whose lines lie in a changed one changes with it, so the code that reads it is reached."""
    code = (
        "class Cart:\n    def fill(self):\n        self.items = [1]\n\n    def size(self):\n        return 0\n\n\n"
        "def count(cart: Cart):\n    return cart.items\n"
    )
    repo(tmp_path, "r", {"cart.py": code})
    found = impact(Workspace.open(tmp_path), {"r": ["cart.py"]}, symbols=["cart.py::Cart.fill"])
    assert [one.definition for one in found.repos[0].definitions] == ["r/cart.py::count"]


def fixtured(tmp_path: Path) -> Workspace:
    """A repository whose test reaches `app/db.py` only through a conftest.py fixture: it imports nothing of `app`."""
    repo(
        tmp_path,
        "r",
        {
            "app/__init__.py": "",
            "app/db.py": "def connect():\n    return 1\n",
            "conftest.py": (
                "import pytest\nfrom app.db import connect\n\n\n@pytest.fixture\ndef db():\n    return connect()\n"
            ),
            "tests/test_reads.py": "def test_reads(db):\n    assert db == 1\n",
            "tests/test_other.py": "def test_other(tmp_path):\n    assert tmp_path\n",
        },
    )
    return Workspace.open(tmp_path)


def test_a_change_reaches_a_test_through_the_conftest_fixture_it_requests(tmp_path: Path) -> None:
    """The point of fixtures as uses (0.4.0): a change to `connect`, which the conftest.py fixture `db` calls, reaches
    the test that requests `db` in impact's answer by definition, though no import of the test's reaches `app/db.py`, so
    the answer by file lists it not; a test that requests no such fixture stays out."""
    workspace = fixtured(tmp_path)
    found = impact(workspace, {"r": ["app/db.py"]}, symbols=["app/db.py::connect"])
    (held,) = found.repos
    assert "r/tests/test_reads.py" in held.definition_tests and "r/tests/test_reads.py" not in held.tests
    assert "r/tests/test_other.py" not in held.definition_tests
    assert [one.definition for one in callers(workspace, "r/conftest.py::db", tests=True).callers] == [
        "r/tests/test_reads.py::test_reads"
    ]


AGENT_PY = "r/pkg/agent.py"
RUN = f"{AGENT_PY}::Agent.run_async"
BY_ATTRIBUTE, BY_SINGLETON = "r/pkg/orch.py::Orch.by_attribute", "r/pkg/orch.py::by_singleton"


def test_a_call_through_an_attribute_or_a_module_s_object_is_a_possible_call_never_a_call_of_it(
    tmp_path: Path,
) -> None:
    """An outside report on 0.4.1: `self.writer.run_async()` and `AGENT.run_async()` reached the attribute and the
    module's object, read as calls of them, so `callers` of `Agent.run_async` neither listed them nor counted them, and
    `callees` of the calling method named the attribute. codegraph reads them now as reads of what they reach and calls
    no graph resolves: each is a possible call of the method, named like it, and counted in what `callees` is at least
    of, where nothing the code declares gives the value's class (a function's result no `return` of which gives a class
    read here; a constructor's object gives one, codegraph 0.5.0, item 1, and so does an undeclared function returning
    one, the owner's approval of 2026-12-17)."""
    code = (
        "from pkg.agent import AGENT, Agent, make\n\n\n"
        "class Orch:\n    def __init__(self):\n        self.writer = make()\n\n"
        "    def by_attribute(self):\n        self.writer.run_async()\n\n\n"
        "def by_singleton():\n    AGENT.run_async()\n"
    )
    agent = "class Agent:\n    def run_async(self):\n        pass\n\n\ndef make():\n    return MADE[-1]\n\n\n"
    agent += "MADE = [Agent()]\nAGENT = make()\n"
    files = {"pyproject.toml": '[project]\nname = "r"\n', "pkg/__init__.py": "", "pkg/agent.py": agent}
    repo(tmp_path, "r", files | {"pkg/orch.py": code})
    workspace = Workspace.open(tmp_path)
    found = callers(workspace, RUN)
    assert found.callers == ()
    assert found.possible == (
        PossibleCall(BY_ATTRIBUTE, 9, "self.writer.run_async", RUN),
        PossibleCall(BY_SINGLETON, 13, "AGENT.run_async", RUN),
    )
    singleton = callers(workspace, f"{AGENT_PY}::AGENT")
    assert singleton.callers == ()
    assert singleton.values == ()  # it reads the object to call its member: no value (review round 1 of 0.4.1)
    down = callees(workspace, BY_ATTRIBUTE)
    assert down.callees == ()
    said = (
        "1 call(s) in its code resolve to no definition, e.g. r/pkg/orch.py:9 self.writer.run_async: it may call more"
    )
    assert Finding("unresolved", BY_ATTRIBUTE, 0, said) in down.unknown


def test_a_call_on_another_repository_s_object_is_a_possible_call_of_the_method_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An outside report on 0.4.1, across repositories: `ORDER.total()` on shared's module object was, after the core's
    fix, a read of `ORDER` and the consumer's own `external` call, as its own graph found `ORDER` outside; so it was no
    possible call of `Order.total`, which `callers` lists only from calls no graph resolves. The build with shared
    resolves it as one (past the variable), and that record replaces the consumer's, as a crossing use does. Here
    `ORDER` is a function's result no `return` of which gives a class read here, so no class the code declares types
    it; a constructor's object would, across repositories too (codegraph 0.5.0, item 1: test_types.py), and so would an
    undeclared function returning one (the owner's approval of 2026-12-17). The links' cache reads that unresolved call
    back, never linking the consumer again: the read-only audit of 2026-12-23 found the cache refused at every open for
    it (the answers the same, so comparing them hid it), about 1 s of adk-spec's open."""
    made = "\n\ndef make():\n    return MADE[-1]\n\n\nMADE = [Order()]\nORDER = make()\n"
    shared = {**SHARED, "src/shared/models.py": SHARED["src/shared/models.py"] + made}
    repo(tmp_path, "shared", shared)
    files = service("shared-lib")
    files["pyproject.toml"] += '[tool.uv.sources]\nshared-lib = { path = "../shared", editable = true }\n'
    files["service/report.py"] = "from shared.models import ORDER\n\n\ndef summary():\n    return ORDER.total()\n"
    repo(tmp_path, "service", files)
    workspace = Workspace.open(tmp_path)
    summary = f"{REPORT}::summary"
    assert {(one.kind, one.status, one.symbol) for one in workspace.uses if one.path == REPORT} == {
        ("read", "local", f"{MODELS}::ORDER"),
        ("call", "unresolved", ""),
    }
    found = callers(workspace, TOTAL)
    assert found.possible == (PossibleCall(summary, 5, "ORDER.total", TOTAL),)
    assert found.callers == ()
    monkeypatch.setattr(link, "consumer_links", lambda *_args: pytest.fail("the links built again"))
    assert Workspace.open(tmp_path).uses == workspace.uses  # from the links' cache


def test_a_call_on_another_repository_s_module_object_made_by_a_constructor_reaches_its_class_s_method(
    tmp_path: Path,
) -> None:
    """codegraph 0.5.0, item 1: `ORDER = Order()` at the top of shared's module types `ORDER` across repositories,
    so `ORDER.total()` in the consumer is a caller of `Order.total`, and `ORDER` a read."""
    shared = {**SHARED, "src/shared/models.py": SHARED["src/shared/models.py"] + "\n\nORDER = Order()\n"}
    repo(tmp_path, "shared", shared)
    files = service("shared-lib")
    files["pyproject.toml"] += '[tool.uv.sources]\nshared-lib = { path = "../shared", editable = true }\n'
    files["service/report.py"] = "from shared.models import ORDER\n\n\ndef summary():\n    return ORDER.total()\n"
    repo(tmp_path, "service", files)
    workspace = Workspace.open(tmp_path)
    assert {(one.kind, one.status, one.symbol) for one in workspace.uses if one.path == REPORT} == {
        ("read", "local", f"{MODELS}::ORDER"),
        ("call", "local", TOTAL),
    }
    assert [one.definition for one in callers(workspace, TOTAL).callers] == [f"{REPORT}::summary"]


def test_a_value_passed_to_a_call_of_its_own_name_in_another_repository_stays_a_value(tmp_path: Path) -> None:
    """Review round 2 of 0.4.1, across repositories: `f(f)`, `f` shared's, is in the consumer's own graph a call and a
    read outside; the links resolve both to `f`. The call is no call written past `f`, so the read beside it is a
    value; `f.cache_clear()`'s read, whose call no graph resolves, is none."""
    code = SHARED["src/shared/models.py"] + "\n\ndef f(x=None):\n    return 1\n"
    repo(tmp_path, "shared", {**SHARED, "src/shared/models.py": code})
    files = service("shared-lib")
    files["pyproject.toml"] += '[tool.uv.sources]\nshared-lib = { path = "../shared", editable = true }\n'
    files["service/report.py"] = (
        "from shared.models import f\n\n\ndef summary():\n    return f(f)\n\n\ndef reset():\n    f.cache_clear()\n"
    )
    repo(tmp_path, "service", files)
    found = callers(Workspace.open(tmp_path), f"{MODELS}::f")
    assert [one.definition for one in found.callers] == [f"{REPORT}::summary"]
    assert [(one.user, one.line, one.name) for one in found.values] == [(f"{REPORT}::summary", 5, "f")]


def test_the_read_beside_a_call_through_a_type_alias_is_no_value_of_the_alias(tmp_path: Path) -> None:
    """Review round 1 of 0.5.3: `Made()` of `Made = Order` is a read of `Made` and a call of `Order` (codegraph 0.5.3),
    one user, line and name; the read is the call's own, so `callers` of `Made` listed it as a value, "read, not
    called", where before 0.5.3 it was a caller. A call of the same user, line and name reaching another definition
    makes the read its read half, as one resolved nowhere does; `keep`'s `[Made]` stays a value, and so does `f(f)`'s
    read, whose call reaches `f` itself."""
    files = {
        "pyproject.toml": '[project]\nname = "solo"\nversion = "1.0"\n',
        "solo/__init__.py": "",
        "solo/models.py": "class Order:\n    def __init__(self):\n        pass\n\n\nMade = Order\n\n\ndef f(x=None):\n"
        "    return 1\n",
        "solo/make.py": "from solo.models import Made, f\n\n\ndef make():\n    return Made()\n\n\n"
        "def keep():\n    return [Made]\n\n\ndef again():\n    return f(f)\n",
    }
    repo(tmp_path, "solo", files)
    workspace = Workspace.open(tmp_path)
    made = callers(workspace, "solo/solo/models.py::Made")
    assert (made.callers, [(one.user, one.line) for one in made.values]) == ((), [("solo/solo/make.py::keep", 9)])
    assert [one.definition for one in callers(workspace, "solo/solo/models.py::Order").callers] == [
        "solo/solo/make.py::make"
    ]
    assert [(one.user, one.line) for one in callers(workspace, "solo/solo/models.py::f").values] == [
        ("solo/solo/make.py::again", 13)
    ]


def test_possible_callers_inside_a_repository_are_codegraph_s_own(tmp_path: Path) -> None:
    """codegraph_rag keeps no copy of the rule (amb #1180): inside one repository, the calls it lists as possible
    callers of a definition are those its graph's `possible_callers` gives, a class's `__init__` called by the class's
    name among them."""
    files = {
        "pyproject.toml": '[project]\nname = "solo"\nversion = "1.0"\n',
        "solo/__init__.py": "",
        "solo/repo.py": "class Repo:\n    def __init__(self):\n        pass\n    def get(self):\n        pass\n",
        "solo/service.py": (
            "from solo.repo import Repo\n\n\ndef load(r):\n    return r.get()\n\n\n"
            "def make(factory):\n    return factory.Repo()\n"
        ),
        "solo/web.py": "from solo import service\n\n\ndef page(s):\n    return s.get()\n",
    }
    repo(tmp_path, "solo", files)
    workspace = Workspace.open(tmp_path)
    graph = workspace.graphs["solo"]
    for definition in ("solo/repo.py::Repo.get", "solo/repo.py::Repo.__init__"):
        listed = callers(workspace, f"solo/{definition}", tests=True).possible
        core = graph.possible_callers(definition, tests=True)
        assert core
        assert [(one.user, one.line, one.name) for one in listed] == [
            (f"solo/{one.user_id}", one.line, one.name) for one in core
        ]


def test_a_call_on_an_object_of_one_of_two_classes_is_an_ambiguous_caller_of_each_method(tmp_path: Path) -> None:
    """codegraph 0.5.0 (adk-review's ask, amb #1234): `n.send()`, `n` a parameter declared `Email` rebound to an `Sms`
    on one branch, may run either method, or an override of `Email.send` where the object is a subclass's: codegraph's
    use is ambiguous between the two and dispatches, and each method's `callers` here, the override's among them, lists
    the call by an ambiguous step, a "may" answer, with a finding that says so."""
    code = (
        "class Email:\n    def send(self):\n        pass\n\n\n"
        "class Loud(Email):\n    def send(self):\n        pass\n\n\n"
        "class Sms:\n    def send(self):\n        pass\n\n\n"
        "def notify(n: Email, flag):\n    if flag:\n        n = Sms()\n    n.send()\n"
    )
    repo(tmp_path, "r", {"pyproject.toml": '[project]\nname = "r"\n', "pkg/__init__.py": "", "pkg/n.py": code})
    workspace = Workspace.open(tmp_path)
    for method in ("r/pkg/n.py::Email.send", "r/pkg/n.py::Loud.send", "r/pkg/n.py::Sms.send"):
        found = callers(workspace, method)
        assert [(one.definition, [step.ambiguous for step in one.via]) for one in found.callers] == [
            ("r/pkg/n.py::notify", [True])
        ]
        assert [one.kind for one in found.unknown if one.kind == "ambiguous"] == ["ambiguous"]


LOCAL_CLASS = {
    "pyproject.toml": '[project]\nname = "judge"\nversion = "1"\n',
    "judge/__init__.py": "",
    "judge/config.py": (
        "def _bounded():\n    class Bounded:\n        def generate(self):\n            return self._answered()\n\n"
        "        def _answered(self):\n            return 1\n\n    return Bounded\n\n\n"
        "def model():\n    return _bounded()\n"
    ),
}
BOUNDED = "judge/judge/config.py::_bounded.<locals>.Bounded"


def test_a_class_made_in_a_function_is_asked_by_its_id_as_cpython_names_it(tmp_path: Path) -> None:
    """codegraph 0.5.0, item 5: an id holding `<locals>` (adk-review's `_bounded.<locals>.Bounded`, judge/config.py) is
    typed whole, to `callers` and `connections`, and printed as given; the marker is no word of its definition's."""
    repo(tmp_path, "judge", LOCAL_CLASS)
    workspace = Workspace.open(tmp_path)
    found = callers(workspace, f"{BOUNDED}._answered")
    assert [one.definition for one in found.callers] == [f"{BOUNDED}.generate"]
    assert f"{BOUNDED}.generate" in render.callers(found)
    assert groups_of(workspace, BOUNDED)["used by"] == [
        (BOUNDED, "judge/judge/config.py::_bounded", 9, "reads Bounded")
    ]
    assert "locals" not in workspace.words["judge"].definitions[BOUNDED]


def test_a_read_of_a_property_is_a_caller_of_its_getter_never_a_value(tmp_path: Path) -> None:
    """amb #1247, #1249 (codegraph 0.5.0, part B2): reading `c.size` runs the property's getter, so codegraph_rag's
    `callers`, which reads codegraph's walk, lists the reader as a caller, as codegraph's own `callers` does, never as
    a value read."""
    files = {
        "pyproject.toml": '[project]\nname = "solo"\nversion = "1.0"\n',
        "solo/__init__.py": "",
        "solo/lib.py": "class C:\n    @property\n    def size(self):\n        return 1\n",
        "solo/app.py": "from solo.lib import C\n\n\ndef read(c: C):\n    return c.size\n",
    }
    repo(tmp_path, "solo", files)
    answer = callers(Workspace.open(tmp_path), "solo/solo/lib.py::C.size")
    assert [(one.definition, [step.kind for step in one.via]) for one in answer.callers] == [
        ("solo/solo/app.py::read", ["call"])
    ]
    assert answer.values == ()


def test_a_with_in_a_consumer_calls_the_enter_and_exit_of_another_repository(tmp_path: Path) -> None:
    """codegraph 0.5.6: nothing said who runs an `__exit__` a change breaks."""
    editable(tmp_path)
    lock = "class Lock:\n    def __enter__(self): return self\n    def __exit__(self, *a): pass\n"
    hold = "from shared.lock import Lock\n\n\ndef hold():\n    with Lock():\n        pass\n"
    write(tmp_path, {"shared/src/shared/lock.py": lock, "service/service/held.py": hold})
    workspace = Workspace.open(tmp_path)
    ends, held = "shared/src/shared/lock.py::Lock.__exit__", "service/service/held.py::hold"
    assert [one.definition for one in callers(workspace, ends).callers] == [held]
    found = impact(workspace, {"shared": ["src/shared/lock.py"]}, symbols=["src/shared/lock.py::Lock.__exit__"])
    assert [one.definition for part in found.repos for one in part.definitions] == [held]


def test_a_with_over_another_repository_s_object_of_no_class_known_is_counted_as_its_call_is(tmp_path: Path) -> None:
    """Review round 1 of 0.5.6: the consumer's own graph keeps no record of such a `with`, which it finds outside, and
    the answer about `Lock.__exit__` said nothing of it, where `HELD.go()` was counted."""
    editable(tmp_path)
    lock = (
        "class Lock:\n    def __enter__(self): return self\n    def __exit__(self, *a): pass\n    def go(self): pass\n"
    )
    lock += "def pick(kinds): return kinds[0]()\nHELD = pick([Lock])\n"
    hold = "from shared.lock import HELD\n\n\ndef hold():\n    with HELD:\n        HELD.go()\n"
    write(tmp_path, {"shared/src/shared/lock.py": lock, "service/service/held.py": hold})
    workspace = Workspace.open(tmp_path)
    for name in ("__exit__", "go"):
        unknown = callers(workspace, f"shared/src/shared/lock.py::Lock.{name}").unknown
        assert [one.where for one in unknown if f"HELD.{name}" in one.detail] == ["service"]


def test_a_special_method_python_runs_by_itself_says_so_where_no_code_names_it(tmp_path: Path) -> None:
    """`len(shop)` runs `__len__`, and codegraph reads no such call: "0 caller(s)" read as code nothing runs."""
    shop = "class Shop:\n    def __init__(self): self.items = []\n    def __len__(self): return 0\n"
    shop += "    def __exit__(self, *a): pass\n"
    use = "from shop import Shop\n\n\ndef run():\n    return len(Shop())\n"
    repo(tmp_path, "one", {"shop.py": shop, "use.py": use})
    workspace = Workspace.open(tmp_path)

    def said(findings: tuple[Finding, ...]) -> list[str]:
        return [one.where for one in findings if one.detail.startswith("Python may run")]

    ends = "one/shop.py::Shop.__len__"
    assert said(callers(workspace, ends).unknown) == [ends]
    for read in ("Shop.__init__", "Shop.__exit__", "Shop"):
        assert said(callers(workspace, f"one/shop.py::{read}").unknown) == []
    assert "Python may run __len__ where no code names it" in render.callers(callers(workspace, ends))
    assert said(impact(workspace, {"one": ["shop.py"]}, symbols=["shop.py::Shop.__len__"]).unknown) == [ends]
