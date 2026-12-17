"""A patch's target named by a dotted string, `mock.patch("pkg.mod.func")` or `monkeypatch.setattr("pkg.mod.func", v)`,
is a `read` of what it names, by the string as written; `patch.object(Cls, "m")` a read of the member it names. A test
that still patches a target a change renamed fails as it runs, and a review comparing two graphs names it only where
the graph holds the patch (adk-review, amb #1180; the shape agreed in amb #1187; the owner's approval of 2026-12-09).
Each answer checked against CPython 3.14 and pytest 9.2."""

from __future__ import annotations

from conftest import graph

from codegraph import Graph

LIBRARY = {
    "pkg/__init__.py": "",
    "pkg/mod.py": (
        "import os\n"
        "from abc import ABC\n"
        "def func():\n"
        "    return 1\n"
        "class Thing:\n"
        "    def run(self):\n"
        "        return 2\n"
        "class Open(ABC):\n"
        "    pass\n"
        "client = Thing()\n"
    ),
    "pkg/lazy.py": "def __getattr__(name):\n    return name\n",
}


def reads(g: Graph, path: str) -> list[tuple]:
    """The reads a test file's code makes of names that are dotted strings or members, `(user, line, name, status,
    reached)`: the definition's id, else the file, else the candidates."""
    return [
        (one.user, one.line, one.name, one.status, one.symbol or one.target or one.candidates or "")
        for one in g.uses
        if one.path == path and one.kind == "read" and "." in one.name
    ]


def test_a_dotted_string_mock_patch_takes_is_a_read_of_what_it_names_however_patch_is_bound() -> None:
    """`unittest.mock.patch` as a call, a decorator or a context manager, bound as `mock.patch`, `patch` or
    `unittest.mock.patch`, and the `mock` package's, outside the repository: each a read of what its string names.
    Before, the string was nothing and `mock.patch` an external call alone."""
    files = {
        **LIBRARY,
        "tests/test_mock.py": (
            "from unittest import mock\n"
            "@mock.patch('pkg.mod.func')\n"
            "def test_decorated(patched):\n"
            "    with mock.patch('pkg.mod.func'):\n"
            "        pass\n"
            "    mock.patch('pkg.mod.func').start()\n"
        ),
        "tests/test_patch.py": "from unittest.mock import patch\ndef test_called():\n    patch('pkg.mod.func')\n",
        "tests/test_dotted.py": "import unittest.mock\ndef test_dotted():\n    unittest.mock.patch('pkg.mod.func')\n",
        "tests/test_package.py": "import mock\ndef test_package():\n    mock.patch('pkg.mod.func')\n",
        "tests/test_inner.py": "def test_inner():\n    from unittest import mock as m\n    m.patch('pkg.mod.func')\n",
    }
    g = graph(files)
    func = "pkg/mod.py::func"
    assert reads(g, "tests/test_mock.py") == [
        ("test_decorated", 2, "pkg.mod.func", "local", func),
        ("test_decorated", 4, "pkg.mod.func", "local", func),
        ("test_decorated", 6, "pkg.mod.func", "local", func),
    ]
    assert reads(g, "tests/test_patch.py") == [("test_called", 3, "pkg.mod.func", "local", func)]
    assert reads(g, "tests/test_dotted.py") == [("test_dotted", 3, "pkg.mod.func", "local", func)]
    assert reads(g, "tests/test_package.py") == [("test_package", 3, "pkg.mod.func", "local", func)]
    assert reads(g, "tests/test_inner.py") == [("test_inner", 3, "pkg.mod.func", "local", func)]
    assert Graph.from_json(g.to_json()) == g


