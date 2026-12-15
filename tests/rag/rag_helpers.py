"""Workspaces of real git repositories in a temporary folder: discovery, commit labels, pins and the cache all ask
git, so the tests give them git. A repository's files are inline text, as codegraph's own tests give theirs."""

from __future__ import annotations

import ast
import importlib.util
import subprocess
from pathlib import Path
from types import ModuleType

#: An author for test commits, so no machine's own configuration is needed (CI's runners have none).
_AUTHOR = ("-c", "user.name=codegraph tests", "-c", "user.email=tests@codegraph.invalid", "-c", "commit.gpgsign=false")


def git(root: Path, *args: str) -> str:
    done = subprocess.run(["git", *_AUTHOR, "-C", str(root), *args], capture_output=True, check=True)
    return done.stdout.decode().strip()


def repo(workspace: Path, name: str, files: dict[str, str], *, commit: bool = True) -> Path:
    """A repository `name` in the workspace holding `files`, committed unless told otherwise."""
    root = workspace / name
    root.mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    write(root, files)
    if commit:
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "files")
    return root


def write(root: Path, files: dict[str, str]) -> None:
    for path, text in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode())


def commit(root: Path, files: dict[str, str], message: str = "change") -> str:
    """Commit `files` written over the repository's own; the new commit."""
    write(root, files)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", message)
    return git(root, "rev-parse", "HEAD")


def partial_clone(source: Path, root: Path) -> Path:
    """A clone of `source` at `root` that holds no blob and checks nothing out (`--filter=blob:none`): git fetches a
    blob it lacks when it needs it, wherever a transport is allowed."""
    git(source, "config", "uploadpack.allowFilter", "true")
    subprocess.run(
        ["git", "clone", "-q", "--no-checkout", "--filter=blob:none", source.as_uri(), str(root)],
        capture_output=True,
        check=True,
    )
    return root


def tripwire(folder: Path, name: str, *, then: str) -> tuple[Path, Path]:
    """A program at `folder/name` that leaves a marker, `folder/ran`, wherever it runs, then runs `then`: a program a
    repository configures, which nothing the package runs may start. It runs by its shebang, on POSIX alone."""
    script, marker = folder / name, folder / "ran"
    script.write_text(f"#!/bin/sh\ntouch {marker}\n{then}\n")
    script.chmod(0o755)
    return script, marker


def text_of(result: object) -> str:
    """The text blocks of an MCP tool's result, as a client reads them."""
    return "\n".join(getattr(block, "text", "") for block in getattr(result, "content", ()))


SHARED = {
    # a packaged library (a `[build-system]`), as uv installs no other: its tests import it from src/ (0.4.0)
    "pyproject.toml": (
        '[project]\nname = "Shared_Lib"\n\n'
        '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n\n'
        '[tool.hatch.build.targets.wheel]\npackages = ["src/shared"]\n'
    ),
    "src/shared/__init__.py": '"""The shared library."""\nfrom .models import Order\n',
    "src/shared/models.py": (
        'class Order:\n    """A customer order, with its lines and total."""\n\n'
        "    def total(self):\n        return 0\n"
    ),
    "src/shared/tests/test_inside.py": "from shared.models import Order\n",
    "tests/test_models.py": "from shared.models import Order\n",
}


def service(*dependencies: str) -> dict[str, str]:
    """A consumer of shared-lib, declared as `dependencies` (PEP 508 requirements)."""
    declared = ", ".join(f'"{one}"' for one in dependencies)
    return {
        "pyproject.toml": f'[project]\nname = "service"\ndependencies = [{declared}]\n',
        "service/__init__.py": "",
        "service/orders.py": "from shared import Order\n\n\nclass Big(Order):\n    pass\n",
        "service/api.py": "from service.orders import Big\n",
        "tests/test_orders.py": "from service.orders import Big\n",
        # Named for shared's models.py, but imports none of it: no link (a name alone crosses no repository).
        "tests/test_models.py": "import service.orders\n",
        "tests/test_shared.py": "import shared.models\n",
    }


def editable(workspace: Path) -> Path:
    """A workspace of shared and a service that takes it as an editable folder: a change reaches it at once."""
    repo(workspace, "shared", SHARED)
    files = service("shared-lib")
    files["pyproject.toml"] += '[tool.uv.sources]\nshared-lib = { path = "../shared", editable = true }\n'
    repo(workspace, "service", files)
    return workspace


def made_of(module: ModuleType) -> set[str]:
    """Every module of either package that `module`'s code imports, however it is written: `from .x import y`, `from
    codegraph.x import y`, `import codegraph.x`, and a submodule taken from its package, `from . import x` or `from
    codegraph import x`; but the packages themselves, whose `__init__.py` imports every public module. The tests that
    every module a cache's or a record's code imports keys it read `ImportFrom` with a module alone, and passed over the
    other forms (the principal audit of 2026-12-15, validated)."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(Path(module.__file__ or "").read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            written = "." * node.level + (node.module or "")
            base = importlib.util.resolve_name(written, module.__package__) if node.level else written
            found |= {base, *(f"{base}.{alias.name}" for alias in node.names if _submodule(base, alias.name))}
    return {name for name in found if name.startswith("codegraph") and name not in ("codegraph", "codegraph_rag")}


def _submodule(package: str, name: str) -> bool:
    """Whether `package.name` is a module, as `from package import name` may take one."""
    spec = importlib.util.find_spec(package)
    return (
        spec is not None
        and spec.submodule_search_locations is not None
        and (importlib.util.find_spec(f"{package}.{name}") is not None)
    )
