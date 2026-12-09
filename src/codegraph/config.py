"""The roots a run puts on `sys.path` as the configuration a caller passes declares them, read from text alone
(codegraph opens no file): pytest's `pythonpath`, for the tests below the file that configures pytest and the files a
session of them imports (link.py's `_Index.settle`), and a packaged project's install roots, for every file of the
project, as an install puts them on the path of every run in its environment; and the folders the caller says an
environment installs for every file.

pytest's configuration is the first of its files in pytest's own order that configures it (`pytest.toml` and
`.pytest.toml`, `pytest.ini` and `.pytest.ini`, `pyproject.toml`'s `[tool.pytest]` or `[tool.pytest.ini_options]`,
`tox.ini`'s `[pytest]`, `setup.cfg`'s `[tool:pytest]`, as pytest 9.2's `CONFIG_LOADERS_BY_NAME`), the nearest folder
up from a test, its `pythonpath` relative to that folder. A project is the nearest folder up from a file holding a
`pyproject.toml` or a `setup.py`, packaged only where its `pyproject.toml` has a `[build-system]` or it has a
`setup.py`, as uv installs a project only then; a `setup.py` in a package's folder that calls no `setup` of setuptools'
or distutils' is a module of the package, no project's (0.4.1, `_module_of`). Its roots are those its backend names
(setuptools' `package-dir` and `packages.find`, hatch's wheel `packages`, poetry's `from`, uv_build's `module-root`,
setup.cfg's `package_dir` and `packages.find`, a literal `package_dir` in setup.py), else `src` where it holds Python,
else its own folder.
Measured for 0.4.0 against CPython (the prototype's options.py): arjancodes-examples' and ruview's tests and scripts
reached their own `src` this way, 146 imports read as outside or ambiguous before.

The members of a uv workspace are installed together, into one environment (`_workspaces`). A root `pyproject.toml`'s
`[tool.uv.workspace]` names them (its `members` globs, less its `exclude` globs, each a folder holding a
`pyproject.toml`), and the roots of each member uv installs, read as above, are on the path of every member's files and
of the root's own. uv installs a member that is packaged, or that a workspace project requires, building it though it
declares no build system; one neither packaged nor required is virtual, never installed (uv 0.13.13, its lock saying
`editable` or `virtual`; adk-review's measurement, amb #1190: arjancodes-examples' 2025/workspaces read three imports
of `core` and `summarizer`, members its root requires, as outside, as each member read its own roots alone). A limit:
a file that does not parse declares nothing, so what it would have answered reads as outside, never as a guess."""

from __future__ import annotations

import ast
import configparser
import re
import shlex
import tomllib
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any

from .extract import _parsed
from .model import listable
from .uses import _chain

_Parts = tuple[str, ...]
_Reader = Callable[[str], list[str] | None]


@dataclass(frozen=True)
class Roots:
    """What the configuration declares, each folder from the tree's top as its parts: by the folder of the file that
    configures pytest, its `pythonpath`; by a project's folder, its install roots, none where it is not packaged, and
    each installed member's of a uv workspace it is a member or the root of; and the folders on every file's path."""

    pytest: Mapping[_Parts, tuple[_Parts, ...]] = field(default_factory=dict)
    projects: Mapping[_Parts, tuple[_Parts, ...]] = field(default_factory=dict)
    installed: tuple[_Parts, ...] = ()


def declared(config: Mapping[str, str], python: Iterable[str], installed: Iterable[str] = ()) -> Roots:
    """The roots `config`, each configuration file's text by its path, declares in a tree of the `python` files, and
    the `installed` folders. A path git would not list, or of another name, is no configuration and is not read; nor
    is a module of a package that is named setup.py (`_module_of`)."""
    files = [PurePosixPath(path) for path in python]
    folders = {one.parent.parts for one in files}
    packages = {one.parent.parts for one in files if one.name == "__init__.py"}
    by_folder: dict[_Parts, dict[str, str]] = defaultdict(dict)
    for path, text in config.items():
        if not isinstance(text, str):
            raise TypeError(f"the configuration {path!r} is text, not {type(text).__name__}")
        held = PurePosixPath(path)
        if listable(path) and held.name in NAMES and not _module_of(held, text, packages):
            by_folder[held.parent.parts][held.name] = text
    pytest: dict[_Parts, tuple[_Parts, ...]] = {}
    projects: dict[_Parts, tuple[_Parts, ...]] = {}
    for folder, texts in sorted(by_folder.items()):
        if (entries := _pytest(texts)) is not None:
            pytest[folder] = _within(folder, entries)
        if "pyproject.toml" in texts or "setup.py" in texts:
            projects[folder] = _within(folder, _installs(folder, texts, folders))
    return Roots(pytest, _workspaces(by_folder, projects, folders), _within((), _folders(installed)))


