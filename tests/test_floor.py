"""The files a graph could not read are listed with why, so that a query says "at least", never "none"."""

from __future__ import annotations

import subprocess
import sys

from conftest import graph


def _why(g, path: str) -> str:
    (file,) = [file for file in g.files if file.path == path]
    assert not file.parsed
    return file.why


def test_a_file_of_another_language_is_listed_unparsed() -> None:
    g = graph({"web/app.ts": "import x from './y'\n", "a.py": "x = 1\n"})
    assert _why(g, "web/app.ts") == "not Python"
    assert [file.path for file in g.unparsed()] == ["web/app.ts"]


def test_a_syntax_error_is_listed_with_its_line() -> None:
    assert _why(graph({"bad.py": "def f(:\n"}), "bad.py") == "syntax error at line 1"


def test_an_expression_too_deep_for_the_parser_is_listed_not_raised() -> None:
    """Checked on Python 3.14.10: a 200,000-term expression raises RecursionError from ast.parse."""
    deep = "x = " + "+".join(["1"] * 200_000) + "\n"
    assert _why(graph({"deep.py": deep}), "deep.py") == "too deeply nested to parse"


def test_a_byte_order_mark_is_read_as_python_reads_it() -> None:
    """Found by the code review of v1: a file saved with a BOM, as Windows editors save it, was listed unparsed."""
    assert graph({"bom.py": "\ufeffimport os\n"}).files[0].parsed


def test_why_a_file_did_not_parse_holds_none_of_its_text() -> None:
    """The parser's message may quote a character of the file; the graph holds no source text."""
    assert _why(graph({"q.py": "x = \u201ca\u201d\n"}), "q.py") == "syntax error at line 1"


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
