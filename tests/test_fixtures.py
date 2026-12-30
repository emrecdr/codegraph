"""pytest's fixtures as uses: a test or a fixture that requests a fixture runs it, so a change to what the fixture calls
reaches the test. Each rule checked against pytest 9.2's own `--fixtures-per-test`, on the same layout."""

from __future__ import annotations

import pytest
from conftest import graph

from codegraph import Graph, build, link
from codegraph.extract import extract

#: The layout checked against pytest: which fixture each test gets.
CHECKED = {
    "app/__init__.py": "",
    "app/db.py": "def connect():\n    return 1\ndef close():\n    return 2\n",
    "conftest.py": (
        "import pytest\n"
        "from app.db import connect\n"
        "@pytest.fixture\n"
        "def db():\n"
        "    return connect()\n"
        "@pytest.fixture(autouse=True)\n"
        "def everywhere():\n"
        "    return 1\n"
        "@pytest.fixture\n"
        "def uses_db(db):\n"
        "    return db\n"
    ),
    "tests/conftest.py": (
        "import pytest\n"
        "@pytest.fixture()\n"
        "def db(db):\n"
        "    return db\n"
        "@pytest.fixture(name='client')\n"
        "def make_client():\n"
        "    return 'client'\n"
    ),
    "tests/sub/conftest.py": "import pytest\n@pytest.fixture(autouse=True)\ndef sub_only():\n    return 2\n",
    "tests/helpers.py": "import pytest\n@pytest.fixture\ndef imported_one():\n    return 'imported'\n",
    "tests/test_rules.py": (
        "import pytest\n"
        "from app.db import close\n"
        "from tests.helpers import imported_one\n"
        "pytestmark = pytest.mark.usefixtures('client')\n"
        "@pytest.fixture\n"
        "def db():\n"
        "    return close()\n"
        "def test_module_wins(db):\n"
        "    pass\n"
        "def test_renamed(client):\n"
        "    pass\n"
        "@pytest.mark.usefixtures('uses_db')\n"
        "def test_by_string():\n"
        "    pass\n"
        "@pytest.mark.parametrize('db', ['param'])\n"
        "def test_parametrized(db):\n"
        "    pass\n"
        "def test_imported(imported_one):\n"
        "    pass\n"
        "def test_builtins_and_a_plugin_s(tmp_path, monkeypatch, request, mocker, linecomp, LineMatcher):\n"
        "    pass\n"
        "class TestInClass:\n"
        "    @pytest.fixture\n"
        "    def db(self):\n"
        "        return 'class'\n"
        "    def test_class_wins(self, db):\n"
        "        pass\n"
        "def helper(db):\n"
        "    return db\n"
    ),
    "tests/sub/test_deep.py": "def test_folder_conftest_chain(db):\n    pass\n",
    "test_top.py": "def test_top(db):\n    pass\n",
}


def requested(g: Graph, user: str) -> list[tuple]:
    """A definition's fixture requests, each `(name, status, fixture)`."""
    return sorted((one.name, one.status, one.symbol) for one in g.uses if one.user_id == user and one.kind == "fixture")


def test_a_parameter_requests_the_nearest_fixture_of_its_name_as_pytest_resolves_it() -> None:
    """pytest: the test's class first, then its module, then conftest.py in its folder and in each folder above; a
    fixture requesting its own name takes the next one up."""
    g = graph(CHECKED)
    assert requested(g, "tests/test_rules.py::test_module_wins") == [("db", "local", "tests/test_rules.py::db")]
    assert requested(g, "tests/test_rules.py::TestInClass.test_class_wins") == [
        ("db", "local", "tests/test_rules.py::TestInClass.db")
    ]
    assert requested(g, "tests/sub/test_deep.py::test_folder_conftest_chain") == [
        ("db", "local", "tests/conftest.py::db")
    ]
    assert requested(g, "tests/conftest.py::db") == [("db", "local", "conftest.py::db")]
    assert requested(g, "test_top.py::test_top") == [("db", "local", "conftest.py::db")]


def test_a_file_at_a_path_git_never_lists_is_no_folder_s_conftest() -> None:
    """A file at a path git never lists is listed, never read, and never a test's conftest.py: `a/conftest.py/.`, whose
    parts are `a/conftest.py`'s, hid that conftest's fixtures from the tests below it (the simplify pass of 0.4.0, as
    pytest's fixtures came to read link's own index of conftest.py files, which holds the paths git lists alone)."""
    files = {
        "a/conftest.py": "import pytest\n@pytest.fixture\ndef db():\n    return 1\n",
        "a/test_x.py": "def test_x(db):\n    pass\n",
        "a/conftest.py/.": "",
    }
    assert requested(graph(files), "a/test_x.py::test_x") == [("db", "local", "a/conftest.py::db")]


def test_a_fixture_is_named_by_name_and_found_where_its_module_imports_it() -> None:
    """pytest registers `name='client'` as `client`, never `make_client`, and reads a module's namespace, so a fixture
    imported there is one of the module's (`--fixtures-per-test`: `imported_one @ tests/helpers.py`)."""
    g = graph(CHECKED)
    assert requested(g, "tests/test_rules.py::test_renamed") == [("client", "local", "tests/conftest.py::make_client")]
    assert requested(g, "tests/test_rules.py::test_imported") == [
        ("imported_one", "local", "tests/helpers.py::imported_one")
    ]


def test_usefixtures_and_pytestmark_request_by_string_and_parametrize_s_names_request_nothing() -> None:
    """`@pytest.mark.usefixtures('uses_db')` requests it; `pytestmark = pytest.mark.usefixtures('client')` requests it
    for every test of the module, as the module's own code; a name `parametrize` gives is a value, never a fixture."""
    g = graph(CHECKED)
    assert requested(g, "tests/test_rules.py::test_by_string") == [("uses_db", "local", "conftest.py::uses_db")]
    assert ("client", "local", "tests/conftest.py::make_client") in requested(g, "tests/test_rules.py")
    assert requested(g, "tests/test_rules.py::test_parametrized") == []


def test_self_and_pytest_s_own_fixtures_reach_nothing_and_a_plugin_s_is_unresolved() -> None:
    """`tmp_path`, `monkeypatch`, `request`, and the pytester plugin's `linecomp` and `LineMatcher` (the docs pass of
    0.4.0: missing, they read unresolved) are pytest's own, no code here; `mocker`, defined nowhere here, may be a
    plugin's or one `pytest_plugins` names, which are not followed: unresolved, so the answer is "at least"."""
    g = graph(CHECKED)
    assert requested(g, "tests/test_rules.py::test_builtins_and_a_plugin_s") == [("mocker", "unresolved", "")]


