"""A repository's declared dependencies on the workspace's other repositories, and what each is pinned at: read from
pyproject.toml (`[project].dependencies`, its extras, `[dependency-groups]`, `[tool.uv.sources]`) and uv.lock, the
lock first, as it is what an install takes. Pure: text in, pins out.

A requirement names a repository by its distribution's name now, or by one it had: one no repository's name names now,
pinned by git, is on the repository that holds that commit and whose pyproject.toml declared that name there, as git
says (`workspace._former`, by `discover.pyprojects`); never by a folder's name or a remote's URL, which a local clone or
an ssh remote does not share. An outside report on 0.4.1: codegraph's distribution became `codegraph-ast`, and
adk-spec's pin, by the old name in its pyproject.toml and uv.lock, named no repository.

A pin says how a change reaches the consumer: a folder (`path`, `editable`, a uv `workspace` member) takes the
dependency as it is on disk, so a change reaches it at once; a git commit takes it at that commit, so a change
reaches it only once the commit holds it (`query`, by `discover.contains`); a version from an index, on a release."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Collection, Iterable, Iterator, Mapping
from typing import Any, NamedTuple
from urllib.parse import unquote

from .discover import table
from .model import Pin, PinKind, escaped
from .packages import parsed

#: The group of a pin no requirement declares, only the lock holds: a repository taken through another, installed at
#: what the consumer's own lock says (the code review of 0.3.0, round 2).
LOCKED = "lock"
#: A PEP 508 requirement's name, extras, and direct URL where one is given (`name @ git+https://...@rev`).
_REQUIREMENT = re.compile(
    r"^\s*(?P<name>[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)\s*(?:\[[^\]]*\])?\s*(?:@\s*(?P<url>[^;\s]+))?"
)


def normalized(name: str) -> str:
    """A distribution's name as PEP 503 compares them: `Shared_Lib` and `shared-lib` are one."""
    return re.sub(r"[-_.]+", "-", name).lower()


def dist_name(pyproject: str | None) -> str:
    """The repository's own distribution name, normalized; `""` where it declares none. A character an answer cannot
    print as it is (`model.CONTROL`) is escaped (`model.escaped`), as answers print it: no requirement names it either
    way."""
    name = table(parsed(pyproject).get("project")).get("name", "")
    return normalized(escaped(name)) if isinstance(name, str) else ""


class Requirement(NamedTuple):
    """A requirement as the manifest pins it: its normalized name, its group (`LOCKED` for one the lock alone holds),
    and how and at what it is pinned."""

    name: str
    group: str
    kind: PinKind
    rev: str


def requirements(pyproject: str | None, uv_lock: str | None, known: Collection[str]) -> tuple[Requirement, ...]:
    """The consumer's requirements, each pinned by the lock where it holds it, else by `[tool.uv.sources]`, else by a
    direct URL, else as a version from an index; and each the lock alone holds, one taken through another, that `known`
    (the distribution names the workspace's other repositories have now) names or that is pinned by git, which may
    name one by a name it had. The lock is read only where a declared requirement is `known` or may be pinned by git:
    none other can be another repository's (reading every lock took 0.22 s of an open, the review of 0.3.0). A
    character an answer cannot print as it is (`model.CONTROL`) in a rev, a folder or a group, and in a name the lock
    gives (`_locked`), is escaped (`model.escaped`): answers print them, in `pinned`'s pins and `workspace._former`'s
    findings, and a TOML string may hold any (an outside report on 0.4.1). git refuses a C0 one or DEL in a ref's name
    (and `discover` a rev holding whitespace; `discover.pyprojects` takes a whole commit id alone); a limit: a branch
    whose name holds one git takes (C1, a separator, a bidi control) is asked of git escaped, so its pin reads as
    unknown, never as holding a change or not (checked with git 2.56)."""
    config = parsed(pyproject)
    uv = table(table(config.get("tool")).get("uv"))
    sources = {normalized(key): value for key, value in table(uv.get("sources")).items()}
    declared = [(name, group, _sourced(sources.get(name)) or _from_url(url)) for name, group, url in _declared(config)]
    if not any(name in known or kind == "git" for name, _group, (kind, _rev) in declared):
        return ()
    locked = _locked(uv_lock)
    found = {Requirement(name, group, *(locked.get(name) or pin)) for name, group, pin in declared}
    named = {name for name, _group, _pin in declared}
    found.update(
        Requirement(name, LOCKED, kind, rev)
        for name, (kind, rev) in locked.items()
        if name not in named and (name in known or kind == "git")
    )
    return tuple(sorted({one._replace(rev=escaped(one.rev), group=escaped(one.group)) for one in found}))


def pinned(consumer: str, found: Iterable[Requirement], dists: Mapping[str, str]) -> tuple[Pin, ...]:
    """The consumer's pins on the repositories `dists` names (normalized distribution name: repository; a name one
    had too, `workspace._former`): one a requirement, in its group, and one a repository the lock alone holds, in the
    `lock` group, only where the consumer declares one. Its own distribution, which `dists` names for it, is no
    dependency."""
    on = [one for one in found if dists.get(one.name, consumer) != consumer]
    if all(one.group == LOCKED for one in on):
        return ()
    return tuple(sorted({Pin(consumer, dists[one.name], one.kind, one.rev, one.group) for one in on}))


