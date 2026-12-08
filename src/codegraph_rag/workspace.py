"""A workspace of repositories, opened: each read (`discover`), its graph and words built or taken from the cache
(`cache`), its exports and pins read (`packages`, `manifest`), the links between them found (`link`), and the
search indexes made (`search`), and each repository's documents linked to its code (`docs`). The queries are
`query.py`'s; `Workspace` holds what they read, and the import edges both `query` and `search` follow, made once."""

from __future__ import annotations

import sys
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import astuple, dataclass, field
from functools import cached_property
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, get_args

from codegraph import Graph, Use, build
from codegraph.model import UseKind

from . import cache, discover, link, records, search
from .calls import UseIndex
from .docs import Citation, citations
from .manifest import dist_name, pins
from .model import Finding, Link, Pin, Repo, file_of, name_of
from .packages import exported

if TYPE_CHECKING:
    from .clones import Clones


class Hop(NamedTuple):
    """One import from a file's side: the file at its other end, the line, the definition the import takes (an id; `""`
    where it takes none, binding a module whole), whether it is one of several files that answer, and whether the
    imported file (the hop's `file` in `forward`, its key in `back`) is a package it only runs on the way."""

    file: str
    line: int
    symbol: str
    ambiguous: bool
    ran: bool = False


@dataclass(frozen=True)
class Workspace:
    """The repositories of a workspace as read, with what joins them. `texts` holds each repository's Python files as
    they were read, so a snippet is the indexed text, never a file changed since; `docs`, each repository's documents'
    links to its code (`docs.citations`), never their text, which no index holds; `uses`, the uses of a consumer's code
    that reach another repository's (`link.py`), as codegraph's `Use`, every path under its repository's name."""

    root: Path
    repos: dict[str, Repo]
    graphs: dict[str, Graph]
    texts: dict[str, dict[str, str]]
    pins: tuple[Pin, ...]
    links: tuple[Link, ...]
    findings: tuple[Finding, ...]
    words: dict[str, search.Words] = field(repr=False)
    docs: dict[str, tuple[Citation, ...]] = field(default_factory=dict, repr=False)
    #: Whether its questions may read and write the caches (`clones`, `history`): `open`'s own; one made by hand writes
    #: none.
    use_cache: bool = field(default=False, repr=False)
    uses: tuple[Use, ...] = field(default=(), repr=False)

    @classmethod
    def open(cls, root: Path, *, use_cache: bool = True, previous: Workspace | None = None) -> Workspace:
        """The workspace at `root`: every repository in it (and those its manifest names), read now; `previous`
        itself where every repository was read at the same commit as then, so a server asked again pays only for
        reading (the review of 0.3.0: a call reloaded every cache, about 1 s of 1.65 s); else `previous`'s graph and
        words of each repository read as then (`_built`)."""
        root = root.resolve()
        members, skipped = discover.members(root)
        read = discover.read_all(members)
        skipped += [Finding("skipped", one.member.name, 0, one.why) for one in read if one.why]
        sources = [source for source in read if not source.why and (source.files or source.unread)]
        commits = {source.member.name: source.commit for source in sources}
        if previous is not None and _same(previous, commits, skipped):
            return previous
        built = _built(root, sources, use_cache, previous)
        graphs = {name: graph for name, (graph, _) in built.items()}
        words = {name: held for name, (_, held) in built.items()}
        repos, duplicates = _repos(sources)
        dists = {repo.dist: repo.name for repo in repos.values() if repo.dist and repo.dist not in duplicates}
        held = tuple(p for source in sources for p in pins(source.member.name, source.pyproject, source.uv_lock, dists))
        texts = {source.member.name: source.files for source in sources}
        unread = {source.member.name: source.unread for source in sources}
        links, uses, found = _links(root, repos, graphs, texts, unread, held, use_cache)
        named = tuple(
            Finding("duplicate", dist, 0, f"{', '.join(names)} share it; none is matched")
            for dist, names in sorted(duplicates.items())
        )
        cited = {one.member.name: _cited(root, one, graphs[one.member.name], use_cache, previous) for one in sources}
        findings = tuple(sorted({*skipped, *named, *found}))
        return cls(root, repos, graphs, texts, held, links, findings, words, cited, use_cache, uses)

    @cached_property
    def tests(self) -> frozenset[str]:
        """The test files, by id, as codegraph's rule tells them."""
        return frozenset(f"{name}/{one.path}" for name, graph in self.graphs.items() for one in graph.files if one.test)

    @cached_property
    def files(self) -> frozenset[str]:
        """Every file's id."""
        return frozenset(f"{name}/{one.path}" for name, graph in self.graphs.items() for one in graph.files)

    @cached_property
    def definitions(self) -> frozenset[str]:
        """Every definition's id."""
        return frozenset(f"{name}/{one.id}" for name, graph in self.graphs.items() for one in graph.symbols)

    @cached_property
    def named(self) -> dict[str, tuple[str, ...]]:
        """The definitions by qualified name and by its last part (`Graph.definition`, `definition`), each name's
        sorted: one lookup for the names a question spells as code (`query.find`) and a refusal's candidates (the
        simplify pass of 0.3.3: a refusal scanned every definition again)."""
        found: dict[str, list[str]] = defaultdict(list)
        for key in sorted(self.definitions):
            qualname = name_of(key)
            for name in {qualname, qualname.rpartition(".")[2]} - {""}:
                found[name].append(key)
        return {name: tuple(keys) for name, keys in found.items()}

    @cached_property
    def forward(self) -> dict[str, list[Hop]]:
        """Each file's imports, inside its repository and across: one list, which `back`, `near` and the queries
        all read (the review of 0.3.0: three versions of it disagreed)."""
        found: dict[str, list[Hop]] = defaultdict(list)
        for importer, line, named, ran, symbol, ambiguous in _imports(self):
            # Each edge keeps the definition the import takes, a package it only runs on the way too, so a narrowed
            # impact judges it by that (the review of 0.3.1, rounds 1 and 2); `ran` marks those packages.
            hops = {file: Hop(file, line, symbol, ambiguous, True) for file in ran} | {
                file: Hop(file, line, symbol, ambiguous) for file in named
            }
            found[importer] += [hops[file] for file in sorted(hops.keys() - {importer})]
        return dict(found)

    @cached_property
    def back(self) -> dict[str, list[Hop]]:
        """Each file's importers: `forward` read the other way."""
        found: dict[str, list[Hop]] = defaultdict(list)
        for importer, hops in self.forward.items():
            for hop in hops:
                found[hop.file].append(Hop(importer, hop.line, hop.symbol, hop.ambiguous, hop.ran))
        return dict(found)

    @cached_property
    def near(self) -> dict[str, set[str]]:
        """Each file's neighbours, both ways, for search's one step along the graph."""
        found: dict[str, set[str]] = defaultdict(set)
        for importer, hops in self.forward.items():
            for hop in hops:
                found[importer].add(hop.file)
                found[hop.file].add(importer)
        return dict(found)

    def history(self, repo: str) -> tuple[tuple[str, ...], ...]:
        """The Python files each of the repository's last commits changed (`discover.history`), read the first time
        an impact asks, never at `open` (0.08-0.46 s a repository, measured for 0.4.0), and kept while the workspace
        is: a server asked again with nothing changed keeps the workspace (`open`'s `previous`)."""
        if repo not in self._histories:
            self._histories[repo] = _history(self.root, self.repos[repo], self.use_cache)
        return self._histories[repo]

    @cached_property
    def _histories(self) -> dict[str, tuple[tuple[str, ...], ...]]:
        return {}

    @cached_property
    def calls(self) -> UseIndex:
        """Every use of the workspace's code, by workspace ids, both ways (`calls.py`): made at the first question of
        calls or uses that asks, never at `open`, and kept while the workspace is."""
        return UseIndex(self)

    @cached_property
    def clones(self) -> Clones:
        """Every definition's fingerprints, for the questions of copies and of similar code: from the cache, or made
        at the first such question, which is the only one that pays for them."""
        from .clones import Clones  # imported here: clones.py asks query.py, which imports this module

        return Clones(self)

    @cached_property
    def file_index(self) -> search.Index:
        return search.Index({key: bag for words in self.words.values() for key, bag in words.files.items()})

    @cached_property
    def definition_index(self) -> search.Index:
        return search.Index({key: bag for words in self.words.values() for key, bag in words.definitions.items()})


