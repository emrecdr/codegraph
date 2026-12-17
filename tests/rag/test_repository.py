"""One repository's search (`codegraph_rag.repository`, adk-spec's ask, amb #1316): the workspace's search, the same
files in the same order; why each file is in the answer; how tests rank; each file's record written to JSON and read
back, checked; and an import that loads none of the workspace's queries."""

from __future__ import annotations

import ast
import json
import pickle
import subprocess
import sys
from pathlib import Path

import pytest
from rag_helpers import repo

import codegraph_rag
from codegraph import VERSION, build
from codegraph_rag import Workspace, cache, find, records, repository, search
from codegraph_rag.repository import indexed, ranked, record_from_json, record_to_json

#: A repository whose questions take each way into an answer: a name spelled as code, a definition's docstring, a
#: comment alone, one step along the imports either way, a test that says what the code says, and a package.
FILES = {
    "shop/__init__.py": "",
    "shop/store.py": (
        '"""Keeping orders."""\nfrom shop.util import helper\n\n\ndef save(order):\n'
        '    """Write the order to disk, whole or not at all."""\n'
        '    token = "hunter2-password"  # never indexed: a string\n    return helper(order)  # flush the journal\n'
    ),
    "shop/util.py": "def helper(value):\n    return value\n",
    "shop/api.py": "from shop.store import save\n\n\ndef submit(order):\n    return save(order)\n",
    "shop/other.py": "def unrelated():\n    pass\n",
    "shop/words.py": "def words_of(text):\n    return text.split()\n",
    "tests/test_store.py": (
        '"""Write the order to disk, whole or not at all."""\nfrom shop.store import save\n\n\n'
        "def test_save():\n    assert save(1) == 1\n"
    ),
}
QUESTIONS = (
    "where is the order written to disk",
    "flush the journal",
    "words_of",
    "where is save defined?",
    "submit an order",
    "Write the order to disk, whole or not at all.",
    "nothing here matches",
)


def _indexed() -> repository.Indexed:
    return indexed(FILES, commit="c")


def test_one_repository_s_search_is_the_workspace_s_by_the_same_functions(tmp_path: Path) -> None:
    """The same files in the same order as `find` for every question, tests demoted or ranked as code, and the same
    inputs to the search: the words, each file's neighbours and the definitions by name, named by the graph's own
    ids. A ranking change would need the owner's benchmark gate; this entry makes none."""
    repo(tmp_path, "r", FILES)
    workspace = Workspace.open(tmp_path, use_cache=False)
    made = _indexed()

    def own(key: str) -> str:
        return key.removeprefix("r/")

    assert made.words.files == {own(key): bag for key, bag in workspace.words["r"].files.items()}
    assert made.words.definitions == {own(key): bag for key, bag in workspace.words["r"].definitions.items()}
    assert search.near(made.graph) == {own(key): {own(one) for one in near} for key, near in workspace.near.items()}
    named = search.named(one.id for one in made.graph.symbols)
    assert named == {name: tuple(map(own, keys)) for name, keys in workspace.named.items()}
    for text in QUESTIONS:
        for tests, as_code in (("demoted", False), ("as code", True)):
            hits = find(workspace, text, limit=10, tests=as_code)
            answer = ranked(made.graph, made.words, text, limit=10, tests=tests)
            assert [(one.rank, one.path) for one in answer] == [(hit.rank, own(hit.file)) for hit in hits], text


def test_why_names_a_definition_the_words_or_the_import_that_lifts_a_file() -> None:
    made = _indexed()

    def why(text: str) -> dict[str, str]:
        return {one.path: one.why for one in ranked(made.graph, made.words, text, tests="left out")}

    assert why("where is save defined?")["shop/store.py"] == "defines `save`"
    assert why("flush the journal")["shop/store.py"] == "mentions flush, journal"
    lifted = why("written to disk")  # `disk` is in save's docstring alone: its importer and what it imports follow
    assert lifted["shop/store.py"] == "defines `save`"
    assert lifted["shop/api.py"] == "imports `shop/store.py`"
    assert lifted["shop/util.py"] == "imported by `shop/store.py`"
    assert "shop/other.py" not in lifted


