"""Answers as text a person or a model reads, or as JSON: one rendering for the command line and the MCP server.
Every answer stays under `LIMIT` characters, and says what it left out: Claude Code keeps 25,000 tokens of an MCP
tool's output and 30,000 characters of a command's (the owner's choice of 2026-12-08, from the research behind it).
What an answer is at least of comes first, and each list is cut on its own (`Page`), the rest counted with how to ask
for it, so a long list never pushes out what comes after it (the audit of 0.4.0); JSON holds every record whole."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, replace
from typing import Any

from codegraph.extract import PYTHON

from .calls import Affected, CountedStep, PossibleCall, how
from .clones import EXACT_FLOOR, Duplicates, Groups, Lead
from .model import Finding, counted, escaped, file_of, name_of, repo_of
from .query import (
    _SOONEST,
    CHANGED,
    CHECKED,
    WRITTEN,
    Break,
    Bump,
    Callees,
    Callers,
    CoChange,
    Connections,
    Dependent,
    DiffImpact,
    Edge,
    Entry,
    Impact,
    PinCheck,
    Reached,
    RepoImpact,
    Step,
    _first,
    _group,
    _nearest,
    _symbol,
)
from .search import Hit
from .workspace import Workspace

#: The most characters an answer holds.
LIMIT = 24_000
#: The most lines each list of an answer shows unless asked otherwise (`Page`); where the answer would pass `LIMIT` so,
#: fewer (`FITS`, `fitted`), as an answer with many lists may: measured, the impact of a change to codegraph's `link`
#: on codegraph, adk-spec and adk-review came to 29,154 characters at 30 lines a list, and `bounded` cut adk-spec's
#: tests and its answer by file whole (the read-only audit of 2026-12-23).
LINES = 30
#: The lines each list shows where the caller asked for no limit, tried in turn until the answer fits under `LIMIT`.
FITS = (LINES, 20, 10, 5)


@dataclass(frozen=True, slots=True)
class Page:
    """Which lines of each list an answer shows, and how: from `offset`, `limit` at most, each list on its own, the
    rest counted with how to ask for it, so no list pushes another out of an answer `bounded` cuts at its end (the
    audit of 0.4.0: `duplicate_groups` cut 189,239 characters on twelve repositories, its not-parsed findings among
    them, and `impact` given definitions cut a repository's tests to run); and `detailed`, each chain whole, where a
    line gives the step that reaches what it lists, which leads to one listed above it (the 462 transitive callers of
    codegraph's `link` took 208,072 characters whole, 56,553 one step each)."""

    limit: int = LINES
    offset: int = 0
    detailed: bool = False


#: Each list's first `LINES`, a step a line: what an answer shows unless asked otherwise.
PAGE = Page()
#: The order `impact` gives its repositories: the one the change is made in, then the soonest it reaches, `unknown`
#: before a pin's as it may be now (`query._soonest`), then by name. By name alone, a consumer on a pin came before the
#: repository the change is made in (the audit of 0.4.0).
_REACHES = (CHANGED, *_SOONEST)
#: The label of the tests to run, said for every repository before any long list: the answer by file's.
TESTS_TO_RUN = "Tests to run (by file: each test that reaches a changed file, by its imports or by its name)"
#: The label of the uses that read a definition asked of as a value: no call, so never callers. A patch's target is
#: one (`mock.patch("a.b.f")`), and no record marks a patch, so the label names each way, never that it may run later
#: (review round 2 of 0.4.1: a patch replaces it). Counted "read as a value": "0 read, not called" read as a count of
#: reads (the read-only audit of 2026-12-23, P2).
VALUES = "read as a value, not called (passed on, kept, compared or patched)"
#: The room an answer's text has: `LIMIT` less room for the line that says what was left out.
_ROOM = LIMIT - 200
#: The room a definition cut to fit an answer keeps for the line that says how much of it was cut, and its fence.
_CUT_LINE = 100
#: The most tests a snippet names; the rest are counted (measured with four: the plan of 0.4.0).
TESTS = 4
#: What a definition's imports say they are: codegraph keeps imports by file.
_ITS_FILE = " (its file's: codegraph keeps imports by file)"
#: The label of the documents an impact lists: they name the change, and may need it too.
DOCS = "documents that name a changed definition or file (check them)"
#: The tests that call or use the definitions a change reaches: fewer than the tests to run, which are by file.
CALLING_TESTS = "tests that call or use them (the tests to run are by file)"
#: The label of the calls no graph resolves that are named like a definition asked of: leads, never callers.
POSSIBLE = "possible callers: calls that resolve to no definition, named like it (check them)"
#: The label of the methods that override a changed one: a call dispatching to it may run one instead, so each is a
#: lead to check, never a user (the principal audit of 2026-12-15, validated; codegraph's `reach.Override`).
OVERRIDES = "overrides of a changed method: a call dispatching to it may run one instead (check each still agrees)"
#: What a search that found nothing says: word search finds what the code says.
NOTHING = "Nothing found. Try the names the code may use: a function's, a class's, a module's."


def as_json(value: Any) -> str:
    """Any answer as JSON, its records as objects, keys sorted."""
    return json.dumps(value, indent=1, sort_keys=True, default=asdict)


def bounded(text: str) -> str:
    """The text, cut at a line before `LIMIT` characters, with what was cut said. One limit for every answer, so no
    caller can ask for one too small to say it in (an outside review of 0.3.0, F7); each list is cut first, on its own
    (`Page`), so this cut is the last resort."""
    if len(text) <= LIMIT:
        return text
    cut = text.rfind("\n", 0, _ROOM)
    kept = text[: cut if cut > 0 else _ROOM]
    left = f"{counted(len(text) - len(kept), 'more character')} left out"
    return f"{kept}\n... {left}: ask a narrower question, or page it (limit, offset)"


def fitted(answer: Callable[[Page], str], limit: int | None = None, offset: int = 0, detailed: bool = False) -> str:
    """An answer paged as asked and cut by `bounded`; where no `limit` is asked, each list's first lines by `FITS`, the
    first count under which the whole answer fits, or the last. `bounded` cuts the end of an answer, where a later
    repository's lists were: lists shorter alike keep every section (the read-only audit of 2026-12-23). The cut is
    said right after the answer's first line, its counts, which `bounded` never cuts, and only where a list held more
    lines than it shows, the text differing from the first size's (review round 2 of 0.5.4: said at the end, `bounded`
    cut it where even the last size did not fit, and it was said whatever the lists held). A limit asked is kept as
    asked, cut by `bounded` alone."""
    if limit is not None:
        return bounded(answer(Page(limit, offset, detailed)))
    first = text = answer(Page(FITS[0], offset, detailed))
    for lines in FITS[1:]:
        if len(text) <= LIMIT:
            break
        if (shorter := answer(Page(lines, offset, detailed))) != first:
            counts, after, rest = shorter.partition("\n")
            text = f"{counts}\nEach list cut to {lines} lines to fit; ask with limit for more.{after}{rest}"
    return bounded(text)


def _paged(lines: Sequence[str], page: Page, indent: str) -> list[str]:
    """A list's lines from `page.offset`, `page.limit` at most, how many it leaves out before them and after said."""
    shown = list(lines[page.offset : page.offset + page.limit])
    before = min(page.offset, len(lines))
    after = len(lines) - before - len(shown)
    head = [f"{indent}... {before} before these (offset {page.offset})"] if before else []
    more = f"+{after} more: ask with offset {page.offset + page.limit}, a larger limit, or a narrower question"
    return head + shown + ([f"{indent}{more}"] if after else [])


def _kept(lines: Sequence[str], page: Page) -> Page:
    """The page of a list that says what an answer is at least of (its findings, or the files a diff does not follow):
    from 0 again where the offset passes its end, so every page of an answer says it, and a long one still pages. One
    offset pages every list, and a second page read "At least: ... / ... 1 before these (offset 40)", the findings
    gone (the principal audit of 2026-12-15, validated)."""
    return page if page.offset < len(lines) else replace(page, offset=0)


def _listed(label: str, lines: Sequence[str], page: Page) -> list[str]:
    """A labelled list of an answer, paged, where it holds anything."""
    return ["", f"{label}:", *_paged(lines, page, "  ")] if lines else []


def repos(workspace: Workspace) -> str:
    lines = [f"{counted(len(workspace.repos), 'repository', 'repositories')} in {workspace.root}:"]
    for repo in workspace.repos.values():
        exports = ", ".join(repo.packages) or "nothing another repository can import"
        lines.append(f"- {repo.name} at {repo.commit[:12]}{f' ({repo.dist})' if repo.dist else ''}: exports {exports}")
    lines += ["", "Dependencies between them:"]
    lines += [f"- {pin.consumer} on {pin.dependency}, by {pin.kind} {pin.rev[:12]}".rstrip() for pin in workspace.pins]
    lines += [] if workspace.pins else ["- none declared"]
    crossing = "crosses" if len(workspace.links) == 1 else "cross"
    links, found = counted(len(workspace.links), "link"), counted(len(workspace.findings), "finding")
    lines += ["", f"{links} {crossing} repositories; {found}."]
    return "\n".join(lines)


def dependents(repo: str, found: Sequence[Dependent], undeclared: Sequence[Finding]) -> str:
    """Who depends on a repository; the imports of it with no dependency declared, what the answer is at least of,
    first, as in every answer."""
    depend = "depends" if len(found) == 1 else "depend"
    lines = [f"{counted(len(found), 'repository', 'repositories')} {depend} on {repo}:"]
    if undeclared:
        lines += ["", "At least: imported with no dependency declared (never linked)"]
        lines += [*(f"- {said(one)}" for one in undeclared), "", "Declared:"]
    for one in found:
        line = f"- {_pinned(one.repo, one.kind, one.rev, one.group)}"
        if one.behind is not None:
            changed = ", ".join(one.changed or ()) or "none"
            line += f"; {repo}'s HEAD is {one.behind} commit(s) past the pin"
            line += f", the pin {one.ahead} past HEAD (not in this checkout)" if one.ahead else ""
            line += f"; library files that differ: {changed}"
        lines.append(line)
    return "\n".join(lines)


def _pinned(repo: str, kind: str, rev: str, group: str) -> str:
    """A pin as `dependents` and `bump` name it: the repository, how it is pinned, at which commit (its short id) and
    in which group (the simplify pass of 0.5.4: each built it)."""
    return f"{repo}, by {kind}{f' at {rev[:12]}' if rev else ''}{_group(group)}"


def impact(found: Impact, page: Page = PAGE) -> str:
    """Every repository's summary and what the answer is at least of first, then every repository's tests to run,
    then each repository's lists, each list cut on its own (`Page`): `bounded` cuts at the end, where a later
    repository and the "at least" were (an outside audit of 0.3.2: 300 files reached in one repository cut both), and
    where the answer by definition, before the answer by file, pushed out a repository's tests to run (the audit of
    0.4.0: a change to codegraph's `words_of` showed none of codegraph's 25), each repository's under its reach, as its
    summary says it. The repository the change is made in comes first, then the soonest the change reaches
    (`_REACHES`). The tests that name a changed module in a string come
    after a repository's answer by file, under their own label, as they are read from text, not from the graph, and the
    documents that name the changed code after them, under theirs: what to check, never what the change reaches; and
    after them, under a heading of their own, the files that usually change with the change, as they are read from
    history. A dispatching use says how many overrides may run instead (`_used`)."""
    repos = sorted(found.repos, key=_soonest)
    lines = [f"A change to {', '.join(found.changed)}:"]
    lines += [f"Changed definitions: {', '.join(found.symbols)}"] if found.symbols else []
    lines += ["", *(f"{repo.repo}: {repo.reach} ({repo.why}); {_counted(repo, found)}" for repo in repos)]
    lines += _at_least(found.unknown, "follow", page)
    if any(repo.tests for repo in repos):
        lines += ["", f"{TESTS_TO_RUN}:"]
        for repo in repos:
            # each with its reach: a pinned consumer's tests run the code its pin holds until the pin is bumped, and
            # stood beside the changed repository's unsaid (the read-only audit of 2026-12-23, P2)
            lines += _section(f"{repo.repo} ({repo.reach})", [f"    {test}" for test in repo.tests], page)
    for repo in repos:
        if body := [*_by_definition(repo, page), *_by_file(repo, page)]:
            lines += ["", f"{repo.repo}:", *body]
    return "\n".join(lines)


def _soonest(repo: RepoImpact) -> tuple[int, str]:
    """Where a repository comes in `impact`'s answer (`_REACHES`)."""
    return (_REACHES.index(repo.reach) if repo.reach in _REACHES else len(_REACHES), repo.repo)


def _by_file(repo: RepoImpact, page: Page) -> list[str]:
    """A repository's answer by file, nearest first, its tests to run said before every repository's lists; and apart,
    what is read from text and from history."""
    files = sorted(repo.files, key=lambda one: (one.hops, one.file))
    lines = _section("by file, as imports reach it", [f"    {_reached(one, page)}" for one in files], page)
    lines += _section("named in a string, not imported (check them)", [f"    {one}" for one in repo.mentioned], page)
    lines += _section(DOCS, [f"    {one}" for one in repo.docs], page)
    history = list(map(_together, repo.changed_with))
    return lines + _section("usually changes with (history, not the graph)", history, page)


def _reached(one: Reached, page: Page) -> str:
    """A file a change reaches: its chain of imports whole where detailed, else the import that reaches it, which
    leads to a file listed above it, at the file's line: `b.py:3, 2 imports away: takes Order from a.py`. The line
    named the file twice, `b.py, 2 import(s) away: a.py <- b.py:3 (takes Order)`, and answers repeated 17-27% of their
    characters (measured: the read-only audit of 2026-12-23, P2)."""
    away = f"{counted(one.hops, 'import')} away"
    if page.detailed or not one.via:
        return f"{one.file}, {away}: {_chain(one.via)}"
    last = one.via[-1]
    return f"{last.source}:{last.line}, {away}: {_took_from(last)}"


def _shown[T](via: Sequence[T], page: Page) -> Sequence[T]:
    """The steps of a chain a line shows: every one where detailed, else the last, which leads to one listed above."""
    return via if page.detailed else via[-1:]


def _section(label: str, lines: list[str], page: Page) -> list[str]:
    """A labelled part of a repository's answer, paged, where it holds anything."""
    return [f"  {label}:", *_paged(lines, page, "    ")] if lines else []


def _counted(repo: RepoImpact, found: Impact) -> str:
    """A repository's counts: the graph's, then those read from text and from history; given changed definitions, the
    answer by definition's last."""
    counted = f"{len(repo.files)} file(s), {len(repo.tests)} test(s)"
    counted += f", {len(repo.mentioned)} more named in a string" if repo.mentioned else ""
    counted += f", {len(repo.docs)} document(s) naming it" if repo.docs else ""
    counted += f", {len(repo.changed_with)} more usually changed with it (history)" if repo.changed_with else ""
    if not found.symbols:
        return counted
    by = f"{len(repo.definitions)} definition(s), {len(repo.definition_tests)} test(s)"
    by += f", {len(repo.possible)} possible caller(s)"
    return f"{counted}; by definition: {by}" + (f", {len(repo.overrides)} override(s)" if repo.overrides else "")


def _by_definition(repo: RepoImpact, page: Page) -> list[str]:
    """A repository's answer by definition, nearest first, before its answer by file: narrower, so a long answer cut
    at its end keeps it. Its headings say it is the call graph's, never the tests to run, as replayed on history
    (`query._by_definition`); the possible callers and the overrides of a changed method last, each under its own
    label, leads never users."""
    near = _nearest(repo.definitions)
    used = [f"    {one.definition}, {counted(one.hops, 'use')} away: {_uses(one, page)}" for one in near]
    label = "by definition, what may run or use a changed one (calls; the files to check are by file)"
    lines = _section(label, used, page)
    lines += _section(CALLING_TESTS, [f"    {one}" for one in repo.definition_tests], page)
    lines += _section(POSSIBLE, [_possible(one, "    ") for one in repo.possible], page)
    overrides = [f"    {_place(one.override, one.line, '')}, overrides {one.changed}" for one in repo.overrides]
    return lines + _section(OVERRIDES, overrides, page)


def callers(found: Callers, page: Page = PAGE) -> str:
    """Who calls the subject: the counts and what the answer is at least of first, then, where the tests were left out
    and only they call it, that (`Callers.test_callers`); each caller after, nearest first, a line each with the call
    that makes it one (its chain whole where detailed); the uses that read it as a value, not called (passed on, kept,
    compared or patched), and the possible callers last, each under its own label; each list cut on its own (`Page`);
    a dispatching call says how many overrides may run instead (`_used`)."""
    scope = _scope(found.transitive, found.max_depth, "and who calls them", found.tests)
    lines = [
        f"Who calls {found.subject}, a {found.kind} ({scope}): {len(found.callers)} caller(s), "
        f"{len(found.possible)} possible, {len(found.values)} read as a value"
    ]
    lines += _at_least(found.unknown, "follow", page)
    if found.test_callers and not found.callers:  # "0 caller(s)" alone read as code nothing runs (`Callers`)
        lines += ["", f"No caller outside the tests, {found.test_callers} in them; ask with tests for theirs."]
    called = [f"  {one.definition}, {counted(one.hops, 'call')} away: {_uses(one, page)}" for one in found.callers]
    lines += _listed("callers, nearest first", called, page)
    lines += _listed(VALUES, [f"  {one.user}: {_last(one)}" for one in found.values], page)
    return "\n".join(lines + _listed(POSSIBLE, [_possible(one, "  ") for one in found.possible], page))


def callees(found: Callees, page: Page = PAGE) -> str:
    """What the subject calls: the count and what the answer is at least of first (the calls no graph resolves in the
    code read, counted, never callees); each callee after, nearest first, a line each with the call that reaches it,
    from a definition listed above it, or each call on the way where detailed; a dispatching call said so, with how
    many overrides may run instead (`_used`)."""
    scope = _scope(found.transitive, found.max_depth, "and what they call", found.tests)
    lines = [f"What {found.subject}, a {found.kind}, calls ({scope}): {len(found.callees)} callee(s)"]
    lines += _at_least(found.unknown, "follow", page)
    called = [f"  {one.definition}, {counted(one.hops, 'call')} away: {_calls(one, page)}" for one in found.callees]
    return "\n".join(lines + _listed("callees, nearest first", called, page))


def _scope(transitive: bool, depth: int | None, on: str, tests: bool) -> str:
    """How far an answer of calls walked, and whether through the tests."""
    scope = (f"{on}, up to {counted(depth, 'call')} away" if depth else on) if transitive else "directly"
    return scope + (", tests in" if tests else ", tests left out")


def _uses(one: Affected, page: Page) -> str:
    """A caller's or a user's chain whole where detailed, else its last step, which leads to one listed above it."""
    return _uses_chain(one) if page.detailed or not one.via else _last(one.via[-1])


def _last(step: CountedStep) -> str:
    """A step on a line that names its user already: where in it, then what it uses, `line 3 -> b.py::f (as f)`. The
    user's path and name said again took half of each line (the 462 callers of `link` took 123,000 characters so,
    against the audit's 56,553 for a line each: the audit of 0.4.0). The line comes first, from the user to what it
    uses, as `connections` writes an edge going out: after what it uses, `link.py::link <- line 56`, it read as that
    definition's line, where it was its caller's (the read-only audit of 2026-12-23); as long, and true of a read, a
    base or a fixture's request as of a call."""
    return f"line {step.line} -> {step.used} {_used(step)}"


def _calls(one: Affected, page: Page) -> str:
    """A callee's calls from the subject down, each where it is written: every one where detailed, else the last,
    whose user is listed above it: `a.py:3 f (as g) -> b.py:9 g (as h)`."""
    return " -> ".join(map(_call, _shown(one.via, page)))


def _uses_chain(one: Affected) -> str:
    """From the changed or asked definition outward, each user and the use it makes of the one before:
    `a.py::f <- b.py:3 g (as f) <- c.py:9 h (as g)`."""
    return one.via[0].used + "".join(f" <- {_call(step)}" for step in one.via) if one.via else ""


def _call(step: CountedStep) -> str:
    """A use where it is written, and how: `b.py:3 g (as f)`."""
    return f"{_place(step.user, step.line, '')} {_used(step)}"


def _used(step: CountedStep) -> str:
    """How a step uses what it reaches, and whether that is one of several answers: `(as f)`; where it dispatches, how
    many overrides may run instead, as the step counts them (`CountedStep.instead`; the read-only audit of 2026-12-23,
    P2)."""
    return f"({how(step.kind, step.name, step.used, step.through, step.instead)}){_maybe(step.ambiguous)}"


def _possible(one: PossibleCall, indent: str) -> str:
    return f"{indent}{_place(one.user, one.line, '')}: {one.name}, may be {one.of}"


def _together(one: CoChange) -> str:
    return f"    {one.file}: in {one.together} of the {one.commits} commits that changed {one.changed}"


def connections(found: Connections, page: Page = PAGE) -> str:
    """Each group's count and what the answer is at least of first, every edge after, each group's apart and cut on
    its own (`Page`): `bounded` cuts at the end, as `impact`'s answer. An edge reads as evidence, `path:line`: the
    subject's own file is `line N` (said once, in the heading), a definition is its file's line and its name."""
    single = found.subject if found.kind == "file" else file_of(found.subject) if found.kind == "definition" else ""
    lines = [f"Connections of {found.subject}, a {found.kind}:"]
    lines += [f"  {group.name}: {len(group.edges)}{_across(group.edges)}" for group in found.groups]
    lines += _at_least(found.unknown, "follow", page)
    for group in (one for one in found.groups if one.edges):
        whose = _ITS_FILE if (group.name, found.kind) == ("imports", "definition") else ""
        edges = [f"  {_edge(one, group.outward, found.subject, single)}" for one in _by_import(group.edges)]
        lines += _listed(f"{group.name}{whose}", edges, page)
    return "\n".join(lines)


@dataclass(slots=True)
class _Said:
    """Edges said on one line: the first, the last one's line, and the names they take."""

    edge: Edge
    last: int
    takes: list[str]


def _by_import(edges: Sequence[Edge]) -> list[_Said]:
    """The edges one line each, but an import taking several names from one file, said once with every name it takes
    (`from .model import File, Graph`: nine lines of codegraph's `__init__.py:8` were one import), those on lines that
    follow each other too: a name has its own line since codegraph 0.5.6, and an import of twelve names in brackets was
    twelve lines (its review round 1)."""
    found: list[_Said] = []
    latest: dict[tuple[str, str, bool, str], _Said] = {}
    for one in edges:
        key = (one.here, one.other, one.ambiguous, one.how)
        held = latest.get(key)
        if held is not None and (one.line == held.last or (one.takes and held.takes and one.line == held.last + 1)):
            held.last = one.line
        else:
            held = latest[key] = _Said(one, one.line, [])
            found.append(held)
        held.takes += [one.takes] if one.takes else []
    return found


def path(source: str, target: str, steps: Sequence[Step] | None) -> str:
    if steps is None:
        return f"No chain of imports leads from {source} to {target}."
    if not steps:
        return f"{source} is {target}."
    return "\n".join(_step(step) for step in steps)


def none_read(workspace: Workspace) -> str:
    """Why a workspace holds no repository, in one wording for every answer and the command line (the simplify pass of
    0.5.4: each made the choice): each one left out, which its findings say, a repository of no Python file among them,
    which git holds; else no git repository below its folder (the read-only audit of 2026-12-23: such a repository,
    alone, read as no git repository at all)."""
    if workspace.findings:
        return f"no repository was read below {workspace.root}; its findings say what was left out"
    return f"no repository was read, as there are no git repositories below {workspace.root}"


def _nothing(workspace: Workspace | None) -> str:
    """What a search that found nothing says: on a workspace of no repository, why none was read (`none_read`); advice
    to try other words was false there (the read-only audit of 2026-12-23)."""
    if workspace is None or workspace.repos:
        return NOTHING
    return f"Nothing found: {none_read(workspace)}."


def hits(found: Sequence[Hit], workspace: Workspace | None = None) -> str:
    """The files and definitions a search found, best first, each definition at its first line where `workspace` is
    given (`_at_first`); where none, why (`_nothing`)."""
    if not found:
        return _nothing(workspace)
    lines = []
    for hit in found:
        named = "; ".join(_at_first(one, workspace) for one in hit.definitions)
        # A file first for the name it defines may match no word: it read "(words: )" (review round 1 of 0.3.3)
        words = f" (words: {', '.join(hit.matched)})" if hit.matched else ""
        lines.append(f"{hit.rank}. {hit.file}{f' - {named}' if named else ''}{words}")
    return "\n".join(lines)


def _at_first(identifier: str, workspace: Workspace | None) -> str:
    """A hit's definition by its name and, where the workspace holds it, its first line (its first decorator's, as
    codegraph's `Symbol.first`): `Workspace.open:<line>`. With no line, each took a read of its file to find (the
    read-only audit of 2026-12-23, P2)."""
    held = _symbol(workspace, identifier) if workspace is not None else None
    return f"{name_of(identifier)}:{held.first}" if held is not None else name_of(identifier)


def context(entries: Sequence[Entry], left: int, workspace: Workspace | None = None) -> str:
    """Whole snippets under `LIMIT`, the rest counted with those the budget left out: cut at the limit, a snippet was
    cut in two and the line saying what was left out was lost (an outside report's check, reproduced: 52 of 60
    answers at the MCP server's maximums, 42 of them losing that line). A definition longer than an answer alone (a
    table on one line: snippets are cut by lines) keeps its start, said (review round 1 of 0.3.3), and none of it where
    its heading fills the room (review round 2 of 0.3.3: the cut went below zero and kept all but the code's end).
    A file's neighbours and tests are said at its first snippet, and a heading gives its lines by number (`_lines`):
    said at each snippet of a file, with its path again in each heading's lines, answers repeated 17-27% of their
    characters (measured: the read-only audit of 2026-12-23, P2). Where none, why (`_nothing`)."""
    if not entries:
        return _nothing(workspace)
    parts: list[str] = []
    size = 0
    said: set[str] = set()  # the files whose neighbours and tests a snippet said
    for at, entry in enumerate(entries):
        file, near = file_of(entry.definition), ""
        if file not in said:
            near += f"\nnear: {', '.join(entry.neighbours)}" if entry.neighbours else ""
            near += f"\ntests: {_first(entry.tests, TESTS)}" if entry.tests else ""
        head, code = f"## {entry.definition} ({_lines(entry.lines.rpartition(':')[2])}){near}\n```python\n", entry.code
        cost = len(head) + len(code) + 6  # its closing fence, and the blank line before the next
        if parts and size + cost > _ROOM:
            left += len(entries) - at
            break
        if cost > _ROOM:  # one definition longer than an answer: its start, said
            keep = max(0, _ROOM - _CUT_LINE - len(head))
            code = f"{code[:keep]}\n# ... {len(code) - keep:,} more character(s) of this definition"
        part = f"{head}{code}\n```"
        parts.append(part)
        said.add(file)
        size += len(part) + 2
    tail = f"\n\n{left} more definition(s) left out for the size budget." if left else ""
    return "\n\n".join(parts) + tail


def _lines(span: str) -> str:
    """A snippet's lines by number, its id naming its file already: `lines 3-9`, or `line 5` for one."""
    first, _, last = span.partition("-")
    return f"line {first}" if first == last else f"lines {span}"


def duplicates(found: Duplicates, page: Page = PAGE) -> str:
    """What the answer could not read first, then the roll-up, each other file or folder by how many of the asked
    place's definitions it copies, then each copy, each list cut on its own (`Page`): said last, `bounded` cut the
    files not parsed (the audit of 0.4.0)."""
    if not found.compared:
        said = f"{found.asked}: no function or class of {EXACT_FLOOR} or more statements of logic to compare."
        return "\n".join([said, *_at_least(found.unknown, "read", page)])
    lines = [
        f"{found.asked}: {found.compared} definition(s) of {EXACT_FLOOR} or more statements of logic compared; "
        "each copy is a lead to read, never a link."
    ]
    lines += _at_least(found.unknown, "read", page)
    shares = [
        f"{one.matched} of {counted(one.of, 'definition')} {'is' if one.matched == 1 else 'are'} in {one.place}"
        for one in found.shares
    ]
    lines += ["", *_paged(shares, page, "")] if shares else []
    if not found.clones:
        return "\n".join([*lines, "", "No copy found."])
    lines += ["", "Copies (exact: the same code; renamed: under other names and literals; near: the share of its "]
    lines[-1] += "shape in common), a class's methods folded into it:"
    copies = [f"- {one.definition} ~ {one.other}: {_how(one.how, one.score)}" for one in found.clones]
    return "\n".join(lines + _paged(copies, page, ""))


def similar(asked: str, leads: Sequence[Lead]) -> str:
    if not leads:
        return f"Leads like {asked}: none found. Its name, docstring and imports match no other definition's."
    lines = [
        f"Leads like {asked}, best first: the words of names and docstrings, fused with the imports both use; "
        "leads to read, never links."
    ]
    lines += [
        f"{one.rank}. {one.definition} (score {one.score:.4f}: words {one.words:.2f}, imports {one.imports:.2f})"
        for one in leads
    ]
    return "\n".join(lines)


def groups(found: Groups, page: Page = PAGE) -> str:
    """The count and what the answer could not read first, then each group, cut on its own (`Page`): said last,
    `bounded` cut the files not parsed with 164,257 characters of groups on four repositories (the audit of 0.4.0)."""
    where = f" with a member in {found.within}" if found.within else ""
    if not found.groups:
        return "\n".join([f"No group of copies found{where}.", *_at_least(found.unknown, "read", page)])
    lines = [
        f"{len(found.groups)} group(s) of copies{where}, the largest code first (exact: the same code; renamed: under "
        "other names and literals), a class's methods folded into it:"
    ]
    lines += _at_least(found.unknown, "read", page)
    members = [f"- {one.how}, {one.statements} statement(s): {', '.join(one.members)}" for one in found.groups]
    return "\n".join([*lines, *([""] if found.unknown else []), *_paged(members, page, "")])


def findings(workspace: Workspace) -> str:
    """What could not be followed; on a workspace of no repository, that none was read, never that every import was
    followed (the audit of 0.4.0), and what was left out, where anything was: said as "No findings" whatever the
    findings, a folder that may not be searched, the workspace's one repository, was hidden again (the principal audit
    of 2026-12-15's fix of such folders, probed)."""
    listed = [f"- {one.kind}: {said(one)}" for one in workspace.findings]
    if workspace.repos:
        return "\n".join(listed) or "No findings: every import of a workspace repository was followed."
    why = none_read(workspace)  # why none was read, then the findings it names
    return "\n".join([f"{why[:1].upper()}{why[1:]}:", *listed]) if listed else f"No findings: {why}."


def said(finding: Finding) -> str:
    """A finding in a line: where, at which line, and what."""
    return f"{finding.where}{f':{finding.line}' if finding.line else ''}: {finding.detail}"


def _how(how: str, score: float) -> str:
    return f"near, {score:.2f}" if how == "near" else how


def _at_least(unknown: Sequence[Finding], verb: str, page: Page) -> list[str]:
    """What an answer is "at least" of, under its heading, where there is any: what it could not `verb`; first in
    every answer, after its counts, and cut on its own (`Page`), so its own length never pushes out the answer, and
    shown on every page (`_kept`)."""
    if not unknown:
        return []
    lines = [f"- {said(one)}" for one in unknown]
    return ["", f"At least: what this answer could not {verb}", *_paged(lines, _kept(lines, page), "")]


def _chain(via: Sequence[Step]) -> str:
    """From the changed file outward, each file imported by the next and the definition it takes there, where it takes
    one: `a.py <- b.py:3 (takes Order) <- c.py:9` (the plan of 0.4.0: `Step.takes` was kept and never printed, so
    which definition each file takes was an `import_path` call each)."""
    if not via:
        return ""
    return via[0].target + "".join(
        f" <- {step.source}:{step.line}{_took(step.takes)}{_maybe(step.ambiguous)}" for step in via
    )


def _took(takes: str) -> str:
    return f" (takes {name_of(takes)})" if takes else ""


def _step(step: Step) -> str:
    """`a.py:3 takes Order from b.py`, or `a.py:3 imports b.py`, as the step binds a definition or a module."""
    return f"{step.source}:{step.line} {_took_from(step)}"


def _took_from(step: Step) -> str:
    """What an import does, after where it is: `takes Order from b.py`, or `imports b.py`."""
    taken = name_of(step.takes)
    did = f"takes {taken} from" if taken else "imports"
    return f"{did} {step.target}{_maybe(step.ambiguous)}"


def _across(edges: Sequence[Edge]) -> str:
    """How many of a group's edges cross repositories: those whose ends are in two (a base as written is in none)."""
    count = sum(1 for one in edges if one.how != WRITTEN and repo_of(one.other) != repo_of(one.here))
    return f" ({count} across repositories)" if count else ""


def _edge(said: _Said, outward: bool, subject: str, single: str) -> str:
    """One edge: a group that goes out from the subject's end (`line 3 -> other`), one that comes in from the other's
    (`other.py:3`), naming the subject's end where the subject has several (a folder, a repository's files, a file's
    classes); then the names the import takes, anything more, and whether it is one of several answers."""
    edge = said.edge
    more = f", takes {', '.join(map(name_of, said.takes))}" if said.takes else ""
    more += f", {edge.how}" if edge.how else ""
    more += _maybe(edge.ambiguous)
    if outward:
        here = "" if edge.here == subject and not edge.line else _place(edge.here, edge.line, single, said.last)
        return f"{here} -> {edge.other}{more}" if here else f"{edge.other}{more}"
    mine = "" if edge.here in (subject, single) else f" -> {_place(edge.here, 0, single)}"
    return f"{_place(edge.other, edge.line, single, said.last)}{mine}{more}"


def _place(identifier: str, line: int, single: str, last: int = 0) -> str:
    """Where an end is: `path:line`, or `line N` in the subject's own file, a definition's name after it, to its `last`
    line where that is another (`path:2-13`, `lines 2-13`); a definition with no line, its id (its name alone in the
    subject's file)."""
    defined = "::" in identifier and file_of(identifier).endswith(PYTHON)  # a file's name may hold `::` (F6)
    file, name = (file_of(identifier), name_of(identifier)) if defined else (identifier, "")
    if not line:
        return name if name and file == single else identifier
    lines = f"{line}-{last}" if last > line else f"{line}"
    where = f"line{'s' if last > line else ''} {lines}" if file == single else f"{file}:{lines}"
    return f"{where} {name}" if name else where


def _maybe(ambiguous: bool) -> str:
    return " (one of several answers)" if ambiguous else ""


def diff(found: DiffImpact, page: Page = PAGE) -> str:
    """A diff's answer (`query.impact_of_diff`): what it compared; the files it does not follow first, as the answer is
    at least of them, on every page (`_kept`), then those followed whole, each with why, and the definitions that
    narrow the rest, each list paged on its own (`Page`); then `impact`'s own answer, paged alike. Each path git's
    diff names, and the name a renamed file had, is written escaped (`escaped`): git lists a name `discover` never
    reads, one an answer cannot print as it is (an outside report on 0.4.1; not UTF-8, it stopped the MCP server),
    which JSON escapes itself."""
    against = f"{found.base[:12]}..{found.head[:12]}" if found.head else f"the working tree against {found.base[:12]}"
    lines = [f"The diff of {found.repo}: {against}, {len(found.files)} file(s) changed."]
    left = [f"  {escaped(one.file)} ({one.left})" for one in found.files if one.left]
    lines += _listed("Not followed", left, _kept(left, page))
    whole = [f"  {escaped(one.file)} ({escaped(one.whole)})" for one in found.files if one.whole]
    lines += _listed("Followed whole", whole, page)
    given = [f"  {name}" for one in found.files if not (one.left or one.whole) for name in one.definitions]
    lines += _listed("By definition", given, page)
    if found.impact is None:
        return "\n".join([*lines, "", "Nothing to follow: no Python file the graph holds changes a line of code."])
    return "\n".join([*lines, "", impact(found.impact, page)])


#: The label of the records a pin's next bump may break: leads, never breaks.
BUMP_LEADS = "may break (leads: a candidate gone, or a call no graph resolves; check them)"


def bump(found: Bump, page: Page = PAGE) -> str:
    """What the next pin bump breaks in a consumer: the counts and each pin's line first, with what was compared or why
    it was not, then what the answer is at least of, then each checked pin's breaks and, apart, the records it may
    break, under their own label, each list cut on its own (`Page`)."""
    checked = [one for one in found.pins if one.checked == CHECKED]
    breaks = sum(len(one.breaks) for one in found.pins)
    leads = sum(len(one.leads) for one in found.pins)
    lines = [
        f"What the next pin bump breaks in {found.consumer}: {len(found.pins)} pin(s), {len(checked)} checked, "
        f"{breaks} break(s), {leads} lead(s)"
    ]
    lines += [f"- {_pin_check(one)}" for one in found.pins] or [f"- {found.consumer} pins no workspace repository"]
    lines += _at_least(found.unknown, "read", page)
    for one in checked:
        at = f"{one.pin.dependency} at {one.commit[:12]}"
        lines += _listed(f"Breaks on the next bump of {at}", [f"  {_break(each)}" for each in one.breaks], page)
        lines += _listed(f"{at}, {BUMP_LEADS}", [f"  {_break(each)}" for each in one.leads], page)
    return "\n".join(lines)


def _pin_check(one: PinCheck) -> str:
    """A pin's line: the dependency, how it is pinned, and what its check found, or why there was none."""
    pin = one.pin
    head = _pinned(pin.dependency, pin.kind, pin.rev, pin.group)
    if one.checked != CHECKED:
        return f"{head}: {one.checked} ({one.why})"
    counted = f"{len(one.breaks)} break(s), {len(one.leads)} lead(s)" if one.breaks or one.leads else "no break found"
    return f"{head}: {counted}; {one.why}"


def _break(one: Break) -> str:
    """A record a bump breaks, as evidence: `path:line`, the name as written, and what breaks it."""
    return f"{one.file}:{one.line} {one.name}: {one.detail}"
