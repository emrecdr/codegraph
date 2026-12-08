"""codegraph_rag: questions about several repositories' Python code at once, answered from codegraph's graphs with
evidence (`path:line`) and with what each answer is "at least" of. Who depends on a repository and at which pin; what
a change reaches, in its repository and in every one that depends on it, and when; how one file reaches another; every
connection of a file, a definition, a folder or a repository, typed and both ways; where the code a question names is,
as snippets to hand a model; and which code is copied or alike, as leads with scores (`clones.py`). It reads the
workspace's repositories and never writes them; it keeps its caches in `<workspace>/.codegraph/rag.*.json`. No
network, no dependency; the MCP server is the optional extra `codegraph[mcp]`."""

from .clones import Clone, CloneGroup, Duplicates, Groups, Lead, Share, duplicate_groups, duplicates, similar
from .model import Finding, Link, Pin, Repo
from .query import (
    CoChange,
    Connections,
    Dependent,
    Edge,
    Entry,
    Group,
    Impact,
    Reached,
    RepoImpact,
    Step,
    connections,
    context,
    dependents,
    find,
    impact,
    path,
)
from .search import Hit
from .workspace import Workspace

__all__ = [
    "Clone",
    "CloneGroup",
    "CoChange",
    "Connections",
    "Dependent",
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
    "Pin",
    "Reached",
    "Repo",
    "RepoImpact",
    "Share",
    "Step",
    "Workspace",
    "connections",
    "context",
    "dependents",
    "duplicate_groups",
    "duplicates",
    "find",
    "impact",
    "path",
    "similar",
]
