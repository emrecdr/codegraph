"""Answers as text a person or a model reads, or as JSON: one rendering for the command line and the MCP server.
Every answer stays under `LIMIT` characters, and says what it left out: Claude Code keeps 25,000 tokens of an MCP
tool's output and 30,000 characters of a command's (the owner's choice of 2026-12-08, from the research behind it)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from codegraph.extract import PYTHON

from .calls import Affected, PossibleCall, UseStep, how
from .clones import EXACT_FLOOR, Duplicates, Groups, Lead
from .model import Finding, file_of, name_of, repo_of
from .query import WRITTEN, Callers, CoChange, Connections, Dependent, Edge, Entry, Impact, RepoImpact, Step
from .search import Hit
from .workspace import Workspace

#: The most characters an answer holds.
LIMIT = 24_000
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
#: The label of the calls no graph resolves that are named like a definition asked of: leads, never callers.
#: The tests that call or use the definitions a change reaches: fewer than the tests to run, which are by file.
CALLING_TESTS = "tests that call or use them (the tests to run are by file)"
POSSIBLE = "possible callers: calls that resolve to no definition, named like it (check them)"
#: What a search that found nothing says: word search finds what the code says.
NOTHING = "Nothing found. Try the names the code may use: a function's, a class's, a module's."


def as_json(value: Any) -> str:
    """Any answer as JSON, its records as objects, keys sorted."""
    return json.dumps(value, indent=1, sort_keys=True, default=asdict)


def bounded(text: str) -> str:
    """The text, cut at a line before `LIMIT` characters, with what was cut said. One limit for every answer, so no
    caller can ask for one too small to say it in (an outside review of 0.3.0, F7)."""
    if len(text) <= LIMIT:
        return text
    cut = text.rfind("\n", 0, _ROOM)
    kept = text[: cut if cut > 0 else _ROOM]
    return f"{kept}\n... {len(text) - len(kept):,} more characters left out: ask a narrower question"


def repos(workspace: Workspace) -> str:
    lines = [f"{len(workspace.repos)} repositories in {workspace.root}:"]
    for repo in workspace.repos.values():
        exports = ", ".join(repo.packages) or "nothing another repository can import"
        lines.append(f"- {repo.name} at {repo.commit[:12]}{f' ({repo.dist})' if repo.dist else ''}: exports {exports}")
    lines += ["", "Dependencies between them:"]
    lines += [f"- {pin.consumer} on {pin.dependency}, by {pin.kind} {pin.rev[:12]}".rstrip() for pin in workspace.pins]
    lines += [] if workspace.pins else ["- none declared"]
    lines += ["", f"{len(workspace.links)} links cross repositories; {len(workspace.findings)} findings."]
    return "\n".join(lines)


def dependents(repo: str, found: Sequence[Dependent], undeclared: Sequence[Finding]) -> str:
    lines = [f"{len(found)} repositories depend on {repo}:"]
    for one in found:
        line = f"- {one.repo}, by {one.kind}{f' at {one.rev[:12]}' if one.rev else ''}{_group(one.group)}"
        if one.behind is not None:
            changed = ", ".join(one.changed or ()) or "none"
            line += f"; {repo}'s HEAD is {one.behind} commit(s) past the pin"
            line += f", the pin {one.ahead} past HEAD (not in this checkout)" if one.ahead else ""
            line += f"; library files that differ: {changed}"
        lines.append(line)
    if undeclared:
        lines += ["", "Imported with no dependency declared (never linked):", *(f"- {said(one)}" for one in undeclared)]
    return "\n".join(lines)


def impact(found: Impact) -> str:
    """Every repository's summary and what the answer is at least of first, the files and tests after: `bounded` cuts
    at the end, where a later repository and the "at least" were (an outside audit of 0.3.2: 300 files reached in
    one repository cut both). The tests that name a changed module in a string come last, under their own label, as
    they are read from text, not from the graph, and the documents that name the changed code after them, under
    theirs: what to check, never what the change reaches; and after them, under a heading of their own, the files that
    usually change with the change, as they are read from history."""
    lines = [f"A change to {', '.join(found.changed)}:"]
    lines += [f"Changed definitions: {', '.join(found.symbols)}"] if found.symbols else []
    lines += ["", *(f"{repo.repo}: {repo.reach} ({repo.why}); {_counted(repo, found)}" for repo in found.repos)]
    if found.unknown:
        lines += ["", "At least: what this answer could not follow", *(f"- {said(one)}" for one in found.unknown)]
    for repo in (one for one in found.repos if _listed(one)):
        lines += ["", f"{repo.repo}:", *_by_definition(repo)]
        lines += ["  by file, as imports reach it:"] if found.symbols and (repo.files or repo.tests) else []
        pad = "    " if found.symbols else "  "  # under its heading, beside the answer by definition
        lines += [f"{pad}{one.file}, {one.hops} import(s) away: {_chain(one.via)}" for one in repo.files]
        lines += [f"{pad}test {test}" for test in repo.tests]
        if repo.mentioned:
            lines += ["  named in a string, not imported (check them):", *(f"    {one}" for one in repo.mentioned)]
        if repo.docs:
            lines += [f"  {DOCS}:", *(f"    {one}" for one in repo.docs)]
        if repo.changed_with:
            lines += ["  usually changes with (history, not the graph):", *map(_together, repo.changed_with)]
    return "\n".join(lines)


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
    return f"{counted}; by definition: {by}, {len(repo.possible)} possible caller(s)"


def _listed(repo: RepoImpact) -> bool:
    """Whether a repository's answer lists anything below its counts."""
    by_file = repo.files or repo.tests or repo.mentioned or repo.docs or repo.changed_with
    return bool(by_file or repo.definitions or repo.definition_tests or repo.possible)


