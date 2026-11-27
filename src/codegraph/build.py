"""The entry point: a graph from the files a caller passes as text. The library reads no file, runs no program and
touches no network: each caller lists and reads files its own way, and decides which are tests."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping

from .extract import extract
from .link import link
from .model import Graph

_DRIVE = re.compile(r"[A-Za-z]:")


def build(sources: Mapping[str, str], *, commit: str, tests: Callable[[str], bool]) -> Graph:
    """The graph of `sources`, each file's text by its path as git lists it (relative, `/`-separated), at `commit`,
    an opaque label (a commit, or HEAD with a mark for uncommitted work). `ValueError` for a path git would not list:
    the caller's paths are its own, and one leading out is refused rather than resolved."""
    for path in sources:
        _guard(path)
    return link([extract(path, sources[path], test=tests(path)) for path in sorted(sources)], commit=commit)


def looks_like_test(path: str) -> bool:
    """Whether `path` is a test by the usual shapes: under a `tests` or `test` folder, `test_*.py`, `*_test.py` or
    `conftest.py`. A caller may pass its own rule instead."""
    *folders, name = path.split("/")
    return (
        any(folder in ("tests", "test") for folder in folders)
        or name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
    )


def _guard(path: str) -> None:
    parts = path.split("/")
    if not path or path.startswith("/") or _DRIVE.match(path) or "\\" in path or {"", ".", ".."} & set(parts):
        raise ValueError(f"the path {path!r} is not one git lists: relative, with `/`, and no empty, `.` or `..` part")
