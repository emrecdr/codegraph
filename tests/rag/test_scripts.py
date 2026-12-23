"""The two console scripts the distribution installs, so that `uvx --from git+...@<tag> codegraph-mcp --root
<workspace>` runs the server with no environment to manage (the audit of 0.4.0: there were none)."""

from __future__ import annotations

import inspect
import shutil
import subprocess
import sys
import sysconfig
import tomllib
from importlib.metadata import entry_points
from pathlib import Path

import pytest

SCRIPTS = {"codegraph-rag": "codegraph_rag.cli:main", "codegraph-mcp": "codegraph_rag.mcp_server:main"}


def test_the_project_declares_the_command_line_and_the_server_as_scripts() -> None:
    project = tomllib.loads((Path(__file__).parents[2] / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["scripts"] == SCRIPTS


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_each_installed_script_is_a_main_that_takes_no_argument_and_answers_help(name: str) -> None:
    """A console script calls its function with no argument and exits with what it returns: the command line's exit
    code, or None, 0, for the server."""
    if name == "codegraph-mcp":
        pytest.importorskip("mcp")
    (script,) = [
        one for one in entry_points(group="console_scripts", name=name) if one.dist and one.dist.name == "codegraph-ast"
    ]
    assert script.value == SCRIPTS[name]
    inspect.signature(script.load()).bind()
    found = shutil.which(name, path=sysconfig.get_path("scripts"))
    assert found is not None
    done = subprocess.run([found, "--help"], capture_output=True, text=True, check=False, timeout=60)
    # its usage names the script it ran as, never `python -m ...` (the README front page of 0.4.1)
    assert (done.returncode, done.stdout.startswith(f"usage: {name} ")) == (0, True)


@pytest.mark.parametrize("module", ["codegraph_rag", "codegraph_rag.mcp_server"])
def test_run_as_a_module_the_usage_says_python_m(module: str) -> None:
    """Run with `python -m`, the usage line gives that form, which is how a checkout without the scripts runs it."""
    if module.endswith("mcp_server"):
        pytest.importorskip("mcp")
    done = subprocess.run([sys.executable, "-m", module, "--help"], capture_output=True, text=True, check=False)
    assert (done.returncode, done.stdout.startswith(f"usage: python -m {module} ")) == (0, True)
