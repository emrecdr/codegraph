"""Finding the workspace's repositories and reading them: with `cache`, the package's only I/O. Each repository is
read, never written: its Python files as git lists them (tracked, and untracked but not ignored), its pyproject.toml
and uv.lock. git runs with `core.fsmonitor` off, so no repository's own configuration runs a program of its choosing.

Zero configuration: every child folder of the workspace that is a git working tree is a repository, named by its
folder; a second working tree of one already found is skipped (the review of the plan: `adk_review-adk2151`, a
worktree of adk_review, would have made every import of `adk_review` ambiguous). An optional `codegraph-workspace.toml`
at the workspace's top adds repositories found elsewhere, withholds files (never read), names what a repository
exports, and leaves folders out."""

from __future__ import annotations

import hashlib
import subprocess
import tomllib
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

from codegraph.extract import PYTHON

from .model import Finding

#: The workspace's optional manifest, at its top.
MANIFEST = "codegraph-workspace.toml"
#: Why a file is listed and not read, in the package's own words.
WITHHELD = "withheld by the workspace manifest"
#: Each definite answer of `contains`, by repository, change and pin.
_HOLDS: dict[tuple[Path, str, str], bool] = {}
#: Never a repository's own choice of program: a repository's `core.fsmonitor` runs one at `git status`.
_GIT = ("git", "-c", "core.fsmonitor=false")
_GIT_TIMEOUT_S = 120
#: How many repositories are read at once: git and the disk, not Python, are what a read waits on (measured on 20
#: repositories: 105 git calls one after another took 1.6 s of a 4.5 s open from the cache).
READERS = 8


@dataclass(frozen=True, slots=True)
class Member:
    """A repository to read: its name, its folder, the files to withhold (globs), and what it exports, where the
    manifest says."""

    name: str
    root: Path
    withhold: tuple[str, ...] = ()
    packages: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Source:
    """A repository as read: its Python files' text by path, those listed but not read with why, its pyproject.toml
    and uv.lock (`None` where there is none), and the commit label they were read at."""

    member: Member
    commit: str
    files: dict[str, str] = field(default_factory=dict)
    unread: dict[str, str] = field(default_factory=dict)
    pyproject: str | None = None
    uv_lock: str | None = None


def members(root: Path) -> tuple[list[Member], list[Finding]]:
    """The workspace's repositories, by name, and the working trees skipped."""
    config = workspace_config(root)
    excluded = {name for name in config.get("workspace", {}).get("exclude", []) if isinstance(name, str)}
    found: dict[str, Member] = {}
    skipped: list[Finding] = []
    seen: dict[str, str] = {}
    children = [child for child in root.iterdir() if child.is_dir() and (child / ".git").exists()]
    children = sorted((child for child in children if child.name not in excluded), key=_main_first)
    with ThreadPoolExecutor(READERS) as pool:
        commons = list(pool.map(_common_dir, children))
    for child, common in zip(children, commons, strict=True):
        if common is None:
            continue
        if (first := seen.setdefault(common, child.name)) != child.name:
            skipped.append(Finding("worktree", child.name, 0, f"a second working tree of {first}, skipped"))
            continue
        found[child.name] = Member(child.name, child)
    for entry in config.get("repo", []):
        if member := _listed(root, entry):
            found[member.name] = member
    return [found[name] for name in sorted(found)], skipped


def read_all(members: list[Member]) -> list[Source]:
    """Each repository read, several at once, in the members' order."""
    with ThreadPoolExecutor(READERS) as pool:
        return list(pool.map(read, members))


def _main_first(child: Path) -> tuple[bool, str]:
    """A main working tree (a `.git` folder) before a linked one (a `.git` file), so the copy is the one skipped."""
    return (child / ".git").is_file(), child.name


def _common_dir(child: Path) -> str | None:
    found = git(child, "rev-parse", "--path-format=absolute", "--git-common-dir")
    return found.strip() if found is not None else None


def workspace_config(root: Path) -> dict[str, Any]:
    """The workspace's manifest, or none: a manifest that does not parse is an error the person must see."""
    path = root / MANIFEST
    if not path.is_file():
        return {}
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"{path} does not parse: {exc}") from exc


