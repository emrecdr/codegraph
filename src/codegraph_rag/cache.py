"""The workspace's caches, beside a graph `codegraph.store` may keep there, in `<workspace>/.codegraph/`: each
repository's graph and words, keyed by the commit label it was read at; each consumer's links, keyed by the labels
of the consumer and of every repository it depends on; and each repository's history, keyed by HEAD's commit. Read
and written by `codegraph.store`'s own steps (whole or not at all, never through a link, a folder that ignores itself,
a graph of another commit refused from its first bytes), so the two packages keep one set of rules. A cache is a
cache: one that cannot be read or written is built again (the owner's choice of 2026-12-08: JSON caches loaded in
memory)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from codegraph import VERSION, Graph
from codegraph.store import GRAPH_DIR, LOAD_MAX_BYTES, StoreError, _load_at, _read, _refuse_link, _write

#: Every cache file's name starts so, beside `graph.json`.
PREFIX = "rag."


def folder_of(workspace: Path) -> Path:
    return workspace / GRAPH_DIR


def load_graph(workspace: Path, repo: str, commit: str) -> Graph | None:
    """The repository's graph read at `commit`, or None."""
    try:
        return _load_at(_target(workspace, f"{repo}.graph.json"), commit, LOAD_MAX_BYTES)
    except StoreError:
        return None


def save_graph(workspace: Path, repo: str, graph: Graph) -> None:
    _saved(workspace, f"{repo}.graph.json", graph.to_json())


def load(workspace: Path, name: str, key: object) -> dict[str, Any] | None:
    """A cached record written with `key` (and this version of the library), or None."""
    try:
        data = _read(_target(workspace, name), None, LOAD_MAX_BYTES)
        held = json.loads(data) if data is not None else None
    except StoreError, ValueError, RecursionError:
        return None
    if not isinstance(held, dict) or held.get("version") != VERSION or held.get("key") != key:
        return None
    value = held.get("value")
    return value if isinstance(value, dict) else None


def save(workspace: Path, name: str, key: object, value: dict[str, Any]) -> None:
    _saved(workspace, name, json.dumps({"key": key, "value": value, "version": VERSION}, sort_keys=True))


def _target(workspace: Path, name: str) -> Path:
    target = folder_of(workspace) / f"{PREFIX}{name}"
    _refuse_link(target.parent)
    _refuse_link(target)
    return target


def _saved(workspace: Path, name: str, text: str) -> None:
    try:
        _write(_target(workspace, name), text.encode("utf-8"))
    except OSError, StoreError, UnicodeError:
        return  # unwritten: the next run builds it again
