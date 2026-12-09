"""Finding the workspace's repositories and reading them: with `cache`, the package's only I/O. Each repository is
read, never written: its Python and Markdown files as git lists them (tracked, and untracked but not ignored), and the
files that say how its code runs, at any depth (codegraph's `config.NAMES`); its pyproject.toml and uv.lock; and, once
an impact asks, which Python files its last commits changed (`history`). git runs with no optional lock and
`core.fsmonitor` off, and never as `git status`, which rewrites the index and runs the repository's own hooks and
filters (the code review of 0.3.0): no repository's configuration runs a program of its choosing, and nothing in a
repository is written. A revision a repository names (a pin) never reaches git as an option.

Zero configuration: every child folder of the workspace that is a git working tree is a repository, named by its
folder; a second working tree of one already found is skipped (the review of the plan: `adk_review-adk2151`, a
worktree of adk_review, would have made every import of `adk_review` ambiguous). An optional `codegraph-workspace.toml`
at the workspace's top names repositories first: found elsewhere, or a child folder under another name, each with the
files it withholds (never read) and what it exports; it leaves folders out too. A repository it names inside another
is read by it alone: the outer repository's imports into it are not followed, and a finding says so (a limit)."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tomllib
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any

from codegraph.config import NAMES
from codegraph.extract import PYTHON

from .docs import is_markdown
from .model import Finding

#: The workspace's optional manifest, at its top.
MANIFEST = "codegraph-workspace.toml"
#: Why a file is listed and not read, in the package's own words.
WITHHELD = "withheld by the workspace manifest"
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
#: Never a repository's own choice of program (its `core.fsmonitor`), and no lock or index written.
_GIT = (_PROGRAM, "--no-optional-locks", "-c", "core.fsmonitor=false")
#: A revision git may be given: never one that reads as an option (`--output=...` wrote any file, the code review of
#: 0.3.0), nor one holding a space or a NUL.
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
    and uv.lock (`None` where there is none), the commit label they were read at, its Markdown files' text by
    path (`docs`), which `docs.py` links to the code and nothing else reads, with a label of their own (`docs_label`,
    a hash of them), and the text of the files that say how its code runs, by path (`config`, `_configuration`)."""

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


def members(root: Path) -> tuple[list[Member], list[Finding]]:
    """The workspace's repositories, by name, and the folders left out: the manifest's entries first, which claim
    their repositories and names, then each child folder none claims. An entry for a repository found as a folder
    configures it, by the entry's name (an outside review of 0.3.0, F2: read as a copy instead, the repository lost
    its `withhold`); a name the manifest claims is never another folder's, even where git cannot read the entry's
    (the review of 0.3.1, round 1: that folder was read without the entry's `withhold`); a second working tree of a
    repository already read is skipped. Every folder left out is said."""
    if not root.is_dir():
        raise ValueError(f"{root} is no folder")
    config = workspace_config(root)
    found, claimed, skipped, names = _listed_members(root, config)
    excluded = set(strings(table(config.get("workspace")).get("exclude")))
    # A link among them is never followed (round 3): it could lead to any repository on the disk.
    children = [child for child in root.iterdir() if _plain_folder(child) and (child / ".git").exists()]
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
    return [carved[name] for name in sorted(carved)], sorted([*skipped, *said])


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
            skipped.append(Finding("skipped", MANIFEST, 0, f"entry {number} has no name a folder could have, left out"))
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
    """The workspace's manifest, or none: a manifest that does not parse is an error the person must see."""
    path = root / MANIFEST
    if not path.is_file():
        return {}
    try:
        return table(tomllib.loads(path.read_text(encoding="utf-8")))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{path} does not parse: {exc}") from exc


def read(member: Member) -> Source:
    """A repository's files as git lists them, and the label they were read at: HEAD's commit and a hash of what was
    read and of what the manifest withholds or names, so a cache stands only for what this read holds (the code review
    of 0.3.0: a label from `git status`, taken after the read, named an edit undone in between, and ignored a file
    withheld since). The Markdown files it reads have a label of their own, a hash of them, so a document edited since
    is linked again and nothing else is built again (the simplify pass over 0.4.0: in the one label, a README edited
    rebuilt the repository's graph, words, fingerprints and links). The files that say how its code runs are in the
    code's label, so a graph is built again when one changes (review round 1 of 0.4.0, F3). `why` says why it could not
    be read, where git refused it."""
    listed = git(member.root, "ls-files", "-z", "--cached", "--others", "--exclude-standard", errors="surrogateescape")
    if listed is None:
        return Source(member, "", why="git could not list its files")
    files: dict[str, str] = {}
    unread: dict[str, str] = {}
    for path, why in _listed_files(member, listed, lambda path: path.endswith(PYTHON)):
        if why:
            unread[path] = why
        elif (text := _text(member.root / path)) is None:
            continue  # listed, but gone from the working tree
        elif isinstance(text, str):
            files[path] = text
        else:
            unread[path] = text.why
    pyproject, uv_lock = _plain_text(member.root / "pyproject.toml"), _plain_text(member.root / "uv.lock")
    head = (git(member.root, "rev-parse", "--verify", "-q", "HEAD") or "none").strip()
    settings = "\0".join([*member.withhold, "\1", *member.packages, "\2", *member.inner])
    docs = _documents(member, listed)
    config = _configuration(member, listed, files)
    label = f"{head}+{_digest(files, unread, pyproject, uv_lock, settings, _digest(config, {}))}"
    return Source(
        member, label, files, unread, pyproject, uv_lock, docs=docs, docs_label=_digest(docs, {}), config=config
    )


