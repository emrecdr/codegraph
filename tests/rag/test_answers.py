"""The answers' shape, from the validated audit of 0.4.0 (its items A1-A6): what an answer is at least of first in every
answer, each list cut on its own and paged (`limit`, `offset`), and in `impact` the changed repository and the tests to
run first; narrowing (`max_depth`, `groups`, `within`); transitive callers nearest first, one line each, the whole chain
when detailed; `callees`, downward and across repositories; a definition read as a value, said apart from its callers;
and the command line refusing what the MCP schema refuses."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from rag_helpers import repo, text_of, write
from test_calls import LOOSE, ORDER, ORDERS, PAGE, REPORT, SUMMARY, TOTAL, billing
from test_clones import workspace as copies

from codegraph_rag import (
    Callees,
    Callers,
    ChangedFile,
    Clone,
    CloneGroup,
    Connections,
    DiffImpact,
    Duplicates,
    Edge,
    Group,
    Groups,
    Impact,
    PossibleCall,
    Reached,
    RepoImpact,
    Step,
    UseStep,
    Workspace,
    callees,
    callers,
    connections,
    context,
    duplicate_groups,
    find,
    impact,
    query,
    render,
    similar,
)
from codegraph_rag.calls import Affected, dispatches
from codegraph_rag.cli import (
    BUDGET_LEAST,
    BUDGET_MOST,
    CONTEXT_MOST,
    DONE,
    FIND_MOST,
    SIMILAR_MOST,
    USAGE,
    main,
)
from codegraph_rag.model import Finding

TEST_PAGE = "service/tests/test_report.py::test_page"
UNPARSED = (Finding("unparsed", "big", 0, "1 file(s) not parsed, e.g. m.py (syntax error at line 16)"),)


def test_copies_say_what_they_are_at_least_of_before_the_copies() -> None:
    """The audit, A1: on twelve repositories `duplicate_groups` cut 189 K characters, its not-parsed findings among
    them, as `duplicates` and `duplicate_groups` said them last."""
    many = tuple(CloneGroup("exact", 5, (f"big/m{n:04}.py::f", f"big/n{n:04}.py::f")) for n in range(965))
    text = render.bounded(render.groups(Groups(many, UNPARSED)))
    assert text.index("At least") < text.index("- exact")
    assert "m.py (syntax error at line 16)" in text
    clones = tuple(Clone(f"big/m.py::f{n}", f"big/n.py::f{n}", "exact", 1.0) for n in range(900))
    text = render.bounded(render.duplicates(Duplicates("big/m.py", 900, clones, (), UNPARSED)))
    assert text.index("At least") < text.index("- big/m.py::f0 ")


def test_each_list_is_cut_on_its_own_and_says_how_to_ask_for_the_rest() -> None:
    """The audit, A1: a long list pushed the lists after it out of an answer cut at its end; each list is cut on its
    own, the rest counted with how to page it."""
    many = tuple(
        Affected(f"r/m.py::f{n:03}", 1, (UseStep(f"r/m.py::f{n:03}", n + 1, "r/a.py::g", "g", "call"),))
        for n in range(100)
    )
    maybe = tuple(PossibleCall(f"r/p.py::h{n:02}", n + 1, "x.g", "r/a.py::g") for n in range(50))
    found = Callers("r/a.py::g", "definition", False, False, many, maybe, UNPARSED)
    text = render.callers(found, render.Page(limit=10))
    assert text.count("+90 more: ask with offset 10") == 1 and text.count("+40 more: ask with offset 10") == 1
    assert "r/p.py:1 h00: x.g, may be r/a.py::g" in text and "r/m.py::f010" not in text
    paged = render.callers(found, render.Page(limit=10, offset=95))
    assert "... 95 before these (offset 95)" in paged and "r/m.py::f095" in paged and "r/m.py::f094" not in paged


#: What every page of an answer still says it is at least of.
SAID = "m.py (syntax error at line 16)"


def _second_pages() -> dict[str, str]:
    """Each paged answer at offset 40, each list in it long enough to reach there but the at-least's, of one finding."""
    many = tuple(
        Affected(f"r/m.py::f{n:03}", 1, (UseStep(f"r/m.py::f{n:03}", n + 1, "r/a.py::g", "g", "call"),))
        for n in range(100)
    )
    long = tuple(Reached(f"r/m{n:03}.py", 1, (Step(f"r/m{n:03}.py", 1, "r/a.py"),)) for n in range(100))
    found = Impact(("r/a.py",), (RepoImpact("r", "changed", "the change is made here", long, ()),), UNPARSED)
    imports = (Group("imports", True, tuple(Edge("r/a.py", f"r/m{n:03}.py", 1) for n in range(100))),)
    clones = tuple(Clone(f"big/m.py::f{n}", f"big/n.py::f{n}", "exact", 1.0) for n in range(100))
    copied = tuple(CloneGroup("exact", 5, (f"big/m{n:04}.py::f", f"big/n{n:04}.py::f")) for n in range(100))
    changed = (
        ChangedFile("r/gone.py", "deleted", left="deleted"),
        *(ChangedFile(f"r/m{n:03}.py", "M") for n in range(9)),
    )
    page = render.Page(limit=30, offset=40)
    return {
        "callers": render.callers(Callers("r/a.py::g", "definition", False, False, many, (), UNPARSED), page),
        "callees": render.callees(Callees("r/a.py::g", "definition", False, False, many, UNPARSED), page),
        "connections": render.connections(Connections("r/a.py", "file", imports, UNPARSED), page),
        "impact": render.impact(found, page),
        "diff": render.diff(DiffImpact("r", "a" * 40, "", changed, found), page),
        "duplicates": render.duplicates(Duplicates("big/m.py", 100, clones, (), UNPARSED), page),
        "duplicate_groups": render.groups(Groups(copied, UNPARSED), page),
    }


