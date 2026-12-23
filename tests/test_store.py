"""The graph kept under the project, `.codegraph/graph.json`, the place every tool looks (the owner's request, decided
with adk-review, amb #721-#725): the folder ignores itself, a write is whole or not at all, and a reader takes only a
file it can trust to be this library's own."""

from __future__ import annotations

import json
import os
import sys
import threading
import tracemalloc

import pytest
from conftest import graph

from codegraph import Graph
from codegraph.store import StoreError, load, path_of, save

FILES = {"app/core.py": "class Engine:\n    pass\n", "app/cli.py": "from app.core import Engine\n"}
KEPT = [".gitignore", "graph.json"]


def _kept(root) -> list[str]:
    return sorted(one.name for one in (root / ".codegraph").iterdir())


def test_a_saved_graph_is_loaded_back_whole(tmp_path) -> None:
    held = graph(FILES, commit="abc123+dirty")
    assert save(held, tmp_path) == path_of(tmp_path) == tmp_path / ".codegraph" / "graph.json"
    assert load(tmp_path) == held


def test_a_project_given_as_a_string_or_any_path_like_is_the_same_project(tmp_path) -> None:
    """The audit of 0.4.0: `save`, `load` and `path_of` given a string raised TypeError."""

    class Folder:
        def __fspath__(self) -> str:
            return str(tmp_path)

    held = graph(FILES, commit="abc123")
    assert save(held, str(tmp_path)) == path_of(str(tmp_path)) == path_of(Folder()) == path_of(tmp_path)
    assert load(str(tmp_path)) == load(Folder(), commit="abc123") == held


def test_the_folder_ignores_itself_and_nothing_else_is_left_in_it(tmp_path) -> None:
    """Never committed, and no tool edits the project's own .gitignore, as uv's `.venv` does it."""
    save(graph(FILES), tmp_path)
    assert (tmp_path / ".codegraph" / ".gitignore").read_bytes() == b"*\n"
    assert _kept(tmp_path) == KEPT
    assert not (tmp_path / ".gitignore").exists()


@pytest.mark.skipif(os.name == "nt", reason="a file's mode bits are POSIX's")
def test_the_folder_s_gitignore_is_a_plain_file_no_one_runs(tmp_path) -> None:
    """adk-spec (amb #823): made with `os.open`'s default mode, 0o777 less the umask, it was `-rwxr-xr-x`."""
    umask = os.umask(0o022)
    try:
        save(graph(FILES), tmp_path)
    finally:
        os.umask(umask)
    assert (tmp_path / ".codegraph" / ".gitignore").stat().st_mode & 0o777 == 0o644


@pytest.mark.skipif(os.name == "nt", reason="a file's mode bits are POSIX's")
def test_a_gitignore_an_earlier_version_made_executable_is_made_plain(tmp_path) -> None:
    """The code review of 0.2.11-0.2.12: one 0.2.10 to 0.2.12 made `-rwxr-xr-x` stayed so, as one that exists is never
    written again; its execute bits are cleared, its text kept."""
    (tmp_path / ".codegraph").mkdir()
    ignore = tmp_path / ".codegraph" / ".gitignore"
    ignore.write_bytes(b"*\n")
    ignore.chmod(0o755)
    save(graph(FILES), tmp_path)
    assert (ignore.stat().st_mode & 0o777, ignore.read_bytes()) == (0o644, b"*\n")


def test_an_empty_gitignore_a_save_left_is_filled(tmp_path) -> None:
    """An outside audit of 0.3.2: a first save stopped between making `.gitignore` and writing it (a full disk, a power
    cut) left it empty, and every later save kept it, as one that exists is never written again; `git status` then
    showed the graph. An empty file is filled; one holding anything is the project's, and kept."""
    (tmp_path / ".codegraph").mkdir()
    ignore = tmp_path / ".codegraph" / ".gitignore"
    ignore.write_bytes(b"")
    save(graph(FILES), tmp_path)
    assert ignore.read_bytes() == b"*\n"
    ignore.write_bytes(b"graph.json\n")
    save(graph(FILES), tmp_path)
    assert ignore.read_bytes() == b"graph.json\n"