def _documents(member: Member, listed: str) -> dict[str, str]:
    """The Markdown files git lists, by path, read as the Python files are (`_listed_files`), never a link. One that
    cannot be read is left out unsaid, not listed unread, as a document is never a file of the graph, only a place to
    check."""
    found: dict[str, str] = {}
    for path, why in _listed_files(member, listed, is_markdown):
        if not why and isinstance(text := _text(member.root / path), str):
            found[path] = text
    return found


def _configuration(member: Member, listed: str, files: dict[str, str]) -> dict[str, str]:
    """The files git lists whose name is one of codegraph's configuration names (`config.NAMES`: pytest's files, a
    project's pyproject.toml, setup.cfg and setup.py), at any depth, by path, read as the Python files are
    (`_listed_files`), never a link, a setup.py as its Python file was read. One that cannot be read is left out:
    codegraph reads a configuration it is not given as none, so what it would have declared reads as outside, never as
    a guess. Review round 1 of 0.4.0, F3: only the top's pyproject.toml and setup.py were passed, so a `pythonpath` in
    pytest.ini, tox.ini or setup.cfg, or any configuration below the top, was never read, and imports that resolved in
    0.3.3 read as outside under 0.4.0's run path."""
    found: dict[str, str] = {}
    for path, why in _listed_files(member, listed, lambda path: path.rpartition("/")[2] in NAMES):
        if why:
            continue  # never read: a name that is not UTF-8, or a file the manifest withholds
        text = files.get(path) if path.endswith(PYTHON) else _text(member.root / path)
        if isinstance(text, str):
            found[path] = text
    return found


def _listed_files(member: Member, listed: str, wanted: Callable[[str], bool]) -> Iterator[tuple[str, str]]:
    """The paths in git's listing that `wanted` takes, sorted, none inside a repository of its own, each with why it is
    never read (`""` where it may be): a name that is not UTF-8 (it decoded to U+FFFD and was dropped: round 2), or
    one the manifest withholds. One filter for the Python files and the documents (the simplify pass over 0.4.0)."""
    inner = tuple(f"{folder}/" for folder in member.inner)
    for path in sorted({path for path in listed.split("\0") if wanted(path) and not path.startswith(inner)}):
        if not _utf8(path):
            yield path, "a name that is not UTF-8"
        elif any(PurePosixPath(path).full_match(glob) for glob in member.withhold):
            yield path, WITHHELD
        else:
            yield path, ""


def contains(root: Path, change: str, pin: str) -> bool | None:
    """Whether the commit `pin` holds the commit `change` in the repository at `root`; None where git knows either
    not (a pin to a commit never fetched here). A definite answer is kept: commits do not change, and an impact asks
    once a step (the review of 0.3.0: 10 asks, 6 of them distinct, about 8 ms each)."""
    if not _REVISION.fullmatch(change) or not _REVISION.fullmatch(pin):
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
    if not _REVISION.fullmatch(pin):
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


def _run(root: Path, *args: str) -> subprocess.CompletedProcess[bytes] | None:
    """git run in `root`, its stdin /dev/null, never the stream an MCP server reads its requests from."""
    try:
        return subprocess.run(
            [*_GIT, "-C", str(root), *args],
            stdin=subprocess.DEVNULL,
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


def _text(path: Path) -> str | _Unread | None:
    """A Python file's text; why it is not read, where it is a link (which could lead out of the repository) or no
    UTF-8; None where it is gone."""
    if path.is_symlink():
        return _Unread("a link, never followed")
    try:
        return path.read_bytes().decode("utf-8-sig")
    except FileNotFoundError, IsADirectoryError, NotADirectoryError:
        return None
    except UnicodeDecodeError:
        return _Unread("not UTF-8")
    except OSError:
        return _Unread("could not be read")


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
    """A manifest entry's name, where it is one a folder could have (no `/`, never `.` or `..`)."""
    name = entry.get("name") if isinstance(entry, dict) else None
    if not isinstance(name, str) or "/" in name or "\\" in name or name in ("", ".", ".."):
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
    such a folder are not followed, and that is said."""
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
                detail = f"read as the repository {other}, which the workspace manifest names: {name}'s imports into it"
                detail += " are not followed"
                said.append(Finding("skipped", f"{name}/{folder}", 0, detail))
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
