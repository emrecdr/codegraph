"""The graph as JSON: deterministic, versioned, read back whole."""

from __future__ import annotations

import json
import sys
import tomllib
import types
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import graph

from codegraph import SCHEMA, VERSION, Graph, Symbol, build, model

FILES = {"b.py": "from a import f\n", "a.py": "def f(): pass\nclass C: pass\n", "c.ts": "x"}


def test_json_reads_back_as_the_same_graph() -> None:
    g = graph(FILES)
    assert Graph.from_json(g.to_json()) == g


def test_json_is_the_same_whatever_order_the_files_came_in() -> None:
    backwards = dict(reversed(list(FILES.items())))
    assert graph(FILES).to_json() == graph(backwards).to_json()


def test_json_names_its_schema_and_its_commit_and_refuses_another_schema() -> None:
    text = graph(FILES, commit="HEAD+dirty").to_json()
    assert f'"schema":{SCHEMA}' in text and '"commit":"HEAD+dirty"' in text
    with pytest.raises(ValueError, match="schema"):
        Graph.from_json(text.replace(f'"schema":{SCHEMA}', '"schema":999'))


def test_json_reads_back_an_ambiguous_imports_candidates() -> None:
    held = graph({"a/utils.py": "", "b/utils.py": "", "main.py": "import utils\n"})
    assert Graph.from_json(held.to_json()) == held


def test_json_reads_back_an_import_outside_that_runs_packages_here_and_refuses_one_naming_nothing_that_does() -> None:
    """0.4.1, adk-review's proposal P1: an import outside the repository lists the packages here it runs on the way,
    `import pkg._native` pkg/__init__.py; an unresolved one, a relative import naming no file, runs none known."""
    held = graph({"pkg/__init__.py": "", "m.py": "import pkg._native\nfrom .x import y\n"})
    assert [(one.status, one.packages) for one in held.imports] == [
        ("external", ("pkg/__init__.py",)),
        ("unresolved", ()),
    ]
    assert Graph.from_json(held.to_json()) == held
    crafted = replace(held, imports=(held.imports[0], replace(held.imports[1], packages=("pkg/__init__.py",))))
    with pytest.raises(ValueError, match="status"):
        Graph.from_json(crafted.to_json())


def test_json_another_version_wrote_is_refused() -> None:
    """A fix to extraction changes the facts with no new schema (the code review of v0.2)."""
    text = graph(FILES).to_json()
    with pytest.raises(ValueError, match="build it again"):
        Graph.from_json(text.replace(f'"codegraph {VERSION}"', '"codegraph 0.1.0"'))


def test_json_naming_a_path_that_holds_two_colons_reads_back() -> None:
    """The Graphify audit: git lists `d/a::b.py` on POSIX, and a graph naming it in a definition's id was refused as
    naming none of its own files: the id was cut at its first `::`."""
    held = graph({"d/a::b.py": "class A: pass\nclass B(A): pass\n"})
    assert held.parents("d/a::b.py::B") == ("d/a::b.py::A",)
    assert Graph.from_json(held.to_json()) == held


def test_json_naming_a_file_at_a_path_git_never_lists_is_refused_though_the_file_is_listed() -> None:
    """The audit of v0.2: a crafted graph listed `/etc/passwd`, unparsed, as this library lists such a path, and gave
    it a definition, whose lines a tool would have read. A graph this library wrote, listing one, reads back."""
    held = graph({"/abs/a.py": "x = 1\n", "m.py": "import a\n"})
    assert Graph.from_json(held.to_json()) == held
    crafted = json.loads(graph(FILES).to_json())
    crafted["files"].append({"main": False, "parsed": False, "path": "/etc/passwd", "test": False, "why": "not Python"})
    crafted["symbols"][0]["path"] = "/etc/passwd"
    with pytest.raises(ValueError, match="none of its files at a path git lists"):
        Graph.from_json(json.dumps(crafted))


