"""The entry point: a graph from the files a caller passes as text. The library reads no file, runs no program and
touches no network: each caller lists and reads files its own way."""

from __future__ import annotations

from collections.abc import Callable, Mapping

from .extract import FileFacts, extract
from .link import link
from .model import File, Graph, listable, looks_like_test

#: Why a file the caller withheld is unread, where the caller gives no words of its own.
WITHHELD = "withheld by the caller"


def build(
    sources: Mapping[str, str],
    *,
    commit: str,
    tests: Callable[[str], bool] = looks_like_test,
    unread: Mapping[str, str] | None = None,
) -> Graph:
    """The graph of `sources`, each file's text by its path as git lists it (relative, `/`-separated), at `commit`,
    an opaque label (a commit, or HEAD with a mark for uncommitted work). `tests` says which files are tests. A path
    git would not list is never read: it is listed unparsed, with why.

    `unread` holds the files the caller lists but will not give, each with its words for why ("holds a private key,
    which is never shown"): each is listed unparsed with them and never read, its text ignored where `sources` holds it
    too, so an import of it still resolves to it, and every answer still says "at least". Left out, such a file read as
    no file at all, an import of it as outside the repository (adk-spec, amb #755, #756)."""
    withheld = unread or {}
    facts = [extract(path, sources[path]) for path in sorted(sources) if path not in withheld]
    facts += [_withheld(path, why) for path, why in sorted(withheld.items())]
    return link(facts, commit=commit, tests=tests)


def _withheld(path: str, why: str) -> FileFacts:
    """A file the caller withheld, listed and never read: by the caller's words, but where git would not list it. The
    words are a string: anything else would be written into the graph as it is, which then could not be read back (the
    code review of 0.2.5)."""
    if not isinstance(why, str):
        raise TypeError(f"why {path!r} is withheld is a string, not {type(why).__name__}")
    if not listable(path):
        return FileFacts(File(path, test=False, parsed=False, why="not a path git lists"))
    return FileFacts(File(path, test=False, parsed=False, why=why or WITHHELD))
