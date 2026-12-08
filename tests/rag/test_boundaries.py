"""The two packages' boundary: codegraph never imports codegraph_rag, so its invariants (no I/O but `store`'s, no
command line) stand; codegraph_rag imports the standard library and codegraph alone, but for its MCP server, the
optional extra; and no repository of the owner's is named in either (the plan's rule: whatever repositories a
workspace holds are read, none is known in advance)."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

SRC = Path(__file__).parents[2] / "src"
EXTRA = {"mcp", "pydantic"}


def imported(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


def test_codegraph_never_imports_codegraph_rag() -> None:
    for path in (SRC / "codegraph").glob("*.py"):
        assert "codegraph_rag" not in imported(path), path.name


def test_codegraph_rag_imports_the_standard_library_and_codegraph_and_its_server_the_extra() -> None:
    allowed = set(sys.stdlib_module_names) | {"codegraph", "codegraph_rag"}
    for path in (SRC / "codegraph_rag").glob("*.py"):
        extra = EXTRA if path.name == "mcp_server.py" else set()
        assert imported(path) <= allowed | extra, (path.name, imported(path) - allowed - extra)


def test_no_repository_of_the_owner_s_is_named_in_either_package() -> None:
    for path in [*(SRC / "codegraph").glob("*.py"), *(SRC / "codegraph_rag").glob("*.py")]:
        code = "\n".join(
            node.value
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and not _docstring(node)
        )
        for name in ("adk_spec", "adk-spec", "adk_review", "adk-review", "playground"):
            assert name not in code, (path.name, name)


def _docstring(node: ast.Constant) -> bool:
    return "\n" in node.value or len(node.value) > 60