def _imports(workspace: Workspace) -> Iterator[tuple[str, int, set[str], set[str], str, bool]]:
    """Every import that reaches a file, by ids: the files it names (the module, the file of the definition it takes,
    each file that may answer it), the packages it only runs on the way, the definition and whether it may go
    another way."""
    for name, graph in sorted(workspace.graphs.items()):
        for one in graph.imports:
            if one.status in ("local", "ambiguous"):
                named = {one.target, file_of(one.symbol) if one.symbol else "", *one.candidates} - {""}
                symbol = f"{name}/{one.symbol}" if one.symbol else ""
                yield (
                    f"{name}/{one.path}",
                    one.line,
                    {f"{name}/{file}" for file in named},
                    {f"{name}/{file}" for file in one.packages},
                    symbol,
                    one.status == "ambiguous",
                )
    for one in workspace.links:
        if one.kind == "imports":
            named = {one.target, file_of(one.symbol) if one.symbol else "", *one.candidates} - {""}
            yield one.source, one.line, named, set(one.packages), one.symbol, bool(one.candidates)


def _built(
    root: Path, sources: list[discover.Source], use_cache: bool, previous: Workspace | None
) -> dict[str, tuple[Graph, search.Words]]:
    """Each repository's graph and words, as held (`_held`), else built from its files' records: each from the record
    cache where the file's text is the one it was made from, the others made at once for every repository, on a pool
    where they are many (`records.made`), and the repository linked whole again. Measured for 0.4.0 on four clones of
    2,432 files: a re-open after one edit, 3.3-4.7 s then 0.9-1.3 s; after a checkout that changed 82 files, 4.4-4.5 s
    then 1.4 s (records.py)."""
    built: dict[str, tuple[Graph, search.Words]] = {}
    wanted: list[discover.Source] = []
    for source in sources:
        if (held := _held(root, source, use_cache, previous)) is not None:
            built[source.member.name] = held
        else:
            wanted.append(source)
    key = _records_key() if use_cache and wanted else None
    kept = {source.member.name: _records_kept(root, source, key) for source in wanted}
    work = [(one, path) for one in wanted for path in _recorded(one) if path not in kept[one.member.name][0]]
    fresh = records.made([(path, source.files[path]) for source, path in work])
    for (source, path), one in zip(work, fresh, strict=True):
        kept[source.member.name][0][path] = ([records.digest(source.files[path]), records.written(one)], one)
    for source in wanted:
        held, whole = kept[source.member.name]
        built[source.member.name] = _linked(root, source, held, key, whole)
    return built