def test_tests_are_demoted_left_out_or_ranked_as_code() -> None:
    made = _indexed()
    text = "Write the order to disk, whole or not at all."

    def order(tests: repository.Tests, limit: int = 10) -> list[str]:
        return [one.path for one in ranked(made.graph, made.words, text, limit=limit, tests=tests)]

    demoted, left_out, as_code = order("demoted"), order("left out"), order("as code")
    assert demoted.index("tests/test_store.py") > as_code.index("tests/test_store.py") == 1
    assert left_out == [one for one in demoted if one != "tests/test_store.py"]
    assert order("left out", limit=1) == ["shop/store.py"]  # the limit counts the files given, the tests left out
    assert [one.rank for one in ranked(made.graph, made.words, text, tests="left out")] == list(
        range(1, len(left_out) + 1)
    )


@pytest.mark.parametrize(("limit", "tests"), [(0, "demoted"), (1, True), (1, "out")])
def test_a_limit_below_one_or_another_tests_is_refused(limit: int, tests: object) -> None:
    made = _indexed()
    with pytest.raises(ValueError, match=r"limit|tests"):
        ranked(made.graph, made.words, "disk", limit=limit, tests=tests)  # type: ignore[arg-type]


def test_a_withheld_file_is_listed_unparsed_with_the_caller_s_words_and_never_indexed() -> None:
    files = {**FILES, "shop/keys.py": "def disk_key():\n    '''The disk key.'''\n"}
    made = indexed(files, commit="c", unread={"shop/keys.py": "withheld: a key"})
    assert [(one.path, one.why) for one in made.graph.unparsed()] == [("shop/keys.py", "withheld: a key")]
    assert "shop/keys.py" not in made.records
    assert "shop/keys.py" not in made.words.files
    assert "shop/keys.py" not in [one.path for one in ranked(made.graph, made.words, "disk key")]


def test_a_record_reads_back_from_its_json_and_is_parsed_no_more(monkeypatch: pytest.MonkeyPatch) -> None:
    """The caller keeps each file's record as JSON (adk-spec's cache, which lifts its cap on a repository's size), and
    gives it back: the graph and the words are those of a fresh parse, and no file kept is parsed again."""
    made = _indexed()
    kept = {}
    for path, one in made.records.items():
        value = json.loads(json.dumps(record_to_json(one, FILES[path])))
        kept[path] = record_from_json(value, path, FILES[path])
        assert kept[path] == one
    changed = {**FILES, "shop/other.py": "def unrelated():\n    '''Not on disk.'''\n"}
    parsed = []
    real = records.record
    monkeypatch.setattr(records, "record", lambda path, text: parsed.append(path) or real(path, text))
    again = indexed(changed, commit="c", kept={path: one for path, one in kept.items() if path != "shop/other.py"})
    assert parsed == ["shop/other.py"]
    fresh = build(changed, commit="c")
    assert again.graph.to_json() == fresh.to_json()
    assert again.words == search.words_of_repo("", changed, fresh)


def test_a_record_s_value_reads_back_as_it_is_kept_in_memory_pickled_or_through_json() -> None:
    """Review round 1 of 0.5.2: the value `record_to_json` gives is in JSON's own shape, so a caller that keeps it in
    memory or pickles it reads the record back, as through JSON (its tuples, `astuple`'s, read back as no record, and
    each file was parsed again); and an edit to it changes nothing else (its `code` was the process's own key, read
    once a process, `cache.records_key`)."""
    made = _indexed()
    for path, one in made.records.items():
        value = record_to_json(one, FILES[path])
        assert record_from_json(value, path, FILES[path]) == one
        assert record_from_json(pickle.loads(pickle.dumps(value)), path, FILES[path]) == one
        assert record_from_json(json.loads(json.dumps(value)), path, FILES[path]) == one
    path = "shop/store.py"
    key = dict(cache.records_key() or {})
    edited = record_to_json(made.records[path], FILES[path])
    edited["code"]["source"] = "another"
    assert cache.records_key() == key
    assert record_from_json(record_to_json(made.records[path], FILES[path]), path, FILES[path]) is not None


