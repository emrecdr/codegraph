"""What a change does to a repository's code, read from two graphs of it (`codegraph.diff`): the definitions it removes
and adds, the uses and imports it breaks, those it leaves ambiguous, and the calls no graph resolves that may have run
what it removed. adk-review's review of a change (amb #1179-#1181, the owner's approval of 2026-12-09); the shapes
its prototype found are golden cases (tests/golden/resolution.json, `head` and `broken`)."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
import types
from collections.abc import Iterable
from pathlib import Path

import pytest
from conftest import applied, graph, write

from codegraph import BrokenImport, BrokenUse, Delta, Graph, build, diff, looks_like_test
from codegraph.extract import extract


def changed(files: dict[str, str], head: dict[str, str | None]) -> tuple[Graph, Graph]:
    """The graphs of `files` and of the same files after `head`, a file's text by its path, None for one deleted."""
    return graph(files), graph(applied(files, head))


def uses_of(delta: Delta) -> list[tuple[str, str, str, int, int, str]]:
    """Each broken use: the head's path, user and name, the base's line and the head's, and what it lost."""
    return [
        (one.head.path, one.head.user, one.head.name, one.base.line, one.head.line, one.lost)
        for one in delta.broken_uses
    ]


REPO = {"repo.py": "class Repo:\n    def get(self):\n        pass\n\n    def run(self):\n        self.get()\n"}


def test_a_graph_against_itself_changes_nothing() -> None:
    g = graph({**REPO, "b.py": "from repo import Repo\n\ndef f(r: Repo):\n    r.get()\n"})
    assert diff(g, g) == Delta()


def test_a_moved_definition_is_removed_where_it_was_and_added_where_it_went() -> None:
    """By id: a definition moved to another file is one of each (amb #1179)."""
    base, head = changed({"old.py": "def f():\n    pass\n"}, {"old.py": None, "new.py": "def f():\n    pass\n"})
    delta = diff(base, head)
    assert [one.id for one in delta.removed] == ["old.py::f"]
    assert [one.id for one in delta.added] == ["new.py::f"]


def test_uses_pair_up_by_what_they_are_in_line_order_and_one_past_the_base_s_count_pairs_with_its_last() -> None:
    """Matched by path, user, name and kind, never by line, which an edit above moves (amb #1179): two calls of a
    renamed method pair with the base's two in line order; a third, added at the head, pairs with the base's last."""
    files = {"repo.py": REPO["repo.py"] + "        self.get()\n"}
    head = {
        "repo.py": (
            "class Repo:\n    def fetch(self):\n        pass\n\n    def run(self):\n        # moved\n"
            "        self.get()\n        self.get()\n        self.get()\n"
        )
    }
    delta = diff(*changed(files, head))
    assert uses_of(delta) == [
        ("repo.py", "Repo.run", "self.get", 6, 7, "repo.py::Repo.get"),
        ("repo.py", "Repo.run", "self.get", 7, 8, "repo.py::Repo.get"),
        ("repo.py", "Repo.run", "self.get", 7, 9, "repo.py::Repo.get"),
    ]
    assert all(isinstance(one, BrokenUse) for one in delta.broken_uses)


def test_a_use_that_reaches_another_definition_still_there_is_not_broken() -> None:
    """Never guessed: where the head's use reaches a definition that exists, Python may run that one (amb #1179). The
    import that was edited with the move is another import, its base's gone with the old line: nothing broken."""
    files = {"old.py": "def f():\n    pass\n", "b.py": "from old import f\n\ndef run():\n    f()\n"}
    head = {"old.py": None, "new.py": "def f():\n    pass\n", "b.py": "from new import f\n\ndef run():\n    f()\n"}
    delta = diff(*changed(files, head))
    assert (delta.broken_uses, delta.broken_imports, delta.ambiguous) == ((), (), ())


def test_a_use_whose_definition_is_gone_too_is_no_break() -> None:
    """A base use whose user the head no longer holds ran with it: no break."""
    files = {**REPO, "b.py": "from repo import Repo\n\ndef old_user(r: Repo):\n    r.get()\n"}
    head = {"repo.py": REPO["repo.py"].replace("get", "fetch"), "b.py": "from repo import Repo\n"}
    delta = diff(*changed(files, head))
    assert uses_of(delta) == []


def test_a_module_that_may_still_bind_the_name_breaks_no_use_of_it() -> None:
    """Where the head reaches only the module the lost definition was in, the use is broken only where that module binds
    the name no way: a star import there may pass it on (from outside the repository, never read), an import there may
    bind it, and a module not parsed is not known. Each is "at least", never a break."""
    files = {"m.py": "def old():\n    pass\n", "b.py": "from m import old\n\ndef run():\n    old()\n"}
    for module in ("from fastlib import *\n", "from fastlib import old\n", "def old(:\n"):
        delta = diff(*changed(files, {"m.py": module}))
        assert (delta.broken_uses, delta.broken_imports) == ((), ()), module
    assert diff(*changed(files, {"m.py": "def old(:\n"})).removed == ()  # its definitions are not known: none removed


def test_an_import_that_does_not_run_at_the_module_s_top_binds_no_name_in_place_of_one_removed() -> None:
    """Review round 3 of 0.4.1 (its probe's fifth finding): m.py's `old` removed, an import of it under
    `TYPE_CHECKING` or in a function, or a star under `TYPE_CHECKING`, was read as binding the name, so `from m import
    old` was not broken. Neither runs as the module is imported (CPython 3.14: ImportError: cannot import name 'old'
    from 'm'); one at the top that runs still may bind it."""
    files = {"m.py": "def old():\n    pass\n", "b.py": "from m import old\n"}
    checking = "from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n"
    function = "def f():\n    from x import old\n"
    for module in (checking + "    from x import old\n", function, checking + "    from x import *\n"):
        delta = diff(*changed(files, {"m.py": module}))
        assert [(one.head.path, one.head.name, one.lost) for one in delta.broken_imports] == [
            ("b.py", "old", "m.py::old")
        ], module
    assert diff(*changed(files, {"m.py": "from x import old\n"})).broken_imports == ()


def test_a_deleted_module_breaks_an_import_of_it_from_its_package_unless_a_folder_of_its_name_may_answer() -> None:
    """`from pkg import mod`, pkg/mod.py deleted: the head reaches pkg/__init__.py alone, which binds `mod` no way, so
    Python raises ImportError (checked with CPython 3.14). A folder pkg/mod/ left, a namespace package, may answer."""
    files = {"pkg/__init__.py": "", "pkg/mod.py": "X = 1\n", "b.py": "from pkg import mod\n"}
    delta = diff(*changed(files, {"pkg/mod.py": None}))
    assert [(one.head.path, one.head.module, one.head.name, one.lost) for one in delta.broken_imports] == [
        ("b.py", "pkg", "mod", "pkg/mod.py")
    ]
    assert all(isinstance(one, BrokenImport) for one in delta.broken_imports)
    kept = diff(*changed(files, {"pkg/mod.py": None, "pkg/mod/x.py": "X = 1\n"}))
    assert kept.broken_imports == ()


def test_a_candidate_gone_is_told_though_the_head_reaches_the_one_left() -> None:
    """`n.send()` of an `Email` or an `Sms`, `Sms` gone and each branch an `Email` now: settled at the head, the use was
    read either way before, so what is gone is told apart."""
    email, sms = "class Email:\n    def send(self): pass\n", "class Sms:\n    def send(self): pass\n"
    use = "from m import Email, Sms\ndef run(k):\n    n = Email()\n    if k:\n        n = Sms()\n    n.send()\n"
    head = {"m.py": email, "use.py": use.replace("Email, Sms", "Email").replace("Sms()", "Email()")}
    delta = diff(*changed({"m.py": email + sms, "use.py": use}, head))
    assert [(one.head.name, one.head.symbol, one.lost) for one in delta.ambiguous] == [
        ("n.send", "m.py::Email.send", "m.py::Sms.send")
    ]


def test_a_use_whose_head_is_ambiguous_where_its_reach_is_gone_is_listed_apart() -> None:
    """A use that reached a definition now gone and whose head two files answer is listed apart, never broken: which
    file a run takes is not known (amb #1180)."""
    files = {"a/m.py": "def f():\n    pass\n", "a/b/c/run.py": "import m\n\ndef go():\n    m.f()\n"}
    head = {"a/m.py": "def g():\n    pass\n", "a/b/m.py": "def g():\n    pass\n"}
    delta = diff(*changed(files, head))
    assert delta.broken_uses == ()
    assert [(type(one).__name__, one.head.name, one.head.status, one.lost) for one in delta.ambiguous] == [
        ("BrokenUse", "m.f", "ambiguous", "a/m.py::f")
    ]


def test_possibly_broken_leaves_out_a_call_already_broken() -> None:
    """A call broken (its base reached the removed definition) is listed as broken alone, never as possibly broken too;
    an untyped call named like it is possibly broken."""
    files = {**REPO, "b.py": "from repo import Repo\n\ndef f(r: Repo, x):\n    r.get()\n    x.get()\n"}
    delta = diff(*changed(files, {"repo.py": REPO["repo.py"].replace("def get", "def fetch")}))
    assert {(one.head.path, one.head.name) for one in delta.broken_uses} == {("repo.py", "self.get"), ("b.py", "r.get")}
    assert [(one.path, one.name) for one in delta.possibly_broken] == [("b.py", "x.get")]


def test_a_delta_is_sorted_and_made_of_tuples() -> None:
    files = {**REPO, "b.py": "from repo import Repo\n\ndef f(r: Repo):\n    r.get()\n", "c.py": "import repo\n"}
    head = {"repo.py": REPO["repo.py"].replace("get", "fetch"), "c.py": None}
    delta = diff(*changed(files, head))
    for name in ("removed", "added", "broken_uses", "broken_imports", "possibly_broken"):
        held = getattr(delta, name)
        assert isinstance(held, tuple) and list(held) == sorted(held), name
    assert delta.broken_uses and delta.removed and delta.added


def test_diff_reads_graphs_alone_and_builds_from_facts_kept() -> None:
    """Pure: two graphs in, whatever built them; a caller's facts kept for the files a change leaves alone build the
    same head (`build`'s `extracted`), so the same delta."""
    files = {**REPO, "b.py": "from repo import Repo\n\ndef f(r: Repo):\n    r.get()\n"}
    head_files = {**files, "repo.py": REPO["repo.py"].replace("def get", "def fetch")}
    base = build(files, commit="a")
    kept = {"b.py": extract("b.py", files["b.py"])}
    assert diff(base, build(head_files, commit="b", extracted=kept)) == diff(base, build(head_files, commit="b"))


MOVED = {"svc.py": "class Service:\n    def get(self):\n        pass\n\n    def run(self):\n        self.get()\n"}


def test_a_break_inside_a_file_git_moved_is_found_through_the_moved_map_alone() -> None:
    """adk-review (amb #1182): a use in a moved file is matched under its head path, as git's rename detection gives
    it; without the map it has no counterpart, and its break goes unreported. `lost` stays the base's id."""
    head = {"svc.py": None, "service.py": MOVED["svc.py"].replace("def get", "def fetch")}
    base, after = changed(MOVED, head)
    assert diff(base, after).broken_uses == ()
    assert uses_of(diff(base, after, {"svc.py": "service.py"})) == [
        ("service.py", "Service.run", "self.get", 6, 6, "svc.py::Service.get")
    ]
    assert diff(base, after, {}) == diff(base, after)


def test_a_use_whose_definition_moved_with_its_file_is_not_broken_and_a_module_moved_is_looked_up_at_its_head_path():
    """A use reaching `old/x.py::f` whose head reaches `new/x.py::f`, which exists, is not broken (amb #1182). And the
    module a lost definition was looked up in is read at its head path: `m.old()`, m.py moved to n.py as `import n as
    m` and `old` renamed, reaches n.py alone, which binds `old` no way (CPython 3.14: AttributeError)."""
    files = {"old/x.py": "def f():\n    pass\n", "b.py": "from old.x import f\n\ndef run():\n    f()\n"}
    head = {"old/x.py": None, "new/x.py": files["old/x.py"], "b.py": "from new.x import f\n\ndef run():\n    f()\n"}
    assert diff(*changed(files, head), {"old/x.py": "new/x.py"}).broken_uses == ()
    files = {"m.py": "def old():\n    pass\n", "b.py": "import m\n\ndef run():\n    m.old()\n"}
    head = {"m.py": None, "n.py": "def new():\n    pass\n", "b.py": "import n as m\n\ndef run():\n    m.old()\n"}
    base, after = changed(files, head)
    assert diff(base, after).broken_uses == ()
    assert uses_of(diff(base, after, {"m.py": "n.py"})) == [("b.py", "run", "m.old", 4, 4, "m.py::old")]


def test_a_file_git_moved_that_one_side_lists_unparsed_removes_and_adds_none_of_its_definitions() -> None:
    """Review round 2 of 0.4.1 (its probe's fourth finding): a.py moved to c.py, which does not parse at the head, had
    `a.py::f` removed, where the same edit without the move removes nothing: a file the head lists unparsed is not
    known. Read at its head path, it removes none; and a file the base lists unparsed adds none at its head path."""
    files = {"a.py": "def f():\n    pass\n", "b.py": "from a import f\n\n\ndef run():\n    f()\n"}
    head = {"a.py": None, "c.py": "def f(:\n", "b.py": files["b.py"].replace("from a", "from c")}
    delta = diff(*changed(files, head), {"a.py": "c.py"})
    assert (delta.removed, delta.added, delta.broken_uses, delta.broken_imports) == ((), (), (), ())
    delta = diff(*changed({**files, "a.py": "def f(:\n"}, {**head, "c.py": files["a.py"]}), {"a.py": "c.py"})
    assert (delta.removed, delta.added) == ((), ())


WRITER = (
    "class Writer:\n    def run(self):\n        pass\n\n\n"
    "class A:\n    def __init__(self):\n        self.writer = Writer()\n\n"
    "    def go(self):\n        self.writer.run()\n"
)


def test_an_attribute_renamed_whose_method_is_still_called_past_it_is_a_broken_use() -> None:
    """codegraph reads a call past the definition it reaches as two records, a `read` of it and the call, resolved
    nowhere (develop's fix of calls past a definition). At the head, `writer` gone, the read is no more and the call
    stays: the base's read pairs with that call, written the same, and its break is found (CPython 3.14:
    AttributeError: 'A' object has no attribute 'writer')."""
    delta = diff(*changed({"a.py": WRITER}, {"a.py": WRITER.replace("self.writer = ", "self.out = ")}))
    assert uses_of(delta) == [("a.py", "A.go", "self.writer.run", 11, 11, "a.py::A.writer")]
    assert [(one.base.kind, one.head.kind) for one in delta.broken_uses] == [("read", "call")]


AGENT = {
    "a.py": "class Agent:\n    def run(self):\n        pass\n\n\nAGENT = Agent()\n",
    "b.py": "import a\n\n\ndef go():\n    a.AGENT.run()\n",
}


def test_a_module_variable_renamed_whose_method_is_still_called_past_it_is_a_broken_use() -> None:
    """The head's call reaches only module a.py, which binds `AGENT` no way: the base's read of it pairs with that call
    (CPython 3.14: AttributeError: module 'a' has no attribute 'AGENT')."""
    delta = diff(*changed(AGENT, {"a.py": AGENT["a.py"].replace("AGENT", "RUNNER")}))
    assert uses_of(delta) == [("b.py", "go", "a.AGENT.run", 5, 5, "a.py::AGENT")]


CACHED = {
    "a.py": "import functools\n\n\n@functools.cache\ndef f():\n    return 1\n",
    "b.py": "import a\n\n\ndef go():\n    a.f.cache_clear()\n",
}


def test_a_function_renamed_whose_attribute_is_still_called_past_it_is_a_broken_use() -> None:
    """`a.f.cache_clear()`, `f` renamed: the base's read of `f` pairs with the head's call, which reaches only a.py
    (CPython 3.14: AttributeError: module 'a' has no attribute 'f')."""
    delta = diff(*changed(CACHED, {"a.py": CACHED["a.py"].replace("def f", "def g")}))
    assert uses_of(delta) == [("b.py", "go", "a.f.cache_clear", 5, 5, "a.py::f")]


def test_a_call_past_a_definition_that_still_exists_is_not_broken_and_no_read_pairs_across_names() -> None:
    """The read pairs only with the call written the same, or past it, by the same user: where the definition is still
    there the read pairs with the head's own read, and nothing is broken; a call of another name, or another user's,
    takes no base read. The method renamed is a break of the call alone: `self.writer = Writer()` in every method that
    sets it gives the attribute its class (codegraph 0.5.0, item 1), whose `run` is gone (CPython 3.14:
    AttributeError: 'Writer' object has no attribute 'run')."""
    renamed_method = WRITER.replace("    def run(self)", "    def start(self)")
    assert uses_of(diff(*changed({"a.py": WRITER}, {"a.py": renamed_method}))) == [
        ("a.py", "A.go", "self.writer.run", 11, 11, "a.py::Writer.run")
    ]
    elsewhere = WRITER.replace("self.writer = ", "self.out = ").replace("self.writer.run()", "self.out.run()")
    assert diff(*changed({"a.py": WRITER}, {"a.py": elsewhere})).broken_uses == ()
    moved_user = WRITER.replace("self.writer = ", "self.out = ").replace("def go(self)", "def went(self)")
    assert diff(*changed({"a.py": WRITER}, {"a.py": moved_user})).broken_uses == ()


