"""The graph kept under the project, `.codegraph/graph.json`, the place every tool looks (the owner's request, decided
with adk-review, amb #721-#725): the folder ignores itself, a write is whole or not at all, and a reader takes only a
file it can trust to be the library's own."""

from __future__ import annotations

import json
import os

import pytest
from conftest import graph

from codegraph import SCHEMA, Graph, store
from codegraph.store import StoreError, load, path_of, save

FILES = {"app/core.py": "class Engine:\n    pass\n", "app/cli.py": "from app.core import Engine\n"}


def test_a_saved_graph_is_loaded_back_whole(tmp_path) -> None:
    held = graph(FILES, commit="abc123+dirty")
    assert save(held, tmp_path) == path_of(tmp_path) == tmp_path / ".codegraph" / "graph.json"
    assert load(tmp_path) == held


def test_the_folder_ignores_itself_and_nothing_else_is_left_in_it(tmp_path) -> None:
    """Never committed, and no tool edits the project's own .gitignore, as uv's `.venv` does it."""
    save(graph(FILES), tmp_path)
    assert (tmp_path / ".codegraph" / ".gitignore").read_text(encoding="utf-8") == "*\n"
    assert sorted(one.name for one in (tmp_path / ".codegraph").iterdir()) == [".gitignore", "graph.json"]
    assert not (tmp_path / ".gitignore").exists()


def test_the_file_is_the_same_bytes_on_every_system(tmp_path) -> None:
    """UTF-8 with LF, as Windows would otherwise write CRLF in text mode: what one tool writes another reads alike."""
    held = graph({**FILES, "app/naïve.py": "x = 1\n"})
    save(held, tmp_path)
    raw = path_of(tmp_path).read_bytes()
    assert raw == (held.to_json() + "\n").encode("utf-8") and b"\r\n" not in raw


def test_no_graph_there_is_none_and_one_of_another_schema_is_refused(tmp_path) -> None:
    assert load(tmp_path) is None
    save(graph(FILES), tmp_path)
    text = path_of(tmp_path).read_text(encoding="utf-8").replace(f'"schema":{SCHEMA}', '"schema":999')
    path_of(tmp_path).write_text(text, encoding="utf-8")
    with pytest.raises(StoreError, match="schema"):
        load(tmp_path)


def test_a_file_past_the_cap_is_not_read(tmp_path) -> None:
    save(graph(FILES), tmp_path)
    with pytest.raises(StoreError, match="bytes"):
        load(tmp_path, max_bytes=10)


def test_a_busy_file_is_tried_again_and_a_write_that_fails_leaves_the_old_graph(tmp_path, monkeypatch) -> None:
    """On Windows another process, a virus scanner say, may hold the file: os.replace raises PermissionError."""
    old = graph(FILES, commit="old")
    save(old, tmp_path)
    tries = []
    real = os.replace

    def busy_twice(source, target):
        tries.append(source)
        if len(tries) <= 2:
            raise PermissionError("held by another process")
        real(source, target)

    monkeypatch.setattr(store.os, "replace", busy_twice)
    monkeypatch.setattr(store, "_PAUSE_S", 0.0)
    new = graph(FILES, commit="new")
    save(new, tmp_path)
    assert len(tries) == 3 and load(tmp_path) == new

    def always_busy(_source, _target):
        raise PermissionError("held by another process")

    monkeypatch.setattr(store.os, "replace", always_busy)
    with pytest.raises(StoreError, match="the graph there stands"):
        save(old, tmp_path)
    assert load(tmp_path) == new
    assert sorted(one.name for one in (tmp_path / ".codegraph").iterdir()) == [".gitignore", "graph.json"]


@pytest.mark.skipif(os.name == "nt", reason="a link needs a privilege on Windows that a test run does not hold")
def test_a_folder_or_file_that_is_a_link_is_never_written_or_read_through(tmp_path) -> None:
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    (project / ".codegraph").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(StoreError, match="link"):
        save(graph(FILES), project)
    with pytest.raises(StoreError, match="link"):
        load(project)
    assert list(elsewhere.iterdir()) == []


def test_json_reads_back_the_candidates_as_a_tuple() -> None:
    held = graph({"a/utils.py": "", "b/utils.py": "", "main.py": "import utils\n"})
    assert Graph.from_json(held.to_json()) == held
    assert json.loads(held.to_json())["schema"] == SCHEMA == 2