def _part(text: str, heading: str) -> str:
    """The part of an answer under `heading`, up to the blank line that ends it."""
    return text.split(f"{heading}", 1)[1].split("\n\n", 1)[0]


@pytest.mark.parametrize(
    "answer", ["callers", "callees", "connections", "impact", "diff", "duplicates", "duplicate_groups"]
)
def test_every_page_of_an_answer_says_what_it_is_at_least_of(answer: str) -> None:
    """The principal audit of 2026-12-15, validated: one offset paged every list, the at-least's too, so a second page
    read "At least: ... / ... 1 before these (offset 40)", the findings gone; and the diff's files not followed, its own
    at-least, likewise. Where the offset passes the end of such a list, the list starts from 0 again."""
    text = _second_pages()[answer]
    at_least = _part(text, "At least")
    assert SAID in at_least and "before these" not in at_least
    if answer == "diff":
        assert _part(text, "Not followed").strip() == ":\n  r/gone.py (deleted)"


def test_a_long_at_least_list_stays_pageable() -> None:
    """Started from 0 again only where the offset passes its end: a long list of findings still pages."""
    many = tuple(
        Finding("ambiguous", f"r/m{n:03}.py", 1, "may import r/a.py, one of several answers") for n in range(50)
    )
    text = render.callees(Callees("r/a.py::g", "definition", False, False, (), many), render.Page(limit=30, offset=40))
    assert "... 40 before these (offset 40)" in text and "r/m040.py:1" in text and "r/m039.py:1" not in text


def test_impact_shows_the_changed_repository_first_then_the_soonest_and_every_test_to_run_before_a_long_list() -> None:
    """The audit, A1: by name, a consumer on a pin came before the repository the change is made in, and a long list
    of one repository pushed out another's tests to run, which the answer by file holds."""
    long = tuple(
        Reached(f"a/package/module_{n:03}.py", 2, (Step(f"a/package/module_{n:03}.py", 3, "z/core.py"),))
        for n in range(600)
    )
    a = RepoImpact("a", "on the next pin bump", "a git pin", long, ("a/tests/test_a.py",))
    m = RepoImpact("m", "now", "a folder", (), ("m/tests/test_m.py",))
    z = RepoImpact("z", "changed", "the change is made here", (), ("z/tests/test_z.py",))
    text = render.bounded(render.impact(Impact(("z/core.py",), (a, m, z), UNPARSED), render.Page(limit=1000)))
    assert text.index("\nz: changed") < text.index("\nm: now") < text.index("\na: on the next pin bump")
    assert text.index("At least") < text.index("a/tests/test_a.py") < text.index("module_000")
    assert all(test in text for test in ("a/tests/test_a.py", "m/tests/test_m.py", "z/tests/test_z.py"))
    assert text.endswith("ask a narrower question, or page it (limit, offset)")


