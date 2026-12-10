"""A workspace asked on several threads at once, as the MCP server asks it (each tool runs on a worker thread, and
Claude Code runs read-only tools in parallel): one open for the calls that come together, never an answer read before
the call came, and each lazy index made once (the audit of 0.4.0: six first calls at once took 16.2 s and 1.7 GB, each
opening the workspace and making its indexes, against 7.0 s and 0.83 GB one after another)."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from rag_helpers import editable

from codegraph_rag import Repo, Workspace, clones
from codegraph_rag import workspace as opening
from codegraph_rag.calls import UseIndex
from codegraph_rag.workspace import Opener

#: How long a fake open or index takes: long enough that every thread asks while the first is still at it.
SLOW = 0.2
#: How many threads ask at once: as many as the audit's burst of first calls.
THREADS = 6


class Read:
    """A workspace as a fake open reads it: the edit it saw."""

    def __init__(self, seen: int) -> None:
        self.seen = seen


def together[T](ask: Callable[[], T], times: int = THREADS) -> list[T]:
    """`ask`'s answers, asked on `times` threads that start at the same moment."""
    start = threading.Barrier(times)

    def one() -> T:
        start.wait(timeout=5)
        return ask()

    with ThreadPoolExecutor(times) as pool:
        return [one.result(timeout=30) for one in [pool.submit(one) for _ in range(times)]]


def counted(monkeypatch: pytest.MonkeyPatch, module: object, name: str) -> list[int]:
    """The class `module.name` made slow, each object it makes counted."""
    made: list[int] = []
    real = getattr(module, name)

    class Slow(real):
        def __init__(self, *args: object, **kwargs: object) -> None:
            made.append(threading.get_ident())
            time.sleep(SLOW)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(module, name, Slow)
    return made


def test_calls_that_come_together_share_one_open(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The first call opens; those that come while it opens wait, and share one more open after it, which reads with
    it as `previous` and so builds nothing where nothing changed."""
    opens: list[object] = []

    def open_(_root: Path, *, previous: Read | None = None) -> Read:
        opens.append(previous)
        time.sleep(SLOW)
        return previous if previous is not None else Read(0)

    monkeypatch.setattr(Workspace, "open", open_)
    found = together(Opener(tmp_path))
    assert opens.count(None) == 1  # built once
    assert all(one is found[0] for one in found)


def test_no_call_is_answered_by_an_open_that_started_before_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An answer is never older than the call: a call that comes, after an edit, while an open that read before the
    edit is under way waits for it and is answered by an open that starts after it came, never by that one."""
    edits = [0]
    read, release = threading.Event(), threading.Event()

    def open_(_root: Path, *, previous: Read | None = None) -> Read:
        seen = edits[0]
        if not read.is_set():
            read.set()
            release.wait(timeout=5)
        return previous if previous is not None and previous.seen == seen else Read(seen)

    monkeypatch.setattr(Workspace, "open", open_)
    opener = Opener(tmp_path)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(opener)
        assert read.wait(timeout=5)  # the first open has read the files
        edits[0] = 1  # then an edit, then a call
        second = pool.submit(opener)
        deadline = time.monotonic() + 5
        while opener._next is None and time.monotonic() < deadline:  # the second call waits for the first open
            time.sleep(0.01)
        release.set()
        assert (first.result(timeout=5).seen, second.result(timeout=5).seen) == (0, 1)
    assert opener().seen == 1  # the newest is kept


def test_an_open_that_fails_fails_each_call_it_answers_and_the_next_call_opens_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A manifest that does not parse is each waiting call's error (a tool error saying so), and never leaves the
    opener stuck: once it parses, the next call opens."""
    broken = [True]

    def open_(_root: Path, **_: object) -> Read:
        time.sleep(SLOW)
        if broken[0]:
            raise ValueError("codegraph-workspace.toml does not parse")
        return Read(0)

    monkeypatch.setattr(Workspace, "open", open_)
    opener = Opener(tmp_path)

    def asked() -> str:
        try:
            opener()
        except ValueError as exc:
            return str(exc)
        return "opened"

    assert together(asked) == ["codegraph-workspace.toml does not parse"] * THREADS
    broken[0] = False
    assert opener().seen == 0


def test_each_call_an_open_that_fails_answers_raises_an_error_of_its_own(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review round 3 of 0.4.1 (its probe's sixth finding): the calls that shared one open raised its one error object,
    each thread's frames piling into its one `__traceback__`. Each raises a copy now, of its type and message (the CLI
    and the MCP server tell a `ValueError` by its type), the open's own error as its `__cause__`."""

    def open_(_root: Path, **_: object) -> Read:
        time.sleep(SLOW)
        raise ValueError("codegraph-workspace.toml does not parse")

    monkeypatch.setattr(Workspace, "open", open_)
    opener = Opener(tmp_path)

    def asked() -> ValueError:
        try:
            opener()
        except ValueError as exc:
            return exc
        raise AssertionError("opened")

    errors = together(asked)
    assert len({id(one) for one in errors}) == THREADS
    assert {(type(one), str(one)) for one in errors} == {(ValueError, "codegraph-workspace.toml does not parse")}
    copies = [one for one in errors if one.__cause__ is not None]
    assert copies  # the calls that waited for one open together
    assert all(any(one.__cause__ is other for other in errors) for one in copies)


class UnmadeError(Exception):
    """An error its own arguments cannot make again: `copy.copy` calls it with its message alone."""

    def __init__(self, what: str, why: str) -> None:
        super().__init__(f"{what}: {why}")


def test_an_open_s_error_that_cannot_be_copied_is_raised_as_it_is() -> None:
    error = UnmadeError("codegraph-workspace.toml", "does not parse")
    with pytest.raises(UnmadeError) as raised:
        opening._Open(error=error).answer()
    assert raised.value is error


def test_an_opener_takes_a_folder_as_a_string(tmp_path: Path) -> None:
    assert Opener(str(editable(tmp_path)))().root == tmp_path.resolve()


@pytest.mark.parametrize(
    ("index", "module", "name"),
    [("calls", opening, "UseIndex"), ("clones", clones, "Clones")],
)
def test_a_lazy_index_asked_at_once_is_made_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, index: str, module: object, name: str
) -> None:
    """`cached_property` holds no lock since Python 3.12, so each thread that asked before the first was done made its
    own: the UseIndex was made four times over two bursts in the audit of 0.4.0."""
    workspace = Workspace.open(editable(tmp_path))
    made = counted(monkeypatch, module, name)
    found = together(lambda: getattr(workspace, index))
    assert len(made) == 1
    assert all(one is found[0] for one in found)