@pytest.mark.parametrize(
    ("files", "record", "field", "value"),
    [
        (FILES, "imports", "packages", "abc"),
        (FILES, "imports", "line", True),
        (FILES, "imports", "status", "maybe"),
        (FILES, "imports", "target", "/etc/shadow"),
        (FILES, "symbols", "path", "../a.py"),
        (FILES, "files", "extra", 1),
        ({"x.py": ""}, "files", "path", "/etc/x.py"),
    ],
    ids=[
        "packages a string",
        "a line a bool",
        "a status no import has",
        "a target outside the graph",
        "a symbol outside the graph",
        "a field this library does not write",
        "a parsed file at a path git never lists",
    ],
)
def test_json_no_version_of_this_library_wrote_is_refused(files, record, field, value) -> None:
    """A graph may come from a file another hand wrote: each record holds the fields this library writes, each of its
    type, and names only the graph's own files (the code review of v0.2)."""
    held = json.loads(graph(files).to_json())
    held[record][0][field] = value
    with pytest.raises(ValueError, match=r"as this library writes|never lists|none of its files"):
        Graph.from_json(json.dumps(held))


WITHHELD = {
    "app/core.py": "class Engine: pass\n",
    "app/main.py": "from app.core import Engine\nclass Car(Engine): pass\n",
    "tests/test_main.py": "from app.main import Car\n",
}
SECRET = Symbol("app/keys.py", "SECRET", "variable", 1, 1, 9)


def _first(records: tuple, **changes) -> tuple:
    return (replace(records[0], **changes), *records[1:])


@pytest.mark.parametrize(
    ("crafted", "said"),
    [
        (lambda g: replace(g, symbols=tuple(sorted((*g.symbols, SECRET)))), "a file it did not read"),
        (lambda g: replace(g, imports=_first(g.imports, symbol="app/core.py::Nope")), "none of its definitions"),
        (lambda g: replace(g, imports=_first(g.imports, symbol="app/core.py")), "none of its definitions"),
        (lambda g: replace(g, symbols=_first(g.symbols, first=10, head=5, last=1)), "lines are not in order"),
        (lambda g: replace(g, files=tuple(sorted((*g.files, g.files[0])))), "twice"),
        (lambda g: replace(g, files=g.files[::-1]), "not in the order"),
        (lambda g: replace(g, imports=_first(g.imports, status="external")), "status"),
        (
            lambda g: replace(
                g, imports=_first(g.imports, status="ambiguous", target="", symbol="", candidates=("app/core.py",))
            ),
            "status",
        ),
        (lambda g: replace(g, covers=_first(g.covers, test="app/main.py", target="app/core.py")), "Covers"),
    ],
    ids=[
        "a definition on a file the caller withheld",
        "an import reaching no definition there is",
        "an import reaching a file as its definition",
        "a definition's lines backwards",
        "a file twice",
        "files out of order",
        "an import outside the repository naming a file",
        "an ambiguous import with one candidate",
        "a test reaching a file from no test",
    ],
)
def test_json_whose_records_do_not_hold_together_as_this_library_writes_them_is_refused(crafted, said) -> None:
    """The audit of v0.2.5: each record of these was as this library writes one, and the graph was read back,
    whatever its records said of each other: a definition on a file the caller withheld above all, whose lines a tool
    would read. None of the library's own graphs breaks these (measured on the standard library and site-packages)."""
    g = build(WITHHELD, commit="c", unread={"app/keys.py": "holds a private key"})
    assert Graph.from_json(g.to_json()) == g
    with pytest.raises(ValueError, match=said):
        Graph.from_json(crafted(g).to_json())


USING = {
    "app/core.py": "class Engine:\n    def run(self):\n        return self.step()\n    def step(self):\n        pass\n",
    "app/main.py": "from app.core import Engine\nimport os\ndef main():\n    Engine().run()\n    os.getcwd()\n",
    "utils.py": "",
    "x/utils.py": "",
    "x/y/amb.py": "import utils\ndef go():\n    utils.f()\n",
}


