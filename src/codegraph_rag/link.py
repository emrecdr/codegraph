"""The links that cross repositories, by codegraph's own resolution: no resolver of this package's.

Each repository's own graph is built alone, its paths as they are: it answers everything inside the repository. Under
a `<repo>/` prefix a golden case of codegraph's answers otherwise, as a rule looks at the repository's top (a module
that shadows the standard library's); two of 59 did in 0.3.2, library code's own root the other, which 0.4.0's run
path answers alike (85 cases, measured). So the prefix is never used for that.

Each consumer is then built once more, with the library files of every repository it depends on, directly or through
another (the closure: a re-export in one dependency of another's definition is followed only with both), every path
under its repository's name. Of that graph only what crosses is kept: an import the consumer's own graph found
outside the repository that now reaches another repository's file; a class's base in another repository; a test that
imports another repository's file (never one matched by its name alone: `test_models.py` would match any repository's
`models.py`); and a use of the consumer's code (a call, a read, a base, a decorator, an annotation, a module a string
imports) that its own graph found outside the repository or resolved nowhere and that now reaches another repository's
definition or file, kept as codegraph's own `Use`, every path under its repository's name, with its kind, `dispatch`
and candidates: who calls a definition, and what a change to it affects, across repositories. Two repositories that
both answer stay `ambiguous`, never one picked. An import of a package a workspace repository exports, with no
dependency declared, is a finding and never a link: which copy the consumer's environment installs is not known. Pure:
graphs and text in, links out."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from pathlib import PurePosixPath

from codegraph import FileFacts, Graph, Import, Use, build
from codegraph.extract import extract
from codegraph.model import _MAY_NAME_FILE as MAY_NAME_FILE  # the statuses of a record that may reach a file here
from codegraph.model import stem_of
from codegraph.uses import MANAGED  # the methods a `with` runs

from .model import Finding, Link, Pin, Repo, repo_of

#: The commit label of a consumer's graph with its dependencies: never kept, only read for what crosses.
CLOSURE = "workspace-closure"


def dependencies(pins: Sequence[Pin]) -> dict[str, set[str]]:
    """Each consumer's dependencies in the workspace, direct and through others."""
    direct: dict[str, set[str]] = defaultdict(set)
    for pin in pins:
        direct[pin.consumer].add(pin.dependency)
    found: dict[str, set[str]] = {}
    for consumer in sorted(direct):
        reached: set[str] = set()
        todo = [consumer]
        while todo:
            for other in sorted(direct.get(todo.pop(), ())):
                if other not in reached and other != consumer:
                    reached.add(other)
                    todo.append(other)
        found[consumer] = reached
    return found


def crossing(
    repos: Mapping[str, Repo],
    graphs: Mapping[str, Graph],
    texts: Mapping[str, Mapping[str, str]],
    unread: Mapping[str, Mapping[str, str]],
    pins: Sequence[Pin],
) -> tuple[tuple[Link, ...], tuple[Use, ...], tuple[Finding, ...]]:
    """The links and the uses that cross the workspace's repositories, and what could not be followed."""
    reached = dependencies(pins)
    links: set[Link] = set()
    uses: set[Use] = set()
    findings: set[Finding] = set(undeclared(repos, graphs, reached))
    for consumer in sorted(reached.keys() & graphs.keys()):
        found, used, missed = consumer_links(consumer, reached[consumer], repos, graphs, texts, unread)
        links.update(found)
        uses.update(used)
        findings.update(missed)
    return tuple(sorted(links)), tuple(sorted(uses)), tuple(sorted(findings))


def consumer_links(
    consumer: str,
    others: set[str],
    repos: Mapping[str, Repo],
    graphs: Mapping[str, Graph],
    texts: Mapping[str, Mapping[str, str]],
    unread: Mapping[str, Mapping[str, str]],
    kept: dict[tuple[str, str], FileFacts] | None = None,
) -> tuple[tuple[Link, ...], tuple[Use, ...], tuple[Finding, ...]]:
    """What crosses from one consumer to the repositories it depends on (`others`): its own build with their library
    files, so a change elsewhere in the workspace leaves it standing (the review of 0.3.0: an edit anywhere rebuilt
    every consumer's, 3.2 s of a 5.1 s open). `kept` is `closure`'s: the workspace's facts of each file, held across
    opens (`Workspace.facts`), so a re-open extracts again only a file whose text changed."""
    both = closure(consumer, others, repos, texts, unread, kept)
    exported = {package for name in others for package in repos[name].packages}
    links, missed = _harvested(consumer, graphs[consumer], both, exported)
    return tuple(sorted(links)), _crossing_uses(consumer, graphs[consumer], both), tuple(sorted(missed))