@pytest.mark.skipif(os.name == "nt", reason="a file's mode bits are POSIX's")
def test_an_empty_gitignore_is_filled_though_its_mode_cannot_be_changed(tmp_path, monkeypatch) -> None:
    """Review round 1 of 0.3.3: the chmod and the fill shared one `try`, so a mount refusing chmod left it empty."""
    (tmp_path / ".codegraph").mkdir()
    ignore = tmp_path / ".codegraph" / ".gitignore"
    ignore.write_bytes(b"")
    ignore.chmod(0o755)

    def refused(*_args: object) -> None:
        raise PermissionError("chmod refused")

    monkeypatch.setattr(os, "chmod", refused)
    save(graph(FILES), tmp_path)
    assert ignore.read_bytes() == b"*\n"


def test_text_written_into_an_empty_gitignore_before_it_is_filled_is_kept(tmp_path, monkeypatch) -> None:
    """Review round 1 of 0.3.3: the fill was decided by the size read before the file was opened, and wrote over the
    start of what was written between."""
    (tmp_path / ".codegraph").mkdir()
    ignore = tmp_path / ".codegraph" / ".gitignore"
    ignore.write_bytes(b"")
    opened = os.open

    def written_first(path, flags, *args):
        if os.fspath(path) == os.fspath(ignore) and not flags & os.O_CREAT:  # the fill's open, not a save's
            ignore.write_bytes(b"# kept: graph.json\n")
        return opened(path, flags, *args)

    monkeypatch.setattr(os, "open", written_first)
    save(graph(FILES), tmp_path)
    assert ignore.read_bytes() == b"# kept: graph.json\n"


def test_the_file_is_the_same_bytes_on_every_system(tmp_path) -> None:
    """UTF-8 with LF, as Windows would otherwise write CRLF in text mode: what one tool writes another reads alike. A
    character past the Basic Multilingual Plane, four bytes a character in memory, written as the rest are."""
    held = graph({**FILES, "app/naïve.py": "x = 1\n", "app/\U0001f600.py": "y = 2\n"})
    save(held, tmp_path)
    raw = path_of(tmp_path).read_bytes()
    assert raw == (held.to_json() + "\n").encode("utf-8") and b"\r\n" not in raw


@pytest.mark.parametrize("first", ["\U0001f600", "x"], ids=["past-the-plane", "ascii"])
def test_a_save_holds_no_second_copy_of_the_graph_s_text(tmp_path, monkeypatch, first) -> None:
    """The read-only audit of 2026-12-23, P2: `save` added the closing LF to the text before encoding it, a second
    copy of the whole text in memory (the audit measured the standard library's graph at 626 MB as text where one
    character past the Basic Multilingual Plane makes it four bytes a character). What `save` allocates past the text
    `to_json` gives is the encoder's own buffer, as large as the text, with no copy of the text or of the bytes beside
    it: twice the text before (measured with tracemalloc). Review round 1 of 0.5.5: the LF added to the bytes still
    made a copy of them, the same peak for an ASCII graph, whose bytes are as large as its text; the LF is written
    apart."""
    text = first + "x" * 2_000_000
    monkeypatch.setattr(Graph, "to_json", lambda _self: text)
    traced = tracemalloc.is_tracing()
    if not traced:
        tracemalloc.start()
    tracemalloc.reset_peak()
    try:
        save(graph(FILES), tmp_path)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        if not traced:
            tracemalloc.stop()
    assert path_of(tmp_path).read_bytes() == text.encode("utf-8") + b"\n"
    assert peak < 1.5 * sys.getsizeof(text)


def test_no_graph_there_is_none(tmp_path) -> None:
    assert load(tmp_path) is None


@pytest.mark.parametrize(
    "raw",
    [b"[]", b'"x"', b"{}", b"\xff", b"[" * 100_000 + b"]" * 100_000, b'{"schema":999}'],
    ids=["a list", "a string", "an empty object", "not UTF-8", "nested past the recursion limit", "another schema"],
)
def test_a_file_that_is_no_graph_of_this_library_is_a_store_error_never_another(tmp_path, raw) -> None:
    """A branch can force-add the file past its .gitignore (both reviews of v0.2): a reader says why, never crashes."""
    save(graph(FILES), tmp_path)
    path_of(tmp_path).write_bytes(raw)
    with pytest.raises(StoreError, match="does not read"):
        load(tmp_path)


