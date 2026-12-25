"""What a change reaches, read from two graphs of a repository and the lines the change changes on each side
(`codegraph.impact`): the definitions those lines are in, who may run or use them to a depth, the tests that reach
them, and what the answer is at least of. adk-review's code map (codegraph 0.5.0, item 2, amb #1214/#1215)."""

from __future__ import annotations

import random
import time

import pytest
from conftest import graph

from codegraph import Changed, File, Graph, Impact, Override, Symbol, Touched, User, UseStep, impact
from codegraph.reach import code_lines, innermost, within

LIB = {
    "lib.py": "def f():\n    return 1\n\n\ndef g():\n    return f()\n\n\ndef h():\n    return g()\n",
    "app.py": "from lib import h\n\n\ndef run():\n    return h()\n",
    "tests/test_lib.py": "from lib import f\n\n\ndef test_f():\n    assert f() == 1\n",
}
#: `f`'s body changed: its line 2 on both sides.
F_CHANGED = {"lib.py": Changed(base=((2, 2),), head=((2, 2),))}
G_FROM_F = UseStep("lib.py::g", 6, "lib.py::f", "f", "call")
H_FROM_G = UseStep("lib.py::h", 10, "lib.py::g", "g", "call")


def changed(files: dict[str, str], head: dict[str, str | None]):
    """The graphs of `files` and of the same files after `head`, a file's text by its path, None for one deleted."""
    after = {**files, **{path: text for path, text in head.items() if text is not None}}
    return graph(files), graph({path: text for path, text in after.items() if head.get(path, "") is not None})


def test_a_changed_line_is_in_the_innermost_definition_on_its_own_side_and_outside_every_one_in_the_file() -> None:
    """codegraph_rag's mapping (`impact_of_diff`), in the core: a method, never its class, but where the line is the
    class's own; an attribute a method sets beside the method; a line outside every definition is the module's own
    code, its file. Each side read on its own graph."""
    text = 'import os\n\n\nclass C:\n    """Doc."""\n\n    def m(self):\n        self.x = 1\n        return os.sep\n'
    base, head = changed({"c.py": text}, {"c.py": text.replace("return os.sep", "return os.name")})
    found = impact(base, head, {"c.py": Changed(base=((1, 1), (5, 5)), head=((8, 9),))})
    assert found.changed == (
        Touched("base", "c.py"),
        Touched("base", "c.py::C"),
        Touched("head", "c.py::C.m"),
        Touched("head", "c.py::C.x"),
    )


def test_users_come_nearest_first_each_with_its_chain_to_the_depth_asked() -> None:
    """Who may run or use a changed definition, as the graph's `uses_of` reads it, each once by its shortest chain from
    the changed definition outward; at `depth` uses away at most. A user both sides find is listed once, the head's,
    as the code runs after the change."""
    base, head = changed(LIB, {"lib.py": LIB["lib.py"].replace("return 1", "return 2")})
    found = impact(base, head, F_CHANGED)
    assert found == Impact(
        changed=(Touched("base", "lib.py::f"), Touched("head", "lib.py::f")),
        users=(User("head", "lib.py::g", 1, (G_FROM_F,)), User("head", "lib.py::h", 2, (G_FROM_F, H_FROM_G))),
        tests=("tests/test_lib.py",),
        unresolved=(0, 0),
        cut=(0, 0),
    )
    deeper = impact(base, head, F_CHANGED, depth=3)
    assert [(one.definition, one.hops) for one in deeper.users][-1] == ("app.py::run", 3)
    assert len(deeper.users[-1].via) == 3  # each use on the way
    assert impact(base, head, F_CHANGED, depth=1).users == (User("head", "lib.py::g", 1, (G_FROM_F,)),)


def test_a_removed_definition_and_its_users_are_read_on_the_base() -> None:
    """A definition the change removes is on the base side alone, and so are its users: the head holds neither the
    definition nor the use that reached it (`keep()` now calls a name bound nowhere)."""
    files = {"lib.py": "def old():\n    return 1\n\n\ndef keep():\n    return old()\n"}
    base, head = changed(files, {"lib.py": "def keep():\n    return old()\n"})
    found = impact(base, head, {"lib.py": Changed(base=((1, 2),))})
    assert found.changed == (Touched("base", "lib.py::old"),)
    step = UseStep("lib.py::keep", 6, "lib.py::old", "old", "call")
    assert found.users == (User("base", "lib.py::keep", 1, (step,)),)


def test_tests_are_users_only_where_asked_and_listed_apart_always_source_first() -> None:
    """A test is a user only with `tests`, after the source code's users; the tests that reach a changed definition,
    by a use (through a fixture or a helper too) or an import (`tests_for`), are listed apart either way."""
    base, head = changed(LIB, {"lib.py": LIB["lib.py"].replace("return 1", "return 2")})
    left = impact(base, head, F_CHANGED)
    assert all(not one.definition.startswith("tests/") for one in left.users)
    assert left.tests == ("tests/test_lib.py",)
    found = impact(base, head, F_CHANGED, tests=True)
    assert [(one.definition, one.hops) for one in found.users] == [
        ("lib.py::g", 1),
        ("lib.py::h", 2),
        ("tests/test_lib.py::test_f", 1),
    ]
    assert found.tests == ("tests/test_lib.py",)


