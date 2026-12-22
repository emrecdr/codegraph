"""adk-review's resolution cases, kept as data both tools run (tests/golden/resolution.json), and its two measured
limits on time, made here: a long cycle of imports and a path a thousand folders deep."""

from __future__ import annotations

import ast
import json
import time
from pathlib import Path

import pytest

from codegraph import Graph, Import, Use, build, diff
from codegraph.extract import extract

CASES = json.loads((Path(__file__).parent / "golden" / "resolution.json").read_text(encoding="utf-8"))["cases"]


# Guards RULE-002 in docs/project-records/HARD_RULES.md.
@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_a_golden_case_resolves_as_both_tools_agree(case: dict) -> None:
    g = build(case["files"], commit="golden", config=case.get("config"))
    for path, importers in case.get("importers", {}).items():
        assert list(g.importers(path, tests=True)) == importers, path
    for path, symbols in case.get("symbols", {}).items():
        reached = sorted((one.line, one.name, one.symbol) for one in g.imports if one.path == path)
        assert [symbol for _line, _name, symbol in reached] == symbols, path
    for cls, members in case.get("members", {}).items():
        for name, found in members.items():
            assert list(g.lookup(cls, name)) == found, (cls, name)
    for symbol, callers in case.get("callers", {}).items():
        assert sorted({one.user_id for one in g.callers(symbol, tests=True)}) == callers, symbol
    ids = {one.id for one in g.symbols}
    for user, callees in case.get("callees", {}).items():
        # an ambiguous call reaches each candidate, where they are definitions (codegraph 0.5.0)
        reached = {held for one in g.callees(user) for held in (one.symbol, *one.candidates) if held in ids}
        assert sorted(reached) == callees, user
    for user, names in case.get("reads", {}).items():
        for name, found in names.items():
            held = {(one.status, one.symbol or one.target) for one in g.uses if (one.user_id, one.name) == (user, name)}
            assert [list(one) for one in sorted(held)] == found, (user, name)
    if "head" in case:
        _breaks_as_told(case, g)


def _breaks_as_told(case: dict, base: Graph) -> None:
    """A case of the graph diff (amb #1179-#1181): `head` gives the files after a change, a text by path, null for a
    file deleted, each other file as `files` holds it; `moved`, where given, each base path git moved and its head path
    (amb #1182); `broken` holds the lists `diff(base, head, moved)` must give, each record by the head's fields and
    what it lost, the possibly broken by their path, user, name and line, and since codegraph 0.5.0 (amb #1247-#1252)
    each misfit by its call's fields, the definition it misfits, why and the name it gives, and each missing import by
    its fields."""
    after = {path: text for path, text in {**case["files"], **case["head"]}.items() if text is not None}
    delta = diff(base, build(after, commit="head", config=case.get("config")), case.get("moved"))
    found = {
        "uses": [[*_written(one.head)[1:], one.lost] for one in delta.broken_uses],
        "imports": [[*_written(one.head)[1:], one.lost] for one in delta.broken_imports],
        "ambiguous": [[*_written(one.head), one.lost] for one in delta.ambiguous],
        "possibly": [[one.path, one.user, one.name, one.line] for one in delta.possibly_broken],
        "misfits": [[*_written(one.use)[1:], one.symbol, one.why, one.name] for one in delta.misfits],
        "missing_imports": [_written(one)[1:] for one in delta.missing_imports],
    }
    for name, rows in case["broken"].items():
        assert found[name] == rows, name


def _written(one: Use | Import) -> list[str]:
    """A use or an import as a case writes it: which it is, its path, then its user, name and kind, or its module,
    name and the name it binds."""
    if isinstance(one, Use):
        return ["use", one.path, one.user, one.name, one.kind]
    return ["import", one.path, one.module, one.name, one.bound]


def test_a_cycle_of_three_thousand_imports_builds_in_time() -> None:
    """adk-review measured a cycle of 4,000 modules read again from each file: 9.3 s."""
    n = 3_000
    started = time.perf_counter()
    g = build({f"m{i}.py": f"import m{(i + 1) % n}\n" for i in range(n)}, commit="c")
    assert g.importers("m0.py") == ("m2999.py",) and len(g.importers("m0.py", transitive=True)) == n - 1
    assert time.perf_counter() - started < 5.0


