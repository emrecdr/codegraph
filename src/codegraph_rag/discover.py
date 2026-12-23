"""Finding the workspace's repositories and reading them: with `cache`, the package's only I/O. Each repository is
read, never written: its Python and Markdown files as git lists them (tracked, and untracked but not ignored), and the
files that say how its code runs, at any depth (codegraph's `config.NAMES`); its pyproject.toml and uv.lock; once
an impact asks, which Python files its last commits changed (`history`); and, once a diff is asked, git's diff of
its work or of a range, with the blobs it names (`diff`, `blobs`); for a git pin by a name no repository has now,
its pyproject.toml at the pinned commit (`pyprojects`); and, once a pin's next bump is asked, the dependency's Python
files and pyproject.toml at the pinned commit (`read_at`). git runs with no optional lock, `core.fsmonitor`
off and no transport (`_GIT`: a partial clone's fetch of a missing blob ran its own `core.sshCommand`, 0.4.1), and
never as `git status`, which rewrites the index and runs the repository's own hooks and filters (the code review of
0.3.0); `diff` runs git's plumbing alone, never `git diff`, which rewrote the index, every filter driver turned off
(`_DIFF`, `_unfiltered`): no repository's configuration runs a program of its choosing, and nothing in a repository is
written. A revision a repository names (a pin) never reaches git as an option.

Zero configuration: every child folder of the workspace that is a git working tree is a repository, named by its
folder; a second working tree of one already found is skipped (the review of the plan: `adk_review-adk2151`, a
worktree of adk_review, would have made every import of `adk_review` ambiguous). An optional `codegraph-workspace.toml`
at the workspace's top names repositories first: found elsewhere, or a child folder under another name, each with the
files it withholds (never read) and what it exports; it leaves folders out too. A repository it names inside another
is read by it alone: the outer repository's imports into it are not followed, and a finding says so (a limit)."""

from __future__ import annotations

import errno
import hashlib
import os
import re
import shutil
import stat
import subprocess
import tomllib
from collections.abc import Callable, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any

from codegraph.config import NAMES
from codegraph.extract import PYTHON
from codegraph.store import _READ

from .docs import is_markdown
from .model import CONTROL, Finding, escaped

#: The workspace's optional manifest, at its top.
MANIFEST = "codegraph-workspace.toml"
#: Why a file is listed and not read, in the package's own words.
WITHHELD = "withheld by the workspace manifest"
#: Why a child folder is not read: its name begins every id an answer prints (`model.CONTROL`).
CONTROLLED = "its name an answer cannot print as it is, never read"
#: Why a manifest entry is not read: no name a repository could take (`_entry_name`).
NAMELESS = "has no name a repository could take, left out"
#: What a folder a manifest entry carves out of another repository says (`_carved`).
CARVED = "read as the repository {other}, which the workspace manifest names: {name}'s imports into it are not followed"
#: Why a child folder is not read: whether it holds `.git` cannot be asked.
UNSEARCHED = "the folder may not be searched (permission denied), so whether it is a repository is not known"
#: Why a repository is not read: no Python file to read (a site, a repository of documents), said as every folder left
#: out is (the read-only audit of 2026-12-23: it vanished unsaid).
NO_PYTHON = "git lists no Python file in it to read, left out"
#: Why a repository is not read where git lists Python files in it, each named so an answer cannot print it as it is
#: (`_unprinted`): review round 1 of 0.5.4, it was said to hold none (`NO_PYTHON`), beside the finding that left them
#: out. Only where git lists no Python name it can print: one it lists may be deleted from the working tree, so the
#: repository holds none to read, `NO_PYTHON` (review round 2 of 0.5.4: said all left out for their names).
UNPRINTED = "its Python files are all left out for their names, which an answer cannot print as they are"
#: Why a workspace is refused where discovery finds no repository in it and its folder is a git repository itself:
#: given one (`-C <repo>`, or the MCP server's `--root .` run in a repository), the answer was "0 repositories", exit 0,
#: and the advice to pass `-C`, which the person had done; the server answered each search "Nothing found. Try the
#: names..." (the read-only audit of 2026-12-23). The workspace is the folder that holds repositories, never one of
#: them, so the parent is named and never taken in its place, as an answer never guesses.
ITSELF = "{root} is itself a git repository: give the folder that holds your repositories (its parent)"
#: Each definite answer of `contains`, by repository, change and pin.
_HOLDS: dict[tuple[Path, str, str], bool] = {}
#: git by its full path, found once (where it is not there, by its name, which fails as it did): CPython starts a
#: program with posix_spawn, not fork, only where it is named by its path and given no `cwd` (`-C` stands for it). A
#: fork copies the process's memory map, so it costs more as the process grows. Measured on macOS for 0.3.3: a call
#: took 4.3-4.5 ms by fork in a small process and 5.4 ms holding four repositories' workspace, 3.5-3.9 ms by
#: posix_spawn; a re-open with nothing changed, 0.087-0.093 s then 0.070-0.077 s, and an MCP call on 13 repositories
#: 0.58-0.67 s then 0.16-0.18 s. Windows starts it as before, by its name.
_PROGRAM = "git" if os.name == "nt" else shutil.which("git") or "git"


def _closes_fds() -> bool:
    """Whether CPython is to close git's other descriptors: always, but where it starts git by posix_spawn and
    posix_spawn cannot close them itself (macOS, glibc 2.24 to 2.33), as asking it to there makes CPython fork
    instead. Where CPython never uses posix_spawn (musl, FreeBSD, glibc before 2.24: its
    `subprocess._use_posix_spawn`) it forks either way, and closes them (review round 1 of 0.3.3: left open on every
    system lacking `POSIX_SPAWN_CLOSEFROM`). git inherits a descriptor only where it was made inheritable, and Python
    makes none so (PEP 446); its stdin, stdout and stderr are /dev/null and two pipes. A limit, weighed against
    posix_spawn's speed (`_PROGRAM`): where they are left open, git inherits every descriptor this process was handed
    marked inheritable, as one an MCP client passes on (review round 2 of 0.3.3, reproduced on macOS: a descriptor
    marked so reached the child, one Python made did not)."""
    return not getattr(subprocess, "_USE_POSIX_SPAWN", False) or hasattr(os, "POSIX_SPAWN_CLOSEFROM")


