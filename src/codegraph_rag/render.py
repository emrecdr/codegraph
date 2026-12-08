"""Answers as text a person or a model reads, or as JSON: one rendering for the command line and the MCP server.
Every answer stays under `LIMIT` characters, and says what it left out: Claude Code keeps 25,000 tokens of an MCP
tool's output and 30,000 characters of a command's (the owner's choice of 2026-12-08, from the research behind it)."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, is_dataclass
from typing import Any

from .model import Finding
from .query import Dependent, Entry, Impact, Step
from .search import Hit
from .workspace import Workspace

#: The most characters an answer holds.
LIMIT = 24_000


def as_json(value: Any) -> str:
    """Any answer as JSON, its records as objects, keys sorted."""
    return json.dumps(_plain(value), indent=1, sort_keys=True)


def bounded(text: str, limit: int = LIMIT) -> str:
    """The text, cut at a line before `limit` characters, with what was cut said."""
    if len(text) <= limit:
        return text
    cut = text.rfind("\n", 0, limit - 200)
    kept = text[: cut if cut > 0 else limit - 200]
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


def dependents(repo: str, found: Sequence[Dependent], undeclared: Sequence[str]) -> str:
    lines = [f"{len(found)} repositories depend on {repo}:"]
    for one in found:
        line = f"- {one.repo}, by {one.kind}{f' at {one.rev[:12]}' if one.rev else ''}{_group(one.group)}"
        if one.behind is not None:
            changed = ", ".join(one.changed or ()) or "none"
            line += f"; {repo}'s HEAD is {one.behind} commit(s) past the pin; library files changed since: {changed}"
        lines.append(line)
    if undeclared:
        lines += ["", "Imported with no dependency declared (never linked):", *(f"- {one}" for one in undeclared)]
    return "\n".join(lines)


def impact(found: Impact) -> str:
    lines = [f"A change to {', '.join(found.changed)}:"]
    for repo in found.repos:
        lines += ["", f"{repo.repo}: {repo.reach} ({repo.why}); {len(repo.files)} file(s), {len(repo.tests)} test(s)"]
        lines += [f"  {one.file}, {one.hops} import(s) away: {_chain(one.via)}" for one in repo.files]
        lines += [f"  test {test}" for test in repo.tests]
    if found.unknown:
        lines += ["", "At least: what this answer could not follow", *(f"- {one}" for one in found.unknown)]
    return "\n".join(lines)


def path(source: str, target: str, steps: Sequence[Step] | None) -> str:
    if steps is None:
        return f"No chain of imports leads from {source} to {target}."
    if not steps:
        return f"{source} is {target}."
    return "\n".join(_step(step) for step in steps)


def hits(found: Sequence[Hit]) -> str:
    if not found:
        return "Nothing found. Try the names the code may use: a function's, a class's, a module's."
    lines = []
    for hit in found:
        named = "; ".join(one.partition("::")[2] for one in hit.definitions)
        lines.append(f"{hit.rank}. {hit.file}{f' - {named}' if named else ''} (words: {', '.join(hit.matched)})")
    return "\n".join(lines)


def context(entries: Sequence[Entry], left: int) -> str:
    if not entries:
        return "Nothing found. Try the names the code may use: a function's, a class's, a module's."
    parts = []
    for entry in entries:
        near = f"\nnear: {', '.join(entry.neighbours)}" if entry.neighbours else ""
        parts.append(f"## {entry.definition} ({entry.lines}){near}\n```python\n{entry.code}\n```")
    tail = f"\n\n{left} more definition(s) left out for the size budget." if left else ""
    return "\n\n".join(parts) + tail


def findings(found: Sequence[Finding]) -> str:
    if not found:
        return "No findings: every import of a workspace repository was followed."
    return "\n".join(f"- {one.kind}: {one.where}{f':{one.line}' if one.line else ''}: {one.detail}" for one in found)


def _chain(via: Sequence[Step]) -> str:
    """From the changed file outward, each file imported by the next: `a.py <- b.py:3 <- c.py:9`."""
    if not via:
        return ""
    return via[0].target + "".join(f" <- {step.source}:{step.line}{_maybe(step.ambiguous)}" for step in via)


def _step(step: Step) -> str:
    """`a.py:3 takes Order from b.py`, or `a.py:3 imports b.py`, as the step binds a definition or a module."""
    taken = step.takes.partition("::")[2]
    did = f"takes {taken} from" if taken else "imports"
    return f"{step.source}:{step.line} {did} {step.target}{_maybe(step.ambiguous)}"


def _maybe(ambiguous: bool) -> str:
    return " (one of several answers)" if ambiguous else ""


def _group(group: str) -> str:
    return f" ({group.replace(':', ' ')})" if group else ""


def _plain(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return asdict(value)
    if isinstance(value, list | tuple):
        return [_plain(one) for one in value]
    if isinstance(value, dict):
        return {key: _plain(one) for key, one in value.items()}
    return value
