"""The graph kept under a project, where every tool looks for it: `<root>/.codegraph/graph.json`.

The owner asked for one place, so that each tool uses the same generated graph; adk-review and adk-spec agreed how
(amb #721-#725). This module is the library's only I/O: `build` reads nothing. The folder ignores itself, so the graph
is never committed and no tool edits the project's own `.gitignore`. It is a cache: a reader that cannot use it, for
any reason `StoreError` gives, builds the graph again."""

from __future__ import annotations

import codecs
import json
import os
import stat
import time
from contextlib import suppress
from pathlib import Path
from typing import BinaryIO

from .model import Graph

GRAPH_DIR = ".codegraph"
GRAPH_FILE = "graph.json"
#: What a reader reads at most: measured, 8,585 files' graph is 70 MB.
LOAD_MAX_BYTES = 256_000_000
#: How often, and how long apart, a write tries again where Windows says another process holds the file: a reader
#: holds it only while it reads its bytes, as `load` parses after closing it.
_TRIES = 5
_PAUSE_S = 0.05
#: Creates the file or fails, never following a link to a file it would create (both reviews of v0.2); binary on
#: Windows, where an fd is text and would write CRLF.
_NEW = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
#: How a file that is there is opened, to be read or filled: never through a link, which a file swapped for one after
#: the check would be, and never waiting, which opening a named pipe put in its place does until its other end opens
#: (the audit of v0.2.5: `load` hung there for good); binary on Windows. POSIX's alone, the first two; Windows refuses
#: a link by `_refuse_link` and has no such pipe.
_THERE = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
#: How an empty `.gitignore` is opened to be filled.
_FILL = os.O_WRONLY | _THERE
#: What the folder's own `.gitignore` says: everything in it.
_ALL = b"*\n"
#: How the graph is opened to be read.
_READ = os.O_RDONLY | _THERE
#: How a graph `to_json` wrote opens, its keys sorted: the commit first. Read from the first bytes alone, another
#: commit costs 0.1 ms, not the 1.45 s of a 70 MB graph read whole (measured).
_OPENING = b'{"commit":'
_FIRST_BYTES = 4096


class StoreError(Exception):
    """Why a graph could not be written or read: the message says what, and what stands."""


def path_of(root: str | os.PathLike[str]) -> Path:
    """Where the graph of the project at `root` is kept: a folder named as `open` takes it, a string too (the audit of
    0.4.0: `save`, `load` and `path_of` given a string raised TypeError)."""
    return Path(root) / GRAPH_DIR / GRAPH_FILE


def save(graph: Graph, root: str | os.PathLike[str]) -> Path:
    """`graph` written under the project at `root`, whole or not at all: a temporary file in the same folder, then put
    in the graph's place, so a reader never sees half of one. The same bytes on every system, UTF-8 with LF. It is
    not flushed to the disk first: a power cut may leave the file short, which a reader refuses and builds again
    (adk-review's view: a cache is not worth the cost). `StoreError` where it could not be written; the graph there
    before stands then."""
    target = _target(root)
    try:
        # A lone surrogate, as a path or a label decoded with `surrogateescape` holds, is no UTF-8: refused before
        # anything is made (the Graphify audit: UnicodeEncodeError escaped the StoreError promised); a NUL in the
        # folder's path is ValueError too (the read-only audit of 2026-12-23, P2). The closing LF written apart, never
        # added to the text or to the bytes, either of which would be a second copy (the same audit measured the
        # standard library's graph at 626 MB as text where one character past the Basic Multilingual Plane makes it
        # four bytes a character; review round 1 of 0.5.5: added to the bytes, an ASCII graph's peak stood).
        _write(target, graph.to_json().encode("utf-8"), b"\n")
    except (OSError, ValueError) as exc:  # OSError also where Windows says another process holds it past every try
        raise StoreError(f"{target} could not be written ({exc}); the graph there stands") from exc
    return target


def load(root: str | os.PathLike[str], *, commit: str | None = None, max_bytes: int = LOAD_MAX_BYTES) -> Graph | None:
    """The graph kept under the project at `root`, or None where there is none, or, given `commit`, where it was built
    from another: the label compared whole, so a graph of unsaved work (`abc123+dirty`) never stands for `abc123`
    (adk-review's conditions, amb #731). `StoreError` where the folder or the file is a link, the file is past
    `max_bytes`, cannot be read, or is no graph this version of the library wrote."""
    return _load_at(_target(root), commit, max_bytes)


def _write(target: Path, data: bytes, end: bytes = b"") -> None:
    """`data`, then `end`, put at `target`, whole or not at all, in a folder that ignores itself; codegraph_rag's caches
    are kept by it too (one set of rules for both packages, the review of 0.3.0). `end` is written apart, so that no
    copy of `data` is made to add it (`save`'s closing LF)."""
    import tempfile  # a writer's alone: 6 ms of every caller's import otherwise (measured)

    target.parent.mkdir(exist_ok=True)
    _ignored(target.parent)
    with tempfile.NamedTemporaryFile(dir=target.parent, prefix=f".{target.stem}.", delete_on_close=False) as out:
        out.write(data)
        out.write(end)
        out.close()
        _replaced(out.name, target)