JOIN = 'from os.path import *\n\n\ndef join(a, b):\n    return a\n\n\ndef main():\n    return join("a", "b")\n'


def possibly_of(delta: Delta) -> list[tuple[str, str, str]]:
    """Each possibly broken use: its path, user and name."""
    return [(one.path, one.user, one.name) for one in delta.possibly_broken]


def test_a_name_a_star_from_outside_may_bind_is_possibly_broken_never_broken() -> None:
    """Review round 1 of 0.4.1: a star import from outside the repository may bind any name (`link._UNKNOWN`), so a
    use of a removed definition it may replace is a lead, never a break. CPython 3.14: `def join` removed, `join("a",
    "b")` runs `os.path.join`; a name `os.path` lacks raises NameError. A read, `pick = join`, is a lead too."""
    head = JOIN.replace("def join(a, b):\n    return a\n\n\n", "") + "\n\npick = join\n"
    delta = diff(*changed({"app.py": JOIN + "\n\npick = join\n"}, {"app.py": head}))
    assert [one.id for one in delta.removed] == ["app.py::join"]
    assert delta.broken_uses == ()
    assert possibly_of(delta) == [("app.py", "main", "join"), ("app.py", "pick", "join")]


def test_a_star_from_a_file_not_read_or_through_a_module_whose_star_may_bind_any_name_makes_a_lead() -> None:
    """Review round 1 of 0.4.1: a star from a file withheld or not parsed may pass on any name, and a star from a module
    here passes on what a star there bound (no literal `__all__`: every public name of its namespace, CPython 3.14)."""
    files = {"pkg/__init__.py": "", "pkg/c.py": "X = 1\n", "pkg/app.py": "from .c import *\n\n\ndef foo():\n    pass\n"}
    files["pkg/app.py"] += "\n\ndef main():\n    foo()\n"
    head = {"pkg/app.py": files["pkg/app.py"].replace("def foo():\n    pass\n\n\n", "")}
    after = {**files, **head}
    base = build(files, commit="a", unread={"pkg/c.py": "withheld"})
    delta = diff(base, build(after, commit="b", unread={"pkg/c.py": "withheld"}))
    assert (delta.broken_uses, possibly_of(delta)) == ((), [("pkg/app.py", "main", "foo")])
    through = {"pkg/c.py": "from os.path import *\n"}
    delta = diff(*changed({**files, **through}, {**head, **through}))
    assert (delta.broken_uses, possibly_of(delta)) == ((), [("pkg/app.py", "main", "foo")])


STARRED = {
    "a.py": (
        "from os.path import *\n\n\nclass C:\n    def go(self):\n        pass\n\n    def run(self):\n"
        "        return self.go()\n\n\nclass Box:\n    @staticmethod\n    def make():\n        pass\n\n\n"
        "def main():\n    return Box.make()\n"
    )
}


def test_a_star_binds_no_member_of_an_object_so_a_method_lost_under_it_stays_broken() -> None:
    """Review round 2 of 0.4.1 (its probe's second finding): `self.go()`, `go` renamed under `from os.path import *`,
    was a lead, though a star binds names at the module's top alone and never an object's attribute (CPython 3.14:
    AttributeError, as without the star). `Box.make()`, `Box` renamed, stays a lead: its written name starts with the
    module's top name the star may bind (NameError where `os.path` lacks `Box`)."""
    head = {"a.py": STARRED["a.py"].replace("def go", "def went")}
    delta = diff(*changed(STARRED, head))
    assert [(one.head.name, one.lost) for one in delta.broken_uses] == [("self.go", "a.py::C.go")]
    assert possibly_of(delta) == []
    head = {"a.py": STARRED["a.py"].replace("class Box", "class Crate")}
    delta = diff(*changed(STARRED, head))
    assert (delta.broken_uses, possibly_of(delta)) == ((), [("a.py", "main", "Box.make")])


def test_a_star_from_a_module_here_that_binds_no_such_name_or_one_that_never_runs_still_breaks() -> None:
    """Never picked the other way: a star from a module read here that binds no such name, or one under
    `TYPE_CHECKING`, which never runs, leaves the name bound no way, and Python raises NameError (CPython 3.14)."""
    files = {"pkg/__init__.py": "", "pkg/c.py": "def other():\n    pass\n"}
    never_runs = "from typing import TYPE_CHECKING\n\nif TYPE_CHECKING:\n    from os.path import *\n"
    for star in ("from .c import *\n", never_runs):
        app = star + "\n\ndef foo():\n    pass\n\n\ndef main():\n    foo()\n"
        delta = diff(*changed({**files, "pkg/app.py": app}, {"pkg/app.py": app.replace("def foo():\n    pass\n", "")}))
        assert [(one.head.name, one.lost) for one in delta.broken_uses] == [("foo", "pkg/app.py::foo")], star


LENIENT = {
    "pkg/__init__.py": "",
    "pkg/lib.py": "def old():\n    pass\n",
    "tests/test_a.py": (
        "from unittest import mock\n\n\n"
        "def test_a():\n    with mock.patch('pkg.lib.old', create=True):\n        pass\n\n\n"
        "def test_b(monkeypatch):\n    monkeypatch.setattr('pkg.lib.old', 1, raising=False)\n"
    ),
}


def test_a_patch_told_to_create_or_not_to_raise_is_not_broken_where_its_target_is_renamed() -> None:
    """Review round 1 of 0.4.1, the probe's second finding: `create=True` and `raising=False` let a missing target be,
    and each patch runs (pytest 9.2, CPython 3.14); without them each raises AttributeError, a broken use."""
    head = {"pkg/lib.py": "def new():\n    pass\n"}
    assert diff(*changed(LENIENT, head)).broken_uses == ()
    strict = {"tests/test_a.py": LENIENT["tests/test_a.py"].replace(", create=True", "").replace(", raising=False", "")}
    broken = diff(*changed({**LENIENT, **strict}, head)).broken_uses
    assert [(one.head.user, one.head.name, one.lost) for one in broken] == [
        ("test_a", "pkg.lib.old", "pkg/lib.py::old"),
        ("test_b", "pkg.lib.old", "pkg/lib.py::old"),
    ]


#: Each way to ask for a name by a string, and whether it breaks once the name is gone: Python answers `hasattr` False
#: and gives `getattr`'s default, and raises AttributeError for any other, and where the owner itself is gone.
ASKED = {
    "hasattr(lib, 'old')": False,
    "getattr(lib, 'old', None)": False,
    "hasattr(repo, 'old')": False,
    "hasattr(ENGINE, 'old')": False,
    "getattr(lib, 'old')": True,
    "getattr(lib, 'old')()": True,
    "getattr(repo, 'old')()": True,
    "hasattr(lib.old, 'name')": True,
    "getattr(lib.old, 'name', None)": True,
}


@pytest.mark.parametrize(("asked", "breaks"), ASKED.items(), ids=ASKED)
def test_a_name_asked_for_by_a_string_breaks_only_where_python_raises(asked: str, breaks: bool) -> None:
    """`if hasattr(lib, "old")` was named a broken use once `old` was gone, which adk-review said as a major ("this
    code fails when it runs"), where it is the code that expects it (amb #1583, #1585)."""
    lib = "class Repo:\n    def old(self): return 1\ndef old(): return 1\n"
    use = f"import lib\nENGINE = lib.Repo()\ndef run():\n    repo = lib.Repo()\n    return {asked}\n"
    gone = "class Repo:\n    pass\n"
    ran: list[str] = []
    for text in (lib, gone):
        module = types.ModuleType("lib")
        exec(text, module.__dict__)
        held: dict = {"lib": module}
        exec(use.replace("import lib\n", ""), held)
        try:
            held["run"]()
        except AttributeError as exc:
            ran.append(type(exc).__name__)
    assert ran == (["AttributeError"] if breaks else [])
    delta = diff(*changed({"lib.py": lib, "use.py": use}, {"lib.py": gone}))
    assert [one[:2] for one in uses_of(delta)] == ([("use.py", "run")] if breaks else [])


@pytest.mark.parametrize("asked", ["hasattr({0}, 'old')", "getattr({0}, 'old', None)"], ids=["hasattr", "getattr"])
@pytest.mark.parametrize("held", ["mod", "load()", "local"])
def test_a_name_asked_of_a_module_an_object_holds_breaks_nothing_once_it_is_gone(asked: str, held: str) -> None:
    """A fixture's module and one a function returns, asked as a module an import binds is: each was named broken (a
    finding the reviews of 0.5.6 held back as older than the change). Read or called, it still is."""
    files = {
        "lib.py": "def old(): pass\n",
        "conftest.py": "import importlib\nimport pytest\n@pytest.fixture\ndef mod():\n"
        "    return importlib.import_module('lib')\n",
        "test_a.py": "import importlib\ndef load(): return importlib.import_module('lib')\n"
        f"def test_a(mod):\n    local = load()\n    {asked.format(held)}\n    {held}.old\n    {held}.old()\n",
    }
    delta = diff(*changed(files, {"lib.py": "def new(): pass\n"}))
    assert [one.head.line for one in delta.broken_uses] == [6, 7]


#: core.py's `old`, passed on by mid.py to use.py, and by use.py to far.py.
PASSED = {
    "core.py": "def old(): pass\ndef kept(): pass\n",
    "mid.py": "from core import kept, old\n",
    "use.py": "from mid import old\n",
    "far.py": "from use import old as older\n",
    "last.py": "from far import older\n",
}
#: The files before a change, the change, and each import it breaks: its file, its name and what the change took. Each
#: file named, and no other, raises ImportError under CPython 3.14 once the change is made.
BEHIND: dict[str, tuple[dict[str, str], dict[str, str | None], list[tuple[str, str, str]]]] = {
    "the module that passes it on is gone": (
        PASSED,
        {"mid.py": None},
        [("far.py", "old", "mid.py"), ("last.py", "older", "mid.py"), ("use.py", "old", "mid.py")],
    ),
    "the name is gone where it was defined": (
        PASSED,
        {"core.py": "def kept(): pass\n"},
        [
            ("far.py", "old", "core.py::old"),
            ("last.py", "older", "core.py::old"),
            ("mid.py", "old", "core.py::old"),
            ("use.py", "old", "core.py::old"),
        ],
    ),
    "a package passes it on": (
        {
            "pkg/__init__.py": "from .core import old\n",
            "pkg/core.py": PASSED["core.py"],
            "use.py": "from pkg import old\n",
        },
        {"pkg/core.py": "def kept(): pass\n"},
        [("pkg/__init__.py", "old", "pkg/core.py::old"), ("use.py", "old", "pkg/core.py::old")],
    ),
    "a star import passes it on": (
        {**PASSED, "mid.py": "from core import *\n", "far.py": "", "last.py": ""},
        {"core.py": None},
        [("mid.py", "*", "core.py"), ("use.py", "old", "core.py::old")],
    ),
    "the module that passes it on defines it now": (
        PASSED,
        {"core.py": "def kept(): pass\n", "mid.py": "from core import kept\ndef old(): pass\n"},
        [],
    ),
    "the module that passes it on takes it from another": (
        {**PASSED, "new.py": "def old(): pass\n"},
        {"core.py": "def kept(): pass\n", "mid.py": "from new import old\n"},
        [],
    ),
    "a function's own import of the name binds it for no importer": (
        {
            **PASSED,
            "mid.py": "from core import old\ndef run():\n    from new import old\n    return old\n",
            "new.py": "def old(): pass\n",
        },
        {"core.py": "def kept(): pass\n"},
        [
            ("far.py", "old", "core.py::old"),
            ("last.py", "older", "core.py::old"),
            ("mid.py", "old", "core.py::old"),
            ("use.py", "old", "core.py::old"),
        ],
    ),
    "a package takes the module's place": (
        PASSED,
        {"mid.py": None, "mid/__init__.py": PASSED["mid.py"]},
        [],
    ),
    "a package that takes the module's place passes it on no more": (
        PASSED,
        {"mid.py": None, "mid/__init__.py": "from core import kept\n"},
        [("far.py", "old", "mid.py"), ("last.py", "older", "mid.py"), ("use.py", "old", "mid.py")],
    ),
    "the module that passes it on drops it too": (
        PASSED,
        {"core.py": "def kept(): pass\n", "mid.py": "from core import kept\n"},
        [("far.py", "old", "core.py::old"), ("last.py", "older", "core.py::old"), ("use.py", "old", "core.py::old")],
    ),
    "a package that passes it on drops it too": (
        {
            "pkg/__init__.py": "from .core import kept, old\n",
            "pkg/core.py": PASSED["core.py"],
            "use.py": "from pkg import old\n",
            "other.py": "from pkg import kept\n",
        },
        {"pkg/core.py": "def kept(): pass\n", "pkg/__init__.py": "from .core import kept\n"},
        [("use.py", "old", "pkg/core.py::old")],
    ),
    "the name is gone where a star import took it from": (
        {**PASSED, "mid.py": "from core import *\n"},
        {"core.py": "def kept(): pass\n"},
        [("far.py", "old", "core.py::old"), ("last.py", "older", "core.py::old"), ("use.py", "old", "core.py::old")],
    ),
    "a package's own submodule is gone": (
        {
            "pkg/__init__.py": "from . import sub\n",
            "pkg/sub.py": "",
            "use.py": "from pkg import sub\n",
            "far.py": "from use import sub\n",
        },
        {"pkg/sub.py": None},
        [("far.py", "sub", "pkg/sub.py"), ("pkg/__init__.py", "sub", "pkg/sub.py"), ("use.py", "sub", "pkg/sub.py")],
    ),
}


@pytest.mark.parametrize(("files", "head", "broken"), BEHIND.values(), ids=BEHIND)
def test_an_import_of_a_name_another_module_passes_on_breaks_with_what_it_rests_on(
    files: dict[str, str], head: dict[str, str | None], broken: list[tuple[str, str, str]], tmp_path: Path
) -> None:
    """adk-review's planted changes (amb #1589): jinja2's `ext.py` takes `concat` from `runtime.py`, which only passes
    it on; `runtime.py` removed, that import went unnamed, and so did each behind a name its source lost."""
    held = applied(files, head)
    write(tmp_path, held)
    names = {path: path.removesuffix(".py").removesuffix("/__init__").replace("/", ".") for path in held}
    code = "import importlib, sys\nfor name in sys.argv[1:]:\n    try: importlib.import_module(name)\n"
    code += "    except ImportError: print(name)\n"
    ran = subprocess.run(
        [sys.executable, "-B", "-c", code, *names.values()], cwd=tmp_path, capture_output=True, text=True, check=True
    )
    assert set(ran.stdout.split()) == {names[path] for path, _name, _lost in broken}
    found = diff(*changed(files, head))
    assert [(one.head.path, one.head.name, one.lost) for one in found.broken_imports] == broken
    assert (found.ambiguous, found.missing_imports) == ((), ())


#: A module that defines `old` and `kept`, and one that lost `old`, read as a file and as a package.
WHOLE, LESS = "def old(): pass\ndef kept(): pass\n", "def kept(): pass\n"
GUARDED = "try:\n    from ._speed import {0}\nexcept ImportError:\n    pass\n"
SPEED = {"pkg/_speed.py": "def fast(): pass\ndef mod(): pass\ndef util(): pass\n"}


@pytest.mark.parametrize(
    ("files", "use"),
    [
        ({"pkg/__init__.py": GUARDED.format("*"), "pkg/other.py": ""}, "from pkg import other"),
        ({"pkg/__init__.py": GUARDED.format("*"), "pkg/folder/a.py": ""}, "from pkg import folder"),
        ({"pkg/__init__.py": GUARDED.format("util"), "pkg/util.py": ""}, "from pkg import util"),
        ({"pkg/__init__.py": "", "pkg/mod.py": GUARDED.format("*")}, "from pkg import mod"),
        ({"pkg/__init__.py": "", "pkg/mod.py": GUARDED.format("mod")}, "from pkg import mod"),
        ({"pkg/__init__.py": "for each in [1]: pass\n" + GUARDED.format("*")}, "from pkg import each"),
        ({"pkg/__init__.py": GUARDED.format("*")}, "from pkg import __name__"),
    ],
    ids=[
        "a submodule beside a star",
        "a folder beside a star",
        "a submodule of the name",
        "a submodule that holds a star",
        "a submodule that guards its own name",
        "a loop's name",
        "a module's own name",
    ],
)
def test_an_import_that_never_rested_on_a_guarded_import_is_not_broken_with_it(
    files: dict[str, str], use: str, tmp_path: Path
) -> None:
    """Review round 1 of 0.5.7: each was named broken once `_speed.py` was gone, though CPython 3.14 runs it. Python
    tries a package's submodule once the package binds no such name, and asks a submodule for nothing; and a star
    brought neither a loop's name nor `__name__`. A name the star did bring is broken."""
    files = {**SPEED, **files, "use.py": f"{use}\n"}
    write(tmp_path, applied(files, {"pkg/_speed.py": None}))
    subprocess.run([sys.executable, "-B", "-c", "import use"], cwd=tmp_path, check=True)
    holds = next(path for path, text in files.items() if "_speed" in text)
    files["fast.py"] = f"from {holds.removesuffix('.py').removesuffix('/__init__').replace('/', '.')} import fast\n"
    broken = [one.head.path for one in diff(*changed(files, {"pkg/_speed.py": None})).broken_imports]
    assert broken == (["fast.py", holds] if "*" in files[holds] else [holds])


