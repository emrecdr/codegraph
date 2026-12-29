"""Each file's record, made from one parse: codegraph's facts (`extract.facts_of`), the file's words and each of its
definitions' (`search`). A record depends on the file's path and text alone, and on the code that makes it, so the
record cache keeps it by those (`cache.py`, `workspace.py`), and a repository whose files mostly did not change is
linked again from its records, never parsed again: link always runs over every file, as a record holds nothing about
another file. Many records are made on a pool of interpreters (`made`): the parse and the words are pure Python, and
threads gave nothing under the GIL (measured for 0.4.0), where each of Python 3.14's interpreters has a GIL of its own.
Pure but for the pool: text in, records out.

Measured for 0.4.0, each mode giving the same graphs, words, links, pins and findings, on a machine other work loaded
(load averages of 30 to 175 on 12 CPUs): 20 repositories, 4,231 files of 24.8 M characters, their graphs and words
took 18.7-19.5 s of CPU, then 11.9-12.7 s from one parse each (-35%); a whole `Workspace.open` with no cache took
22.3-22.6 s, 13.8-14.5 s with the records made here, 6.2-7.0 s on 12 processes (at a load of 6-8: 16.4-19.0 s,
10.0-10.9 s, 4.6-4.7 s). On four clones, 2,432 files, a re-open after one edit took 3.3-4.7 s, then 0.9-1.3 s; after a
checkout that changed 82 files, 4.4-4.5 s, then 1.4 s; the records are 10.1 MiB beside 18.4 MiB of graphs, words and
links. The pool was of processes then; on interpreters (the simplify pass over 0.4.0), five repositories' 2,850 files
of 12.6 M characters took 0.76-0.87 s against 0.74-0.88 s on processes and 3.5-3.8 s here, the records the same."""

from __future__ import annotations

import hashlib
import os
import sys
import types
from collections.abc import Callable, Mapping, Sequence
from dataclasses import astuple, dataclass, fields, is_dataclass
from typing import Any, Literal, Union, get_args, get_origin, get_type_hints

import codegraph.extract
import codegraph.model
import codegraph.sign
import codegraph.syspath
import codegraph.uses
import codegraph.words
from codegraph import Graph
from codegraph.extract import PYTHON, FileFacts, _parsed, extract, facts_of
from codegraph.model import listable

from . import model, search
from .model import in_repo
from .search import Bag, Words

#: A byte-order mark, which `extract` takes off and the words keep (a file holding one is parsed again for them).
BOM = "\ufeff"
#: Characters of uncached text per worker of the pool; at one worker's worth or less (so below two workers), or below
#: `FEWEST` files, the records are made here, where starting workers costs more than it saves (Graphify's
#: `_extract_parallel`, measured for 0.4.0).
PER_WORKER = 1_000_000
FEWEST = 20
#: Characters of text sent to a worker at a time, the largest files first, so no worker is left with the longest.
CHUNK = 250_000


@dataclass(frozen=True, slots=True)
class Record:
    """A file's facts, its words (None where it was not parsed), and the words of each of `facts.symbols`, in order."""

    facts: FileFacts
    words: Bag | None
    definitions: tuple[Bag, ...]


def record(path: str, text: str) -> Record:
    """The file's record, from one parse: the facts `extract` gives, and the words `search.words_of_repo` gives. The
    words parse the text as given, a byte-order mark and all, as 0.3.3 did; so a file holding one, which `discover`
    leaves only where it holds two, is parsed again for them."""
    read = text.removeprefix(BOM)
    tree = _parsed(read)[0] if path.endswith(PYTHON) and listable(path) else None
    facts = extract(path, text) if tree is None else facts_of(path, read, tree)
    if not facts.file.parsed:
        return Record(facts, None, ())
    if text.startswith(BOM):
        tree = _parsed(text)[0]
    words, docs = search.file_words(text, tree)
    return Record(facts, words, tuple(search.definition_words(one, docs) for one in facts.symbols))


def words_of(repo: str, records: Mapping[str, Record], graph: Graph) -> Words:
    """The repository's words from its files' records, as `search.words_of_repo` makes them from `graph`, by the
    workspace's ids, or by the graph's own where `repo` is empty (`model.in_repo`: one repository's search)."""
    files = {in_repo(repo, path): one.words for path, one in sorted(records.items()) if one.words is not None}
    held = {
        symbol.id: words
        for one in records.values()
        for symbol, words in zip(one.facts.symbols, one.definitions, strict=True)
    }
    return Words(files, {in_repo(repo, one.id): held[one.id] for one in graph.symbols})


def digest(text: str) -> str:
    """What the record cache knows a file's text by: a record is read again only for the same text at the same path."""
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()


def written(one: Record) -> list:
    """A record as the cache writes it, in JSON: each dataclass a list of its fields, in their order."""
    return [astuple(one.facts), one.words, list(one.definitions)]


def read(path: str, held: object) -> Record | None:
    """The record of the file at `path` as `written` wrote it, or None where it does not read so: each field of its
    type, as an outside hand may have written the cache (the outside review of 0.3.0, F4), the facts of `path` alone,
    and the words of each of its definitions."""
    if not isinstance(held, list) or len(held) != 3:
        return None
    facts, words, definitions = held
    try:
        made = _FACTS(facts)
    except UnreadError:
        return None
    if made.file.path != path or any(one.path != path for one in made.symbols):
        return None
    if not made.file.parsed:  # nothing but why, as `extract` gives it
        return Record(made, None, ()) if made == FileFacts(made.file) and (words, definitions) == (None, []) else None
    bags = [words, *definitions] if isinstance(definitions, list) else []
    if len(bags) != len(made.symbols) + 1 or not all(map(_bag, bags)):
        return None
    return Record(made, words, tuple(definitions))