def test_star_imports_that_pass_names_on_to_each_other_build_in_time() -> None:
    """The audit of v0.2: a name no module defines was looked for once for every path through star imports, so 30 a
    module, 4 deep, took 26.6 s for 20 such names; each module is now asked once at each depth (0.11 s)."""
    n = 30
    files = {
        f"p/l{level}_{k}.py": "".join(f"from .l{level + 1}_{j} import *\n" for j in range(n))
        if level < 3
        else "x = 1\n"
        for level in range(4)
        for k in range(n)
    }
    files["p/__init__.py"] = "".join(f"from .l0_{j} import *\n" for j in range(n))
    files["m.py"] = "".join(f"from p import missing{i}\n" for i in range(20))
    started = time.perf_counter()
    g = build(files, commit="c")
    assert {one.symbol for one in g.imports if one.path == "m.py"} == {""}
    assert time.perf_counter() - started < 5.0


def test_a_deep_path_is_found_by_its_last_parts_and_indexed_by_no_more() -> None:
    """adk-review measured 100 files 1,000 folders deep: 20 s and 432 MB with every tail of every path a key."""
    deep = "/".join(["a"] * 1_000)
    started = time.perf_counter()
    g = build({f"{deep}/f{i}.py": "x = 1\n" for i in range(100)} | {f"{deep}/app/run.py": "import f7\n"}, commit="c")
    assert g.importers(f"{deep}/f7.py") == (f"{deep}/app/run.py",)
    assert time.perf_counter() - started < 5.0


def test_classes_named_as_their_bases_build_in_time() -> None:
    """adk-review (amb #776): each base named as its own class scanned the file's every definition, 6.3 s for
    20,000."""
    many = "".join(f"class C{i}(C{i}): pass\n" for i in range(30_000))
    started = time.perf_counter()
    build({"m.py": many}, commit="c")
    assert time.perf_counter() - started < 5.0


def test_classes_defined_over_plain_names_build_in_time() -> None:
    """The review of 0.2.11-0.2.12: a class defined over a plain name of its own, `A = None` then `class A`, forgot the
    name by scanning every definition, and 20,000 such took 10.9 s; a name no class statement defined goes alone."""
    names = "".join(f"A{i} = None\n" for i in range(20_000))
    classes = "".join(f"class A{i}:\n    def m(self): pass\n" for i in range(20_000))
    start = time.perf_counter()
    g = build({"m.py": names + classes}, commit="c")
    assert time.perf_counter() - start < 5.0
    assert sum(one.kind == "class" for one in g.symbols) == 20_000


def test_a_module_of_many_imports_and_classes_builds_in_time() -> None:
    """The code review of 0.2.11-0.2.12: each base and each defined name a module was asked about rescanned its
    imports for its star imports, so 40,000 imports and as many classes on one base took 10.7 s; read once a module.
    The limit sits between the fixed code's slowest runner and the defect: measured in 0.5.3's CI, up to 5.06 s on
    GitHub's macOS runner (2.2-2.5 s here), so the limit below, which the defect fails everywhere (adk-review's yes,
    amb #1387)."""
    imports = "".join(f"import mod{i}\n" for i in range(40_000))
    classes = "".join(f"class C{i}(Base): pass\n" for i in range(40_000))
    start = time.perf_counter()
    g = build({"m.py": imports + "class Base: pass\n" + classes}, commit="c")
    assert time.perf_counter() - start < 8.0
    assert g.parents("m.py::C0") == ("m.py::Base",)


def test_a_module_of_many_stars_and_classes_on_an_imported_base_builds_in_time() -> None:
    """The code review of 0.2.14: each base asked of every star before its class, so 5,000 star imports and 5,000
    classes on one imported base took 7.5 s, and 20,000 of each 76.6 s; each star asked once a module and name now."""
    stars = "".join(f"from s{i} import *\n" for i in range(5_000))
    classes = "".join(f"class C{i}(Base): pass\n" for i in range(5_000))
    files = {"m.py": "from y import Base\n" + stars + classes, "y.py": "class Base: pass\n"}
    start = time.perf_counter()
    g = build({**files, **{f"s{i}.py": "x = 1\n" for i in range(5_000)}}, commit="c")
    assert time.perf_counter() - start < 5.0
    assert g.parents("m.py::C0") == ("y.py::Base",)