def test_a_test_reached_through_a_fixture_is_listed_and_one_that_imports_the_file_alone_too() -> None:
    """A conftest.py fixture that calls the changed definition takes it to each test requesting it (`used_by` with
    tests, walked through test files); a test that imports the changed file is one too (`tests_for`)."""
    files = {
        "lib.py": "def f():\n    return 1\n",
        "tests/conftest.py": "import pytest\nfrom lib import f\n\n\n@pytest.fixture\ndef value():\n    return f()\n",
        "tests/test_a.py": "def test_a(value):\n    assert value\n",
        "tests/test_b.py": "import lib\n\n\ndef test_b():\n    assert lib\n",
    }
    base, head = changed(files, {"lib.py": "def f():\n    return 2\n"})
    found = impact(base, head, {"lib.py": Changed(base=((2, 2),), head=((2, 2),))})
    assert found.users == ()
    assert found.tests == ("tests/conftest.py", "tests/test_a.py", "tests/test_b.py")


def test_the_budget_keeps_the_nearest_users_and_counts_by_depth_those_it_leaves_out() -> None:
    lib = "def f():\n    return 1\n" + "".join(f"\n\ndef g{i}():\n    return f()\n" for i in (1, 2, 3))
    app = "from lib import g1, g2, g3\n" + "".join(f"\n\ndef k{i}():\n    return g{i}()\n" for i in (1, 2, 3))
    base, head = changed({"lib.py": lib, "app.py": app}, {"lib.py": lib.replace("return 1", "return 2")})
    found = impact(base, head, {"lib.py": Changed(base=((2, 2),), head=((2, 2),))}, budget=4)
    assert [one.definition for one in found.users] == ["lib.py::g1", "lib.py::g2", "lib.py::g3", "app.py::k1"]
    assert found.cut == (0, 2)


def test_a_changed_definition_is_never_listed_as_a_user_of_another() -> None:
    after = LIB["lib.py"].replace("return 1", "return 2").replace("return f()", "return f() + 1")
    base, head = changed(LIB, {"lib.py": after})
    found = impact(base, head, {"lib.py": Changed(base=((2, 2), (6, 6)), head=((2, 2), (6, 6)))})
    assert [(one.definition, one.hops) for one in found.users] == [("lib.py::h", 1), ("app.py::run", 2)]


def test_a_class_s_definitions_inside_a_changed_one_are_walked_from_too() -> None:
    """As codegraph_rag's answer by definition walks it: an attribute a changed method sets is read by code that
    reads what the method stores (`c.ready`), though nothing calls the method."""
    lib = "class C:\n    def set(self):\n        self.ready = True\n        return 1\n"
    files = {"lib.py": lib, "read.py": "from lib import C\n\n\ndef read(c: C):\n    return c.ready\n"}
    base, head = changed(files, {"lib.py": lib.replace("return 1", "return 2")})
    found = impact(base, head, {"lib.py": Changed(base=((4, 4),), head=((4, 4),))})
    assert found.changed == (Touched("base", "lib.py::C.set"), Touched("head", "lib.py::C.set"))
    assert [(one.definition, one.via[0].used) for one in found.users] == [("read.py::read", "lib.py::C.ready")]


def test_a_moved_file_is_read_at_its_base_path_on_the_base_side() -> None:
    """`changed` names a file by its head path; `moved` (git's renames, base path to head path) says where its base
    side is. Without it, the base side of a moved file is no file the base holds, and is not read."""
    files = {"old.py": "def f():\n    return 1\n", "app.py": "from old import f\n\n\ndef run():\n    return f()\n"}
    head_files = {"old.py": None, "new.py": "def f():\n    return 2\n", "app.py": files["app.py"].replace("old", "new")}
    base, head = changed(files, head_files)
    given = {"new.py": Changed(base=((2, 2),), head=((2, 2),))}
    assert impact(base, head, given).changed == (Touched("head", "new.py::f"),)
    found = impact(base, head, given, moved={"old.py": "new.py"})
    assert found.changed == (Touched("base", "old.py::f"), Touched("head", "new.py::f"))
    assert [(one.side, one.definition) for one in found.users] == [("head", "app.py::run")]


def test_calls_no_graph_resolves_named_like_what_a_step_reached_are_counted_at_the_next() -> None:
    """The "at least" of each step: the calls no graph resolves that may run what the step before reached, as
    `possible_callers` finds them (named like it, in a file that reaches it); never one in a user's code listed
    already."""
    lib = "def f():\n    return 1\n\n\ndef g():\n    return f()\n"
    app = "import lib\n\n\ndef run(thing):\n    return thing.f()\n\n\ndef page(other):\n    return other.g()\n"
    base, head = changed({"lib.py": lib, "app.py": app}, {"lib.py": lib.replace("return 1", "return 2")})
    found = impact(base, head, {"lib.py": Changed(base=((2, 2),), head=((2, 2),))})
    assert [one.definition for one in found.users] == ["lib.py::g"]
    assert found.unresolved == (1, 1)


