"""A workspace of repositories, opened: each read (`discover`), its graph and words built or taken from the cache
(`cache`), its exports and pins read (`packages`, `manifest`), the links between them found (`link`), and the
search indexes made (`search`), and each repository's documents linked to its code (`docs`). The queries are
`query.py`'s; `Workspace` holds what they read, and the import edges both `query` and `search` follow, made once."""

from __future__ import annotations

import contextlib
import copy
import os
import threading
from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import astuple, dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

from codegraph import FileFacts, Graph, OffPath, Use
from codegraph.model import _NAMING  # the fields of a record that name a file or a definition: from_json's own

from . import cache, discover, link, records, search
from .calls import UseIndex
from .docs import Citation, citations
from .manifest import Requirement, dist_name, pinned, requirements
from .model import Finding, Link, Pin, Repo, repo_of
from .once import Once, _lock_of
from .packages import exported
from .repository import linked

if TYPE_CHECKING:
    from .clones import Clones


class Hop(NamedTuple):
    """One import from a file's side: the file at its other end, the line, the definition the import takes (an id; `""`
    where it takes none, binding a module whole), whether it is one of several files that answer, whether the
    imported file (the hop's `file` in `forward`, its key in `back`) is a package it only runs on the way, and whether
    the import is `missing`, of a name that file binds no way (codegraph 0.5.0): Python runs the file, then raises."""

    file: str
    line: int
    symbol: str
    ambiguous: bool
    ran: bool = False
    missing: bool = False