def test_the_tests_to_run_of_a_real_change_come_before_its_lists(tmp_path: Path) -> None:
    found = impact(billing(tmp_path), {"shared": ["src/shared/models.py"]}, symbols=["src/shared/models.py::Order"])
    text = render.impact(found)
    assert text.index("Tests to run (by file") < text.index("\n  by definition, what may run")
    assert "\n  service (now):\n    service/tests/test_models.py\n" in text


def test_callers_walk_on_as_far_as_asked(tmp_path: Path) -> None:
    """The audit, A2: no answer took a depth."""
    workspace = billing(tmp_path)
    found = callers(workspace, TOTAL, tests=True, max_depth=2)
    assert [(one.definition, one.hops) for one in found.callers] == [(SUMMARY, 1), (PAGE, 2)]
    assert found.transitive and found.max_depth == 2
    assert "(and who calls them, up to 2 call(s) away, tests in)" in render.callers(found)
    with pytest.raises(ValueError, match="max_depth of 1 or more"):
        callers(workspace, TOTAL, max_depth=0)


def test_transitive_callers_come_nearest_first_one_line_each_the_whole_chain_when_detailed(tmp_path: Path) -> None:
    """The audit, A3: sorted by id, a cut of `link`'s 462 callers kept 38, 7-10 calls away, and dropped both callers
    one call away; each line repeated its whole chain (208,072 characters). The read-only audit of 2026-12-23: the
    line, `build.py::build, ...: link.py::link <- line 56`, read as the callee's; it is the caller's, said first."""
    workspace = billing(tmp_path)
    found = callers(workspace, TOTAL, transitive=True, tests=True)
    assert [(one.definition, one.hops) for one in found.callers] == [(SUMMARY, 1), (PAGE, 2), (TEST_PAGE, 3)]
    text = render.callers(found, workspace=workspace)
    assert f"\n  {TEST_PAGE}, 3 call(s) away: line 5 -> {PAGE} (as page)\n" in text
    whole = render.callers(found, render.Page(detailed=True), workspace)
    chain = f"{TOTAL} <- {REPORT}:5 summary (as order.total) <- {REPORT}:9 page (as summary)"
    assert f"\n  {TEST_PAGE}, 3 call(s) away: {chain} <- service/tests/test_report.py:5 test_page (as page)" in whole


def test_connections_answer_the_groups_asked_for_alone(tmp_path: Path) -> None:
    """The audit, A2: `connections` took an id alone."""
    workspace = billing(tmp_path)
    found = connections(workspace, ORDER, groups=["called by", "subclasses"])
    assert [group.name for group in found.groups] == ["subclasses", "called by"]
    with pytest.raises(ValueError, match=r"no group 'callers'.*called by"):
        connections(workspace, ORDER, groups=["callers"])


def test_groups_of_copies_narrow_to_those_with_a_member_in_a_place(tmp_path: Path) -> None:
    """The audit, A2: `duplicate_groups` took `tests` alone; 836 groups on four repositories."""
    workspace = copies(tmp_path)
    every = {one.members for one in duplicate_groups(workspace).groups}
    tool = {one.members for one in duplicate_groups(workspace, within="tool").groups}
    assert tool and tool < every and all(any(m.startswith("tool/") for m in members) for members in tool)
    assert {one.members for one in duplicate_groups(workspace, within="app/pkg/calc.py").groups} == {
        ("app/pkg/calc.py::bump", "app/pkg/more.py::bump_again"),
        ("app/pkg/calc.py::sum_up", "app/pkg/calc.py::total"),
    }
    with pytest.raises(ValueError, match=r"no repository, folder or file 'nosuch'.*app, tool"):
        duplicate_groups(workspace, within="nosuch")


