"""The workspace's caches, beside a graph `codegraph.store` may keep there, in `<workspace>/.codegraph/`: each
repository's graph and words, keyed by the commit label it was read at and the code that makes them (`made_by`); each
repository's files' records and their fingerprints of copies, by path, each with a hash of the text it was made from,
under a key of the code that makes it (`code_key`, `records_key`); each repository's documents' links, keyed by its two
labels; each consumer's links, keyed by the labels of the consumer and of every repository it depends on, and the code
that makes them; and each repository's history, keyed by HEAD's commit. Read and written by `codegraph.store`'s own
steps (whole or not at all, never through a link, a folder that ignores itself, a graph of another commit refused from
its first bytes), so the two packages keep one set of rules. A cache is a cache: one that cannot be read or written is
built again (the owner's choice of 2026-12-08: JSON caches loaded in memory), and one past what a reader takes, or one
that could not be written, built again at every open or, for one no open builds (`ASKED`), when asked again, is a
finding (`past_cap`, `unwritten`)."""

from __future__ import annotations

import functools
import hashlib
import importlib
import json
import sys
import threading
from collections.abc import Iterable
from dataclasses import replace
from pathlib import Path
from types import ModuleType
from typing import Any

from codegraph import VERSION, Graph
from codegraph.store import GRAPH_DIR, LOAD_MAX_BYTES, StoreError, _load_at, _read, _refuse_link, _write

from . import records

#: Every cache file's name starts so, beside `graph.json`.
PREFIX = "rag."
_GRAPH = (
    "codegraph.build",
    "codegraph.config",
    "codegraph.delta",
    "codegraph.extract",
    "codegraph.link",
    "codegraph.model",
    "codegraph.sign",
    "codegraph.syspath",
    "codegraph.uses",
    "codegraph.words",
)
#: The modules whose source makes each cache an open reads beside the records (`code_key`), by its kind: the graph,
#: linked by codegraph's core from the files' facts; the words, from the records and the graph; a consumer's links, by
#: this package's `link.py` and `packages.py` from builds of the core. Kept under the repositories' labels and `VERSION`
#: alone, a graph and links develop's code made were read back by the next commit's, both 0.4.1, and answered as the
#: older code did (the fix of calls past a definition found it, with a probe).
MADE_BY = {
    "graph": _GRAPH,
    "words": (*_GRAPH, "codegraph_rag.model", "codegraph_rag.records", "codegraph_rag.search"),
    "links": (*_GRAPH, "codegraph_rag.link", "codegraph_rag.model", "codegraph_rag.packages"),
}
#: The caches `load` and `save` keep under `made_by` too, by the end of their name; the graph's is in its label.
_STAMPED = {".words.json": "words", ".links.json": "links"}


def folder_of(workspace: Path) -> Path:
    return workspace / GRAPH_DIR


def load_graph(workspace: Path, repo: str, commit: str) -> Graph | None:
    """The repository's graph read at `commit` by the code that runs now (`made_by`), or None. The code's hash is kept
    in the label the graph is written with, which `codegraph.store` checks from its first bytes, and taken off again."""
    try:
        graph = _load_at(_target(workspace, f"{repo}.graph.json"), _made(commit, "graph"), LOAD_MAX_BYTES)
    except StoreError:
        return None
    return None if graph is None else replace(graph, commit=commit)


def save_graph(workspace: Path, repo: str, graph: Graph) -> None:
    _saved(workspace, f"{repo}.graph.json", replace(graph, commit=_made(graph.commit, "graph")).to_json())


@functools.cache
def made_by(kind: str) -> str:
    """A hash of Python's version and the source of the modules that make the cache `kind` (`MADE_BY`), read once a
    process, so that it is the code that runs; empty where a module's source cannot be read (a zipapp), and the cache
    is then kept under its key alone, as before (review round 1 of 0.4.0, F11: where none was kept, every open built
    everything)."""
    held = source_hash(importlib.import_module(name) for name in MADE_BY[kind])
    return "" if held is None else hashlib.sha256(f"{sys.version}\0{held}".encode()).hexdigest()[:16]


def _made(label: str, kind: str) -> str:
    """`label`, and the hash of the code that makes the cache `kind` where there is one."""
    return f"{label} {made}" if (made := made_by(kind)) else label


def _stamp(name: str) -> str:
    """The hash of the code that makes the cache `name`, for those `load` and `save` key by it (`_STAMPED`)."""
    kind = next((kind for end, kind in _STAMPED.items() if name.endswith(end)), None)
    return made_by(kind) if kind is not None else ""


