"""One repository's search, for a caller that builds the graph of one repository itself and keeps its own caches
(adk-spec's ask, amb #1316, items 1 and 4): the graph and the search's words from one parse a file (`indexed`); the
files a question names, best first, each with why in the library's words (`ranked`); and each file's record written
to a JSON value and read back, checked, so a caller keeps the records where it keeps its own and parses only the files
whose text changed (`record_to_json`, `record_from_json`).

The search is the workspace's own, by the same functions (`search.answer`, `search.near`, `search.named`, the words
`records` makes, the graph and words linked by `linked`): for the same repository, the same files in the same order as
`find`, only named by the graph's own ids (a path, a definition's `path::qualname`), never under the repository's name.
Replayed on codegraph's history before and after (each commit's subject the question, the graph built at its parent; 212
requests, measured for amb #1316), every answer was the same, and MRR@12 0.772 on each side. Measured on adk-spec's 159
files (best of 3), the graph and words took 0.54 s against 0.78 s for `build` and `words_of_repo`, and 0.24 s with every
record read back from its JSON; a question, 10 ms.

No I/O: the caller passes the texts and stores the JSON. The one read is of this package's own modules, once a process,
for the hash of the code that makes a record (`cache.records_key`), as the workspace's record cache keys them. Importing
this module loads codegraph and the modules a record is made by, never the workspace's queries: the package's `__init__`
imports its names at their first use."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal, get_args

from codegraph import VERSION, Graph, build

from . import cache, records, search
from .model import at_least_one, name_of
from .records import Record
from .search import Hit, Index, Words

__all__ = [
    "Indexed",
    "Ranked",
    "Record",
    "Tests",
    "Words",
    "indexed",
    "ranked",
    "record_from_json",
    "record_to_json",
]

#: How a test file ranks: at `search.DEMOTED` of its score, where a question asks for the code itself (`find`'s
#: default); left out of the answer, the others' order kept; or as code, for a question that asks for a test
#: (`find`'s `tests`).
Tests = Literal["demoted", "left out", "as code"]
#: What a record's JSON value holds, beside the record as the workspace's cache writes it (`records.written`).
_KEYS = frozenset({"path", "text", "version", "code", "record"})


@dataclass(frozen=True, slots=True)
class Indexed:
    """A repository's graph; the search's words of its files and definitions, by the graph's own ids; and each file's
    record by path, every file's but those withheld (`unread`), for the caller to keep (`record_to_json`)."""

    graph: Graph
    words: Words
    records: Mapping[str, Record]


@dataclass(frozen=True, slots=True, order=True)
class Ranked:
    """A file a question names, at `rank` (1 first), and why (`ranked`)."""

    rank: int
    path: str
    why: str


def indexed(
    sources: Mapping[str, str],
    *,
    commit: str,
    config: Mapping[str, str] | None = None,
    unread: Mapping[str, str] | None = None,
    kept: Mapping[str, Record] | None = None,
) -> Indexed:
    """The repository's graph and words from one parse a file (`records.record`: the facts `build` links and the
    words the search reads), as `Workspace.open` makes them: `sources` and `config` as `build` takes them (the files'
    texts and the configuration's by path, as git lists them; the text may be the caller's, a secret-shaped span
    replaced in place), `unread` the files the caller withholds, by path, with its words why (listed unparsed, never
    parsed nor indexed). `kept` holds records the caller kept, each as `record_from_json` gave it for the same path
    and text, used as they are: only the other files are parsed, on a pool of interpreters where they are many
    (`records.made`)."""
    withheld = unread or {}
    held = kept or {}
    wanted = [path for path in sorted(sources) if path not in withheld]
    fresh = [path for path in wanted if path not in held]
    made = dict(zip(fresh, records.made([(path, sources[path]) for path in fresh]), strict=True))
    every = {path: made[path] if path in made else held[path] for path in wanted}
    graph, words = linked("", every, sources, commit=commit, unread=unread, config=config)
    return Indexed(graph, words, every)


def linked(
    repo: str,
    made: Mapping[str, Record],
    sources: Mapping[str, str],
    *,
    commit: str,
    unread: Mapping[str, str] | None,
    config: Mapping[str, str] | None,
) -> tuple[Graph, Words]:
    """A repository's graph, linked whole from its files' records (`build`'s `extracted`), and its words
    (`records.words_of`), by the workspace's ids under `repo`, else by the graph's own: one rule for one repository's
    search (`indexed`) and a workspace's (`workspace._linked`)."""
    graph = build(
        sources, commit=commit, unread=unread, extracted={path: one.facts for path, one in made.items()}, config=config
    )
    return graph, records.words_of(repo, made, graph)