def test_what_a_definition_calls_directly_or_on_down_across_repositories(tmp_path: Path) -> None:
    """The audit, A4: no command or tool answered "what does it call" past one step."""
    workspace = billing(tmp_path)
    direct = callees(workspace, PAGE)
    assert [(one.definition, one.hops) for one in direct.callees] == [(SUMMARY, 1), (ORDER, 1)]
    deep = callees(workspace, PAGE, transitive=True)
    assert [(one.definition, one.hops) for one in deep.callees] == [(SUMMARY, 1), (ORDER, 1), (TOTAL, 2)]
    assert deep.callees[2].via == (
        UseStep(PAGE, 9, SUMMARY, "summary", "call"),
        UseStep(SUMMARY, 5, TOTAL, "order.total", "call", dispatch=True),
    )
    text = render.callees(deep, workspace=workspace)
    assert text.startswith(f"What {PAGE}, a definition, calls (and what they call, tests left out): 3 callee(s)")
    assert f"\n  {TOTAL}, 2 call(s) away: {REPORT}:5 summary (as order.total)\n" in f"{text}\n"
    assert callees(workspace, PAGE, max_depth=1).callees == direct.callees
    said = f"1 call(s) in its code resolve to no definition, e.g. {REPORT}:13 thing.total: it may call more"
    assert Finding("unresolved", LOOSE, 0, said) in callees(workspace, LOOSE).unknown


def test_a_dispatching_call_s_callees_are_what_it_reaches_and_each_override(tmp_path: Path) -> None:
    """As `callers` reads it the other way: a call that dispatches may run each override, in another repository too."""
    billing(tmp_path)
    big = "from shared import Order\n\n\nclass Big(Order):\n    def total(self):\n        return 1\n"
    write(tmp_path / "service", {"service/orders.py": big})
    workspace = Workspace.open(tmp_path)
    found = callees(workspace, SUMMARY)
    assert [(one.definition, one.via[-1].through) for one in found.callees] == [
        (f"{ORDERS}::Big.total", TOTAL),
        (TOTAL, ""),
    ]
    text = render.callees(found, workspace=workspace)
    assert "as order.total, reaching Order.total, which it overrides" in text
    assert f"  {TOTAL}, 1 call(s) away: {REPORT}:5 summary (as order.total, {dispatches(1)})" in text


LIB = {
    "pyproject.toml": (
        '[project]\nname = "lib"\n[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'
        '[tool.hatch.build.targets.wheel]\npackages = ["lib"]\n'
    ),
    "lib/__init__.py": "",
    "lib/core.py": "def app_calls_me():\n    pass\n\n\ndef only_tests_call_me():\n    pass\n",
}
SVC = {
    "pyproject.toml": '[project]\nname = "svc"\ndependencies = ["lib"]\n[tool.uv.sources]\nlib = { path = "../lib" }\n',
    "svc/__init__.py": "",
    "svc/app.py": "from lib.core import app_calls_me\n\n\ndef run(job):\n    app_calls_me()\n    job.go()\n",
    "tests/test_app.py": (
        "from lib.core import only_tests_call_me\n\n\ndef test_x(thing):\n    only_tests_call_me()\n    thing.start()\n"
    ),
}


