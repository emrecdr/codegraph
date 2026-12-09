"""The entry point: a graph from the files a caller passes as text. The library reads no file, runs no program and
touches no network: each caller lists and reads files its own way."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping

from .config import declared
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
    extracted: Mapping[str, FileFacts] | None = None,
    config: Mapping[str, str] | None = None,
    installed: Iterable[str] = (),
) -> Graph:
    """The graph of `sources`, each file's text by its path as git lists it (relative, `/`-separated), at `commit`,
    an opaque label (a commit, or HEAD with a mark for uncommitted work). `tests` says which files are tests. A path
    git would not list is never read: it is listed unparsed, with why.

    `unread` holds the files the caller lists but will not give, each with its words for why ("holds a private key,
    which is never shown"): each is listed unparsed with them and never read, its text ignored where `sources` holds it
    too, so an import of it still resolves to it, and every answer still says "at least". Left out, such a file read as
    no file at all, an import of it as outside the repository (adk-spec, amb #755, #756).

    `extracted` holds the facts a caller kept of some of the files, each what `extract(path, text)` or `facts_of` gives
    for its text in `sources` (a cache of them, keyed by path, text and `VERSION`, as `FileFacts` says): each is taken
    as it is, never checked, and the other files are extracted. codegraph_rag keeps them so, and links every file
    again (0.4.0); adk-review builds a commit's graph and its parent's so (amb #1179-#1181).

    An absolute import resolves only from the folders a run of its file puts on its path: those above it, and those
    the caller's text declares. `config` holds the text of the files that say how the code runs, by path as git lists
    them: each `pyproject.toml`, `setup.cfg`, `setup.py`, `pytest.toml`, `.pytest.toml`, `pytest.ini`, `.pytest.ini`
    and `tox.ini` the caller has (`config.NAMES`; `config.py` says what is read of each; a `setup.py` is passed here
    too, though `sources` holds it), any other path ignored. `installed` holds the folders an environment puts on every
    file's path, as a dependency built from another folder of the tree (codegraph_rag's graph of a consumer with its
    dependencies). Left out, a file's run is read from the code alone: the folders above it, the conftest.py files
    above a test, its `sys.path` edits."""
    withheld = unread or {}
    held = extracted or {}
    facts = [
        held[path] if path in held else extract(path, sources[path]) for path in sorted(sources) if path not in withheld
    ]
    facts += [_withheld(path, why) for path, why in sorted(withheld.items())]
    roots = declared(config or {}, [*sources, *withheld], installed)
    return link(facts, commit=commit, tests=tests, roots=roots)


def _withheld(path: str, why: str) -> FileFacts:
    """A file the caller withheld, listed and never read: by the caller's words, but where git would not list it. The
    words are a string: anything else would be written into the graph as it is, which then could not be read back (the
    code review of 0.2.5)."""
    if not isinstance(why, str):
        raise TypeError(f"why {path!r} is withheld is a string, not {type(why).__name__}")
    if not listable(path):
        return FileFacts(File(path, test=False, parsed=False, why="not a path git lists"))
    return FileFacts(File(path, test=False, parsed=False, why=why or WITHHELD))
