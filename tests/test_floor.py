"""The files a graph could not read are listed with why, so that a query says "at least", never "none"."""

from __future__ import annotations

import ast
import subprocess
import sys
from collections.abc import Callable

import pytest
from conftest import graph

import codegraph.extract
from codegraph import Graph, build


def test_a_file_the_caller_withholds_is_listed_unread_and_its_importers_stand() -> None:
    """adk-spec (amb #755, #756): a file the reading will not give, a key's, was left out of the sources, so it read as
    no file at all and an import of it as outside the repository. Listed unread with the caller's words and never read,
    even where its text is passed too; one at a path git never lists is that, and no words give the library's own."""
    files = {"app/__init__.py": "", "app/main.py": "from app.keys import load\n", "app/keys.py": "SECRET = 'x'\n"}
    unread = {"app/keys.py": "holds a private key, which is never shown", "/abs/k.py": "", "app/blank.py": ""}
    g = build(files, commit="c", unread=unread)
    (held,) = [one for one in g.imports if one.path == "app/main.py"]
    assert (held.status, held.target) == ("local", "app/keys.py")
    assert g.importers("app/keys.py") == ("app/main.py",)
    assert {one.path: one.why for one in g.unparsed()} == {
        "/abs/k.py": "not a path git lists",
        "app/blank.py": "withheld by the caller",
        "app/keys.py": "holds a private key, which is never shown",
    }
    assert not [one for one in g.symbols if one.path == "app/keys.py"] and "SECRET" not in g.to_json()
    assert Graph.from_json(g.to_json()) == g


def test_why_a_file_is_withheld_is_a_string() -> None:
    """The code review of 0.2.5: any other value was written into the graph as it was, which then read back as no
    graph of this library."""
    with pytest.raises(TypeError, match="string"):
        build({"a.py": "import keys\n"}, commit="c", unread={"keys.py": 5})  # pyrefly: ignore


def test_a_graph_s_commit_is_a_string() -> None:
    """The audit of 0.2.11: `build(..., commit=123)` wrote a graph that `from_json` refuses, its commit no string."""
    with pytest.raises(TypeError, match="string"):
        build({"a.py": "x = 1\n"}, commit=123)  # pyrefly: ignore


def test_a_caller_s_test_rule_is_read_as_true_or_false() -> None:
    """The review of 0.2.11-0.2.12: a rule answering `None` for no test wrote `"test": null`, a graph `from_json`
    refuses."""
    g = build({"a.py": "x = 1\n", "tests/t.py": "y = 1\n"}, commit="c", tests=lambda _path: None)  # pyrefly: ignore
    assert [one.test for one in g.files] == [False, False]
    assert Graph.from_json(g.to_json()) == g


def _why(g, path: str) -> str:
    (file,) = [file for file in g.files if file.path == path]
    assert not file.parsed
    return file.why


def test_a_file_of_another_language_is_listed_unparsed() -> None:
    g = graph({"web/app.ts": "import x from './y'\n", "a.py": "x = 1\n"})
    assert _why(g, "web/app.ts") == "not Python"
    assert [file.path for file in g.unparsed()] == ["web/app.ts"]


#: What a file that does not parse may be, said with its line: the Python running codegraph reads it (the audit of
#: 0.4.0: a file in Python 3.15's syntax said only "syntax error at line 1").
NEWER = f", or syntax newer than Python {sys.version_info.major}.{sys.version_info.minor}"


def test_a_syntax_error_is_listed_with_its_line() -> None:
    assert _why(graph({"bad.py": "def f(:\n"}), "bad.py") == f"syntax error at line 1{NEWER}"


@pytest.mark.parametrize(
    "text",
    [
        "import os\nlazy import json\n",  # PEP 810, Python 3.15
        "import os\nflat = [*part for part in parts]\n",  # PEP 798, Python 3.15
    ],
)
def test_a_file_in_newer_syntax_is_said_to_be_so_perhaps_in_the_library_s_own_words(text: str) -> None:
    assert _why(graph({"new.py": text}), "new.py") == f"syntax error at line 2{NEWER}"


def test_an_expression_too_deep_for_the_parser_is_listed_not_raised() -> None:
    """Checked on Python 3.14.10: a 200,000-term expression raises RecursionError from ast.parse."""
    deep = "x = " + "+".join(["1"] * 200_000) + "\n"
    assert _why(graph({"deep.py": deep}), "deep.py") == "too deeply nested to parse"


def _failing(real: Callable[[ast.Module], object], error: type[BaseException]) -> Callable[[ast.Module], object]:
    """`real`, raising `error` for a module that defines `deep`, as a reading past the stack or the memory would."""

    def read(tree: ast.Module) -> object:
        if any(isinstance(one, ast.FunctionDef) and one.name == "deep" for one in tree.body):
            raise error
        return real(tree)

    return read


