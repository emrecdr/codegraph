"""codegraph_rag: questions about several repositories' Python code at once, answered from codegraph's graphs with
evidence (`path:line`) and with what each answer is "at least" of. Who depends on a repository and at which pin; what
a change reaches, given its files or read from git's diff (`impact_of_diff`), in its repository and in every one that
depends on it, and when, with, apart, the tests and the documents that name the changed code (`docs.py`) and the files
its history says usually change with it; what the next bump of a consumer's git pin breaks in its code (`bump`); how
one file reaches another; every connection of a file, a definition, a folder or a repository, typed and both ways, its
calls and uses among them; who calls a definition, what it calls, and
what a change to it affects, by definition beside the answer by file (`calls.py`); where the code a question names is,
as snippets to hand a model; and which code is copied or alike, as leads with scores (`clones.py`). It reads the
workspace's repositories and never writes them; it keeps its caches in `<workspace>/.codegraph/rag.*.json`. No
network, no dependency; the MCP server is the optional extra `codegraph-ast[mcp]`, and each command a console script
(`codegraph-rag`, `codegraph-mcp`). `codegraph_rag.repository` is one repository's search, for a caller that
builds its graph itself.

The names below are imported at their first use (PEP 562's `__getattr__`), so importing one module of the package,
`codegraph_rag.repository` or `codegraph_rag.records` (each interpreter of the records' pool), loads only what it
imports (measured for adk-spec's one-repository search, amb #1316, best of 7: `import codegraph_rag.records` took 63 ms
with the package imported whole, 38 ms so, codegraph alone 32 ms)."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .calls import Affected, CountedStep, PossibleCall, UseStep
    from .clones import Clone, CloneGroup, Duplicates, Groups, Lead, Share, duplicate_groups, duplicates, similar
    from .model import Finding, Link, Pin, Repo
    from .query import (
        Break,
        Bump,
        Callees,
        Callers,
        ChangedFile,
        CoChange,
        Connections,
        Dependent,
        DiffImpact,
        Edge,
        Entry,
        Group,
        Impact,
        Override,
        PinCheck,
        Reached,
        RepoImpact,
        Step,
        bump,
        callees,
        callers,
        connections,
        context,
        dependents,
        find,
        impact,
        impact_of_diff,
        path,
    )
    from .search import Hit
    from .workspace import Workspace

__all__ = [
    "Affected",
    "Break",
    "Bump",
    "Callees",
    "Callers",
    "ChangedFile",
    "Clone",
    "CloneGroup",
    "CoChange",
    "Connections",
    "CountedStep",
    "Dependent",
    "DiffImpact",
    "Duplicates",
    "Edge",
    "Entry",
    "Finding",
    "Group",
    "Groups",
    "Hit",
    "Impact",
    "Lead",
    "Link",
    "Override",
    "Pin",
    "PinCheck",
    "PossibleCall",
    "Reached",
    "Repo",
    "RepoImpact",
    "Share",
    "Step",
    "UseStep",
    "Workspace",
    "bump",
    "callees",
    "callers",
    "connections",
    "context",
    "dependents",
    "duplicate_groups",
    "duplicates",
    "find",
    "impact",
    "impact_of_diff",
    "path",
    "similar",
]

#: The module each name of `__all__` is imported from at its first use, as the imports above say for a type checker
#: (`tests/rag/test_repository.py` holds the three alike).
_FROM = {
    "calls": ("Affected", "CountedStep", "PossibleCall", "UseStep"),
    "clones": (
        "Clone",
        "CloneGroup",
        "Duplicates",
        "Groups",
        "Lead",
        "Share",
        "duplicate_groups",
        "duplicates",
        "similar",
    ),
    "model": ("Finding", "Link", "Pin", "Repo"),
    "query": (
        "Break",
        "Bump",
        "Callees",
        "Callers",
        "ChangedFile",
        "CoChange",
        "Connections",
        "Dependent",
        "DiffImpact",
        "Edge",
        "Entry",
        "Group",
        "Impact",
        "Override",
        "PinCheck",
        "Reached",
        "RepoImpact",
        "Step",
        "bump",
        "callees",
        "callers",
        "connections",
        "context",
        "dependents",
        "find",
        "impact",
        "impact_of_diff",
        "path",
    ),
    "search": ("Hit",),
    "workspace": ("Workspace",),
}
_MODULE_OF = {name: module for module, names in _FROM.items() for name in names}


def __getattr__(name: str) -> object:
    """A name of `__all__`, imported from its module at its first use and kept, so it is imported once."""
    if (module := _MODULE_OF.get(name)) is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f"{__name__}.{module}"), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *__all__})