def _use(g, name: str):
    return next(one for one in g.uses if one.name == name)


def _swap(g, name: str, **changes):
    held = _use(g, name)
    return replace(g, uses=tuple(sorted({*g.uses} - {held} | {replace(held, **changes)})))


@pytest.mark.parametrize(
    ("crafted", "said"),
    [
        (lambda g: _swap(g, "Engine().run", symbol="app/core.py::Nope"), "none of its definitions"),
        (lambda g: _swap(g, "Engine().run", user="nowhere"), "none of its definitions"),
        (lambda g: _swap(g, "Engine().run", path="app/keys.py", user=""), "a file it did not read"),
        (lambda g: _swap(g, "Engine().run", line=0), "line"),
        (lambda g: _swap(g, "Engine().run", target="app/core.py"), "status"),
        (lambda g: _swap(g, "os.getcwd", symbol="app/core.py::Engine"), "status"),
        (lambda g: _swap(g, "os.getcwd", dispatch=True), "status"),
        (lambda g: _swap(g, "utils.f", candidates=("utils.py",)), "status"),
        (lambda g: _swap(g, "utils.f", dispatch=True), "status"),
        (lambda g: _swap(g, "utils.f", candidates=("app/core.py::Engine.run", "app/core.py::Nope")), "definitions"),
        (lambda g: replace(g, uses=g.uses[::-1]), "not in the order"),
    ],
    ids=[
        "a use reaching no definition there is",
        "a use by no definition there is",
        "a use on a file the caller withheld",
        "a use at line 0",
        "a use reaching a definition and a file",
        "a use outside the repository naming a definition",
        "a use outside the repository that dispatches",
        "an ambiguous use with one candidate",
        "an ambiguous use between files that dispatches",
        "an ambiguous use between definitions, one there is not",
        "uses out of order",
    ],
)
def test_json_whose_uses_do_not_hold_together_as_this_library_writes_them_is_refused(crafted, said) -> None:
    """A use names definitions and files a tool reads, so one another hand wrote is held to what `link` makes, as
    every other record is (the audit of v0.2.5): by a definition the graph holds, on a file it read, its status
    agreeing with what it reaches. None of the library's own graphs of the standard library, site-packages,
    codegraph, adk-spec and adk-review breaks these (measured)."""
    g = build(USING, commit="c", unread={"app/keys.py": "holds a private key"})
    assert {one.status for one in g.uses} == {"local", "external", "ambiguous"}
    assert Graph.from_json(g.to_json()) == g
    with pytest.raises(ValueError, match=said):
        Graph.from_json(crafted(g).to_json())


def test_json_a_use_s_fields_are_typed_as_this_library_writes_them() -> None:
    held = json.loads(graph(USING).to_json())
    held["uses"][0]["kind"] = "jump"
    with pytest.raises(ValueError, match="as this library writes"):
        Graph.from_json(json.dumps(held))


#: The line that makes model.py's annotations strings as written; PEP 649/749 make it look redundant on 3.14.
FUTURE = "from __future__ import annotations\n"


def test_json_reads_back_alike_whether_or_not_model_s_annotations_are_kept_as_written(monkeypatch) -> None:
    """The read-only audit of 2026-12-23, P2: `_shape` read each field's annotation as `str(field.type)`, the name as
    written (`str`, `Kind`, `tuple[str, ...]`) only while model.py keeps the future import; without it a field's type
    is the class itself, and every stored graph raised KeyError. model.py run without the import reads each record's
    fields as written, and a graph back whole, as it does with it."""
    source = Path(model.__file__).read_text(encoding="utf-8")
    assert FUTURE in source
    plain = types.ModuleType("codegraph._model_without_future")
    plain.__package__ = "codegraph"
    monkeypatch.setitem(sys.modules, plain.__name__, plain)
    # dont_inherit: compile would take this file's own future import
    exec(compile(source.replace(FUTURE, "", 1), model.__file__, "exec", dont_inherit=True), plain.__dict__)
    assert {name: plain._shape(kind) for name, kind in plain._RECORDS.items()} == {
        name: model._shape(kind) for name, kind in model._RECORDS.items()
    }
    held = graph(USING | {"test_a.py": "import a\n", "a.py": "class B:\n    pass\nclass C(B):\n    pass\n"})
    assert all(getattr(held, name) for name in model._RECORDS)
    assert plain.Graph.from_json(held.to_json()).to_json() == held.to_json()