def test_a_line_in_a_file_that_does_not_parse_stands_for_the_file_and_every_unparsed_file_is_counted() -> None:
    """No definition of a file that does not parse is known, so its changed line is its module's code; each file not
    parsed on a side read may hold a use, so the answer is at least of them, each counted once."""
    files = {"lib.py": "def f():\n    return 1\n", "broken.py": "def (:\n"}
    base, head = changed(files, {"lib.py": "def f(:\n    return 2\n"})
    found = impact(base, head, {"lib.py": Changed(base=((2, 2),), head=((1, 2),))})
    assert found.changed == (Touched("base", "lib.py::f"), Touched("head", "lib.py"))
    assert found.unparsed == 2


def test_a_file_of_another_language_changes_no_code() -> None:
    files = {"lib.py": "def f():\n    return 1\n", "README.md": "# lib\n"}
    base, head = changed(files, {"README.md": "# lib, again\n"})
    assert impact(base, head, {"README.md": Changed(base=((1, 1),), head=((1, 1),))}).changed == ()


def test_the_answer_is_the_same_whatever_order_the_change_is_given_in() -> None:
    base, head = changed(LIB, {"lib.py": LIB["lib.py"].replace("return 1", "return 2")})
    given = {"app.py": Changed(base=((5, 5),), head=((5, 5),)), **F_CHANGED}
    assert impact(base, head, given, tests=True) == impact(base, head, dict(reversed(given.items())), tests=True)


@pytest.mark.parametrize(
    ("depth", "budget", "ranges"),
    [(0, 200, ((2, 2),)), (2, 0, ((2, 2),)), (2, 200, ((3, 2),)), (2, 200, ((0, 1),))],
)
def test_a_depth_or_a_budget_below_one_or_a_range_out_of_order_is_refused(
    depth: int, budget: int, ranges: tuple[tuple[int, int], ...]
) -> None:
    base, head = changed(LIB, {})
    with pytest.raises(ValueError, match=r"1 or more|from 1 and in order"):
        impact(base, head, {"lib.py": Changed(head=ranges)}, depth=depth, budget=budget)


def test_the_lines_of_code_leave_out_comments_and_blank_lines_outside_a_string() -> None:
    """What the core cannot tell without the text: a caller that holds it drops the lines no code is on first, as
    codegraph_rag's `impact_of_diff` does. A comment on the first two lines may be a `#!` or the file's encoding, and
    counts; a blank line in a docstring is the string's."""
    text = '#!/usr/bin/env python\n# coding: utf-8\n"""Doc.\n\nMore."""\n\n# a comment\nx = 1  # trailing\n\n'
    assert code_lines(text) == frozenset({1, 2, 3, 4, 5, 8})


def test_text_no_utf8_holds_is_every_line_of_code_as_text_that_does_not_tokenize_is() -> None:
    """The read-only audit of 2026-12-23, P2: a lone surrogate, as text decoded with `surrogateescape` holds, raised
    UnicodeEncodeError out of the tokenizer, where `extract` lists such a file unparsed: every line counts."""
    assert code_lines('x = "\ud800"\ny = 1\n') == frozenset({1, 2, 3})


def test_the_innermost_definitions_holding_lines_and_the_lines_none_holds() -> None:
    g = graph({"c.py": "class C:\n    y = 0\n\n    def m(self):\n        self.x = 1\n\n\nz = 2\n"})
    names, outside = innermost(g.symbols, [2, 3, 5, 7, 8])
    assert names == {"C.y", "C", "C.m", "C.x", "z"}
    assert outside == [7]


def test_kinds_keep_the_steps_past_the_first_to_those_uses_and_the_tests_to_every_kind() -> None:
    """adk-review's ask (amb #1230, #1234): one step of every use helps a model, a flattened second step hurts it, so
    the first step takes every kind, a changed constant's readers and a fixture's requests among them (2,398 readers
    of 957 changed constants and attributes over 308 commits), and `kinds` keeps the steps past it to calls; a test
    reaching the change through a read is still one that reaches it."""
    files = {
        "a.py": "LIMIT = 3\n\n\ndef check(n):\n    return n < LIMIT\n",
        "b.py": (
            "from a import check\n\n\ndef calls(n):\n    return check(n)\n\n\n"
            "def passes():\n    return check\n\n\ndef outer(n):\n    return calls(n)\n"
        ),
        "tests/test_a.py": "from a import check\n\n\ndef test_check():\n    assert check\n",
    }
    g = graph(files)
    change = {"a.py": Changed(((1, 1),), ((1, 1),))}
    every = impact(g, g, change)
    calls = impact(g, g, change, kinds={"call"})
    assert {(one.definition, one.hops) for one in every.users} == {
        ("a.py::check", 1),
        ("b.py::calls", 2),
        ("b.py::passes", 2),
    }
    assert [(one.definition, [step.kind for step in one.via]) for one in calls.users] == [
        ("a.py::check", ["read"]),
        ("b.py::calls", ["read", "call"]),
    ]
    assert impact(g, g, change, depth=1, kinds={"call"}).users == impact(g, g, change, depth=1).users
    assert calls.tests == every.tests == ("tests/test_a.py",)
    with pytest.raises(ValueError, match="kind"):
        impact(g, g, change, kinds={"calls"})