def test_monkeypatch_setattr_and_delattr_of_a_dotted_string_read_what_it_names() -> None:
    """pytest's `monkeypatch.setattr("a.b.c", value)` and `monkeypatch.delattr("a.b.c")` take the target from the
    string, in a test or a fixture; a string with a name and a value after it takes no dotted target (pytest reads the
    name on the string object), and is nothing here."""
    files = {
        **LIBRARY,
        "tests/test_monkey.py": (
            "import pytest\n"
            "def test_set(monkeypatch):\n"
            "    monkeypatch.setattr('pkg.mod.func', lambda: 3)\n"
            "    monkeypatch.delattr('pkg.mod.Thing.run', raising=False)\n"
            "    monkeypatch.setattr('pkg.mod', 'func', 3)\n"
            "@pytest.fixture\n"
            "def patched(monkeypatch: pytest.MonkeyPatch):\n"
            "    monkeypatch.setattr('pkg.mod.client', None)\n"
        ),
    }
    assert reads(graph(files), "tests/test_monkey.py") == [
        ("patched", 8, "pkg.mod.client", "local", "pkg/mod.py::client"),
        ("test_set", 3, "pkg.mod.func", "local", "pkg/mod.py::func"),
        ("test_set", 4, "pkg.mod.Thing.run", "local", "pkg/mod.py::Thing.run"),
    ]


def test_a_monkeypatch_declared_as_a_union_patches_as_one_declared_alone_does() -> None:
    """pytest passes its `monkeypatch` whatever the parameter declares: one declared as a union of classes (0.5.1's
    `union` way, amb #1294) patches as `monkeypatch: pytest.MonkeyPatch` does (the 0.5.1 simplify pass: the union
    parameter had lost its patch's read)."""
    files = {
        **LIBRARY,
        "tests/test_monkey.py": (
            "import pytest\nfrom other import Other\n"
            "def test_set(monkeypatch: pytest.MonkeyPatch | Other):\n"
            "    monkeypatch.setattr('pkg.mod.func', lambda: 3)\n"
        ),
    }
    assert reads(graph(files), "tests/test_monkey.py") == [("test_set", 4, "pkg.mod.func", "local", "pkg/mod.py::func")]


def test_monkeypatch_setattr_and_delattr_on_an_object_read_its_member_as_patch_object_does() -> None:
    """`monkeypatch.setattr(obj, "name", value)` and `monkeypatch.delattr(obj, "name")` read `name` looked up on what
    `obj` is, as `patch.object(obj, "name")` does: a module's function, a class's method, an object's of a class here;
    one the target holds no way is kept, unresolved (pytest 9.2 raises AttributeError), outside where a base is; an
    object of no class known is no use. adk-review patches by this form alone, 393 times (amb #1180)."""
    files = {
        **LIBRARY,
        "tests/test_object.py": (
            "from pkg import mod\n"
            "from pkg.mod import Open, Thing\n"
            "def test_object(monkeypatch, made):\n"
            "    monkeypatch.setattr(mod, 'func', lambda: 3)\n"
            "    monkeypatch.setattr(Thing, 'run', lambda self: 3)\n"
            "    monkeypatch.delattr(Thing, 'run')\n"
            "    monkeypatch.setattr(mod, 'missing', 3)\n"
            "    monkeypatch.setattr(Open, 'missing', 3)\n"
            "    thing = Thing()\n"
            "    monkeypatch.setattr(thing, 'missing', 3)\n"
            "    monkeypatch.setattr(made, 'run', 3)\n"
        ),
        "tests/test_helper.py": (
            "from pkg import mod\ndef helper(monkeypatch):\n    monkeypatch.setattr(mod, 'func', 3)\n"
        ),
    }
    g = graph(files)
    assert reads(g, "tests/test_object.py") == [
        ("test_object", 4, "mod.func", "local", "pkg/mod.py::func"),
        ("test_object", 5, "Thing.run", "local", "pkg/mod.py::Thing.run"),
        ("test_object", 6, "Thing.run", "local", "pkg/mod.py::Thing.run"),
        ("test_object", 7, "mod.missing", "unresolved", ""),
        ("test_object", 8, "Open.missing", "external", ""),
        ("test_object", 10, "thing.missing", "unresolved", ""),
    ]
    assert reads(g, "tests/test_helper.py") == []


