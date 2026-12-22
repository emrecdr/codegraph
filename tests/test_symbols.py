"""What a file defines, with the lines a tool renders it by, and no text of its own."""

from __future__ import annotations

import ast
import types

import pytest
from conftest import graph

from codegraph import build
from codegraph.extract import _parsed, extract, facts_of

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


# Guards RULE-003 in docs/project-records/HARD_RULES.md.
def test_the_graph_holds_no_source_text_beyond_names_paths_and_lines() -> None:
    """The rule both tools agreed: no docstring, signature, default or literal value."""
    text = graph({"pkg/io.py": SOURCE}).to_json()
    for held in ("docstring", "not-in-the-graph", "40000", "40_000", "512", "bytes", "rb", "Reads"):
        assert held not in text, held


def test_a_main_module_is_marked() -> None:
    g = graph({"tool/__main__.py": "x = 1\n", "run.py": 'if __name__ == "__main__":\n    pass\n', "lib.py": "y = 2\n"})
    assert {file.path for file in g.files if file.main} == {"tool/__main__.py", "run.py"}


def test_a_path_git_would_not_list_is_listed_unparsed_never_read() -> None:
    """adk-review's call: listed with why, never raised; a backslash is a letter of a POSIX file's name."""
    unlisted = ("/abs/a.py", "C:/a.py", "a/../b.py", "./a.py", "a\0b.py")  # NUL: the audit of v0.2.5
    g = build(dict.fromkeys((*unlisted, "a\\b.py"), "x = 1\n"), commit="c")
    assert {file.path: file.why for file in g.unparsed()} == dict.fromkeys(unlisted, "not a path git lists")
    assert [symbol.path for symbol in g.symbols] == ["a\\b.py"]


def test_the_head_is_the_signatures_colon_whatever_stands_around_the_body() -> None:
    """Found by the code review of v1: a comment or a blank line above the body was taken into the signature, and a
    body on the signature's last line cut it short."""
    source = "def f(x):\n    # a comment\n\n    return x\n\ndef h(\n    a): return a\n\ndef g(\n    a,\n):\n    pass\n"
    heads = {symbol.qualname: symbol.head for symbol in build({"m.py": source}, commit="c").symbols}
    assert heads == {"f": 1, "h": 7, "g": 11}


def test_the_head_is_the_first_colon_after_the_signatures_last_part() -> None:
    """The audit of v0.2: a body on the colon's line after a signature of several lines, and a colon before a `#` in
    a default's string, each ended the head a line early. Columns are UTF-8 bytes, so a wide letter moves nothing."""
    source = (
        "def f(\n    a: int,\n): return a\n"  # 1-3
        "class C(\n    object,\n): pass\n"  # 4-6
        'def g(\n    x: str = "a:#b",\n):\n    pass\n'  # 7-10
        'def h(\n    x: str = "ééé",  # see: below\n):\n    pass\n'  # 11-14
        'def k[T: int](\n    x: T,\n) -> "r:t":\n    return {1: x}\n'  # 15-18
    )
    heads = {symbol.qualname: symbol.head for symbol in build({"m.py": source}, commit="c").symbols}
    assert heads == {"f": 3, "C": 6, "g": 9, "h": 13, "k": 17}


def test_an_overload_gives_way_to_the_definition_python_runs_and_a_setter_to_its_getter() -> None:
    """The audit of v0.2: the first `@overload` stub was kept, and a tool rendering it showed no implementation."""
    source = (
        "import typing\n"
        "@typing.overload\ndef f(x: int) -> int: ...\n"  # 2-3
        "@typing.overload\ndef f(x: str) -> str: ...\n"  # 4-5
        "def f(x):\n    return x\n"  # 6-7
        "class P:\n    @property\n    def v(self): return 1\n    @v.setter\n    def v(self, value): pass\n"  # 8-12
    )
    symbols = {symbol.qualname: symbol for symbol in build({"m.py": source}, commit="c").symbols}
    assert (symbols["f"].first, symbols["f"].last) == (6, 7)
    assert (symbols["P.v"].first, symbols["P.v"].last) == (9, 10)