#: `Base.run` and two overrides of it, one in a test file that hands its fake to app.py's `go`, whose call dispatches
#: to the method; `Base.run`'s body is line 3, `Fast.run`'s line 8.
RUNS = {
    "lib.py": (
        "class Base:\n    def run(self):\n        return 1\n\n\n"
        "class Fast(Base):\n    def run(self):\n        return 2\n"
    ),
    "app.py": "from lib import Base\n\n\ndef go(b: Base):\n    return b.run()\n",
    "tests/test_lib.py": (
        "from app import go\nfrom lib import Base\n\n\nclass Fake(Base):\n    def run(self):\n        return 3\n\n\n"
        "def test_go():\n    assert go(Fake())\n"
    ),
}
FAST = Override("head", "lib.py::Base.run", "lib.py::Fast.run")
FAKE = Override("head", "lib.py::Base.run", "tests/test_lib.py::Fake.run")


def test_a_changed_method_s_overrides_are_listed_the_tests_only_where_asked() -> None:
    """adk-review's ask (amb #1247, #1249): a changed method's overrides, as `Graph.overrides` gives them, which a call
    dispatching to it may run instead, so a review sees whether each still agrees; one both sides find listed once, the
    head's, source before tests, and those in a test file only with `tests`."""
    base, head = changed(RUNS, {"lib.py": RUNS["lib.py"].replace("return 1", "return 10")})
    change = {"lib.py": Changed(((3, 3),), ((3, 3),))}
    assert impact(base, head, change).overrides == (FAST,)
    assert impact(base, head, change, tests=True).overrides == (FAST, FAKE)


def test_an_override_the_change_changes_too_is_not_listed() -> None:
    after = RUNS["lib.py"].replace("return 1", "return 10").replace("return 2", "return 20")
    base, head = changed(RUNS, {"lib.py": after})
    change = {"lib.py": Changed(((3, 3), (8, 8)), ((3, 3), (8, 8)))}
    assert impact(base, head, change, tests=True).overrides == (FAKE,)


def test_a_changed_class_line_lists_no_override_of_the_methods_inside_it() -> None:
    """Only the definitions the changed lines are in are asked, never those `within` adds: a class's decorator or
    signature changing lists no override of each of its methods."""
    base, head = changed(RUNS, {"lib.py": RUNS["lib.py"].replace("class Base:", "class Base(object):")})
    found = impact(base, head, {"lib.py": Changed(((1, 1),), ((1, 1),))}, tests=True)
    assert found.changed == (Touched("base", "lib.py::Base"), Touched("head", "lib.py::Base"))
    assert found.overrides == ()


def test_an_override_both_sides_find_is_listed_once_the_head_s_and_one_the_base_alone_finds_is_the_base_s() -> None:
    """Read where `moved` says the file was, the base's override is the head's at its head path, and listed once; an
    override the change ends (`Fast` no longer a `Base`, its class line changed alone) is the base's."""
    files = {"lib.py": RUNS["lib.py"]}
    base, head = changed(files, {"lib.py": None, "core.py": RUNS["lib.py"].replace("return 1", "return 10")})
    given = {"core.py": Changed(((3, 3),), ((3, 3),))}
    found = impact(base, head, given, moved={"lib.py": "core.py"})
    assert found.changed == (Touched("base", "lib.py::Base.run"), Touched("head", "core.py::Base.run"))
    assert found.overrides == (Override("head", "core.py::Base.run", "core.py::Fast.run"),)
    after = RUNS["lib.py"].replace("return 1", "return 10").replace("class Fast(Base):", "class Fast:")
    base, head = changed(files, {"lib.py": after})
    found = impact(base, head, {"lib.py": Changed(((3, 3), (6, 6)), ((3, 3), (6, 6)))})
    assert found.overrides == (Override("base", "lib.py::Base.run", "lib.py::Fast.run"),)


def test_a_property_s_reader_is_its_getter_s_caller_so_a_walk_of_calls_goes_on_through_it() -> None:
    """amb #1247, #1249 (part B2): a read of a property runs its getter, so with `kinds={"call"}` the walk past the
    first step goes on through it, each such step a call, as `callers` lists the read."""
    lib = "def base():\n    return 1\n\n\nclass C:\n    @property\n    def size(self):\n        return base()\n"
    app = "from lib import C\n\n\ndef read(c: C):\n    return c.size\n\n\ndef outer(c):\n    return read(c)\n"
    g = graph({"lib.py": lib, "app.py": app})
    found = impact(g, g, {"lib.py": Changed(((2, 2),), ((2, 2),))}, depth=3, kinds={"call"})
    assert [(one.definition, [step.kind for step in one.via]) for one in found.users] == [
        ("lib.py::C.size", ["call"]),
        ("app.py::read", ["call", "call"]),
        ("app.py::outer", ["call", "call", "call"]),
    ]