def _module_of(held: PurePosixPath, text: str, packages: set[_Parts]) -> bool:
    """Whether a `setup.py` is a module of its package, no project's: in a folder holding an `__init__.py`, and calling
    no `setup` of setuptools' or distutils' (0.4.1, `_calls_setup`). netlens's src/netlens/geoip/setup.py, which
    downloads databases, put its folder on the path of its package's files, where CPython, the project's install root
    on the path, imports none by a single name; ruview's archive/v1/setup.py, beside an `__init__.py` too, calls
    setuptools' `setup(package_dir={"": "."})`, and read as no project, 139 imports its install reaches read as outside
    (the corpus diff of 0.4.1). One that does not parse calls none."""
    if held.name != "setup.py" or held.parent.parts not in packages:
        return False
    tree = _parsed(text)[0]
    return tree is None or not _calls_setup(tree)


#: The modules whose `setup` installs a project: setuptools', and distutils' (setuptools provides it on Python 3.12 on).
_SETUPS = frozenset({"setuptools", "distutils.core"})


def _calls_setup(tree: ast.Module) -> bool:
    """Whether a setup.py calls setuptools' or distutils' `setup` by a name an import binds to it: `setup()` after
    `from setuptools import setup`, `setuptools.setup()` after `import setuptools`, `core.setup()` after `from distutils
    import core`, each as it binds it (`as`). Any call whose last name was `setup` made a project before:
    `django.setup()` in a package's setup.py put its folder on the path of each file there (review round 1 of 0.4.1)."""
    functions, modules = set(), set()
    nodes = list(ast.walk(tree))
    for node in nodes:
        if isinstance(node, ast.ImportFrom) and not node.level and node.module:
            functions |= {
                one.asname or one.name for one in node.names if node.module in _SETUPS and one.name == "setup"
            }
            modules |= {one.asname or one.name for one in node.names if f"{node.module}.{one.name}" in _SETUPS}
        elif isinstance(node, ast.Import):
            modules |= {one.asname or one.name for one in node.names if one.name in _SETUPS}
    called = (_chain(node.func) for node in nodes if isinstance(node, ast.Call))
    return any(one is not None and _setup(one, functions, modules) for one in called)


def _setup(callee: tuple[str, ...], functions: set[str], modules: set[str]) -> bool:
    """Whether a callee's parts name `setup` through a name bound to it, or to a module holding it."""
    if len(callee) == 1:
        return callee[0] in functions
    return callee[-1] == "setup" and ".".join(callee[:-1]) in modules


def _folders(installed: Iterable[str]) -> list[str]:
    if isinstance(installed, str):  # a string is no list of folders: each of its letters would be one
        raise TypeError("the installed folders are a list of paths, not one string")
    found = []
    for one in installed:
        if not isinstance(one, str):
            raise TypeError(f"an installed folder is a path, not {type(one).__name__}")
        if listable(one):
            found.append(one)
    return found


def _within(folder: _Parts, entries: Iterable[str]) -> tuple[_Parts, ...]:
    """Each entry, a folder relative to `folder`, from the tree's top, in order and once; one that is absolute or
    leaves the top is no folder of the tree and is left out."""
    found = (_joined(folder, entry) for entry in entries)
    return tuple(dict.fromkeys(one for one in found if one is not None))


def _joined(folder: _Parts, entry: str) -> _Parts | None:
    if entry.startswith("/") or "\\" in entry or ":" in entry:
        return None
    held = list(folder)
    for part in entry.split("/"):
        if part == ".." and not held:
            return None
        if part == "..":
            held.pop()
        elif part not in ("", "."):
            held.append(part)
    return tuple(held)


def _pytest(texts: Mapping[str, str]) -> list[str] | None:
    """pytest's `pythonpath` where a file of the folder configures pytest, the first in pytest's order; None where
    none does."""
    for name, read in _PYTEST:
        if name in texts and (entries := read(texts[name])) is not None:
            return entries
    return None


def _toml(text: str) -> dict[str, Any]:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError, RecursionError, MemoryError:
        return {}


def _ini(text: str) -> configparser.ConfigParser | None:
    held = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        held.read_string(text)
    except configparser.Error:
        return None
    return held