def test_an_autouse_fixture_is_used_by_each_test_module_in_its_scope() -> None:
    """One use for each test module under its conftest.py, by the module's own code, standing for every test in it:
    pytest runs `sub_only` for tests/sub's tests alone, `everywhere` for all."""
    g = graph(CHECKED)
    assert ("everywhere", "local", "conftest.py::everywhere") in requested(g, "test_top.py")
    assert ("sub_only", "local", "tests/sub/conftest.py::sub_only") not in requested(g, "test_top.py")
    assert ("sub_only", "local", "tests/sub/conftest.py::sub_only") in requested(g, "tests/sub/test_deep.py")


def test_only_tests_and_fixtures_request_fixtures() -> None:
    """A test file's helper with a parameter named as a fixture requests nothing, and nor does a `test_` function in a
    file the caller's rule marks no test, nor one decorated by a `fixture` that is not pytest's."""
    files = {
        **CHECKED,
        "app/checks.py": "def test_db(db):\n    return db\n",
        "tests/test_own.py": "from tests.deco import fixture\n@fixture\ndef notone(db):\n    return db\n",
        "tests/deco.py": "def fixture(f):\n    return f\n",
    }
    g = graph(files)
    assert requested(g, "tests/test_rules.py::helper") == []
    assert requested(g, "app/checks.py::test_db") == []
    assert requested(g, "tests/test_own.py::notone") == []


def test_callers_of_a_fixture_are_the_tests_that_request_it_and_used_by_walks_through_it() -> None:
    """The owner's question, which tests a change affects: a change to `app/db.py::connect` reaches the conftest's `db`
    fixture and, through it, the tests that request it, as `used_by(..., tests=True, transitive=True)` walks every test
    file's code, a fixture in conftest.py among them; with tests left apart, no test, and no fixture."""
    g = graph(CHECKED)
    assert "tests/sub/test_deep.py::test_folder_conftest_chain" not in {
        one.user_id for one in g.callers("conftest.py::db")
    }
    assert {one.user_id for one in g.callers("conftest.py::db", tests=True)} == {
        "conftest.py::uses_db",
        "test_top.py::test_top",
        "tests/conftest.py::db",
    }
    reached = g.used_by("app/db.py::connect", tests=True, transitive=True)
    assert {"test_top.py::test_top", "tests/sub/test_deep.py::test_folder_conftest_chain"} <= set(reached)
    assert "tests/test_rules.py::test_by_string" in reached  # through uses_db, which requests db
    assert g.used_by("app/db.py::connect", transitive=True) == ()


def test_a_fixture_s_own_requests_are_read_from_where_it_is_defined() -> None:
    """A limit, named in the guide: pytest resolves a fixture's requests from the requesting test, so `uses_db` in the
    top conftest.py takes tests/test_rules.py's `db` for that module's tests (`--fixtures-per-test`); the graph reads it
    from where `uses_db` is defined, the top conftest.py's `db`."""
    g = graph(CHECKED)
    assert requested(g, "conftest.py::uses_db") == [("db", "local", "conftest.py::db")]


def test_fixture_uses_read_back() -> None:
    g = build(CHECKED, commit="c")
    assert any(one.kind == "fixture" for one in g.uses)
    assert Graph.from_json(g.to_json()) == g


SHAPES = {
    "conftest.py": (
        "import pytest\n@pytest.fixture\ndef db():\n    return 1\n@pytest.fixture\ndef opt():\n    return 2\n"
    ),
    "test_shapes.py": (
        "import pytest\n"
        "from unittest import mock\n"
        "SHAPES = pytest.mark.parametrize('symbols', [1, 2])\n"
        "def test_default_is_no_request(db, opt='default'):\n"
        "    pass\n"
        "def test_positional_only(db, /, other):\n"
        "    pass\n"
        "@mock.patch('os.getcwd')\n"
        "def test_patched(mock_getcwd, db):\n"
        "    pass\n"
        "@mock.patch('os.getcwd', new=lambda: 'x')\n"
        "def test_patched_with_new(db):\n"
        "    pass\n"
        "@SHAPES\n"
        "def test_named_mark(symbols, db):\n"
        "    pass\n"
        "class TestK:\n"
        "    @staticmethod\n"
        "    def test_static(db):\n"
        "        pass\n"
    ),
}


def test_the_parameters_pytest_reads_as_requests_are_those_it_names() -> None:
    """pytest's `getfuncargnames`: a parameter with a default is no request, nor a positional-only one; a method's
    first is its object's, but a static method's; the first a `mock.patch` decorator injects, where it gives no `new`,
    are mocks; and a `parametrize` mark bound to a name at the module's top (`SHAPES`) gives its names as values. Each
    checked with pytest 9.2's `--fixtures-per-test`: every test here takes `db` alone (adk_audit's tests/test_triage.py
    names its mark so; netlens's 64 `mock_*` parameters are `mock.patch`'s)."""
    g = graph(SHAPES)
    for name in ("test_default_is_no_request", "test_patched", "test_patched_with_new", "test_named_mark"):
        assert requested(g, f"test_shapes.py::{name}") == [("db", "local", "conftest.py::db")], name
    assert requested(g, "test_shapes.py::test_positional_only") == [("other", "unresolved", "")]
    assert requested(g, "test_shapes.py::TestK.test_static") == [("db", "local", "conftest.py::db")]


def test_hypothesis_s_given_arguments_are_no_requests() -> None:
    """Hypothesis's `@given` fills a test's parameters, by keyword and the rightmost ones by position, and hides them
    from pytest: arjancodes-examples' `@given(integers(...))` on `test_team_size(team_size)` requests nothing."""
    g = graph(
        {
            "conftest.py": "import pytest\n@pytest.fixture\ndef db():\n    return 1\n",
            "test_h.py": (
                "from hypothesis import given, strategies as st\n"
                "@given(st.integers())\n"
                "def test_positional(db, size):\n"
                "    pass\n"
                "@given(soup=st.text())\n"
                "def test_keyword(soup, db):\n"
                "    pass\n"
            ),
        }
    )
    assert requested(g, "test_h.py::test_positional") == [("db", "local", "conftest.py::db")]
    assert requested(g, "test_h.py::test_keyword") == [("db", "local", "conftest.py::db")]


def test_uses_of_a_definition_are_the_records_used_by_reads() -> None:
    """The records behind `used_by`'s answer, each saying how it reaches the definition (a call, a fixture request):
    codegraph_rag's calls.py matched records to `used_by`'s users by hand (the function-impact work asked)."""
    g = graph(CHECKED)
    found = g.uses_of("conftest.py::db", tests=True)
    assert {one.user_id for one in found} == set(g.used_by("conftest.py::db", tests=True))
    assert {one.kind for one in found} == {"fixture"} and list(found) == sorted(found)
    assert g.uses_of("conftest.py::db") == ()  # tests left apart, as used_by leaves them
    assert [one.name for one in g.uses_of("app/db.py::connect", tests=True)] == ["connect"]


