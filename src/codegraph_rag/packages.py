"""What a repository exports: the top-level packages another repository can import, and the files under them. Read
from pyproject.toml's build configuration where it says (hatch, setuptools, poetry, uv's own backend), else from the
layout. A dependency's tests, scripts and examples are never exported: in a graph of two repositories they would
answer the consumer's own imports (the review of the plan: `app/utils.py` in two repositories made a consumer's
`from app.utils import f` ambiguous). Pure: text in, names out."""

from __future__ import annotations

import tomllib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from codegraph import looks_like_test
from codegraph.extract import PYTHON
from codegraph.model import stem_of

#: Folders at a repository's top that hold no library, whatever they contain.
NOT_LIBRARY = frozenset(
    {"tests", "test", "docs", "doc", "scripts", "examples", "example", "benchmarks", "build", "dist"}
)


@dataclass(frozen=True, slots=True)
class Exported:
    """The import names a repository exports, and the files under them, by path in the repository."""

    packages: tuple[str, ...] = ()
    library: tuple[str, ...] = ()


def parsed(pyproject: str | None) -> dict[str, Any]:
    """pyproject.toml's tables, or none where there is no file or it does not parse: a repository that cannot say
    what it exports is read by its layout, as a tool installing it would fail and say so. A text nested too deep or
    too large to read does not parse either, as codegraph's own configuration reader takes it (`config._toml`): the
    read-only audit of 2026-12-23 found `tomllib`'s RecursionError on a deep nest of arrays stopped the workspace."""
    if not pyproject:
        return {}
    try:
        return tomllib.loads(pyproject)
    except tomllib.TOMLDecodeError, RecursionError, MemoryError:
        return {}


def exported(pyproject: str | None, paths: Iterable[str], given: Sequence[str] = ()) -> Exported:
    """What the repository with these files exports. `given` (the workspace manifest's `packages`) names the roots
    itself, as paths in the repository: a package's folder (`src/shared`) or a module's file (`tool.py`)."""
    python = sorted(path for path in paths if path.endswith(PYTHON))
    held = frozenset(python)  # looked up once a file under a root: in the list, 5,000 under one took 0.09 s (0.4.1)
    config = parsed(pyproject)
    roots = list(given) or _configured(config) or _laid_out(python, config)
    found: dict[str, set[str]] = {}
    # A root written with a slash, `src/shop/`, is the folder, whoever names it (an outside review of 0.3.0, F5).
    for root in sorted({one.strip("/") for one in roots}):
        name = stem_of(root) if root.endswith(PYTHON) else PurePosixPath(root).name
        under = [root] if root.endswith(PYTHON) else [path for path in python if path.startswith(f"{root}/")]
        files = {path for path in under if path in held and not looks_like_test(path)}
        if name.isidentifier() and files:
            found.setdefault(name, set()).update(files)
    return Exported(tuple(sorted(found)), tuple(sorted(set().union(*found.values()))))


def _configured(config: Mapping[str, Any]) -> list[str]:
    """The roots the build configuration names, the first backend that names any; a table of another shape is none
    (the code review of 0.3.0: one raised AttributeError, and the whole workspace with it)."""
    hatch = _at(config, "tool", "hatch", "build", "targets", "wheel", "packages")
    if isinstance(hatch, list):
        return [one for one in hatch if isinstance(one, str)]
    poetry = _at(config, "tool", "poetry", "packages")
    if isinstance(poetry, list):
        return [_poetry_root(one) for one in poetry if _poetry_entry(one)]
    if _at(config, "build-system", "build-backend") == "uv_build":
        names = _at(config, "tool", "uv", "build-backend", "module-name") or _module_name(config)
        root = _at(config, "tool", "uv", "build-backend", "module-root")
        folder = root if isinstance(root, str) else "src"
        # A dotted name is a namespace's module, `ns.pkg`, imported by its top `ns`; a list, several (round 3).
        given = [names] if isinstance(names, str) else [one for one in names if isinstance(one, str)]
        return [_joined(folder, one.split(".")[0]) for one in given if one]
    setuptools = _at(config, "tool", "setuptools")
    return _setuptools(setuptools) if isinstance(setuptools, dict) else []


def _at(config: Mapping[str, Any], *keys: str) -> Any:
    """The value at `keys`, each a table's key, or None where one is missing or no table."""
    held: Any = config
    for key in keys:
        if not isinstance(held, dict):
            return None
        held = held.get(key)
    return held


def _poetry_entry(entry: object) -> bool:
    """A Poetry package entry of the shape Poetry reads: an `include` and, where given, a `from`, both strings."""
    return isinstance(entry, dict) and isinstance(entry.get("include"), str) and isinstance(entry.get("from", ""), str)


def _poetry_root(entry: Mapping[str, Any]) -> str:
    return _joined(entry.get("from", ""), entry["include"])


def _setuptools(setuptools: Mapping[str, Any]) -> list[str]:
    """setuptools' explicit `packages` and `py-modules`, under `package-dir`'s root; `find` is read as the layout."""
    folder = _at(setuptools, "package-dir", "")
    folder = folder if isinstance(folder, str) else ""
    packages = setuptools.get("packages")
    listed = packages if isinstance(packages, list) else []
    roots = [_joined(folder, name.split(".")[0]) for name in listed if isinstance(name, str)]  # round 3: a table
    modules = setuptools.get("py-modules")
    if isinstance(modules, list):
        roots += [_joined(folder, f"{name}.py") for name in modules if isinstance(name, str)]
    return roots


def _laid_out(python: Sequence[str], config: Mapping[str, Any]) -> list[str]:
    """By the layout: each folder under `src/` that holds Python (a namespace package too); else each top-level folder
    with an `__init__.py`; else a top-level module named as the distribution (`six.py`)."""
    under_src = {PurePosixPath(path).parts[1] for path in python if path.startswith("src/") and path.count("/") >= 2}
    if found := sorted(f"src/{name}" for name in under_src if name not in NOT_LIBRARY):
        return found
    tops = {path.split("/")[0] for path in python if path.count("/") == 1 and path.endswith("/__init__.py")}
    if found := sorted(name for name in tops if name not in NOT_LIBRARY):
        return found
    module = _module_name(config)
    return [f"{module}.py"] if module and f"{module}.py" in python else []


def _module_name(config: Mapping[str, Any]) -> str:
    """The import name a distribution's own name gives, as the build backends derive it: `my-tool` is `my_tool`."""
    name = _at(config, "project", "name")
    return name.replace("-", "_").replace(".", "_") if isinstance(name, str) else ""


def _joined(folder: str, name: str) -> str:
    return f"{folder.strip('/')}/{name}" if folder.strip("/") else name