@dataclass(frozen=True)
class Workspace:
    """The repositories of a workspace as read, with what joins them. `texts` holds each repository's Python files as
    they were read, so a snippet is the indexed text, never a file changed since; `docs`, each repository's documents'
    links to its code (`docs.citations`), never their text, which no index holds; `uses`, the uses of a consumer's code
    that reach another repository's (`link.py`), as codegraph's `Use`, every path under its repository's name;
    `docs_labels`, the label each repository's documents were read at, apart from its code's (`Repo.commit`), so a
    document edited alone is linked again and nothing else is built again (`discover.read`)."""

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
    docs_labels: dict[str, str] = field(default_factory=dict, repr=False)
    #: Each repository as `discover` found it, by name: its folder and what the manifest withholds, exports and carves
    #: out of it, so a read of it at a pinned commit (`discover.read_at`, `query.bump`) reads as the open did.
    members: dict[str, discover.Member] = field(default_factory=dict, repr=False)
    #: Each repository's files listed and never read, with why, by name, as the open passed them to `build`
    #: (`Source.unread`): a pin's next bump builds with them again (`query.bump`), which read them back from the graph
    #: (the simplify pass of 0.5.4).
    unread: dict[str, dict[str, str]] = field(default_factory=dict, repr=False)
    #: Each file's facts that a consumer's build with its dependencies extracted (`link.closure`'s `kept`), by the
    #: file's path under its repository's name and its text as read: held in memory alone, never in a cache, and taken
    #: by the next open (`previous`), so a re-open after an edit extracts again only a file whose text changed (the
    #: read-only audit of 2026-12-23, P2: 1.9 s of a 3.47 s re-open after one edit in adk_review; 27 MiB held for the
    #: 326 files of codegraph's, adk_spec's and adk_review's builds, measured). A file gone, withheld or of another text
    #: now is held no more (`_current`). No part of what the workspace says, so two workspaces that read the same
    #: compare equal whatever each holds.
    facts: dict[tuple[str, str], FileFacts] = field(default_factory=dict, repr=False, compare=False)

    @classmethod
    def open(
        cls, root: str | os.PathLike[str], *, use_cache: bool = True, previous: Workspace | None = None
    ) -> Workspace:
        """The workspace at `root`: every repository in it (and those its manifest names), read now; `previous`
        itself where every repository was read at the same labels as then, so a server asked again pays only for
        reading (the review of 0.3.0: a call reloaded every cache, about 1 s of 1.65 s), its caches that could not be
        written as they stand now (`_restated`); else `previous`'s graph and words of each repository read as then
        (`_built`), and its facts of each file the links' builds read (`facts`)."""
        root = Path(root).resolve()  # a string too (the audit of 0.4.0: AttributeError)
        members, skipped = discover.members(root)
        read = discover.read_all(members)
        sources = [source for source in read if not source.why and (source.files or source.unread)]
        names = {source.member.name for source in sources}
        # Every repository left out is said, one of no Python file too (the read-only audit of 2026-12-23).
        left = [one for one in read if one.member.name not in names]
        skipped += [Finding("skipped", one.member.name, 0, one.why or discover.NO_PYTHON) for one in left]
        skipped += [found for one in read for found in one.findings]
        if previous is not None and _same(previous, sources, skipped):
            return _restated(previous, root, use_cache)
        built = _built(root, sources, use_cache, previous)
        graphs = {name: graph for name, (graph, _) in built.items()}
        words = {name: held for name, (_, held) in built.items()}
        repos, duplicates = _repos(sources)
        dists = {repo.dist: repo.name for repo in repos.values() if repo.dist and repo.dist not in duplicates}
        known = {repo.dist for repo in repos.values() if repo.dist}
        required = {
            one.member.name: requirements(one.pyproject, one.uv_lock, known - {repos[one.member.name].dist})
            for one in sources
        }
        former, renamed = _former(sources, required, known)
        held = tuple(p for name, one in required.items() for p in pinned(name, one, dists | former.get(name, {})))
        texts = {source.member.name: source.files for source in sources}
        unread = {source.member.name: source.unread for source in sources}
        facts = dict(previous.facts) if previous is not None else {}
        links, uses, found = _links(root, repos, graphs, texts, unread, held, use_cache, facts)
        named = tuple(
            Finding("duplicate", dist, 0, f"{', '.join(names)} share it; none is matched")
            for dist, names in sorted(duplicates.items())
        )
        cited = {one.member.name: _cited(root, one, graphs[one.member.name], use_cache, previous) for one in sources}
        leads = _off_path(graphs, links)
        capped = [*_capped(root, graphs, use_cache), *_unwritten(root, use_cache)]
        findings = tuple(sorted({*skipped, *named, *renamed, *found, *leads, *capped}))
        labels = {source.member.name: source.docs_label for source in sources}
        members = {source.member.name: source.member for source in sources}
        facts = _current(facts, texts)
        return cls(
            root,
            repos,
            graphs,
            texts,
            held,
            links,
            findings,
            words,
            cited,
            use_cache,
            uses,
            labels,
            members,
            unread,
            facts,
        )

    @Once
    def tests(self) -> frozenset[str]:
        """The test files, by id, as codegraph's rule tells them."""
        return frozenset(f"{name}/{one.path}" for name, graph in self.graphs.items() for one in graph.files if one.test)

    @Once
    def collected(self) -> frozenset[str]:
        """The test files a runner may collect, by id (`collectable`): one set every answer asks (the simplify pass over
        0.4.0: the rule was applied at seven places)."""
        return frozenset(filter(collectable, self.tests))

    @Once
    def files(self) -> frozenset[str]:
        """Every file's id."""
        return frozenset(f"{name}/{one.path}" for name, graph in self.graphs.items() for one in graph.files)

    @Once
    def definitions(self) -> frozenset[str]:
        """Every definition's id."""
        return frozenset(f"{name}/{one.id}" for name, graph in self.graphs.items() for one in graph.symbols)

    @Once
    def named(self) -> dict[str, tuple[str, ...]]:
        """The definitions by qualified name and by its last part (`search.named`, one rule with one repository's
        search), each name's sorted: one lookup for the names a question spells as code (`query.find`) and a refusal's
        candidates (the simplify pass of 0.3.3: a refusal scanned every definition again)."""
        return search.named(self.definitions)

    @Once
    def forward(self) -> dict[str, list[Hop]]:
        """Each file's imports, inside its repository and across: one list, which `back`, `near` and the queries
        all read (the review of 0.3.0: three versions of it disagreed)."""
        found: dict[str, list[Hop]] = defaultdict(list)
        for importer, line, named, ran, symbol, ambiguous, missing in _imports(self):
            # Each edge keeps the definition the import takes, a package it only runs on the way too, so a narrowed
            # impact judges it by that (the review of 0.3.1, rounds 1 and 2); `ran` marks those packages.
            hops = {file: Hop(file, line, symbol, ambiguous, True) for file in ran} | {
                file: Hop(file, line, symbol, ambiguous, missing=missing) for file in named
            }
            found[importer] += [hops[file] for file in sorted(hops.keys() - {importer})]
        return dict(found)

    @Once
    def back(self) -> dict[str, list[Hop]]:
        """Each file's importers: `forward` read the other way."""
        found: dict[str, list[Hop]] = defaultdict(list)
        for importer, hops in self.forward.items():
            for hop in hops:
                found[hop.file].append(Hop(importer, hop.line, hop.symbol, hop.ambiguous, hop.ran, hop.missing))
        return dict(found)

    @Once
    def near(self) -> dict[str, set[str]]:
        """Each file's neighbours, both ways, for search's one step along the graph: its imports' one list (`forward`,
        each repository's and the links' between them), read both ways by `search.neighbours`, one rule with one
        repository's search (`search.near`)."""
        return search.neighbours((importer, [hop.file for hop in hops]) for importer, hops in self.forward.items())

    def history(self, repo: str) -> tuple[tuple[str, ...], ...]:
        """The Python files each of the repository's last commits changed (`discover.history`), read the first time
        an impact asks, never at `open` (0.08-0.46 s a repository, measured for 0.4.0), and kept while the workspace
        is: a server asked again with nothing changed keeps the workspace (`open`'s `previous`). Read by one thread,
        under the repository's lock, as `Once` makes an index: one asking meanwhile waits for it."""
        with _lock_of(self.__dict__, f"history {repo}"):
            if repo not in self._histories:
                self._histories[repo] = _history(self.root, self.repos[repo], self.use_cache)
            return self._histories[repo]

    @Once
    def _histories(self) -> dict[str, tuple[tuple[str, ...], ...]]:
        return {}

    @Once
    def calls(self) -> UseIndex:
        """Every use of the workspace's code, by workspace ids, both ways (`calls.py`): made at the first question of
        calls or uses that asks, never at `open`, and kept while the workspace is."""
        return UseIndex(self)

    @Once
    def clones(self) -> Clones:
        """Every definition's fingerprints, for the questions of copies and of similar code: from the cache, or made
        at the first such question, which is the only one that pays for them."""
        from .clones import Clones  # imported here: clones.py asks query.py, which imports this module

        return Clones(self)

    @Once
    def file_index(self) -> search.Index:
        return search.Index({key: bag for words in self.words.values() for key, bag in words.files.items()})

    @Once
    def definition_index(self) -> search.Index:
        return search.Index({key: bag for words in self.words.values() for key, bag in words.definitions.items()})


