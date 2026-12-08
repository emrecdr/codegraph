"""A repository's declared dependencies on the workspace's other repositories, and what each is pinned at: read from
pyproject.toml (`[project].dependencies`, its extras, `[dependency-groups]`, `[tool.uv.sources]`) and uv.lock, the
lock first, as it is what an install takes. Pure: text in, pins out.

A pin says how a change reaches the consumer: a folder (`path`, `editable`, a uv `workspace` member) takes the
dependency as it is on disk, so a change reaches it at once; a git commit takes it at that commit, so a change
reaches it only once the commit holds it (`query`, by `discover.contains`); a version from an index, on a release."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterator, Mapping
from typing import Any
from urllib.parse import unquote

from .discover import table
from .model import Pin, PinKind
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
    """The repository's own distribution name, normalized; `""` where it declares none."""
    name = table(parsed(pyproject).get("project")).get("name", "")
    return normalized(name) if isinstance(name, str) else ""


def pins(consumer: str, pyproject: str | None, uv_lock: str | None, dists: Mapping[str, str]) -> tuple[Pin, ...]:
    """The consumer's pins on the repositories `dists` names (normalized distribution name: repository), one a
    declaring group, each by the lock where it holds the dependency, else by `[tool.uv.sources]`, else by a direct
    URL, else as a version from an index; and a pin in the `lock` group for each repository the lock alone holds,
    one taken through another. Its own distribution, which `dists` names for it, is no dependency."""
    config = parsed(pyproject)
    declared = [(name, group, url) for name, group, url in _declared(config) if dists.get(name, consumer) != consumer]
    if not declared:
        return ()  # the lock is read only where a repository is declared (0.22 s of an open, the review of 0.3.0)
    uv = table(table(config.get("tool")).get("uv"))
    sources = {normalized(key): value for key, value in table(uv.get("sources")).items()}
    locked = _locked(uv_lock)
    found = set()
    for name, group, url in declared:
        kind, rev = locked.get(name) or _sourced(sources.get(name)) or _from_url(url)
        found.add(Pin(consumer, dists[name], kind, rev, group))
    named = {name for name, _group, _url in declared}
    for name, (kind, rev) in locked.items():  # what it installs through another repository: its lock says at what
        if name not in named and dists.get(name, consumer) != consumer:
            found.add(Pin(consumer, dists[name], kind, rev, LOCKED))
    return tuple(sorted(found))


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
    or editable one, the version of an index's."""
    try:
        packages = tomllib.loads(uv_lock).get("package", []) if uv_lock else []
    except tomllib.TOMLDecodeError:
        return {}
    found: dict[str, tuple[PinKind, str]] = {}
    for package in packages if isinstance(packages, list) else []:
        if not isinstance(package, dict):  # a lock of the wrong shape (the code review of 0.3.0, round 2)
            continue
        source = package.get("source", {})
        if isinstance(package.get("name"), str) and isinstance(source, dict) and (pin := _lock_source(package, source)):
            found[normalized(package["name"])] = pin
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
