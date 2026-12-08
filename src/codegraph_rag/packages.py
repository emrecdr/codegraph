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
    what it exports is read by its layout, as a tool installing it would fail and say so."""
    if not pyproject:
        return {}
    try:
        return tomllib.loads(pyproject)
    except tomllib.TOMLDecodeError:
        return {}


def exported(pyproject: str | None, paths: Iterable[str], given: Sequence[str] = ()) -> Exported:
    """What the repository with these files exports. `given` (the workspace manifest's `packages`) names the roots
    itself, as paths in the repository: a package's folder (`src/shared`) or a module's file (`tool.py`)."""
    python = sorted(path for path in paths if path.endswith(PYTHON))
    config = parsed(pyproject)
    roots = list(given) or _configured(config) or _laid_out(python, config)
    found: dict[str, set[str]] = {}
    for root in sorted(set(roots)):
        name = stem_of(root) if root.endswith(PYTHON) else PurePosixPath(root).name
        under = [root] if root.endswith(PYTHON) else [path for path in python if path.startswith(f"{root}/")]
        files = {path for path in under if path in python and not looks_like_test(path)}
        if name.isidentifier() and files:
            found.setdefault(name, set()).update(files)
    return Exported(tuple(sorted(found)), tuple(sorted(set().union(*found.values()))))


def _configured(config: Mapping[str, Any]) -> list[str]:
    """The roots the build configuration names, the first backend that names any."""
    tool = config.get("tool", {})
    hatch = tool.get("hatch", {}).get("build", {}).get("targets", {}).get("wheel", {}).get("packages")
    if isinstance(hatch, list):
        return [one.strip("/") for one in hatch if isinstance(one, str)]
    poetry = tool.get("poetry", {}).get("packages")
    if isinstance(poetry, list):
        return [_poetry_root(one) for one in poetry if isinstance(one, dict) and isinstance(one.get("include"), str)]
    if config.get("build-system", {}).get("build-backend") == "uv_build":
        backend = tool.get("uv", {}).get("build-backend", {})
        name = backend.get("module-name") or _module_name(config)
        return [_joined(str(backend.get("module-root", "src")), str(name))] if name else []
    return _setuptools(tool.get("setuptools", {}))


def _poetry_root(entry: Mapping[str, Any]) -> str:
    return _joined(str(entry.get("from", "")), str(entry["include"]))


def _setuptools(setuptools: Mapping[str, Any]) -> list[str]:
    """setuptools' explicit `packages` and `py-modules`, under `package-dir`'s root; `find` is read as the layout."""
    folder = setuptools.get("package-dir", {}).get("", "") if isinstance(setuptools.get("package-dir"), dict) else ""
    packages = setuptools.get("packages")
    roots = [_joined(folder, name.split(".")[0]) for name in packages] if isinstance(packages, list) else []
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
    return str(config.get("project", {}).get("name", "")).replace("-", "_").replace(".", "_")


def _joined(folder: str, name: str) -> str:
    return f"{folder.strip('/')}/{name}" if folder.strip("/") else name