def test_a_fixture_s_name_that_is_no_identifier_puts_no_text_in_the_graph() -> None:
    """Review round 1 of 0.4.0 (F2): a `name=` string went into the graph as written, so an autouse fixture's put its
    text in `to_json()` and in the facts codegraph_rag keeps. pytest 9.2 runs it for every test below it
    (`--fixtures-per-test`: `token=s3cr3t-value here -- tests/conftest.py:2`); the graph keeps that run, by the
    function's own name, and no text of the string."""
    conftest = "import pytest\n@pytest.fixture(name='token=s3cr3t-value here', autouse=True)\ndef _env():\n    pass\n"
    files = {"tests/conftest.py": conftest, "tests/test_a.py": "def test_a():\n    pass\n"}
    g = graph(files)
    assert "s3cr3t" not in g.to_json()
    assert "s3cr3t" not in repr(extract("tests/conftest.py", conftest))
    assert requested(g, "tests/test_a.py") == [("_env", "local", "tests/conftest.py::_env")]


def test_a_class_s_usefixtures_takes_the_class_s_own_fixture_first() -> None:
    """Review round 1 of 0.4.0 (F4): a `usefixtures` mark on a test class, or its own `pytestmark`, was read from the
    module, past the class's own fixture. pytest 9.2 (`--fixtures-per-test`): `setup -- test_x.py:7` for TestX's test
    and `setup -- test_x.py:14` for TestY's, each its class's; a class with none of its own takes the module's."""
    files = {
        "test_x.py": (
            "import pytest\n"
            "@pytest.fixture\n"
            "def setup():\n"
            "    return 'module'\n"
            "@pytest.mark.usefixtures('setup')\n"
            "class TestX:\n"
            "    @pytest.fixture\n"
            "    def setup(self):\n"
            "        return 'class'\n"
            "    def test_a(self):\n"
            "        pass\n"
            "class TestY:\n"
            "    pytestmark = pytest.mark.usefixtures('setup')\n"
            "    @pytest.fixture\n"
            "    def setup(self):\n"
            "        return 'class'\n"
            "    def test_b(self):\n"
            "        pass\n"
            "@pytest.mark.usefixtures('setup')\n"
            "class TestZ:\n"
            "    def test_c(self):\n"
            "        pass\n"
        ),
    }
    g = graph(files)
    assert requested(g, "test_x.py::TestX") == [("setup", "local", "test_x.py::TestX.setup")]
    assert requested(g, "test_x.py::TestY") == [("setup", "local", "test_x.py::TestY.setup")]
    assert requested(g, "test_x.py::TestZ") == [("setup", "local", "test_x.py::setup")]


def test_a_test_in_a_nested_class_takes_an_enclosing_class_s_fixture_before_the_module_s() -> None:
    """Review round 1 of 0.4.0 (F5): only the innermost class and its bases were read, then the module. pytest 9.2
    (`--fixtures-per-test`): `outer_fix -- test_n.py:6`, TestOuter's, for TestInner's test."""
    files = {
        "test_n.py": (
            "import pytest\n"
            "@pytest.fixture\n"
            "def outer_fix():\n"
            "    return 'module'\n"
            "class TestOuter:\n"
            "    @pytest.fixture\n"
            "    def outer_fix(self):\n"
            "        return 'outer'\n"
            "    class TestInner:\n"
            "        def test_b(self, outer_fix):\n"
            "            pass\n"
        ),
    }
    assert requested(graph(files), "test_n.py::TestOuter.TestInner.test_b") == [
        ("outer_fix", "local", "test_n.py::TestOuter.outer_fix")
    ]


def test_no_conftest_above_the_file_that_configures_pytest_is_read() -> None:
    """Review round 1 of 0.4.0 (F6): pytest reads no conftest.py above its `confcutdir`, the folder of the file that
    configures it by default, and the walk climbed to the tree's top. pytest 9.2 given sub/test_a.py, sub/pytest.ini
    its configuration: `fixture 'x' not found`; sub/conftest.py, in that folder, is read (`y -- conftest.py:2`). With
    no configuration, the walk climbs to the top, as before."""
    files = {
        "conftest.py": "import pytest\n@pytest.fixture\ndef x():\n    return 1\n",
        "sub/conftest.py": "import pytest\n@pytest.fixture\ndef y():\n    return 2\n",
        "sub/test_a.py": "def test_a(x, y):\n    pass\n",
    }
    configured = build(files, commit="c", config={"sub/pytest.ini": "[pytest]\n"})
    assert requested(configured, "sub/test_a.py::test_a") == [
        ("x", "unresolved", ""),
        ("y", "local", "sub/conftest.py::y"),
    ]
    assert requested(build(files, commit="c"), "sub/test_a.py::test_a") == [
        ("x", "local", "conftest.py::x"),
        ("y", "local", "sub/conftest.py::y"),
    ]


def test_an_indirect_parametrize_still_requests_its_fixture() -> None:
    """Review round 1 of 0.4.0 (F7): a name `parametrize` passes to a fixture (`indirect=True`, or in its `indirect`
    list) still runs that fixture, and every name was read as a value. pytest 9.2 (`--fixtures-per-test`): `db` for
    each test here but test_direct, and `other` for none. An `indirect` that is no literal `True`, `False` or list of
    strings (a name, a `**` mapping) may make any name a fixture's: its request is kept, so the answer stays "at
    least"."""
    files = {
        "test_ind.py": (
            "import pytest\n"
            "@pytest.fixture\n"
            "def db(request):\n"
            "    return request.param\n"
            "@pytest.fixture\n"
            "def other(request):\n"
            "    return request.param\n"
            "FLAG = True\n"
            "OPTIONS = {'indirect': True}\n"
            "@pytest.mark.parametrize('db', ['a', 'b'], indirect=True)\n"
            "def test_x(db):\n"
            "    pass\n"
            "@pytest.mark.parametrize('db, other', [('a', 'b')], indirect=['db'])\n"
            "def test_list(db, other):\n"
            "    pass\n"
            "@pytest.mark.parametrize('db', ['a'], indirect=('db',))\n"
            "def test_tuple(db):\n"
            "    pass\n"
            "@pytest.mark.parametrize('db', ['a'], indirect=FLAG)\n"
            "def test_unknown(db):\n"
            "    pass\n"
            "@pytest.mark.parametrize('db', ['a'], **OPTIONS)\n"
            "def test_splat(db):\n"
            "    pass\n"
            "@pytest.mark.parametrize('db', ['a'], indirect=False)\n"
            "def test_direct(db):\n"
            "    pass\n"
            "@pytest.mark.parametrize('db', ['a'], indirect=True)\n"
            "class TestD:\n"
            "    def test_n(self, db):\n"
            "        pass\n"
            "INDIRECT = pytest.mark.parametrize('db', ['a'], indirect=True)\n"
            "@INDIRECT\n"
            "def test_named(db):\n"
            "    pass\n"
        ),
    }
    g = graph(files)
    for name in ("test_x", "test_list", "test_tuple", "test_unknown", "test_splat", "TestD.test_n", "test_named"):
        assert requested(g, f"test_ind.py::{name}") == [("db", "local", "test_ind.py::db")], name
    assert requested(g, "test_ind.py::test_direct") == []