def pins(consumer: str, pyproject: str | None, uv_lock: str | None, dists: Mapping[str, str]) -> tuple[Pin, ...]:
    """The consumer's pins on the repositories `dists` names, by their names now (`requirements`, `pinned`)."""
    others = {name for name, repo in dists.items() if repo != consumer}
    return pinned(consumer, requirements(pyproject, uv_lock, others), dists)


def _declared(config: Mapping[str, Any]) -> Iterator[tuple[str, str, str]]:
    """Each requirement as (normalized name, group, direct URL or `""`)."""
    project = table(config.get("project"))
    groups: list[tuple[str, Any]] = [("", project.get("dependencies", []))]
    groups += [(f"extra:{key}", value) for key, value in table(project.get("optional-dependencies")).items()]
    groups += [(f"group:{key}", value) for key, value in table(config.get("dependency-groups")).items()]
    for group, requirements in groups:
        for requirement in requirements if isinstance(requirements, list) else []:
            # A group may include another (`{include-group = "dev"}`): its requirements are read under their own.
            if isinstance(requirement, str) and (match := _REQUIREMENT.match(requirement)):
                yield normalized(match["name"]), group, match["url"] or ""


def _locked(uv_lock: str | None) -> dict[str, tuple[PinKind, str]]:
    """Each locked package's source, by normalized name: the commit a git source resolved to, the folder of a path
    or editable one, the version of an index's. A lock that does not parse, or is nested too deep or too large to
    read (as `packages.parsed` reads a pyproject.toml), locks nothing."""
    try:
        packages = tomllib.loads(uv_lock).get("package", []) if uv_lock else []
    except tomllib.TOMLDecodeError, RecursionError, MemoryError:
        return {}
    found: dict[str, tuple[PinKind, str]] = {}
    for package in packages if isinstance(packages, list) else []:
        if not isinstance(package, dict):  # a lock of the wrong shape (the code review of 0.3.0, round 2)
            continue
        source = package.get("source", {})
        if isinstance(package.get("name"), str) and isinstance(source, dict) and (pin := _lock_source(package, source)):
            found[normalized(escaped(package["name"]))] = pin  # as `dist_name` reads a name, so the two compare
    return found


def _lock_source(package: Mapping[str, Any], source: Mapping[str, Any]) -> tuple[PinKind, str] | None:
    if isinstance(git := source.get("git"), str):
        # `https://host/repo?rev=abc#<full commit>`: the fragment is the commit the lock resolved.
        return "git", _lock_rev(git)
    for key, kind in (("editable", "editable"), ("directory", "path"), ("path", "path"), ("virtual", "workspace")):
        if isinstance(source.get(key), str):
            return kind, str(source[key])
    if "registry" in source:
        return "index", str(package.get("version", ""))
    return None


def _lock_rev(git: str) -> str:
    """The commit a lock's git source resolved to: its URL's fragment, else its `rev` parameter alone (an outside
    review of 0.3.0, F7: `?rev=abc&subdirectory=x` took the other parameters in), decoded as a path is, so a `+`
    stays one (the review of 0.3.1, round 1). Split by hand: `urlsplit` raised on a malformed host, and one lock
    stopped the workspace."""
    location, _, fragment = git.partition("#")
    if fragment:
        return fragment
    for pair in location.partition("?")[2].split("&"):
        key, _, value = pair.partition("=")
        if key == "rev":
            return unquote(value)
    return ""


def _sourced(source: object) -> tuple[PinKind, str] | None:
    """A `[tool.uv.sources]` entry: a git repository at a commit, tag or branch; a folder; a workspace member. A list
    of them, one by marker, is no one pin: which applies depends on the platform, so it is said, never picked (the
    code review of 0.3.0: it read as a version from an index)."""
    if isinstance(source, list) and source:
        return "url", "several sources, by marker"
    if not isinstance(source, dict):
        return None
    if "git" in source:
        return "git", str(source.get("rev") or source.get("tag") or source.get("branch") or "")
    if "path" in source:
        return ("editable" if source.get("editable") else "path"), str(source["path"])
    if source.get("workspace"):
        return "workspace", ""
    return ("index", "") if "index" in source else None


def _from_url(url: str) -> tuple[PinKind, str]:
    """A direct URL's pin: `git+https://host/repo@<rev>` at its rev, `file://` a folder; none, a version from an
    index."""
    if not url:
        return "index", ""
    if url.startswith("git+"):
        location = url.removeprefix("git+").partition("#")[0]
        at = location.rpartition("@")
        return "git", at[2] if at[1] and "/" not in at[2] else ""
    return ("path", url.removeprefix("file://")) if url.startswith("file://") else ("url", url)