def read(member: Member) -> Source:
    """A repository's files as git lists them, and the label they were read at: HEAD's commit, with a hash of what
    was read where the working tree differs from it, so a cache of unsaved work never stands for other work."""
    listed = git(member.root, "ls-files", "-z", "--cached", "--others", "--exclude-standard") or ""
    files: dict[str, str] = {}
    unread: dict[str, str] = {}
    for path in sorted({path for path in listed.split("\0") if path.endswith(PYTHON)}):
        if any(PurePosixPath(path).full_match(glob) for glob in member.withhold):
            unread[path] = WITHHELD
        elif (text := _text(member.root / path)) is None:
            continue  # listed, but gone from the working tree
        elif isinstance(text, str):
            files[path] = text
        else:
            unread[path] = text.why
    pyproject, uv_lock = _plain_text(member.root / "pyproject.toml"), _plain_text(member.root / "uv.lock")
    head, changed = _state(member.root)
    commit = head if not changed else f"{head}+{_digest(files, unread, pyproject, uv_lock)}"
    return Source(member, commit, files, unread, pyproject, uv_lock)


def _state(root: Path) -> tuple[str, bool]:
    """HEAD's commit (`none` in a repository with no commit) and whether the working tree differs from it, from one
    `git status`."""
    status = git(root, "status", "--porcelain=v2", "--branch", "-z", "--untracked-files=normal") or ""
    entries = [entry for entry in status.split("\0") if entry]
    head = next((entry.split()[2] for entry in entries if entry.startswith("# branch.oid ")), "none")
    return ("none" if head == "(initial)" else head), any(not entry.startswith("#") for entry in entries)


def contains(root: Path, change: str, pin: str) -> bool | None:
    """Whether the commit `pin` holds the commit `change` in the repository at `root`; None where git knows either
    not (a pin to a commit never fetched here). A definite answer is kept: commits do not change, and an impact asks
    once a step (the review of 0.3.0: 10 asks, 6 of them distinct, about 8 ms each)."""
    if (held := _HOLDS.get((root, change, pin))) is not None:
        return held
    done = _run(root, "merge-base", "--is-ancestor", change, pin)
    if done is None or done.returncode not in (0, 1):
        return None
    _HOLDS[(root, change, pin)] = done.returncode == 0
    return done.returncode == 0


def drift(root: Path, pin: str, library: tuple[str, ...]) -> tuple[int | None, tuple[str, ...] | None]:
    """How many commits HEAD is past `pin`, and which of the library's files differ between them; None where git
    cannot say."""
    behind = git(root, "rev-list", "--count", f"{pin}..HEAD")
    changed = git(root, "diff", "--name-only", "-z", pin, "HEAD")
    count = int(behind) if behind and behind.strip().isdigit() else None
    files = None if changed is None else tuple(sorted(set(changed.split("\0")) & set(library)))
    return count, files


def git(root: Path, *args: str) -> str | None:
    """git's output in `root`, or None where it fails or is not there."""
    done = _run(root, *args)
    return done.stdout.decode("utf-8", "replace") if done is not None and done.returncode == 0 else None


def _run(root: Path, *args: str) -> subprocess.CompletedProcess[bytes] | None:
    try:
        return subprocess.run([*_GIT, "-C", str(root), *args], capture_output=True, timeout=_GIT_TIMEOUT_S, check=False)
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


def _listed(root: Path, entry: object) -> Member | None:
    """A repository the manifest names: a name that is one folder's (no `/`, never `.` or `..`) and a path."""
    if not isinstance(entry, dict):
        return None
    name, path = entry.get("name"), entry.get("path")
    if not isinstance(name, str) or not isinstance(path, str) or "/" in name or "\\" in name or name in ("", ".", ".."):
        return None
    withhold = tuple(glob for glob in entry.get("withhold", []) if isinstance(glob, str))
    packages = tuple(given for given in entry.get("packages", []) if isinstance(given, str))
    return Member(name, (root / path).resolve(), withhold, packages)