def test_a_fixture_named_by_no_identifier_takes_no_request_of_its_function_s_name() -> None:
    """Review round 2 of 0.4.0 (G1): round 1's F2 fix read a `name=` that is no identifier as none, so the fixture took
    the requests of its function's name, which pytest never sends it, in its module or where one imports it. pytest 9.2
    (`--fixtures-per-test`): `db -- tests/conftest.py:2` for test_x and test_y; for test_z, `fixture 'runs' not found`,
    and `db-real -- tests/test_c.py:2`, an autouse one, which still runs, by its function's name (F2)."""
    files = {
        "tests/conftest.py": "import pytest\n@pytest.fixture\ndef db():\n    return 1\n",
        "tests/test_a.py": (
            "import pytest\n@pytest.fixture(name='db-real')\ndef db():\n    return 2\ndef test_x(db):\n    pass\n"
        ),
        "tests/test_b.py": "from test_a import db\ndef test_y(db):\n    pass\n",
        "tests/test_c.py": (
            "import pytest\n@pytest.fixture(name='db-real', autouse=True)\ndef runs():\n    return 3\n"
            "def test_z(runs):\n    pass\n"
        ),
    }
    g = graph(files)
    assert requested(g, "tests/test_a.py::test_x") == [("db", "local", "tests/conftest.py::db")]
    assert requested(g, "tests/test_b.py::test_y") == [("db", "local", "tests/conftest.py::db")]
    assert requested(g, "tests/test_c.py::test_z") == [("runs", "unresolved", "")]
    assert requested(g, "tests/test_c.py") == [("runs", "local", "tests/test_c.py::runs")]
    assert "db-real" not in g.to_json()


def test_pytest_asyncio_s_fixture_is_a_fixture() -> None:
    """Review round 2 of 0.4.0 (G2): only `pytest.fixture` made a fixture, so an async one `pytest_asyncio.fixture`
    marks was passed over, and a farther `pytest.fixture` of its name answered. pytest-asyncio 1.5.0 on pytest 9.2
    (`--fixtures-per-test`): `client -- test_a.py:3` for test_x, `client -- test_b.py:6` and `other -- test_b.py:3`
    for test_y; its `fixture` wraps pytest's, `name=` and `autouse=` among its arguments."""
    files = {
        "conftest.py": "import pytest\n@pytest.fixture\ndef client():\n    return 'conftest'\n",
        "test_a.py": (
            "import pytest\nimport pytest_asyncio\n@pytest_asyncio.fixture\nasync def client():\n    return 'module'\n"
            "@pytest.mark.asyncio\nasync def test_x(client):\n    pass\n"
        ),
        "test_b.py": (
            "import pytest\nfrom pytest_asyncio import fixture\n@fixture(name='other')\nasync def make_other():\n"
            "    return 'b'\n@fixture()\nasync def client():\n    return 'b'\n@pytest.mark.asyncio\n"
            "async def test_y(client, other):\n    pass\n"
        ),
    }
    g = graph(files)
    assert requested(g, "test_a.py::test_x") == [("client", "local", "test_a.py::client")]
    assert requested(g, "test_b.py::test_y") == [
        ("client", "local", "test_b.py::client"),
        ("other", "local", "test_b.py::make_other"),
    ]


#: Review round 2 of 0.4.0 (G3): a `usefixtures` mark on a base class, which pytest 9.2 gives each test class below it
#: through the MRO, wherever the base is defined (`--fixtures-per-test` on this layout).
INHERITED = {
    "tests/conftest.py": (
        "import pytest\n@pytest.fixture\ndef db():\n    return 1\n@pytest.fixture\ndef cache():\n    return 2\n"
    ),
    "tests/helpers.py": "import pytest\n@pytest.mark.usefixtures('cache')\nclass Remote:\n    pass\n",
    "tests/test_a.py": (
        "import pytest\n"
        "from helpers import Remote\n"
        "@pytest.mark.usefixtures('db')\n"
        "class Base:\n"
        "    pass\n"
        "class Middle(Base):\n"
        "    pytestmark = [pytest.mark.usefixtures('cache')]\n"
        "class TestA(Base):\n"
        "    def test_x(self):\n"
        "        pass\n"
        "class TestOwn(Base):\n"
        "    @pytest.fixture\n"
        "    def db(self):\n"
        "        return 'own'\n"
        "    def test_own(self):\n"
        "        pass\n"
        "class TestDeep(Middle):\n"
        "    def test_deep(self):\n"
        "        pass\n"
        "class TestRemote(Remote):\n"
        "    def test_remote(self):\n"
        "        pass\n"
        "@pytest.mark.usefixtures('db')\n"
        "class TestBase:\n"
        "    def test_base(self):\n"
        "        pass\n"
        "@pytest.mark.usefixtures('db')\n"
        "class TestChild(TestBase):\n"
        "    def test_child(self):\n"
        "        pass\n"
    ),
}


def test_a_base_class_s_usefixtures_mark_is_each_test_class_s_below_it() -> None:
    """Review round 2 of 0.4.0 (G3): a class's mark was kept only where the class is a test class, so a base's was lost.
    pytest 9.2 (`--fixtures-per-test`): `db -- tests/conftest.py:2` for test_x, `db -- tests/test_a.py:12`, the
    class's own, for test_own, `cache` and `db` for test_deep, `cache` for test_remote, whose base another module
    defines, and `db` for test_base and test_child. Each is the test class's request, looked up from it, once a name:
    TestChild's own mark and TestBase's name one fixture."""
    g = graph(INHERITED)
    conftest_db = ("db", "local", "tests/conftest.py::db")
    assert requested(g, "tests/test_a.py::TestA") == [conftest_db]
    assert requested(g, "tests/test_a.py::TestOwn") == [("db", "local", "tests/test_a.py::TestOwn.db")]
    assert requested(g, "tests/test_a.py::TestDeep") == [("cache", "local", "tests/conftest.py::cache"), conftest_db]
    assert requested(g, "tests/test_a.py::TestRemote") == [("cache", "local", "tests/conftest.py::cache")]
    assert requested(g, "tests/test_a.py::TestBase") == [conftest_db]
    assert requested(g, "tests/test_a.py::TestChild") == [conftest_db]
    assert requested(g, "tests/test_a.py::Base") == requested(g, "tests/helpers.py::Remote") == []