_CLOSE_FDS = _closes_fds()
#: Whether an open refuses a link at the file's own name (`O_NOFOLLOW`, in `codegraph.store`'s `_READ`): all but
#: Windows, where `_text` asks first.
_NO_FOLLOW = bool(getattr(os, "O_NOFOLLOW", 0))
#: Never a repository's own choice of program (its `core.fsmonitor`), and no lock or index written; and no transport,
#: so no blob a partial clone lacks is ever fetched: the fetch ran the repository's own `core.sshCommand`, probed for
#: 0.4.1 in a diff's patch and in `drift`'s rename detection. Where a blob is missing, git cannot say, and says so.
_GIT = (_PROGRAM, "--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "protocol.allow=never")
#: A revision git may be given: never one that reads as an option (`--output=...` wrote any file, the code review of
#: 0.3.0), nor one holding a space or a NUL; asked with `model.CONTROL` (`_revision`).
_REVISION = re.compile(r"[^-\s\0][^\s\0]*")
#: A whole commit id, SHA-1 or SHA-256: the only revisions whose answers are kept, as a branch or a tag moves.
_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_GIT_TIMEOUT_S = 120
#: How many repositories are read at once: git and the disk, not Python, are what a read waits on (measured on 20
#: repositories: 105 git calls one after another took 1.6 s of a 4.5 s open from the cache).
READERS = 8
#: How many commits `history` reads, newest first: 0.08-0.46 s a repository (measured on three of 54-1,000 commits,
#: for 0.4.0).
HISTORY = 1000
#: A commit changing more Python files than this says nothing of which belong together (a reformat, a move): left out,
#: as ROSE leaves out large transactions (Zimmermann et al., "Mining version histories to guide software changes").
BIG = 30
#: Where `history`'s output starts a commit: `%x01` and its id, a token no path ending in `.py` can be.
_STARTS = re.compile(r"\x01(?:[0-9a-f]{40}|[0-9a-f]{64})")
#: The diff `diff` reads, each option for a reason. It runs git's plumbing (`diff-index`, `diff-tree`), never `git
#: diff`: the porcelain rewrote `.git/index` for a file whose stat alone had changed, `--no-optional-locks` or not,
#: and reads the settings a person keeps for reading diffs (`diff.algorithm`, `diff.interHunkContext`, `diff.renames`,
#: `diff.relative`, `diff.noprefix`, `diff.external`, ...), so its answer hung on them (each probed for 0.4.1, git
#: 2.56). `--raw -p -z` gives, in one call, so one view of the working tree, each file's status, blobs and paths
#: (NUL-separated, never quoted), then its hunks.
_DIFF = (
    "--raw",
    "-p",
    "-z",
    "-U0",  # the changed lines alone, no context around them
    "--no-abbrev",  # whole blob ids, as `blob` takes them
    "-M",  # a rename said as one (git's 50% likeness), not a deletion and an addition: either is followed the same way
    "--no-ext-diff",  # no program `diff.external` or a diff driver's `command` names
    "--no-textconv",  # no program a diff driver's `textconv` names
    "--no-color",
    "--relative",  # paths from the repository's folder, a monorepo's package reading its own, as `history` does
    "--ignore-submodules=all",  # never a submodule's `git status`, which ran the submodule's own clean filter (probed)
    "--src-prefix=a/",  # the names a file's hunks are keyed by (`_name`)
    "--dst-prefix=b/",
)
#: A hunk's header in a -U0 patch: where its removed lines start in the old text, where its added lines start in the
#: new one (each count after a comma, left out where it is one).
_HUNK = re.compile(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
#: git's C escapes in a quoted path, each one byte (`quote_c_style`); any other byte is three octal digits.
_ESCAPED = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


@dataclass(frozen=True, slots=True)
class Member:
    """A repository to read: its name, its folder, the files to withhold (globs), and what it exports, where the
    manifest says; and the folders in it that are repositories of their own (`inner`), read by them alone."""

    name: str
    root: Path
    withhold: tuple[str, ...] = ()
    packages: tuple[str, ...] = ()
    inner: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Source:
    """A repository as read: its Python files' text by path, those listed but not read with why, its pyproject.toml
    and uv.lock (`None` where there is none), the commit label they were read at (`why` where it is not read), its
    Markdown files' text by path (`docs`), which `docs.py` links to the code and nothing else reads, with a label of
    their own (`docs_label`, a hash of them), the text of the files that say how its code runs, by path (`config`,
    `_configuration`), and what the read left out unlisted (`findings`: the files whose names an answer cannot print,
    `_unprinted`)."""

    member: Member
    commit: str
    files: dict[str, str] = field(default_factory=dict)
    unread: dict[str, str] = field(default_factory=dict)
    pyproject: str | None = None
    uv_lock: str | None = None
    why: str = ""
    docs: dict[str, str] = field(default_factory=dict)
    docs_label: str = ""
    config: dict[str, str] = field(default_factory=dict)
    findings: tuple[Finding, ...] = ()


class ItselfARepositoryError(ValueError):
    """A workspace whose folder is a git repository holding none (`ITSELF`), with each folder left out below it: refused
    by `members`, so the Python API, the command line and every MCP tool say it alike, and the MCP server refuses to
    start on it (the simplify pass of 0.5.4: the command line and the server each made the check, the API none); a
    folder that holds a workspace manifest and left one out is a workspace, never refused so."""


def members(root: Path) -> tuple[list[Member], list[Finding]]:
    """The workspace's repositories, by name, and the folders left out: the manifest's entries first, which claim
    their repositories and names, then each child folder none claims. An entry for a repository found as a folder
    configures it, by the entry's name (an outside review of 0.3.0, F2: read as a copy instead, the repository lost
    its `withhold`); a name the manifest claims is never another folder's, even where git cannot read the entry's
    (the review of 0.3.1, round 1: that folder was read without the entry's `withhold`); a second working tree of a
    repository already read is skipped; a folder whose name an answer cannot print as it is (`model.CONTROL`) too,
    said escaped, as it would begin every id an answer prints (an outside report on 0.4.1). Every folder left out is
    said. A folder that holds `.git` itself (as `_holds_git` tells a repository) in which no repository was found is
    refused, `ItselfARepositoryError`, each folder left out below it said in the refusal (`_itself`; review round 1 of
    0.5.4: the refusal hid a child that may not be searched, one of a name an answer cannot print and a second working
    tree, each behind "give its parent"), unless it holds a workspace manifest and left one out: the folder is then
    meant as a workspace, and the findings say why (round 1: a child the manifest excludes, an entry not read). Review
    round 2 of 0.5.4: refused only where nothing was left out, a repository holding a folder that may not be searched
    (a chmod 000 `pgdata/`, a docker volume) was a workspace of no repository, its one finding that folder."""
    if not root.is_dir():
        raise ValueError(f"{root} is no folder")
    config = workspace_config(root)
    found, claimed, skipped, names = _listed_members(root, config)
    excluded = set(strings(table(config.get("workspace")).get("exclude")))
    children, unsearched = _children(root)
    skipped += [Finding("skipped", escaped(one.name), 0, UNSEARCHED) for one in unsearched if one.name not in excluded]
    skipped += [Finding("skipped", escaped(one.name), 0, CONTROLLED) for one in children if CONTROL.search(one.name)]
    children = [child for child in children if not CONTROL.search(child.name)]
    skipped += [
        Finding("skipped", one.name, 0, "excluded by the workspace manifest")
        for one in children
        if one.name in excluded
    ]
    children = sorted((child for child in children if child.name not in excluded), key=_main_first)
    with ThreadPoolExecutor(READERS) as pool:
        identities = list(pool.map(_identity, children))
    for child, identity in zip(children, identities, strict=True):
        if (said := _left_out(child, identity, claimed, found, names)) is not None:
            skipped += [said] if said.detail else []
        elif identity is not None:
            claimed[identity] = child.name
            found[child.name] = Member(child.name, child)
    carved, said = _carved(found, {name: identity for identity, name in claimed.items()})
    left = sorted([*skipped, *said])
    if not carved and _holds_git(root) and not (left and (root / MANIFEST).is_file()):
        raise ItselfARepositoryError(_itself(root, left))
    return [carved[name] for name in sorted(carved)], left


def _itself(root: Path, left: list[Finding]) -> str:
    """Why a workspace that is a repository is refused (`ITSELF`), then each folder discovery left out below it, a line
    each as `render.findings` lists a finding (discovery's name no line), escaped as each was made, so a refusal hides
    none (review round 2 of 0.5.4)."""
    lines = [f"- {one.kind}: {one.where}: {one.detail}" for one in left]
    return "\n".join([f"{ITSELF.format(root=root)}{'; left out below it:' if lines else ''}", *lines])


def _children(root: Path) -> tuple[list[Path], list[Path]]:
    """The workspace's child folders that hold `.git`, and those that may not be searched for one, which are said: a
    link among them is never followed (round 3 of 0.3.0's review), as it could lead to any repository on the disk.
    `Path.exists` answers False where the folder may not be searched (EACCES), as for one with no `.git`, so a
    repository behind it vanished, the answer "0 repositories" and "No findings"; and a workspace that cannot be read
    raised `PermissionError`, a traceback on the command line and a tool error with no reason (the principal audit of
    2026-12-15, validated): a `ValueError` naming it is a question asked wrongly, said by both."""
    try:
        folders = [child for child in root.iterdir() if _plain_folder(child)]
    except OSError as exc:
        raise ValueError(f"{root} could not be read: {_reason(exc)}") from exc
    held = {child: _holds_git(child) for child in folders}
    return [child for child, git in held.items() if git], [child for child, git in held.items() if git is None]


def _holds_git(child: Path) -> bool | None:
    """Whether a folder holds `.git` (a folder, or a file for a linked working tree), as `Path.exists` reads it; None
    where the folder may not be searched to tell."""
    try:
        (child / ".git").stat()
    except PermissionError:
        return None
    except OSError:
        return False
    return True


def _reason(exc: OSError) -> str:
    """Why a file or a folder could not be read, in the system's words without the path, which the caller says."""
    return exc.strerror or type(exc).__name__


def _listed_members(
    root: Path, config: dict[str, Any]
) -> tuple[dict[str, Member], dict[str, str], list[Finding], set[str]]:
    """The manifest's repositories by name, the repositories they claim (identity: name), those left out, and every
    name the manifest gives, read or not: an entry with no usable path keeps its name from every folder too (round 2
    of 0.3.1's review: it claimed nothing, and the folder of its name was read without its `withhold`)."""
    found: dict[str, Member] = {}
    claimed: dict[str, str] = {}
    skipped: list[Finding] = []
    names: set[str] = set()
    entries = config.get("repo", []) if isinstance(config.get("repo"), list) else []
    for number, entry in enumerate(entries, 1):
        if (name := _entry_name(entry)) is None:  # each said: a set of findings kept one of several (round 3)
            skipped.append(Finding("skipped", MANIFEST, 0, f"entry {number} {NAMELESS}"))
            continue
        member = _listed(root, entry, name) if isinstance(entry, dict) and name not in names else None
        identity = _identity(member.root) if member is not None else None
        if (said := _entry_left_out(member, identity, name, names, claimed, found)) is not None:
            skipped.append(said)
        elif member is not None and identity is not None:
            claimed[identity] = name
            found[name] = member
        names.add(name)
    return found, claimed, skipped, names


def _entry_left_out(
    member: Member | None,
    identity: str | None,
    name: str,
    names: set[str],
    claimed: dict[str, str],
    found: dict[str, Member],
) -> Finding | None:
    """Why a manifest entry is not read; None where it is."""
    if name in names:  # the first entry of a name stands (round 1)
        return Finding("skipped", name, 0, f"a second manifest entry for {name}, skipped")
    if member is None:
        return Finding("skipped", name, 0, "its workspace manifest entry gives no path")
    if identity is None:
        return Finding("skipped", name, 0, "git cannot read it as a repository")
    if (owner := claimed.get(identity)) is not None:  # two entries for one repository (round 2 of 0.3.0)
        if _same_folder(found[owner].root, member.root):
            return Finding("worktree", name, 0, f"a second manifest entry for the folder of {owner}, skipped")
        return Finding("worktree", name, 0, f"a second working tree of {owner}, skipped")
    return None


def _left_out(
    child: Path, identity: str | None, claimed: dict[str, str], found: dict[str, Member], names: set[str]
) -> Finding | None:
    """Why a child folder is not read as a repository of its own name; None where it is. A finding with no detail:
    it is read, by the manifest's entry of the same name and folder."""
    if identity is None:
        return Finding("skipped", child.name, 0, "git cannot read it as a repository")
    if (owner := claimed.get(identity)) is not None:
        if not _same_folder(found[owner].root, child):
            return Finding("worktree", child.name, 0, f"a second working tree of {owner}, skipped")
        detail = "" if owner == child.name else f"read as {owner}, as the workspace manifest names it"
        return Finding("worktree", child.name, 0, detail)
    if child.name in names:  # said as it is: often the entry meant to configure it could not be read (round 3)
        if child.name in found:
            return Finding("skipped", child.name, 0, "the workspace manifest gives its name to another repository")
        detail = "the workspace manifest's entry of this name could not be read, so the folder is left out"
        return Finding("skipped", child.name, 0, detail)
    return None


def read_all(members: list[Member]) -> list[Source]:
    """Each repository read, several at once, in the members' order."""
    with ThreadPoolExecutor(READERS) as pool:
        return list(pool.map(read, members))


def _main_first(child: Path) -> tuple[bool, str]:
    """A main working tree (a `.git` folder) before a linked one (a `.git` file), so the copy is the one skipped."""
    return (child / ".git").is_file(), child.name


def _identity(child: Path) -> str | None:
    """Which repository a folder is and where in it: its git common folder and its path below the working tree's
    top, so a second working tree of the same folder is one repository, and two folders of a monorepo two (the code
    review of 0.3.0, round 3: the common folder alone made the second package a copy of the first)."""
    found = git(child, "rev-parse", "--path-format=absolute", "--git-common-dir", "--show-prefix")
    return "\0".join(found.strip("\n").split("\n")) if found is not None else None


def _plain_folder(child: Path) -> bool:
    return child.is_dir() and not child.is_symlink() and not child.is_junction()


def workspace_config(root: Path) -> dict[str, Any]:
    """The workspace's manifest, or none: a manifest that cannot be read or does not parse is an error the person must
    see, a `ValueError` naming it, one nested too deep or too large to read among them (the read-only audit of
    2026-12-23: `tomllib`'s RecursionError on a deep nest of arrays stopped every tool, the reason hidden)."""
    path = root / MANIFEST
    if not path.is_file():
        return {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:  # the principal audit of 2026-12-15, validated: chmod 000 gave a traceback
        raise ValueError(f"{path} could not be read: {_reason(exc)}") from exc
    except UnicodeDecodeError as exc:  # its message named no file
        raise ValueError(f"{path} could not be read: not UTF-8 (byte {exc.start + 1})") from exc
    try:
        return table(tomllib.loads(text))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{path} does not parse: {exc}") from exc
    except (RecursionError, MemoryError) as exc:  # their messages say nothing of the file
        raise ValueError(f"{path} does not parse: nested too deep or too large to read") from exc


def read(member: Member) -> Source:
    """A repository's files as git lists them, and the label they were read at: HEAD's commit and a hash of what was
    read and of what the manifest withholds or names, so a cache stands only for what this read holds (the code review
    of 0.3.0: a label from `git status`, taken after the read, named an edit undone in between, and ignored a file
    withheld since). The Markdown files it reads have a label of their own, a hash of them, so a document edited since
    is linked again and nothing else is built again (the simplify pass over 0.4.0: in the one label, a README edited
    rebuilt the repository's graph, words, fingerprints and links). The files that say how its code runs are in the
    code's label, so a graph is built again when one changes (review round 1 of 0.4.0, F3). `why` says why it is not
    read: git refused it, or each Python file it lists is named so an answer cannot print it (`UNPRINTED`). A file
    whose name an answer cannot print as it is is never read (`_printable`, `_unprinted`)."""
    listed = git(member.root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", errors="surrogateescape")
    if listed is None:
        return Source(member, "", why="git could not list its files")
    listed, controlled = _printable(listed)
    said = _unprinted(member, controlled, _read_here)
    tree = _Tree(member.root)
    files: dict[str, str] = {}
    unread: dict[str, str] = {}
    python = list(_listed_files(member, listed, _python))
    for path, why in python:
        if why:
            unread[path] = why
        elif (text := tree.text(path)) is None:
            continue  # listed, but gone from the working tree
        elif isinstance(text, str):
            files[path] = text
        else:
            unread[path] = text.why
    if not python and any(_listed_files(member, controlled, _python)):
        return Source(member, "", why=UNPRINTED, findings=said)
    pyproject, uv_lock = _plain_text(member.root / "pyproject.toml"), _plain_text(member.root / "uv.lock")
    head = (git(member.root, "rev-parse", "--verify", "-q", "HEAD") or "none").strip()
    settings = "\0".join([*member.withhold, "\1", *member.packages, "\2", *member.inner])
    docs = _documents(member, listed, tree)
    config = _configuration(member, listed, files, tree)
    label = f"{head}+{_digest(files, unread, pyproject, uv_lock, settings, _digest(config, {}))}"
    return Source(
        member,
        label,
        files,
        unread,
        pyproject,
        uv_lock,
        docs=docs,
        docs_label=_digest(docs, {}),
        config=config,
        findings=said,
    )


def _printable(listed: str) -> tuple[str, str]:
    """git's listing, NUL-separated, split in two: the names an answer can print as they are, and those it cannot
    (`model.CONTROL`), which are never read (`_unprinted`)."""
    names = listed.split("\0")
    if not any(map(CONTROL.search, names)):
        return listed, ""
    kept = "\0".join(name for name in names if not CONTROL.search(name))
    return kept, "\0".join(name for name in names if CONTROL.search(name))


def _unprinted(member: Member, controlled: str, wanted: Callable[[str], bool], commit: str = "") -> tuple[Finding, ...]:
    """One `unparsed` finding saying how many files of the names an answer cannot print as they are (`controlled`, as
    `_printable` gives them) the reader would have read (`wanted`: `read`'s Python, Markdown and configuration files,
    `read_at`'s Python files) are left out so, the first named escaped, at the `commit` they were read at where it is
    given (`read_at`), which every answer about the repository is at least of (`query._unparsed`): such a file may
    import its code, or be a test pytest collects. Never read, never listed unread: printed in an answer, such a name
    forged a line of it (an outside report on 0.4.1: `a\\nfake_finding.py`, not parsed, made an answer's line read
    `fake_finding.py (syntax error ...)`), sent a terminal escape sequence, or, not UTF-8, stopped the MCP server
    (probed for 0.4.1; listed unread since the code review of 0.3.0, round 2). No import of one is lost: no identifier
    holds one. Review round 1 of 0.5.4: `read_at` counted the Markdown and configuration files `read` reads too, and
    named no commit, where the files not parsed at a pin name it (`query._not_parsed`)."""
    left = [path for path, _why in _listed_files(member, controlled, wanted)]
    if not left:
        return ()
    at = f"at {commit[:12]}, " if commit else ""
    detail = f"{at}{len(left)} file(s) whose name an answer cannot print as it is, never read, e.g. {escaped(left[0])}"
    return (Finding("unparsed", member.name, 0, detail),)


def _python(path: str) -> bool:
    """Whether a path is a Python file's, which `read` and `read_at` read for the graph."""
    return path.endswith(PYTHON)


def _read_here(path: str) -> bool:
    """Whether `read` reads a file of this name: Python, Markdown, or a file that says how its code runs."""
    return _python(path) or is_markdown(path) or path.rpartition("/")[2] in NAMES


def _documents(member: Member, listed: str, tree: _Tree) -> dict[str, str]:
    """The Markdown files git lists, by path, read as the Python files are (`_listed_files`, `_Tree`), never through a
    link. One that cannot be read is left out unsaid, not listed unread, as a document is never a file of the graph,
    only a place to check."""
    found: dict[str, str] = {}
    for path, why in _listed_files(member, listed, is_markdown):
        if not why and isinstance(text := tree.text(path), str):
            found[path] = text
    return found


def _configuration(member: Member, listed: str, files: dict[str, str], tree: _Tree) -> dict[str, str]:
    """The files git lists whose name is one of codegraph's configuration names (`config.NAMES`: pytest's files, a
    project's pyproject.toml, setup.cfg and setup.py), at any depth, by path, read as the Python files are
    (`_listed_files`, `_Tree`), never through a link, a setup.py as its Python file was read. One that cannot be read
    is left out: codegraph reads a configuration it is not given as none, so what it would have declared reads as
    outside, never as a guess. Review round 1 of 0.4.0, F3: only the top's pyproject.toml and setup.py were passed, so
    a `pythonpath` in pytest.ini, tox.ini or setup.cfg, or any configuration below the top, was never read, and imports
    that resolved in 0.3.3 read as outside under 0.4.0's run path."""
    found: dict[str, str] = {}
    for path, why in _listed_files(member, listed, lambda path: path.rpartition("/")[2] in NAMES):
        if why:
            continue  # never read: a file the manifest withholds
        text = files.get(path) if path.endswith(PYTHON) else tree.text(path)
        if isinstance(text, str):
            found[path] = text
    return found


def _listed_files(member: Member, listed: str, wanted: Callable[[str], bool]) -> Iterator[tuple[str, str]]:
    """The paths in git's listing that `wanted` takes, sorted, none inside a repository of its own, each with why it is
    never read (`""` where it may be): one the manifest withholds. A name that is not UTF-8 never comes here: `read`
    leaves it out first (`_printable`). One filter for the Python files and the documents (the simplify pass over
    0.4.0)."""
    inner = tuple(f"{folder}/" for folder in member.inner)
    for path in sorted({path for path in listed.split("\0") if wanted(path) and not path.startswith(inner)}):
        if any(PurePosixPath(path).full_match(glob) for glob in member.withhold):
            yield path, WITHHELD
        else:
            yield path, ""


def contains(root: Path, change: str, pin: str) -> bool | None:
    """Whether the commit `pin` holds the commit `change` in the repository at `root`; None where git knows either
    not (a pin to a commit never fetched here). A definite answer is kept: commits do not change, and an impact asks
    once a step (the review of 0.3.0: 10 asks, 6 of them distinct, about 8 ms each)."""
    if not _revision(change) or not _revision(pin):
        return None
    if (held := _HOLDS.get((root, change, pin))) is not None:
        return held
    done = _run(root, "merge-base", "--is-ancestor", change, pin)
    if done is None or done.returncode not in (0, 1):
        return None
    if _COMMIT.fullmatch(change) and _COMMIT.fullmatch(pin):  # a branch or a tag moves: asked again each time
        _HOLDS[(root, change, pin)] = done.returncode == 0
    return done.returncode == 0


def drift(root: Path, pin: str, library: tuple[str, ...]) -> tuple[int | None, int | None, tuple[str, ...] | None]:
    """How many commits HEAD is past `pin`, how many `pin` is past HEAD (a pin newer than the checkout, or on another
    line: round 3), and which of the library's files differ between them; None where git cannot say."""
    if not _revision(pin):
        return None, None, None
    counted = (git(root, "rev-list", "--left-right", "--count", f"{pin}...HEAD") or "").split()
    changed = git(root, "diff", "--relative", "--name-only", "-z", pin, "HEAD")  # paths from the repository's folder
    ahead, behind = (
        (int(counted[0]), int(counted[1])) if len(counted) == 2 and "".join(counted).isdigit() else (None, None)
    )
    files = None if changed is None else tuple(sorted(set(changed.split("\0")) & set(library)))
    return behind, ahead, files


def history(root: Path, commit: str) -> tuple[tuple[str, ...], ...] | None:
    """The Python files each of the last `HISTORY` commits up to `commit` changed, newest first, by path from the
    repository's folder (`--relative`: a package of a monorepo reads its own); a merge left out (its files are its
    parents' changes, counted there), and a commit changing none or more than `BIG`. None where git cannot say, or
    `commit` is no whole commit id: the cache keeps it by that id, and nothing a repository names reaches git as an
    option. `--no-show-signature`: a repository's own `log.showSignature` made git run its `gpg.program` on a signed
    commit (reproduced for 0.4.0); `-z`: every path as it is, none quoted. Read only when an impact asks, never when
    the workspace opens."""
    if not _COMMIT.fullmatch(commit):
        return None
    args = ("--no-merges", "--no-renames", "--no-show-signature", "--no-color", "--relative", "--name-only", "-z")
    out = git(root, "log", *args, "--format=%x01%H", f"-n{HISTORY}", commit, "--", errors="surrogateescape")
    if out is None:
        return None
    commits: list[list[str]] = []
    for token in out.split("\0"):
        if _STARTS.fullmatch(token):
            commits.append([])
        elif commits and token:  # a commit's first path follows a newline
            commits[-1].append(token if commits[-1] else token.removeprefix("\n"))
    found = []
    for paths in commits:
        python = sorted({path for path in paths if path.endswith(PYTHON)})
        if 0 < len(python) <= BIG and (named := tuple(filter(_utf8, python))):
            found.append(named)
    return tuple(found)


@dataclass(frozen=True, slots=True, order=True)
class Change:
    """A file a diff changes, as git says: `status` its letter (`A` added, `D` deleted, `M` modified, `R` renamed, `T`
    its type changed, `U` unmerged); `path` where it is, a deleted file's own; `was` where it was, renamed; `blob` the
    blob it was and `now` the one it is (empty for none, and for the working tree's text); whether its mode changed,
    and whether git reads it as binary (no line compared); and the lines it changes, by number: `removed` in the text
    as it was, `added` in the text as it is. Numbers alone: no source text is kept."""

    path: str
    status: str
    was: str = ""
    blob: str = ""
    now: str = ""
    mode: bool = False
    binary: bool = False
    removed: tuple[int, ...] = ()
    added: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class Diff:
    """What `diff` read: the commit compared from (`base`), the commit compared to (`head`, empty for the working
    tree), each file changed, by path, and, for the working tree, the files git lists untracked and not ignored,
    which no diff shows."""

    base: str
    head: str
    changes: tuple[Change, ...]
    untracked: tuple[str, ...] = ()


def diff(root: Path, revisions: str = "HEAD") -> Diff:
    """A change, as git's diff of the repository at `root` says: `REV` (HEAD by default), the working tree against
    that commit, staged or not, with the untracked files as added; `A..B`, the commits after A up to B (HEAD for a side
    left out), from git's objects alone. Each revision becomes its whole commit id first, never one that reads as an
    option (`_revision`), and only that id reaches the diff. Comparing the working tree, every filter git's
    configuration names is turned off (`_unfiltered`). `ValueError` for a revision naming no commit, a symmetric range,
    or a diff git cannot read (a blob a partial clone lacks, never fetched)."""
    base, head = _revisions(root, revisions)
    if head:
        done = _run(root, "diff-tree", "-r", *_DIFF, "--end-of-options", base, head)
    else:
        done = _run(root, *_unfiltered(root), "diff-index", *_DIFF, "--end-of-options", base)
    if done is None or done.returncode != 0:
        said = done.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] if done is not None else []
        raise ValueError(f"git could not read the diff of {root}{f': {said[0]}' if said else ''}")
    untracked = () if head else _untracked(root)
    return Diff(base, head, _changes(done.stdout), untracked)


def blob(root: Path, name: str) -> str | None:
    """A blob's text as git keeps it, None where git has it not: `cat-file` runs no filter or textconv unless asked,
    and a blob a partial clone lacks is never fetched (`_GIT`). Only a whole object id reaches git."""
    return git(root, "cat-file", "blob", name) if _COMMIT.fullmatch(name) else None


def pyprojects(root: Path, commits: Iterable[str]) -> dict[str, str]:
    """The repository's pyproject.toml as it was at each of these commits it holds, by commit: the name a git pin may
    give it, one it had (`workspace._former`). Read from git's objects as `blobs` reads them, by one `cat-file --batch`
    that runs no filter or textconv and fetches nothing a partial clone lacks (`_GIT`), each alone where it ends whole
    (`--batch-check`, which reads no blob, ends whole there too: probed). One call whatever the commits: a git
    requirement of another project's repository is asked of every repository, and a call a commit took 74 ms for one
    commit and 374 ms for five on 20 repositories, one a repository 75-77 ms (measured for 0.4.1).
    `<commit>^{commit}:./pyproject.toml`: a commit's tree alone, and in it the file of the repository's own folder
    (`./` is read from `-C`: a package of a monorepo reads its own). Only a whole commit id reaches git, as a rev comes
    from a repository's own manifest. A commit git has not, or with no such file, is left out: git cannot say what was
    declared there."""
    wanted = sorted({one for one in commits if _COMMIT.fullmatch(one)})
    found = _contents(root, [f"{one}^{{commit}}:./pyproject.toml" for one in wanted])
    return {one: raw.decode("utf-8", "replace") for one, raw in zip(wanted, found, strict=True) if raw is not None}


def pyprojects_of(asked: list[tuple[Path, set[str]]]) -> list[dict[str, str]]:
    """`pyprojects` of each repository, by its folder and the commits asked of it, several at once, as `read_all`
    reads them: a git requirement of another project's repository is asked of every repository, a call each (77-79 ms
    on 20 repositories one after another, 14-15 ms at once; measured for 0.4.1)."""
    if not asked:
        return []
    with ThreadPoolExecutor(READERS) as pool:
        return list(pool.map(pyprojects, *zip(*asked, strict=True)))


def blobs(root: Path, names: Iterable[str]) -> dict[str, str]:
    """Each blob's text, by its id, as `blob` reads it, one id that names none left out; read by one `cat-file --batch`
    (`_contents`), where `blob` started git for each (3.6 ms a blob: `impact_of_diff` of codegraph's 3b19aae..HEAD
    took 0.71-0.75 s, then 0.42 s, the simplify pass over 0.4.1). Where the batch fails, each is read alone, so a
    missing blob is its own file's alone."""
    wanted = sorted({name for name in names if _COMMIT.fullmatch(name)})
    found = _contents(root, wanted)
    return {name: raw.decode("utf-8", "replace") for name, raw in zip(wanted, found, strict=True) if raw is not None}


def _objects(root: Path, names: list[str]) -> list[bytes | None] | None:
    """Each named object's bytes, in the order asked, by one `cat-file --batch` on a pipe of its own, None for one git
    has not or that is no blob; None for all where git ends whole, as it does at a blob a partial clone lacks (exit 128,
    probed with git 2.56), or gives other than one answer a name."""
    if not names:
        return []
    done = _run(root, "cat-file", "--batch", input="".join(f"{name}\n" for name in names).encode())
    found = _batched(done.stdout) if done is not None and done.returncode == 0 else []
    return found if len(found) == len(names) else None


def _batched(out: bytes) -> list[bytes | None]:
    """`cat-file --batch`'s answers, in order: an object as `<id> <type> <size>`, a line, then its bytes and a newline,
    None where it is no blob; `<name> missing` for one git has not, None."""
    found: list[bytes | None] = []
    at = 0
    while at < len(out):
        end = out.index(b"\n", at)
        head, at = out[at:end].split(b" "), end + 1
        if len(head) == 3:
            size = int(head[2])
            found.append(out[at : at + size] if head[1] == b"blob" else None)
            at += size + 1
        else:
            found.append(None)
    return found


def read_at(member: Member, revision: str) -> Source | None:
    """A repository's Python files and its pyproject.toml as they are at the commit `revision` names, from git's
    objects alone, read as `read` reads the working tree: what a git pin installs (`query.bump`). The names an answer
    cannot print are left out and said, its Python files alone counted, at the commit (`_unprinted`), and the files
    the manifest withholds and the folders that are repositories of their own are as there (`_listed_files`). `ls-tree`
    lists the commit's tree from the repository's folder (a package of a monorepo reads its own) and one `cat-file
    --batch` reads the blobs, with `blobs`' guards: no filter or textconv runs and no blob a partial clone lacks is
    fetched (`_GIT`); where the batch ends whole at one, each is read alone, and the one git has not here is said
    unread (`MISSING_BLOB`), as are a link (never followed) and a file not UTF-8, as `_text` says them. None where
    `revision` names no commit git has here (a pin never fetched in this clone) or reads as an option; the source's
    `commit` is the whole id it names."""
    try:
        commit = _commit(member.root, revision)
    except ValueError:
        return None
    listed = git(member.root, "ls-tree", "-r", "-z", "--end-of-options", commit, errors="surrogateescape")
    if listed is None:
        return None
    entries = {path: head.split(" ") for head, _, path in (one.partition("\t") for one in listed.split("\0")) if path}

    def python(path: str) -> bool:  # a Python file's blob, never a submodule's commit
        return _python(path) and entries[path][1] == "blob"

    names, controlled = _printable("\0".join(entries))
    said = _unprinted(member, controlled, python, commit)
    files: dict[str, str] = {}
    unread: dict[str, str] = {}
    top = entries.get("pyproject.toml", ["", ""])
    wanted = ["pyproject.toml"] if top[1] == "blob" and top[0] != _LINK_MODE else []
    for path, why in _listed_files(member, names, python):
        if why or entries[path][0] == _LINK_MODE:
            unread[path] = why or LINK
        else:
            wanted.append(path)
    for path, raw in zip(wanted, _contents(member.root, [entries[path][2] for path in wanted]), strict=True):
        text = _decoded(raw) if raw is not None else _Unread(MISSING_BLOB)
        if isinstance(text, str):
            files[path] = text
        else:
            unread[path] = text.why
    pyproject = files.pop("pyproject.toml", None)
    unread.pop("pyproject.toml", None)
    return Source(member, commit, files, unread, pyproject, findings=said)


#: A link's mode in a tree: never followed, as `_text` says.
_LINK_MODE = "120000"
#: Why a file is never read: a link, which could lead out of the repository.
LINK = "a link, never followed"
#: Why a file is never read: a folder on its way is a link that leads out of the repository (`_Tree`).
OUTSIDE = "reached through a link out of the repository, never followed"
#: Why a file is never read: no regular file, but a named pipe, a device or a socket, which a read may wait on for good.
NOT_REGULAR = "no regular file (a named pipe, a device or a socket), never read"
#: Why a file is not read where the system refused it.
UNREADABLE = "could not be read"
#: Why a file is not read, by what opening it raised before its kind could be asked: a link at its own name
#: (`O_NOFOLLOW` refuses it, ELOOP), and a Unix socket, which no open reads (EOPNOTSUPP on macOS, ENXIO on Linux;
#: review round 1 of 0.5.5: said as one that could not be read). Neither of the last two is raised opening a regular
#: file to read it.
_UNOPENED: dict[int | None, str] = {errno.ELOOP: LINK, errno.EOPNOTSUPP: NOT_REGULAR, errno.ENXIO: NOT_REGULAR}
#: Why a file of a commit is not read: a blob a partial clone lacks, never fetched (`_GIT`).
MISSING_BLOB = "git has not its text here (a partial clone's blob, never fetched)"


def _contents(root: Path, names: list[str]) -> list[bytes | None]:
    """Each named object's bytes, by one `cat-file --batch` (`_objects`); where it ends whole, as at a blob a partial
    clone lacks, each read alone, so that one is its own alone: the one fallback of `blobs`, `pyprojects` and
    `read_at` (the simplify pass of 0.5.4: each kept its own)."""
    found = _objects(root, names)
    if found is not None:
        return found
    alone = [_run(root, "cat-file", "blob", name) for name in names]
    return [done.stdout if done is not None and done.returncode == 0 else None for done in alone]


def _decoded(raw: bytes) -> str | _Unread:
    """A file's text, from the working tree (`_text`) or from git's objects (`read_at`), or why not: one decoding."""
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return _Unread("not UTF-8")


def _revisions(root: Path, given: str) -> tuple[str, str]:
    """The commits a diff compares: from, and to (empty for the working tree)."""
    if "..." in given:
        raise ValueError(f"{given!r} is a symmetric range: give A..B, A their merge base (`git merge-base A B`)")
    start, dots, end = given.partition("..")
    if not dots:
        return _commit(root, given or "HEAD"), ""
    return _commit(root, start or "HEAD"), _commit(root, end or "HEAD")


def _commit(root: Path, revision: str) -> str:
    """The whole id of the commit `revision` names; `ValueError` where it names none, or git is never given it
    (`_revision`)."""
    found = git(root, "rev-parse", "--verify", "-q", f"{revision}^{{commit}}") if _revision(revision) else None
    if not found:
        raise ValueError(f"{revision!r} names no commit in {root}")
    return found.strip()


def _revision(given: str) -> bool:
    """Whether git may be given `given` as a revision (`_REVISION`), none holding a character an answer cannot print
    as it is (`model.CONTROL`): a lone surrogate among them, which UTF-8 cannot encode, raised UnicodeEncodeError from
    the call that runs git, and `impact`'s commit alone was checked for one (the simplify pass of 0.5.5). Every
    revision a repository or a caller gives is asked so where git is given it."""
    return _REVISION.fullmatch(given) is not None and not CONTROL.search(given)


def _unfiltered(root: Path) -> tuple[str, ...]:
    """`-c` settings turning off each filter driver git's configuration names (its `clean`, `process` and `required`):
    comparing the working tree, git ran the clean or the process command a repository's attributes chose, from
    `.gitattributes` or from `.git/info/attributes`, which no option turns off (probed). `ValueError` where a driver's
    name cannot be given to `-c`, which reads its first `=` as the value's start."""
    done = _run(root, "config", "-z", "--name-only", "--get-regexp", r"^filter\.")
    if done is None or done.returncode not in (0, 1):  # 1: none is configured
        raise ValueError(f"git could not read the configuration of {root}")
    keys = done.stdout.decode("utf-8", "surrogateescape").split("\0")
    names = sorted({key.removeprefix("filter.").rpartition(".")[0] for key in keys if key.startswith("filter.")} - {""})
    if any("=" in name or not _utf8(name) for name in names):
        raise ValueError(f"a filter {root} configures cannot be turned off, so its working tree is not compared")
    settings = ("clean=", "process=", "required=false")
    return tuple(arg for name in names for setting in settings for arg in ("-c", f"filter.{name}.{setting}"))


def _untracked(root: Path) -> tuple[str, ...]:
    """The files git lists untracked and not ignored, as `read` lists them."""
    listed = git(root, "ls-files", "-z", "--others", "--exclude-standard", errors="surrogateescape")
    if listed is None:
        raise ValueError(f"git could not list the untracked files of {root}")
    return tuple(sorted(one for one in listed.split("\0") if one))


def _changes(out: bytes) -> tuple[Change, ...]:
    """Each file of the raw part with the lines its hunks change; a file listed for its stat alone, whose lines and
    mode are as they were (plumbing lists it, unrefreshed), is no change."""
    records, patch = _raw(out)
    hunks = _hunks(patch.decode("utf-8", "surrogateescape"))
    found = []
    for one in records:
        binary, removed, added = hunks.get(one.path, (False, [], []))
        if one.status == "M" and not (binary or removed or added or one.mode):
            continue
        found.append(replace(one, binary=binary, removed=tuple(removed), added=tuple(added)))
    return tuple(sorted(found))


def _raw(out: bytes) -> tuple[list[Change], bytes]:
    """The raw part's records (`:<mode> <mode> <blob> <blob> <status>`, then one path, or two for a rename or a copy,
    each ended by a NUL), and the patch after them. Read record by record, never split at every NUL: a text file may
    hold one past where git looks for binary."""
    records = []
    at = 0
    while out.startswith(b":", at):
        end = out.index(b"\0", at)
        mode, now_mode, was, now, status = out[at + 1 : end].decode("ascii").split(" ")
        paths = []
        for _ in range(2 if status[0] in "RC" else 1):
            at, end = end + 1, out.index(b"\0", end + 1)
            paths.append(out[at:end].decode("utf-8", "surrogateescape"))
        at = end + 1
        before = paths[0] if len(paths) == 2 else ""
        records.append(Change(paths[-1], status[0], before, _object(was), _object(now), mode != now_mode))
    return records, out[at + 1 :] if out.startswith(b"\0", at) else out[at:]


def _object(name: str) -> str:
    """A blob's id; empty for none (git's zeros: no file, or the working tree's, not hashed)."""
    return "" if not name.strip("0") else name


def _hunks(patch: str) -> dict[str, tuple[bool, list[int], list[int]]]:
    """Each file's part of the patch, by its path: whether git reads it as binary, and the lines it removes and adds. A
    type change is two parts of one path, joined."""
    parts: list[list[str]] = []
    for line in patch.split("\n"):
        if line.startswith("diff --git "):
            parts.append([line])
        elif parts:
            parts[-1].append(line)
    found: dict[str, tuple[bool, list[int], list[int]]] = {}
    for part in parts:
        name, binary, removed, added = _part(part)
        if name is not None:
            had = found.get(name, (False, [], []))
            found[name] = (had[0] or binary, had[1] + removed, had[2] + added)
    return found


def _part(lines: list[str]) -> tuple[str | None, bool, list[int], list[int]]:
    """One file's part of the patch: its path, whether git reads it as binary, and the numbers of the lines it removes
    (in the old text) and adds (in the new). Its header is read only before its first hunk: a removed line `-- x` is
    written `--- x` among them."""
    header: dict[str, str] = {}
    removed: list[int] = []
    added: list[int] = []
    old = new = -1
    for line in lines[1:]:
        if line.startswith("@@ ") and (hunk := _HUNK.match(line)):
            old, new = int(hunk[1]), int(hunk[2])
        elif old < 0:
            label = next((one for one in ("--- ", "+++ ", "rename to ", "Binary files ") if line.startswith(one)), "")
            header.setdefault(label, line.removeprefix(label))
        elif line.startswith("-"):
            removed.append(old)
            old += 1
        elif line.startswith("+"):
            added.append(new)
            new += 1
    return _name(lines[0], header), "Binary files " in header, removed, added


def _name(first: str, header: dict[str, str]) -> str | None:
    """The path a file's part of the patch is about: its new name, or its old one where it is deleted; a rename's new
    name where no line is compared; else the one name of git's first line, `a/<name> b/<name>` (a binary file)."""
    for label, prefix in (("+++ ", "b/"), ("--- ", "a/")):
        if (written := header.get(label, "/dev/null")) != "/dev/null":
            return _unquoted(written).removeprefix(prefix)
    if "rename to " in header:
        return _unquoted(header["rename to "])
    both = first.removeprefix("diff --git ")
    if both.startswith('"'):
        return _unquoted(both).removeprefix("a/")
    name = both[2 : 2 + (len(both) - 5) // 2]
    return name if both == f"a/{name} b/{name}" else None


def _unquoted(written: str) -> str:
    """A path as a patch writes it: as it is, less the tab git ends a name holding a space with; or, where it holds a
    quote, a backslash, a control character or a byte past ASCII, between quotes, escaped as C escapes them."""
    if not written.startswith('"'):
        return written.removesuffix("\t")
    found = bytearray()
    at = 1
    while at < len(written) and written[at] != '"':
        escaped = written[at + 1 : at + 2] if written[at] == "\\" else ""
        if not escaped:
            found += written[at].encode("utf-8", "surrogateescape")
            at += 1
        elif escaped in "01234567":
            found.append(int(written[at + 1 : at + 4], 8))
            at += 4
        else:
            found.append(_ESCAPED.get(escaped, ord(escaped)))
            at += 2
    return found.decode("utf-8", "surrogateescape")


def git(root: Path, *args: str, errors: str = "replace") -> str | None:
    """git's output in `root`, or None where it fails or is not there."""
    done = _run(root, *args)
    return done.stdout.decode("utf-8", errors) if done is not None and done.returncode == 0 else None


def _utf8(path: str) -> bool:
    try:
        path.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _run(root: Path, *args: str, input: bytes | None = None) -> subprocess.CompletedProcess[bytes] | None:
    """git run in `root`, its stdin /dev/null, never the stream an MCP server reads its requests from; given `input`,
    a pipe of its own that git reads it from."""
    try:
        return subprocess.run(
            [*_GIT, "-C", str(root), *args],
            input=input,
            stdin=subprocess.DEVNULL if input is None else None,
            capture_output=True,
            close_fds=_CLOSE_FDS,
            timeout=_GIT_TIMEOUT_S,
            check=False,
        )
    except OSError, subprocess.TimeoutExpired:
        return None


@dataclass(frozen=True, slots=True)
class _Unread:
    why: str


class _Tree:
    """A repository's working tree, its files read one at a time as git lists them, and only where the file's real
    path is under the repository's real folder: a folder on its way that is a link out of it is never followed
    (`OUTSIDE`). The read-only audit of 2026-12-23, P2: git's index listed `pkg/a.py` where `pkg` had become a link to
    a folder outside, the file's own name alone was asked whether it is a link, and the outside file's text was read
    and shown by `context`. Each folder's real path is asked once a read, as `os.path.realpath` asks the system of
    each part of a path. A link inside the repository that leads into it is followed: the file is the repository's. A
    limit, named: a folder made a link between its check and the file's opening is not seen."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self._real = Path(os.path.realpath(root))
        self._inside: dict[str, bool] = {}

    def text(self, path: str) -> str | _Unread | None:
        """The text of the file at `path`, git's, as `_text` reads it; why it is not read; None where it is gone."""
        folder = path.rpartition("/")[0]
        if (inside := self._inside.get(folder)) is None:
            inside = self._inside[folder] = Path(os.path.realpath(self.root / folder)).is_relative_to(self._real)
        return _text(self.root / path) if inside else _Unread(OUTSIDE)


def _text(path: Path) -> str | _Unread | None:
    """A file's text; why it is not read, where it is a link (which could lead out of the repository), no regular file
    or no UTF-8; None where it is gone. Opened as `codegraph.store` opens a graph (`_READ`): never through a link at its
    own name, as `O_NOFOLLOW` refuses one (ELOOP, said as the link) and, where the system has none (Windows),
    `is_symlink` asks first (asked everywhere, it cost a second `lstat` a file: the simplify pass of 0.5.5); never
    waiting (`O_NONBLOCK`); then read only where the file opened is a regular one, a socket, which no open reads,
    said so by what opening it raised (`_UNOPENED`). The read-only audit of 2026-12-23, P2: a tracked `x.py` replaced
    by a named pipe hung the open for good, opening it waiting for a writer."""
    if not _NO_FOLLOW and path.is_symlink():
        return _Unread(LINK)
    try:
        handle = os.open(path, _READ)
    except FileNotFoundError, IsADirectoryError, NotADirectoryError:
        return None
    except OSError as error:
        return _Unread(_UNOPENED.get(error.errno, UNREADABLE))
    with open(handle, "rb") as held:
        try:
            kind = stat.S_IFMT(os.fstat(handle).st_mode)
            if kind != stat.S_IFREG:  # a folder is a file gone, as git lists files alone
                return None if kind == stat.S_IFDIR else _Unread(NOT_REGULAR)
            return _decoded(held.read())
        except OSError:
            return _Unread(UNREADABLE)


def _plain_text(path: Path) -> str | None:
    if path.is_symlink() or not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8")
    except OSError, UnicodeDecodeError:
        return None


def _digest(files: dict[str, str], unread: dict[str, str], *more: str | None) -> str:
    hashed = hashlib.sha256()
    for path in sorted(files):
        hashed.update(f"{path}\0{files[path]}\0".encode("utf-8", "surrogatepass"))
    for path in sorted(unread):
        hashed.update(f"{path}\0{unread[path]}\1".encode("utf-8", "surrogatepass"))
    for text in more:
        hashed.update((text or "").encode("utf-8", "surrogatepass") + b"\2")
    return hashed.hexdigest()[:12]


def _entry_name(entry: object) -> str | None:
    """A manifest entry's name, where a repository could take it: one a folder could have (no `/`, never `.` or `..`),
    and none an answer cannot print as it is (`model.CONTROL`), as it begins every id of the repository, the rule a
    child folder's name follows. The principal audit of 2026-12-15, validated: `"bad\\u001b[31mname\\nfake"` was said
    raw, an escape sequence and a newline that forged a line of `findings`, and given a path it was a repository's."""
    name = entry.get("name") if isinstance(entry, dict) else None
    if not isinstance(name, str) or "/" in name or "\\" in name or name in ("", ".", "..") or CONTROL.search(name):
        return None
    return name


def _listed(root: Path, entry: dict[str, Any], name: str) -> Member | None:
    """The repository a manifest entry names: None where its path is no string."""
    path = entry.get("path")
    if not isinstance(path, str):
        return None
    return Member(name, (root / path).resolve(), strings(entry.get("withhold")), strings(entry.get("packages")))


def _same_folder(one: Path, other: Path) -> bool:
    """One folder, as the disk tells (`App` is `app` on a disk of no case: round 2 of 0.3.1's review)."""
    try:
        return os.path.samefile(one, other)
    except OSError:
        return one.resolve() == other.resolve()


def _carved(found: dict[str, Member], identities: dict[str, str]) -> tuple[dict[str, Member], list[Finding]]:
    """Each repository with the folders in it that are repositories of their own, so their files are read by them
    alone, withheld as they say, never twice (round 2 of 0.3.1's review: an entry for `mono/pkgA` left `mono` read
    whole, the file `pkgA` withholds among them). Told by git's own record of each folder's place in its repository,
    in the disk's case (round 3: a path in another case was not seen inside). The outer repository's imports into
    such a folder are not followed, and that is said, the folder escaped (`model.escaped`): the manifest's path names
    it, and one holding an escape sequence was said raw (the principal audit of 2026-12-15, validated)."""
    places = {name: identity.partition("\0") for name, identity in identities.items() if name in found}
    carved: dict[str, Member] = {}
    said: list[Finding] = []
    for name, member in found.items():
        common, _, prefix = places.get(name, ("", "", ""))
        inner = []
        for other, (other_common, _, other_prefix) in sorted(places.items()):
            if other != name and other_common == common and other_prefix.startswith(prefix) and other_prefix != prefix:
                folder = other_prefix.removeprefix(prefix).rstrip("/")
                inner.append(folder)
                said.append(Finding("skipped", f"{name}/{escaped(folder)}", 0, CARVED.format(other=other, name=name)))
        carved[name] = replace(member, inner=tuple(sorted(inner)))
    return carved, said


def table(value: object) -> dict[str, Any]:
    """A TOML table, or none where the value is of another shape: one repository's file of the wrong shape never
    stops the workspace (the code review of 0.3.0)."""
    return value if isinstance(value, dict) else {}


def strings(value: object) -> tuple[str, ...]:
    """A list of strings, a lone string as one (`withhold = "secret/*.py"` was split into its characters)."""
    if isinstance(value, str):
        return (value,)
    return tuple(one for one in value if isinstance(one, str)) if isinstance(value, list) else ()