def _table(held: object, key: str) -> dict[str, Any]:
    value = held.get(key) if isinstance(held, dict) else None
    return value if isinstance(value, dict) else {}


def _at(held: object, *keys: str) -> dict[str, Any]:
    """The table at `keys`, each a table's key; empty where one is missing or no table."""
    for key in keys:
        held = _table(held, key)
    return held if isinstance(held, dict) else {}


def _paths(value: object) -> list[str]:
    """A `paths` setting as pytest reads it: a string split as a shell splits it, or a list of strings."""
    if isinstance(value, str):
        try:
            return shlex.split(value)
        except ValueError:
            return []
    return [one for one in value if isinstance(one, str)] if isinstance(value, list) else []


def _pytest_toml(text: str) -> list[str]:
    """`pytest.toml`: always pytest's configuration, its `[pytest]` table's."""
    return _paths(_table(_toml(text), "pytest").get("pythonpath"))


def _pyproject_pytest(text: str) -> list[str] | None:
    tool = _table(_toml(text), "tool")
    if "pytest" not in tool:
        return None
    table = _table(tool, "pytest")
    held = _table(table, "ini_options") if "ini_options" in table else table
    return _paths(held.get("pythonpath"))


def _ini_section(section: str, always: bool = False) -> _Reader:
    """A reader of an ini file's pytest section; `always` for `pytest.ini`, pytest's configuration with no section."""

    def read(text: str) -> list[str] | None:
        held = _ini(text)
        if held is None or not held.has_section(section):
            return [] if always else None
        return _paths(held.get(section, "pythonpath", fallback=""))

    return read


#: pytest's files in the order pytest 9.2 reads them (`CONFIG_LOADERS_BY_NAME`), each with its reader.
_PYTEST: tuple[tuple[str, _Reader], ...] = (
    ("pytest.toml", _pytest_toml),
    (".pytest.toml", _pytest_toml),
    ("pytest.ini", _ini_section("pytest", always=True)),
    (".pytest.ini", _ini_section("pytest", always=True)),
    ("pyproject.toml", _pyproject_pytest),
    ("tox.ini", _ini_section("pytest")),
    ("setup.cfg", _ini_section("tool:pytest")),
)
#: The files read as configuration, by name.
NAMES = frozenset({name for name, _ in _PYTEST} | {"setup.py"})


def _installs(folder: _Parts, texts: Mapping[str, str], folders: set[_Parts], packaged: bool = False) -> list[str]:
    """A project's install roots, relative to its folder: none where it is not packaged, unless it is installed all the
    same (`packaged`), as uv installs a workspace member a workspace project requires."""
    pyproject = _toml(texts.get("pyproject.toml", ""))
    if not packaged and "build-system" not in pyproject and "setup.py" not in texts:
        return []
    named = _backend(pyproject) + _setup_cfg(texts.get("setup.cfg", "")) + _setup_py(texts.get("setup.py", ""))
    if named:
        return named
    src = (*folder, "src")
    return ["src"] if any(one[: len(src)] == src for one in folders) else [""]


def _backend(pyproject: dict[str, Any]) -> list[str]:
    """The roots `pyproject.toml`'s build backend names."""
    tool = _table(pyproject, "tool")
    setuptools = _table(tool, "setuptools")
    found = [one for one in [_table(setuptools, "package-dir").get("")] if isinstance(one, str)]
    found += _paths(_at(setuptools, "packages", "find").get("where"))
    hatch = _at(tool, "hatch", "build", "targets", "wheel").get("packages")
    found += [str(PurePosixPath(one).parent) for one in _paths(hatch)]
    found += [one.get("from", "") for one in _poetry(tool) if isinstance(one.get("from", ""), str)]
    if _table(pyproject, "build-system").get("build-backend") == "uv_build":
        root = _at(tool, "uv", "build-backend").get("module-root", "src")
        found += [root] if isinstance(root, str) else []
    return found


def _poetry(tool: dict[str, Any]) -> list[dict[str, Any]]:
    packages = _table(tool, "poetry").get("packages")
    return [one for one in packages if isinstance(one, dict)] if isinstance(packages, list) else []


def _setup_cfg(text: str) -> list[str]:
    """setup.cfg's `[options] package_dir` root (`= src`) and `[options.packages.find] where`."""
    held = _ini(text) if text else None
    if held is None:
        return []
    found = []
    for line in held.get("options", "package_dir", fallback="").splitlines():
        name, equals, root = line.partition("=")
        if equals and not name.strip():
            found.append(root.strip())
    return found + held.get("options.packages.find", "where", fallback="").split()