def test_the_version_is_the_project_s_own() -> None:
    """The audit of v0.2.5: `VERSION` and pyproject.toml's version are moved by hand together, and a cache keyed by
    one would miss the other's change."""
    project = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["version"] == VERSION


def test_json_reads_back_schema_4_s_fields_and_refuses_records_link_never_makes() -> None:
    """codegraph 0.5.0 (SCHEMA 4): a definition's parameters, whether signed, and its marks; a call's arguments and a
    use's last line; an import `missing`. Each is held to what `link` makes, measured first on the standard library,
    site-packages, adk-spec and adk-review, none of whose graphs breaks a rule."""
    text = "from lib import gone\nclass C:\n    @property\n    def size(self): pass\n"
    g = graph({"lib.py": "x = 1\n", "m.py": f"{text}def f(a, *, b=1): f(\n    1, b=2)\n"})
    assert Graph.from_json(g.to_json()) == g
    held = {one.qualname: one for one in g.symbols}
    f, size, x = held["f"], held["C.size"], held["x"]
    call = next(one for one in g.uses if one.kind == "call")
    missing = next(one for one in g.imports if one.status == "missing")
    assert (f.params, f.signed, size.marks) == (("a", "*", "b="), True, ("property",))
    assert (call.arguments, call.line, call.last) == (("", "b"), 5, 6)

    def symbol(old: Symbol, **changed: object) -> Graph:
        return replace(g, symbols=tuple(replace(one, **changed) if one == old else one for one in g.symbols))

    def use(**changed: object) -> Graph:
        return replace(g, uses=tuple(replace(one, **changed) if one == call else one for one in g.uses))

    crafted = [
        symbol(f, params=("a b",)),
        symbol(f, params=("**k", "a")),
        symbol(f, params=("/", "/")),
        symbol(f, marks=("unknown",)),
        symbol(f, marks=("property", "abstract")),
        symbol(x, params=("a",)),
        symbol(x, signed=True),
        use(last=call.line - 1),
        use(kind="read"),
        use(arguments=("1",)),
        replace(g, imports=tuple(replace(one, target="") if one == missing else one for one in g.imports)),
    ]
    for one in crafted:
        with pytest.raises(ValueError, match=r"as this library writes|status|last line"):
            Graph.from_json(one.to_json())


def test_json_reads_back_what_a_call_s_name_was_looked_up_on_and_refuses_it_on_any_other_record() -> None:
    """`Use.on` (codegraph 0.5.0, amb #1271): `class` or `object` on a call reaching a definition alone; one another
    hand wrote on a read, on a call that reaches nothing here, or of a value no `On` names, is refused."""
    g = graph({"m.py": "class C:\n    def m(self):\n        return self.m()\n\n\ndef f(o: C):\n    o.m\n    g()\n"})
    assert Graph.from_json(g.to_json()) == g
    called = next(one for one in g.uses if one.name == "self.m")
    read = next(one for one in g.uses if one.name == "o.m")
    nowhere = next(one for one in g.uses if one.name == "g")
    assert (called.on, read.on, nowhere.on) == ("object", "", "")

    def changed(old: object, **fields: object) -> Graph:
        return replace(g, uses=tuple(replace(one, **fields) if one == old else one for one in g.uses))

    for one in (changed(read, on="object"), changed(nowhere, on="class"), changed(called, on="instance")):
        with pytest.raises(ValueError, match=r"looked up on|of its annotated type|as this library writes"):
            Graph.from_json(one.to_json())