def _held(
    root: Path, source: discover.Source, use_cache: bool, previous: Workspace | None
) -> tuple[Graph, search.Words] | None:
    """A repository's graph and words as held: `previous`'s own where it read the repository at the same label, the key
    the disk cache trusts too (HEAD, a hash of what was read, and what the manifest says of it), so a re-open after one
    edit builds only the edited repository and loads nothing else; else the disk cache's, the graph and the words both.
    Measured for 0.3.3 on four repositories of 2,430 files, an edit of one file and a re-open: in codegraph, 0.74-0.77
    s then 0.46-0.49 s; in adk_spec, 1.20-1.23 s then 0.94-0.95 s, the rest building the edited repository again, and
    its links."""
    name = source.member.name
    if previous is not None and name in previous.repos and previous.repos[name].commit == source.commit:
        return previous.graphs[name], previous.words[name]
    if not use_cache or (graph := cache.load_graph(root, name, source.commit)) is None:
        return None
    held = cache.load(root, f"{name}.words.json", source.commit)
    if held is not None and _bags(held.get("files")) and _bags(held.get("definitions")):
        return graph, search.Words(held["files"], held["definitions"])  # a record of another shape is built again
    return None


def _config(source: discover.Source) -> dict[str, str]:
    """The configuration codegraph reads a repository's runs from, as read: its pyproject.toml, which declares the
    roots its tests and scripts import its package from (a `src` layout's), and its setup.py, which may. The source's
    label hashes both, so a graph is built again when either changes."""
    found = {"pyproject.toml": source.pyproject} if source.pyproject is not None else {}
    if "setup.py" in source.files:
        found["setup.py"] = source.files["setup.py"]
    return found


#: A record as the cache holds it, `[digest, written]`, and as read.
_Kept = dict[str, tuple[list, records.Record]]


def _records_key() -> dict[str, str] | None:
    """What the record cache is kept under, beside `VERSION`: Python's version, whose parser makes the facts, and the
    hash of the source of the code that makes a record; None, and no record kept, where that cannot be read."""
    made_by = cache.source_hash(records.MAKERS)
    return None if made_by is None else {"python": sys.version, "source": made_by}


def _recorded(source: discover.Source) -> list[str]:
    """The files a repository's records are of: every file read, never one withheld."""
    return [path for path in sorted(source.files) if path not in source.unread]