GUARDED_X = "try:\n    from core import x\nexcept ImportError:\n    pass\n"
EITHER = "try:\n    from x import old\nexcept ImportError:\n    from y import old\n"


@pytest.mark.parametrize(
    ("files", "head", "runs"),
    [
        (
            {"core.py": WHOLE, "mid.py": "from core import *\n", "x.py": "", "y.py": WHOLE, "use.py": PASSED["use.py"]},
            {"core.py": EITHER},
            True,
        ),
        (
            {
                "core.py": "def x(): pass\n",
                "x/__init__.py": "",
                "x/x.py": GUARDED_X,
                "use.py": "from x import x\n",
            },
            {"core.py": ""},
            True,
        ),
        (
            {**SPEED, "pkg/__init__.py": GUARDED.format("*"), "pkg/c.pyi": "", "use.py": "from pkg import c\n"},
            {"pkg/_speed.py": None},
            False,
        ),
        (PASSED, {"core.py": "def kept(): pass\n", "mid.py": "def old(: pass\n"}, False),
    ],
    ids=[
        "a star of a module that binds it two ways",
        "a submodule named as its package",
        "a compiled submodule's stub",
        "a module not parsed",
    ],
)
def test_an_import_whose_name_something_may_still_bind_is_not_broken(
    files: dict[str, str], head: dict[str, str | None], runs: bool, tmp_path: Path
) -> None:
    """Each held by no other test (wrong edits made on purpose, in review round 1 of 0.5.7): CPython 3.14 runs the
    first two, and a graph does not know what the last two hold."""
    write(tmp_path, applied(files, head))
    if runs:
        subprocess.run([sys.executable, "-B", "-c", "import use"], cwd=tmp_path, check=True)
    delta = diff(*changed(files, head))
    assert "use.py" not in {one.head.path for one in (*delta.broken_imports, *delta.ambiguous)}


@pytest.mark.parametrize("getattr_", ["def __getattr__(name): return name\n", "from lazy import __getattr__\n"])
def test_an_import_behind_a_module_s_own_getattr_is_listed_apart_however_far(getattr_: str) -> None:
    """The module answers what it does not bind (PEP 562), by what it returns: `use.py` and `far.py` may run."""
    files = {**PASSED, "mid.py": f"{PASSED['mid.py']}{getattr_}", "lazy.py": "def __getattr__(name): return name\n"}
    delta = diff(*changed(files, {"core.py": "def kept(): pass\n", "mid.py": f"from core import kept\n{getattr_}"}))
    assert (delta.broken_imports, delta.missing_imports) == ((), ())
    assert [(one.head.path, one.lost) for one in delta.ambiguous] == [
        (path, "core.py::old") for path in ("far.py", "last.py", "use.py")
    ]


@pytest.mark.parametrize("guard", ["{0}", "try:\n    {0}except ImportError:\n    pass\n"], ids=["bare", "caught"])
def test_an_import_of_a_module_whose_getattr_may_answer_what_its_own_import_lost_is_apart(
    guard: str, tmp_path: Path
) -> None:
    """Review round 2 of 0.5.7: mid.py raises as it loads, or answers by `__getattr__` where a `try:` catches its own
    import, and no graph says which, so `use.py`'s import is `ambiguous`, never broken (CPython 3.14)."""
    mid = f"{guard.format('from core import old\n')}def __getattr__(name): return name\n"
    files = {"core.py": "def old(): pass\n", "mid.py": mid, "use.py": "from mid import old\n"}
    write(tmp_path, applied(files, {"core.py": ""}))
    ran = subprocess.run([sys.executable, "-B", "-c", "import use"], cwd=tmp_path, capture_output=True, text=True)
    assert (ran.returncode == 0) == ("try:" in guard)
    delta = diff(*changed(files, {"core.py": ""}))
    assert [one.head.path for one in delta.broken_imports] == ["mid.py"]
    assert [one.head.path for one in delta.ambiguous] == ["use.py"]


#: Each way a module's own statement binds `old` only as its code runs, and those no statement names it by.
LOOSE = {
    "a loop": "for old in (1,): pass\n",
    "a with": "import contextlib\nwith contextlib.nullcontext(1) as old: pass\n",
    "a function's global": "def make():\n    global old\n    old = 1\nmake()\n",
}
LATE = {
    **LOOSE,
    "globals": "globals()['old'] = 1\n",
    "sys.modules": "import sys\nsys.modules[__name__].old = 1\n",
}


@pytest.mark.parametrize("late", LATE.values(), ids=LATE)
def test_an_import_of_a_name_its_module_binds_as_its_code_runs_is_not_broken(late: str, tmp_path: Path) -> None:
    """Review round 3 of 0.5.7: the head's import is `local`, never `missing`, where `link` says the module may bind the
    name so; read as a module that binds it no way, it broke each import behind a fallback that runs (CPython 3.14)."""
    files = {
        "core.py": "def old(): pass\n",
        "kept.py": late,
        "front.py": "try:\n    from core import old\nexcept ImportError:\n    from kept import old\n",
        "use.py": "from front import old\n",
    }
    head = {"core.py": ""}
    write(tmp_path, applied(files, head))
    subprocess.run([sys.executable, "-B", "-c", "import use"], cwd=tmp_path, check=True)
    delta = diff(*changed(files, head))
    assert [one.head.path for one in delta.broken_imports] == ["front.py"]  # the import its own `try:` catches
    assert (delta.ambiguous, delta.missing_imports) == ((), ())


#: A module's statement that binds `old` and takes it away again as it ends.
CAUGHT = "try:\n    raise ValueError\nexcept ValueError as old:\n    pass\n"


def test_an_import_of_a_name_python_deletes_as_its_handler_ends_is_broken(tmp_path: Path) -> None:
    """Codegraph 0.5.8, adk-review's planted changes (amb #1672): read as a name `kept.py` may bind as its code runs,
    `except ValueError as old:` hid each import behind the fallback (CPython 3.14: ImportError)."""
    files = {
        "core.py": "def old(): pass\n",
        "kept.py": CAUGHT,
        "front.py": "try:\n    from core import old\nexcept ImportError:\n    from kept import old\n",
        "use.py": "from front import old\n",
    }
    head = {"core.py": ""}
    write(tmp_path, applied(files, head))
    ran = subprocess.run([sys.executable, "-B", "-c", "import use"], cwd=tmp_path, capture_output=True, text=True)
    assert "ImportError: cannot import name 'old' from 'kept'" in ran.stderr
    delta = diff(*changed(files, head))
    assert [one.head.path for one in delta.broken_imports] == ["front.py", "use.py"]
    assert delta.ambiguous == ()