class Opener:
    """The workspace at `root`, opened again at each call and kept between calls, as the MCP server asks it: from many
    threads at once, as each tool runs on a worker thread and Claude Code sends read-only tools in parallel. One open
    runs at a time, with the newest workspace as `previous`, so the newest is the one kept and an older one never
    takes its place. A call that comes while one runs waits for it to end, then shares one more open with every call
    that came meanwhile: an answer is never older than the call, as the open under way may have read a file before an
    edit that came before the call; and that open, given the one before as `previous`, builds only what changed and
    returns it whole where nothing did. Six first calls at once on twelve repositories took 16.2 s and 1.7 GB, each
    opening the workspace (the audit of 0.4.0); a question asked once the workspace is open takes no lock here."""

    def __init__(self, root: str | os.PathLike[str]) -> None:
        self.root = Path(root)
        self._turn = threading.Condition()
        self._held: Workspace | None = None
        self._running: _Open | None = None
        #: The open the calls that came while one runs share, to start when it ends.
        self._next: _Open | None = None

    def __call__(self) -> Workspace:
        with self._turn:
            if self._running is None:
                mine = self._running = _Open()
            else:
                if self._next is None:
                    self._next = _Open()
                mine = self._next
                self._turn.wait_for(lambda: mine.done or self._running is None)
                if mine.done:  # another call that waited with this one opened it
                    return mine.answer()
                self._running, self._next = mine, None
            previous = self._held
        try:
            workspace = Workspace.open(self.root, previous=previous)
        except BaseException as exc:
            self._ended(mine, None, exc)
            raise
        self._ended(mine, workspace, None)
        return workspace

    def _ended(self, mine: _Open, workspace: Workspace | None, error: BaseException | None) -> None:
        """The open done: its workspace kept, the newest, as opens run one at a time; and the calls that wait told."""
        with self._turn:
            if workspace is not None:
                self._held = workspace
            mine.workspace, mine.error, mine.done = workspace, error, True
            self._running = None
            self._turn.notify_all()