def test_callees_of_a_repository_or_a_folder_read_its_tests_code_only_with_tests(tmp_path: Path) -> None:
    """Review round 1 of 0.4.1: without `tests`, `callees` of a repository listed what only its tests call, and counted
    the tests' calls no graph resolves, as it read every user of its files. A definition or a file asked by name is
    read whatever it is, as asked."""
    repo(tmp_path, "lib", LIB)
    repo(tmp_path, "svc", SVC)
    workspace = Workspace.open(tmp_path)

    def asked(subject: str, *, tests: bool = False) -> tuple[list[str], list[str]]:
        found = callees(workspace, subject, tests=tests)
        unresolved = [one.detail.partition(" in its code")[0] for one in found.unknown if one.kind == "unresolved"]
        return [one.definition for one in found.callees], unresolved

    assert asked("svc") == (["lib/lib/core.py::app_calls_me"], ["1 call(s)"])  # `job.go()`
    tested = ["lib/lib/core.py::app_calls_me", "lib/lib/core.py::only_tests_call_me"]
    assert asked("svc", tests=True) == (tested, ["3 call(s)"])  # `thing.start()` and the request of `thing` too
    assert asked("svc/tests") == ([], [])
    assert asked("svc/tests/test_app.py")[0] == ["lib/lib/core.py::only_tests_call_me"]


def test_a_definition_only_the_tests_call_says_so_where_the_tests_are_left_out(tmp_path: Path) -> None:
    """The read-only audit of 2026-12-23, P2: `callers` of a function only a test calls said "0 caller(s)", read as
    code nothing runs. Where the tests were left out and call it, the answer says so, and how to ask for theirs."""
    repo(tmp_path, "lib", LIB)
    repo(tmp_path, "svc", SVC)
    workspace = Workspace.open(tmp_path)
    found = callers(workspace, "lib/lib/core.py::only_tests_call_me")
    assert (found.callers, found.test_callers) == ((), 1)
    text = render.callers(found, workspace=workspace)
    assert text.startswith("Who calls lib/lib/core.py::only_tests_call_me, a definition (directly, tests left out): ")
    assert text.endswith("\n\nNo caller outside the tests, 1 in them; ask with tests for theirs.")
    tested = callers(workspace, "lib/lib/core.py::only_tests_call_me", tests=True)
    assert [one.definition for one in tested.callers] == ["svc/tests/test_app.py::test_x"]
    assert tested.test_callers == 0 and "No caller outside" not in render.callers(tested, workspace=workspace)
    called = callers(workspace, "lib/lib/core.py::app_calls_me")
    assert called.test_callers == 0 and "No caller outside" not in render.callers(called, workspace=workspace)


def test_counts_agree_with_their_number(tmp_path: Path) -> None:
    """The read-only audit of 2026-12-23, P2: "1 repositories", "1 findings"."""
    repo(tmp_path, "lib", LIB)
    repo(tmp_path, "svc", SVC)
    repo(tmp_path, "other", {"o.py": "import lib.core\n"})  # with no dependency declared: a finding
    workspace = Workspace.open(tmp_path)
    text = render.repos(workspace)
    assert text.startswith("3 repositories in ")
    assert text.endswith("\n\n3 links cross repositories; 1 finding.")
    assert render.dependents("lib", *query.dependents(workspace, "lib")).startswith("1 repository depends on lib:")


def test_a_definition_read_as_a_value_is_said_apart_from_its_callers(tmp_path: Path) -> None:
    """The audit, A5: `records._chunk`, passed to `pool.map`, read "0 caller(s), 0 possible": 3.9% of the functions of
    twelve repositories are so."""
    code = "def chunk(x):\n    return x\n\n\ndef pooled(pool):\n    return pool.map(chunk, [1])\n"
    repo(tmp_path, "r", {"pool.py": code})
    found = callers(Workspace.open(tmp_path), "r/pool.py::chunk")
    assert found.callers == ()
    assert found.values == (UseStep("r/pool.py::pooled", 6, "r/pool.py::chunk", "chunk", "read"),)
    text = render.callers(found)
    assert text.startswith(
        "Who calls r/pool.py::chunk, a definition (directly, tests left out): 0 caller(s), 0 possible, "
        "1 read as a value"
    )
    assert "\n  r/pool.py::pooled: line 6 -> r/pool.py::chunk (reads chunk)" in text