def test_a_patch_of_a_name_python_deletes_as_its_handler_ends_is_broken(tmp_path: Path) -> None:
    """Pytest 9.2: the patch finds no attribute and raises AttributeError (codegraph 0.5.8)."""
    test = "import lib\ndef test_named(monkeypatch): monkeypatch.setattr(lib, 'old', 2)\n"
    files = {"lib.py": "def old(): pass\n", "test_a.py": test}
    write(tmp_path, applied(files, {"lib.py": CAUGHT}))
    command = [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    ran = subprocess.run(command, cwd=tmp_path, capture_output=True, text=True)
    assert "AttributeError" in ran.stdout and "1 failed" in ran.stdout
    broken = diff(*changed(files, {"lib.py": CAUGHT})).broken_uses
    assert [(one.head.user, one.lost) for one in broken] == [("test_named", "lib.py::old")]


@pytest.mark.parametrize(
    ("name", "kept", "asked", "beside"),
    [
        ("old", "kept/__init__.py", "kept", "x = 1\n"),
        ("__version__", "kept.py", "kept", "x = 1\n"),
        ("old", "kept.py", "kept", "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from kept import old\n"),
        ("held", "pkg/held.py", "pkg.held", "from pkg import held\n"),
    ],
    ids=["a package", "a dunder", "a type-only import", "an import of the submodule"],
)
def test_an_import_local_for_another_reason_says_nothing_of_a_name_its_module_lacks(
    name: str, kept: str, asked: str, beside: str, tmp_path: Path
) -> None:
    """`link` gives each of these `local` whatever the module binds, so none hides that a fallback finds nothing there
    (review round 3 of 0.5.7, CPython 3.14: each import behind it raises ImportError)."""
    files = {
        "core.py": f"def {name}(): pass\n",
        kept: "",
        "front.py": f"try:\n    from core import {name}\nexcept ImportError:\n    from {asked} import {name}\n",
        "use.py": f"from front import {name}\n",
        "beside.py": beside,
    }
    write(tmp_path, applied(files, {"core.py": ""}))
    ran = subprocess.run(
        [sys.executable, "-B", "-c", "import beside, use"], cwd=tmp_path, capture_output=True, text=True
    )
    assert "ImportError: cannot import name" in ran.stderr
    found = diff(*changed(files, {"core.py": ""})).broken_imports
    assert [one.head.path for one in found] == ["front.py", "use.py"]


@pytest.mark.parametrize("named", ["# as sys.modules holds it\n", "import sys\nHELD = sys.modules.get('mock')\n"])
def test_what_a_module_that_only_names_sys_modules_lost_is_broken(named: str) -> None:
    """Such a module's import is `local` too, as it might write the name: enough to claim no `missing`, never to leave
    out what the change took from it (review round 3 of 0.5.7: its first fix lost 18 of the breaks planted in anyio,
    attrs, pytest and OpenTelemetry, measured)."""
    files = {
        "lib.py": f"{named}def old(): pass\n",
        "use.py": "from lib import old\n",
        "behind.py": "from use import old\n",
        "test_a.py": "import lib\ndef test_a(monkeypatch): monkeypatch.setattr(lib, 'old', 1)\n",
    }
    delta = diff(*changed(files, {"lib.py": named}))
    assert [one.head.path for one in delta.broken_imports] == ["behind.py", "use.py"]
    assert [one.head.name for one in delta.broken_uses] == ["lib.old"]


@pytest.mark.parametrize(
    ("lib", "name"),
    [("lib.pyi", "old"), ("lib/__init__.py", "old"), ("lib.py", "__version__")],
    ids=["a stub", "a package", "a dunder"],
)
def test_an_import_whose_status_never_says_missing_is_broken_once_its_name_is_gone(lib: str, name: str) -> None:
    """`link` leaves an import of a stub, of a package's `__init__.py` and of a dunder `local` whatever they bind, which
    says nothing of the name (review round 3 of 0.5.7)."""
    files = {lib: f"def {name}(): ...\n", "use.py": f"from lib import {name}\n"}
    assert [one.head.path for one in diff(*changed(files, {lib: ""})).broken_imports] == ["use.py"]
    fallback = f"try:\n    from core import {name}\nexcept ImportError:\n    from lib import {name}\n"
    files = {"core.py": f"def {name}(): ...\n", lib: "", "front.py": fallback, "use.py": f"from front import {name}\n"}
    found = diff(*changed(files, {"core.py": ""})).broken_imports
    assert [one.head.path for one in found] == ["front.py", "use.py"]


def test_an_import_of_a_submodule_says_nothing_of_a_name_the_submodule_lost() -> None:
    """`from pkg import mod` is `local` and asks `pkg/mod.py` for nothing, so it hides no break of `from pkg.mod import
    mod` (review round 3 of 0.5.7)."""
    files = {
        "pkg/__init__.py": "",
        "pkg/mod.py": "def mod(): pass\n",
        "whole.py": "from pkg import mod\n",
        "part.py": "from pkg.mod import mod\n",
        "behind.py": "from part import mod\n",
    }
    found = diff(*changed(files, {"pkg/mod.py": ""})).broken_imports
    assert [one.head.path for one in found] == ["behind.py", "part.py"]


UNRUN = "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    "


@pytest.mark.parametrize(
    ("web", "broken"),
    [
        (f"{UNRUN}from starlette.requests import Request\n", []),
        (f"{UNRUN}from other import Request\n", []),
        (f"{UNRUN}from starlette.requests import *\n", []),
        (f"{UNRUN}class Request: pass\n", []),
        ("def f():\n    from other import Request\n", ["use.py"]),
        (f"{UNRUN}def f():\n        from other import Request\n", ["use.py"]),
        ("", ["use.py"]),
        (f"{UNRUN}from core import Request\n", ["use.py", "web.py"]),
        (f"{UNRUN}from core import *\n", ["use.py"]),
    ],
    ids=[
        "from outside",
        "from a module here",
        "a star",
        "a class",
        "a function's own import",
        "a type-only function's own import",
        "nothing",
        "an import broken too",
        "a star that brings it no more",
    ],
)
def test_a_type_only_import_is_broken_only_where_no_type_only_import_binds_its_name(
    web: str, broken: list[str]
) -> None:
    """Review round 3 of 0.5.7: Python never runs `use.py`'s import, and a type checker finds the name in web.py by an
    import under `TYPE_CHECKING` too; where nothing binds it there, the type checker fails, and it is listed."""
    files = {
        "core.py": "class Request: pass\n",
        "other.py": "class Request: pass\n",
        "web.py": f"{UNRUN}from core import Request\n",
        "use.py": f"{UNRUN}from web import Request\n",
    }
    delta = diff(*changed(files, {"core.py": "", "web.py": web}))
    assert [(one.head.path, one.head.type_checking) for one in delta.broken_imports] == [(one, True) for one in broken]


@pytest.mark.parametrize("late", [*LOOSE.values(), "from other import __getattr__\n"], ids=[*LOOSE, "a getattr"])
def test_a_patch_of_a_name_its_module_binds_as_its_code_runs_is_no_break(late: str, tmp_path: Path) -> None:
    """Review round 3 of 0.5.7, each run under pytest 9.2: the patch finds the attribute, whether an import binds the
    module or a fixture gives it; one of a name nothing binds raises AttributeError, and is broken."""
    test = (
        "import importlib, lib, pytest\n"
        "@pytest.fixture\ndef mod(): return importlib.import_module('lib')\n"
        "def test_given(mod, monkeypatch): monkeypatch.setattr(mod, 'old', 2)\n"
        "def test_named(monkeypatch): monkeypatch.setattr(lib, 'old', 2)\n"
        "def test_told(monkeypatch): monkeypatch.setattr('lib.old', 2)\n"
    )
    files = {"lib.py": "def old(): pass\n", "other.py": "def __getattr__(name): return name\n", "test_a.py": test}
    write(tmp_path, applied(files, {"lib.py": late}))
    subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider"], cwd=tmp_path, check=True)
    assert diff(*changed(files, {"lib.py": late})).broken_uses == ()
    lost = diff(*changed(files, {"lib.py": "for kept in (1,): pass\n"})).broken_uses
    assert [one.head.user for one in lost] == ["test_given", "test_named", "test_told"]


#: A module in a folder of its name, or a submodule named as its package: the folder a run starts in, the file it
#: imports, the files, the change, and the files whose import breaks (CPython 3.14).
NAMESAKES: dict[str, tuple[str, str, dict[str, str], dict[str, str | None], list[str]]] = {
    "a package in a folder of its name": (
        "tools/tab",
        "tools/tab/run.py",
        {"tools/tab/tab/__init__.py": "def tab(): pass\n", "tools/tab/run.py": "from tab import tab\n"},
        {"tools/tab/tab/__init__.py": ""},
        ["tools/tab/run.py"],
    ),
    "a module in a folder of its name": (
        "foo",
        "foo/far.py",
        {
            "foo/foo.py": "def foo(): pass\n",
            "foo/mid.py": "from foo import foo\n",
            "foo/far.py": "from mid import foo\n",
        },
        {"foo/foo.py": ""},
        ["foo/far.py", "foo/mid.py"],
    ),
    "a namespace package's submodule": (
        "",
        "use.py",
        {"core.py": "def x(): pass\n", "x/x.py": GUARDED_X, "use.py": "from x import x\n"},
        {"core.py": ""},
        ["x/x.py"],
    ),
    "a package's own submodule": (
        "",
        "x/__init__.py",
        {"core.py": "def x(): pass\n", "x/__init__.py": "from x import x\n", "x/x.py": GUARDED_X},
        {"core.py": ""},
        ["x/x.py"],
    ),
    "a package in a package of its name": (
        "",
        "use.py",
        {"a/__init__.py": "", "a/a/__init__.py": "", "a/a/a.py": GUARDED_X, "core.py": "def x(): pass\n"}
        | {"use.py": "from a.a import a\n"},
        {"core.py": ""},
        ["a/a/a.py"],
    ),
    "the package's own name gone with its __init__.py, its submodule in its place": (
        "",
        "x/use.py",
        {"x/__init__.py": "def x(): pass\n", "x/x/__init__.py": "", "x/use.py": "from x import x\n"},
        {"x/__init__.py": None},
        [],
    ),
    "a module become a namespace package's submodule": (
        "",
        "use.py",
        {"x.py": "def x(): pass\n", "use.py": "from x import x\n"},
        {"x.py": None, "x/x.py": ""},
        [],
    ),
    "a submodule gone as its folder becomes a package": (
        "",
        "use.py",
        {"x/x.py": "", "use.py": "from x import x\n"},
        {"x/x.py": None, "x/__init__.py": ""},
        ["use.py"],
    ),
    "a submodule's folder gone, a module of its name beside it": (
        "",
        "x/use.py",
        {"x/x/__init__.py": "", "x/x.py": "from x import x\n", "x/use.py": "from x import x\n"},
        {"x/x/__init__.py": None},
        [],
    ),
}


@pytest.mark.parametrize(("at", "run", "files", "head", "broken"), NAMESAKES.values(), ids=NAMESAKES)
def test_an_import_whose_names_repeat_is_asked_of_the_module_or_is_its_submodule(
    at: str, run: str, files: dict[str, str], head: dict[str, str | None], broken: list[str], tmp_path: Path
) -> None:
    """Review round 2 of 0.5.7: `x/x.py` is by its path the module `x` in a folder `x` as well as the submodule `x.x`;
    read as the second alone, `from tab import tab` broke unnamed. The base's record, or what stands in the folder, says
    which, and a file outside both is never guessed."""
    module = run.removeprefix(at).strip("/").removesuffix(".py").removesuffix("/__init__").replace("/", ".")
    for texts, raises in ((files, False), (applied(files, head), run in broken)):
        shutil.rmtree(tmp_path)
        write(tmp_path, texts)
        ran = subprocess.run([sys.executable, "-B", "-c", f"import {module}"], cwd=tmp_path / at, capture_output=True)
        assert (ran.returncode != 0) == raises, ran.stderr
    assert [one.head.path for one in diff(*changed(files, head)).broken_imports] == broken


def test_a_module_found_from_a_configured_root_in_a_folder_of_its_name_is_asked_by_what_the_base_found() -> None:
    """tests/ stands outside `lib/tab`, and only the base's own record says that `from tab import tab` asked the module
    (review round 2 of 0.5.7; pytest 9.2: ImportError as it collects)."""
    files = {"lib/tab/tab.py": "def tab(): pass\n", "tests/test_a.py": "from tab import tab\n"}
    config = {"pyproject.toml": "[tool.pytest.ini_options]\npythonpath = ['lib/tab']\n"}
    base = build(files, commit="b", config=config, tests=looks_like_test)
    head = build({**files, "lib/tab/tab.py": ""}, commit="h", config=config, tests=looks_like_test)
    assert [(one.head.path, one.lost) for one in diff(base, head).broken_imports] == [
        ("tests/test_a.py", "lib/tab/tab.py::tab")
    ]


def test_a_read_of_a_builtin_s_name_its_module_defines_no_more_is_a_lead_and_a_call_broken(tmp_path: Path) -> None:
    """Review round 2 of 0.5.7: `mock.patch` creates `open` on a module that lacks it, and `hasattr` answers False
    (CPython 3.14); `lib.open`, a plain read, raises, and a graph keeps all three as reads. A name that is no builtin's
    stays broken, and so do a bare name an import that fails bound and an object's member, which no patch makes."""
    use = "import lib\nfrom unittest import mock\ndef test_a():\n    with mock.patch('lib.open'): pass\n"
    use += "    assert not hasattr(lib, 'open')\n"
    write(tmp_path, {"lib.py": "", "test_a.py": use})
    subprocess.run([sys.executable, "-B", "-c", "import test_a; test_a.test_a()"], cwd=tmp_path, check=True)
    use += "def test_b(): lib.open()\ndef test_c():\n    with mock.patch('lib.old'): pass\n"
    own = "from pkg import open\nfrom repo import Repo\nkept = open\ndef passed(r: Repo): return r.filter\n"
    files = {"lib.py": "def open(): pass\ndef old(): pass\n", "test_a.py": use, "own.py": own}
    files |= {"pkg/__init__.py": "def open(): pass\n", "repo.py": "class Repo:\n    def filter(self): pass\n"}
    delta = diff(*changed(files, {"lib.py": "", "pkg/__init__.py": "", "repo.py": "class Repo: pass\n"}))
    assert [(one.head.user, one.head.name) for one in delta.broken_uses] == [
        ("kept", "open"),
        ("passed", "r.filter"),
        ("test_b", "lib.open"),
        ("test_c", "lib.old"),
    ]
    assert [(one.user, one.name) for one in delta.possibly_broken] == [("test_a", "lib.open")] * 2


def test_an_import_two_files_answered_is_listed_once() -> None:
    """Review round 1 of 0.5.7: `b/mid.py` gone and `core.old` with it, the import was both broken and ambiguous."""
    files = {
        "core.py": "def old(): pass\n",
        "a/mid.py": "from core import old\n",
        "b/mid.py": "def old(): pass\n",
        "tests/test_u.py": "import sys\nfrom pathlib import Path\nroot = Path(__file__).parents[1]\n"
        "sys.path.append(str(root / 'a'))\nsys.path.append(str(root / 'b'))\nfrom mid import old\n",
    }
    base, head = changed(files, {"b/mid.py": None, "core.py": ""})
    assert [one.status for one in base.imports if one.module == "mid"] == ["ambiguous"]
    delta = diff(base, head)
    listed = [one.head.path for one in (*delta.broken_imports, *delta.ambiguous)]
    assert listed.count("tests/test_u.py") == 1


def test_a_long_chain_of_modules_passing_a_name_on_is_judged_in_time() -> None:
    """Walked from each import anew, 2,000 modules took 15 s (measured in review round 1 of 0.5.7)."""
    files = {"m0.py": "def old(): pass\n"} | {f"m{i}.py": f"from m{i - 1} import old\n" for i in range(1, 3000)}
    base, head = changed(files, {"m0.py": ""})
    began = time.process_time()
    delta = diff(base, head)
    assert time.process_time() - began < 5.0
    assert len(delta.broken_imports) == len(files) - 1


@pytest.mark.parametrize(
    ("base", "head", "moved"),
    [
        ({"x.py": WHOLE}, {"x.py": None, "x/__init__.py": LESS}, {}),
        ({"x.py": WHOLE}, {"x.py": None, "x/__init__.py": LESS, "x/rest.py": WHOLE}, {"x.py": "x/rest.py"}),
        ({"x/__init__.py": WHOLE}, {"x/__init__.py": None, "x.py": LESS}, {}),
        ({"x.py": WHOLE}, {"x.py": LESS, "y.py": WHOLE}, {"x.py": "y.py"}),
    ],
    ids=["a module split", "split and moved into it", "a package made a module", "a new file at a moved one's name"],
)
def test_a_module_and_a_package_of_its_name_are_one_module(
    base: dict[str, str], head: dict[str, str | None], moved: dict[str, str], tmp_path: Path
) -> None:
    """adk-review's finding (amb #1625): `models.py` split into `models/`, whose `__init__.py` forgot a name, and `diff`
    named none of what broke. Each user but the last raises under CPython 3.14."""
    users = {
        "named.py": "from x import old\n",
        "behind.py": "from named import old\n",
        "whole.py": "import x\nx.old()\n",
        "fine.py": "from x import kept\nkept()\n",
    }
    write(tmp_path, applied({**users, **base}, head))
    raised = [
        path
        for path in sorted(users)
        if subprocess.run([sys.executable, "-B", path], cwd=tmp_path, capture_output=True, check=False).returncode
    ]
    assert raised == ["behind.py", "named.py", "whole.py"]
    delta = diff(*changed({**users, **base}, head), moved)
    assert sorted({one.head.path for one in (*delta.broken_imports, *delta.broken_uses)}) == raised
    answers = {path: f"{text}def __getattr__(name): return kept\n" for path, text in head.items() if text == LESS}
    delta = diff(*changed({**users, **base}, {**head, **answers}), moved)
    assert (delta.broken_imports, delta.broken_uses) == ((), ())
    assert [one.head.path for one in delta.ambiguous] == ["behind.py", "named.py"]
    assert [one.path for one in delta.possibly_broken] == ["whole.py"]


#: What utils.py defines, whatever mid.py passes on of it.
STANDS = "def old(*given): return 'ran'\ndef kept(): return 'kept'\nclass Kind:\n    def make(self): return 'made'\n"
#: Each way a module binds a name of another, and the same module once it does no more: `old` still stands in utils.py.
STOPS: dict[str, tuple[dict[str, str], dict[str, str | None]]] = {
    "an import": ({"mid.py": "from utils import old, kept\n"}, {"mid.py": "from utils import kept\n"}),
    "a star": ({"mid.py": "from utils import *\n"}, {"mid.py": "from utils import kept\n"}),
    "a package": ({"mid/__init__.py": "from utils import old\n"}, {"mid/__init__.py": ""}),
    "a module split into a package": (
        {"mid.py": "from utils import old, kept\n"},
        {"mid.py": None, "mid/__init__.py": "from utils import kept\n"},
    ),
    "a name renamed with the import that passed it on": (
        {"mid.py": "from utils import old, kept\n"},
        {"mid.py": "from utils import new, kept\n", "utils.py": STANDS.replace("def old", "def new")},
    ),
}
#: Each way to read the name through the module, `run()` its user.
READS = {
    "the module": "import mid\ndef run(): return mid.old()\n",
    "the module under another name": "import mid as m\ndef run(): return m.old()\n",
    "a function's own import": "def run():\n    import mid\n    return mid.old()\n",
    "a value": "import mid\ndef run(): return list(map(mid.old, [1]))\n",
    "a patch by its name": "from unittest import mock\ndef run():\n    with mock.patch('mid.old'): return 1\n",
    "a patch of the module": (
        "from unittest import mock\nimport mid\ndef run():\n    with mock.patch.object(mid, 'old'): return 1\n"
    ),
    "a patch of the module under another name": (
        "from unittest import mock\nimport mid as m\ndef run():\n    with mock.patch.object(m, 'old'): return 1\n"
    ),
}


def raises(folder: Path, files: dict[str, str], users: Iterable[str]) -> list[str]:
    """What CPython raises, `Kind: message`, as it imports each of `users` beside `files` and calls its `run()`, one
    after another in one process; empty for one that runs."""
    write(folder, files)
    code = (
        "import importlib, sys\nfor name in sys.argv[1:]:\n    try: importlib.import_module(name).run()\n"
        "    except Exception as error: print(type(error).__name__, error, sep=': ')\n    else: print()\n"
    )
    ran = subprocess.run(
        [sys.executable, "-B", "-c", code, *users], cwd=folder, capture_output=True, text=True, check=True
    )
    return ran.stdout.splitlines()


@pytest.mark.parametrize(("files", "head"), STOPS.values(), ids=STOPS)
def test_a_name_read_through_a_module_that_stops_passing_it_on_is_a_broken_use(
    files: dict[str, str], head: dict[str, str | None], tmp_path: Path
) -> None:
    """Codegraph 0.5.10: `mid.old()` was in no list, `old` still defined where it was or renamed with mid.py's import of
    it (measured: `_After.dropped`). A module's own `__getattr__` may answer it: a lead."""
    users = [f"use{at}" for at in range(len(READS))]
    files = {
        "utils.py": STANDS,
        **{f"{user}.py": text for user, text in zip(users, READS.values(), strict=True)},
        **files,
    }
    after = applied(files, head)
    assert raises(tmp_path / "base", files, users) == [""] * len(users)
    for said in raises(tmp_path / "head", after, users):
        assert said.startswith("AttributeError") and "old" in said
    delta = diff(*changed(files, head))
    module = next(path for path in files if path.startswith("mid"))
    lost = f"{module}::old" if head.get("utils.py") is None else "utils.py::old"
    assert [(one.head.path, one.head.user, one.lost) for one in delta.broken_uses] == [
        (f"{user}.py", "run", lost) for user in users
    ]
    assert (delta.broken_imports, delta.ambiguous, delta.possibly_broken, delta.missing_imports) == ((), (), (), ())
    late = {path: f"{text}def __getattr__(name): return kept\n" for path, text in after.items() if path[:3] == "mid"}
    assert diff(*changed(files, {**head, **late})).broken_uses == ()


@pytest.mark.parametrize(("files", "head"), STOPS.values(), ids=STOPS)
def test_an_import_of_a_name_its_module_stops_passing_on_is_broken_and_each_behind_it(
    files: dict[str, str], head: dict[str, str | None], tmp_path: Path
) -> None:
    """Codegraph 0.5.10: one from a package's `__init__.py` was in no list, one from a module in `missing_imports`
    alone, and one behind either in none (CPython 3.14: ImportError for each)."""
    behind = "from use import old as older\ndef run(): return older()\n"
    users = {"use.py": "from mid import old\ndef run(): return old()\n", "far.py": behind}
    files = {"utils.py": STANDS, **files, **users}
    assert raises(tmp_path / "base", files, ["far", "use"]) == ["", ""]
    for said in raises(tmp_path / "head", applied(files, head), ["far", "use"]):
        assert said.startswith("ImportError: cannot import name 'old' from 'mid'")
    delta = diff(*changed(files, head))
    module = next(path for path in files if path.startswith("mid"))
    lost = f"{module}::old" if head.get("utils.py") is None else "utils.py::old"
    lost = module if head[module] is None else lost  # the file is what went, as before 0.5.10
    assert [(one.head.path, one.lost) for one in delta.broken_imports] == [("far.py", lost), ("use.py", lost)]
    # the import is the break: the use behind it never runs
    assert (delta.broken_uses, delta.ambiguous, delta.possibly_broken, delta.missing_imports) == ((), (), (), ())


#: What a module passes on that no definition here is: a module here, one outside, a name of one, a class's own member.
PASSES = {
    "a module here": ("import utils\n", "mid.utils.old()", "mid.utils", "utils"),
    "a module outside": ("import json\n", "mid.json.loads('1')", "mid.json.loads", "json"),
    "a name outside": ("from json import loads\n", "mid.loads('1')", "mid.loads", "loads"),
    "a class": ("from utils import Kind\n", "mid.Kind.make(1)", "mid.Kind.make", "Kind"),
    "a class made": ("from utils import Kind\n", "mid.Kind().make()", "mid.Kind", "Kind"),
}


@pytest.mark.parametrize(("bound", "use", "patched", "name"), PASSES.values(), ids=PASSES)
def test_whatever_a_module_stops_passing_on_is_broken_where_it_is_read_through_it(
    bound: str, use: str, patched: str, name: str, tmp_path: Path
) -> None:
    """The module is asked for the name alone, whatever stands behind it (CPython 3.14: AttributeError, ImportError)."""
    told = {
        "called": f"import mid\ndef run(): return {use}\n",
        "patched": f"from unittest import mock\ndef run():\n    with mock.patch('{patched}'): return 1\n",
        "taken": f"def run():\n    from mid import {name}\n    return {name}\n",
    }
    files = {"utils.py": STANDS, "mid.py": f"{bound}x = 1\n", **{f"{path}.py": text for path, text in told.items()}}
    assert raises(tmp_path / "base", files, told) == [""] * len(told)
    for said in raises(tmp_path / "head", {**files, "mid.py": "x = 1\n"}, told):
        assert name in said and said.startswith(("AttributeError", "ImportError"))
    delta = diff(*changed(files, {"mid.py": "x = 1\n"}))
    lost = {(one.head.path, one.lost) for one in (*delta.broken_uses, *delta.broken_imports)}
    assert lost == {(f"{path}.py", f"mid.py::{name}") for path in told}
    assert (delta.ambiguous, delta.possibly_broken, delta.missing_imports) == ((), (), ())


#: Each change after which the name still runs, or a record the change did not break: mid.py after it, and use.py.
STILL: dict[str, tuple[str, str, str]] = {
    "bound by another import": ("from utils import old\n", "from other import old\n", "mid.old()"),
    "defined there now": ("from utils import old\n", "def old(): return 1\n", "mid.old()"),
    "bound by a star": ("from utils import old\n", "from utils import *\n", "mid.old()"),
    "a star from outside may bind it": ("from posixpath import join\n", "from posixpath import *\n", "mid.join('a')"),
    "a member named as what it dropped": (
        "import json\nfrom json import loads\n",
        "import json\n",
        "mid.json.loads('1')",
    ),
    "asked for by its name": ("from utils import old\n", "x = 1\n", "getattr(mid, 'old', None)"),
    "a builtin's name patched": ("from utils import old as open\n", "x = 1\n", "mock.patch('mid.open').start()"),
    "made by its patch": ("from utils import old\n", "x = 1\n", "mock.patch('mid.old', create=True).start()"),
    "made by its patch on the module": (
        "from utils import old\n",
        "x = 1\n",
        "mock.patch.object(mid, 'old', create=True).start()",
    ),
    "a parameter named as the module": ("from utils import old\n", "x = 1\n", "(lambda mid: mid.old())(mock.Mock())"),
}


@pytest.mark.parametrize(("base", "head", "use"), STILL.values(), ids=STILL)
def test_a_name_a_module_may_still_give_is_not_broken_where_its_import_went(
    base: str, head: str, use: str, tmp_path: Path
) -> None:
    text = f"import mid\nfrom unittest import mock\ndef run(): return {use}\n"
    files = {"utils.py": STANDS, "other.py": STANDS, "mid.py": base, "use.py": text}
    assert raises(tmp_path, {**files, "mid.py": head}, ["use"]) == [""]
    delta = diff(*changed(files, {"mid.py": head}))
    assert (delta.broken_uses, delta.broken_imports, delta.ambiguous, delta.missing_imports) == ((), (), (), ())


#: A patch of a module another module imports, by its name there.
PATCHED = "from unittest import mock\ndef run():\n    with mock.patch('pkg.far.link'): return 1\n"


def test_a_package_beside_a_module_file_of_its_name_is_the_one_asked(tmp_path: Path) -> None:
    """Python takes `models/__init__.py` before models.py (CPython 3.14): asked of either, a graph compared with itself
    held a break, and so did a package that gives the name still (the simplify pass of 0.5.10)."""
    passes, use = "from json import loads\n", "import models\ndef run(): return models.loads('1')\n"
    files = {"models.py": passes, "models/__init__.py": "", "use.py": use}
    assert raises(tmp_path / "same", files, ["use"])[0].startswith("AttributeError")
    assert diff(*changed(files, {})) == Delta()
    alone = {"models.py": passes, "use.py": use}
    given = {"models.py": "", "models/__init__.py": passes}
    assert raises(tmp_path / "given", applied(alone, given), ["use"]) == [""]
    assert diff(*changed(alone, given)).broken_uses == ()
    assert raises(tmp_path / "gone", applied(alone, {"models/__init__.py": ""}), ["use"])[0].startswith(
        "AttributeError"
    )
    gone = diff(*changed(alone, {"models/__init__.py": ""})).broken_uses
    assert [(one.head.name, one.lost) for one in gone] == [("models.loads", "models.py::loads")]


def test_a_star_in_a_folder_whose_name_holds_the_id_s_mark_is_read() -> None:
    """A path may hold `::` on POSIX: an id is split at its last, as everywhere (the simplify pass of 0.5.10)."""
    use = "import mid\ndef run(): return mid.old()\n"  # beside mid.py, as a run of it finds it
    files = {"d/x::y/utils.py": STANDS, "d/x::y/mid.py": "from utils import *\n", "d/x::y/use.py": use}
    base, head = changed(files, {"d/x::y/mid.py": ""})
    assert [one.symbol for one in base.uses if one.name == "mid.old"] == ["d/x::y/utils.py::old"]
    broken = diff(base, head).broken_uses
    assert [(one.head.name, one.lost) for one in broken] == [("mid.old", "d/x::y/mid.py::old")]


RETRY = "import time\nfrom app import util\nfrom utils import old\n"


@pytest.mark.parametrize(
    "use",
    [
        "from unittest import mock\ndef run():\n    with mock.patch('app.util.retry.time.sleep'): return 1\n",
        "import app.util.retry\ndef run(): return app.util.retry.time.time()\n",
        "import app.util.retry\ndef run(): return app.util.retry\n",
    ],
    ids=["patched", "called", "read"],
)
def test_a_part_that_names_the_module_is_not_asked_of_it(use: str, tmp_path: Path) -> None:
    """`app.util.retry.time` asks app/util/retry.py for `time`, never for the `util` it drops, a part of its own name
    (review round 1 of 0.5.10: each ran and was broken); and what does follow the name is asked."""
    files = {"utils.py": STANDS, "app/__init__.py": "", "app/util/__init__.py": "", "app/util/retry.py": RETRY}
    files["use.py"] = use
    head = {"app/util/retry.py": "import time\n"}
    assert raises(tmp_path / "head", applied(files, head), ["use"]) == [""]
    assert diff(*changed(files, head)) == Delta()
    files["use.py"] = "import app.util.retry\ndef run(): return app.util.retry.old()\n"
    head = {"app/util/retry.py": "import time\nfrom app import util\n"}
    assert raises(tmp_path / "gone", applied(files, head), ["use"])[0].startswith("AttributeError")
    broken = diff(*changed(files, head)).broken_uses
    assert [(one.head.name, one.lost) for one in broken] == [("app.util.retry.old", "app/util/retry.py::old")]


@pytest.mark.parametrize(
    ("path", "use", "lost"),
    [
        ("link.py", "import link\ndef run(): return link.link('')\n", True),
        ("pkg/link.py", "from pkg import link\ndef run(): return link.link('')\n", True),
        ("pkg/link.py", "import pkg.link\ndef run(): return pkg.link.link('')\n", True),
        ("pkg/link.py", "import pkg.link as m\ndef run(): return m.link('')\n", True),
        ("link/link.py", "import link.link\ndef run(): return link.link\n", False),
        ("pkg/link.py", "from pkg import api\ndef run(): return api.link\n", False),
        ("pkg/link.py", "import pkg as link\nimport pkg.link\ndef run(): return link.link\n", False),
        ("link/link.py", "from link import link\ndef run(): return link.link('')\n", True),
    ],
    ids=[
        "a module",
        "in a package",
        "by its path",
        "an alias",
        "a package of the name",
        "through another",
        "aliased",
        "from a package of the name",
    ],
)
def test_a_name_that_is_its_module_s_own_is_asked_of_it_only_past_the_module(
    path: str, use: str, lost: bool, tmp_path: Path
) -> None:
    """`link.link` names link.py and asks it for `link`, or names link/link.py whole: the import that binds the first
    part says which (review round 1 of 0.5.10; a limit till then)."""
    files = {"utils.py": "def link(given): return 1\n", path: "from utils import link\n", "use.py": use}
    package = f"{path.rpartition('/')[0]}/"
    files |= (
        {f"{package}__init__.py": "", f"{package}api.py": f"from {package[:-1]} import link\n"}
        if package != "/"
        else {}
    )
    said = raises(tmp_path / "head", applied(files, {path: ""}), ["use"])[0]
    assert said.startswith("AttributeError") == lost, said
    broken = diff(*changed(files, {path: ""})).broken_uses
    assert [one.lost for one in broken] == ([f"{path}::link"] if lost else [])


@pytest.mark.parametrize(
    ("use", "lost"),
    [
        ("import pkg\ndef run(): return pkg.conn\n", []),
        ("from unittest import mock\ndef run(): mock.patch('pkg.conn').start()\n", []),
        ("import pkg\ndef run(): return pkg.conn.conn()\n", ["client.py::conn"]),
    ],
    ids=["read", "patched", "asked past it"],
)
def test_a_module_known_by_the_name_it_drops_is_asked_for_nothing(use: str, lost: list[str], tmp_path: Path) -> None:
    """`import client as conn` in a package, and client.py drops its own `conn`: `pkg.conn` is still client.py (review
    round 3 of 0.5.10: it ran, and was broken)."""
    files = {
        "utils.py": STANDS,
        "client.py": "from utils import old as conn\n",
        "pkg/__init__.py": "import client as conn\n",
    }
    files["use.py"] = use
    said = raises(tmp_path / "head", applied(files, {"client.py": ""}), ["use"])[0]
    assert said.startswith("AttributeError") == bool(lost), said
    assert [one.lost for one in diff(*changed(files, {"client.py": ""})).broken_uses] == lost


def test_a_module_in_a_folder_of_its_name_is_asked_from_that_folder(tmp_path: Path) -> None:
    """`import link` beside link/link.py is that file, asked for `link`, never the folder's module named whole."""
    files = {"utils.py": "def link(): return 1\n", "link.py": "from utils import link\n"}
    files["use.py"] = "import link\ndef run(): return link.link()\n"
    said = raises(tmp_path / "link", applied(files, {"link.py": ""}), ["use"])[0]
    assert said.startswith("AttributeError"), said
    broken = diff(*changed({f"link/{path}": text for path, text in files.items()}, {"link/link.py": ""})).broken_uses
    assert [(one.head.name, one.lost) for one in broken] == [("link.link", "link/link.py::link")]


def test_a_name_outside_is_asked_of_the_module_a_second_one_holds(tmp_path: Path) -> None:
    """`api.mid.json`, api.py importing mid.py, asks it for the `json` it drops, a name no graph holds."""
    files = {"mid.py": "import json\n", "api.py": "import mid\n"}
    files["use.py"] = "import api\ndef run(): return api.mid.json.loads('1')\n"
    assert raises(tmp_path / "head", applied(files, {"mid.py": ""}), ["use"])[0].startswith("AttributeError")
    assert [one.lost for one in diff(*changed(files, {"mid.py": ""})).broken_uses] == ["mid.py::json"]


def test_a_parameter_named_as_a_module_is_not_the_module(tmp_path: Path) -> None:
    """Review round 1 of 0.5.10: `service`, a module at the base, is the function's parameter at the head."""
    service = "class Service:\n    def old(self): return 1\n"
    use = "import service\ndef check(): return service.old()\ndef run(): return check()\n"
    files = {"utils.py": STANDS, "service.py": f"from utils import old\n{service}", "use.py": use}
    use = "from service import Service\ndef check(service): return service.old()\ndef run(): return check(Service())\n"
    head = {"service.py": service, "use.py": use}
    assert raises(tmp_path / "head", applied(files, head), ["use"]) == [""]
    assert diff(*changed(files, head)).broken_uses == ()


def test_a_submodule_no_file_listed_is_may_answer_once_its_package_drops_it(tmp_path: Path) -> None:
    """`from . import _core` of a compiled or a generated `_core`: each import of it runs with that line gone (review
    round 1 of 0.5.10), and so may `pkg._core.go()`, as another module may import it."""
    use = "import pkg.fast\nfrom pkg import _core\ndef run(): return pkg._core.go()\n"
    files = {"pkg/__init__.py": "from . import _core\n", "pkg/fast.py": "from . import _core\n", "use.py": use}
    head = {"pkg/__init__.py": ""}
    unlisted = {"pkg/_core.py": "def go(): return 1\n"}
    assert raises(tmp_path / "head", applied(files, head) | unlisted, ["use"]) == [""]
    assert diff(*changed(files, head)) == Delta()


@pytest.mark.parametrize(
    "mid",
    [
        "def load():\n    global old\n    from utils import old\nload()\n",
        "def load():\n    try:\n        global old\n        from utils import old\n    finally: pass\nload()\n",
        "class C:\n    if True:\n        global old\n        old = len\n",
    ],
    ids=["a function's", "in its block", "a class's, in its block"],
)
def test_an_import_of_a_name_a_module_binds_by_a_global_alone_since_is_apart(mid: str, tmp_path: Path) -> None:
    """The definition stands, and the module may bind the name as its code runs: apart, as the graph says so of an
    import (`link._may_bind`), and so is each import behind it. A limit, named: a use, `mid.old()`, is broken all the
    same (review round 1 of 0.5.10)."""
    front, use = "from mid import old\n", "from front import old\ndef run(): return old('')\n"
    files = {"utils.py": STANDS, "mid.py": "from utils import old\n", "front.py": front, "use.py": use}
    files["reads.py"] = "import mid\ndef run(): return mid.old('')\n"
    assert raises(tmp_path / "head", applied(files, {"mid.py": mid}), ["use", "reads"]) == ["", ""]
    delta = diff(*changed(files, {"mid.py": mid}))
    assert [(one.head.path, one.lost) for one in delta.ambiguous] == [
        ("front.py", "mid.py::old"),
        ("use.py", "mid.py::old"),
    ]
    assert (delta.broken_imports, delta.missing_imports) == ((), ())
    assert [one.head.path for one in delta.broken_uses] == ["reads.py"]


def test_a_module_in_a_package_of_its_own_name_is_asked_for_what_it_dropped(tmp_path: Path) -> None:
    """`from app import app` gives app/app.py where that file binds no `app` itself (review round 1 of 0.5.10)."""
    use = "from app import app\ndef run(): return app.old()\n"
    files = {"utils.py": STANDS, "app/__init__.py": "", "app/app.py": "from utils import old\n", "use.py": use}
    assert raises(tmp_path / "head", applied(files, {"app/app.py": ""}), ["use"])[0].startswith("AttributeError")
    broken = diff(*changed(files, {"app/app.py": ""})).broken_uses
    assert [(one.head.name, one.lost) for one in broken] == [("app.old", "app/app.py::old")]


def test_a_class_a_module_dropped_and_the_change_renamed_is_read_off_the_module(tmp_path: Path) -> None:
    """`mid.W.make()` raises for `W`, whatever became of the class behind it (review round 1 of 0.5.10: read as a
    member of an object that may be the class renamed, it was in no list)."""
    work = "class Work:\n    @staticmethod\n    def make(): return 1\n"
    files = {"utils.py": work, "mid.py": "from utils import Work as W\n"}
    files["use.py"] = "import mid\ndef run(): return mid.W.make()\n"
    head = {"utils.py": work.replace("Work", "Space"), "mid.py": ""}
    assert raises(tmp_path / "head", applied(files, head), ["use"])[0].startswith("AttributeError")
    assert [one.head.name for one in diff(*changed(files, head)).broken_uses] == ["mid.W.make"]


def test_a_patch_of_two_modules_under_one_name_says_one_of_them_a_limit() -> None:
    """Each is broken, and `lost` says the first module by path: no record says which function an import stands in."""
    patch = "def f{0}():\n    import {0} as m\n    mock.patch.object(m, 'old').start()\n"
    use = "from unittest import mock\n" + patch.format("ash") + patch.format("elm")
    files = {
        "utils.py": STANDS,
        "ash.py": "from utils import old\n",
        "elm.py": "from utils import old\n",
        "use.py": use,
    }
    broken = diff(*changed(files, {"ash.py": "", "elm.py": ""})).broken_uses
    assert [(one.head.user, one.lost) for one in broken] == [("fash", "ash.py::old"), ("felm", "ash.py::old")]
    broken = diff(*changed(files, {"elm.py": ""})).broken_uses  # the one that dropped it, where one did
    assert [(one.head.user, one.lost) for one in broken] == [("felm", "elm.py::old")]


@pytest.mark.parametrize("name", ["__doc__", "__name__", "__file__"])
def test_a_name_every_module_has_is_never_dropped(name: str, tmp_path: Path) -> None:
    """Python gives it to each module (review round 2 of 0.5.10); `__title__` it does not."""
    use = f"import pkg\nfrom pkg import {name}\ndef run(): return str(pkg.{name})\n"
    files = {
        "pkg/__init__.py": f"from .core import {name}, f\n",
        "pkg/core.py": "'doc'\ndef f(): pass\n",
        "use.py": use,
    }
    head = {"pkg/__init__.py": "from .core import f\n"}
    assert raises(tmp_path / "head", applied(files, head), ["use"]) == [""]
    assert diff(*changed(files, head)) == Delta()
    files = {path: text.replace(name, "__title__") for path, text in files.items()}
    files["pkg/core.py"] = "__title__ = 'core'\ndef f(): pass\n"
    broken = diff(*changed(files, head))
    assert [one.lost for one in (*broken.broken_imports, *broken.broken_uses)] == ["pkg/__init__.py::__title__"] * 2


def test_a_name_every_module_has_is_never_lost_with_the_module_s_own(tmp_path: Path) -> None:
    """lib.py assigns its `__doc__` no more, and Python still gives it one (review round 2 of 0.5.10); lib.py gone, each
    import of it is broken."""
    files = {
        "lib.py": "__doc__ = 'lib'\n",
        "mid.py": "from lib import __doc__\n",
        "use.py": "import lib\nfrom mid import __doc__\ndef run(): return lib.__doc__, __doc__\n",
    }
    assert raises(tmp_path / "head", applied(files, {"lib.py": ""}), ["use"]) == [""]
    delta = diff(*changed(files, {"lib.py": ""}))
    assert [one.id for one in delta.removed] == ["lib.py::__doc__"]
    assert delta == Delta(removed=delta.removed)
    broken = diff(*changed(files, {"lib.py": None})).broken_imports  # use.py's own import of lib, never of mid's name
    assert [(one.head.path, one.head.module) for one in broken] == [("mid.py", "lib"), ("use.py", "lib")]


def test_a_package_alone_is_given_its_path(tmp_path: Path) -> None:
    """A module that sets its own `__path__`, to act as a package, has none once it does no more (review round 3 of
    0.5.10: each was in no list)."""
    use = "import lib\ndef run():\n    from lib import __path__\n    return lib.__path__\n"
    files = {"lib.py": "__path__ = []\nx = 1\n", "use.py": use}
    assert raises(tmp_path / "head", applied(files, {"lib.py": "x = 1\n"}), ["use"])[0].startswith("ImportError")
    assert [one.lost for one in diff(*changed(files, {"lib.py": "x = 1\n"})).broken_imports] == ["lib.py::__path__"]
    files = {"lib/__init__.py": files["lib.py"], "use.py": use}
    assert raises(tmp_path / "package", applied(files, {"lib/__init__.py": ""}), ["use"]) == [""]
    delta = diff(*changed(files, {"lib/__init__.py": ""}))
    assert (delta.broken_imports, delta.broken_uses, delta.possibly_broken) == ((), (), ())


def test_a_method_every_object_has_is_a_lead_once_its_class_drops_its_own(tmp_path: Path) -> None:
    """`object`'s runs in its place, on the class and by `super()` too, and may refuse the arguments (review round 2 of
    0.5.10: each was broken). With the class gone there is no `object`'s to run."""
    lib = "class Base:\n    def __init__(self): pass\n    def __repr__(self): return 'base'\n    def go(self): pass\n"
    lib += "class Sub(Base):\n    def __init__(self): super().__init__()\n"
    use = "from lib import Base, Sub\ndef run(): return Sub(), Base().__repr__(), Base.__repr__(Base())\n"
    head = {"lib.py": lib.replace("    def __init__(self): pass\n    def __repr__(self): return 'base'\n", "")}
    files = {"lib.py": lib, "use.py": use}
    assert raises(tmp_path / "head", applied(files, head), ["use"]) == [""]
    delta = diff(*changed(files, head))
    assert delta.broken_uses == ()
    assert {one.name for one in delta.possibly_broken} == {"super().__init__", "Base().__repr__", "Base.__repr__"}
    lib_of = "class Kind:\n    @classmethod\n    def mro(cls): return [cls]\n    def go(self): pass\n"
    kinds = {"lib.py": lib_of, "use.py": "from lib import Kind\ndef run(): return Kind.mro()\n"}
    delta = diff(*changed(kinds, {"lib.py": "class Kind: pass\n"}))  # `type`'s, read on the class alone
    assert (delta.broken_uses, [one.name for one in delta.possibly_broken]) == ((), ["Kind.mro"])
    kinds["use.py"] = "from lib import Kind\ndef run(): return Kind().mro()\n"
    assert raises(tmp_path / "object", applied(kinds, {"lib.py": "class Kind: pass\n"}), ["use"]) != [""]
    delta = diff(*changed(kinds, {"lib.py": "class Kind: pass\n"}))
    assert [one.head.name for one in delta.broken_uses] == ["Kind().mro"]
    head = {"lib.py": lib[lib.index("class Sub") :]}
    assert "Base.__repr__" in {one.head.name for one in diff(*changed(files, head)).broken_uses}
    # Moved whole, its own still there, and the import left behind.
    files = {"pkg/__init__.py": "", "pkg/lib.py": lib, "pkg/use.py": use.replace("from lib", "from .lib")}
    delta = diff(*changed(files, {"pkg/lib.py": None, "pkg/kinds.py": lib}), {"pkg/lib.py": "pkg/kinds.py"})
    assert "Base.__repr__" in {one.head.name for one in delta.broken_uses}


#: What breaks, or runs, and `diff` says otherwise: the files, the change, and the names it calls broken.
UNTOLD: dict[str, tuple[dict[str, str], dict[str, str | None], str, list[str]]] = {
    "a star import of the module that dropped it": (
        {"app/__init__.py": "from app.mid import *\n", "app/mid.py": "from utils import old\n", "utils.py": STANDS},
        {"app/mid.py": ""},
        "import app\ndef run():\n    from app import old\n    return app.old()\n",
        [],
    ),
    "a definition behind a package's star": (
        {"pkg/__init__.py": "from .core import *\n", "pkg/core.py": STANDS},
        {"pkg/core.py": "def kept(): pass\n"},
        "import pkg\ndef run(): return pkg.old()\n",
        [],
    ),
    "a submodule its package imports no more": (
        {"pkg/__init__.py": "from . import sub\n", "pkg/sub.py": STANDS},
        {"pkg/__init__.py": ""},
        "import pkg\ndef run(): return pkg.sub.old()\n",
        [],
    ),
    "a function named as its submodule": (
        {"pkg/__init__.py": "from .sub import sub\n", "pkg/sub.py": "def sub(): return 1\n"},
        {"pkg/__init__.py": ""},
        "from pkg import sub\ndef run(): return sub()\n",
        [],
    ),
    "a class body's own import": (
        {"mid.py": "from utils import old\nclass Z:\n    from utils import old\n", "utils.py": STANDS},
        {"mid.py": "class Z:\n    from utils import old\n"},
        "import mid\ndef run(): return mid.old()\n",
        [],
    ),
    "a package that binds the name as it runs": (
        {"pkg/__init__.py": "from utils import old\n", "utils.py": STANDS},
        {"pkg/__init__.py": "import utils\nglobals().update(vars(utils))\n"},
        "from pkg import old\ndef run(): return old()\n",
        ["old"],
    ),
    "a module that holds a star too": (
        {"mid.py": "from other import *\nfrom utils import old\n", "other.py": "z = 1\n", "utils.py": STANDS},
        {"mid.py": "from other import *\n"},
        "import mid\ndef run():\n    from mid import old\n    return mid.old()\n",
        [],
    ),
    "a name outside, and a module, by a star": (
        {"mid.py": "from other import *\n", "other.py": "import json\nfrom json import loads\n"},
        {"mid.py": ""},
        "import mid\ndef run(): return mid.json.loads('1'), mid.loads('1')\n",
        [],
    ),
    "a local named as a class of its file": (
        {"user.py": "class User:\n    def old(self): return 1\n"},
        {"user.py": "class User:\n    def __getattr__(self, name): return 1\n"},
        "import user\nfrom user import User\ndef run():\n    User = user.User()\n    return User.old\n",
        ["User.old"],
    ),
}


@pytest.mark.parametrize(("files", "head", "use", "told"), UNTOLD.values(), ids=UNTOLD)
def test_what_diff_reads_otherwise_than_python_a_limit(
    files: dict[str, str], head: dict[str, str | None], use: str, told: list[str], tmp_path: Path
) -> None:
    """Limits, each named in delta.py: review rounds 2 and 3 of 0.5.10. The base runs; the head raises where nothing is
    told, and runs where something is."""
    files = {**files, "use.py": use}
    assert raises(tmp_path / "base", files, ["use"]) == [""]
    assert (raises(tmp_path / "head", applied(files, head), ["use"]) == [""]) == bool(told)
    delta = diff(*changed(files, head))
    assert [one.head.name for one in (*delta.broken_uses, *delta.broken_imports)] == told
    assert (delta.ambiguous, delta.possibly_broken, delta.missing_imports) == ((), (), ())


def test_a_moved_file_with_another_in_its_place_is_read_where_it_went_a_limit(tmp_path: Path) -> None:
    """`moved` says mid.py went to core.py, and a new mid.py stands there: git's own rename detection names no such move
    (review round 3 of 0.5.10)."""
    files = {
        "utils.py": STANDS,
        "mid.py": "from utils import old\n",
        "use.py": "import mid\ndef run(): return mid.old()\n",
    }
    head = {"core.py": files["mid.py"], "mid.py": "x = 1\n"}
    assert raises(tmp_path, applied(files, head), ["use"])[0].startswith("AttributeError")
    assert diff(*changed(files, head), {"mid.py": "core.py"}).broken_uses == ()
    assert [one.lost for one in diff(*changed(files, head)).broken_uses] == ["mid.py::old"]


def test_a_fixture_a_conftest_imports_no_more_is_in_no_list_a_limit(tmp_path: Path) -> None:
    """Pytest finds no `db` and fails the test, its definition still in fx.py (review round 2 of 0.5.10)."""
    files = {
        "fx.py": "import pytest\n@pytest.fixture\ndef db(): return 1\n",
        "conftest.py": "from fx import db\n",
        "test_a.py": "def test_a(db): assert db\n",
    }
    run = [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    write(tmp_path / "base", files)
    write(tmp_path / "head", applied(files, {"conftest.py": ""}))
    ran = [subprocess.run(run, cwd=tmp_path / side, capture_output=True, text=True) for side in ("base", "head")]
    assert [one.returncode for one in ran] == [0, 1] and "fixture 'db' not found" in ran[1].stdout
    assert diff(*changed(files, {"conftest.py": ""})) == Delta()


@pytest.mark.parametrize("core", ["core.py", "core/__init__.py"])
def test_an_import_that_failed_before_the_change_gave_nothing_to_drop(core: str, tmp_path: Path) -> None:
    """A `try:` around it catches it before and after (review round 2 of 0.5.10: broken by the change)."""
    guard = "try:\n    from {} import nope\nexcept ImportError:\n    nope = None\n"
    files = {core: "x = 1\n", "mid.py": guard.format("core").replace("nope = None", "pass")}
    files["use.py"] = guard.format("mid") + "def run(): return nope\n"
    assert (
        raises(tmp_path / "base", files, ["use"]) == raises(tmp_path / "head", files | {"mid.py": ""}, ["use"]) == [""]
    )
    delta = diff(*changed(files, {"mid.py": ""}))
    assert (delta.broken_imports, delta.broken_uses, delta.ambiguous) == ((), (), ())


def test_a_name_two_files_may_give_is_dropped_with_its_import(tmp_path: Path) -> None:
    """Whichever of the two Python took, mid.py gives it no more."""
    files = {f"{root}/pk/core.py": f"def old(): return '{root}'\n" for root in ("one", "two")}
    files |= {"mid.py": "from pk.core import old\n", "test_a.py": "from mid import old\ndef test_a(): assert old()\n"}
    ini = "[pytest]\npythonpath = one two\n"
    run = [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    ran = []
    for side, held in (("base", files), ("head", files | {"mid.py": ""})):
        write(tmp_path / side, held | {"pytest.ini": ini})
        ran.append(subprocess.run(run, cwd=tmp_path / side, capture_output=True, text=True))
    assert ran[0].returncode == 0 and "cannot import name 'old' from 'mid'" in ran[1].stdout
    config = {"pytest.ini": ini}
    base = build(files, commit="b", config=config, tests=looks_like_test)
    head = build(files | {"mid.py": ""}, commit="h", config=config, tests=looks_like_test)
    assert [one.status for one in base.imports if one.path == "mid.py"] == ["ambiguous"]
    assert [(one.head.path, one.lost) for one in diff(base, head).broken_imports] == [("test_a.py", "mid.py::old")]


def test_a_patch_and_a_read_of_one_written_name_are_each_judged_by_what_they_reached(tmp_path: Path) -> None:
    """`mid.old` on an object named as mid.py is lost with its class's, and the patch with mid.py's import."""
    kinds = "class Mid:\n    old = 1\n"
    use = "from kinds import Mid\ndef run(mid: Mid = Mid()): return mid.old\n"
    patch = "from unittest import mock\ndef run(): mock.patch('mid.old').start()\n"
    files = {"kinds.py": kinds, "utils.py": STANDS, "mid.py": "from utils import old\n", "a.py": use, "b.py": patch}
    head = {"kinds.py": "class Mid: pass\n", "mid.py": ""}
    assert all(said.startswith("AttributeError") for said in raises(tmp_path, applied(files, head), ["a", "b"]))
    broken = [(one.head.path, one.lost) for one in diff(*changed(files, head)).broken_uses]
    assert broken == [("a.py", "kinds.py::Mid.old"), ("b.py", "mid.py::old")]
    files["mid.py"] = files["utils.py"]  # a.py's alone, whatever mid.py defines
    broken = [(one.head.path, one.lost) for one in diff(*changed(files, {"kinds.py": head["kinds.py"]})).broken_uses]
    assert broken == [("a.py", "kinds.py::Mid.old")]


def test_an_import_that_reached_nothing_gave_nothing_to_drop() -> None:
    """One that names no file here, a relative one, is asked for no module's name (it raised ValueError)."""
    files = {"mid.py": "from .gone import nope\n", "use.py": "from mid import nope\ndef run(): return nope()\n"}
    delta = diff(*changed(files, {"mid.py": ""}))
    assert (delta.broken_imports, delta.broken_uses, delta.ambiguous) == ((), (), ())


def test_reads_named_as_thousands_of_modules_of_one_name_are_judged_in_time() -> None:
    """`box.os` on an object, beside as many modules `box` that import `os`: 18 s, each read asking each module (review
    round 2 of 0.5.10, measured)."""
    many = 2000
    files = {f"d{i}/box.py": "import os\n" for i in range(many)} | {"kinds.py": "class Box:\n    os = 1\n"}
    files["use.py"] = "from kinds import Box\n" + "".join(f"def f{i}(box: Box): return box.os\n" for i in range(many))
    base, head = changed(files, {"kinds.py": "class Box: pass\n"})
    began = time.process_time()
    delta = diff(base, head)
    assert time.process_time() - began < 5.0
    assert len(delta.broken_uses) == many
    # each read of another name, a kept answer of no use: 3.6 s for as many (review round 3 of 0.5.10, measured)
    files["kinds.py"] = "class Box:\n" + "".join(f"    a{i} = 1\n" for i in range(3 * many))
    files["use.py"] = "from kinds import Box\n" + "".join(
        f"def f{i}(box: Box): return box.a{i}\n" for i in range(3 * many)
    )
    base, head = changed(files, {"kinds.py": "class Box: pass\n"})
    began = time.process_time()
    delta = diff(base, head)
    assert time.process_time() - began < 5.0
    assert len(delta.broken_uses) == 3 * many


ANSWERS = "class User:\n    def __getattr__(self, name): return lambda: 1\n"


@pytest.mark.parametrize(
    ("use", "runs"),
    [
        ("from user import User\ndef run():\n    user = User()\n    return user.old()\n", True),
        ("from user import User\ndef run():\n    user = User()\n    return user.old\n", True),
        (
            "from user import User\nclass A:\n    def __init__(self): self.User = User()\n"
            "    def go(self): return self.User.old()\ndef run(): return A().go()\n",
            True,
        ),
        (
            "from unittest import mock\nfrom user import User as U\ndef run(): mock.patch.object(U, 'old').start()\n",
            False,
        ),
        ("from unittest import mock\nimport user as u\ndef run(): mock.patch.object(u.User, 'old').start()\n", False),
        ("from unittest import mock\ndef run(): mock.patch('user.User.old').start()\n", False),
        ("from user import User as U\ndef run(): return U.old(U())\n", False),
        ("import user\nfrom user import User\ndef run():\n    User = user.User()\n    return User.old()\n", True),
        (
            "from user import User\nclass A:\n    def __init__(self): self.User = User()\n"
            "    def go(self): return self.User.old\ndef run(): return A().go()\n",
            True,
        ),
    ],
    ids=[
        "called",
        "read",
        "an attribute",
        "patched by another name",
        "past a module",
        "patched by text",
        "the class",
        "a local of the class's name",
        "an attribute read",
    ],
)
def test_who_answers_a_removed_member_is_asked_of_what_its_name_is_bound_to(
    use: str, runs: bool, tmp_path: Path
) -> None:
    """Never of how the name is written (adk-review, amb #1721, and review round 1 of 0.5.10): an object named as some
    class is, in any file, was read as the class, and the class under another name as an object."""
    files = {"user.py": "class User:\n    def old(self): return 1\n", "far.py": "class user: pass\n", "use.py": use}
    said = raises(tmp_path / "head", applied(files, {"user.py": ANSWERS}), ["use"])[0]
    assert (said == "") == runs, said
    delta = diff(*changed(files, {"user.py": ANSWERS}))
    assert (len(delta.broken_uses), len(delta.possibly_broken)) == ((0, 1) if runs else (1, 0))


@pytest.mark.parametrize("folder", ["d/xy", "d/x::y"])
def test_a_member_answered_in_a_file_moved_in_a_folder_whose_name_holds_the_id_s_mark_is_a_lead(folder: str) -> None:
    """The id is split at its last `::` (review round 1 of 0.5.10)."""
    files = {f"{folder}/m.py": "class User:\n    def old(self): return 1\ndef run(): return User().old()\n"}
    head = {f"{folder}/m.py": None, f"{folder}/n.py": f"{ANSWERS}def run(): return User().old()\n"}
    delta = diff(*changed(files, head), {f"{folder}/m.py": f"{folder}/n.py"})
    assert (delta.broken_uses, [one.name for one in delta.possibly_broken]) == ((), ["User().old"])


def test_a_module_named_as_a_name_it_dropped_is_read_whole_and_asked_for_nothing(tmp_path: Path) -> None:
    """urllib3's `urllib3.connection.HTTPConnection = ...`, whose connection.py passes a `connection` of another module
    on (a real package, one name dropped at a time): read as asking the module for its own name, it was broken."""
    text = "import pkg.link\ndef run():\n    pkg.link.kept = 1\n    return pkg.link\n"
    files = {"pkg/__init__.py": "", "pkg/util.py": "def link(): pass\n", "use.py": text}
    base, head = {"pkg/link.py": "from .util import link\nkept = 0\n"}, {"pkg/link.py": "kept = 0\n"}
    # aiohttp's patch of `aiohttp.client_reqrep.http`, its http.py's `import http.server` gone (its 549e6a461a)
    files |= {"pkg/far.py": "from . import link\n", "patched.py": PATCHED}
    assert raises(tmp_path, {**files, **head}, ["use", "patched"]) == ["", ""]
    assert diff(*changed({**files, **base}, head)).broken_uses == ()


@pytest.mark.parametrize("module", ["mid.py", "mid/__init__.py"])
def test_a_member_of_what_a_module_gives_is_not_asked_of_the_module(module: str, tmp_path: Path) -> None:
    """`json.loads()` of `from mid import json` asks `json`, whatever `loads` mid.py passed on beside it; and where
    `json` itself is dropped the import is the break, never the use behind it (CPython 3.14: ImportError)."""
    text = "def run():\n    from mid import json\n    return json.loads('1'), json.json\n"
    held = text.replace("json.json", "json.JSONDecoder")
    files = {module: "import json\nfrom json import loads\n", "use.py": text, "held.py": held}
    head = {module: "import json\n"}
    assert raises(tmp_path / "kept", {**files, **head}, ["held"]) == [""]
    assert diff(*changed(files, head)).broken_uses == ()
    assert raises(tmp_path / "gone", {**files, module: ""}, ["held"])[0].startswith("ImportError")
    gone = diff(*changed(files, {module: ""}))
    assert (gone.broken_uses, [one.lost for one in gone.broken_imports]) == ((), [f"{module}::json"] * 2)


@pytest.mark.parametrize("importing", ["from api import mid", "from pkg import mid"])
def test_a_module_another_module_gives_is_asked_for_the_name_it_dropped(importing: str, tmp_path: Path) -> None:
    """Read as a value api.py gives, as `json` of `from mid import json` is, the module was asked for nothing."""
    files = {"utils.py": "def old(): return 1\n", "api.py": "import mid\n", "pkg/__init__.py": "import mid\n"}
    files |= {"use.py": f"{importing}\ndef run():\n    return mid.old()\n"}
    base, head = {"mid.py": "from utils import old\n"}, {"mid.py": ""}
    assert raises(tmp_path / "base", {**files, **base}, ["use"]) == [""]
    assert raises(tmp_path / "head", {**files, **head}, ["use"])[0].startswith("AttributeError")
    broken = diff(*changed({**files, **base}, head)).broken_uses
    assert [(one.head.name, one.lost) for one in broken] == [("mid.old", "mid.py::old")]


def test_a_name_a_package_imports_for_a_type_checker_alone_may_still_be_given(tmp_path: Path) -> None:
    """celery's `from celery import uuid` (its ceb5f96558): the package moved its imports under `TYPE_CHECKING` and
    gives each name from a module object of its own. No graph tells it from one that gives them no more, so neither is
    named broken; an import of one from a plain module stays in `missing_imports`."""
    lazy = (
        "import sys, types, typing\nif typing.TYPE_CHECKING:\n    from json import loads\n"
        "class Lazy(types.ModuleType):\n    def __getattr__(self, name): return getattr(__import__('json'), name)\n"
        "sys.modules[__name__] = Lazy(__name__)\n"
    )
    use = "import {0}\ndef run():\n    from {0} import loads\n    return loads('1'), {0}.loads('1')\n"
    for module, path in (("pkg", "pkg/__init__.py"), ("mid", "mid.py")):
        files = {path: "from json import loads\n", "use.py": use.format(module)}
        assert raises(tmp_path / module, applied(files, {path: lazy}), ["use"]) == [""]
        delta = diff(*changed(files, {path: lazy}))
        assert (delta.broken_uses, delta.broken_imports, delta.ambiguous, delta.possibly_broken) == ((), (), (), ())
        plain = diff(*changed(files, {path: "import typing\nif typing.TYPE_CHECKING:\n    from json import loads\n"}))
        assert (plain.broken_uses, plain.broken_imports) == ((), ())
        assert [one.name for one in plain.missing_imports] == ([] if module == "pkg" else ["loads"])
        inside = "import typing\ndef f():\n    if typing.TYPE_CHECKING:\n        from json import loads\n"
        assert raises(tmp_path / f"{module}in", applied(files, {path: inside}), ["use"])[0].startswith("ImportError")
        broken = diff(*changed(files, {path: inside}))  # a function's own import gives a module's reader nothing
        assert [one.lost for one in (*broken.broken_uses, *broken.broken_imports)] == [f"{path}::loads"] * 2


def test_uses_of_a_name_thousands_of_modules_pass_on_are_judged_in_time() -> None:
    """Looked for in each module that binds `os`, whatever its name, each use cost a walk of them all."""
    files = {f"m{i}.py": "import os\n" for i in range(3000)} | {"box.py": "class Box:\n    os = 1\n"}
    text = "from box import Box\n" + "".join(f"def f{i}(box: Box): return box.os\n" for i in range(3000))
    base, head = changed({**files, "use.py": text}, {"use.py": text.replace(": Box", "")})
    began = time.process_time()
    assert diff(base, head).broken_uses == ()
    assert time.process_time() - began < 5.0


def test_a_name_a_module_moved_with_the_change_drops_is_broken_with_its_path_before(tmp_path: Path) -> None:
    """Git's rename detection says lib/mid.py is core/mid.py now: `lost` is the base's, as any (amb #1182)."""
    text = "from lib import mid\ndef run(): return mid.old()\n"
    files = {"utils.py": STANDS, "lib/mid.py": "from utils import old, kept\n", "use.py": text}
    head = {
        "lib/mid.py": None,
        "core/mid.py": "from utils import kept\n",
        "use.py": text.replace("from lib", "from core"),
    }
    assert raises(tmp_path / "base", files, ["use"]) == [""]
    assert raises(tmp_path / "head", applied(files, head), ["use"])[0].startswith("AttributeError")
    told = diff(*changed(files, head), {"lib/mid.py": "core/mid.py"})
    assert [(one.head.name, one.lost) for one in told.broken_uses] == [("mid.old", "lib/mid.py::old")]
    # Patched on another name of the module, the use reaches nothing at the head: its import says which module it asks.
    patch = "from unittest import mock\nfrom lib import mid as m\ndef run(): mock.patch.object(m, 'old').start()\n"
    files, head = {**files, "use.py": patch}, {**head, "use.py": patch.replace("from lib", "from core")}
    assert raises(tmp_path / "patch", files, ["use"]) == [""]
    assert raises(tmp_path / "patched", applied(files, head), ["use"])[0].startswith("AttributeError")
    told = diff(*changed(files, head), {"lib/mid.py": "core/mid.py"})
    assert [(one.head.name, one.lost) for one in told.broken_uses] == [("m.old", "lib/mid.py::old")]


@pytest.mark.parametrize("importing", ["", "from mid import mid\n"])
def test_a_patch_asks_the_module_it_names_beside_another_of_its_name(importing: str, tmp_path: Path) -> None:
    """app/mid.py passes the same `old` on still: asked alone, it answered for mid.py; and a value of the test's own
    named `mid` is not what the patch's string names (review of 0.5.10's rule by wrong edits: each a miss)."""
    text = f"from unittest import mock\n{importing}def run():\n    with mock.patch('mid.old'): return 1\n"
    passes = "from utils import old\nmid = 1\n"
    files = {"utils.py": STANDS, "app/mid.py": passes, "mid.py": passes, "zoo/mid.py": passes, "use.py": text}
    assert raises(tmp_path / "base", files, ["use"]) == [""]
    assert raises(tmp_path / "head", {**files, "mid.py": "mid = 1\n"}, ["use"])[0].startswith("AttributeError")
    broken = diff(*changed(files, {"mid.py": "mid = 1\n"})).broken_uses
    assert [(one.head.name, one.lost) for one in broken] == [("mid.old", "mid.py::old")]
    assert diff(*changed(files, {"notes.py": ""})).broken_uses == ()
    gone = {path: "mid = 1\n" for path in files if path.endswith("mid.py")}
    for named, module in (("mid.old", "mid.py"), ("zoo.mid.old", "zoo/mid.py")):
        broken = diff(*changed({**files, "use.py": text.replace("mid.old", named)}, gone)).broken_uses
        assert [(one.head.name, one.lost) for one in broken] == [(named, f"{module}::old")]
    beside = {"utils.py": STANDS, "app/mid.py": passes, "test/mid.py": passes, "test/use.py": text}
    broken = diff(*changed(beside, {"test/mid.py": "mid = 1\n"})).broken_uses  # read from the test's own folder
    assert [(one.head.name, one.lost) for one in broken] == [("mid.old", "test/mid.py::old")]


@pytest.mark.parametrize("bound", ["old", "*"])
def test_an_object_s_member_named_as_a_module_and_a_name_it_dropped_is_no_use_of_the_module(bound: str) -> None:
    """`service.old` on an object no type is read of, beside a service.py that passed `old` on: another `old`."""
    user = "class Box:\n    def old(self): pass\ndef run(service: Box): service.old()\n"
    files = {"utils.py": STANDS, "app/service.py": f"from utils import {bound}\n", "use.py": user}
    head = {"app/service.py": "", "use.py": user.replace("service: Box", "service")}
    assert diff(*changed(files, head)).broken_uses == ()


@pytest.mark.parametrize("held", ["mod", "local", "TOP"])
@pytest.mark.parametrize("patched", ["monkeypatch.setattr({0}, 'old', 1)", "mock.patch.object({0}, 'old').start()"])
def test_a_patch_of_a_name_the_module_an_object_holds_lost_is_broken(patched: str, held: str, tmp_path: Path) -> None:
    """Review round 1 of 0.5.7: a fixture's module and one a function returns left no record of a name they lack, and a
    module's own name bound to one was read by the whole name, so `diff` paired the read of it with the patch. Told to
    let it be, the patch runs, and a submodule it names is read as any (pytest 9.2: AttributeError for each)."""
    line = patched.format(held)
    files = {
        "lib/__init__.py": "def old(): pass\n",
        "lib/sub.py": "",
        "conftest.py": "import importlib\nimport pytest\n@pytest.fixture\ndef mod():\n"
        "    return importlib.import_module('lib')\n",
        "test_a.py": "import importlib\nfrom unittest import mock\n"
        "def load(): return importlib.import_module('lib')\nTOP = importlib.import_module('lib')\n"
        f"def test_a(mod, monkeypatch):\n    local = load()\n    {line}\n"
        f"def test_b(mod, monkeypatch):\n    local = load()\n    monkeypatch.setattr({held}, 'old', 1, raising=False)\n"
        f"    monkeypatch.setattr({held}, 'sub', 1, raising=False)\n",
    }
    base, head = changed(files, {"lib/__init__.py": ""})
    write(tmp_path, applied(files, {"lib/__init__.py": ""}))
    run = [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    ran = subprocess.run(run, cwd=tmp_path, capture_output=True, text=True, check=False).stdout
    assert ("AttributeError" in ran, "1 failed, 1 passed" in ran) == (True, True)
    assert [(one.head.user, one.head.line) for one in diff(base, head).broken_uses] == [("test_a", 7)]
    assert {one.user_id for one in head.uses_of("lib/sub.py", tests=True)} == {"test_a.py::test_b"}


@pytest.mark.parametrize(
    "fallback",
    ["    old = None\n", "    from new import old\n", "    pass\ndef __getattr__(name): return name\n"],
    ids=["a value", "another module's", "the module's own getattr"],
)
def test_an_import_behind_one_a_fallback_answers_is_not_broken(fallback: str, tmp_path: Path) -> None:
    """mid.py's own import is listed, as any a `try:` catches is; the name use.py takes is the fallback's."""
    mid = {"mid.py": f"try:\n    from core import old\nexcept ImportError:\n{fallback}"}
    files, head = {**PASSED, **mid, "new.py": "def old(): pass\n"}, {"core.py": "def kept(): pass\n"}
    write(tmp_path, {**files, **head})
    subprocess.run([sys.executable, "-B", "-c", "import last"], cwd=tmp_path, check=True)
    assert [one.head.path for one in diff(*changed(files, head)).broken_imports] == ["mid.py"]


def test_a_name_asked_of_another_module_s_value_reads_the_value_and_never_its_class() -> None:
    files = {
        "lib.py": "class Repo: pass\nENGINE = Repo()\n",
        "use.py": "import lib\ndef run(): return hasattr(lib.ENGINE, 'old')\n",
    }
    held = [(one.name, one.symbol) for one in graph(files).uses if one.user == "run"]
    assert held == [("lib.ENGINE", "lib.py::ENGINE")]


@pytest.mark.parametrize("held", ["lib", "lib.Repo()"])
def test_a_call_of_what_getattr_gives_is_the_call_written_out_a_limit(held: str) -> None:
    """Python calls the default once `old` is gone, and `diff` names the call broken, as it names `x.old()`."""
    lib = "class Repo:\n    def old(self): pass\ndef old(): pass\n"
    use = f"import lib\ndef run():\n    x = {held}\n    return getattr(x, 'old', print)()\n"
    use = use.replace("    x = lib\n", "").replace("getattr(x,", "getattr(lib,") if held == "lib" else use
    delta = diff(*changed({"lib.py": lib, "use.py": use}, {"lib.py": "class Repo: pass\n"}))
    assert [one[:2] for one in uses_of(delta)] == [("use.py", "run")]


def test_a_use_a_change_binds_by_an_import_of_a_module_outside_is_never_broken() -> None:
    """adk-review's measurement (amb #1204): adk_spec e5f11a60c1 replaced graph.py's own `PYTHON` with `from
    codegraph.extract import PYTHON`, and `diff` called each use of it broken, its head outside the repository. The
    name is bound by the import: whether the module outside holds it is not read, and where it does not, the import
    raises, never the use (CPython 3.14: `def cache` replaced by `from functools import cache` runs). An unresolved
    head still breaks."""
    files = {"graph.py": "PYTHON = ('.py', '.pyi')\n\n\ndef cache(f):\n    return f\n\n\n@cache\ndef python(path):\n"}
    files["graph.py"] += "    return path.endswith(PYTHON)\n"
    imported = files["graph.py"].replace("PYTHON = ('.py', '.pyi')\n", "from codegraph.extract import PYTHON\n")
    imported = imported.replace("def cache(f):\n    return f\n", "from functools import cache\n")
    delta = diff(*changed(files, {"graph.py": imported}))
    assert [one.id for one in delta.removed] == ["graph.py::PYTHON", "graph.py::cache"]
    assert (delta.broken_uses, delta.broken_imports) == ((), ())
    gone = files["graph.py"].replace("PYTHON = ('.py', '.pyi')\n", "")
    assert [one.head.name for one in diff(*changed(files, {"graph.py": gone})).broken_uses] == ["PYTHON"]


SPACE = {
    "ws.py": (
        "class Workspace:\n    def __init__(self):\n        self.graphs = {}\n\n    def load(self):\n        pass\n"
    ),
    "calls.py": (
        "from ws import Workspace\n\n\n"
        "def index(workspace: Workspace):\n    workspace.load()\n    return workspace.graphs.items()\n"
    ),
}


def test_the_members_of_a_class_the_change_removes_are_not_broken_one_by_one() -> None:
    """adk-review's measurement (amb #1204): `class Workspace` renamed in codegraph_rag's workspace.py, nothing else,
    made `diff` list each `workspace.graphs` on a parameter declared `Workspace`, 32 of its 45 false records: the object
    is still that class under a new name, and its members run. The break is the class's own name, where it is read:
    the import (CPython 3.14: ImportError at `from ws import Workspace`), a parameter's annotation deferred and never
    broken (review round 3 of 0.4.1). The call left out, `workspace.load()`, is a lead, as `possible_callers` holds it
    (review round 3 of 0.4.1). A member removed from a class that still exists stays broken (AttributeError)."""
    renamed = {"ws.py": SPACE["ws.py"].replace("class Workspace", "class Workspace_x")}
    delta = diff(*changed(SPACE, renamed))
    assert "ws.py::Workspace" in [one.id for one in delta.removed]
    assert [(one.head.name, one.lost) for one in delta.broken_imports] == [("Workspace", "ws.py::Workspace")]
    assert delta.broken_uses == ()
    assert possibly_of(delta) == [("calls.py", "index", "workspace.load")]
    member = {"ws.py": SPACE["ws.py"].replace("def load", "def fetch")}
    assert [(one.head.name, one.lost) for one in diff(*changed(SPACE, member)).broken_uses] == [
        ("workspace.load", "ws.py::Workspace.load")
    ]


THROUGH = {
    "a.py": (
        "class Workspace:\n    @staticmethod\n    def make():\n        pass\n\n\n"
        "def f():\n    return Workspace.make()\n"
    ),
    "b.py": "import a\nfrom a import Workspace as W\n\n\ndef g():\n    return a.Workspace.make(), W.make()\n",
}


def test_a_member_written_through_the_removed_class_s_own_name_is_still_broken() -> None:
    """Review round 2 of 0.4.1 (its probe's first finding): `Workspace.make()` and `a.Workspace.make()`, `Workspace`
    renamed, were reported nowhere, as the members of a class the change removes were left out. Written through the
    class's own name, the use reads that name, which binds nothing (CPython 3.14: NameError, AttributeError: module 'a'
    has no attribute 'Workspace'). An alias's, `W.make()`, stays left out: its import breaks (ImportError)."""
    delta = diff(*changed(THROUGH, {"a.py": THROUGH["a.py"].replace("class Workspace", "class Space")}))
    assert [(one.head.path, one.head.name, one.lost) for one in delta.broken_uses] == [
        ("a.py", "Workspace.make", "a.py::Workspace.make"),
        ("b.py", "a.Workspace.make", "a.py::Workspace.make"),
    ]
    assert [(one.head.path, one.head.bound) for one in delta.broken_imports] == [("b.py", "W")]


TYPED = {
    "ws.py": "class Workspace:\n    pass\n",
    "use.py": (
        "from ws import *\n\n\nclass Box:\n    def __init__(self):\n        self.x: Workspace = 1\n\n\n"
        "def local():\n    y: Workspace = 1\n    z: Workspace\n    return y\n\n\n"
        "def signature(\n    a: Workspace,\n) -> Workspace:\n    return a\n\n\n"
        "def one(): y: Workspace = 1\n\n\nclass Model:\n    w: Workspace = 2\n"
    ),
}


def test_a_function_s_annotation_in_its_body_or_its_signature_is_never_broken() -> None:
    """adk-review's measurement (amb #1204): under a planted rename of `Workspace`, `built: dict[...] = {}` at
    codegraph_rag/workspace.py:235 and `todo: deque[...] = deque(...)` at calls.py:284 were broken, where CPython never
    evaluates an annotation in a function's body: `y: Missing = 1`, a bare `z: Missing` and `self.x: Missing = 1` run
    (CPython 3.14). Review round 3 of 0.4.1 (its probe's fourth finding): a parameter's and a return's were broken,
    where 3.14 defers them, and `def f(x: Missing) -> Missing` is defined and called (CPython 3.14); a one-line
    function's, on its signature's line, so too. Changed by design: this test held a signature's broken. A class body's
    still is, as pydantic and others evaluate those when the class is made."""
    renamed = {"ws.py": "class Space:\n    pass\n"}
    broken = diff(*changed(TYPED, renamed)).broken_uses
    assert [(one.head.user, one.head.line, one.head.name, one.head.kind) for one in broken] == [
        ("Model.w", 25, "Workspace", "annotation")
    ]


def test_a_module_s_own_annotation_is_never_broken_and_a_class_body_s_still_is() -> None:
    """Review round 2 of 0.4.1 (its probe's sixth finding): `x: T = 1` at a module's top, `T` renamed, was broken. Under
    3.14's deferred annotations a module's own annotation raises only where `__annotations__` is read (CPython 3.14:
    `x: Missing = 1` and a bare `w: Missing` run, and so does a dataclass's field `y: Missing = 2`). A class body's
    still breaks, as pydantic and others evaluate those. The annotation's user is the variable it annotates."""
    files = {
        "ws.py": "class Workspace:\n    pass\n",
        "top.py": (
            "from ws import Workspace\n\nx: Workspace = 1\nw: Workspace\n\n\nclass Model:\n    y: Workspace = 2\n"
        ),
    }
    broken = diff(*changed(files, {"ws.py": "class Space:\n    pass\n"})).broken_uses
    assert [(one.head.user, one.head.line, one.head.name, one.head.kind) for one in broken] == [
        ("Model.y", 8, "Workspace", "annotation")
    ]


def test_a_renamed_method_read_and_never_called_is_a_broken_use() -> None:
    """Review round 2 of 0.4.1 (its probe's third finding): `return self.go`, `go` renamed, gave nothing, as the head's
    graph kept no record of a member read its class does not define (CPython 3.14: AttributeError). It keeps one now,
    unresolved, and the base's read pairs with it; the same read where a base outside may define it is no break."""
    files = {"a.py": "class C:\n    def go(self):\n        pass\n\n    def run(self):\n        return self.go\n"}
    delta = diff(*changed(files, {"a.py": files["a.py"].replace("def go", "def went")}))
    assert uses_of(delta) == [("a.py", "C.run", "self.go", 6, 6, "a.py::C.go")]
    based = "from json import JSONDecoder\n\n\n" + files["a.py"].replace("class C:", "class C(JSONDecoder):")
    assert diff(*changed({"a.py": based}, {"a.py": based.replace("def go", "def went")})).broken_uses == ()


SHIM = {
    "m.py": (
        "def old():\n    return 1\n\n\nclass C:\n    def go(self):\n        return 2\n\n    def run(self):\n"
        "        return self.go()\n\n\ndef main():\n    return old()\n"
    ),
    "b.py": "from m import old\nimport m\n\n\ndef run():\n    return old(), m.old()\n",
}


def test_a_name_a_module_s_own_getattr_may_answer_is_a_lead_and_its_import_ambiguous() -> None:
    """Review round 3 of 0.4.1 (its probe's second finding): `def old()` renamed `new`, kept working by a module
    `__getattr__` (PEP 562) that returns it, made `from m import old`, `old()` and `m.old()` broken, where CPython 3.14
    runs them: Python asks it for a name the module binds no way, read from outside it. What it returns is not read,
    so the import is listed apart and each use is a lead. Inside the module a bare `old()` never asks it (NameError),
    nor does `self.go()`, `go` renamed (AttributeError): both stay broken (CPython 3.14)."""
    shim = "\n\ndef __getattr__(name):\n    if name == 'old':\n        return new\n    raise AttributeError(name)\n"
    head = {"m.py": SHIM["m.py"].replace("def old", "def new").replace("def go", "def went") + shim}
    delta = diff(*changed(SHIM, head))
    assert [(one.head.path, one.head.name, one.lost) for one in delta.broken_uses] == [
        ("m.py", "self.go", "m.py::C.go"),
        ("m.py", "old", "m.py::old"),
    ]
    assert delta.broken_imports == ()
    assert [(type(one).__name__, one.head.path, one.head.name, one.lost) for one in delta.ambiguous] == [
        ("BrokenImport", "b.py", "old", "m.py::old")
    ]
    assert possibly_of(delta) == [("b.py", "run", "m.old"), ("b.py", "run", "old")]


WORKSPACE = {
    "a.py": "class Workspace:\n    def graphs(self):\n        return 1\n",
    "b.py": "import a\n\n\ndef f(w: a.Workspace):\n    return w.graphs()\n",
}


def test_a_member_no_class_at_the_head_defines_stays_broken_on_an_object_of_a_removed_class() -> None:
    """Review round 3 of 0.4.1 (its probe's third finding): `class Workspace` renamed `Space` and its `graphs` removed,
    `w.graphs()` on a parameter declared `a.Workspace` was reported nowhere: left out as a member of a removed class,
    and kept out of the leads, though the head's `possible_callers` held it. Left out only where a class at the head
    defines a member of that name, or the removed class had a base outside, which may define it (the object may be of
    the class under a new name), it falls back to the leads; else it stays broken (CPython 3.14: AttributeError:
    'Space' object has no attribute 'graphs'; renamed alone, 1; under `dict`, `w.get('k')` runs dict's)."""
    delta = diff(*changed(WORKSPACE, {"a.py": "class Space:\n    def other(self):\n        return 1\n"}))
    assert [(one.head.path, one.head.name, one.lost) for one in delta.broken_uses] == [
        ("b.py", "w.graphs", "a.py::Workspace.graphs")
    ]
    assert possibly_of(delta) == []
    delta = diff(*changed(WORKSPACE, {"a.py": WORKSPACE["a.py"].replace("class Workspace", "class Space")}))
    assert (delta.broken_uses, possibly_of(delta)) == ((), [("b.py", "f", "w.graphs")])
    based = {
        "a.py": "class Workspace(dict):\n    def get(self, key):\n        return 1\n",
        "b.py": "import a\n\n\ndef f(w: a.Workspace):\n    return w.get('k')\n",
    }
    delta = diff(*changed(based, {"a.py": "class Space(dict):\n    pass\n"}))
    assert (delta.broken_uses, possibly_of(delta)) == ((), [("b.py", "f", "w.get")])


def test_an_import_a_deleted_local_copy_answered_that_the_standard_library_now_answers_is_never_broken() -> None:
    """Review round 3 of 0.4.1 (its probe's first finding): `import json` and `from json import dumps` beside a local
    json.py, deleted, were broken, where CPython 3.14 runs both against the standard library. Any other import that
    now reaches outside stays broken (ModuleNotFoundError where nothing installed answers it, a named limit), as does a
    submodule of a package here named like the library's, which the package's folder alone holds, and a relative one."""
    files = {"a.py": "import json\nfrom json import dumps\n", "json.py": "def dumps():\n    pass\n"}
    delta = diff(*changed(files, {"json.py": None}))
    assert (delta.broken_imports, delta.ambiguous) == ((), ())
    files = {"a.py": "import six\nfrom six import moves\n", "six.py": "moves = 1\n"}
    delta = diff(*changed(files, {"six.py": None}))
    assert [(one.head.module, one.head.name, one.lost) for one in delta.broken_imports] == [
        ("six", "", "six.py"),
        ("six", "moves", "six.py::moves"),
    ]
    files = {"email/__init__.py": "", "email/custom.py": "X = 1\n", "a.py": "from email.custom import X\n"}
    delta = diff(*changed(files, {"email/custom.py": None}))
    assert [(one.head.module, one.lost) for one in delta.broken_imports] == [("email.custom", "email/custom.py::X")]
    files = {"pkg/__init__.py": "", "pkg/old.py": "def f():\n    pass\n", "pkg/b.py": "from .old import f\n"}
    delta = diff(*changed(files, {"pkg/old.py": None}))
    assert [(one.head.module, one.lost) for one in delta.broken_imports] == [(".old", "pkg/old.py::f")]


#: What a call by `getattr` with a default runs, where the object may hold the member, and the lead it stays: the text,
#: the definition CPython 3.14 runs, and who may call it.
HOOKS = {
    "an attribute of no class known": (
        "class Client:\n    def close(self): return 'ran'\n"
        "class Svc:\n    def __init__(self, client): self.client = client\n"
        "    def stop(self): return getattr(self.client, 'close', None)()\n"
        "def run(): return Svc(Client()).stop()\n",
        "Client.close",
        "Svc.stop",
    ),
    "a module's variable of no class known": (
        "class Client:\n    def close(self): return 'ran'\ndef pick(kinds): return kinds[0]()\n"
        "CLIENT = pick([Client])\ndef run(): return getattr(CLIENT, 'close', None)()\n",
        "Client.close",
        "run",
    ),
    "a hook a subclass defines": (
        "class Base:\n    def go(self): return getattr(self, 'setup', lambda: None)()\n"
        "class Child(Base):\n    def setup(self): return 'ran'\n"
        "def run(): return Child().go()\n",
        "Child.setup",
        "Base.go",
    ),
    "a hook a class of a class method's defines": (
        "class Base:\n    @classmethod\n    def go(cls): return getattr(cls, 'setup', lambda: None)()\n"
        "class Child(Base):\n    @classmethod\n    def setup(cls): return 'ran'\n"
        "def run(): return Child.go()\n",
        "Child.setup",
        "Base.go",
    ),
    "a proxy, which answers by __getattr__": (
        "class Repo:\n    def save(self): return 'ran'\n"
        "class Proxy:\n    def __init__(self, inner): self._inner = inner\n"
        "    def __getattr__(self, name): return getattr(self._inner, name)\n"
        "def run():\n    proxy = Proxy(Repo())\n    return getattr(proxy, 'save', None)()\n",
        "Repo.save",
        "run",
    ),
    "a proxy a module holds": (
        "class Repo:\n    def save(self): return 'ran'\n"
        "class Proxy:\n    def __getattr__(self, name): return getattr(Repo(), name)\n"
        "PROXY = Proxy()\ndef run(): return getattr(PROXY, 'save', None)()\n",
        "Repo.save",
        "run",
    ),
    "a hook a subclass answers by __getattr__": (
        "class Repo:\n    def save(self): return 'ran'\n"
        "class Base:\n    def go(self): return getattr(self, 'save', lambda: None)()\n"
        "class Child(Base):\n    def __getattr__(self, name): return getattr(Repo(), name)\n"
        "def run(): return Child().go()\n",
        "Repo.save",
        "Base.go",
    ),
    **{
        f"a hook a subclass of one of two defines, {union}": (
            "class A: pass\nclass B: pass\nclass C(B):\n    def setup(self): return 'ran'\n"
            f"def go(x: {union}): return getattr(x, 'setup', lambda: None)()\ndef run(): return go(C())\n",
            "C.setup",
            "go",
        )
        for union in ("A | B", "B | A")
    },
}


@pytest.mark.parametrize(("text", "ran", "caller"), HOOKS.values(), ids=HOOKS)
def test_a_call_asked_for_by_a_string_stays_a_lead_where_its_object_may_hold_the_member(
    text: str, ran: str, caller: str
) -> None:
    """Review rounds 1 and 2 of 0.5.6: each lost its record, as if the object were known to lack the member."""
    held: dict = {}
    exec(text, held)
    assert held["run"]() == "ran"
    assert [one.user for one in graph({"m.py": text}).possible_callers(f"m.py::{ran}")] == [caller]


#: What may bind `old` in a module only as its code runs, beside or in place of its `def old`.
RUNNING = {"a loop": "for old in [print]: pass\n", "globals()": "def other(): return globals()\n"}


@pytest.mark.parametrize("bound", RUNNING.values(), ids=RUNNING)
def test_a_name_asked_for_by_a_string_is_never_broken_where_its_module_may_bind_it_as_it_runs(bound: str) -> None:
    """Review round 2 of 0.5.6: read as a use of the module's file, as round 1 had it, each was named broken."""
    use = "import lib\ndef run(): return hasattr(lib, 'old'), getattr(lib, 'old', None)\n"
    module = types.ModuleType("lib")
    exec(bound, module.__dict__)
    exec(use.replace("import lib\n", ""), ran := {"lib": module})
    ran["run"]()
    before, after = (
        graph({"lib.py": f"def old(): pass\n{bound}", "use.py": use}),
        graph({"lib.py": bound, "use.py": use}),
    )
    assert diff(before, after).broken_uses == ()
    assert [one.name for one in after.uses if one.user == "run"] == []


#: `old`, a method of `Client` in the base, and the ways a class may answer it at the head once it is gone.
OLD = "class Client:\n    def old(self, *given): return 'ran'\n"
_LATE = (
    "    def {}(self, name):\n        if name != 'old': return object.__getattribute__(self, name)\n"
    "        return lambda *given: 'ran'\n"
)
ANSWERED = {
    "its own __getattr__": f"class Client:\n{_LATE.format('__getattr__')}",
    "its own __getattribute__": f"class Client:\n{_LATE.format('__getattribute__')}",
    "a base's __getattr__": f"class Kind:\n{_LATE.format('__getattr__')}class Client(Kind): pass\n",
}
#: Uses of `old` on an object, which ask the class's `__getattr__`.
ON_AN_OBJECT = {
    "a call": "def run(): return Client().old()\n",
    "a read": "def run():\n    client = Client()\n    kept = client.old\n    return kept()\n",
    "a parameter's": "def go(client: Client): return client.old()\ndef run(): return go(Client())\n",
    "a method's own": "class Sub(Client):\n    def go(self): return self.old()\ndef run(): return Sub().go()\n",
}
#: Uses of `old` that never ask it, and raise.
ON_THE_CLASS = {
    "a call": "def run(): return Client.old(Client())\n",
    "a call by another name": "Kept = Client\ndef run(): return Kept.old(Client())\n",
    "a subclass's": "class Sub(Client): pass\ndef run(): return Sub.old(Sub())\n",
    "super()'s": "class Sub(Client):\n    def go(self): return super().old()\ndef run(): return Sub().go()\n",
    "a patch": "from unittest import mock\ndef run():\n    with mock.patch.object(Client, 'old'): return 'ran'\n",
    "a patch by a string": "from unittest import mock\ndef run():\n    with mock.patch('m.Client.old'): return 'ran'\n",
}


def ran(monkeypatch: pytest.MonkeyPatch, text: str) -> str:
    """What `run()` of a module `m` of this text returns under the running Python."""
    monkeypatch.setitem(sys.modules, "m", module := types.ModuleType("m"))
    exec(text, module.__dict__)
    return module.run()


@pytest.mark.parametrize("use", ON_AN_OBJECT.values(), ids=ON_AN_OBJECT)
@pytest.mark.parametrize("late", ANSWERED.values(), ids=ANSWERED)
def test_a_member_its_object_s_class_may_answer_as_the_code_runs_is_a_lead(
    monkeypatch: pytest.MonkeyPatch, late: str, use: str
) -> None:
    """adk-review's finding (amb #1703), and werkzeug's 0bdf9bac, which put a `__getattr__` in place of the properties
    of `Authorization`: each use of one still ran, and each was named broken. What it returns is not read."""
    assert (ran(monkeypatch, OLD + use), ran(monkeypatch, late + use)) == ("ran", "ran")
    delta = diff(graph({"m.py": OLD + use}), graph({"m.py": late + use}))
    assert (delta.broken_uses, [one.name.rpartition(".")[2] for one in delta.possibly_broken]) == ((), ["old"])
    moved = diff(graph({"m.py": OLD + use}), graph({"n.py": late + use}), {"m.py": "n.py"})
    assert (moved.broken_uses, len(moved.possibly_broken)) == ((), 1)


@pytest.mark.parametrize("use", ON_THE_CLASS.values(), ids=ON_THE_CLASS)
@pytest.mark.parametrize("late", ANSWERED.values(), ids=ANSWERED)
def test_a_member_read_past_the_object_stays_broken_whatever_its_class_answers(
    monkeypatch: pytest.MonkeyPatch, late: str, use: str
) -> None:
    """Python asks a class's `__getattr__` for an object's attribute alone, never for the class's own or `super()`'s."""
    assert ran(monkeypatch, OLD + use) == "ran"
    with pytest.raises(AttributeError):
        ran(monkeypatch, late + use)
    delta = diff(graph({"m.py": OLD + use}), graph({"m.py": late + use}))
    assert ([one.lost for one in delta.broken_uses], delta.possibly_broken) == (["m.py::Client.old"], ())


def test_a_name_its_class_s_own_body_reads_stays_broken_whatever_the_class_answers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A bare name in a class's body is no attribute (NameError)."""
    use = "    kept = old\ndef run(): return Client().kept()\n"
    assert ran(monkeypatch, OLD + use) == "ran"
    late = ANSWERED["its own __getattr__"]
    with pytest.raises(NameError):
        ran(monkeypatch, late + use)
    delta = diff(graph({"m.py": OLD + use}), graph({"m.py": late + use}))
    assert [one.head.name for one in delta.broken_uses] == ["old"]
