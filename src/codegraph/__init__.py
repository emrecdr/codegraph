"""codegraph: a small, deterministic graph of a Python repository's code, built from the files' text with the standard
library's `ast`. `build` reads no file: the caller passes text; `store` alone reads and writes the graph kept in
`.codegraph/`. No network, no dependency; no source text in the graph beyond identifiers, paths and line numbers.
Shared by adk-spec, adk-review and codegraph_rag, which ships beside it; each ranks or reads on top of it its own
way. `extract`, the function, stays in `codegraph.extract`: exported here, it would hide that module, an attribute
`codegraph_rag.records` hashes."""

from . import store
from .build import build
from .delta import BrokenImport, BrokenUse, Delta, Misfit, diff
from .extract import FileFacts, facts_of
from .model import SCHEMA, VERSION, Covers, File, Graph, Import, Inherit, OffPath, Symbol, Use, looks_like_test
from .reach import Changed, Impact, Override, Touched, User, UseStep, impact

__all__ = [
    "SCHEMA",
    "VERSION",
    "BrokenImport",
    "BrokenUse",
    "Changed",
    "Covers",
    "Delta",
    "File",
    "FileFacts",
    "Graph",
    "Impact",
    "Import",
    "Inherit",
    "Misfit",
    "OffPath",
    "Override",
    "Symbol",
    "Touched",
    "Use",
    "UseStep",
    "User",
    "build",
    "diff",
    "facts_of",
    "impact",
    "looks_like_test",
    "store",
]