def _by_definition(repo: RepoImpact) -> list[str]:
    """A repository's answer by definition, before its answer by file: narrower, so a long answer cut at its end keeps
    it. Its headings say it is the call graph's, never the tests to run: replayed on 223 commits, its tests held 0.09
    to 0.16 fewer of those the change's commits touched than the answer by file's (`impact`)."""
    lines = []
    if repo.definitions:
        lines += ["  by definition, what may run or use a changed one (calls; the files to check are by file):"]
        lines += [f"    {one.definition}, {one.hops} use(s) away: {_uses_chain(one)}" for one in repo.definitions]
    if repo.definition_tests:
        lines += [f"  {CALLING_TESTS}:", *(f"    {one}" for one in repo.definition_tests)]
    if repo.possible:
        lines += [f"  {POSSIBLE}:", *map(_possible, repo.possible)]
    return lines


def callers(found: Callers) -> str:
    """Who calls the subject: the counts and what the answer is at least of first, each caller with its chain after,
    the possible callers last, under their own label: `bounded` cuts at the end, as `impact`'s answer."""
    scope = "and who calls them" if found.transitive else "directly"
    scope += ", tests in" if found.tests else ", tests left out"
    lines = [
        f"Who calls {found.subject}, a {found.kind} ({scope}): {len(found.callers)} caller(s), "
        f"{len(found.possible)} possible"
    ]
    if found.unknown:
        lines += ["", "At least: what this answer could not follow", *(f"- {said(one)}" for one in found.unknown)]
    if found.callers:
        lines += ["", "callers:"]
        lines += [f"  {one.definition}, {one.hops} call(s) away: {_uses_chain(one)}" for one in found.callers]
    if found.possible:
        lines += ["", f"{POSSIBLE}:", *(one.removeprefix("  ") for one in map(_possible, found.possible))]
    return "\n".join(lines)


def _uses_chain(one: Affected) -> str:
    """From the changed or asked definition outward, each user and the use it makes of the one before:
    `a.py::f <- b.py:3 g (as f) <- c.py:9 h (as g)`."""
    return one.via[0].used + "".join(map(_use_step, one.via)) if one.via else ""


def _use_step(step: UseStep) -> str:
    where = _place(step.user, step.line, "")
    used = how(step.kind, step.name, step.used, step.through, step.dispatch)
    return f" <- {where} ({used}){_maybe(step.ambiguous)}"


def _possible(one: PossibleCall) -> str:
    return f"    {_place(one.user, one.line, '')}: {one.name}, may be {one.of}"


def _together(one: CoChange) -> str:
    return f"    {one.file}: in {one.together} of the {one.commits} commits that changed {one.changed}"


