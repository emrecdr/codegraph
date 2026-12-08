"""Answers as text a person or a model reads, or as JSON: one rendering for the command line and the MCP server.
Every answer stays under `LIMIT` characters, and says what it left out: Claude Code keeps 25,000 tokens of an MCP
tool's output and 30,000 characters of a command's (the owner's choice of 2026-12-08, from the research behind it)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from .model import Finding, name_of
from .query import Dependent, Entry, Impact, Step
from .search import Hit
from .workspace import Workspace

#: The most characters an answer holds.
LIMIT = 24_000
#: The room an answer's text has: `LIMIT` less room for the line that says what was left out.
_ROOM = LIMIT - 200
#: The room a definition cut to fit an answer keeps for the line that says how much of it was cut, and its fence.
_CUT_LINE = 100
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
    they are read from text, not from the graph."""
    lines = [f"A change to {', '.join(found.changed)}:", ""]
    lines += [
        f"{repo.repo}: {repo.reach} ({repo.why}); {len(repo.files)} file(s), {len(repo.tests)} test(s)"
        + (f", {len(repo.mentioned)} more named in a string" if repo.mentioned else "")
        for repo in found.repos
    ]
    if found.unknown:
        lines += ["", "At least: what this answer could not follow", *(f"- {said(one)}" for one in found.unknown)]
    for repo in (one for one in found.repos if one.files or one.tests or one.mentioned):
        lines += ["", f"{repo.repo}:"]
        lines += [f"  {one.file}, {one.hops} import(s) away: {_chain(one.via)}" for one in repo.files]
        lines += [f"  test {test}" for test in repo.tests]
        if repo.mentioned:
            lines += ["  named in a string, not imported (check them):", *(f"    {one}" for one in repo.mentioned)]
    return "\n".join(lines)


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


def findings(found: Sequence[Finding]) -> str:
    if not found:
        return "No findings: every import of a workspace repository was followed."
    return "\n".join(f"- {one.kind}: {said(one)}" for one in found)


def said(finding: Finding) -> str:
    """A finding in a line: where, at which line, and what."""
    return f"{finding.where}{f':{finding.line}' if finding.line else ''}: {finding.detail}"


def _chain(via: Sequence[Step]) -> str:
    """From the changed file outward, each file imported by the next: `a.py <- b.py:3 <- c.py:9`."""
    if not via:
        return ""
    return via[0].target + "".join(f" <- {step.source}:{step.line}{_maybe(step.ambiguous)}" for step in via)


def _step(step: Step) -> str:
    """`a.py:3 takes Order from b.py`, or `a.py:3 imports b.py`, as the step binds a definition or a module."""
    taken = name_of(step.takes)
    did = f"takes {taken} from" if taken else "imports"
    return f"{step.source}:{step.line} {did} {step.target}{_maybe(step.ambiguous)}"


def _maybe(ambiguous: bool) -> str:
    return " (one of several answers)" if ambiguous else ""


def _group(group: str) -> str:
    if group == "lock":
        return " (through another dependency, as its lock pins it)"
    return f" ({group.replace(':', ' ')})" if group else ""
