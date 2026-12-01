"""The graph as JSON: deterministic, versioned, read back whole."""

from __future__ import annotations

import json

import pytest
from conftest import graph

from codegraph import SCHEMA, VERSION, Graph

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