def test_a_pytestmark_s_parametrize_names_request_nothing() -> None:
    """Review round 2 of 0.4.0 (G4): a module's or a class's `pytestmark` was read for its `usefixtures` marks alone, so
    a name its `parametrize` gives read as a request. pytest 9.2 (`--fixtures-per-test`): `y` and `z` for test_before,
    which the module's mark parametrizes though it comes first, `z` alone for TestC's test, `y` and `z` for TestD's,
    and `w`, which `indirect` passes to its fixture, `y` and `z` for TestW's."""
    conftest = "".join(f"@pytest.fixture\ndef {name}(request):\n    return 1\n" for name in "xyzw")
    files = {
        "tests/conftest.py": f"import pytest\n{conftest}",
        "tests/test_a.py": (
            "import pytest\n"
            "def test_before(x, y):\n"
            "    pass\n"
            "pytestmark = [pytest.mark.parametrize('x', [5, 6]), pytest.mark.usefixtures('z')]\n"
            "class TestC:\n"
            "    pytestmark = [pytest.mark.parametrize('y', [7])]\n"
            "    def test_c(self, x, y):\n"
            "        pass\n"
            "class TestD:\n"
            "    def test_d(self, x, y):\n"
            "        pass\n"
            "class TestW:\n"
            "    pytestmark = pytest.mark.parametrize('w', [1], indirect=True)\n"
            "    def test_w(self, x, y, w):\n"
            "        pass\n"
        ),
    }
    g = graph(files)
    y, w = ("y", "local", "tests/conftest.py::y"), ("w", "local", "tests/conftest.py::w")
    assert requested(g, "tests/test_a.py::test_before") == [y]
    assert requested(g, "tests/test_a.py::TestC.test_c") == []
    assert requested(g, "tests/test_a.py::TestD.test_d") == [y]
    assert requested(g, "tests/test_a.py::TestW.test_w") == [w, y]
    assert requested(g, "tests/test_a.py") == [("z", "local", "tests/conftest.py::z")]


def test_a_fixture_s_name_a_module_binds_two_ways_is_unknown() -> None:
    """Review round 2 of 0.4.0 (G5): a module's own fixture stood over an import of its name, though Python, and so
    pytest, keeps the last binding: `db -- tests/helpers.py:2` for test_x and test_c, `db -- tests/test_b.py:3` for
    test_b (pytest 9.2, `--fixtures-per-test`). Which binds last is not followed, as for any name a module binds two
    ways (`_Index._bound_again`): the request reads unresolved, never the module's or a conftest.py's. A star run
    before the definition is rebound by it, as link reads every name: test_d takes the module's."""
    helpers = "import pytest\n@pytest.fixture\ndef db():\n    return 1\n"
    own = "@pytest.fixture\ndef db():\n    return 2\n"
    files = {
        "tests/conftest.py": helpers,
        "tests/helpers.py": helpers,
        "tests/test_a.py": f"import pytest\n{own}from helpers import db\ndef test_x(db):\n    pass\n",
        "tests/test_b.py": f"import pytest\nfrom helpers import db\n{own}def test_b(db):\n    pass\n",
        "tests/test_c.py": f"import pytest\n{own}from helpers import *\ndef test_c(db):\n    pass\n",
        "tests/test_d.py": f"import pytest\nfrom helpers import *\n{own}def test_d(db):\n    pass\n",
    }
    g = graph(files)
    for name in ("test_a.py::test_x", "test_b.py::test_b", "test_c.py::test_c"):
        assert requested(g, f"tests/{name}") == [("db", "unresolved", "")], name
    assert requested(g, "tests/test_d.py::test_d") == [("db", "local", "tests/test_d.py::db")]


@pytest.mark.parametrize("folder", ["d/xy", "d/x::y"])
def test_a_fixture_a_star_may_bind_again_is_unknown_in_a_folder_whose_name_holds_the_id_s_mark(folder: str) -> None:
    """An id is split at its last `::`, as a path may hold one (review round 1 of 0.5.10)."""
    box = "import pytest\n@pytest.fixture\ndef box(): return 1\n"
    files = {f"{folder}/test_a.py": f"{box}from fx import *\ndef test_a(box): pass\n", f"{folder}/fx.py": box}
    assert [one.status for one in graph(files).uses if one.kind == "fixture"] == ["unresolved"]


def test_a_base_class_s_parametrize_mark_gives_each_class_below_it_its_values() -> None:
    """Review round 3 of 0.4.0 (H1): a class's `parametrize` mark, a decorator or its `pytestmark`, was read for the
    functions in its own body alone, where pytest gives a class's marks to each class below it, through the MRO, so a
    name it gives a subclass's test was read as a request of a conftest.py's fixture. pytest 9.2
    (`--fixtures-per-test`): no fixture for test_q, test_r, test_i (a class around it inherits the mark) and test_f,
    whose fixture `f` takes the value; `x` for test_s, whose base another module defines and parametrizes `y`, and for
    test_t, whose base passes `x` to the fixture (`indirect`)."""
    files = {
        "tests/conftest.py": (
            "import pytest\n@pytest.fixture\ndef x():\n    return 0\n@pytest.fixture\ndef y():\n    return 0\n"
        ),
        "tests/helpers.py": "import pytest\n@pytest.mark.parametrize('y', [8])\nclass Far:\n    pass\n",
        "tests/test_a.py": (
            "import pytest\n"
            "from helpers import Far\n"
            "@pytest.mark.parametrize('x', [1, 2])\n"
            "class TestP:\n"
            "    pass\n"
            "class TestQ(TestP):\n"
            "    def test_q(self, x):\n"
            "        pass\n"
            "class Plain:\n"
            "    pytestmark = pytest.mark.parametrize('x', [3])\n"
            "class TestR(Plain):\n"
            "    def test_r(self, x):\n"
            "        pass\n"
            "class TestS(Far):\n"
            "    def test_s(self, x, y):\n"
            "        pass\n"
            "class TestOuter(Plain):\n"
            "    class TestInner:\n"
            "        def test_i(self, x):\n"
            "            pass\n"
            "@pytest.mark.parametrize('x', [1], indirect=True)\n"
            "class Ind:\n"
            "    pass\n"
            "class TestT(Ind):\n"
            "    def test_t(self, x):\n"
            "        pass\n"
            "class TestF(Plain):\n"
            "    @pytest.fixture\n"
            "    def f(self, x):\n"
            "        return x\n"
            "    def test_f(self, f):\n"
            "        pass\n"
        ),
    }
    g = graph(files)
    x = ("x", "local", "tests/conftest.py::x")
    for name in ("TestQ.test_q", "TestR.test_r", "TestOuter.TestInner.test_i", "TestF.f"):
        assert requested(g, f"tests/test_a.py::{name}") == [], name
    assert requested(g, "tests/test_a.py::TestS.test_s") == [x]
    assert requested(g, "tests/test_a.py::TestT.test_t") == [x]
    assert requested(g, "tests/test_a.py::TestF.test_f") == [("f", "local", "tests/test_a.py::TestF.f")]