#: A dataclass, a plain subclass, a dataclass subclass and one with its own `__init__`, and who creates each.
MAKERS = {
    "lib.py": (
        "from dataclasses import dataclass\n\n\n@dataclass\nclass Outcome:\n    status: str\n    detail: str = ''\n\n"
        "    def __post_init__(self):\n        self.seen = True\n\n\n"
        "class Plain(Outcome):\n    pass\n\n\n@dataclass\nclass More(Outcome):\n    extra: int = 0\n\n\n"
        "class Own(Outcome):\n    def __init__(self):\n        super().__init__('own')\n"
    ),
    "app.py": (
        "from lib import More, Outcome, Own, Plain\n\n\ndef make():\n    return Outcome('t')\n\n\n"
        "def make_plain():\n    return Plain('p')\n\n\ndef make_more():\n    return More('m', extra=1)\n\n\n"
        "def make_own():\n    return Own()\n\n\ndef status(o: Outcome):\n    return o.status\n"
    ),
    "tests/test_lib.py": "from lib import Outcome\n\n\ndef test_make():\n    assert Outcome('t')\n",
}
#: `Outcome` given a required field, `code`, at line 7: `Outcome('t')` then raises TypeError (CPython 3.14).
CODED = MAKERS["lib.py"].replace("    status: str\n", "    status: str\n    code: int\n")


def creation(user: str, line: int, used: str, name: str) -> User:
    return User("head", user, 1, (UseStep(user, line, used, name, "call"),))


def test_a_changed_field_of_a_signed_class_maker_lists_who_creates_the_class_and_its_subclasses_that_take_it() -> None:
    """amb #1234 rank 4, #1247, #1249 (part B2): a field added to a dataclass breaks each call that creates it and
    passes it not (`Outcome('t')` raises TypeError once `code` is required), so `creators` lists each definition holding
    such a call, at one step, its `via` that call: of the class, of a plain subclass, which takes the dataclass's own
    `__init__`, and of a dataclass subclass whose made `__init__` takes the field; never of a subclass with an
    `__init__` of its own. Source before tests, tests only where asked. The class is not made changed, and the field's
    readers stay its own users."""
    base, head = changed(MAKERS, {"lib.py": CODED})
    found = impact(base, head, {"lib.py": Changed((), ((7, 7),))})
    assert found.changed == (Touched("head", "lib.py::Outcome.code"),)
    assert found.creators == (
        creation("app.py::make", 5, "lib.py::Outcome", "Outcome"),
        creation("app.py::make_more", 13, "lib.py::More", "More"),
        creation("app.py::make_plain", 9, "lib.py::Plain", "Plain"),
    )
    asked = impact(base, head, {"lib.py": Changed((), ((7, 7),))}, tests=True)
    assert [one.definition for one in asked.creators][-1] == "tests/test_lib.py::test_make"
    read = impact(base, head, {"lib.py": Changed(((6, 6),), ((6, 6),))})
    assert "app.py::status" in {one.definition for one in read.users}
    assert {one.side for one in read.creators} == {"head"} and len(read.creators) == 3


def test_creators_are_none_for_a_method_an_attribute_a_method_sets_or_a_class_no_rule_signs() -> None:
    """Only a field: a variable in the body of a signed dataclass, NamedTuple or pydantic model; a method of it, an
    attribute its method sets (`self.seen`), or a plain class's variable creates nothing new. A creator the change
    changes too is none, as no changed definition is a user."""
    base, head = changed(MAKERS, {"lib.py": CODED})
    assert impact(base, head, {"lib.py": Changed(((10, 10),), ((11, 11),))}).creators == ()
    plain = {"k.py": "class K:\n    x = 1\n", "use.py": "from k import K\n\n\ndef make():\n    return K()\n"}
    base, head = changed(plain, {"k.py": "class K:\n    x = 2\n"})
    assert impact(base, head, {"k.py": Changed(((2, 2),), ((2, 2),))}).creators == ()
    after = {"lib.py": CODED, "app.py": MAKERS["app.py"].replace("Outcome('t')", "Outcome('t', 1)")}
    base, head = changed(MAKERS, after)
    both = impact(base, head, {"lib.py": Changed((), ((7, 7),)), "app.py": Changed(((5, 5),), ((5, 5),))})
    assert "app.py::make" not in {one.definition for one in both.creators}


def test_creators_of_a_named_tuple_s_and_a_pydantic_model_s_field() -> None:
    files = {
        "lib.py": (
            "from typing import NamedTuple\n\nfrom pydantic import BaseModel\n\n\n"
            "class Point(NamedTuple):\n    x: int\n\n\nclass Model(BaseModel):\n    name: str\n"
        ),
        "app.py": "from lib import Model, Point\n\n\ndef make():\n    return Point(1), Model(name='m')\n",
    }
    g = graph(files)
    point = impact(g, g, {"lib.py": Changed(((7, 7),), ((7, 7),))})
    assert point.creators == (creation("app.py::make", 5, "lib.py::Point", "Point"),)
    model = impact(g, g, {"lib.py": Changed(((11, 11),), ((11, 11),))})
    assert model.creators == (creation("app.py::make", 5, "lib.py::Model", "Model"),)


