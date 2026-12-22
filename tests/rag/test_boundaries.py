"""The two packages' boundary: codegraph never imports codegraph_rag, so its invariants (no I/O but `store`'s, no
command line) stand; codegraph_rag imports the standard library and codegraph alone, but for its MCP server, the
optional extra; and no repository of the owner's is named in either (the plan's rule: whatever repositories a
workspace holds are read, none is known in advance)."""

from __future__ import annotations

import ast
import subprocess
import sys
import tomllib
from pathlib import Path

SRC = Path(__file__).parents[2] / "src"
EXTRA = {"mcp", "pydantic"}
#: The standard library's modules that reach the network, none of which codegraph imports.
NETWORK = {
    "socket",
    "ssl",
    "http",
    "urllib",
    "ftplib",
    "smtplib",
    "imaplib",
    "poplib",
    "xmlrpc",
    "asyncio",
    "socketserver",
    "webbrowser",
    "wsgiref",
    "_socket",
    "_ssl",
}
#: Modules that reach the network inside standard packages that do not, by their dotted names.
NETWORK_PARTS = {"logging.handlers", "multiprocessing.connection"}


def imported(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name.split(".")[0] for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


def dotted(path: Path) -> set[str]:
    """Each module an import names, by its dotted name, and each one a `from` import's name may be."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found |= {node.module} | {f"{node.module}.{alias.name}" for alias in node.names}
    return found


def test_codegraph_never_imports_codegraph_rag() -> None:
    for path in (SRC / "codegraph").glob("*.py"):
        assert "codegraph_rag" not in imported(path), path.name


# Guards RULE-004 in docs/project-records/HARD_RULES.md.
def test_codegraph_imports_the_standard_library_alone_none_of_its_network_modules_and_declares_no_dependency() -> None:
    """v1's rule (d19c257): no dependency and no network. Every import of codegraph's is the standard library's or its
    own, none of the modules that reach the network, and the project declares no runtime dependency: the MCP server's
    are the optional extra's."""
    allowed = (set(sys.stdlib_module_names) - NETWORK) | {"codegraph"}
    for path in (SRC / "codegraph").glob("*.py"):
        assert imported(path) <= allowed, (path.name, imported(path) - allowed)
        assert not dotted(path) & NETWORK_PARTS, (path.name, dotted(path) & NETWORK_PARTS)
    project = tomllib.loads((SRC.parent / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["dependencies"] == []


# Guards RULE-004 in docs/project-records/HARD_RULES.md.
def test_importing_codegraph_loads_no_network_module() -> None:
    """A standard module that is none of the network's may load one (CPython 3.14: `logging.config` loads `socket`,
    `xml.sax.saxutils` loads `urllib.request` and `ssl`, `mailbox` loads `socket`), which no list of names keeps up
    with (round 2 of the code review of the work since 0.5.3): a fresh interpreter that imports each of codegraph's
    modules holds none of them."""
    modules = sorted(path.stem for path in (SRC / "codegraph").glob("*.py") if path.stem != "__init__")
    names = ["codegraph", *(f"codegraph.{stem}" for stem in modules)]
    code = f"import importlib, sys\nfor name in {names!r}:\n    importlib.import_module(name)\nprint(*sys.modules)"
    run = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True)
    loaded = {name.split(".")[0] for name in run.stdout.split()}
    assert not loaded & NETWORK, sorted(loaded & NETWORK)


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


def test_codegraph_rag_reads_impact_s_mapping_walk_and_steps_from_codegraph_keeping_no_copy() -> None:
    """codegraph 0.5.0, item 2 (amb #1214/#1215): codegraph's `impact` and this package's `impact_of_diff`, `callers`
    and answer by definition map a changed line and walk the uses by one rule, codegraph's (`codegraph.reach`); a copy
    here would drift from the core's (their answers were byte-identical when the rule moved)."""
    from codegraph import reach
    from codegraph_rag import calls, query

    assert (calls.Ref, calls.UseStep, calls.as_step, calls.walked) == (
        reach.Ref,
        reach.UseStep,
        reach.as_step,
        reach.walk,
    )
    assert (query.code_lines, query.innermost) == (reach.code_lines, reach.innermost)
    names = {
        node.name
        for module in ("calls.py", "query.py")
        for node in ast.walk(ast.parse((SRC / "codegraph_rag" / module).read_text(encoding="utf-8")))
        if isinstance(node, ast.FunctionDef | ast.ClassDef)
    }
    assert not names & {"Ref", "UseStep", "as_step", "_code_lines", "_innermost"}