def test_mocker_patch_and_patch_object_read_what_they_name() -> None:
    """pytest-mock's `mocker.patch("a.b.c")` and `mocker.patch.object(target, "m")`, `mocker` requested by a test."""
    files = {
        **LIBRARY,
        "tests/test_mocker.py": (
            "from pkg.mod import Thing\n"
            "def test_mocker(mocker):\n"
            "    mocker.patch('pkg.mod.func')\n"
            "    mocker.patch.object(Thing, 'run')\n"
        ),
    }
    assert reads(graph(files), "tests/test_mocker.py") == [
        ("test_mocker", 3, "pkg.mod.func", "local", "pkg/mod.py::func"),
        ("test_mocker", 4, "Thing.run", "local", "pkg/mod.py::Thing.run"),
    ]


def test_patch_object_reads_a_member_of_a_class_here_or_of_a_module_object() -> None:
    """`patch.object(target, "m")` reads `m` looked up on what `target` is, as a member is read: a class's, a module's,
    an object's of a class here; one the target holds no way is kept, unresolved, as patching it raises AttributeError
    (CPython 3.14). An object of no class known, a factory's, is no use, as any member read of it is (ruview's
    archive/v1 tests read 15 so, `CSIExtractor` a variable)."""
    files = {
        **LIBRARY,
        "tests/test_object.py": (
            "from unittest.mock import patch\n"
            "from pkg import mod\n"
            "from pkg.mod import Thing\n"
            "def test_object(made):\n"
            "    patch.object(Thing, 'run')\n"
            "    patch.object(mod, 'func')\n"
            "    patch.object(mod, 'missing')\n"
            "    patch.object(Thing, 'missing')\n"
            "    thing = Thing()\n"
            "    patch.object(thing, 'run')\n"
            "    patch.object(thing, 'missing')\n"
            "    patch.object(made, 'run')\n"
            "    other = mod.func()\n"
            "    patch.object(other, 'run')\n"
        ),
    }
    assert reads(graph(files), "tests/test_object.py") == [
        ("test_object", 5, "Thing.run", "local", "pkg/mod.py::Thing.run"),
        ("test_object", 6, "mod.func", "local", "pkg/mod.py::func"),
        ("test_object", 7, "mod.missing", "unresolved", ""),
        ("test_object", 8, "Thing.missing", "unresolved", ""),
        ("test_object", 10, "thing.run", "local", "pkg/mod.py::Thing.run"),
        ("test_object", 11, "thing.missing", "unresolved", ""),
    ]


def test_a_patch_string_reaches_a_module_a_function_a_method_a_variable_s_member_or_outside() -> None:
    """The string read as `mock.patch` reads it (`pkgutil.resolve_name`): its longest module imported from the test's
    file, then the names and members past it. A member of a variable's value is a read of the variable and, where a
    constructor at the module's top made it (`client = Thing()`, codegraph 0.5.0, item 1), of its class's member, as
    `mock.patch` reads it on the object; a module outside the repository, or a name an outside module binds, as an
    import of it reads."""
    files = {
        **LIBRARY,
        "tests/test_reach.py": (
            "from unittest import mock\n"
            "def test_reach():\n"
            "    mock.patch('pkg.mod')\n"
            "    mock.patch('pkg.mod.func')\n"
            "    mock.patch('pkg.mod.Thing.run')\n"
            "    mock.patch('pkg.mod.client.run')\n"
            "    mock.patch('os.path.exists')\n"
            "    mock.patch('pkg.mod.os.getcwd')\n"
        ),
    }
    assert reads(graph(files), "tests/test_reach.py") == [
        ("test_reach", 3, "pkg.mod", "local", "pkg/mod.py"),
        ("test_reach", 4, "pkg.mod.func", "local", "pkg/mod.py::func"),
        ("test_reach", 5, "pkg.mod.Thing.run", "local", "pkg/mod.py::Thing.run"),
        ("test_reach", 6, "pkg.mod.client", "local", "pkg/mod.py::client"),
        ("test_reach", 6, "pkg.mod.client.run", "local", "pkg/mod.py::Thing.run"),
        ("test_reach", 7, "os.path.exists", "external", ""),
        ("test_reach", 8, "pkg.mod.os.getcwd", "local", "pkg/mod.py"),
    ]