def _scanned(symbols: list[Symbol], lines: list[int]) -> tuple[set[str], list[int]]:
    """`innermost`'s rule as first written, every definition asked of every line: the answer it must keep."""
    found: set[str] = set()
    outside: list[int] = []
    for line in lines:
        holding = [one.qualname for one in symbols if one.first <= line <= one.last]
        if not holding:
            outside.append(line)
        found |= {name for name in holding if not any(other.startswith(f"{name}.") for other in holding)}
    return found, outside


def _tree(pick: random.Random) -> str:
    """A module of classes with methods that set attributes, nested classes and functions, and top-level code."""
    parts = []
    for top in range(pick.randint(1, 6)):
        if pick.random() < 0.5:
            body = []
            for method in range(pick.randint(0, 3)):
                sets = "".join(f"        self.a{n} = {n}\n" for n in range(pick.randint(0, 2)))
                body.append(f"    def m{method}(self):\n{sets}        return 1\n")
            if pick.random() < 0.3:
                body.append("    class Inner:\n        y = 1\n")
            body.append("    x = 1\n")
            parts.append(f"class C{top}:\n" + "".join(body))
        elif pick.random() < 0.5:
            parts.append(f"def f{top}():\n    def inner():\n        return 1\n    return inner\n")
        else:
            parts.append(f"v{top} = {top}\nprint(v{top})\n")
    return "\n".join(parts)


def test_innermost_gives_what_a_scan_of_every_definition_gives() -> None:
    """Review round 1 of 0.5.0 (finding 1): `innermost` reads the definitions in order of their first line, each once,
    not every definition for every line; the answer stays the scan's, line for line, `outside` in the order given, a
    line given twice counted twice, as codegraph_rag's `impact_of_diff` reads it too."""
    for seed in range(60):
        pick = random.Random(seed)
        symbols = list(graph({"m.py": _tree(pick)}).symbols)
        pick.shuffle(symbols)
        top = max((one.last for one in symbols), default=1) + 3
        lines = [pick.randint(1, top) for _ in range(pick.randint(0, 40))]
        assert innermost(symbols, lines) == _scanned(symbols, lines), seed


def test_innermost_reads_a_whole_added_file_in_one_pass() -> None:
    """Review round 1 of 0.5.0 (finding 1): an added file of 18,000 lines and 6,000 definitions, its whole range
    changed, took 1.94 s in `innermost` alone, each line asked of every definition; twice as large, four times."""
    symbols = [Symbol("big.py", f"f{i}", "function", 3 * i + 1, 3 * i + 1, 3 * i + 2) for i in range(12000)]
    started = time.process_time()
    names, outside = innermost(symbols, range(1, 36001))
    assert time.process_time() - started < 5.0
    assert len(names) == 12000 and outside == list(range(3, 36001, 3))


def _scanned_within(g: Graph, ids: set[str]) -> set[str]:
    """`within`'s rule as first written, every definition of the file asked of each id: the answer it must keep."""
    found = set(ids)
    for one in ids:
        symbols = g._by_path.get(one.rpartition("::")[0], ())
        if (held := next((symbol for symbol in symbols if symbol.id == one), None)) is not None:
            found |= {other.id for other in symbols if held.first <= other.first and other.last <= held.last}
    return found


def test_within_gives_what_a_scan_of_every_definition_gives() -> None:
    """Review round 1 of 0.5.0 (finding 1): `within`, the definitions inside each changed one, reads each file's
    definitions in order of their first line, by bisection, not every one for each id; the same answer as that scan,
    a file's path among the ids kept as it is."""
    for seed in range(60):
        pick = random.Random(seed)
        g = graph({"m.py": _tree(pick), "n.py": _tree(pick)})
        ids = {one.id for one in g.symbols if pick.random() < 0.3} | {"m.py", "d/a::b.py"}
        assert within(g, ids) == _scanned_within(g, ids), seed


def test_within_reads_a_whole_added_file_in_one_pass() -> None:
    """Review round 1 of 0.5.0 (finding 1): with `innermost`'s scan gone, an added file of 6,000 definitions still took
    0.65 s at depth 1 in `within`, each changed definition asked of every definition of its file; four times as many,
    sixteen times as long."""
    symbols = tuple(Symbol("big.py", f"f{i}", "function", 3 * i + 1, 3 * i + 1, 3 * i + 2) for i in range(24000))
    g = Graph("c", (File("big.py", False, True),), symbols, (), (), ())
    started = time.process_time()
    found = within(g, (one.id for one in symbols))
    assert time.process_time() - started < 5.0
    assert len(found) == 24000


