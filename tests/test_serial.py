"""The graph as JSON: deterministic, versioned, read back whole."""

from __future__ import annotations

import pytest
from conftest import graph

from codegraph import SCHEMA, Graph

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
