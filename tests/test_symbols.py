"""What a file defines, with the lines a tool renders it by, and no text of its own."""

from __future__ import annotations

import pytest
from conftest import graph

from codegraph import build, looks_like_test

SOURCE = '''\
"""A module docstring that must never reach the graph."""
import os

LIMIT = 40_000
SECRET_KEY: str = "not-in-the-graph"


@cache
@other
def load(
    path: str,
    size: int = 512,
) -> str:
    """A docstring."""
    return path


class Reader(Base):
    """Reads."""

    mode = "rb"

    def read(self, n: int) -> bytes:
        return b""

    class Inner:
        def deep(self): pass

    def outer(self):
        def nested():
            return 1
        return nested
'''


def _by_name(g):
    return {symbol.qualname: symbol for symbol in g.symbols}


def test_functions_classes_methods_and_variables_are_named_in_their_module() -> None:
    symbols = _by_name(graph({"pkg/io.py": SOURCE}))
    kinds = {name: symbol.kind for name, symbol in symbols.items()}
    assert kinds == {
        "LIMIT": "variable",
        "SECRET_KEY": "variable",
        "load": "function",
        "Reader": "class",
        "Reader.mode": "variable",
        "Reader.read": "method",
        "Reader.Inner": "class",
        "Reader.Inner.deep": "method",
        "Reader.outer": "method",
    }, "a function inside a function is no symbol of the module"


def test_a_definition_runs_from_its_first_decorator_and_its_head_ends_the_signature() -> None:
    load = _by_name(graph({"pkg/io.py": SOURCE}))["load"]
    assert (load.first, load.head, load.last) == (8, 13, 15)
    read = _by_name(graph({"pkg/io.py": SOURCE}))["Reader.read"]
    assert (read.first, read.head, read.last) == (23, 23, 24)


def test_a_symbol_has_an_id_by_its_file_and_name() -> None:
    assert _by_name(graph({"pkg/io.py": SOURCE}))["Reader.read"].id == "pkg/io.py::Reader.read"


def test_the_graph_holds_no_source_text_beyond_names_paths_and_lines() -> None:
    """The rule both tools agreed: no docstring, signature, default or literal value."""
    text = graph({"pkg/io.py": SOURCE}).to_json()
    for held in ("docstring", "not-in-the-graph", "40000", "40_000", "512", "bytes", "rb", "Reads"):
        assert held not in text, held


def test_a_main_module_is_marked() -> None:
    g = graph({"tool/__main__.py": "x = 1\n", "run.py": 'if __name__ == "__main__":\n    pass\n', "lib.py": "y = 2\n"})
    assert {file.path for file in g.files if file.main} == {"tool/__main__.py", "run.py"}


def test_a_path_a_caller_did_not_list_as_git_does_is_refused() -> None:
    for path in ("/abs/a.py", "C:/a.py", "a\\b.py", "a/../b.py", "./a.py", ""):
        with pytest.raises(ValueError, match="path"):
            build({path: "x = 1\n"}, commit="c", tests=looks_like_test)