def test_a_graph_no_utf8_can_hold_is_a_store_error_and_nothing_is_made(tmp_path) -> None:
    """The Graphify audit: a label or a path decoded with `surrogateescape` holds a lone surrogate, which no UTF-8
    holds, and UnicodeEncodeError escaped the StoreError promised."""
    with pytest.raises(StoreError, match="could not be written"):
        save(graph(FILES, commit="abc\udcff"), tmp_path)
    assert not (tmp_path / ".codegraph").exists()


def test_a_project_folder_holding_a_nul_is_a_store_error_for_a_writer_and_a_reader(tmp_path) -> None:
    """The read-only audit of 2026-12-23, P2: a NUL in the folder's path raised ValueError out of `save` and `load`,
    where every failure is a `StoreError`."""
    root = tmp_path / "a\0b"
    with pytest.raises(StoreError, match="could not be written"):
        save(graph(FILES), root)
    with pytest.raises(StoreError, match="could not be read"):
        load(root)


def test_a_file_past_the_cap_is_not_read(tmp_path) -> None:
    save(graph(FILES), tmp_path)
    with pytest.raises(StoreError, match="bytes"):
        load(tmp_path, max_bytes=10)


def test_a_store_folder_that_is_a_file_is_a_store_error_and_left_alone(tmp_path) -> None:
    (tmp_path / ".codegraph").write_bytes(b"mine\n")
    with pytest.raises(StoreError, match="could not be written"):
        save(graph(FILES), tmp_path)
    assert (tmp_path / ".codegraph").read_bytes() == b"mine\n"


def test_a_busy_file_is_tried_again_and_a_write_that_fails_leaves_the_old_graph(tmp_path, monkeypatch) -> None:
    """On Windows another process, a virus scanner say, may hold the file: os.replace raises PermissionError."""
    save(graph(FILES, commit="old"), tmp_path)
    tries = []
    real = os.replace

    def busy_twice(source, target):
        tries.append(source)
        if len(tries) <= 2:
            raise PermissionError("held by another process")
        real(source, target)

    monkeypatch.setattr(os, "replace", busy_twice)
    monkeypatch.setattr("codegraph.store._PAUSE_S", 0.0)
    new = graph(FILES, commit="new")
    save(new, tmp_path)
    assert len(tries) == 3 and load(tmp_path) == new

    def always_busy(_source, _target):
        raise PermissionError("held by another process")

    monkeypatch.setattr(os, "replace", always_busy)
    with pytest.raises(StoreError, match="the graph there stands"):
        save(graph(FILES, commit="newer"), tmp_path)
    assert load(tmp_path) == new and _kept(tmp_path) == KEPT


@pytest.mark.skipif(os.name == "nt", reason="a link needs a privilege on Windows that a test run does not hold")
@pytest.mark.parametrize("linked", [".codegraph", ".codegraph/graph.json", ".codegraph/.gitignore"])
def test_a_link_in_the_store_is_never_written_or_read_through(tmp_path, linked) -> None:
    """A dangling link names the file a write would make, outside the project (both reviews of v0.2: `.gitignore`)."""
    outside, project = tmp_path / "outside", tmp_path / "project"
    (project / ".codegraph").mkdir(parents=True)
    if linked == ".codegraph":
        (project / ".codegraph").rmdir()
    (project / linked).symlink_to(outside)
    with pytest.raises(StoreError, match="link"):
        save(graph(FILES), project)
    if linked != ".codegraph/.gitignore":
        with pytest.raises(StoreError, match="link"):
            load(project)
    assert not outside.exists()


@pytest.mark.skipif(os.name != "nt", reason="a junction is Windows's, and needs no privilege there")
def test_a_junction_at_the_folder_is_never_written_or_read_through(tmp_path) -> None:
    import _winapi

    outside, project = tmp_path / "outside", tmp_path / "project"
    outside.mkdir()
    project.mkdir()
    _winapi.CreateJunction(str(outside), str(project / ".codegraph"))
    with pytest.raises(StoreError, match="link"):
        save(graph(FILES), project)
    with pytest.raises(StoreError, match="link"):
        load(project)
    assert list(outside.iterdir()) == []