def connections(found: Connections) -> str:
    """Each group's count and what the answer is at least of first, every edge after, each group's apart: `bounded`
    cuts at the end, as `impact`'s answer. An edge reads as evidence, `path:line`: the subject's own file is `line N`
    (said once, in the heading), a definition is its file's line and its name."""
    single = found.subject if found.kind == "file" else file_of(found.subject) if found.kind == "definition" else ""
    lines = [f"Connections of {found.subject}, a {found.kind}:"]
    lines += [f"  {group.name}: {len(group.edges)}{_across(group.edges)}" for group in found.groups]
    if found.unknown:
        lines += ["", "At least: what this answer could not follow", *(f"- {said(one)}" for one in found.unknown)]
    for group in (one for one in found.groups if one.edges):
        whose = _ITS_FILE if (group.name, found.kind) == ("imports", "definition") else ""
        lines += ["", f"{group.name}{whose}:"]
        lines += [f"  {_edge(*one, group.outward, found.subject, single)}" for one in _by_import(group.edges)]
    return "\n".join(lines)


def _by_import(edges: Sequence[Edge]) -> list[tuple[Edge, str]]:
    """The edges one line each, but an import taking several names from one file at one line, said once with every
    name it takes (`from .model import File, Graph`: nine lines of codegraph's `__init__.py:8` were one import)."""
    found: dict[tuple[str, str, int, bool, str], tuple[Edge, list[str]]] = {}
    for one in edges:
        found.setdefault((one.here, one.other, one.line, one.ambiguous, one.how), (one, []))[1].append(one.takes)
    return [(one, ", ".join(name_of(taken) for taken in takes if taken)) for one, takes in found.values()]


def path(source: str, target: str, steps: Sequence[Step] | None) -> str:
    if steps is None:
        return f"No chain of imports leads from {source} to {target}."
    if not steps:
        return f"{source} is {target}."
    return "\n".join(_step(step) for step in steps)


def hits(found: Sequence[Hit]) -> str:
    if not found:
        return NOTHING
    lines = []
    for hit in found:
        named = "; ".join(map(name_of, hit.definitions))
        # A file first for the name it defines may match no word: it read "(words: )" (review round 1 of 0.3.3)
        words = f" (words: {', '.join(hit.matched)})" if hit.matched else ""
        lines.append(f"{hit.rank}. {hit.file}{f' - {named}' if named else ''}{words}")
    return "\n".join(lines)


def context(entries: Sequence[Entry], left: int) -> str:
    """Whole snippets under `LIMIT`, the rest counted with those the budget left out: cut at the limit, a snippet was
    cut in two and the line saying what was left out was lost (an outside report's check, reproduced: 52 of 60
    answers at the MCP server's maximums, 42 of them losing that line). A definition longer than an answer alone (a
    table on one line: snippets are cut by lines) keeps its start, said (review round 1 of 0.3.3), and none of it where
    its heading fills the room (review round 2 of 0.3.3: the cut went below zero and kept all but the code's end)."""
    if not entries:
        return NOTHING
    parts: list[str] = []
    size = 0
    for at, entry in enumerate(entries):
        near = f"\nnear: {', '.join(entry.neighbours)}" if entry.neighbours else ""
        near += f"\ntests: {_first(entry.tests, TESTS)}" if entry.tests else ""
        head, code = f"## {entry.definition} ({entry.lines}){near}\n```python\n", entry.code
        cost = len(head) + len(code) + 6  # its closing fence, and the blank line before the next
        if parts and size + cost > _ROOM:
            left += len(entries) - at
            break
        if cost > _ROOM:  # one definition longer than an answer: its start, said
            keep = max(0, _ROOM - _CUT_LINE - len(head))
            code = f"{code[:keep]}\n# ... {len(code) - keep:,} more character(s) of this definition"
        part = f"{head}{code}\n```"
        parts.append(part)
        size += len(part) + 2
    tail = f"\n\n{left} more definition(s) left out for the size budget." if left else ""
    return "\n\n".join(parts) + tail