@pytest.mark.parametrize(("index", "read"), [("calls_of", "into"), ("by_name", "unresolved"), ("_below", "bases")])
def test_a_use_index_s_own_indexes_asked_at_once_are_each_made_once(tmp_path: Path, index: str, read: str) -> None:
    """`callees` reads `calls_of` and `by_name`, and an override `_below`, each made at the first question that asks:
    as `cached_property`s, each thread of a burst of first calls made its own (the simplify pass over 0.4.1). Each is
    counted by the read its making starts with, made slow."""
    uses = UseIndex(Workspace.open(editable(tmp_path)))
    made: list[int] = []

    def slowly() -> None:
        made.append(threading.get_ident())
        time.sleep(SLOW)

    class SlowDict(dict):
        def values(self):
            slowly()
            return super().values()

        def items(self):
            slowly()
            return super().items()

    class SlowList(list):
        def __iter__(self):
            slowly()
            return super().__iter__()

    held = getattr(uses, read)
    setattr(uses, read, SlowList(held) if isinstance(held, list) else SlowDict(held))
    found = together(lambda: getattr(uses, index))
    assert len(made) == 1
    assert all(one is found[0] for one in found)


def test_near_copies_asked_at_once_are_made_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The near pieces are the dearest index: 6.6 s and 155 MB for 25,500 definitions (clones.py)."""
    held = Workspace.open(editable(tmp_path)).clones
    made = counted(monkeypatch, clones, "Near")
    found = together(lambda: held.near)
    assert len(made) == 1
    assert all(one is found[0] for one in found)


def test_a_repository_s_history_asked_at_once_is_read_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    workspace = Workspace.open(editable(tmp_path))
    read: list[str] = []
    real = opening._history

    def slow(root: Path, repo: Repo, use_cache: bool) -> tuple[tuple[str, ...], ...]:
        read.append(repo.name)
        time.sleep(SLOW)
        return real(root, repo, use_cache)

    monkeypatch.setattr(opening, "_history", slow)
    found = together(lambda: workspace.history("shared"))
    assert read == ["shared"]
    assert all(one is found[0] for one in found)


def test_two_indexes_are_made_at_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A lock per index, never one per workspace: a question of copies does not wait for the use index (0.35 s on
    twelve repositories) to be made, nor one of calls for the fingerprints (seconds)."""
    workspace = Workspace.open(editable(tmp_path))
    other_made = threading.Event()
    waited: list[bool] = []
    real = opening.UseIndex

    class Waiting(real):
        def __init__(self, *args: object, **kwargs: object) -> None:
            waited.append(other_made.wait(timeout=5))
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(opening, "UseIndex", Waiting)
    with ThreadPoolExecutor(2) as pool:
        calls = pool.submit(lambda: workspace.calls)
        time.sleep(0.05)
        pool.submit(lambda: workspace.clones).result(timeout=5)
        other_made.set()
        calls.result(timeout=5)
    assert waited == [True]
