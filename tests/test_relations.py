"""Which tests reach a file, what a class inherits, and the queries a tool asks."""

from __future__ import annotations

from conftest import graph

FILES = {
    "app/__init__.py": "from app.core import Engine\n",
    "app/core.py": "class Base: pass\nclass Engine(Base):\n    def run(self): pass\n",
    "app/cli.py": "from app.core import Engine\nimport app.store as store\nclass Tool(store.Saver): pass\n",
    "app/store.py": "from app import core\nclass Saver: pass\n",
    "app/web.py": "from app import core\n",
    "tests/test_cli.py": "from app.cli import Tool\n",
    "tests/test_store.py": "x = 1\n",
}


def test_a_test_reaches_what_it_imports_and_a_file_its_name_names() -> None:
    covers = {(one.test, one.target, one.via) for one in graph(FILES).covers}
    assert ("tests/test_cli.py", "app/cli.py", "imports") in covers
    assert ("tests/test_store.py", "app/store.py", "name") in covers


def test_a_class_names_its_parents_resolved_through_its_imports() -> None:
    g = graph(FILES)
    assert g.parents("app/core.py::Engine") == ("app/core.py::Base",)
    assert g.parents("app/cli.py::Tool") == ("app/store.py::Saver",)


def test_a_name_gives_every_definition_it_could_be() -> None:
    g = graph({**FILES, "other/core.py": "class Engine: pass\n"})
    assert [one.id for one in g.definition("Engine")] == ["app/core.py::Engine", "other/core.py::Engine"]
    assert [one.id for one in g.definition("Engine.run")] == ["app/core.py::Engine.run"]
    assert [one.id for one in g.definition("app.core.Engine")] == ["app/core.py::Engine"]


def test_importers_leave_tests_apart_and_may_be_followed_on() -> None:
    g = graph(FILES)
    assert g.importers("app/core.py") == ("app/__init__.py", "app/cli.py", "app/store.py", "app/web.py")
    assert "tests/test_cli.py" in g.importers("app/cli.py", tests=True)
    assert "tests/test_cli.py" not in g.importers("app/cli.py")
    assert set(g.importers("app/store.py", transitive=True)) == {"app/cli.py"}


def test_the_tests_for_a_file_are_those_that_import_or_name_it_and_on_through_other_files() -> None:
    g = graph(FILES)
    assert g.tests_for("app/cli.py") == ("tests/test_cli.py",)
    assert g.tests_for("app/core.py") == ()
    assert g.tests_for("app/core.py", transitive=True) == ("tests/test_cli.py",)
    assert g.tests_for("app/store.py", transitive=True) == ("tests/test_cli.py", "tests/test_store.py")


def test_a_test_file_is_no_bridge_to_what_it_imports() -> None:
    """Measured on adk-spec: every test imports conftest.py, which imports the CLI, and so every test reached every
    file."""
    bridged = {**FILES, "tests/conftest.py": "import app.web\n", "tests/test_other.py": "from conftest import x\n"}
    reached = graph(bridged).tests_for("app/core.py", transitive=True)
    assert "tests/conftest.py" in reached and "tests/test_other.py" not in reached


def test_hubs_count_the_files_that_import_a_file_tests_and_re_exports_aside() -> None:
    hubs = graph(FILES).hubs(2)
    assert hubs[0] == ("app/core.py", 3), "app/__init__.py's re-export is not counted"


def test_words_find_the_names_that_share_them_a_rare_word_weighing_more() -> None:
    found = [symbol.id for symbol, _score in graph(FILES).matching("Run the engine's saver")]
    assert found == ["app/core.py::Engine.run", "app/store.py::Saver", "app/core.py::Engine"], (
        "`engine` is in two names"
    )


def test_matching_leaves_tests_out_unless_asked_and_counts_the_files_own_name() -> None:
    """Measured on adk-spec: test names are sentences, and they outweighed the code in every seed list."""
    g = graph({**FILES, "tests/test_engine_runs.py": "def test_the_engine_runs(): pass\n"})
    assert all(not symbol.path.startswith("tests/") for symbol, _score in g.matching("the engine runs"))
    assert any(symbol.path.startswith("tests/") for symbol, _score in g.matching("the engine runs", tests=True))
    assert "app/store.py::Saver" in {symbol.id for symbol, _score in g.matching("the store")}