@dataclass
class _Open:
    """One open, shared by the calls it answers: its workspace, or its error, which each call that waited for it raises
    a copy of, of its type and message, the error itself its `__cause__`: raised as one object in each thread, it took
    every thread's frames into its one `__traceback__` (review round 3 of 0.4.1). The CLI and the MCP server tell a
    `ValueError` by its type. An error its arguments cannot make again (`copy.copy` calls its type with them) is raised
    as it is."""

    workspace: Workspace | None = None
    error: BaseException | None = None
    done: bool = False

    def answer(self) -> Workspace:
        if self.workspace is not None:
            return self.workspace
        if self.error is None:
            raise RuntimeError("the workspace was not opened")
        mine = self.error
        with contextlib.suppress(Exception):  # where its type takes other arguments than those it keeps, as it is
            mine = copy.copy(self.error)
        if mine is self.error:
            raise mine
        raise mine from self.error


def collectable(test: str) -> bool:
    """Whether a test runner may collect the file as tests: any but `conftest.py` and a package's `__init__.py`, which
    no runner collects. Which other names it collects is the project's setting (pytest's `python_files`:
    pytest-django's `*_tests.py`), so a helper stays listed, as an answer is "at least" (review round 1 of 0.3.3:
    `test*.py` and `*_test.py` alone dropped a project's own tests)."""
    return test.rpartition("/")[2] not in {"conftest.py", "__init__.py"} and test.endswith(".py")


def _imports(workspace: Workspace) -> Iterator[tuple[str, int, set[str], set[str], str, bool, bool]]:
    """Every import that reaches a file (`search.reaching`, the links' imports too), by ids: the files it names
    (`search.files_named`), the packages it only runs on the way, the definition and whether it may go another way,
    by the rules search's step along the graph reads (`search.edges`)."""
    for name, graph in sorted(workspace.graphs.items()):
        for one in search.reaching(graph):
            symbol = f"{name}/{one.symbol}" if one.symbol else ""
            yield (
                f"{name}/{one.path}",
                one.line,
                {f"{name}/{file}" for file in search.files_named(one)},
                {f"{name}/{file}" for file in one.packages},
                symbol,
                one.status == "ambiguous",
                one.status == "missing",
            )
    for one in workspace.links:
        if one.kind == "imports":
            named, ran = search.files_named(one), set(one.packages)
            yield one.source, one.line, named, ran, one.symbol, bool(one.candidates), one.missing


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
    key = cache.records_key() if use_cache and wanted else None
    kept = {source.member.name: _records_kept(root, source, key) for source in wanted}
    work = [(one, path) for one in wanted for path in _recorded(one) if path not in kept[one.member.name][0]]
    fresh = records.made([(path, source.files[path]) for source, path in work])
    for (source, path), one in zip(work, fresh, strict=True):
        kept[source.member.name][0][path] = ([records.digest(source.files[path]), records.written(one)], one)
    for source in wanted:
        held, whole = kept[source.member.name]
        built[source.member.name] = _linked(root, source, held, key if not whole else None, use_cache)
    return built