def test_an_attribute_a_method_sets_on_its_object_is_a_variable_of_its_class() -> None:
    """adk-spec's question (amb #740) and Graphify's `_python_self_attr_bindings`: `self.names = ...` named nothing,
    and a member a class sets read as defined nowhere. Through the method's first parameter alone, never a static
    method's or a nested function's; a method or a class variable of the same name keeps its own id."""
    source = (
        "class Source:\n"
        "    kind = 'a'\n"
        "    def __init__(self, names):\n"
        "        self.names, self.size = names, 0\n"
        "        self.kind = 'b'\n"
        "        self.run = None\n"
        "        def inner(other):\n"
        "            other.deep = 1\n"
        "            self.closure = 1\n"
        "    @classmethod\n"
        "    def make(cls):\n"
        "        cls.made: int = 1\n"
        "    @staticmethod\n"
        "    def helper(x):\n"
        "        x.static = 1\n"
        "    def run(self):\n"
        "        pass\n"
    )
    symbols = {one.qualname: (one.kind, one.first) for one in build({"m.py": source}, commit="c").symbols}
    assert symbols == {
        "Source": ("class", 1),
        "Source.kind": ("variable", 2),
        "Source.__init__": ("method", 3),
        "Source.names": ("variable", 4),
        "Source.size": ("variable", 4),
        "Source.make": ("method", 10),
        "Source.made": ("variable", 12),
        "Source.helper": ("method", 13),
        "Source.run": ("method", 16),
    }


def test_an_attribute_set_by_unpacking_a_loop_or_a_with_is_a_variable_too() -> None:
    """The code review of 0.2.5: `*self.rest`, a nested tuple, `for self.i in`, `with ... as self.fh` and `+=` named
    nothing. A loop's and a `with`'s run to their header's line, never their block's end."""
    source = (
        "class A:\n"
        "    def m(self, xs, ctx):\n"
        "        self.a, *self.rest = xs\n"
        "        (self.p, (self.q, self.r)) = xs\n"
        "        for self.i in xs:\n"
        "            pass\n"
        "        with ctx as self.fh:\n"
        "            pass\n"
        "        self.n += 1\n"
    )
    found = build({"m.py": source}, commit="c").symbols
    assert {one.qualname: (one.first, one.last) for one in found if one.kind == "variable"} == {
        "A.a": (3, 3),
        "A.rest": (3, 3),
        "A.p": (4, 4),
        "A.q": (4, 4),
        "A.r": (4, 4),
        "A.i": (5, 5),
        "A.fh": (7, 7),
        "A.n": (9, 9),
    }


def test_a_type_statement_names_a_variable_as_a_type_alias_does() -> None:
    """The audit of v0.2: `type Vector = list[float]` (PEP 695) named nothing, and an import of it reached nothing."""
    source = "type Vector = list[float]\nclass C:\n    type Row = list[int]\ndef f():\n    type Local = int\n"
    g = build({"m.py": source, "use.py": "from m import Vector\n"}, commit="c")
    assert {s.qualname: s.kind for s in g.symbols} == {
        "Vector": "variable",
        "C": "class",
        "C.Row": "variable",
        "f": "function",
    }
    assert [one.symbol for one in g.imports] == ["m.py::Vector"]


@pytest.mark.parametrize("end", ["\n", "\r\n", "\r"], ids=["LF", "CRLF", "CR"])
def test_windows_line_endings_are_read_as_python_reads_them(end: str) -> None:
    """codegraph runs mostly on Windows, where git checks files out with CRLF: lines, heads and imports hold as with
    LF, and an old lone CR ends a line too, as Python's tokenizer reads it."""
    text = "import os\n\ndef f(\n    a,\n):\n    # note\n    return a\n".replace("\n", end)
    g = build({"m.py": text, "os2.py": ""}, commit="c")
    (symbol,) = g.symbols
    assert (symbol.first, symbol.head, symbol.last) == (3, 5, 7)
    assert [one.module for one in g.imports] == ["os"]