def duplicates(found: Duplicates) -> str:
    """The roll-up first, each other file or folder by how many of the asked place's definitions it copies, then each
    copy, then what the answer could not read: `bounded` cuts at the end."""
    if not found.compared:
        return f"{found.asked}: no function or class of {EXACT_FLOOR} or more statements of logic to compare."
    lines = [
        f"{found.asked}: {found.compared} definition(s) of {EXACT_FLOOR} or more statements of logic compared; "
        "each copy is a lead to read, never a link."
    ]
    lines += [f"{one.matched} of {one.of} definitions are in {one.place}" for one in found.shares]
    if found.clones:
        lines += ["", "Copies (exact: the same code; renamed: under other names and literals; near: the share of its "]
        lines[-1] += "shape in common), a class's methods folded into it:"
        lines += [f"- {one.definition} ~ {one.other}: {_how(one.how, one.score)}" for one in found.clones]
    else:
        lines += ["", "No copy found."]
    return "\n".join(lines + _at_least(found.unknown))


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


def groups(found: Groups) -> str:
    if not found.groups:
        return "\n".join(["No group of copies found.", *_at_least(found.unknown)])
    lines = [
        f"{len(found.groups)} group(s) of copies, the largest code first (exact: the same code; renamed: under other "
        "names and literals), a class's methods folded into it:"
    ]
    lines += [f"- {one.how}, {one.statements} statement(s): {', '.join(one.members)}" for one in found.groups]
    return "\n".join(lines + _at_least(found.unknown))


def findings(found: Sequence[Finding]) -> str:
    if not found:
        return "No findings: every import of a workspace repository was followed."
    return "\n".join(f"- {one.kind}: {said(one)}" for one in found)


def said(finding: Finding) -> str:
    """A finding in a line: where, at which line, and what."""
    return f"{finding.where}{f':{finding.line}' if finding.line else ''}: {finding.detail}"


def _how(how: str, score: float) -> str:
    return f"near, {score:.2f}" if how == "near" else how


def _at_least(unknown: Sequence[Finding]) -> list[str]:
    return ["", "At least: what this answer could not read", *(f"- {said(one)}" for one in unknown)] if unknown else []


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


def _first(ids: Sequence[str], most: int) -> str:
    """The first `most` ids, and how many more."""
    more = f" ({len(ids) - most} more)" if len(ids) > most else ""
    return ", ".join(ids[:most]) + more


def _step(step: Step) -> str:
    """`a.py:3 takes Order from b.py`, or `a.py:3 imports b.py`, as the step binds a definition or a module."""
    taken = name_of(step.takes)
    did = f"takes {taken} from" if taken else "imports"
    return f"{step.source}:{step.line} {did} {step.target}{_maybe(step.ambiguous)}"


def _across(edges: Sequence[Edge]) -> str:
    """How many of a group's edges cross repositories: those whose ends are in two (a base as written is in none)."""
    count = sum(1 for one in edges if one.how != WRITTEN and repo_of(one.other) != repo_of(one.here))
    return f" ({count} across repositories)" if count else ""


def _edge(edge: Edge, takes: str, outward: bool, subject: str, single: str) -> str:
    """One edge: a group that goes out from the subject's end (`line 3 -> other`), one that comes in from the other's
    (`other.py:3`), naming the subject's end where the subject has several (a folder, a repository's files, a file's
    classes); then the names the import takes, anything more, and whether it is one of several answers."""
    more = f", takes {takes}" if takes else ""
    more += f", {edge.how}" if edge.how else ""
    more += _maybe(edge.ambiguous)
    if outward:
        here = "" if edge.here == subject and not edge.line else _place(edge.here, edge.line, single)
        return f"{here} -> {edge.other}{more}" if here else f"{edge.other}{more}"
    mine = "" if edge.here in (subject, single) else f" -> {_place(edge.here, 0, single)}"
    return f"{_place(edge.other, edge.line, single)}{mine}{more}"


def _place(identifier: str, line: int, single: str) -> str:
    """Where an end is: `path:line`, or `line N` in the subject's own file, a definition's name after it; a
    definition with no line, its id (its name alone in the subject's file)."""
    defined = "::" in identifier and file_of(identifier).endswith(PYTHON)  # a file's name may hold `::` (F6)
    file, name = (file_of(identifier), name_of(identifier)) if defined else (identifier, "")
    if not line:
        return name if name and file == single else identifier
    where = f"line {line}" if file == single else f"{file}:{line}"
    return f"{where} {name}" if name else where


def _maybe(ambiguous: bool) -> str:
    return " (one of several answers)" if ambiguous else ""


def _group(group: str) -> str:
    if group == "lock":
        return " (through another dependency, as its lock pins it)"
    return f" ({group.replace(':', ' ')})" if group else ""