def test_many_copies_of_a_deep_package_imported_ambiguously_build_in_time() -> None:
    """The simplify pass of #13 and #14: each ambiguous import asked every candidate for a plain module on its way,
    part by part, so 100 copies of a package 32 deep, imported three ways by 500 files, took 17.3 s, not 86 ms; each
    path keeps the depth of its deepest plain module now. Every copy is installed, so on the users' path (0.4.0)."""
    chain = [f"p{k}" for k in range(1, 32)]
    files = {"/".join([f"copy{i}", *chain[:k], "__init__.py"]): "" for i in range(100) for k in range(1, 32)}
    files |= {"/".join([f"copy{i}", *chain, "m.py"]): "X = 1\n" for i in range(100)}
    dotted = ".".join([*chain, "m"])
    text = f"import {dotted}\nfrom {'.'.join(chain)} import m\nfrom {dotted} import X\n"
    start = time.perf_counter()
    users = {f"user{j}.py": text for j in range(500)}
    g = build({**files, **users}, commit="c", installed=[f"copy{i}" for i in range(100)])
    assert time.perf_counter() - start < 5.0
    assert {one.status for one in g.imports} == {"ambiguous"}


def test_many_copies_of_a_top_package_importing_its_own_modules_build_in_time() -> None:
    """Review round 1 of 0.3.3: each import of a package's own module from inside it asked every other root's copy of
    the package whether it extends its `__path__`, and every root that holds the name whether it is above the own one,
    so 3,000 copies of `app`, 3 importers each, and 1,000 copies of `azure` extending it took 14.1 s; once a name now
    (0.6 s, measured)."""
    files = {f"copy{i}/app/__init__.py": "" for i in range(3_000)} | {f"copy{i}/app/x.py": "" for i in range(3_000)}
    files |= {f"copy{i}/app/m{k}.py": "import app.x\n" for i in range(3_000) for k in range(3)}
    files |= {f"sdk/p{i}/azure/__init__.py": "__path__ = []\n" for i in range(1_000)}
    files |= {
        f"sdk/p{i}/azure/m{i}_{k}.py": f"import azure.m{i}_{(k + 1) % 5}\n" for i in range(1_000) for k in range(5)
    }
    start = time.perf_counter()
    g = build(files, commit="c")
    assert time.perf_counter() - start < 5.0
    assert g.importers("copy7/app/x.py") == tuple(f"copy7/app/m{k}.py" for k in range(3))
    assert g.importers("sdk/p7/azure/m7_0.py") == ("sdk/p7/azure/m7_4.py",)


def _chain(depth: int) -> str:
    """A function returning a chain of `depth` calls on its parameter, `y.a().a()...`."""
    return "def g(y):\n    return y" + ".a()" * depth + "\n"


def _parses(text: str) -> bool:
    """Whether this platform's parser takes `text`: its depth follows the C stack."""
    try:
        ast.parse(text)
    except RecursionError, MemoryError:
        return False
    return True


def test_a_huge_expression_and_a_long_chain_of_calls_are_walked_in_time() -> None:
    """Expressions are walked with an explicit stack, never by recursion: a list of 50,000 names and a chain of calls
    as deep as this platform's parser takes, each in time. A callee's name is written from its last `PARTS_READ`
    parts, so the chain is not unwound again at each call. The parser's depth follows the C stack: 20,000 calls parse
    on an 8 MB one (macOS, Linux; 100,000 raise RecursionError), 5,000 on Windows' 1-2 MB (CI of 0.4.0, measured with
    `threading.stack_size`); a file deeper than the parser takes is unparsed, never walked. 2,000 is still twice
    Python's recursion limit, so a recursive walk fails at any depth this test takes."""
    names = "X = [" + ", ".join(f"f{i}" for i in range(50_000)) + "]\n"
    chain = next(text for depth in (20_000, 10_000, 5_000, 2_000) if _parses(text := _chain(depth)))
    started = time.perf_counter()
    g = build({"m.py": "def f7(): pass\n" + names, "c.py": chain}, commit="c")
    assert time.perf_counter() - started < 5.0
    assert [(one.user, one.symbol) for one in g.uses if one.name == "f7"] == [("X", "m.py::f7")]
    assert {one.name for one in g.uses if one.path == "c.py"} >= {"y.a", "y.a().a"}


def test_many_calls_of_imported_names_and_methods_resolve_in_time() -> None:
    """Each distinct use is resolved once a file, and the walk makes few objects the garbage collector counts: 50,000
    calls of an imported function and of a method on the object, in one module, resolve as the first does. A tuple,
    a generator and a closure a node made 100,000 such take 2.65 s to walk alone, 0.53 s with no collection
    (measured on 3.14.10)."""
    body = "".join("        helper()\n        self.run()\n" for _ in range(25_000))
    files = {
        "util.py": "def helper(): pass\n",
        "m.py": f"from util import helper\nclass A:\n    def run(self):\n{body}",
    }
    started = time.perf_counter()
    g = build(files, commit="c")
    assert time.perf_counter() - started < 5.0
    assert {one.symbol for one in g.uses} == {"util.py::helper", "m.py::A.run"} and len(g.uses) == 50_000


