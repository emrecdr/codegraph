"""codegraph_rag: questions about several repositories' Python code at once, answered from codegraph's graphs with
evidence (`path:line`) and with what each answer is "at least" of. Who depends on a repository and at which pin; what
a change reaches, given its files or read from git's diff (`impact_of_diff`), in its repository and in every one that
depends on it, and when, with, apart, the tests and the documents that name the changed code (`docs.py`) and the files
its history says usually change with it; how one file reaches another; every connection of a file, a definition, a
folder or a repository, typed and both ways, its calls and uses among them; who calls a definition, what it calls, and
what a change to it affects, by definition beside the answer by file (`calls.py`); where the code a question names is,
as snippets to hand a model; and which code is copied or alike, as leads with scores (`clones.py`). It reads the
workspace's repositories and never writes them; it keeps its caches in `<workspace>/.codegraph/rag.*.json`. No
network, no dependency; the MCP server is the optional extra `codegraph-ast[mcp]`, and each command a console script
(`codegraph-rag`, `codegraph-mcp`)."""

from .calls import Affected, PossibleCall, UseStep
from .clones import Clone, CloneGroup, Duplicates, Groups, Lead, Share, duplicate_groups, duplicates, similar
from .model import Finding, Link, Pin, Repo
from .query import (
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
    Reached,
    RepoImpact,
    Step,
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
    "Callees",
    "Callers",
    "ChangedFile",
    "Clone",
    "CloneGroup",
    "CoChange",
    "Connections",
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
    "PossibleCall",
    "Reached",
    "Repo",
    "RepoImpact",
    "Share",
    "Step",
    "UseStep",
    "Workspace",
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