def _held(
    root: Path, source: discover.Source, use_cache: bool, previous: Workspace | None
) -> tuple[Graph, search.Words] | None:
    """A repository's graph and words as held: `previous`'s own where it read the repository at the same label
    (`_then`), so a re-open after one edit builds only the edited repository and loads nothing else; else the disk
    cache's, the graph and the words both. Measured for 0.3.3 on four repositories of 2,430 files, an edit of one file
    and a re-open: in codegraph, 0.74-0.77 s then 0.46-0.49 s; in adk_spec, 1.20-1.23 s then 0.94-0.95 s, the rest
    building the edited repository again, and its links."""
    name = source.member.name
    if (then := _then(previous, source)) is not None:
        return then.graphs[name], then.words[name]
    if not use_cache or (graph := cache.load_graph(root, name, source.commit)) is None:
        return None
    held = cache.load(root, f"{name}.words.json", source.commit)
    if held is not None and _bags(held.get("files")) and _bags(held.get("definitions")):
        return graph, search.Words(held["files"], held["definitions"])  # a record of another shape is built again
    return None


def _then(previous: Workspace | None, source: discover.Source) -> Workspace | None:
    """`previous`, where it read the repository at the label it is read at now: the key the disk caches trust too
    (HEAD, a hash of the code read, and what the manifest says of it)."""
    name = source.member.name
    held = previous is not None and name in previous.repos and previous.repos[name].commit == source.commit
    return previous if held else None


def _config(source: discover.Source) -> dict[str, str]:
    """The configuration codegraph reads a repository's runs from, as read: every file of its configuration names, at
    any depth (`discover._configuration`: pytest's `pythonpath`, a project's install roots), the top's pyproject.toml as
    the pins and exports read it (`Source.pyproject`). The source's label hashes them all, so a graph is built again
    when one changes (review round 1 of 0.4.0, F3: the top's pyproject.toml and setup.py alone were passed)."""
    return source.config | ({"pyproject.toml": source.pyproject} if source.pyproject is not None else {})


#: A record as the cache holds it, `[digest, written]`, and as read.
_Kept = dict[str, tuple[list, records.Record]]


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
    root: Path, source: discover.Source, kept: _Kept, key: dict[str, str] | None, use_cache: bool
) -> tuple[Graph, search.Words]:
    """The repository's graph, linked whole from its records, and its words; kept in the caches where they are used
    (`use_cache`), the records only under their `key`, None where the cache held them all, so a commit that touched no
    Python file writes none, or where the code that makes them cannot be read (`cache.records_key`). Review round 1 of
    0.4.0, F11: the graph and the words were kept under the records' key too, so where the package's source cannot be
    read (a zipapp) none was kept, where 0.3.3 kept them under `use_cache`."""
    name = source.member.name
    held = {path: one for path, (_written, one) in kept.items()}
    graph, words = linked(name, held, source.files, commit=source.commit, unread=source.unread, config=_config(source))
    if use_cache:
        cache.save_graph(root, name, graph)
        cache.save(root, f"{name}.words.json", source.commit, {"files": words.files, "definitions": words.definitions})
    if key is not None:
        entries = {path: entry for path, (entry, _one) in sorted(kept.items())}
        cache.save(root, f"{name}.files.json", key, entries, compact=True)
    return graph, words


def _cited(
    root: Path, source: discover.Source, graph: Graph, use_cache: bool, previous: Workspace | None
) -> tuple[Citation, ...]:
    """A repository's documents' links to its code: `previous`'s where it read the repository's code and its documents
    at the same labels; else from the cache, kept under both, or linked again."""
    name = source.member.name
    if (then := _then(previous, source)) is not None and then.docs_labels.get(name) == source.docs_label:
        return then.docs.get(name, ())
    key = {"code": source.commit, "docs": source.docs_label}
    held = cache.load(root, f"{name}.docs.json", key) if use_cache else None
    if held is not None:
        try:
            return _CITATIONS(held.get("citations"))
        except records.UnreadError:
            pass  # a record of another shape is linked again
    cited = citations(graph, source.docs)
    if use_cache:
        cache.save(root, f"{name}.docs.json", key, {"citations": [astuple(one) for one in cited]})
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


