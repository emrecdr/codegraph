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

SCRIPTS = {"codegraph-rag": "codegraph_rag.cli:main", "codegraph-mcp": "codegraph_rag.cli:serve"}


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


def test_the_server_s_script_without_the_extra_says_how_to_install_it() -> None:
    """The read-only audit of 2026-12-23, P2: `codegraph-mcp` is installed without the extra `[mcp]` too, and run so
    it failed with a traceback, ModuleNotFoundError from the server's imports. It says how to install the extra, as
    README's install line writes it, exit 2. Run in a process of its own, where no module of the extra is loaded
    yet, each made unimportable as where it is not installed."""
    module, _, name = SCRIPTS["codegraph-mcp"].partition(":")
    code = (
        "import importlib, sys\n"
        "sys.modules.update(mcp=None, pydantic=None)\n"
        f"getattr(importlib.import_module({module!r}), {name!r})([])\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False, timeout=60)
    install = 'pip install "codegraph-ast[mcp] @ git+https://github.com/emrecdr/codegraph"'
    assert (done.returncode, done.stdout) == (2, "")
    assert done.stderr.startswith("codegraph-mcp: ") and done.stderr.endswith(f": install the extra: {install}\n")
    assert "Traceback" not in done.stderr


@pytest.mark.parametrize("blocked", ["pydantic_core", "anyio", "codegraph_rag.mcp_server"])
def test_the_server_s_script_says_how_to_install_a_dependency_of_the_extra_and_raises_a_module_of_its_own(
    blocked: str,
) -> None:
    """Review round 2 of 0.5.5: a dependency of the extra's modules missing (pydantic_core, anyio, starlette, httpx)
    raised a traceback, as the line was said only where the missing module was `mcp` or `pydantic` itself. Any module
    the server's import misses is the extra's to install, but one of this distribution's own, a defect of ours, which
    is raised as it is. Each blocked in a process of its own, as where it is not installed."""
    pytest.importorskip("mcp")
    module, _, name = SCRIPTS["codegraph-mcp"].partition(":")
    code = (
        "import importlib, sys\n"
        f"sys.modules[{blocked!r}] = None\n"
        f"getattr(importlib.import_module({module!r}), {name!r})([])\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False, timeout=60)
    install = 'pip install "codegraph-ast[mcp] @ git+https://github.com/emrecdr/codegraph"'
    if blocked.startswith("codegraph_rag"):
        assert done.returncode == 1 and "Traceback" in done.stderr and f"import of {blocked} halted" in done.stderr
        return
    assert (done.returncode, done.stdout, "Traceback" in done.stderr) == (2, "", False)
    assert done.stderr.startswith(f"codegraph-mcp: import of {blocked} halted")
    assert done.stderr.endswith(f": install the extra: {install}\n")


@pytest.mark.parametrize("module", ["codegraph_rag", "codegraph_rag.mcp_server"])
def test_run_as_a_module_the_usage_says_python_m(module: str) -> None:
    """Run with `python -m`, the usage line gives that form, which is how a checkout without the scripts runs it."""
    if module.endswith("mcp_server"):
        pytest.importorskip("mcp")
    done = subprocess.run([sys.executable, "-m", module, "--help"], capture_output=True, text=True, check=False)
    assert (done.returncode, done.stdout.startswith(f"usage: python -m {module} ")) == (0, True)