def test_a_star_import_passes_a_fixture_on_by_the_name_its_module_binds_it_by() -> None:
    """Review round 3 of 0.4.0 (H2): a star import passed a fixture on by its pytest name, where a star passes a
    module's names, by the name each is bound by, and pytest reads the fixture from the name it is bound by. pytest 9.2
    (`--fixtures-per-test`): `db -- tests/conftest.py:2` for test_x and test_b (`_db` is private), `_x --
    tests/helpers.py:5` for test_x, `db -- tests/helpers.py:2` for test_a (bound as `db_fixture`), `thing --
    tests/conftest.py:5` for test_c (bound as `_hidden`), and `_y` and `z` from tests/listed.py for test_d, whose
    `__all__` lists `x` and `_w`."""
    files = {
        "tests/conftest.py": "".join(
            f"@pytest.fixture\ndef {name}():\n    return 0\n" for name in ("db", "thing", "_x", "_y", "z")
        ).join(["import pytest\n", ""]),
        "tests/helpers.py": (
            "import pytest\n@pytest.fixture(name='db')\ndef _db():\n    return 1\n"
            "@pytest.fixture(name='_x')\ndef x():\n    return 1\n@pytest.fixture\ndef thing():\n    return 1\n"
        ),
        "tests/listed.py": (
            "import pytest\n__all__ = ['x', '_w']\n"
            "@pytest.fixture(name='_y')\ndef x():\n    return 1\n@pytest.fixture(name='z')\ndef _w():\n    return 1\n"
        ),
        "tests/mid.py": "from helpers import _db as db_fixture\n",
        "tests/mid2.py": "from helpers import _db\n",
        "tests/mid3.py": "from helpers import thing as _hidden\n",
        "tests/test_x.py": "from helpers import *\ndef test_x(db, _x):\n    pass\n",
        "tests/test_a.py": "from mid import *\ndef test_a(db):\n    pass\n",
        "tests/test_b.py": "from mid2 import *\ndef test_b(db):\n    pass\n",
        "tests/test_c.py": "from mid3 import *\ndef test_c(thing):\n    pass\n",
        "tests/test_d.py": "from listed import *\ndef test_d(_y, z):\n    pass\n",
    }
    g = graph(files)
    db = ("db", "local", "tests/conftest.py::db")
    assert requested(g, "tests/test_x.py::test_x") == [("_x", "local", "tests/helpers.py::x"), db]
    assert requested(g, "tests/test_a.py::test_a") == [("db", "local", "tests/helpers.py::_db")]
    assert requested(g, "tests/test_b.py::test_b") == [db]
    assert requested(g, "tests/test_c.py::test_c") == [("thing", "local", "tests/conftest.py::thing")]
    assert requested(g, "tests/test_d.py::test_d") == [
        ("_y", "local", "tests/listed.py::x"),
        ("z", "local", "tests/listed.py::_w"),
    ]


def test_a_module_s_or_an_outer_class_s_usefixtures_is_looked_up_from_each_test_s_class() -> None:
    """Review round 3 of 0.4.0 (H3): a module's `pytestmark` usefixtures, or a test class's, was looked up from the
    module, or from the class, where pytest looks it up from each test, so a fixture of its name on the test's own
    class, a base of it or a class nearer it was passed over. pytest 9.2 (`--fixtures-per-test`): `a --
    tests/test_m1.py:4`, TestC's, for test_x and none of the conftest's `a` in test_m1; TestC's for test_x and the
    conftest's for test_top in test_m2; TestInner's for test_in and the conftest's for test_out in test_m3; Base's for
    test_d and the conftest's for test_e in test_m4. The mark is the module's, or the class's, request where the
    test's class finds what it finds, and the test class's, at its first line, where it finds another."""
    fixture = "    @pytest.fixture\n    def a(self):\n        return 'class'\n"
    marked = "import pytest\npytestmark = pytest.mark.usefixtures('a')\n"
    files = {
        "tests/conftest.py": "import pytest\n@pytest.fixture\ndef a():\n    return 0\n",
        "tests/test_m1.py": f"{marked}class TestC:\n{fixture}    def test_x(self):\n        pass\n",
        "tests/test_m2.py": (
            f"{marked}class TestC:\n{fixture}    def test_x(self):\n        pass\ndef test_top():\n    pass\n"
        ),
        "tests/test_m3.py": (
            "import pytest\n@pytest.mark.usefixtures('a')\nclass TestOuter:\n    class TestInner:\n"
            f"{fixture.replace('    ', '        ')}        def test_in(self):\n            pass\n"
            "    def test_out(self):\n        pass\n"
        ),
        "tests/test_m4.py": (
            f"{marked}class Base:\n{fixture}class TestD(Base):\n    def test_d(self):\n        pass\n"
            "class TestE:\n    def test_e(self):\n        pass\n"
        ),
    }
    g = graph(files)
    conftest = [("a", "local", "tests/conftest.py::a")]
    assert requested(g, "tests/test_m1.py") == []
    assert requested(g, "tests/test_m1.py::TestC") == [("a", "local", "tests/test_m1.py::TestC.a")]
    assert requested(g, "tests/test_m2.py") == conftest
    assert requested(g, "tests/test_m2.py::TestC") == [("a", "local", "tests/test_m2.py::TestC.a")]
    assert requested(g, "tests/test_m3.py::TestOuter") == conftest
    assert requested(g, "tests/test_m3.py::TestOuter.TestInner") == [
        ("a", "local", "tests/test_m3.py::TestOuter.TestInner.a")
    ]
    assert requested(g, "tests/test_m4.py") == conftest
    assert requested(g, "tests/test_m4.py::TestD") == [("a", "local", "tests/test_m4.py::Base.a")]
    assert requested(g, "tests/test_m4.py::TestE") == []