def test_a_definition_creating_two_classes_whose_fields_changed_is_listed_with_each_call() -> None:
    """Review round 1 of 0.5.0 (finding 3): `u()` creates both `A(...)` and `B(...)`, and a field of each changed; both
    calls may break, so `creators` holds one entry per definition and class created, each its own call, not the
    definition once with whichever call came first."""
    lib = (
        "from dataclasses import dataclass\n\n\n@dataclass\nclass A:\n    a: int\n\n\n"
        "@dataclass\nclass B:\n    b: int\n"
    )
    files = {"lib.py": lib, "app.py": "from lib import A, B\n\n\ndef u():\n    return A(1), B(2)\n"}
    g = graph(files)
    found = impact(g, g, {"lib.py": Changed(((6, 6), (11, 11)), ((6, 6), (11, 11)))})
    assert found.creators == (
        creation("app.py::u", 5, "lib.py::A", "A"),
        creation("app.py::u", 5, "lib.py::B", "B"),
    )


def test_a_test_file_s_override_is_listed_only_where_a_dispatching_call_may_run_it() -> None:
    """Review round 1 of 0.5.0 (finding 5): one rule for `impact` and codegraph_rag's, `dispatched`, as `callers` and
    `uses_of` read codegraph's `_Ways`: an override in a test file is listed, with `tests`, only where a call
    dispatching to the changed method may run it, one file reaching both the call's file and the fake's. `Fake`,
    handed to app.py's `go` by its own test, is; `Stub`, whose file reaches lib.py alone, never app.py, and which no
    file reaching app.py reaches, is not, as `go(b)` is never given one: codegraph_rag listed it so, core both."""
    files = {
        **RUNS,
        "tests/test_stub.py": (
            "from lib import Base\n\n\nclass Stub(Base):\n    def run(self):\n        return 4\n\n\n"
            "def test_stub():\n    assert Stub().run()\n"
        ),
    }
    base, head = changed(files, {"lib.py": files["lib.py"].replace("return 1", "return 10")})
    found = impact(base, head, {"lib.py": Changed(((3, 3),), ((3, 3),))}, tests=True)
    assert found.overrides == (FAST, FAKE)


#: Classes below a dataclass, as CPython 3.14 creates each from `X('t')`: `Plain` and `DCFirst` run `DC`'s made
#: `__init__`, `MixinFirst` runs `Mixin`'s (first in its method order), `PlainOverRoot` runs `OverRoot`'s made one,
#: which stands before `Root.__init__`.
SHAPES = (
    "from dataclasses import dataclass\n\n\nclass Mixin:\n    def __init__(self, *args, **kwargs):\n"
    "        self.mixed = True\n\n\nclass Root:\n    def __init__(self):\n        self.rooted = True\n\n\n"
    "@dataclass\nclass DC:\n    status: str\n\n\nclass Plain(DC):\n    pass\n\n\nclass MixinFirst(Mixin, DC):\n"
    "    pass\n\n\nclass DCFirst(DC, Mixin):\n    pass\n\n\n@dataclass\nclass OverRoot(Root):\n    status: str\n\n\n"
    "class PlainOverRoot(OverRoot):\n    pass\n\n\nfrom attrs import define\n\n\n"
    "@define\nclass Decorated(DC):\n    pass\n\n\nclass Outside(DC, Exception):\n    pass\n"
)
MADE = ("DC", "Plain", "MixinFirst", "DCFirst", "OverRoot", "PlainOverRoot", "Decorated", "Outside")


def test_creators_follow_the_init_cpython_runs_up_a_subclass_s_method_order() -> None:
    """Review round 1 of 0.5.0 (finding 6): a class below a dataclass passes its creation's arguments to the made
    `__init__` only where that runs, the first up its method order: a subclass whose other base defines `__init__`
    (`MixinFirst`) runs that one, and `MixinFirst('t')` runs after a required field is added (CPython 3.14), so it is
    no creator's class; one over a dataclass over a plain `__init__` (`PlainOverRoot`) runs the made one, which stands
    before it. The graph keeps no order of bases written on one line, so `DCFirst`, which CPython runs through `DC`,
    reads as `MixinFirst` does: left out, a limit named, never a guess; so is a class whose decorator may make its own
    `__init__` (attrs' `define` does) or whose base outside may define one, as delta reads them."""
    app = f"from lib import {', '.join(MADE)}\n" + "".join(f"\n\ndef make_{n}():\n    return {n}('t')\n" for n in MADE)
    head = SHAPES.replace("    status: str\n", "    status: str\n    code: int\n")
    base, after = graph({"lib.py": SHAPES, "app.py": app}), graph({"lib.py": head, "app.py": app})
    code = tuple((n + 1, n + 1) for n, line in enumerate(head.splitlines()) if line.strip() == "code: int")
    found = impact(base, after, {"lib.py": Changed((), code)})
    assert [(one.definition, one.via[0].used) for one in found.creators] == [
        ("app.py::make_DC", "lib.py::DC"),
        ("app.py::make_OverRoot", "lib.py::OverRoot"),
        ("app.py::make_Plain", "lib.py::Plain"),
        ("app.py::make_PlainOverRoot", "lib.py::PlainOverRoot"),
    ]