def test_a_renamed_patch_target_is_kept_as_an_unresolved_read() -> None:
    """A name the module binds no way, or a member no class here defines, raises AttributeError as the patch starts
    (CPython 3.14): the read is kept, unresolved, never dropped, so that a comparison of two graphs finds it broken;
    outside where the class has a base outside, which may define it; a module that defines `__getattr__` may answer
    any name, and `mock.patch` creates a builtin's name on a module (`"pkg.mod.open"`, the standard library's tests
    5 times), so each read is of the module's file."""
    files = {
        **LIBRARY,
        "tests/test_renamed.py": (
            "from unittest import mock\n"
            "def test_renamed(monkeypatch):\n"
            "    mock.patch('pkg.mod.old')\n"
            "    mock.patch('pkg.mod.Thing.old')\n"
            "    mock.patch('pkg.mod.Open.old')\n"
            "    mock.patch('pkg.lazy.anything')\n"
            "    mock.patch('pkg.gone.func')\n"
            "    monkeypatch.setattr('pkg.mod.old', 1)\n"
            "    mock.patch('pkg.mod.open')\n"
        ),
    }
    assert reads(graph(files), "tests/test_renamed.py") == [
        ("test_renamed", 3, "pkg.mod.old", "unresolved", ""),
        ("test_renamed", 4, "pkg.mod.Thing.old", "unresolved", ""),
        ("test_renamed", 5, "pkg.mod.Open.old", "external", ""),
        ("test_renamed", 6, "pkg.lazy.anything", "local", "pkg/lazy.py"),
        ("test_renamed", 7, "pkg.gone.func", "unresolved", ""),
        ("test_renamed", 8, "pkg.mod.old", "unresolved", ""),
        ("test_renamed", 9, "pkg.mod.open", "local", "pkg/mod.py"),
    ]


def test_a_target_that_is_no_literal_dotted_name_or_a_callee_that_is_no_patch_is_nothing() -> None:
    """Never guessed: a target that is no literal, no dotted name or a single name (`mock.patch` refuses it), and a
    callee no import makes `unittest.mock`'s or the `mock` package's (a function of the file's, a helper module here,
    an HTTP client's `patch`, a name two imports bind, or one a star import may bind), give no read."""
    files = {
        **LIBRARY,
        "tests/helpers.py": "def patch(target):\n    return target\n",
        "tests/test_none.py": (
            "from unittest import mock\n"
            "import requests\n"
            "def test_none(name):\n"
            "    mock.patch(name)\n"
            "    mock.patch('pkg mod')\n"
            "    mock.patch('pkg')\n"
            "    requests.patch('pkg.mod.func')\n"
        ),
        "tests/test_own.py": "def patch(x):\n    return x\ndef test_own():\n    patch('pkg.mod.func')\n",
        "tests/test_helper.py": "from tests.helpers import patch\ndef test_helper():\n    patch('pkg.mod.func')\n",
        "tests/test_twice.py": (
            "try:\n    from unittest import mock\nexcept ImportError:\n    from tests import helpers as mock\n"
            "def test_twice():\n    mock.patch('pkg.mod.func')\n"
        ),
        "tests/test_star.py": (
            "from unittest import mock\nfrom tests.stars import *\ndef test_star():\n    mock.patch('pkg.mod.func')\n"
        ),
        "tests/stars.py": "mock = None\n",
        "tests/mock.py": "def patch(target):\n    return target\n",
        "tests/test_local_mock.py": "import mock\ndef test_local():\n    mock.patch('pkg.mod.func')\n",
        "tests/test_control.py": "from unittest import mock\ndef test_control():\n    mock.patch('pkg.mod.func')\n",
    }
    g = graph(files)
    names = ("tests/test_none.py", "tests/test_own.py", "tests/test_helper.py", "tests/test_twice.py")
    for path in (*names, "tests/test_star.py", "tests/test_local_mock.py"):
        assert [one for one in reads(g, path) if one[2].startswith("pkg")] == [], path
    assert reads(g, "tests/test_control.py") == [("test_control", 3, "pkg.mod.func", "local", "pkg/mod.py::func")]
    del files["tests/stars.py"], files["tests/mock.py"]
    unshadowed = graph({**files, "tests/stars.py": "other = None\n"})
    assert len(reads(unshadowed, "tests/test_star.py")) == len(reads(unshadowed, "tests/test_local_mock.py")) == 1