def closure(
    consumer: str,
    others: set[str],
    repos: Mapping[str, Repo],
    texts: Mapping[str, Mapping[str, str]],
    unread: Mapping[str, Mapping[str, str]],
    kept: dict[tuple[str, str], FileFacts] | None = None,
) -> Graph:
    """The consumer's graph with the library files of the repositories it depends on (`others`), every path under its
    repository's name, each dependency's package roots on its path (`_installed`): what crosses is read from it here,
    and what a pin's next bump breaks from two of it, the dependency at the pin and as read now (`query.bump`), one
    rule for both. `kept` holds the facts of the files a caller builds again, by path and text, taken where both are the
    same and filled with the rest (`_facts`): a bump's two builds share most files' text (the simplify pass of 0.5.4:
    each extracted every file again), and so do a workspace's builds from one open to the next (`Workspace.facts`, the
    read-only audit of 2026-12-23, P2: a re-open after one edit extracted every file of the edited consumer's build
    again)."""
    sources = {f"{consumer}/{path}": text for path, text in texts[consumer].items()}
    withheld = {f"{consumer}/{path}": why for path, why in unread.get(consumer, {}).items()}
    for name in sorted(others):
        held, never = library_files(texts[name], unread.get(name, {}), repos[name].library)
        sources |= {f"{name}/{path}": text for path, text in held.items()}
        withheld |= {f"{name}/{path}": why for path, why in never.items()}
    facts = None if kept is None else _facts(sources, withheld, kept)
    return build(sources, commit=CLOSURE, unread=withheld, extracted=facts, installed=_installed(others, repos))


def library_files(
    texts: Mapping[str, str], unread: Mapping[str, str], library: Iterable[str]
) -> tuple[dict[str, str], dict[str, str]]:
    """A dependency's library files' texts and those never read, with why, by path in it: what a consumer's graph with
    it holds (`closure`), and what `query.bump` compares at a pin and now, one rule for both."""
    held = set(library)
    return (
        {path: text for path, text in texts.items() if path in held},
        {path: why for path, why in unread.items() if path in held},
    )


def _facts(
    sources: Mapping[str, str], withheld: Mapping[str, str], kept: dict[tuple[str, str], FileFacts]
) -> dict[str, FileFacts]:
    """Each file's facts that `build` reads, as `extract` gives them for its path and text (`build`'s `extracted`): from
    `kept`, else extracted and kept there; none for a file withheld, which `build` never reads."""
    found = {}
    for path, text in sources.items():
        if path not in withheld:
            if (key := (path, text)) not in kept:
                kept[key] = extract(path, text)
            found[path] = kept[key]
    return found


def _installed(others: set[str], repos: Mapping[str, Repo]) -> list[str]:
    """The folder each dependency's packages are imported from, under its repository's name: on the consumer's path,
    as its environment installs them, since codegraph reads an import only from the folders a run puts on its path
    (0.4.0). A package's root is the folder above its name in each of its library files' paths."""
    found: set[str] = set()
    for name in sorted(others):
        packages = set(repos[name].packages)
        for path in repos[name].library:
            parts = PurePosixPath(path).parts
            at = next((depth for depth, part in enumerate(parts) if stem_of(part) in packages), None)
            if at is not None:
                found.add("/".join((name, *parts[:at])))
    return sorted(found)


def _harvested(consumer: str, own: Graph, both: Graph, exported: set[str]) -> tuple[set[Link], set[Finding]]:
    """What crosses in the consumer's graph with its dependencies, checked against its own graph's answers."""
    prefix = f"{consumer}/"
    alone = {(one.path, one.line, one.module, one.name): one.status for one in own.imports}
    links: set[Link] = set()
    missed: set[Finding] = set()
    for one in both.imports:
        if not one.path.startswith(prefix):
            continue
        key = (one.path.removeprefix(prefix), one.line, one.module, one.name)
        if alone.get(key) != "external":
            continue  # the repository's own answer stands
        if link := _crossing_import(consumer, one):
            links.add(link)
        elif one.status in ("external", "unresolved") and _top(one) in exported:
            missed.add(Finding("unresolved", one.path, one.line, f"imports {_written(one)}, which reaches no file"))
    for base in both.inherits:
        if base.symbol.startswith(prefix) and base.target and repo_of(base.target) != consumer:
            links.add(Link("inherits", base.symbol, base.line, base.target))
    for test in both.covers:
        if test.test.startswith(prefix) and repo_of(test.target) != consumer and test.via == "imports":
            links.add(Link("covers", test.test, 0, test.target))
    return links, missed