def _records_kept(root: Path, source: discover.Source, key: dict[str, str] | None) -> tuple[_Kept, bool]:
    """The repository's records the cache holds for the texts read now, each read back as written (`records.read`):
    one of another text, or that does not read so, is made again; and whether they are every file's and all the cache
    holds, so that it is not written again."""
    held = (cache.load(root, f"{source.member.name}.files.json", key) if key is not None else None) or {}
    kept: _Kept = {}
    for path in _recorded(source) if held else ():
        got = held.get(path)
        if not (isinstance(got, list) and len(got) == 2 and got[0] == records.digest(source.files[path])):
            continue
        if (one := records.read(path, got[1])) is not None:
            kept[path] = (got, one)
    return kept, len(kept) == len(held) == len(_recorded(source))


def _linked(
    root: Path, source: discover.Source, kept: _Kept, key: dict[str, str] | None, whole: bool
) -> tuple[Graph, search.Words]:
    """The repository's graph, linked whole from its records, and its words; kept in the caches where they are used,
    the records only where the cache did not hold them all (`whole`): a commit that touched no Python file writes
    none."""
    name = source.member.name
    held = {path: one for path, (_written, one) in kept.items()}
    facts = {path: one.facts for path, one in held.items()}
    graph = build(source.files, commit=source.commit, unread=source.unread, extracted=facts, config=_config(source))
    words = records.words_of(name, held, graph)
    if key is not None:
        cache.save_graph(root, name, graph)
        cache.save(root, f"{name}.words.json", source.commit, {"files": words.files, "definitions": words.definitions})
    if key is not None and not whole:
        entries = {path: entry for path, (entry, _one) in sorted(kept.items())}
        cache.save(root, f"{name}.files.json", key, entries, compact=True)
    return graph, words


def _cited(
    root: Path, source: discover.Source, graph: Graph, use_cache: bool, previous: Workspace | None
) -> tuple[Citation, ...]:
    """A repository's documents' links to its code: `previous`'s where it read the repository at the same label, which
    holds the documents' text too; else from the cache, or linked again."""
    name = source.member.name
    if previous is not None and name in previous.repos and previous.repos[name].commit == source.commit:
        return previous.docs.get(name, ())
    held = cache.load(root, f"{name}.docs.json", source.commit) if use_cache else None
    if held is not None and isinstance(found := held.get("citations"), list):
        kept = [Citation(*one) for one in found if isinstance(one, list) and _typed(tuple(one), (str, int, str))]
        if len(kept) == len(found):  # a record of another shape is linked again
            return tuple(kept)
    cited = citations(graph, source.docs)
    if use_cache:
        cache.save(root, f"{name}.docs.json", source.commit, {"citations": [astuple(one) for one in cited]})
    return cited


def _history(root: Path, repo: Repo, use_cache: bool) -> tuple[tuple[str, ...], ...]:
    """A repository's history, from the cache where it was read at HEAD's commit (a commit's history never changes),
    else from git; none where git cannot say, which is never kept."""
    head, name = repo.commit.partition("+")[0], f"{repo.name}.history.json"
    held = cache.load(root, name, head) if use_cache else None
    if held is not None and _paths(held.get("commits")):
        return tuple(tuple(one) for one in held["commits"])  # a record of another shape is read again
    found = discover.history(Path(repo.root), head)
    if found is None:
        return ()
    if use_cache:
        cache.save(root, name, head, {"commits": [list(one) for one in found]})
    return found


def _paths(value: object) -> bool:
    """Whether a cached history is a list of commits, each a list of paths."""
    return isinstance(value, list) and all(
        isinstance(one, list) and all(isinstance(path, str) for path in one) for one in value
    )


def _repos(sources: list[discover.Source]) -> tuple[dict[str, Repo], dict[str, list[str]]]:
    """Each repository's record, and the distribution names two or more share (none of them is matched)."""
    repos: dict[str, Repo] = {}
    owners: dict[str, list[str]] = defaultdict(list)
    for source in sources:
        member = source.member
        found = exported(source.pyproject, [*source.files, *source.unread], member.packages)
        dist = dist_name(source.pyproject)
        repos[member.name] = Repo(member.name, str(member.root), source.commit, dist, found.packages, found.library)
        if dist:
            owners[dist].append(member.name)
    return repos, {dist: names for dist, names in owners.items() if len(names) > 1}


