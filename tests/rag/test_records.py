"""Each file's record, made from one parse: codegraph's facts and the file's words, what `build` and `words_of_repo`
give, through the JSON the record cache keeps too; the cache, whose records are made again wherever one may differ;
and the pool of interpreters that makes many, which falls back to making them here."""

from __future__ import annotations

import ast
import concurrent.futures
import json
import subprocess
import sys
import types
from collections.abc import Iterator
from concurrent.futures.interpreter import BrokenInterpreterPool
from pathlib import Path

import pytest
from rag_helpers import commit, made_of, repo, write

import codegraph
from codegraph import build
from codegraph.extract import _parsed, extract
from codegraph.uses import RawValue
from codegraph_rag import Workspace, cache, records, repository, search
from codegraph_rag.cache import folder_of
from codegraph_rag.records import made, read, record, words_of, written

#: Texts that try each way a file is read: a docstring at each depth and in each kind of block, a byte-order mark (one,
#: which extract takes off, and two), CRLF, a file that does not parse, one too deeply nested to, another language, an
#: invalid escape (a warning the parse silences), a package that extends its path, attributes set on `self`, and
#: notebooks whose IPython lines the parse sets aside (Databricks', one with a byte-order mark, a percent-format one).
EDGE = {
    "a.py": '"""Mod doc."""\nclass A:\n    """A doc."""\n    def f(self):\n        """f doc."""\n        self.x = 1\n',
    "bom.py": "\ufeffdef g():\n    'doc'\n",
    "bom2.py": "\ufeff\ufeffdef g():\n    'doc'\n",
    "crlf.py": "def h():\r\n    'crlf doc'\r\n    return 1\r\n",
    "bad.py": "def (:\n",
    "deep.py": "x = " + "+".join(["1"] * 200_000) + "\n",
    "notes.txt": "def x(): pass\n",
    "esc.py": "s = '\\d'\ndef q():\n    '''esc \\d'''\n",
    "pkg/__init__.py": "from .m import *\n__path__ = __import__('pkgutil').extend_path(__path__, __name__)\n",
    "pkg/m.py": (
        "match x:\n    case 1:\n        def inner():\n            'in case'\n    case _:\n        class C:\n"
        "            'C doc'\ntry:\n    pass\nexcept E:\n    def handler():\n        'in handler'\nelse:\n"
        "    def orelse():\n        'in else'\nfinally:\n    def fin():\n        'in finally'\n"
        "@deco\n@other\ndef decorated():\n    'decorated doc'\n    class Local:\n        'local doc'\n"
        "if True:\n    async def run():\n        'async doc'\nwhile x:\n    def loop():\n        'loop doc'\n"
        "with x:\n    class W:\n        'with doc'\n        def m(self):\n            'method doc'\n"
    ),
    "tests/test_a.py": "from a import A\n\n\ndef test_a():\n    '''Checks A.'''\n",
    "jobs/etl.py": (
        "# Databricks notebook source\n%pip install requests\n# COMMAND ----------\n%run ./other\n!ls\n"
        "def total(rows):\n    '''Counts.'''\n    !echo counting\n    return len(rows)\n"
    ),
    "jobs/bom.py": "\ufeff# Databricks notebook source\n%pip install requests\ndef g():\n    'doc'\n",
    "cells.py": "# %%\n!pip install requests\n\n# %%\ndef here():\n    '''Here.'''\n",
}
UNREAD = {"secret.py": "withheld by the workspace manifest"}


def _made(texts: dict[str, str]) -> dict[str, records.Record]:
    return {path: record(path, text) for path, text in texts.items() if path not in UNREAD}


def test_a_record_holds_what_build_and_words_of_repo_give_and_reads_back_the_same() -> None:
    texts = {**EDGE, "secret.py": "KEY = 'never read'\n"}
    graph = build(texts, commit="c", unread=UNREAD)
    words = words_of_repo_bytes(search.words_of_repo("r", texts, graph))
    fresh = _made(texts)
    back = {path: read(path, json.loads(json.dumps(written(one)))) for path, one in fresh.items()}
    for held in (fresh, back):
        assert all(one is not None for one in held.values())
        facts = {path: one.facts for path, one in held.items() if one is not None}
        again = build(texts, commit="c", unread=UNREAD, extracted=facts)
        assert again.to_json() == graph.to_json()
    # The words in the same order too, word by word: a fresh record's JSON is the same bytes.
    assert words_of_repo_bytes(words_of("r", fresh, graph)) == words