def _off_path(graphs: Mapping[str, Graph], links: Iterable[Link]) -> list[Finding]:
    """Each repository's imports read as outside that a file of its own would answer, were that file's folder on the
    path (codegraph's `Graph.off_path`), but each a link follows into another repository: one finding a repository,
    counted, the first named, as `unparsed`'s, which every answer about it that follows imports is at least of
    (`query.FOLLOWED`). A lead, never a link: the import stays outside. The principal audit of 2026-12-15, validated:
    with no configuration, `impact` of `src/pkg/mod.py` answered "0 test(s)" and nothing in "At least", and `findings`
    "every import of a workspace repository was followed", where `tests/test_totals.py` imports it. A file's imports of
    one module count once: each name has its own line since codegraph 0.5.6, and an import of three names in brackets
    counted three (its review round 1)."""
    linked = {(one.source, one.line) for one in links if one.kind == "imports"}
    found = []
    for name, graph in sorted(graphs.items()):
        leads: dict[tuple[str, str], OffPath] = {}
        for one in graph.off_path():
            if (f"{name}/{one.path}", one.line) not in linked:
                leads.setdefault((one.path, one.module), one)
        if leads:
            first = next(iter(leads.values()))
            files = first.files[0] + (f" (or {len(first.files) - 1} more)" if len(first.files) > 1 else "")
            said = f"{first.path}:{first.line} {first.module} -> {files}"
            found.append(Finding("off_path", name, 0, f"{len(leads)} {OFF_PATH}, e.g. {said}"))
    return found


#: What an `off_path` finding says its imports are.
OFF_PATH = "import(s) read as outside that a file here would answer were its folder on the path"


def _capped(root: Path, names: Iterable[str], use_cache: bool) -> list[Finding]:
    """A finding for each repository whose caches read at every open are past the reader's cap (`cache.past_cap`): it
    is built again at every open, a cost no answer would say otherwise."""
    if not use_cache:
        return []
    cap = f"past the {cache.LOAD_MAX_BYTES:,} bytes a reader takes: built again at every open"
    return [
        Finding("cache", name, 0, f"{' and '.join(files)} {cap}")
        for name in sorted(names)
        if (files := cache.past_cap(root, name))
    ]


def _unwritten(root: Path, use_cache: bool) -> list[Finding]:
    """A finding where a cache could not be written (`cache.unwritten`), at the cache folder: one an open builds is
    built again at every open, one a question asks for (`cache.ASKED`: a history, copies' fingerprints) when asked
    again (review round 1 of 0.5.5: each was said to be built at every open), a cost no answer would say otherwise.
    One finding for each, the first file named and why, as a folder that cannot be written refuses each file alike."""
    if not use_cache or not (failed := cache.unwritten(root)):
        return []
    found = []
    for asked, when in ((False, "at every open"), (True, "when asked")):
        if names := sorted(name for name in failed if name.endswith(cache.ASKED) == asked):
            more = f" and {len(names) - 1} more" if len(names) > 1 else ""
            said = f"{names[0]}{more} could not be written ({failed[names[0]]}): built again {when}"
            found.append(Finding("cache", cache.folder_of(root).name, 0, said))
    return found


def _restated(previous: Workspace, root: Path, use_cache: bool) -> Workspace:
    """The held workspace, read at the same labels (`_same`), with its caches that could not be written as they stand
    now (`_unwritten`): a history or copies' fingerprints refused at a question since, or a cache written since, said
    as `open` says them (review round 2 of 0.5.5: returned before they were asked, the MCP server, which keeps its
    workspace while nothing changes, never said one, and kept saying one written since). The held workspace itself
    where they are as it says them; else a copy, never the held one changed, as other threads read it: its indexes
    are made again at their first question, a cost paid only where what could not be written changed."""
    folder = cache.folder_of(root).name
    then = [one for one in previous.findings if one.kind == "cache" and one.where == folder]
    now = sorted(_unwritten(root, use_cache))
    if now == then:
        return previous
    kept = (one for one in previous.findings if one not in then)
    return replace(previous, findings=tuple(sorted({*kept, *now})))