def _links(
    root: Path,
    repos: dict[str, Repo],
    graphs: dict[str, Graph],
    texts: dict[str, dict[str, str]],
    unread: dict[str, dict[str, str]],
    held: tuple[Pin, ...],
    use_cache: bool,
) -> tuple[tuple[Link, ...], tuple[Use, ...], tuple[Finding, ...]]:
    """The links, the uses that cross and what could not be followed: each consumer's from the cache where it and every
    repository it depends on were read at the commits they were found at, else built again; the undeclared imports
    always (2 ms)."""
    reached = link.dependencies(held)
    links: set[Link] = set()
    uses: set[Use] = set()
    findings: set[Finding] = set(link.undeclared(repos, graphs, reached))
    for consumer in sorted(reached.keys() & graphs.keys()):
        key = {name: repos[name].commit for name in sorted({consumer, *reached[consumer]} & repos.keys())}
        kept = _kept(cache.load(root, f"{consumer}.links.json", key)) if use_cache else None
        if kept is not None:
            found, used, missed = kept
        else:
            found, used, missed = link.consumer_links(consumer, reached[consumer], repos, graphs, texts, unread)
            if use_cache:
                value = {
                    "links": list(map(astuple, found)),
                    "uses": list(map(astuple, used)),
                    "findings": list(map(astuple, missed)),
                }
                cache.save(root, f"{consumer}.links.json", key, value)
        links.update(found)
        uses.update(used)
        findings.update(missed)
    return tuple(sorted(links)), tuple(sorted(uses)), tuple(sorted(findings))


def _kept(got: dict | None) -> tuple[tuple[Link, ...], tuple[Use, ...], tuple[Finding, ...]] | None:
    """A consumer's cached links, uses and findings, or None where they do not read as this version writes them: a
    cache from before uses were kept holds none, and is linked again."""
    if got is None:
        return None
    try:
        links = tuple(
            Link(one[0], one[1], one[2], one[3], one[4], tuple(one[5]), tuple(one[6])) for one in got["links"]
        )
        uses = tuple(
            Use(one[0], one[1], one[2], one[3], one[4], one[5], one[6], one[7], tuple(one[8]), one[9])
            for one in got["uses"]
            if _listed(one)
        )
        findings = tuple(Finding(*one) for one in got["findings"])
    except KeyError, IndexError, TypeError:
        return None
    # Each field of its type, or the record is built again: a line written as a string broke sorting (round 3).
    typed = all(_typed(astuple(one), (str, str, int, str, str, tuple, tuple)) for one in links)
    typed = typed and len(uses) == len(got["uses"]) and all(map(_a_use, uses))
    typed = typed and all(_typed(astuple(one), (str, str, int, str, str)) for one in findings)
    return (links, uses, findings) if typed else None


#: A use that crosses, as `link` keeps it: each field of its type, its kind one of codegraph's, reaching another
#: repository's code, a definition or a file, or files of two or more.
_USE_FIELDS = (str, str, int, str, str, str, str, str, tuple, bool)
_USE_KINDS = frozenset(get_args(UseKind))


def _listed(one: object) -> bool:
    """Whether a cached use is a list of its fields, its candidates a list: a string read as a tuple is its letters."""
    return isinstance(one, list) and len(one) == len(_USE_FIELDS) and isinstance(one[8], list)


def _a_use(one: Use) -> bool:
    """Whether a cached use is one `link` keeps: each field exactly of its type (a line is no bool, a list of
    candidates holds strings), a kind codegraph writes, and a status that reaches code here."""
    fields = astuple(one)
    exact = len(fields) == len(_USE_FIELDS) and all(type(v) is k for v, k in zip(fields, _USE_FIELDS, strict=True))
    held = one.kind in _USE_KINDS and one.status in ("local", "ambiguous")
    return exact and held and all(type(candidate) is str for candidate in one.candidates)


def _bags(value: object) -> bool:
    """Whether a cached record of words is a bag of positive counts by word, by id: one of another shape broke the
    search built on it (an outside review of 0.3.0, F4). Checked at each read of the cache: 0.04 s for 58,322
    definitions in 20 repositories (measured), and a server that keeps its workspace pays it once."""
    return isinstance(value, dict) and all(
        isinstance(bag, dict) and all(type(count) is int and count > 0 for count in bag.values())
        for bag in value.values()
    )


def _typed(values: tuple, kinds: tuple[type, ...]) -> bool:
    return len(values) == len(kinds) and all(isinstance(value, kind) for value, kind in zip(values, kinds, strict=True))


def _same(previous: Workspace, commits: dict[str, str], skipped: list[Finding]) -> bool:
    """Whether the held workspace is the one read now: every repository at the same commit, and the same folders
    skipped (round 3: a working tree added since changed no commit, and its finding was missing)."""
    held = {one for one in previous.findings if one.kind in ("worktree", "skipped")}
    return {name: repo.commit for name, repo in previous.repos.items()} == commits and held == set(skipped)