def test_fixtures_requested_under_a_chain_of_conftest_files_resolve_in_time() -> None:
    """A request walks conftest.py up from its file's folder: 400 folders deep, each holding a conftest.py with an
    autouse fixture and a test module of 20 tests requesting the top's fixture and its own folder's; each module's
    chain is found once (calls and uses, fixtures, 0.4.0)."""
    folders = ["/".join(["t"] * depth) for depth in range(1, 401)]
    files = {"conftest.py": "import pytest\n@pytest.fixture\ndef top():\n    return 1\n"}
    for depth, folder in enumerate(folders):
        files[f"{folder}/conftest.py"] = (
            f"import pytest\n@pytest.fixture(autouse=True)\ndef f{depth}(top):\n    return top\n"
        )
        files[f"{folder}/test_m.py"] = "".join(f"def test_{k}(top, f{depth}):\n    pass\n" for k in range(20))
    started = time.perf_counter()
    g = build(files, commit="c")
    assert time.perf_counter() - started < 5.0
    deepest = f"{folders[-1]}/test_m.py"
    assert {one.symbol for one in g.uses if one.path == deepest and one.user == ""} == {
        f"{folder}/conftest.py::f{depth}" for depth, folder in enumerate(folders)
    }


def test_many_dispatching_calls_to_a_method_of_a_class_with_many_subclasses_index_in_time() -> None:
    """codegraph 0.5.0, item 2 (amb #1214/#1215): the first `callers` of the standard library took 92 s, as each
    dispatching call walked every class below its method's again for the overrides it may run (159,354 walks, 321
    million steps, `self.assertEqual` below `unittest.TestCase`); 20,000 `self.m()` calls on a class with 3,000
    subclasses took 11.5 s. Each method's overrides are found once a graph now."""
    body = "".join("        self.m()\n" for _ in range(20_000))
    subclasses = "".join(f"class S{i}(Base):\n    pass\n" for i in range(3_000))
    files = {
        "base.py": f"class Base:\n    def m(self):\n        pass\n\n    def run(self):\n{body}",
        "subs.py": f"from base import Base\n{subclasses}class Last(Base):\n    def m(self):\n        pass\n",
    }
    g = build(files, commit="c")
    started = time.perf_counter()
    found = g.callers("subs.py::Last.m")
    assert time.perf_counter() - started < 5.0
    assert len(found) == 20_000 and all(one.dispatch and one.symbol == "base.py::Base.m" for one in found)


def test_a_chain_of_packages_1000_deep_finds_its_own_top_once() -> None:
    """The simplify pass of 0.3.2: each import walked its importer's chain of packages up to the top, and 3,000 imports
    at the bottom of a chain 1,000 deep took 5.9 s; each package's top is found once now (0.28 s, measured)."""
    files = {"/".join(["p"] * depth + ["__init__.py"]): "" for depth in range(1, 1001)}
    files["/".join(["p"] * 1000 + ["m.py"])] = "".join(f"import p.x{n}\n" for n in range(3000))
    started = time.perf_counter()
    build(files, commit="c")
    assert time.perf_counter() - started < 5.0


def test_a_notebook_of_thousands_of_ipython_lines_is_unparsed_in_time() -> None:
    """Each line set aside parses the whole notebook again, so one of thousands of such lines costs the square of its
    length (1,000 in 2,000 lines took 1.6 s): past `_ASIDE_CHARS` of parsing it is unparsed, with why, never read for
    longer; one of a few hundred is read."""
    lines = "".join(f"!echo {at}\nx{at} = {at}\n" for at in range(3_000))
    started = time.perf_counter()
    facts = extract("nb.py", f"# Databricks notebook source\n{lines}")
    assert time.perf_counter() - started < 5.0
    assert (
        not facts.file.parsed
        and facts.file.why == "not parsed: a notebook with more lines IPython runs than are set aside"
    )
    few = "".join(f"!echo {at}\nx{at} = {at}\n" for at in range(200))
    assert len(extract("nb.py", f"# Databricks notebook source\n{few}").symbols) == 200
