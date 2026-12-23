"""What a workspace holds: its repositories, the pins between them, the links that cross them, and what could not be
followed. Plain frozen records, like codegraph's own, every tuple sorted. A file is named `<repo>/<path>` and a
definition `<repo>/<path>::<qualname>`, the repository's folder name first: the ids of the graph codegraph builds of
the repositories side by side, which is how cross-repository links are found (`link.py`)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

#: How a consumer takes a dependency: a git commit, a folder (`path`, `editable`, a uv `workspace` member), a version
#: from an index, or a URL that is none of these.
PinKind = Literal["git", "path", "editable", "workspace", "index", "url"]
#: What crosses: a file's import of another repository's file, a class's base in another repository, a test that
#: imports another repository's file.
LinkKind = Literal["imports", "inherits", "covers"]
#: What could not be followed, each said rather than dropped, so every answer is "at least":
#: `undeclared`, a repository imported but not declared, which is never linked (which one the environment installs is
#: not known); `unresolved`, an import of a dependency's package that reached no file; `duplicate`, two repositories
#: with one distribution name, neither matched; `worktree`, a second working tree of a repository, skipped, or a folder
#: read under the name the workspace manifest gives it; `skipped`, a folder left out: git would not read it, the
#: manifest gives its name to another, or an answer cannot print its name as it is (`CONTROL`);
#: `unparsed`, files an answer could not read, a repository's files whose names it cannot print among them (never read,
#: one finding a repository, which every answer about it is at least of); `ambiguous`, a step that may go to one of
#: several files; `cache`, a repository's cache past what a reader takes (`cache.past_cap`), or the cache folder's
#: files that could not be written (`cache.unwritten`), so built again at every open, or when asked for one no open
#: builds (`cache.ASKED`), until a later save of it is written; `off_path`, a repository's
#: imports read as outside that a file of its own would answer, were its folder on the path (codegraph's
#: `Graph.off_path`), one finding a repository: a lead, never a link.
FindingKind = Literal[
    "undeclared", "unresolved", "duplicate", "worktree", "skipped", "unparsed", "ambiguous", "cache", "off_path"
]
#: What an answer cannot print as it is, in a name or a string a repository gives. A control character, C0, DEL or C1:
#: it forged a line a model reads or sent a terminal escape sequence (an outside report on 0.4.1: git listed
#: `a\nfake_finding.py`, and an answer's second line read `fake_finding.py (syntax error ...)`). The line and paragraph
#: separators, U+2028 and U+2029, where a renderer may break a line; and Unicode's bidi controls (`Bidi_Control`:
#: U+061C, U+200E, U+200F, U+202A-U+202E, U+2066-U+2069), which reorder what a reader sees (Trojan Source), so a name
#: holding one forges an answer as a newline does. A lone surrogate, as a name that is not UTF-8 decodes from git
#: (Linux holds one): the MCP server's stdio writer cannot write it (pydantic: "surrogates not allowed"), and an
#: answer holding one stopped the server, every later call refused (probed for 0.4.1). No identifier holds any of
#: them, so no import does.
CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069\ud800-\udfff]")


def escaped(text: str) -> str:
    """`text` with each character of `CONTROL` written as Python escapes it in a string, `\\n`, `\\x1b`, `\\u202e`,
    `\\udce9`: how an answer names what a repository gives that holds one."""
    return CONTROL.sub(lambda found: repr(found[0])[1:-1], text)


@dataclass(frozen=True, slots=True, order=True)
class Repo:
    """A repository of the workspace: its folder's name, where it is, the label it was read at (HEAD's commit and a
    hash of what was read), its distribution's name (PEP 503, `""` where it has none), the
    top-level packages it exports and the files under them, which are what another repository can import."""

    name: str
    root: str
    commit: str
    dist: str = ""
    packages: tuple[str, ...] = ()
    library: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True, order=True)
class Pin:
    """A consumer's declared dependency on another repository of the workspace: how (`kind`) and at what (`rev`: the
    commit a lock or URL names, a folder, or a version), and in which group (`""` for `[project].dependencies`,
    `extra:<name>`, `group:<name>`)."""

    consumer: str
    dependency: str
    kind: PinKind
    rev: str = ""
    group: str = ""


@dataclass(frozen=True, slots=True, order=True)
class Link:
    """One fact that crosses repositories, at the consumer's `line`: `source` a file (or, for `inherits`, a class) of
    the consumer, `target` the file it imports (or the base class) in another; `symbol` the definition an import
    reaches through re-exports, where known; where two or more files answer, `candidates` holds each and `target` is
    empty, as codegraph never picks between them; `packages`, the `__init__.py` files Python runs on the way, so a
    change to one reaches the import (the code review of 0.3.0); `missing`, where the import is codegraph 0.5.0's
    `missing`, of a name the target binds no way (review round 1 of 0.5.0: the link kept the file and lost it)."""

    kind: LinkKind
    source: str
    line: int
    target: str
    symbol: str = ""
    candidates: tuple[str, ...] = ()
    packages: tuple[str, ...] = ()
    missing: bool = False


@dataclass(frozen=True, slots=True, order=True)
class Finding:
    """What could not be followed, where (a repository's name or an id) and at which line (0 for none), in the
    library's own words, and the other repository it is about, where there is one (`undeclared`: the exporter)."""

    kind: FindingKind
    where: str
    line: int
    detail: str
    about: str = ""


def at_least_one(**given: int) -> None:
    """Refuses a limit, a budget or a depth below 1, by its name: with none, an answer of nothing read "Nothing found"
    or "match no other definition's", which was false (the audit of 0.4.0: `find --limit 0` answered so, exit 0)."""
    for name, value in given.items():
        if value < 1:
            raise ValueError(f"give a {name} of 1 or more, not {value}: with none, an answer would say none is there")


def counted(count: int, noun: str, plural: str = "") -> str:
    """A count and its noun, singular for one: `1 repository`, `3 repositories` (`plural` where adding an s is not
    it). An answer read "1 repositories" and "1 findings" (the read-only audit of 2026-12-23, P2)."""
    return f"{count:,} {noun if count == 1 else plural or f'{noun}s'}"


def in_repo(repo: str, identifier: str) -> str:
    """A path or a definition's id (`path::qualname`) as the workspace names it, its repository's name first; itself
    where `repo` is empty: one repository's own ids, as its graph names them (`repository.py`)."""
    return f"{repo}/{identifier}" if repo else identifier


def repo_of(identifier: str) -> str:
    """The repository an id names: its first part."""
    return identifier.partition("/")[0]


def file_of(identifier: str) -> str:
    """The file a definition's id names, all before its last `::`, as codegraph splits it (a qualified name holds
    none, a path may: the audit of codegraph 0.2.11); a file's id itself."""
    return identifier.rpartition("::")[0] or identifier


def name_of(identifier: str) -> str:
    """A definition's qualified name, all after its id's last `::`; `""` for a file's id."""
    return identifier.rpartition("::")[2] if "::" in identifier else ""


def outer_of(identifier: str) -> set[str]:
    """The definitions that hold a definition, by id: `a.py::A` and `a.py::A.B` for `a.py::A.B.f`."""
    file, _, qualname = identifier.rpartition("::")
    parts = qualname.split(".")
    return {f"{file}::{'.'.join(parts[:at])}" for at in range(1, len(parts))}
