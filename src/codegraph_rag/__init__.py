"""codegraph_rag: questions about several repositories' Python code at once, answered from codegraph's graphs with
evidence (`path:line`) and with what each answer is "at least" of. Who depends on a repository and at which pin; what
a change reaches, in its repository and in every one that depends on it, and when; how one file reaches another; and
where the code a question names is, as snippets to hand a model. It reads the workspace's repositories and never
writes them; it keeps its caches in `<workspace>/.codegraph/rag.*.json`. No network, no dependency; the MCP server is
the optional extra `codegraph[mcp]`."""

from .model import Finding, Link, Pin, Repo
from .query import Dependent, Entry, Impact, Reached, RepoImpact, Step, context, dependents, find, impact, path
from .search import Hit
from .workspace import Workspace

__all__ = [
    "Dependent",
    "Entry",
    "Finding",
    "Hit",
    "Impact",
    "Link",
    "Pin",
    "Reached",
    "Repo",
    "RepoImpact",
    "Step",
    "Workspace",
    "context",
    "dependents",
    "find",
    "impact",
    "path",
]