def test_a_patch_s_target_is_said_read_and_patched_never_that_it_may_run_later(tmp_path: Path) -> None:
    """Review round 2 of 0.4.1 (its probe's seventh finding): a fixture's `mock.patch('pkg.mod.f')` was listed under
    "read as a value, not called (passed on, kept or compared: it may run later)", where a patch replaces `f`. No record
    marks a patch, so the label says each way a value is read, a patch among them."""
    files = {
        "pkg/__init__.py": "",
        "pkg/mod.py": "def f():\n    return 1\n",
        "tests/conftest.py": (
            "from unittest import mock\n\nimport pytest\n\n\n@pytest.fixture\ndef fx():\n"
            "    with mock.patch('pkg.mod.f'):\n        yield\n"
        ),
    }
    repo(tmp_path, "r", files)
    found = callers(Workspace.open(tmp_path), "r/pkg/mod.py::f", tests=True)
    assert [one.user for one in found.values] == ["r/tests/conftest.py::fx"]
    text = render.callers(found)
    assert "0 caller(s), 0 possible, 1 read as a value" in text
    assert "\nread as a value, not called (passed on, kept, compared or patched):\n  r/tests/conftest.py::fx: " in text
    assert "may run later" not in text


def test_the_read_half_of_a_call_written_past_a_definition_is_no_value(tmp_path: Path) -> None:
    """Review round 1 of 0.4.1: `f.cache_clear()` is two records of one written expression, a read of `f` and a call no
    graph resolves, and its read was said "read as a value, not called"; `Box.fromkeys()` so too, its call outside, past
    a class whose base is `dict`. A read that passes `f` on stays a value, and so does one past it with no call."""
    code = (
        "import functools\n\n\n@functools.cache\ndef f():\n    return 1\n\n\nclass Box(dict):\n    pass\n\n\n"
        "def reset():\n    f.cache_clear()\n    Box.fromkeys([1])\n\n\n"
        "def pooled(pool):\n    return pool.map(f, [1]), f.cache_info\n"
    )
    repo(tmp_path, "r", {"m.py": code})
    workspace = Workspace.open(tmp_path)
    assert [(one.user, one.name) for one in callers(workspace, "r/m.py::f").values] == [
        ("r/m.py::pooled", "f"),
        ("r/m.py::pooled", "f.cache_info"),
    ]
    assert callers(workspace, "r/m.py::Box").values == ()


def test_a_value_passed_to_a_call_of_its_own_name_stays_a_value(tmp_path: Path) -> None:
    """Review round 2 of 0.4.1 (its probe's eighth finding): in `f(f)` the read of `f` has the user, line and name of
    the call, and was taken for the read half of a call written past `f`. Only a call no graph resolves, or one outside,
    is written past what its read reaches; a call that reaches `f` is a call of it, and the read beside it a value."""
    code = "def f(x=None):\n    return 1\n\n\ndef g():\n    return f(f)\n\n\ndef h():\n    f.cache_clear()\n"
    repo(tmp_path, "r", {"m.py": code})
    found = callers(Workspace.open(tmp_path), "r/m.py::f")
    assert [one.definition for one in found.callers] == ["r/m.py::g"]
    assert [(one.user, one.line, one.name) for one in found.values] == [("r/m.py::g", 6, "f")]


@pytest.mark.parametrize(
    "args",
    [
        ["find", "x", "--limit", "0"],
        ["find", "x", "--limit", "-3"],
        ["find", "x", "--limit", "51"],
        ["context", "x", "--budget", "-5"],
        ["similar", "r/a.py::f", "--limit", "0"],
        ["callers", "r/a.py::f", "--max-depth", "0"],
        ["callees", "r/a.py::f", "--offset", "-1"],
        ["impact", "r", "a.py", "--limit", "0"],
        ["duplicate-groups", "--limit", "x"],
    ],
)
def test_the_command_line_refuses_what_the_mcp_schema_refuses(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], args: list[str]
) -> None:
    """The audit, A6: `find --limit 0` and `-3` answered "Nothing found" with exit 0; `context --budget -5` an entry."""
    with pytest.raises(SystemExit) as exc:
        main(["-C", str(tmp_path), *args])
    assert exc.value.code == USAGE and "must be" in capsys.readouterr().err