def load(workspace: Path, name: str, key: object) -> dict[str, Any] | None:
    """A cached record written with `key` (and this version of the library, and for the words and the links the code
    that makes them, `_stamp`), or None."""
    try:
        data = _read(_target(workspace, name), None, LOAD_MAX_BYTES)
        held = json.loads(data) if data is not None else None
    except StoreError, ValueError, RecursionError:
        return None
    if not isinstance(held, dict) or held.get("version") != VERSION or held.get("key") != key:
        return None
    if held.get("made_by", "") != _stamp(name):  # another code's
        return None
    value = held.get("value")
    return value if isinstance(value, dict) else None


def save(
    workspace: Path, name: str, key: object, value: dict[str, Any], *, compact: bool = False, utf8: bool = False
) -> None:
    """`value` kept under `key`; `compact`, with no spaces and its keys as made, for the files' records: 13% smaller,
    written in half the time (10.2 MiB in 0.09 s for 2,432 files, measured for 0.4.0); `utf8`, each character JSON
    need not escape written as itself, for the fingerprints' shapes (`clones._CODES`): a code past ASCII is two bytes,
    not the six of `\\u00e9`. A value that cannot be written so, a lone surrogate, is not kept (`_saved`)."""
    held = {"key": key, "value": value, "version": VERSION} | ({"made_by": stamp} if (stamp := _stamp(name)) else {})
    plain = not utf8
    text = (
        json.dumps(held, separators=(",", ":"), ensure_ascii=plain)
        if compact
        else json.dumps(held, sort_keys=True, ensure_ascii=plain)
    )
    _saved(workspace, name, text)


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
    read. The files' records' key (`records_key`), and the fingerprints' (`clones.prints`)."""
    made_by = source_hash(modules)
    return None if made_by is None else {"python": sys.version, "source": made_by}


@functools.cache
def records_key() -> dict[str, str] | None:
    """The files' records' key (`code_key` of `records.MAKERS`), read once a process, as `made_by` is: one key for the
    workspace's record cache (`workspace._built`) and one repository's records' JSON (`repository.record_to_json`)."""
    return code_key(records.MAKERS)


def _target(workspace: Path, name: str) -> Path:
    target = folder_of(workspace) / f"{PREFIX}{name}"
    _refuse_link(target.parent)
    _refuse_link(target)
    return target


#: The ends of the caches' names no open builds, each made where a question first asks for it: a repository's history,
#: at an impact (`Workspace.history`), and its fingerprints of copies, at a question of copies (`clones.prints`). One
#: that could not be written is built again when asked again, any other at every open (`unwritten`).
ASKED = (".history.json", ".clones.json")
#: Why each cache file could not be written, by the workspace's cache folder and the file's name, until a later save of
#: it is written (`unwritten`).
_UNWRITTEN: dict[Path, dict[str, str]] = {}
_UNWRITTEN_LOCK = threading.Lock()


def _saved(workspace: Path, name: str, text: str) -> None:
    """`text` kept as the cache `name`; where it cannot be, nothing is, it is built again, and why is kept for each
    open to say (`unwritten`). Written, why it could not be before is dropped, as the cache is there now (review round
    1 of 0.5.5: a history saved once the disk was freed was still said, at the next open, to be built again at every
    open)."""
    file = f"{PREFIX}{name}"
    try:
        _write(_target(workspace, name), text.encode("utf-8"))
    except (OSError, StoreError, UnicodeError) as exc:
        with _UNWRITTEN_LOCK:
            _UNWRITTEN.setdefault(folder_of(workspace), {})[file] = _why(exc)
        return
    with _UNWRITTEN_LOCK:
        _UNWRITTEN.get(folder_of(workspace), {}).pop(file, None)


def _why(exc: Exception) -> str:
    """Why a cache file could not be written, in the system's words without the path, or the library's."""
    if isinstance(exc, OSError):
        return exc.strerror or type(exc).__name__
    return "a link, never written through" if isinstance(exc, StoreError) else "not UTF-8"


def unwritten(workspace: Path) -> dict[str, str]:
    """Each cache file of the workspace that could not be written, with why, by its name, until a later save of it is
    written (`_saved`). A cache folder that cannot be written made every open build everything again, and nothing said
    so (the read-only audit of 2026-12-23, P2): `Workspace.open` makes it a finding, as one past what a reader takes
    is (`past_cap`). Kept, never taken by the open that reads it (review round 2 of 0.5.5): taken, a history refused at
    an impact was said by one open alone, and the next, the MCP server's that kept its workspace, dropped it though it
    was still not written."""
    with _UNWRITTEN_LOCK:
        return dict(_UNWRITTEN.get(folder_of(workspace), {}))