def unwritten_since(workspace: Workspace) -> list[Finding]:
    """The caches the workspace's questions could not write since it was opened, as findings its open did not say:
    the command line, which opens once and exits once it answers, says them on stderr after its answer (review round
    2 of 0.5.5: a history refused at an impact, or copies' fingerprints at a question of copies, was said by no open);
    the MCP server's next call says them as its open's findings (`_restated`)."""
    return [one for one in _unwritten(workspace.root, workspace.use_cache) if one not in workspace.findings]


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


def _former(
    sources: list[discover.Source], required: dict[str, tuple[Requirement, ...]], known: set[str]
) -> tuple[dict[str, dict[str, str]], list[Finding]]:
    """Each consumer's requirements on a repository by a name it had, as `pinned` takes them (name: repository): a
    requirement no repository's name names now (`known`), pinned by git, is on the repository that holds the commit and
    whose pyproject.toml declared that name there, as git says (`discover.pyprojects`), never by a folder's name or a
    remote's URL (a local clone, an ssh remote). Two that did are neither, and that is said, as two repositories of one
    name now are. An outside report on 0.4.1: codegraph's distribution became `codegraph-ast`, and adk-spec's pin by
    the old name named no repository."""
    wanted = {
        consumer: {(one.name, one.rev) for one in held if one.kind == "git" and one.name not in known}
        for consumer, held in required.items()
    }
    declared = _declared_at(sources, wanted)
    former: dict[str, dict[str, str]] = defaultdict(dict)
    said: list[Finding] = []
    for consumer, pairs in sorted(wanted.items()):
        owners: dict[str, set[str]] = defaultdict(set)
        for name, rev in pairs:
            owners[name].update(repo for repo, had in declared.items() if repo != consumer and had.get(rev) == name)
        for name, repos in sorted(owners.items()):
            if len(repos) == 1:
                former[consumer][name] = min(repos)
            elif repos:
                revs = ", ".join(sorted(rev for one, rev in pairs if one == name))
                detail = f"{', '.join(sorted(repos))} each declared it at a commit {consumer} pins ({revs})"
                said.append(Finding("duplicate", name, 0, f"{detail}; none is matched"))
    return former, said


def _declared_at(sources: list[discover.Source], wanted: dict[str, set[tuple[str, str]]]) -> dict[str, dict[str, str]]:
    """The distribution name each repository declared at each rev another consumer pins by a name no repository has
    now, where it holds that commit: git is asked only of those, by one call a repository, the repositories at once
    (`discover.pyprojects_of`), as a requirement of another project's repository is asked of every one, and none
    answers."""
    asked = {
        source.member.name: (source.member.root, revs)
        for source in sources
        if (revs := {rev for consumer, pairs in wanted.items() if consumer != source.member.name for _, rev in pairs})
    }
    texts = discover.pyprojects_of(list(asked.values()))
    return {name: {rev: dist_name(text) for rev, text in got.items()} for name, got in zip(asked, texts, strict=True)}


def _links(
    root: Path,
    repos: dict[str, Repo],
    graphs: dict[str, Graph],
    texts: dict[str, dict[str, str]],
    unread: dict[str, dict[str, str]],
    held: tuple[Pin, ...],
    use_cache: bool,
    facts: dict[tuple[str, str], FileFacts],
) -> tuple[tuple[Link, ...], tuple[Use, ...], tuple[Finding, ...]]:
    """The links, the uses that cross and what could not be followed: each consumer's from the cache where it and every
    repository it depends on were read at the commits they were found at, else built again with `facts`
    (`link.closure`'s `kept`), so a file is extracted once for every consumer's build that reads it, and its facts are
    kept for the next open (`Workspace.facts`); the undeclared imports always (2 ms)."""
    reached = link.dependencies(held)
    links: set[Link] = set()
    uses: set[Use] = set()
    findings: set[Finding] = set(link.undeclared(repos, graphs, reached))
    for consumer in sorted(reached.keys() & graphs.keys()):
        key = {name: repos[name].commit for name in sorted({consumer, *reached[consumer]} & repos.keys())}
        kept = _kept(cache.load(root, f"{consumer}.links.json", key), key.keys()) if use_cache else None
        if kept is not None:
            found, used, missed = kept
        else:
            found, used, missed = link.consumer_links(consumer, reached[consumer], repos, graphs, texts, unread, facts)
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