def test_a_fixture_here_named_monkeypatch_or_mocker_shadows_pytest_s_and_patches_nothing() -> None:
    """`monkeypatch` and `mocker` are pytest's own and pytest-mock's only where a test or a fixture requests them and
    no fixture here answers the request: a conftest.py's of that name is what pytest passes (`--fixtures-per-test`),
    and a parameter of a function that is no test or fixture requests nothing."""
    files = {
        **LIBRARY,
        "tests/conftest.py": "import pytest\n@pytest.fixture\ndef mocker():\n    return None\n",
        "tests/test_shadowed.py": (
            "import pytest\n"
            "@pytest.fixture\n"
            "def monkeypatch():\n"
            "    return None\n"
            "def test_shadowed(monkeypatch, mocker):\n"
            "    monkeypatch.setattr('pkg.mod.func', 1)\n"
            "    mocker.patch('pkg.mod.func')\n"
        ),
        "tests/test_helper_param.py": "def helper(monkeypatch):\n    monkeypatch.setattr('pkg.mod.func', 1)\n",
        "tests/test_nested.py": (
            "def test_nested():\n    def inner(monkeypatch):\n        monkeypatch.setattr('pkg.mod.func', 1)\n"
        ),
        "tests/test_control.py": "def test_control(monkeypatch):\n    monkeypatch.setattr('pkg.mod.func', 1)\n",
    }
    g = graph(files)
    for path in ("tests/test_shadowed.py", "tests/test_helper_param.py", "tests/test_nested.py"):
        assert [one for one in reads(g, path) if one[2].startswith("pkg")] == [], path
    assert reads(g, "tests/test_control.py") == [("test_control", 2, "pkg.mod.func", "local", "pkg/mod.py::func")]


def test_used_by_holds_a_patching_test_and_callers_does_not() -> None:
    """A patch reads its target and replaces it, never calls it: `used_by` of the patched function holds the test, so
    a change of it reaches the test, and `callers` does not."""
    files = {
        **LIBRARY,
        "tests/test_used.py": "from unittest import mock\ndef test_used():\n    mock.patch('pkg.mod.func')\n",
    }
    g = graph(files)
    assert g.used_by("pkg/mod.py::func", tests=True) == ("tests/test_used.py::test_used",)
    assert g.callers("pkg/mod.py::func", tests=True) == ()


