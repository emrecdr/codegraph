"""The workspace's caches, under `<workspace>/.codegraph/rag/`: each repository's graph and words, keyed by the
commit label it was read at, and the links between them, keyed by every repository's. Written whole or not at all, by
codegraph's own store rules (a temporary file, then put in place, tried again where Windows says another process holds
the file; never through a link; a folder that ignores itself), so the two packages keep one set of them. A cache is a
cache: one that cannot be read or written is built again, never trusted half (the owner's choice of 2026-12-08:
JSON caches loaded in memory; measured, 16 repositories and 57,158 definitions answer a first query in 1.15 s)."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from codegraph import VERSION, Graph
from codegraph.store import GRAPH_DIR, LOAD_MAX_BYTES, StoreError, _ignored, _opened, _refuse_link, _replaced

#: Below the workspace's `.codegraph/`, beside a graph `codegraph.store` may keep there.
FOLDER = "rag"


def folder_of(workspace: Path) -> Path:
    return workspace / GRAPH_DIR / FOLDER


def load_graph(workspace: Path, repo: str, commit: str) -> Graph | None:
    """The repository's graph read at `commit`, or None."""
    text = _read(folder_of(workspace) / f"{repo}.graph.json")
    if text is None:
        return None
    try:
        graph = Graph.from_json(text)
    except ValueError, RecursionError, MemoryError:
        return None
    return graph if graph.commit == commit else None


def save_graph(workspace: Path, repo: str, graph: Graph) -> None:
    _write(workspace, f"{repo}.graph.json", graph.to_json())


def load(workspace: Path, name: str, key: object) -> dict[str, Any] | None:
    """A cached record written with `key` (and this version of the library), or None."""
    text = _read(folder_of(workspace) / name)
    if text is None:
        return None
    try:
        held = json.loads(text)
    except ValueError, RecursionError:
        return None
    fits = isinstance(held, dict) and held.get("version") == VERSION and held.get("key") == key
    return held.get("value") if fits and isinstance(held.get("value"), dict) else None


def save(workspace: Path, name: str, key: object, value: dict[str, Any]) -> None:
    _write(workspace, name, json.dumps({"key": key, "value": value, "version": VERSION}, sort_keys=True))


def _read(path: Path) -> str | None:
    try:
        _refuse_link(path.parent)
        _refuse_link(path)
        with _opened(path, LOAD_MAX_BYTES) as held:
            return held.read(LOAD_MAX_BYTES + 1).decode("utf-8")
    except OSError, StoreError, UnicodeDecodeError:
        return None


def _write(workspace: Path, name: str, text: str) -> None:
    top = workspace / GRAPH_DIR
    try:
        for folder in (top, top / FOLDER):
            _refuse_link(folder)
            folder.mkdir(exist_ok=True)
        _ignored(top)
        target = top / FOLDER / name
        _refuse_link(target)
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=f".{name}.", delete_on_close=False) as out:
            out.write(text.encode("utf-8"))
            out.close()
            _replaced(out.name, target)
    except OSError, StoreError, UnicodeError:
        return  # unwritten: the next run builds it again