def _setup_py(text: str) -> list[str]:
    """A literal `package_dir={"": "src"}` in setup.py's text, wherever it is written."""
    tree = _parsed(text)[0] if text else None
    found = []
    for node in ast.walk(tree) if tree is not None else ():
        if isinstance(node, ast.keyword) and node.arg == "package_dir" and isinstance(node.value, ast.Dict):
            for key, value in zip(node.value.keys, node.value.values, strict=True):
                if isinstance(key, ast.Constant) and key.value == "" and isinstance(value, ast.Constant):
                    found += [value.value] if isinstance(value.value, str) else []
    return found


def _workspaces(
    by_folder: Mapping[_Parts, Mapping[str, str]], projects: Mapping[_Parts, tuple[_Parts, ...]], folders: set[_Parts]
) -> dict[_Parts, tuple[_Parts, ...]]:
    """Each project's install roots, and for each member of a uv workspace and its root, every installed member's too,
    the root's among them: one `uv sync` or another installs each, editable, into the workspace's one environment
    (uv 0.13.13: the root's `uv sync` installs what the root requires, `--all-packages` every member it would build).
    A member uv installs is packaged (`projects` holds its roots), or required by a workspace project, which uv builds
    with setuptools though it declares no build system, its root `src` where it holds Python (the `.pth` it writes);
    a project no member glob matches keeps its own environment."""
    found = dict(projects)
    for root, texts in sorted(by_folder.items()):
        workspace = _at(_toml(texts.get("pyproject.toml", "")), "tool", "uv", "workspace")
        if not workspace:
            continue
        members = [root, *_members(root, workspace, by_folder)]
        required = {name for member in members for name in _requires(by_folder[member])}
        shared: list[_Parts] = []
        for member in members:
            own = projects.get(member, ())
            if not own and _name(by_folder[member]) in required:
                own = _within(member, _installs(member, by_folder[member], folders, packaged=True))
            shared += own
        for member in members:
            found[member] = tuple(dict.fromkeys((*found.get(member, ()), *shared)))
    return found


def _members(root: _Parts, workspace: dict[str, Any], by_folder: Mapping[_Parts, Mapping[str, str]]) -> list[_Parts]:
    """The folders below `root` holding a `pyproject.toml` that its `members` globs match and its `exclude` globs do
    not, each glob relative to the root, `*` a folder's name and `**` any folders, as uv reads them."""
    included, excluded = _strings(workspace.get("members")), _strings(workspace.get("exclude"))
    found = []
    for folder, texts in sorted(by_folder.items()):
        if len(folder) <= len(root) or folder[: len(root)] != root or "pyproject.toml" not in texts:
            continue
        held = PurePosixPath(*folder[len(root) :])
        if _matched(held, included) and not _matched(held, excluded):
            found.append(folder)
    return found


def _matched(held: PurePosixPath, globs: list[str]) -> bool:
    return any(held.full_match(PurePosixPath(one).as_posix()) for one in globs if one.strip("./"))


def _strings(value: object) -> list[str]:
    return [one for one in value if isinstance(one, str)] if isinstance(value, list) else []


#: A requirement's name, as PEP 508 writes it first.
_REQUIREMENT = re.compile(r"\s*([A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?)")


def _requires(texts: Mapping[str, str]) -> set[str]:
    """The normalized names a project requires, from every list uv syncs from: its dependencies, its extras, its
    dependency groups and uv's own `dev-dependencies` (uv 0.13.13 locks a member any of them names `editable`)."""
    pyproject = _toml(texts.get("pyproject.toml", ""))
    project = _table(pyproject, "project")
    lists = [project.get("dependencies"), _at(pyproject, "tool", "uv").get("dev-dependencies")]
    lists += [*_table(project, "optional-dependencies").values(), *_table(pyproject, "dependency-groups").values()]
    return {_normal(held[1]) for one in lists for line in _strings(one) if (held := _REQUIREMENT.match(line))}


def _name(texts: Mapping[str, str]) -> str:
    named = _table(_toml(texts.get("pyproject.toml", "")), "project").get("name")
    return _normal(named) if isinstance(named, str) else ""


def _normal(name: str) -> str:
    """A distribution's name as PEP 503 compares it: `Core_Lib` and `core-lib` are one."""
    return re.sub(r"[-_.]+", "-", name).lower()
