"""codegraph: a small, deterministic graph of a Python repository's code, built from the files' text with the standard
library's `ast`. `build` reads no file: the caller passes text; `store` alone reads and writes the graph kept in
`.codegraph/`. No network, no dependency; no source text in the graph beyond identifiers, paths and line numbers.
Shared by adk-spec, adk-review and codegraph_rag, which ships beside it; each ranks or reads on top of it its own
way."""

from . import store
from .build import build
from .model import SCHEMA, VERSION, Covers, File, Graph, Import, Inherit, Symbol, Use, looks_like_test

__all__ = [
    "SCHEMA",
    "VERSION",
    "Covers",
    "File",
    "Graph",
    "Import",
    "Inherit",
    "Symbol",
    "Use",
    "build",
    "looks_like_test",
    "store",
]
