"""The graph kept under a project, where every tool looks for it: `<root>/.codegraph/graph.json`.

The owner asked for one place, so that each tool uses the same generated graph; adk-review and adk-spec agreed how
(amb #721-#725). This module is the library's only I/O: `build` stays pure. The folder ignores itself, so the graph
is never committed and no tool edits the project's own `.gitignore`; a write is whole or not at all; a reader takes
only a file of this schema, under its size cap, through no link. A graph's `commit` says what it was built from (a
commit, with a mark where the work was not committed): a reader uses it only for that commit, and only as leads it
confirms by its own reading, as adk-review does for a repository under review."""

from __future__ import annotations

import contextlib
import os
import tempfile
import time
from pathlib import Path

from .model import Graph

GRAPH_DIR = ".codegraph"
GRAPH_FILE = "graph.json"
#: What a reader reads at most: measured, 8,585 files' graph is 68 MB.
LOAD_MAX_BYTES = 256_000_000
#: How often, and how long apart, a write tries again where Windows says another process holds the file a moment.
_TRIES = 5
_PAUSE_S = 0.05


class StoreError(Exception):
    """Why a graph could not be written or read: the message says what, and what stands."""


def path_of(root: Path) -> Path:
    """Where the graph of the project at `root` is kept."""
    return root / GRAPH_DIR / GRAPH_FILE


def save(graph: Graph, root: Path) -> Path:
    """`graph` written under the project at `root`, whole or not at all: a temporary file in the same folder, then put
    in the graph's place. The same bytes on every system, UTF-8 with LF. `StoreError` where the folder or the file is
    a link, or the file could not be replaced; the graph there before stands then."""
    folder = _folder(root)
    folder.mkdir(exist_ok=True)
    ignore = folder / ".gitignore"
    if not ignore.is_file():
        ignore.write_bytes(b"*\n")
    target = folder / GRAPH_FILE
    _refuse_link(target)
    handle, temporary = tempfile.mkstemp(dir=folder, prefix=".graph.", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write((graph.to_json() + "\n").encode("utf-8"))
        _replaced(temporary, target)
    finally:
        with contextlib.suppress(OSError):
            os.remove(temporary)
    return target


def load(root: Path, *, max_bytes: int = LOAD_MAX_BYTES) -> Graph | None:
    """The graph kept under the project at `root`, or None where there is none. `StoreError` where the folder or the
    file is a link, the file is past `max_bytes`, does not read, or holds another schema."""
    target = _folder(root) / GRAPH_FILE
    _refuse_link(target)
    if not target.is_file():
        return None
    if (size := target.stat().st_size) > max_bytes:
        raise StoreError(f"{target} holds {size:,} bytes, past the {max_bytes:,} a reader takes")
    try:
        return Graph.from_json(target.read_bytes().decode("utf-8"))
    except (ValueError, KeyError, TypeError) as exc:  # another schema, or not a graph this library wrote
        raise StoreError(f"{target} does not read as a graph of this library: {exc}") from exc


def _folder(root: Path) -> Path:
    folder = root / GRAPH_DIR
    _refuse_link(folder)
    return folder


def _refuse_link(path: Path) -> None:
    """A link or a junction is never written or read through: it could lead out of the project."""
    if path.is_symlink() or path.is_junction():
        raise StoreError(f"{path} is a link, which could lead out of the project; replace it with a real one")


def _replaced(temporary: str, target: Path) -> None:
    """The temporary file put in the target's place, tried again a moment later where Windows says another process,
    a virus scanner say, holds the target."""
    for attempt in range(_TRIES):
        try:
            os.replace(temporary, target)
        except PermissionError:
            if attempt == _TRIES - 1:
                break
            time.sleep(_PAUSE_S * 2**attempt)
        else:
            return
    raise StoreError(f"{target} could not be replaced: another process holds it, and the graph there stands")