def _crossing_uses(consumer: str, own: Graph, both: Graph) -> tuple[Use, ...]:
    """The consumer's uses that its own graph found outside the repository or resolved nowhere (or kept none of: a read
    of an object's member it could not resolve is no use there), each as the build with its dependencies resolves it,
    where that reaches another repository: a definition, a file, or files of two or more, which stay `ambiguous`. A use
    its own graph answers here, `local` or `ambiguous`, stands, as an import's does (a copy of a dependency's package
    in the consumer: the build with both may find two answers where Python takes the consumer's own). A call or a
    decorator its own graph found outside, and that the build with its dependencies resolves nowhere, is kept too: it
    went into another repository and past what it reaches there (`ORDER.total()` on a dependency's module object, a
    read of `ORDER` beside it), so it is a call no graph resolves, which `callers` counts and lists as a possible call,
    never one outside the workspace (an outside report on 0.4.1). So is what a `with` runs, `ORDER.__exit__`, of which
    a graph keeps no record where it is outside (codegraph's `link._implied`): one the consumer's own graph lacks is one
    it found so (review round 1 of 0.5.6: the `with` was in no answer about `Lock.__exit__`, nor in what one is at least
    of)."""
    prefix = f"{consumer}/"
    alone: dict[tuple[str, str, int, str, str], set[str]] = defaultdict(set)
    for one in own.uses:
        alone[one.path, one.user, one.line, one.name, one.kind].add(one.status)
    found = []
    for one in both.uses:
        if not one.path.startswith(prefix):
            continue
        own_status = alone.get((one.path.removeprefix(prefix), one.user, one.line, one.name, one.kind), set())
        if not own_status <= _OUTSIDE:
            continue  # the repository's own answer stands
        crosses = any(repo_of(other) != consumer for other in (one.target, one.symbol, *one.candidates) if other)
        outside = own_status == {"external"} or (not own_status and one.name.rpartition(".")[2] in MANAGED)
        if crosses or (_called_nowhere(one) and outside):
            found.append(one)
    return tuple(sorted(found))


def may_keep(one: Use) -> bool:
    """Whether a use is of a shape `_crossing_uses` keeps: one reaching code here, or a call or a decorator no graph
    resolves. The links' cache is read back by this one rule (`workspace._kept`): the read-only audit of 2026-12-23
    found the second shape refused there, so a consumer holding one was linked again at every open (about 1 s of
    adk-spec's, measured), its answers the same."""
    return one.status in MAY_NAME_FILE or _called_nowhere(one)


def _called_nowhere(one: Use) -> bool:
    """Whether a use is a call or a decorator that the graph resolves nowhere."""
    return one.status == "unresolved" and one.kind in _CALLED


#: What a consumer's own graph says of a use it cannot answer: outside the repository, or nowhere.
_OUTSIDE = frozenset({"external", "unresolved"})
#: The kinds of use a call no graph resolves is kept for (`calls.UseIndex.unresolved`): a fixture never crosses.
_CALLED = frozenset({"call", "decorator"})


def _crossing_import(consumer: str, one: Import) -> Link | None:
    if one.status in ("local", "missing") and repo_of(one.target) != consumer:
        return Link("imports", one.path, one.line, one.target, one.symbol, (), one.packages, one.status == "missing")
    if one.status == "ambiguous" and any(repo_of(other) != consumer for other in one.candidates):
        return Link("imports", one.path, one.line, "", "", one.candidates, one.packages)
    return None


def undeclared(
    repos: Mapping[str, Repo], graphs: Mapping[str, Graph], reached: Mapping[str, set[str]]
) -> list[Finding]:
    """A consumer's imports of a package another repository exports, with no dependency declared on it: one finding
    for each pair, at the first such import, with how many there are."""
    exporters: dict[str, set[str]] = defaultdict(set)
    for repo in repos.values():
        for package in repo.packages:
            exporters[package].add(repo.name)
    seen: dict[tuple[str, str], list[Import]] = defaultdict(list)
    for consumer, graph in graphs.items():
        for one in graph.imports:
            if one.status != "external" or one.module.startswith("."):
                continue
            for other in exporters.get(_top(one), ()):
                if other != consumer and other not in reached.get(consumer, set()):
                    seen[(consumer, other)].append(one)
    found = []
    for (consumer, other), imports in sorted(seen.items()):
        first = min(imports, key=lambda one: (one.path, one.line))
        detail = f"imports {_written(first)} ({len(imports)} in all), which {other} exports, with no dependency on it"
        found.append(Finding("undeclared", f"{consumer}/{first.path}", first.line, detail, other))
    return found


def _top(one: Import) -> str:
    return one.module.lstrip(".").split(".")[0] if one.module.lstrip(".") else one.name.split(".")[0]


def _written(one: Import) -> str:
    return f"{one.module}.{one.name}" if one.name and one.module else one.module or one.name