def test_a_class_s_fixtures_are_looked_up_in_python_s_method_order() -> None:
    """Review round 3 of 0.4.0 (H4): a class's bases were read breadth first, and those on one line in the order of
    their names, where pytest reads a class's attributes, in Python's method order (C3). pytest 9.2
    (`--fixtures-per-test`): `f -- tests/test_a.py:3`, A's, for test_d (TestD(B, C), B(A)); Z's for test_e (TestE(Z,
    Y)); and R's for test_g (TestG(P, R), P(A), R(A)), which breadth first also read. Where a class writes a base that
    is no class here before one that is (`L4(E1, L2)`), Python's order may hang on that base's own bases, not read:
    given tests/ext.py's `class E0` and `class E1(E0)`, pytest takes L0's `f` for test_x, where C3 over the classes here
    alone takes L2's, so a name two lines define reads unknown there; L0's alone defines it for test_y."""

    def fixture(cls: str, base: str = "") -> str:
        return f"class {cls}{base}:\n    @pytest.fixture\n    def f(self):\n        return '{cls}'\n"

    files = {
        "tests/conftest.py": "import pytest\n@pytest.fixture\ndef f():\n    return 0\n",
        "tests/test_a.py": (
            "import pytest\n"
            f"{fixture('A')}class B(A):\n    pass\n{fixture('C')}"
            "class TestD(B, C):\n    def test_d(self, f):\n        pass\n"
            f"{fixture('Z')}{fixture('Y')}"
            "class TestE(Z, Y):\n    def test_e(self, f):\n        pass\n"
            f"class P(A):\n    pass\n{fixture('R', '(A)')}"
            "class TestG(P, R):\n    def test_g(self, f):\n        pass\n"
        ),
    }
    files["tests/test_b.py"] = (
        "import pytest\nfrom ext import E0, E1\n"
        f"{fixture('L2')}class L4(E1, L2):\n    pass\n{fixture('L0', '(E0)')}"
        "class TestX(L4, L0):\n    def test_x(self, f):\n        pass\n"
        "class TestY(L0, E1):\n    def test_y(self, f):\n        pass\n"
    )
    g = graph(files)
    assert requested(g, "tests/test_a.py::TestD.test_d") == [("f", "local", "tests/test_a.py::A.f")]
    assert requested(g, "tests/test_a.py::TestE.test_e") == [("f", "local", "tests/test_a.py::Z.f")]
    assert requested(g, "tests/test_a.py::TestG.test_g") == [("f", "local", "tests/test_a.py::R.f")]
    assert requested(g, "tests/test_b.py::TestX.test_x") == [("f", "unresolved", "")]
    assert requested(g, "tests/test_b.py::TestY.test_y") == [("f", "local", "tests/test_b.py::L0.f")]


def test_a_usefixtures_mark_bound_to_a_name_requests_where_the_name_is_applied() -> None:
    """Review round 3 of 0.4.0 (H6): a `usefixtures` mark bound to a name at the module's top (`USE_DB =
    pytest.mark.usefixtures('db')`, as pytest's documentation shows) was read as no mark where the name is applied, a
    decorator or in a `pytestmark`, so its request was lost. pytest 9.2 (`--fixtures-per-test`): `db --
    tests/conftest.py:2` for test_a, test_c, test_d and test_m."""
    files = {
        "tests/conftest.py": "import pytest\n@pytest.fixture\ndef db():\n    return 0\n",
        "tests/test_h6.py": (
            "import pytest\nUSE_DB = pytest.mark.usefixtures('db')\n@USE_DB\ndef test_a():\n    pass\n"
            "@USE_DB\nclass TestC:\n    def test_c(self):\n        pass\n"
            "class TestD:\n    pytestmark = [USE_DB]\n    def test_d(self):\n        pass\n"
        ),
        "tests/test_h6m.py": (
            "import pytest\nUSE_DB = pytest.mark.usefixtures('db')\npytestmark = USE_DB\ndef test_m():\n    pass\n"
        ),
    }
    g = graph(files)
    db = [("db", "local", "tests/conftest.py::db")]
    assert requested(g, "tests/test_h6.py::test_a") == db
    assert requested(g, "tests/test_h6.py::TestC") == db
    assert requested(g, "tests/test_h6.py::TestD") == db
    assert requested(g, "tests/test_h6m.py") == db


def test_a_fixture_s_decorator_bound_to_a_name_makes_a_fixture_where_the_name_is_applied() -> None:
    """Review round 3 of 0.4.0 (H7): a function a `pytest.fixture(...)` bound to a name at the module's top marks
    (`module_fixture = pytest.fixture(scope='module')`, then `@module_fixture`) was no fixture, so a request of its name
    went to a conftest.py's. pytest 9.2 (`--fixtures-per-test`): `x -- tests/test_h7.py:4` and `y --
    tests/test_h7.py:7` for test_x, by the stored call's `name=`; `runs`, autouse by the stored call's `autouse=`, and
    the conftest's `x` for test_b."""
    files = {
        "tests/conftest.py": (
            "import pytest\n@pytest.fixture\ndef x():\n    return 0\n@pytest.fixture\ndef y():\n    return 0\n"
        ),
        "tests/test_h7.py": (
            "import pytest\nmodule_fixture = pytest.fixture(scope='module')\nnamed_fixture = pytest.fixture(name='y')\n"
            "@module_fixture\ndef x():\n    return 7\n@named_fixture\ndef make_y():\n    return 8\n"
            "def test_x(x, y):\n    pass\n"
        ),
        "tests/test_h7b.py": (
            "from pytest import fixture\nauto = fixture(autouse=True)\n@auto\ndef runs():\n    return 1\n"
            "def test_b(x):\n    pass\n"
        ),
    }
    g = graph(files)
    assert requested(g, "tests/test_h7.py::test_x") == [
        ("x", "local", "tests/test_h7.py::x"),
        ("y", "local", "tests/test_h7.py::make_y"),
    ]
    assert requested(g, "tests/test_h7b.py") == [("runs", "local", "tests/test_h7b.py::runs")]
    assert requested(g, "tests/test_h7b.py::test_b") == [("x", "local", "tests/conftest.py::x")]


#: `request.getfixturevalue` with a literal name, by tests and a fixture; checked with pytest 9.2: each call ran the
#: fixture asserted (the module's `db` for test_direct, the class's for TestC.test_m), and a parameter of the same name
#: in the same place gets the same fixture (`--fixtures-per-test`).
VALUES = {
    "tests/conftest.py": (
        "import pytest\n\n\n@pytest.fixture\ndef db():\n    return 'conftest db'\n\n\n"
        "@pytest.fixture\ndef client():\n    return 'client'\n\n\n"
        "@pytest.fixture\ndef checks(request):\n    return request.getfixturevalue('db')\n"
    ),
    "tests/test_a.py": (
        "import pytest\n\n\n@pytest.fixture\ndef db():\n    return 'module db'\n\n\n"
        "def test_direct(request):\n    assert request.getfixturevalue('db') == 'module db'\n\n\n"
        "def test_nested(request):\n    def inner():\n        return request.getfixturevalue('client')\n\n"
        "    assert inner() == 'client'\n\n\n"
        "def test_keyword_unknown_and_pytest_s_own(request):\n    request.getfixturevalue(argname='client')\n"
        "    request.getfixturevalue('tmp_path')\n    with pytest.raises(pytest.FixtureLookupError):\n"
        "        request.getfixturevalue('nowhere')\n\n\n"
        "class TestC:\n    @pytest.fixture\n    def db(self):\n        return 'class db'\n\n"
        "    def test_m(self, request):\n        assert request.getfixturevalue('db') == 'class db'\n"
    ),
}