def test_the_api_refuses_a_limit_or_a_budget_below_one(tmp_path: Path) -> None:
    """The audit, A6: with a limit of 0, "Nothing found" and "match no other definition's" were false."""
    workspace = billing(tmp_path)
    with pytest.raises(ValueError, match="1 or more"):
        find(workspace, "order", limit=0)
    with pytest.raises(ValueError, match="1 or more"):
        context(workspace, "order", budget=0)
    with pytest.raises(ValueError, match="1 or more"):
        similar(workspace, ORDER, limit=0)


def test_an_empty_workspace_says_so_and_how_to_name_one(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The audit, A6: on an empty folder `findings` said "every import ... was followed"."""
    assert main(["-C", str(tmp_path), "findings"]) == DONE
    said = capsys.readouterr()
    assert "every import" not in said.out and "no repository was read" in said.out
    assert f"no git repositories below {tmp_path.resolve()}; pass -C" in said.err


def test_the_command_line_asks_each_new_question(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    billing(tmp_path)

    def run(*args: str) -> str:
        assert main(["-C", str(tmp_path), *args]) == DONE
        return capsys.readouterr().out

    assert run("callees", PAGE, "--transitive").startswith(f"What {PAGE}, a definition, calls (and what they call")
    assert "+2 more: ask with offset 1" in run("callers", TOTAL, "--transitive", "--tests", "--limit", "1")
    joined = run("connections", ORDER, "--group", "called by")
    assert "called by:" in joined and "imports" not in joined
    assert f"{TOTAL} <- {REPORT}:5 summary" in run("callers", TOTAL, "--max-depth", "2", "--detailed")
    held = json.loads(run("--json", "callees", PAGE, "--max-depth", "2"))
    assert [one["definition"] for one in held["callees"]] == [SUMMARY, ORDER, TOTAL]


def test_the_mcp_tools_take_the_narrowing_and_callees_is_a_tool(tmp_path: Path) -> None:
    pytest.importorskip("mcp")
    from codegraph_rag.mcp_server import build_server

    billing(tmp_path)
    server = build_server(tmp_path)

    async def asked() -> tuple[dict, str]:
        tools = {tool.name: tool for tool in await server.list_tools()}
        found = await server.call_tool("callees", {"id": PAGE, "transitive": True})
        return tools, text_of(found)

    tools, found = asyncio.run(asked())
    props = {name: tool.input_schema["properties"] for name, tool in tools.items()}
    assert {"max_depth", "limit", "offset", "detailed"} <= set(props["callers"]) <= set(props["callees"])
    assert {"limit", "offset", "detailed"} <= set(props["impact"])
    assert {"groups", "limit", "offset"} <= set(props["connections"])
    assert {"within", "limit", "offset"} <= set(props["duplicate_groups"])
    assert {"limit", "offset"} <= set(props["duplicates"])
    # unset, the limit is fitted to the answer (`render.fitted`), so the schema reads as `max_depth`'s: a number or none
    assert '"minimum": 1' in json.dumps(props["callers"]["limit"]) and props["callers"]["offset"]["minimum"] == 0
    assert '"minimum": 1' in json.dumps(props["callers"]["max_depth"])
    most = {name: props[name]["limit"]["maximum"] for name in ("find_code", "code_context", "similar_code")}
    assert most == {"find_code": FIND_MOST, "code_context": CONTEXT_MOST, "similar_code": SIMILAR_MOST}
    budget = props["code_context"]["budget"]
    assert (budget["minimum"], budget["maximum"]) == (BUDGET_LEAST, BUDGET_MOST)
    for name in ("callees", "duplicates", "duplicate_groups"):
        assert "at least" in (tools[name].description or "").lower(), name
    assert found.startswith(f"What {PAGE}, a definition, calls (and what they call, tests left out): 3 callee(s)")


#: The note an answer fitted at 20 lines a list holds after its first line (`render.fitted`).
CUT_TO_20 = "Each list cut to 20 lines to fit; ask with limit for more."


def long_answer(page: render.Page) -> str:
    """An answer whose lists each show `page.limit` lines of a thousand characters: past `LIMIT` at `LINES` each."""
    return "Counts first\n\nAt least: what this answer could not follow\n" + "\n".join(
        "x" * 999 for _ in range(page.limit)
    )


def test_an_answer_too_long_at_the_default_page_is_paged_lower_to_fit_and_says_so() -> None:
    """The read-only audit of 2026-12-23: the impact of a change to one of codegraph's definitions on codegraph,
    adk-spec and adk-review came to 29,154 characters at 30 lines a list (measured), and `bounded` cut adk-spec's tests
    and its answer by file whole. Asked for no limit, each list shows fewer lines (`FITS`) until the answer fits, said
    after its first line (review round 2 of 0.5.4); what it is at least of stays first after it; a limit asked is kept
    as asked."""
    fitted = render.fitted(long_answer)
    assert len(fitted) <= render.LIMIT
    assert fitted.startswith(f"Counts first\n{CUT_TO_20}\n\nAt least: what this answer could not"), fitted[:200]
    assert fitted.count("x" * 999) == 20
    asked = render.fitted(long_answer, render.LINES)
    assert asked == render.bounded(long_answer(render.Page(render.LINES))) and "Each list cut" not in asked
    short = render.fitted(lambda page: f"{page.limit} {page.offset} {page.detailed}", None, 7, True)
    assert short == f"{render.LINES} 7 True"


def test_the_note_that_lists_were_cut_follows_the_first_line_and_only_where_one_was_cut() -> None:
    """Review round 2 of 0.5.4: the note came at the answer's end, which `bounded` cuts where even the last size of
    `FITS` does not fit, so it was lost there; and it was added whenever a smaller size was tried, a list cut or not.
    It follows the first line, the counts, which `bounded` never cuts, and only where a list held more lines."""

    def wide(page: render.Page) -> str:  # past `LIMIT` at every size: lines of 5,000 characters
        return "Counts first\n\nAt least: x\n" + "\n".join("y" * 4_999 for _ in range(page.limit))

    cut = render.fitted(wide)
    assert len(cut) <= render.LIMIT and "more characters left out" in cut
    smallest = f"Each list cut to {render.FITS[-1]} lines to fit; ask with limit for more."
    assert cut.startswith(f"Counts first\n{smallest}\n\nAt least: x\n"), cut[:200]
    fixed = "Counts first\n" + "\n".join("z" * 999 for _ in range(render.LINES))  # no list: the same at every size
    assert render.fitted(lambda _page: fixed) == render.bounded(fixed)


def test_the_command_line_and_the_mcp_tools_page_lower_to_fit_unless_a_limit_is_asked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    billing(tmp_path)
    for name in ("callers", "bump"):
        monkeypatch.setattr(render, name, lambda _found, page, *_workspace: long_answer(page))
    for args in (["callers", TOTAL], ["bump", "service"]):
        assert main(["-C", str(tmp_path), *args]) == DONE
        assert capsys.readouterr().out.startswith(f"Counts first\n{CUT_TO_20}\n")
        assert main(["-C", str(tmp_path), *args, "--limit", "30"]) == DONE
        assert "Each list cut" not in capsys.readouterr().out
    pytest.importorskip("mcp")
    from codegraph_rag.mcp_server import build_server

    server = build_server(tmp_path)

    async def asked(name: str, arguments: dict[str, object]) -> tuple[str, str]:
        unset = await server.call_tool(name, arguments)
        thirty = await server.call_tool(name, {**arguments, "limit": 30})
        return text_of(unset), text_of(thirty)

    for name, arguments in (("callers", {"id": TOTAL}), ("pin_bump", {"consumer": "service"})):
        unset, thirty = asyncio.run(asked(name, arguments))
        assert unset.startswith(f"Counts first\n{CUT_TO_20}\n"), name
        assert "Each list cut" not in thirty and len(thirty) <= render.LIMIT, name