def test_a_loop_s_or_a_with_s_attribute_runs_to_its_header_s_last_line() -> None:
    """adk-review (amb #776): a header over several lines ended at its target's line, short of the iterable's or the
    last context manager's."""
    source = (
        "class A:\n"
        "    def m(self, ctx):\n"
        "        for self.i in (\n"
        "            1, 2):\n"
        "            pass\n"
        "        with ctx as self.fh, open(\n"
        "            'x'):\n"
        "            pass\n"
    )
    found = build({"m.py": source}, commit="c").symbols
    assert {one.qualname: (one.first, one.last) for one in found if one.kind == "variable"} == {
        "A.i": (3, 4),
        "A.fh": (6, 7),
    }


@pytest.mark.parametrize("earlier", ["A = None\n", "def A():\n    pass\n"], ids=["a variable", "a function"])
def test_a_class_defined_over_a_plain_name_is_the_class(earlier: str) -> None:
    """The audit of 0.2.11, against CPython: `A = None` and then `class A:` kept `A` a variable, its `A.m` a method
    of it, so open_bases named `A` open where Python binds the class; the standard library's enum.py binds `Enum`
    and `Flag` so before defining them, and 44 of its classes named `enum.Enum` or `enum.Flag` open."""
    g = graph({"m.py": earlier + "class A:\n    def m(self):\n        pass\nclass Sub(A):\n    pass\n"})
    assert [(one.qualname, one.kind) for one in g.symbols] == [("A", "class"), ("A.m", "method"), ("Sub", "class")]
    assert (g.open_bases("m.py::Sub"), g.lookup("m.py::Sub", "m")) == ((), ("m.py::A.m",))


def test_a_class_in_another_branch_than_a_plain_name_is_an_alternative_to_it() -> None:
    """The corpus diff of 0.2.12: `try: A = make()` and `except NameError: class A:` (the standard library's _pyio
    `UnsupportedOperation`, ctypes' `c_int` by platform) are alternatives, either of which may run: the first kept
    stands, as for two classes in two branches; only a class in the same list is defined over the name."""
    g = graph({"m.py": "try:\n    A = make()\nexcept NameError:\n    class A:\n        pass\n"})
    assert [(one.qualname, one.kind) for one in g.symbols] == [("A", "variable")]


def test_a_class_over_a_plain_name_in_its_list_is_the_class_though_a_branch_defined_it_first() -> None:
    """The code review of 0.2.11-0.2.12, against CPython: `if ...: A = 1`, then `A = None` and `class A` in one list
    kept A a variable, as the list the name was first defined in was a branch's; every list it is defined in counts."""
    branch = "import sys\nif sys.platform == 'win32':\n    A = 1\n"
    source = branch + "A = None\nclass A:\n    def m(self): pass\nclass Sub(A): pass\n"
    g = graph({"m.py": source})
    assert [(one.qualname, one.kind) for one in g.symbols] == [("A", "class"), ("A.m", "method"), ("Sub", "class")]
    assert g.open_bases("m.py::Sub") == ()


def test_a_method_s_bare_annotation_sets_nothing() -> None:
    """The code review of 0.2.10, against CPython: `self.x: int` with no value in a method read as the class setting
    `x`, and `lookup` stopped there, where Python sets nothing and `C().x` is the base's; with a value it sets it."""
    source = "class B:\n    x = 1\nclass C(B):\n    def __init__(self):\n        self.x: int\n        self.y: int = 2\n"
    g = graph({"m.py": source})
    assert [one.qualname for one in g.symbols] == ["B", "B.x", "C", "C.__init__", "C.y"]
    assert g.lookup("m.py::C", "x") == ("m.py::B.x",)