@pytest.mark.parametrize(("reading", "error"), [("walk", RecursionError), ("pytest_facts", MemoryError)])
def test_a_file_too_deep_to_read_after_its_parse_is_listed_unparsed_and_the_rest_stands(
    monkeypatch: pytest.MonkeyPatch, reading: str, error: type[BaseException]
) -> None:
    """The read-only audit of 2026-12-23: a RecursionError in the uses' walk (a chain of `replace` calls read by
    recursion) went out of `extract`, and `build` lost the whole graph. A reading of a parsed file past the stack or
    the memory, the uses' or the fixtures', lists that file unparsed, in the library's own words, as a parse past them
    does; every other file's facts stand, and an import of it still reaches it."""
    monkeypatch.setattr(codegraph.extract, reading, _failing(getattr(codegraph.extract, reading), error))
    files = {
        "deep.py": "def deep():\n    pass\ndef test_deep():\n    deep()\n",
        "test_a.py": "from deep import deep\ndef test_a():\n    deep()\n",
    }
    g = graph(files)
    assert _why(g, "deep.py") == "too deeply nested to read"
    assert not [one for one in g.symbols if one.path == "deep.py"]
    assert g.importers("deep.py", tests=True) == ("test_a.py",)
    assert [(one.user, one.name) for one in g.uses if one.path == "test_a.py" and one.kind == "call"] == [
        ("test_a", "deep")
    ]


def test_a_byte_order_mark_is_read_as_python_reads_it() -> None:
    """Found by the code review of v1: a file saved with a BOM, as Windows editors save it, was listed unparsed."""
    assert graph({"bom.py": "\ufeffimport os\n"}).files[0].parsed


def test_why_a_file_did_not_parse_holds_none_of_its_text() -> None:
    """The parser's message may quote a character of the file; the graph holds no source text."""
    assert _why(graph({"q.py": "x = \u201ca\u201d\n"}), "q.py") == f"syntax error at line 1{NEWER}"


def test_a_file_holding_a_nul_character_is_said_to_hold_one_and_no_line_is_made_up() -> None:
    """The read-only audit of 2026-12-23, P2: CPython refuses a NUL anywhere in a source as a syntax error that names
    no line, and the why read "syntax error at line None". The library's own words say what it holds, and no line."""
    assert _why(graph({"nul.py": "x = 1\n\0\n"}), "nul.py") == "not parsed: the text holds a NUL character"


def test_a_warning_the_parser_gives_is_silenced() -> None:
    """An invalid escape gives SyntaxWarning; the test run raises every warning as an error."""
    g = graph({"esc.py": 'PATTERN = "\\d+"\n'})
    assert g.files[0].parsed


def test_a_warning_the_parser_gives_is_silenced_where_warnings_are_kept_per_context() -> None:
    """Under `-X context_aware_warnings`, a free-threaded 3.14's default, a caller's `catch_warnings` keeps its own
    filters (the code review of v0.2: a file with an invalid escape was listed unparsed there)."""
    code = r"""
import warnings
from codegraph import build
build({"first.py": ""}, commit="c")
with warnings.catch_warnings():
    warnings.simplefilter("error")
    print(build({"m.py": 'x = "\\d"\n'}, commit="c").files[0].parsed)
"""
    run = [sys.executable, "-X", "context_aware_warnings=1", "-c", code]
    assert subprocess.run(run, capture_output=True, text=True, check=True).stdout.strip() == "True"


#: A string annotation whose text holds an invalid escape, `'\d'`, of which a parse of it warns; the file's own string
#: holds `\\d`, so the caller's parse of the file warns of nothing.
ESCAPED_ANNOTATION = "class A:\n    pass\nx: \"A if '\\\\d' else A\" = 1\n"


@pytest.mark.parametrize("flags", [[], ["-W", "error"]], ids=["warnings shown", "warnings raised"])
def test_a_string_annotation_in_a_tree_the_caller_parsed_is_parsed_with_its_warnings_silenced(flags: list[str]) -> None:
    """The read-only audit of 2026-12-23, P2: `facts_of` on a tree the caller parsed itself, as adk-review calls it
    before codegraph parses anything, parsed a string annotation with no filter put first: the parser's SyntaxWarning
    reached stderr, and where warnings are errors the annotation's use, which `extract` keeps, was lost. Each run is a
    fresh process, its filters Python's own."""
    code = """
import ast, sys
from codegraph import facts_of
text = sys.stdin.read()
print([(one.user, one.name, one.kind) for one in facts_of("m.py", text, ast.parse(text)).uses])
"""
    run = [sys.executable, *flags, "-c", code]
    done = subprocess.run(run, input=ESCAPED_ANNOTATION, capture_output=True, text=True, check=True)
    assert (done.stdout.strip(), done.stderr) == ("[('x', 'A', 'annotation')]", "")
