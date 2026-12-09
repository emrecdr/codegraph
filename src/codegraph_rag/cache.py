"""The workspace's caches, beside a graph `codegraph.store` may keep there, in `<workspace>/.codegraph/`: each
repository's graph and words, keyed by the commit label it was read at; each repository's files' records and their
fingerprints of copies, by path, each with a hash of the text it was made from, under a key of the code that makes it
(`code_key`); each repository's documents' links, keyed by its two labels; each consumer's links, keyed by the labels
of the consumer and of every repository it depends on; and each repository's history, keyed by HEAD's commit. Read and
written by `codegraph.store`'s own steps (whole or not at all, never through a link, a folder that ignores itself, a
graph of another commit refused from its first bytes), so the two packages keep one set of rules. A cache is a cache:
one that cannot be read or written is built again (the owner's choice of 2026-12-08: JSON caches loaded in memory),
and one past what a reader takes, built again at every open, is a finding (`past_cap`)."""

from __future__ import annotations

import hashlib
import json
import sys
from collections.abc import Iterable
from pathlib import Path
from types import ModuleType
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


def save(workspace: Path, name: str, key: object, value: dict[str, Any], *, compact: bool = False) -> None:
    """`value` kept under `key`; `compact`, with no spaces and its keys as made, for the files' records: 13% smaller,
    written in half the time (10.2 MiB in 0.09 s for 2,432 files, measured for 0.4.0)."""
    held = {"key": key, "value": value, "version": VERSION}
    _saved(workspace, name, json.dumps(held, separators=(",", ":")) if compact else json.dumps(held, sort_keys=True))


#: The caches every open reads of a repository, after its graph's label: one refused is built again.
OPENED = ("graph.json", "words.json")


def past_cap(workspace: Path, repo: str) -> list[str]:
    """The repository's caches every open reads (`OPENED`) that are past what a reader takes (`LOAD_MAX_BYTES`): each is
    refused, so built and written again, at every open. A finding says so (the audit of 0.4.0: silent, as a cache that
    cannot be read is None; with the cap at 1 MB, three opens each built everything; at 256 MB, about 30,000 Python
    files' graph, from arjancodes-examples' 16.9 MB for 2,103). Read by a stat, after the open wrote them."""
    found = []
    for kind in OPENED:
        try:
            if _target(workspace, f"{repo}.{kind}").stat().st_size > LOAD_MAX_BYTES:
                found.append(f"{PREFIX}{repo}.{kind}")
        except OSError, StoreError:
            continue  # none, or a link, which is refused on its own
    return found


def source_hash(modules: Iterable[ModuleType]) -> str | None:
    """A hash of the source of `modules`, read from their files: the record cache's key holds it (`records.MAKERS`), so
    a record made by code edited since, as between two releases, where `VERSION` stays, is never read. None where one
    cannot be read, and no record is kept then."""
    hashed = hashlib.sha256()
    for module in modules:
        if not module.__file__:
            return None
        try:
            hashed.update(Path(module.__file__).read_bytes())
        except OSError:
            return None
    return hashed.hexdigest()


def code_key(modules: Iterable[ModuleType]) -> dict[str, str] | None:
    """What a cache of what `modules` make of a file's text is kept under, beside `VERSION`: Python's version, whose
    parser reads the text, and the hash of their source (`source_hash`); None, and nothing kept, where that cannot be
    read. The files' records' key (`records.MAKERS`), and the fingerprints' (`clones.prints`)."""
    made_by = source_hash(modules)
    return None if made_by is None else {"python": sys.version, "source": made_by}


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