def test_a_graph_of_another_commit_is_none_and_one_of_this_commit_is_itself(tmp_path) -> None:
    """adk-review's three conditions (amb #731): the label compared whole, so a graph of unsaved work never stands for
    the commit it started from; None for another commit; a StoreError still for a link, a cap, or a broken file."""
    held = graph(FILES, commit="abc123")
    save(held, tmp_path)
    assert load(tmp_path, commit="abc123") == held
    assert load(tmp_path, commit="def456") is None
    save(graph(FILES, commit="abc123+dirty"), tmp_path)
    assert load(tmp_path, commit="abc123") is None
    with pytest.raises(StoreError, match="bytes"):
        load(tmp_path, commit="def456", max_bytes=10)


def test_another_commit_is_told_by_the_first_bytes_alone(tmp_path) -> None:
    """The rest of the file is never read: here it is no JSON at all."""
    save(graph(FILES), tmp_path)
    path_of(tmp_path).write_bytes(b'{"commit":"other","covers":' + b"x" * 10_000)
    assert load(tmp_path, commit="abc123") is None
    with pytest.raises(StoreError, match="does not read"):
        load(tmp_path, commit="other")


@pytest.mark.parametrize(
    "written", [{"indent": 1, "sort_keys": True}, {"sort_keys": False}], ids=["spaced", "another key first"]
)
def test_first_bytes_of_another_shape_are_read_whole_before_the_commit_is_compared(tmp_path, written) -> None:
    held = graph(FILES, commit="abc123")
    save(held, tmp_path)
    data = json.loads(path_of(tmp_path).read_bytes())
    path_of(tmp_path).write_text(json.dumps({"schema": data.pop("schema"), **data}, **written), encoding="utf-8")
    assert load(tmp_path, commit="abc123") == held
    assert load(tmp_path, commit="def456") is None


def test_a_saved_graph_opens_with_its_commit(tmp_path) -> None:
    """What the fast path rests on: `commit` sorts first among `to_json`'s keys (the efficiency review of load)."""
    save(graph(FILES, commit="abc123"), tmp_path)
    assert path_of(tmp_path).read_bytes().startswith(b'{"commit":"abc123",')


def test_first_bytes_that_open_no_string_are_read_whole_and_refused(tmp_path, monkeypatch) -> None:
    """The code review of load: nested lists after `{"commit":` could raise RecursionError where the stack is small,
    as on Windows; only a string is read from the first bytes, and the full read says StoreError."""

    def deep(*_args, **_kwargs):
        raise RecursionError("maximum recursion depth exceeded")

    save(graph(FILES), tmp_path)
    path_of(tmp_path).write_bytes(b'{"commit":' + b"[" * 4_000)
    monkeypatch.setattr(json.JSONDecoder, "raw_decode", deep)
    with pytest.raises(StoreError, match="does not read"):
        load(tmp_path, commit="abc123")


def test_a_label_that_is_no_utf8_is_read_whole_and_refused_but_a_cut_character_is_not(tmp_path) -> None:
    save(graph(FILES), tmp_path)
    path_of(tmp_path).write_bytes(b'{"commit":"abc\xff","covers":[]}')
    with pytest.raises(StoreError, match="does not read"):
        load(tmp_path, commit="def456")
    opening = b'{"commit":"other","covers":"'
    path_of(tmp_path).write_bytes(opening + b"x" * (4095 - len(opening)) + "é".encode() + b'"}')
    assert load(tmp_path, commit="def456") is None


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="a named pipe is POSIX's")
def test_a_file_that_is_no_regular_one_is_a_store_error_never_waited_on(tmp_path) -> None:
    """The audit of v0.2.5: a named pipe at graph.json held `load` for good, waiting for a writer, before its size was
    checked."""
    save(graph(FILES), tmp_path)
    path_of(tmp_path).unlink()
    os.mkfifo(path_of(tmp_path))
    raised: list[StoreError] = []

    def read() -> None:
        try:
            load(tmp_path)
        except StoreError as exc:
            raised.append(exc)

    reader = threading.Thread(target=read, daemon=True)
    reader.start()
    reader.join(timeout=5)
    waited = reader.is_alive()
    if waited:  # a writer's open frees the reader
        os.close(os.open(path_of(tmp_path), os.O_WRONLY | os.O_NONBLOCK))
        reader.join(timeout=5)
    assert not waited and "no regular file" in str(raised[0])