def _load_at(target: Path, commit: str | None, max_bytes: int) -> Graph | None:
    """The graph at `target`, as `load` reads it."""
    data = _read(target, commit, max_bytes)
    if data is None:
        return None
    try:
        graph = Graph.from_json(data.decode("utf-8"))
    except (ValueError, RecursionError, MemoryError) as exc:  # nested too deep, or too big, for the JSON parser
        raise StoreError(f"{target} does not read as a graph of this library ({exc}): build it again") from exc
    return None if commit is not None and graph.commit != commit else graph


def _read(target: Path, commit: str | None, max_bytes: int) -> bytes | None:
    """The file's bytes; None where there is none, or, given `commit`, where its first bytes name another (0.1 ms,
    not the 1.45 s of a 70 MB graph read whole, measured)."""
    try:
        with _opened(target, max_bytes) as held:
            if commit is not None and _said(held.read(_FIRST_BYTES)) not in (None, commit):
                return None
            held.seek(0)
            data = held.read(max_bytes + 1)  # one open: the file a size check saw is the one read
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:  # ValueError: a NUL in the folder's path (the read-only audit of 2026-12-23)
        raise StoreError(f"{target} could not be read ({exc})") from exc
    if len(data) > max_bytes:
        raise StoreError(f"{target} holds more than the {max_bytes:,} bytes a reader takes")
    return data


def _opened(target: Path, max_bytes: int) -> BinaryIO:
    """The graph's file, opened to be read, where it is a regular file of no more than `max_bytes`: a pipe or a device
    would never end, or give no size to check against the cap."""
    handle = os.open(target, _READ)
    try:
        held = os.fstat(handle)
        if not stat.S_ISREG(held.st_mode):
            raise StoreError(f"{target} is no regular file; remove it, and a graph is built again")
        if held.st_size > max_bytes:
            raise StoreError(f"{target} holds more than the {max_bytes:,} bytes a reader takes")
        return os.fdopen(handle, "rb")
    except BaseException:
        os.close(handle)
        raise


def _said(first: bytes) -> str | None:
    """The commit a graph's first bytes name, where they are exactly `{"commit":` and one JSON string, then a comma;
    otherwise None, and the file is read whole. Only a string is parsed, never a nest of lists deep enough to raise
    RecursionError; the bytes are UTF-8 but for a character the 4 KB cut, which is held back (the code review)."""
    if not first.startswith(_OPENING + b'"'):
        return None
    try:
        text = codecs.getincrementaldecoder("utf-8")().decode(first)
        said, end = json.JSONDecoder().raw_decode(text, len(_OPENING))
    except ValueError:  # a byte no UTF-8 holds, or an unfinished string: read whole, and refused there if broken
        return None
    return said if isinstance(said, str) and text[end : end + 1] == "," else None


def _target(root: str | os.PathLike[str]) -> Path:
    target = path_of(root)
    _refuse_link(target.parent)
    _refuse_link(target)
    return target


def _refuse_link(path: Path) -> None:
    """A link or a junction is never written or read through: it could lead out of the project."""
    if path.is_symlink() or path.is_junction():
        raise StoreError(f"{path} is a link, which could lead out of the project; replace it with a real one")


def _ignored(folder: Path) -> None:
    """The folder's own `.gitignore`, `*`, made where there is none (filled where a save left it empty): a plain file,
    `-rw-r--r--` under the usual umask, never one to run (adk-spec, amb #823: `os.open`'s default mode, 0o777, made it
    `-rwxr-xr-x`)."""
    ignore = folder / ".gitignore"
    _refuse_link(ignore)
    try:
        handle = os.open(ignore, _NEW, 0o644)
    except FileExistsError:
        _repaired(ignore)
        return
    with os.fdopen(handle, "wb") as out:
        out.write(_ALL)


def _repaired(ignore: Path) -> None:
    """A `.gitignore` 0.2.10 to 0.2.12 made executable, made plain again: its execute bits cleared, the rest kept
    (the code review of 0.2.11-0.2.12: one made before stayed `-rwxr-xr-x`); and an empty one filled, as a first save
    stopped between making it and writing it (a full disk, a power cut) left it so for good, and `git status` showed
    the graph (an outside audit of 0.3.2): an empty one is taken as one a save left, and a project that wants the
    graph kept writes anything in it, a comment will do. Only a regular file, after `_refuse_link`, opened with no
    link followed; each repair is tried alone (review round 1 of 0.3.3: a chmod a mount refuses skipped the fill), and
    one that fails leaves it, as the graph is what a save is for."""
    try:
        held = ignore.lstat()
    except OSError:
        return
    if not stat.S_ISREG(held.st_mode):
        return
    with suppress(OSError):
        if held.st_mode & 0o111:
            os.chmod(ignore, stat.S_IMODE(held.st_mode) & ~0o111)
    with suppress(OSError):
        if held.st_size == 0:
            with os.fdopen(os.open(ignore, _FILL), "wb") as out:
                # Asked again of the file opened: text written since the size was read was written over (review
                # round 1 of 0.3.3)
                if stat.S_ISREG((opened := os.fstat(out.fileno())).st_mode) and opened.st_size == 0:
                    out.write(_ALL)


def _replaced(temporary: str, target: Path) -> None:
    """The temporary file put in the target's place, tried again a moment later where Windows says another process,
    a virus scanner say, holds the target."""
    for attempt in range(_TRIES):
        try:
            os.replace(temporary, target)
            return
        except PermissionError:
            if attempt == _TRIES - 1:
                raise
            time.sleep(_PAUSE_S * 2**attempt)
