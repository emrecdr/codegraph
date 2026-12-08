"""`python -m codegraph_rag`: each command's answer, as text and as JSON, and its exit code."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from rag_helpers import editable

from codegraph_rag.cli import DONE, NONE, USAGE, main, workspace_root
from codegraph_rag.render import LIMIT, bounded


@pytest.fixture
def workspace(tmp_path: Path) -> Path:
    return editable(tmp_path)


def run(workspace: Path, capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str]:
    code = main(["-C", str(workspace), *args])
    return code, capsys.readouterr().out


def test_each_command_answers_in_words(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(workspace, capsys, "repos")
    assert code == DONE and "- service on shared, by editable ../shared" in out
    code, out = run(workspace, capsys, "dependents", "shared")
    assert "- service, by editable at ../shared" in out
    code, out = run(workspace, capsys, "impact", "shared", "src/shared/models.py")
    assert "service: now" in out and "service/service/api.py, 2 import(s) away" in out
    code, out = run(workspace, capsys, "path", "service/service/api.py", "shared/src/shared/models.py")
    assert "service/service/orders.py:1 takes Order from shared/src/shared/models.py" in out
    code, out = run(workspace, capsys, "find", "customer", "order")
    assert out.startswith("1. shared/src/shared/models.py - Order")
    code, out = run(workspace, capsys, "context", "customer", "order", "--limit", "1")
    assert "```python\nclass Order:" in out
    code, out = run(workspace, capsys, "findings")
    assert code == DONE and out.startswith("No findings")


def test_json_holds_the_records(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(workspace, capsys, "--json", "path", "service/service/orders.py", "shared/src/shared/models.py")
    assert code == DONE
    assert json.loads(out) == [
        {
            "ambiguous": False,
            "line": 1,
            "source": "service/service/orders.py",
            "takes": "shared/src/shared/models.py::Order",
            "target": "shared/src/shared/models.py",
        }
    ]


def test_no_chain_and_a_repository_not_there_are_said_by_the_exit_code(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out = run(workspace, capsys, "path", "shared/src/shared/models.py", "service/service/api.py")
    assert code == NONE and out.startswith("No chain of imports")
    assert main(["-C", str(workspace), "dependents", "nosuch"]) == USAGE
    assert "no repository 'nosuch'" in capsys.readouterr().err


def test_the_workspace_is_the_folder_holding_the_repository_one_is_in(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(workspace / "service" / "service")
    assert workspace_root(None) == workspace.resolve()
    monkeypatch.chdir(workspace)
    assert workspace_root(None) == workspace.resolve()


def test_an_answer_too_long_is_cut_at_a_line_and_says_so() -> None:
    text = "\n".join("x" * 99 for _ in range(1000))
    cut = bounded(text)
    assert len(cut) <= LIMIT and cut.endswith("more characters left out: ask a narrower question")
    assert bounded("short") == "short"


def test_the_workspace_of_a_repository_with_a_submodule_is_still_the_folder_above_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The code review of 0.3.0: a submodule's `.git` file at the repository's top made the repository the workspace."""
    app = editable(tmp_path) / "service"
    (app / "vendor").mkdir()
    (app / "vendor" / ".git").write_text("gitdir: ../.git/modules/vendor\n")
    monkeypatch.chdir(app)
    assert workspace_root(None) == tmp_path.resolve()