def test_getfixturevalue_of_a_literal_name_requests_that_fixture_as_a_parameter_of_its_name_would() -> None:
    """amb #1247, yes in #1249, the owner's approval for 0.5.0: `request.getfixturevalue("db")` runs the fixture `db`
    for the test or the fixture calling it, so it is a `fixture` use of `db` by that definition, at the call's line,
    resolved as its own parameter `db` would be (the test's class first, then its module, then conftest.py), by keyword
    too; inside a function nested in a test it is still the test's, as its code is; pytest's own fixtures reach nothing,
    and a name no fixture here answers is unresolved."""
    g = graph(VALUES)
    assert requested(g, "tests/test_a.py::test_direct") == [("db", "local", "tests/test_a.py::db")]
    assert requested(g, "tests/test_a.py::test_nested") == [("client", "local", "tests/conftest.py::client")]
    assert requested(g, "tests/test_a.py::test_keyword_unknown_and_pytest_s_own") == [
        ("client", "local", "tests/conftest.py::client"),
        ("nowhere", "unresolved", ""),
    ]
    assert requested(g, "tests/test_a.py::TestC.test_m") == [("db", "local", "tests/test_a.py::TestC.db")]
    assert requested(g, "tests/conftest.py::checks") == [("db", "local", "tests/conftest.py::db")]
    direct = [(one.line, one.kind, one.status) for one in g.uses if one.user_id == "tests/test_a.py::test_direct"]
    assert direct == [(10, "fixture", "local"), (10, "call", "external")]  # the call itself runs pytest's code
    assert {one.user_id for one in g.callers("tests/conftest.py::db", tests=True)} == {"tests/conftest.py::checks"}


def test_getfixturevalue_is_read_only_through_pytest_s_own_request_and_a_literal_name() -> None:
    """Never guessed: only where `request` is the test's or the fixture's own parameter, which pytest passes its own
    `request` (none with a default, none of a helper pytest never calls), bound nowhere again in its code, a function
    nested in it among it; only for a string literal that is a name; and never for a name a `parametrize` gives as a
    value, which pytest 9.2's `getfixturevalue` returns, running no fixture (as for the parameter of that name)."""
    files = {
        "tests/conftest.py": "import pytest\n\n\n@pytest.fixture\ndef db():\n    return 1\n",
        "tests/test_b.py": (
            "import pytest\n\nrequest = None\nNAME = 'db'\n\n\n"
            "def helper(request):\n    return request.getfixturevalue('db')\n\n\n"
            "def test_no_parameter():\n    request.getfixturevalue('db')\n\n\n"
            "def test_rebound(request):\n    request = request.node\n    request.getfixturevalue('db')\n\n\n"
            "def test_inner_parameter(request):\n    def inner(request):\n"
            "        return request.getfixturevalue('db')\n\n    return inner\n\n\n"
            "def test_not_a_name(request):\n    request.getfixturevalue(NAME)\n    request.getfixturevalue(f'{NAME}')\n"
            "    request.getfixturevalue('not a name')\n\n\n"
            "def test_default(request=None):\n    request.getfixturevalue('db')\n\n\n"
            "@pytest.mark.parametrize('db', [1])\ndef test_value(db, request):\n    request.getfixturevalue('db')\n"
        ),
        "tests/test_m.py": (
            "import pytest\n\npytestmark = pytest.mark.parametrize('db', [1])\n\n\n"
            "def test_marked(db, request):\n    request.getfixturevalue('db')\n"
        ),
        "tests/test_v.py": (
            "import pytest\n\n\n@pytest.mark.parametrize('db', [1])\nclass TestP:\n    pass\n\n\n"
            "class TestQ(TestP):\n    def test_q(self, db, request):\n        request.getfixturevalue('db')\n"
        ),
    }
    g = graph(files)
    assert [one for one in g.uses if one.kind == "fixture"] == []


def test_getfixturevalue_through_a_request_fixture_defined_here_is_no_use() -> None:
    """A `request` a fixture here answers is no pytest's request (pytest 9.2 refuses such a fixture: "'request' is a
    reserved word for fixtures"), so its `getfixturevalue` requests nothing."""
    files = {
        "tests/conftest.py": (
            "import pytest\n\n\n@pytest.fixture\ndef db():\n    return 1\n\n\n"
            "@pytest.fixture\ndef request():\n    return 2\n"
        ),
        "tests/test_c.py": "def test_c(request):\n    request.getfixturevalue('db')\n",
    }
    assert "db" not in {name for name, _status, _fixture in requested(graph(files), "tests/test_c.py::test_c")}


def test_a_fixture_a_long_chain_of_star_imports_passes_on_is_found_without_recursion() -> None:
    """The read-only audit of 2026-12-23: a module's fixtures were read through its star imports by recursion
    (`_Fixtures._bound`), so a chain of 1,000 modules raised RecursionError in `link` and lost the whole graph, where
    900 gave the first module's fixture. Read with an explicit stack, a chain twice Python's recursion limit gives it
    too."""
    files = {"tests/m0.py": "import pytest\n@pytest.fixture\ndef fx():\n    return 1\n"}
    files |= {f"tests/m{at}.py": f"from tests.m{at - 1} import *\n" for at in range(1, 2_000)}
    files |= {"tests/conftest.py": "from tests.m1999 import *\n", "tests/test_a.py": "def test_a(fx):\n    pass\n"}
    found = [(one.user, one.status, one.symbol) for one in graph(files).uses if one.kind == "fixture"]
    assert found == [("test_a", "local", "tests/m0.py::fx")]


def test_a_lattice_of_star_imports_reads_each_module_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """Review round 1 of 0.5.4: `_Fixtures._bound` kept the fixtures of the module asked alone, so in a lattice of star
    imports, each level's two modules star-importing both of the next, the modules below were read again on every way
    down to them, twice as often a level: 36 files took 0.35 s, and a few levels more, minutes (measured). A module
    read whole, its reading cut nowhere by a way that comes back to a module on it (`seen`), is kept, as its fixtures
    are then the same whichever way leads to it; each module is read once here, and each fixture found as before."""
    depth = 12
    files = {
        f"tests/d{depth}a.py": "import pytest\n@pytest.fixture\ndef fx():\n    return 1\n",
        f"tests/d{depth}b.py": "import pytest\n@pytest.fixture\ndef fy():\n    return 1\n",
    }
    for level in range(depth):
        below = f"from tests.d{level + 1}a import *\nfrom tests.d{level + 1}b import *\n"
        files |= {f"tests/d{level}{side}.py": below for side in "ab"}
    files |= {
        "tests/conftest.py": "from tests.d0a import *\nfrom tests.d0b import *\n",
        "tests/test_a.py": "def test_a(fx, fy):\n    pass\n",
    }
    read: list[str] = []
    real = link._Fixtures._binding

    def counted(self: link._Fixtures, path: str, seen: frozenset[str]):
        read.append(path)
        return real(self, path, seen)

    monkeypatch.setattr(link._Fixtures, "_binding", counted)
    found = sorted((one.name, one.status, one.symbol) for one in graph(files).uses if one.kind == "fixture")
    assert found == [("fx", "local", f"tests/d{depth}a.py::fx"), ("fy", "local", f"tests/d{depth}b.py::fy")]
    assert len(read) == len(set(read))