def test_a_name_unpacked_from_a_nested_or_starred_target_is_defined() -> None:
    """The audit of v0.2.5: `(a, (b, *c)) = ...` defined `a` alone, and a star import's `b` could then answer for the
    module's own."""
    g = build({"m.py": "(a, (b, *c)) = (1, (2, 3, 4))\nclass K:\n    x, *y = 1, 2\n"}, commit="c")
    assert sorted(one.qualname for one in g.symbols) == ["K", "K.x", "K.y", "a", "b", "c"]


def test_the_facts_of_a_tree_parsed_already_are_extract_s_and_build_takes_facts_held() -> None:
    """codegraph_rag parses each file once for its facts and its words (0.4.0): the facts from a tree a caller parsed,
    its text as `extract` parses it, a byte-order mark taken off, are `extract`'s; and `build` takes the facts a caller
    holds (its record cache) as they are, extracting the others."""
    files = {
        "m.py": SOURCE,
        "crlf.py": "class K:\r\n    def h(self):\r\n        self.x = 1\r\n",
        "bom.py": "\ufeffdef g(): pass\n",
    }
    for path, text in files.items():
        read = text.removeprefix("\ufeff")
        assert facts_of(path, read, ast.parse(read)) == extract(path, text), path
    held = extract("a.py", "y = 1\n")
    g = build({"a.py": "x = 1\n", "b.py": "from a import y\n"}, commit="c", extracted={"a.py": held})
    assert [one.id for one in g.symbols] == ["a.py::y"]
    assert [one.symbol for one in g.imports] == ["a.py::y"]


def test_a_caller_keeps_each_file_s_facts_by_its_path_and_text_through_the_public_names() -> None:
    """adk-review builds a commit's graph and its parent's, most files the same text in both, and keeps each file's
    facts to build the second from the first's (amb #1179-#1181, the owner's approval of 2026-12-09): `facts_of`
    and `FileFacts` are public, and a fact kept is handed back to `build` as it is. Kept by the text alone, a
    file's facts would give another file's definitions: each id holds its path."""
    import codegraph

    assert {"FileFacts", "facts_of"} <= set(codegraph.__all__)
    assert isinstance(codegraph.extract, types.ModuleType)  # the module, as codegraph_rag's records hash it
    files = {"pkg/__init__.py": "", "pkg/core.py": "class Engine:\n    def run(self): ...\n", "app.py": SOURCE}
    kept = {path: codegraph.facts_of(path, text, ast.parse(text)) for path, text in files.items()}
    assert all(isinstance(one, codegraph.FileFacts) for one in kept.values())
    assert codegraph.build(files, commit="c", extracted=kept).to_json() == build(files, commit="c").to_json()
    text = files["pkg/core.py"]
    assert extract("pkg/other.py", text) != kept["pkg/core.py"]
    assert [one.id for one in extract("pkg/other.py", text).symbols] == [
        "pkg/other.py::Engine",
        "pkg/other.py::Engine.run",
    ]


#: A Databricks notebook kept as a `.py` source file: its first line the mark, IPython's magics and shell commands as
#: lines of their own (at the margin, in a block, one continued with a backslash), a `# MAGIC` comment, and a `%` and a
#: `!=` that continue an expression, which Python parses.
NOTEBOOK = (
    "# Databricks notebook source\n"  # 1
    "%pip install requests \\\n"  # 2
    "    pandas\n"  # 3
    "\n"  # 4
    "# COMMAND ----------\n"  # 5
    "%run ./other\n"  # 6
    "# MAGIC %md A cell of Markdown\n"  # 7
    "!ls -la\n"  # 8
    "import os\n"  # 9
    "LIMIT = 7\n"  # 10
    "\n"  # 11
    "def total(rows):\n"  # 12
    "    !echo counting\n"  # 13
    "    return (len(rows)\n"  # 14
    "        % LIMIT)\n"  # 15
    "\n"  # 16
    "\n"  # 17
    "class Report:\n"  # 18
    "    def run(self, rows):\n"  # 19
    "        %time total(rows)\n"  # 20
    "        return (total(rows)\n"  # 21
    "            != os.sep)\n"  # 22
)


