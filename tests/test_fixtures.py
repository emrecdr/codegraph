"""pytest's fixtures as uses: a test or a fixture that requests a fixture runs it, so a change to what the fixture calls
reaches the test. Each rule checked against pytest 9.2's own `--fixtures-per-test`, on the same layout."""

from __future__ import annotations

from conftest import graph

from codegraph import Graph, build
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