def test_a_notebook_s_record_holds_its_definitions_as_build_gives_them() -> None:
    """codegraph 0.5.0 (amb #1214/#1215): a record parses its file itself, then takes `facts_of` the tree; a notebook's
    IPython lines are set aside by the parse `extract` makes too (`extract._parsed`), so the record holds what `build`
    gives, the definitions read, where both left the notebook unparsed before."""
    for path, names in (("jobs/etl.py", ["total"]), ("jobs/bom.py", ["g"]), ("cells.py", ["here"])):
        one = record(path, EDGE[path])
        assert one.facts.file.parsed and one.facts == extract(path, EDGE[path]), path
        assert [symbol.qualname for symbol in one.facts.symbols] == names
        assert one.words is not None


def test_a_file_too_deep_to_read_after_its_parse_is_so_in_its_record_as_in_build(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The read-only audit of 2026-12-23: where the reading of a parsed file passes the stack, `facts_of` lists it
    unparsed, as `extract` lists a file that does not parse, so its record holds nothing but why, reads back the same
    from the cache's JSON, and builds the graph `build` gives."""
    real = codegraph.extract.walk

    def walk(tree: ast.Module) -> object:
        if any(isinstance(one, ast.FunctionDef) and one.name == "deep" for one in tree.body):
            raise RecursionError
        return real(tree)

    monkeypatch.setattr(codegraph.extract, "walk", walk)
    texts = {"deep.py": "def deep():\n    pass\n", "a.py": "from deep import deep\ndeep()\n"}
    held = record("deep.py", texts["deep.py"])
    unread = codegraph.File("deep.py", test=False, parsed=False, why="too deeply nested to read")
    assert held == records.Record(codegraph.FileFacts(unread), None, ())
    assert read("deep.py", json.loads(json.dumps(written(held)))) == held
    facts = {path: record(path, text).facts for path, text in texts.items()}
    assert build(texts, commit="c", extracted=facts).to_json() == build(texts, commit="c").to_json()


#: A file whose uses are bound every way a use records (`uses.Root`): the module's names, a builtin's where a star
#: import may pass it on, a function's own import, a class body's name, `self`, `cls()`, `super()`, a declared type, a
#: constructor's object, a string `import_module` names, an untyped parameter, a local bound otherwise, an expression.
USING = (
    "import pytest\nfrom typing import Optional\nfrom repo import Repo\nfrom other import *\nimport importlib\n"
    "class A(Repo):\n    size = 1\n    width = size\n"
    "    @classmethod\n    def make(cls):\n        return cls()\n"
    "    def run(self, r: Optional[Repo], job):\n"
    "        from util import helper\n        helper()\n        self.save()\n        super().save()\n"
    "        r.save()\n        Repo().save()\n        job.go()\n        job()[0]()\n        len(job)\n"
    "        for y in job:\n            y.go()\n        importlib.import_module('a.b')\n"
    "        if job:\n            c = A()\n        else:\n            c = Repo()\n        c.save()\n"
    "@pytest.fixture(name='db', autouse=True)\ndef make_db(tmp_path):\n    return tmp_path\n"
    "@pytest.mark.parametrize('n', [1])\n@pytest.mark.usefixtures('db')\ndef test_it(make_db, n):\n    pass\n"
    "@pytest.mark.parametrize('k', [2])\nclass TestK:\n    pass\n"
    "@CASES\ndef test_other(x):\n    pass\n"
)


def test_a_record_of_a_file_with_every_kind_of_use_reads_back_as_extract_gives_it() -> None:
    """The record cache reads each fact back by its annotations (`_reader`): a use's choices (`kind`, `root`), its
    chains, its dispatch and its import's line too, and the fixtures a file defines and requests, so a file's uses come
    back from the cache's JSON as `extract` gives them (calls and uses, fixtures, 0.4.0), the values a class's
    `parametrize` mark gives (review round 3 of 0.4.0), and what each mark may pass (`passed`, 0.5.0)."""
    one = record("m.py", USING)
    assert one.facts == extract("m.py", USING)
    roots = {use.root for use in one.facts.uses}
    assert roots == {
        "module",
        "builtin",
        "import",
        "own",
        "super",
        "string",
        "parameter",
        "local",
        "expression",
        "candidates",
    }
    assert any(use.classes for use in one.facts.uses)  # an object of one of several classes (codegraph 0.5.0)
    assert any(use.members and use.dispatch for use in one.facts.uses) and any(use.at for use in one.facts.uses)
    assert one.facts.fixtures and {request.mark for request in one.facts.requests} == {"", "pytest.mark.usefixtures"}
    assert one.facts.values == (RawValue("TestK", "k"),)
    # what a mark may pass as values, a mark stored elsewhere any name (review round 1 of 0.5.0)
    assert set(one.facts.passed) == {RawValue("TestK", "k"), RawValue("test_it", "n"), RawValue("test_other", "*")}
    assert read("m.py", json.loads(json.dumps(written(one)))) == one


def words_of_repo_bytes(words: search.Words) -> str:
    return json.dumps([words.files, words.definitions])


def _walked(tree: ast.Module) -> dict[int, str]:
    """The docstrings as 0.3.3 found them, by `ast.walk`: the order a statement walk must keep."""
    found = {0: ast.get_docstring(tree) or ""}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and (doc := ast.get_docstring(node)):
            found[min([node.lineno, *(one.lineno for one in node.decorator_list)])] = doc
    return found


def test_the_docstrings_found_by_statements_are_those_ast_walk_found_in_its_order() -> None:
    """The statement walk (0.4.0) visits no expression, and keeps `ast.walk`'s order, so a file's words come in the
    same order: checked on the edge cases and on both packages' own source."""
    sources = [text for path, text in EDGE.items() if path.endswith(".py") and path not in ("deep.py", "bad.py")]
    sources += [path.read_text(encoding="utf-8") for path in Path(codegraph.__file__).parents[1].rglob("*.py")]
    for text in sources:
        tree = _parsed(text.lstrip("\ufeff"))[0]
        assert tree is not None
        assert list(search._docstrings(tree).items()) == list(_walked(tree).items())


FILES = {
    "a.py": '"""The first module."""\n\n\ndef one():\n    """One thing."""\n',
    "b.py": "from a import one\n\n\nclass Two:\n    def run(self):\n        return one()\n",
    "c.py": "import b\n",
}


def counting(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The paths whose records are made from here on (here: a few files are never sent to a pool)."""
    paths: list[str] = []
    real = records.record

    def counted(path: str, text: str) -> records.Record:
        paths.append(path)
        return real(path, text)

    monkeypatch.setattr(records, "record", counted)
    return paths


def _answers(workspace: Workspace) -> tuple:
    graphs = {name: graph.to_json() for name, graph in workspace.graphs.items()}
    words = {name: (dict(held.files), dict(held.definitions)) for name, held in workspace.words.items()}
    return graphs, words, workspace.links, workspace.pins, workspace.findings


def test_a_record_is_made_again_only_for_a_file_whose_text_changed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    repo(tmp_path, "r", FILES)
    Workspace.open(tmp_path)
    assert (folder_of(tmp_path) / "rag.r.files.json").is_file()
    paths = counting(monkeypatch)
    write(tmp_path / "r", {"b.py": FILES["b.py"] + "\n\ndef three():\n    '''Three things.'''\n"})
    again = Workspace.open(tmp_path)
    assert paths == ["b.py"]
    assert _answers(again) == _answers(Workspace.open(tmp_path, use_cache=False))


def test_records_all_kept_are_not_written_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A commit that changes no Python file builds the repository again from its records alone: the 10 MiB of a large
    repository's records are not written again, its graph and words are (under their new label)."""
    root = repo(tmp_path, "r", FILES)
    Workspace.open(tmp_path)
    saved: list[str] = []
    real = cache.save

    def save(workspace: Path, name: str, key: object, value: dict, **kwargs: bool) -> None:
        saved.append(name)
        real(workspace, name, key, value, **kwargs)

    monkeypatch.setattr(cache, "save", save)
    paths = counting(monkeypatch)
    commit(root, {"README.md": "Read me.\n"})
    Workspace.open(tmp_path)
    # the documents' links are made again too, as a Markdown file changed (`docs.py`): the records alone are kept
    assert (paths, "r.files.json" in saved, "r.words.json" in saved) == ([], False, True)
    saved.clear()
    write(root, {"a.py": FILES["a.py"] + "X = 1\n"})
    Workspace.open(tmp_path)
    assert (paths, "r.files.json" in saved) == (["a.py"], True)


@pytest.fixture
def records_key() -> Iterator[None]:
    """The records' key is read once a process (`cache.records_key`): read again under what a test patches, and again
    after it."""
    cache.records_key.cache_clear()
    yield
    cache.records_key.cache_clear()


@pytest.mark.parametrize("change", ["version", "python", "source"])
@pytest.mark.usefixtures("records_key")
def test_every_record_is_made_again_under_another_library_python_or_record_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """A record is codegraph's facts and this package's words: a release (`VERSION`), another Python (its parser), or
    an edit between releases to the code that makes a record (the hash of its modules' source) may make another."""
    repo(tmp_path, "r", FILES)
    Workspace.open(tmp_path)
    if change == "version":
        monkeypatch.setattr(cache, "VERSION", "0.0.0")
    elif change == "python":
        monkeypatch.setattr(sys, "version", "3.99.0 (another build)")
    else:
        monkeypatch.setattr(cache, "source_hash", lambda _modules: "another")
    cache.records_key.cache_clear()  # read again, as a process of the other library, Python or code reads it
    paths = counting(monkeypatch)
    write(tmp_path / "r", {"c.py": "import a\n"})  # the repository's own caches miss: its records are read
    again = Workspace.open(tmp_path)
    assert sorted(paths) == ["a.py", "b.py", "c.py"]
    assert _answers(again) == _answers(Workspace.open(tmp_path, use_cache=False))


def test_the_hash_of_the_code_that_makes_a_record_changes_with_its_source(tmp_path: Path) -> None:
    held = tmp_path / "maker.py"
    held.write_text("A = 1\n", encoding="utf-8")
    module = types.ModuleType("maker")
    module.__file__ = str(held)
    before = cache.source_hash((module,))
    held.write_text("A = 2\n", encoding="utf-8")
    assert before is not None and cache.source_hash((module,)) not in (None, before)
    module.__file__ = str(tmp_path / "gone.py")
    assert cache.source_hash((module,)) is None


def test_the_code_that_makes_a_record_is_all_hashed() -> None:
    """Every module of either package the record's code imports, however written (`made_of`), is one whose source keys
    the cache."""
    hashed = {one.__name__ for one in records.MAKERS}
    for module in records.MAKERS:
        assert not made_of(module) - hashed, module.__name__


@pytest.mark.usefixtures("records_key")
def test_no_record_is_kept_where_the_code_that_makes_one_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(cache, "source_hash", lambda _modules: None)
    repo(tmp_path, "r", FILES)
    workspace = Workspace.open(tmp_path)
    assert not (folder_of(tmp_path) / "rag.r.files.json").exists()
    assert _answers(workspace) == _answers(Workspace.open(tmp_path, use_cache=False))


@pytest.mark.usefixtures("records_key")
def test_the_graph_and_words_are_kept_where_the_code_that_makes_a_record_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review round 1 of 0.4.0, F11: the graph and the words were kept only under the records' key, so where the
    package's source cannot be read (a zipapp) nothing was kept, where 0.3.3 kept them under `use_cache`. They are
    kept, and read back at the next open; the records alone are not."""
    monkeypatch.setattr(cache, "source_hash", lambda _modules: None)
    repo(tmp_path, "r", FILES)
    first = Workspace.open(tmp_path)
    assert (folder_of(tmp_path) / "rag.r.graph.json").exists() and (folder_of(tmp_path) / "rag.r.words.json").exists()
    assert not (folder_of(tmp_path) / "rag.r.files.json").exists()
    monkeypatch.setattr(repository, "build", lambda *_args, **_kwargs: pytest.fail("a graph built again"))
    assert _answers(Workspace.open(tmp_path)) == _answers(first)


def _first_line_a_string(entry: list) -> None:
    entry[1][0][1][0][3] = "4"


def _a_kind_no_definition_has(entry: list) -> None:
    entry[1][0][1][0][2] = "lambda"


def _another_file_s(entry: list) -> None:
    entry[1][0][0][0] = "c.py"


def _a_count_of_zero(entry: list) -> None:
    entry[1][1]["one"] = 0


def _a_definition_s_words_missing(entry: list) -> None:
    entry[1][2].pop()


def _a_field_missing(entry: list) -> None:
    entry[1][0].pop()


def _not_a_record(entry: list) -> None:
    entry[1] = "oops"


def _another_text_s(entry: list) -> None:
    entry[0] = "0" * 64


@pytest.mark.parametrize(
    "broken",
    [
        _first_line_a_string,
        _a_kind_no_definition_has,
        _another_file_s,
        _a_count_of_zero,
        _a_definition_s_words_missing,
        _a_field_missing,
        _not_a_record,
        _another_text_s,
    ],
)
def test_a_record_that_does_not_read_as_written_is_made_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, broken
) -> None:
    """A cache is a cache: each record is checked, field by field, at each read, and one of another shape, or holding
    another file's facts, is made again from the file, as an outside hand may have written the cache."""
    repo(tmp_path, "r", FILES)
    Workspace.open(tmp_path)
    target = folder_of(tmp_path) / "rag.r.files.json"
    held = json.loads(target.read_text(encoding="utf-8"))
    broken(held["value"]["a.py"])
    target.write_text(json.dumps(held), encoding="utf-8")
    paths = counting(monkeypatch)
    write(tmp_path / "r", {"c.py": "import a\n"})
    again = Workspace.open(tmp_path)
    assert sorted(paths) == ["a.py", "c.py"]
    assert _answers(again) == _answers(Workspace.open(tmp_path, use_cache=False))


WORK = [
    (f"pkg/m{n}.py", f'"""Module {n}."""\n\n\ndef f{n}(x):\n    """Doubles {n}."""\n    return 2 * x\n')
    for n in range(6)
]


def _pooled(monkeypatch: pytest.MonkeyPatch) -> None:
    """A pool for a few small files, as for many large ones."""
    monkeypatch.setattr(records, "PER_WORKER", 1)
    monkeypatch.setattr(records, "FEWEST", 2)
    monkeypatch.setattr(records.os, "process_cpu_count", lambda: 2)  # a runner with one CPU still starts two


def test_records_made_on_a_pool_are_those_made_here(monkeypatch: pytest.MonkeyPatch) -> None:
    """The edge cases too: a file too deeply nested to parse is so in a worker's thread as here."""
    work = [*WORK, *((path, text) for path, text in EDGE.items() if path not in UNREAD)]
    here = [record(path, text) for path, text in work]
    _pooled(monkeypatch)
    monkeypatch.setattr(records, "record", None)  # made here, it would fail: the pool's interpreters make them
    assert made(work) == here


class _Broken:
    """A pool that breaks: an interpreter that could not be made, or could not import the package."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        pass

    def __enter__(self) -> _Broken:
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def map(self, *_args: object) -> list:
        raise BrokenInterpreterPool("A thread initializer failed, the thread pool is not usable anymore")


class _NoThread(_Broken):
    """A pool that cannot start: no thread for its interpreters."""

    def map(self, *_args: object) -> list:
        raise RuntimeError("can't start new thread")


@pytest.mark.parametrize("pool", [_Broken, _NoThread], ids=["the pool breaks", "no thread starts"])
def test_records_are_made_here_where_the_pool_fails(monkeypatch: pytest.MonkeyPatch, pool) -> None:
    here = [record(path, text) for path, text in WORK]
    _pooled(monkeypatch)
    monkeypatch.setattr(concurrent.futures, "InterpreterPoolExecutor", pool)
    assert made(WORK) == here


def test_a_python_with_no_interpreters_imports_the_package_and_makes_the_records_here(tmp_path: Path) -> None:
    """Review round 1 of 0.4.0, F10: a build of Python 3.14 without `_interpreters` has no `InterpreterPoolExecutor`,
    and its import at the top of `records` made `import codegraph_rag` fail. The pool is asked for only when the
    records are many, and where there is none they are made here."""
    script = tmp_path / "no_interpreters.py"
    script.write_text(
        "import sys\n"
        "sys.modules['_interpreters'] = None  # as a build without them: importing it raises ImportError\n"
        "from codegraph_rag import records\n"
        "records.PER_WORKER, records.FEWEST = 1, 2\n"
        "records.os.process_cpu_count = lambda: 2\n"
        "work = [(f'm{n}.py', f'def f{n}():\\n    pass\\n') for n in range(4)]\n"
        "print([one.facts.symbols[0].qualname for one in records.made(work)])\n",
        encoding="utf-8",
    )
    done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=300, check=False)
    assert (done.returncode, done.stderr, done.stdout) == (0, "", "['f0', 'f1', 'f2', 'f3']\n")


def test_a_main_module_with_no_guard_runs_once_and_the_workers_print_nothing(tmp_path: Path) -> None:
    """A pool of processes started each by importing the main module again: one with no `__main__` guard ran again
    there, and its pool died (Graphify's `_extract_parallel` met it on Windows). The pool's interpreters import
    `records` alone, so the script runs once, with no traceback, its records made there (here they would fail); and a
    worker prints nothing, as its stdout is the MCP server's."""
    script = tmp_path / "unguarded.py"
    script.write_text(
        "from concurrent.futures import InterpreterPoolExecutor\n"
        "from codegraph_rag import records\n"
        "records.PER_WORKER, records.FEWEST = 1, 2\n"
        "print('the script ran')\n"
        "work = [(f'm{n}.py', f'def f{n}():\\n    pass\\n') for n in range(4)]\n"
        "records.record = None  # made here, they would fail: the pool makes them\n"
        "print([one.facts.symbols[0].qualname for one in records.made(work)])\n"
        "with InterpreterPoolExecutor(1, initializer=records._quiet) as pool:\n"
        "    pool.submit(print, 'a worker printed').result()\n",
        encoding="utf-8",
    )
    done = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=300, check=False)
    assert (done.returncode, done.stderr) == (0, "")
    assert done.stdout == "the script ran\n['f0', 'f1', 'f2', 'f3']\n"


@pytest.mark.parametrize(
    ("files", "chars", "cpus", "workers"),
    [
        (19, 50_000_000, 12, 0),  # too few files
        (500, 1_000_000, 12, 0),  # one worker's worth: made here
        (500, 1_000_001, 12, 2),
        (4_226, 24_688_660, 12, 12),  # the playground cold: every CPU
        (4_226, 24_688_660, 1, 0),
        (50_000, 500_000_000, 128, 128),  # threads: no limit of Windows' on processes
    ],
)
def test_one_worker_for_each_megabyte_up_to_the_cpus(
    monkeypatch: pytest.MonkeyPatch, files: int, chars: int, cpus: int, workers: int
) -> None:
    monkeypatch.setattr(records.os, "process_cpu_count", lambda: cpus)
    assert records.workers(files, chars) == workers


SIGNED = (
    "from dataclasses import dataclass, field, KW_ONLY\n"
    "from typing import Annotated, Optional\n"
    "from pydantic import BaseModel, ConfigDict, Field\n"
    "@dataclass(kw_only=True)\n"
    "class C:\n"
    "    a: int\n"
    "    b: list = field(default_factory=list)\n"
    "    _: KW_ONLY\n"
    "    if True:\n"
    "        c: 'Optional[int]' = None\n"
    "class M(BaseModel, extra='forbid'):\n"
    "    model_config = ConfigDict(frozen=True)\n"
    "    d: Annotated[int, Field(default=1)]\n"
    "import functools\n"
    "def logged(fn):\n"
    "    @functools.wraps(fn)\n"
    "    def wrapper(*args, **kwargs):\n"
    "        return fn(*args, **kwargs)\n"
    "    return wrapper\n"
    "def f(a, /, *rest, k=1, **kw):\n"
    "    global seen\n"
    "    seen = globals()\n"
    "    f(1, *rest, k=2, **kw)\n"
    "f = logged(f)\n"
)


def test_a_record_of_a_file_with_every_fact_of_how_a_definition_is_called_reads_back_as_extract_gives_it() -> None:
    """codegraph 0.5.0 (SCHEMA 4): a definition's parameters, its decorators', a class's fields' and configuration's
    shapes (`RawShape`, `RawCall`, `RawField`), a call's arguments and last line, and whether a module may bind names by
    no statement (`dynamic`, `loose`) come back from the cache's JSON as `extract` gives them."""
    one = record("m.py", SIGNED)
    assert one.facts == extract("m.py", SIGNED)
    facts = one.facts
    assert {shape.qualname: shape.again for shape in facts.shapes} == {
        "C": False,
        "M": False,
        "logged": False,
        "f": True,
    }
    assert any(field.nested and field.optional for shape in facts.shapes for field in shape.fields)
    assert any(field.meta for shape in facts.shapes for field in shape.fields)
    assert next(shape.wraps for shape in facts.shapes if shape.qualname == "logged") == "functools.wraps"
    assert next(symbol.params for symbol in facts.symbols if symbol.qualname == "f") == (
        "a",
        "/",
        "*rest",
        "k=",
        "**kw",
    )
    assert any(use.arguments == ("", "*", "k", "**") for use in facts.uses)
    assert facts.dynamic and facts.loose == ("seen",)
    assert read("m.py", json.loads(json.dumps(written(one)))) == one