def test_a_databricks_notebook_s_ipython_lines_are_set_aside_and_its_definitions_read_on_their_lines() -> None:
    """codegraph 0.5.0, adk-review's code map (amb #1214/#1215): a Databricks notebook's `%pip`, `%run` or `!ls` line,
    which IPython runs and Python refuses, left the whole file unparsed ("syntax error at line 2") and lost every
    definition. Each line the parser refuses that opens with `%` or `!` is set aside, as adk-review's `core/blast.py`
    `parse` sets it aside, every line keeping its number; a `%` or a `!=` that continues an expression parses, so it
    stays, and what it reads is read."""
    facts = extract("jobs/etl.py", NOTEBOOK)
    assert facts.file.parsed, facts.file.why
    lines = {one.qualname: (one.first, one.head, one.last) for one in facts.symbols}
    assert lines == {"LIMIT": (10, 10, 10), "total": (12, 12, 15), "Report": (18, 18, 22), "Report.run": (19, 19, 22)}
    g = build({"jobs/etl.py": NOTEBOOK}, commit="c")
    used = {(one.user, one.line, one.name) for one in g.uses}
    assert {("total", 15, "LIMIT"), ("Report.run", 21, "total"), ("Report.run", 22, "os.sep")} <= used
    assert not any(one.line in (2, 3, 6, 8, 13, 20) for one in g.uses), "a line set aside uses nothing"
    assert [(one.line, one.module) for one in g.imports] == [(9, "os")]


@pytest.mark.parametrize(
    ("text", "line"),
    [
        ("x = 1\n%pip install requests\n", 2),  # no mark at all
        ("import os\n# Databricks notebook source\n%pip install requests\n", 3),  # the mark below the first line
        ("# Databricks notebook source\n%pip install requests\ndef (:\n", 3),  # an error of Python's own after it
        ("# Databricks notebook source\ndef f():\n%sql select 1\n", 3),  # a block left with no statement
    ],
)
def test_a_file_that_is_no_notebook_or_whose_error_is_python_s_own_stays_unparsed(text: str, line: int) -> None:
    """Never guessed: a file is read as a notebook only by its first line, Databricks' mark (or a `# %%` cell, as
    adk-review reads one), and only a line the parser refuses that opens as IPython's is set aside; any other error
    leaves the file unparsed, at the line Python stops."""
    facts = extract("m.py", text)
    assert not facts.file.parsed
    assert facts.file.why.startswith(f"syntax error at line {line},")


def test_a_percent_format_notebook_s_ipython_lines_are_set_aside_as_adk_review_reads_them() -> None:
    """adk-review's notebook (`core/text.py`'s `notebook`) is a Databricks one or one with a `# %%` cell, Jupytext's
    and VS Code's percent format, whose cells IPython runs: read alike, so the two tools never differ on a file."""
    text = "# %%\nimport os\n!pip install requests\n\n\n# %%\ndef here():\n    return os.getcwd()\n"
    facts = extract("cells.py", text)
    assert facts.file.parsed and [(one.qualname, one.first) for one in facts.symbols] == [("here", 7)]


def test_a_notebook_s_facts_from_its_parse_are_extract_s() -> None:
    """`facts_of` takes the tree a caller parsed (codegraph_rag's records, adk-review's own parse), the notebook's text
    as given: the same facts as `extract`, whose parse sets the IPython lines aside."""
    tree = _parsed(NOTEBOOK)[0]
    assert tree is not None
    assert facts_of("jobs/etl.py", NOTEBOOK, tree) == extract("jobs/etl.py", NOTEBOOK)