def _bag(value: object) -> bool:
    return type(value) is dict and all(type(count) is int and count > 0 for count in value.values())


class UnreadError(Exception):
    """A cached value's part that is not of its type (`reader`)."""


def reader(kind: Any) -> Callable[[object], Any]:
    """What reads a value of type `kind` back from JSON, checking it, `UnreadError` where it is not of it: a dataclass
    from the list of its fields, a tuple from a list, a choice of strings, a string, an int or a bool (never a bool for
    an int), or None where the type allows it. Made once a type, from the annotations, so a fact codegraph adds is read
    with no change here; a type it cannot read fails at import, in the tests. Every cache of records reads by it: the
    links', the documents' and the fingerprints' too (the simplify pass over 0.4.0: each had a reader of its own, and
    the links' let a use's kind of another type raise)."""
    origin, args = get_origin(kind), get_args(kind)
    if is_dataclass(kind):
        return _dataclass_reader(kind)
    if origin is tuple and len(args) == 2 and args[1] is Ellipsis:
        part = reader(args[0])
        return lambda held: tuple(part(one) for one in _list(held))
    if origin in (Union, types.UnionType) and type(None) in args:
        (other,) = [one for one in args if one is not type(None)]
        part = reader(other)
        return lambda held: None if held is None else part(held)
    if origin is Literal:
        choices = frozenset(args)
        return lambda held: held if type(held) is str and held in choices else _refused()
    if kind in (str, int, bool):
        return lambda held: held if type(held) is kind else _refused()
    raise TypeError(f"no reader for {kind!r}")


def _dataclass_reader(kind: Any) -> Callable[[object], Any]:
    hints = get_type_hints(kind)
    parts = [reader(hints[one.name]) for one in fields(kind)]

    def read_one(held: object) -> Any:
        values = _list(held)
        if len(values) != len(parts):
            _refused()
        return kind(*[part(value) for part, value in zip(parts, values, strict=True)])

    return read_one


def _list(held: object) -> list:
    return held if type(held) is list else _refused()


def _refused() -> Any:
    raise UnreadError


_FACTS = reader(FileFacts)
#: The modules whose code makes a record: the cache is keyed by a hash of their source, so a record made by code since
#: changed is never read, as between two releases, where `VERSION` stays (`test_records` checks each module the record's
#: code imports is here).
MAKERS = (
    codegraph.extract,
    codegraph.model,
    codegraph.sign,
    codegraph.syspath,
    codegraph.uses,
    codegraph.words,
    model,
    search,
    sys.modules[__name__],
)


def made(work: Sequence[tuple[str, str]]) -> list[Record]:
    """The record of each `(path, text)`, in order: on a pool of interpreters where the text is worth it (`workers`),
    else here, as also where the pool cannot start or breaks: an interpreter that cannot be made, or that cannot import
    this package (one a host put on its path at run time), its initializer failing (`BrokenInterpreterPool`), or no
    thread to start, each a `RuntimeError`; or a Python built without interpreters, which has no pool to import (an
    `ImportError`: `_pooled`); any other error of a worker's is the record's own, and is met here again.
    An interpreter imports `records` alone, never the main module, so a script with no `__main__` guard runs once (a
    pool of processes ran it again in each, which died: Graphify's `_extract_parallel` met it on Windows). Nothing is
    printed: an interpreter writes to the process's stdout, the MCP server's own (`_quiet`)."""
    count = workers(len(work), sum(len(text) for _path, text in work))
    if count:
        try:
            return _pooled(work, count)
        except RuntimeError, ImportError:
            pass
    return [record(path, text) for path, text in work]


def workers(files: int, chars: int) -> int:
    """How many interpreters make the records of `files` files of `chars` characters: one per `PER_WORKER`, up to the
    CPUs this process may use; none, so they are made here, below two or below `FEWEST` files."""
    if files < FEWEST:
        return 0
    count = min(os.process_cpu_count() or 1, -(-chars // PER_WORKER))
    return count if count >= 2 else 0


def _pooled(work: Sequence[tuple[str, str]], count: int) -> list[Record]:
    """The records made on `count` interpreters, each sent `CHUNK` characters of files at a time. The pool is imported
    here, not with the module: a build of Python 3.14 without `_interpreters` has none, and importing it at the top made
    `import codegraph_rag` fail (review round 1 of 0.4.0, F10)."""
    from concurrent.futures import InterpreterPoolExecutor

    order = sorted(range(len(work)), key=lambda at: (-len(work[at][1]), at))
    chunks: list[list[int]] = [[]]
    size = 0
    for at in order:
        if size >= CHUNK:
            chunks.append([])
            size = 0
        chunks[-1].append(at)
        size += len(work[at][1])
    found: dict[int, Record] = {}
    with InterpreterPoolExecutor(count, initializer=_quiet) as pool:
        for chunk, done in zip(chunks, pool.map(_chunk, [[work[at] for at in chunk] for chunk in chunks]), strict=True):
            found.update(zip(chunk, done, strict=True))
    return [found[at] for at in range(len(work))]


def _chunk(work: list[tuple[str, str]]) -> list[Record]:
    return [record(path, text) for path, text in work]


def _quiet() -> None:
    """A worker of the pool prints nothing: its stdout is the MCP server's, which carries the protocol alone."""
    sys.stdout = None