#: A dataclass with a ClassVar, a field `__init__` leaves out and a keyword field; a plain subclass; a pydantic model
#: with a private attribute; and who creates each, as review round 2 of 0.5.0 reported the shape.
FIELDS = {
    "m.py": (
        "from dataclasses import KW_ONLY, dataclass, field\nfrom typing import ClassVar\n\n\n@dataclass\nclass DC:\n"
        "    a: int\n    count: ClassVar[int] = 0\n    b: int = field(init=False, default=0)\n    c: int = 0\n\n\n"
        "class Plain(DC):\n    pass\n"
    ),
    "p.py": (
        "from pydantic import BaseModel, ConfigDict\n\n\nclass Model(BaseModel):\n    name: str\n    _cache: int = 0\n"
    ),
    "app.py": (
        "from m import DC, Plain\nfrom p import Model\n\n\n"
        "def make():\n    return DC(1, 2), Model(name='m', other=1)\n\n\n"
        "def make_plain():\n    return Plain(1, 2)\n"
    ),
}


def test_a_change_no_creation_passes_lists_no_creator() -> None:
    """Review round 2 of 0.5.0: a variable of a class maker's body that is no parameter of its made `__init__`, and
    leaves the parameters as they were, creates nothing new: CPython 3.14 and pydantic 2 run `DC(1)` with the
    ClassVar `count` or `b`'s `field(init=False)` default changed, and `Model(name='m')` with its private `_cache`
    changed; each listed `make()` as a creator."""
    base = graph(FIELDS)
    for path, old, new, line in (
        ("m.py", "count: ClassVar[int] = 0", "count: ClassVar[int] = 5", 8),
        ("m.py", "default=0", "default=9", 9),
        ("p.py", "_cache: int = 0", "_cache: int = 7", 6),
    ):
        head = graph({**FIELDS, path: FIELDS[path].replace(old, new)})
        assert impact(base, head, {path: Changed(((line, line),), ((line, line),))}).creators == (), old


def test_a_change_of_the_made_init_s_parameters_lists_its_creators_though_no_parameter_is_the_line_s() -> None:
    """Review round 2 of 0.5.0: a line that is no parameter may still change the made `__init__`, and the creations
    then break (CPython 3.14 and pydantic 2): `_: KW_ONLY` before `c` makes `DC(1, 2)` and `Plain(1, 2)` raise
    TypeError, and `model_config = ConfigDict(extra='forbid')` makes `Model(name='m', other=1)` raise ValidationError.
    Where its class's parameters differ between the two sides, its creators are listed, a subclass's running it too."""
    base = graph(FIELDS)
    kw = graph({**FIELDS, "m.py": FIELDS["m.py"].replace("    c: int", "    _: KW_ONLY\n    c: int")})
    found = impact(base, kw, {"m.py": Changed((), ((10, 10),))})
    assert found.changed == (Touched("head", "m.py::DC._"),)
    assert [(one.definition, one.via[0].used) for one in found.creators] == [
        ("app.py::make", "m.py::DC"),
        ("app.py::make_plain", "m.py::Plain"),
    ]
    forbid = "    model_config = ConfigDict(extra='forbid')\n    name: str\n"
    strict = graph({**FIELDS, "p.py": FIELDS["p.py"].replace("    name: str\n", forbid)})
    found = impact(base, strict, {"p.py": Changed((), ((5, 5),))})
    assert found.changed == (Touched("head", "p.py::Model.model_config"),)
    assert [(one.definition, one.via[0].used) for one in found.creators] == [("app.py::make", "p.py::Model")]


def test_a_named_tuple_s_subclass_with_its_own_init_still_runs_the_made_new() -> None:
    """Review round 3 of 0.5.0: a NamedTuple's made method is `__new__`, which runs before any `__init__`, so a
    subclass's own `__init__` stops nothing: with `y: int = 0` made `y: int`, `NTSub(1)` raises `NT.__new__() missing 1
    required positional argument: 'y'` (CPython 3.14), and its creators are listed; a subclass's own `__new__`
    (`NTNew`) runs instead of the made one, and `NTNew(1)` still runs, so it stops the walk, as before."""
    lib = (
        "from typing import NamedTuple\n\n\nclass NT(NamedTuple):\n    x: int\n    y: int = 0\n\n\n"
        "class NTSub(NT):\n    def __init__(self, *a):\n        self.inited = a\n\n\n"
        "class NTNew(NT):\n    def __new__(cls, *a):\n        return super().__new__(cls, a[0], 0)\n"
    )
    app = (
        "from m import NT, NTNew, NTSub\n\n\ndef make():\n    return NT(1, 2)\n\n\n"
        "def make_sub():\n    return NTSub(1)\n\n\ndef make_new():\n    return NTNew(1)\n"
    )
    base = graph({"m.py": lib, "app.py": app})
    head = graph({"m.py": lib.replace("    y: int = 0\n", "    y: int\n"), "app.py": app})
    found = impact(base, head, {"m.py": Changed(((6, 6),), ((6, 6),))})
    assert [(one.definition, one.via[0].used) for one in found.creators] == [
        ("app.py::make", "m.py::NT"),
        ("app.py::make_sub", "m.py::NTSub"),
    ]