def _written() -> tuple[str, dict]:
    path = "shop/store.py"
    return path, json.loads(json.dumps(record_to_json(_indexed().records[path], FILES[path])))


@pytest.mark.parametrize(
    "spoil",
    [
        lambda value: value.update(version="0.0.0"),
        lambda value: value.update(code={"python": "3.14.0", "source": "another"}),
        lambda value: value.update(text="0" * 64),
        lambda value: value.update(path="shop/api.py"),
        lambda value: value.pop("code"),
        lambda value: value.update(extra=1),
        lambda value: value["record"][1].update(order="1"),
        lambda value: value["record"].pop(),
    ],
    ids=["version", "code", "text", "path", "no code", "a key more", "a count of another type", "a field less"],
)
def test_a_record_of_another_version_code_text_or_shape_is_refused(spoil) -> None:
    path, value = _written()
    assert record_from_json(value, path, FILES[path]) is not None
    spoil(value)
    assert record_from_json(value, path, FILES[path]) is None


def test_a_record_is_refused_for_another_text_or_path_and_where_the_code_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    path, value = _written()
    assert record_from_json(value, path, FILES[path] + "\n") is None
    assert record_from_json(value, "shop/api.py", FILES[path]) is None
    assert record_from_json([value], path, FILES[path]) is None
    assert value["version"] == VERSION
    monkeypatch.setattr(cache, "records_key", lambda: None)  # a zipapp: the code's source cannot be read
    assert record_from_json(value, path, FILES[path]) is None


def test_importing_the_entry_loads_none_of_the_workspace_s_queries() -> None:
    """`import codegraph_rag.repository` imports codegraph and the modules a record is made by: the package's names
    are imported at their first use (measured: 63 ms with them all, 38 ms so, codegraph alone 32 ms)."""
    code = "import sys, codegraph_rag.repository; print(sorted(m for m in sys.modules if 'codegraph_rag' in m))"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    loaded = set(ast.literal_eval(done.stdout))
    assert loaded <= {f"codegraph_rag.{one}" for one in ("cache", "model", "records", "repository", "search")} | {
        "codegraph_rag"
    }


def test_the_package_s_names_are_its_modules_own_as_its_imports_for_a_type_checker_say() -> None:
    """The lazy `__init__` keeps three lists: the imports a type checker reads, `__all__`, and the module each name is
    imported from at its first use (`_FROM`). They agree, and each name is its module's own object."""
    source = Path(codegraph_rag.__file__).read_text(encoding="utf-8")
    checked = {
        alias.name: node.module
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.ImportFrom) and node.level == 1 and node.module
        for alias in node.names
    }
    lazy = {name: module for module, names in codegraph_rag._FROM.items() for name in names}
    assert checked == lazy
    assert sorted(codegraph_rag.__all__) == sorted(lazy)
    for name, module in lazy.items():
        assert getattr(codegraph_rag, name) is getattr(sys.modules[f"codegraph_rag.{module}"], name), name
    with pytest.raises(AttributeError):
        _ = codegraph_rag.not_a_name  # type: ignore[attr-defined]


def test_a_file_a_test_lifts_names_no_test_where_tests_are_left_out() -> None:
    """Review round 2 of 0.5.2: with tests left out, a file the one step along the imports lifts from a test is still
    ranked as `find` ranks it (one order for both), but its why names no test file, which the answer leaves out."""
    from codegraph_rag.repository import indexed, ranked

    sources = {
        "pkg/__init__.py": "",
        "pkg/store.py": "class Store:\n    def save(self):\n        pass\n",
        "pkg/api.py": "def serve():\n    pass\n",
        "tests/test_store.py": "from pkg.store import Store\n\n\ndef test_save():\n    Store().save()\n",
    }
    made = indexed(sources, commit="x")
    answer = ranked(made.graph, made.words, "where are orders saved Store", tests="left out")
    assert all(not one.path.startswith("tests/") for one in answer)
    assert all("tests/" not in one.why for one in answer), [(one.path, one.why) for one in answer]
