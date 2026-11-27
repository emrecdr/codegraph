"""The entry point: a graph from the files a caller passes as text. The library reads no file, runs no program and
touches no network: each caller lists and reads files its own way."""

from __future__ import annotations

from collections.abc import Callable, Mapping

from .extract import extract
from .link import link
from .model import Graph, looks_like_test


def build(sources: Mapping[str, str], *, commit: str, tests: Callable[[str], bool] = looks_like_test) -> Graph:
    """The graph of `sources`, each file's text by its path as git lists it (relative, `/`-separated), at `commit`,
    an opaque label (a commit, or HEAD with a mark for uncommitted work). `tests` says which files are tests. A path
    git would not list is never read: it is listed unparsed, with why."""
    return link([extract(path, sources[path]) for path in sorted(sources)], commit=commit, tests=tests)