def ranked(graph: Graph, words: Words, text: str, *, limit: int = 10, tests: Tests = "demoted") -> list[Ranked]:
    """The files `text` names, best first, at most `limit`, each with why, as `find` ranks a workspace's: the files
    that define a name the question spells as code first, where at most `search.NAMED_FILES` do; the rest by BM25
    over their words and their definitions' with one step along the imports, fused. `tests` says how a test file
    ranks (`Tests`). Why, in the library's words: the definitions it holds that the question names (`defines `X``),
    else the question's words its names, comments and docstrings hold (`mentions`), else the file next to it by an
    import whose definitions the question names, which lifts it (`imports `Y``, `imported by `Y``). With tests left
    out, a test still lifts its neighbours, as `find` ranks them, but no why names one (review round 2 of 0.5.2).
    `ValueError` for a limit below 1 or another `tests`."""
    at_least_one(limit=limit)
    if tests not in get_args(Tests):
        raise ValueError(f"tests are {', '.join(map(repr, get_args(Tests)))}, not {tests!r}")
    testing = frozenset(one.path for one in graph.files if one.test)
    files, definitions, near = Index(words.files), Index(words.definitions), search.near(graph)
    hits = search.answer(
        text,
        files,
        definitions,
        near,
        len(graph.files) if tests == "left out" else limit,
        demoted=frozenset() if tests == "as code" else testing,
        named=lambda: search.named(one.id for one in graph.symbols),
    )
    if tests == "left out":
        hits = [hit for hit in hits if hit.file not in testing][:limit]
    whys = _whys(graph, hits, definitions, text, near, testing if tests == "left out" else frozenset())
    return [Ranked(rank, hit.file, why) for rank, (hit, why) in enumerate(zip(hits, whys, strict=True), 1)]


def record_to_json(record: Record, text: str) -> dict[str, object]:
    """The file's record (`Indexed.records`) as a JSON value, under its key: its path, a hash of `text` (the text it
    was made from, as given to `indexed`), `VERSION`, and a hash of Python's version and of the code that makes a
    record (`records.MAKERS`), so another release's or another code's record is never read back. The value is in
    JSON's own shape, lists and dictionaries of its own, so it reads back as it is, kept in memory or pickled as well
    as through JSON, and an edit to it changes nothing else (review round 1 of 0.5.2: `records.written`'s tuples read
    back as no record, and its `code` was the process's own key, `cache.records_key`'s)."""
    value = {
        "path": record.facts.file.path,
        "text": records.digest(text),
        "version": VERSION,
        "code": cache.records_key(),
        "record": records.written(record),
    }
    return json.loads(json.dumps(value))


def record_from_json(value: object, path: str, text: str) -> Record | None:
    """The record `record_to_json` wrote of the file at `path` with this `text`, read back field by field, each of its
    type, as the workspace's cache reads its own (`records.read`); None where it does not read so: another path, text,
    version or code, a field of another type, or the code's source unreadable here (a zipapp), where no record is
    trusted. A record taken so is `indexed`'s `kept`."""
    if not isinstance(value, dict) or value.keys() != _KEYS:
        return None
    code = cache.records_key()
    if code is None or (value["path"], value["version"], value["code"]) != (path, VERSION, code):
        return None
    if value["text"] != records.digest(text):
        return None
    return records.read(path, value["record"])


def _whys(
    graph: Graph,
    hits: Sequence[Hit],
    definitions: Index,
    text: str,
    near: Mapping[str, set[str]],
    apart: frozenset[str],
) -> list[str]:
    """Each hit's why (`ranked`). A file neither of whose definitions nor of whose words the question names is in the
    answer by the one step along the imports alone: the neighbour named is the one whose definitions score best,
    `search.search`'s own step, the first by path among equals, never one of `apart`, the test files an answer
    leaves out."""
    lifted = any(not hit.definitions and not hit.matched for hit in hits)
    best = search.best_by_file(definitions.scores(search.question(text))) if lifted else {}
    imports = {(importer, file) for importer, files in search.edges(graph) for file in files} if lifted else set()
    whys = []
    for hit in hits:
        if hit.definitions:
            whys.append("defines " + ", ".join(f"`{name_of(key)}`" for key in hit.definitions))
        elif hit.matched:
            whys.append("mentions " + ", ".join(hit.matched))
        elif other := min(near.get(hit.file, set()) - apart, key=lambda one: (-best.get(one, 0.0), one), default=""):
            whys.append(f"imports `{other}`" if (hit.file, other) in imports else f"imported by `{other}`")
        else:
            whys.append("next to a file the question names")
    return whys