def _current(
    facts: dict[tuple[str, str], FileFacts], texts: Mapping[str, Mapping[str, str]]
) -> dict[tuple[str, str], FileFacts]:
    """The facts a workspace holds for the next open: each file's whose text is the one read now, keyed by that text,
    the workspace's own (`texts`), so a text replaced is never held twice; none of a file gone or withheld, which
    `texts` holds no more, so what is held never grows past the files read."""
    found: dict[tuple[str, str], FileFacts] = {}
    for (path, text), one in facts.items():
        name, _, inner = path.partition("/")
        if (now := texts.get(name, {}).get(inner)) == text:
            found[path, now] = one
    return found


#: How the caches of records are read back (`records.reader`): each field of its type, or the record is made again.
_LINKS = records.reader(tuple[Link, ...])
_USES = records.reader(tuple[Use, ...])
_FINDINGS = records.reader(tuple[Finding, ...])
_CITATIONS = records.reader(tuple[Citation, ...])


def _kept(
    got: dict | None, names: Collection[str]
) -> tuple[tuple[Link, ...], tuple[Use, ...], tuple[Finding, ...]] | None:
    """A consumer's cached links, uses and findings, or None where they do not read as this version writes them, each
    field of its type (a line written as a string broke sorting: round 3; a use's kind written as a list raised: the
    simplify pass over 0.4.0), each use of a shape `link` keeps (`link.may_keep`): a cache from before uses were
    kept holds none, and is linked again; and each id a link or a use holds in a repository of `names`, the consumer
    and those it depends on, its key's (`_named_in`)."""
    if got is None:
        return None
    try:
        found = _LINKS(got.get("links")), _USES(got.get("uses")), _FINDINGS(got.get("findings"))
    except records.UnreadError:
        return None
    held = all(map(link.may_keep, found[1])) and all(_named_in(one, names) for one in (*found[0], *found[1]))
    return found if held else None


def _named_in(one: Link | Use, names: Collection[str]) -> bool:
    """Whether every id a link or a use holds names a repository of `names`. The read-only audit of 2026-12-23, P2: a
    links cache of the right types whose use named a repository outside the workspace was read back, and `impact` given
    a definition raised KeyError (`workspace.graphs[repo]`) at every open."""
    if isinstance(one, Link):
        ids = (one.source, one.target, one.symbol, *one.candidates, *one.packages)
    else:  # each field codegraph's `from_json` reads as naming a file or a definition, a new one among them
        values = [getattr(one, field) for field in _NAMING["uses"]]
        ids = tuple(held for value in values for held in (value if isinstance(value, tuple) else (value,)))
    return all(repo_of(held) in names for held in ids if held)


def _bags(value: object) -> bool:
    """Whether a cached record of words is a bag of positive counts by word, by id: one of another shape broke the
    search built on it (an outside review of 0.3.0, F4). Checked at each read of the cache: 0.04 s for 58,322
    definitions in 20 repositories (measured), and a server that keeps its workspace pays it once."""
    return isinstance(value, dict) and all(map(records._bag, value.values()))


def _same(previous: Workspace, sources: list[discover.Source], skipped: list[Finding]) -> bool:
    """Whether the held workspace is the one read now: every repository at the same labels, its code's and its
    documents', the same folders skipped (round 3: a working tree added since changed no label, and its finding was
    missing), and the same files never read for their names (`discover._unprinted`), which no label holds."""
    held = {one for one in previous.findings if one.kind in ("worktree", "skipped", "unparsed")}
    then = {name: (repo.commit, previous.docs_labels.get(name)) for name, repo in previous.repos.items()}
    return then == {one.member.name: (one.commit, one.docs_label) for one in sources} and held == set(skipped)
