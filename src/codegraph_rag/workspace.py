"""A workspace of repositories, opened: each read (`discover`), its graph and words built or taken from the cache
(`cache`), its exports and pins read (`packages`, `manifest`), the links between them found (`link`), and the
search indexes made (`search`). The queries are `query.py`'s; `Workspace` holds what they read."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import astuple, dataclass, field
from functools import cached_property
from pathlib import Path

from codegraph import Graph, build

from . import cache, discover, link, search
from .manifest import dist_name, pins
from .model import Finding, Link, Pin, Repo
from .packages import exported


@dataclass(frozen=True)
class Workspace:
    """The repositories of a workspace as read, with what joins them. `texts` holds each repository's Python files as
    they were read, so a snippet is the indexed text, never a file changed since."""

    root: Path
    repos: dict[str, Repo]
    graphs: dict[str, Graph]
    texts: dict[str, dict[str, str]]
    pins: tuple[Pin, ...]
    links: tuple[Link, ...]
    findings: tuple[Finding, ...]
    words: dict[str, search.Words] = field(repr=False)

    @classmethod
    def open(cls, root: Path, *, use_cache: bool = True) -> Workspace:
        """The workspace at `root`: every repository in it (and those its manifest names), read now."""
        root = root.resolve()
        members, skipped = discover.members(root)
        sources = [source for source in discover.read_all(members) if source.files or source.unread]
        graphs = {source.member.name: _graph(root, source, use_cache) for source in sources}
        texts = {source.member.name: source.files for source in sources}
        words = {name: _words(root, name, source, graphs[name], use_cache) for name, source in _named(sources)}
        repos, duplicates = _repos(sources)
        dists = {repo.dist: repo.name for repo in repos.values() if repo.dist and repo.dist not in duplicates}
        held = tuple(p for source in sources for p in pins(source.member.name, source.pyproject, source.uv_lock, dists))
        links, found = _links(root, repos, graphs, texts, sources, held, use_cache)
        named = tuple(
            Finding("duplicate", dist, 0, f"{', '.join(names)} share it; none is matched")
            for dist, names in sorted(duplicates.items())
        )
        return cls(root, repos, graphs, texts, held, links, tuple(sorted({*skipped, *named, *found})), words)

    @cached_property
    def tests(self) -> frozenset[str]:
        """The test files, by id, as codegraph's rule tells them."""
        return frozenset(f"{name}/{one.path}" for name, graph in self.graphs.items() for one in graph.files if one.test)

    @cached_property
    def near(self) -> dict[str, set[str]]:
        """Each file's neighbours, both ways: what it imports (and the files of the definitions it takes), what
        imports it, the tests that import it, across repositories too."""
        found: dict[str, set[str]] = defaultdict(set)
        pairs = [
            (f"{name}/{one.path}", f"{name}/{other}")
            for name, graph in self.graphs.items()
            for one in graph.imports
            if one.local
            for other in {one.target, one.symbol.partition("::")[0]} - {""}
        ]
        pairs += [
            (one.source.partition("::")[0], other.partition("::")[0])
            for one in self.links
            for other in {one.target, one.symbol, *one.candidates} - {""}
        ]
        for first, second in pairs:
            if first != second:
                found[first].add(second)
                found[second].add(first)
        return dict(found)

    @cached_property
    def file_index(self) -> search.Index:
        return search.Index({key: bag for words in self.words.values() for key, bag in words.files.items()})

    @cached_property
    def definition_index(self) -> search.Index:
        return search.Index({key: bag for words in self.words.values() for key, bag in words.definitions.items()})


def _named(sources: list[discover.Source]) -> list[tuple[str, discover.Source]]:
    return [(source.member.name, source) for source in sources]


def _graph(root: Path, source: discover.Source, use_cache: bool) -> Graph:
    name = source.member.name
    if use_cache and (held := cache.load_graph(root, name, source.commit)) is not None:
        return held
    graph = build(source.files, commit=source.commit, unread=source.unread)
    if use_cache:
        cache.save_graph(root, name, graph)
    return graph


def _words(root: Path, name: str, source: discover.Source, graph: Graph, use_cache: bool) -> search.Words:
    if use_cache and (held := cache.load(root, f"{name}.words.json", source.commit)) is not None:
        return search.Words(held["files"], held["definitions"])
    words = search.words_of_repo(name, source.files, graph)
    if use_cache:
        cache.save(root, f"{name}.words.json", source.commit, {"files": words.files, "definitions": words.definitions})
    return words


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
    sources: list[discover.Source],
    held: tuple[Pin, ...],
    use_cache: bool,
) -> tuple[tuple[Link, ...], tuple[Finding, ...]]:
    """The links, from the cache where every repository was read at the commit they were found at."""
    key = {name: repo.commit for name, repo in sorted(repos.items())}
    if use_cache and (got := cache.load(root, "links.json", key)) is not None:
        links = tuple(Link(one[0], one[1], one[2], one[3], one[4], tuple(one[5])) for one in got["links"])
        return links, tuple(Finding(*one) for one in got["findings"])
    unread = {source.member.name: source.unread for source in sources}
    links, findings = link.crossing(repos, graphs, texts, unread, held)
    if use_cache:
        cache.save(
            root, "links.json", key, {"links": list(map(astuple, links)), "findings": list(map(astuple, findings))}
        )
    return links, findings