def test_a_patch_told_to_create_or_not_to_raise_reads_its_target_and_is_no_use_where_only_its_last_part_is_missing():
    """Review round 1 of 0.4.1: `create=True` (`mock.patch`, `patch.object`) and `raising=False` (`monkeypatch`) make a
    missing target or let it be, so the patch runs (pytest 9.2, CPython 3.14): it reads what it names where that is
    found, and is no use where its last part is missing, never an unresolved read a comparison of two graphs calls
    broken. Only the last part: a module or class before it is still imported or read whatever they say, and its
    patch raises (AttributeError, ImportError), so that read stays unresolved. A value not known, or `**` keywords that
    may hold one, may say so too; `create=False` and `raising=True` say what the default does."""
    files = {
        **LIBRARY,
        "tests/test_lenient.py": (
            "from unittest import mock\n"
            "from pkg import mod\n"
            "def test_lenient(monkeypatch, flag, more):\n"
            "    mock.patch('pkg.mod.func', create=True)\n"
            "    mock.patch('pkg.mod.old', create=True)\n"
            "    mock.patch('pkg.mod.Thing.old', create=True)\n"
            "    mock.patch.object(mod.Thing, 'old', create=True)\n"
            "    monkeypatch.setattr('pkg.mod.old', 1, raising=False)\n"
            "    monkeypatch.setattr(mod, 'old', 1, raising=False)\n"
            "    monkeypatch.delattr('pkg.mod.old', raising=False)\n"
            "    mock.patch('pkg.mod.old', create=flag)\n"
            "    mock.patch('pkg.mod.old', **more)\n"
            "    mock.patch('pkg.gone.func', create=True)\n"
            "    mock.patch('pkg.mod.Gone.old', create=True)\n"
            "    mock.patch('pkg.mod.old', create=False)\n"
            "    monkeypatch.setattr('pkg.mod.old', 1, raising=True)\n"
        ),
    }
    assert [one for one in reads(graph(files), "tests/test_lenient.py") if not one[2].startswith("mod.Thing.")] == [
        ("test_lenient", 4, "pkg.mod.func", "local", "pkg/mod.py::func"),
        ("test_lenient", 7, "mod.Thing", "local", "pkg/mod.py::Thing"),
        ("test_lenient", 13, "pkg.gone.func", "unresolved", ""),
        ("test_lenient", 14, "pkg.mod.Gone.old", "unresolved", ""),
        ("test_lenient", 15, "pkg.mod.old", "unresolved", ""),
        ("test_lenient", 16, "pkg.mod.old", "unresolved", ""),
    ]
    assert [one for one in reads(graph(files), "tests/test_lenient.py") if one[2].startswith("mod.Thing.")] == []


PASSED_REPO = {
    "pkg/__init__.py": "",
    "pkg/repo.py": (
        "class Repo:\n    def go(self):\n        pass\ndef make():\n    return Repo()\n"
        "def replace(x: Repo) -> Repo:\n    return x\n"
    ),
}


def test_a_lenient_patch_of_what_a_passing_call_returns_is_no_use_where_its_member_is_missing() -> None:
    """Review round 1 of 0.5.2, checked under pytest 9.2: a patch told to let a missing member be (`raising=False`,
    `create=True`) of what `typing.cast` or `copy.copy` returns runs, as on any object, and is no use (`build` raised
    IndexError, reading the object with no member); one that is not raises AttributeError, and is kept, unresolved."""
    files = {
        **PASSED_REPO,
        "tests/test_passed.py": (
            "import copy\nfrom typing import cast\nfrom unittest import mock\nfrom pkg.repo import Repo, make\n"
            "def test_lenient(monkeypatch):\n"
            "    y = cast(Repo, make())\n"
            "    monkeypatch.setattr(y, 'missing', 1, raising=False)\n"
            "    z = copy.copy(Repo())\n"
            "    monkeypatch.setattr(z, 'gone', 1, raising=False)\n"
            "    mock.patch.object(z, 'old', create=True)\n"
            "    monkeypatch.setattr(z, 'nope', 1)\n"
        ),
    }
    assert reads(graph(files), "tests/test_passed.py") == [("test_lenient", 11, "z.nope", "unresolved", "")]


def test_a_patch_of_what_a_function_here_named_like_a_passing_one_returns_keeps_its_target() -> None:
    """Review round 1 of 0.5.2, checked under CPython 3.14: where the callee is a function here named like one of the
    standard library's that return what they are given (`replace`), its call's object is read, and a patch's target
    is kept as one: a member the class lacks raises AttributeError, and is kept, unresolved (it left no record, so a
    comparison of two graphs never found it)."""
    files = {
        **PASSED_REPO,
        "tests/test_named.py": (
            "from unittest import mock\nfrom pkg.repo import Repo, replace\n"
            "def test_named_alike():\n"
            "    r = replace(Repo())\n"
            "    mock.patch.object(r, 'missing')\n"
            "    mock.patch.object(r, 'go')\n"
            "    mock.patch.object(r, 'old', create=True)\n"
        ),
    }
    assert reads(graph(files), "tests/test_named.py") == [
        ("test_named_alike", 5, "r.missing", "unresolved", ""),
        ("test_named_alike", 6, "r.go", "local", "pkg/repo.py::Repo.go"),
    ]
