"""`python -m codegraph_rag`: each command's answer, as text and as JSON, and its exit code."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from rag_helpers import editable, repo, write

from codegraph_rag import cache, cli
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
    assert "service: now" in out and "service/service/api.py:1, 2 imports away" in out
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


def test_a_workspace_that_is_itself_a_repository_is_refused_naming_its_parent(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The read-only audit of 2026-12-23: `-C <repo>` answered "0 repositories", exit 0, with "no git repositories
    below <repo>; pass -C <folder>", which the person had just done."""
    one = repo(tmp_path, "one", {"a.py": "def f():\n    pass\n"})
    assert main(["-C", str(one), "repos"]) == USAGE
    said = capsys.readouterr()
    whole = f"{one.resolve()} is itself a git repository: give the folder that holds your repositories (its parent)"
    assert said.out == "" and whole in said.err and "pass -C" not in said.err


def test_a_search_of_a_workspace_of_no_repository_says_none_was_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The read-only audit of 2026-12-23: a search of a folder holding no repository advised other words, "Nothing
    found. Try the names the code may use", where no file was read."""
    for command in ("find", "context"):
        assert main(["-C", str(tmp_path), command, "order"]) == DONE
        out = capsys.readouterr().out
        assert out.startswith("Nothing found: no repository was read") and "Try the names" not in out, command
    repo(tmp_path, "docs", {"README.md": "# Orders\n"})  # a repository of no Python file is left out, said
    assert main(["-C", str(tmp_path), "find", "order"]) == DONE
    said = f"Nothing found: no repository was read below {tmp_path.resolve()}; its findings say what was left out."
    assert capsys.readouterr().out.strip() == said


def test_an_answer_too_long_is_cut_at_a_line_and_says_so() -> None:
    text = "\n".join("x" * 99 for _ in range(1000))
    cut = bounded(text)
    assert len(cut) <= LIMIT and cut.endswith(
        "more characters left out: ask a narrower question, or page it (limit, offset)"
    )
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


def test_an_answer_in_any_encoding_the_shell_has_is_written(workspace: Path) -> None:
    """The code review of 0.3.0, round 2: a snippet's `→` raised UnicodeEncodeError where stdout is cp1252, as on
    Windows when an agent's shell reads the answer through a pipe."""
    write(workspace / "shared", {"src/shared/arrow.py": 'def arrow():\n    """Points → there."""\n'})
    env = {**os.environ, "PYTHONIOENCODING": "cp1252"}
    done = subprocess.run(
        [sys.executable, "-m", "codegraph_rag", "-C", str(workspace), "context", "arrow"], capture_output=True, env=env
    )
    assert done.returncode == DONE, done.stderr.decode(errors="replace")
    assert "Points" in done.stdout.decode("utf-8")


def test_a_workspace_inside_a_larger_working_tree_is_the_folder_holding_repositories(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The code review of 0.3.0, round 2: under a home folder that is itself a git working tree, the workspace was
    the home folder's parent."""
    home = repo(tmp_path, "home", {"dotfile.py": ""})
    work = home / "work"
    editable(work)
    monkeypatch.chdir(work)
    assert workspace_root(None) == work.resolve()
    monkeypatch.chdir(work / "service" / "service")
    assert workspace_root(None) == work.resolve()


def test_connections_answers_in_words_and_as_records(workspace: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(workspace, capsys, "connections", "shared/src/shared/models.py::Order")
    assert code == DONE and "  service/service/orders.py:1, takes Order" in out
    code, out = run(workspace, capsys, "--json", "connections", "service/service/orders.py")
    held = json.loads(out)
    assert (held["subject"], held["kind"]) == ("service/service/orders.py", "file")
    assert [group["name"] for group in held["groups"]][:3] == ["imports", "imported by", "tests"]
    assert main(["-C", str(workspace), "connections", "Order"]) == USAGE
    assert "did you mean: shared/src/shared/models.py::Order" in capsys.readouterr().err


def test_the_three_questions_of_calls_are_one_command_each(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The owner's questions of 2026-12-08: who calls this (directly, or on through its callers, tests in or out), what
    it calls, and what a change to it affects."""
    root = editable(tmp_path)
    write(
        root / "service",
        {"service/report.py": "from shared import Order\n\n\ndef page():\n    return Order().total()\n"},
    )
    total = "shared/src/shared/models.py::Order.total"
    code, out = run(root, capsys, "callers", total)
    assert code == DONE and out.startswith(f"Who calls {total}, a definition (directly, tests left out): 1 caller(s)")
    assert "  service/service/report.py::page, 1 call away" in out
    code, out = run(root, capsys, "callers", total, "--transitive", "--tests")
    assert "(and who calls them, tests in)" in out
    code, out = run(root, capsys, "connections", "service/service/report.py::page")
    assert "\ncalls:\n" in out and f"\n  line 5 page -> {total}, as Order().total\n" in out
    code, out = run(
        root, capsys, "impact", "shared", "src/shared/models.py", "--symbol", "src/shared/models.py::Order.total"
    )
    assert (
        "service:\n  by definition, what may run or use a changed one (calls; the files to check are by file):\n"
        "    service/service/report.py::page" in out
    )
    code, out = run(root, capsys, "--json", "callers", total)
    assert [one["definition"] for one in json.loads(out)["callers"]] == ["service/service/report.py::page"]
    assert main(["-C", str(root), "callers", "total"]) == USAGE
    assert f"did you mean: {total}" in capsys.readouterr().err


def test_the_common_options_are_taken_before_or_after_the_command(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The read-only audit of 2026-12-23: `codegraph-rag -C ws callers <id> --json` was refused, "unrecognized
    arguments", as `--json`, `-C` and `--no-cache` were the program's alone."""
    asked = ["path", "service/service/orders.py", "shared/src/shared/models.py"]
    for args in (
        [*asked, "--json", "-C", str(workspace), "--no-cache"],
        ["-C", str(workspace), "--json", "--no-cache", *asked],
    ):
        assert main(args) == DONE, args
        assert json.loads(capsys.readouterr().out)[0]["takes"] == "shared/src/shared/models.py::Order", args
    assert not (workspace / ".codegraph").exists()  # `--no-cache` after the command writes nothing too
    assert main(["--json", *asked, "-C", str(workspace)]) == DONE
    assert json.loads(capsys.readouterr().out)[0]["line"] == 1
    assert main([*asked, "-C", str(workspace)]) == DONE
    assert capsys.readouterr().out.startswith("service/service/orders.py:1 takes Order")
    assert main(["bump", "service", "shared", "--json", "-C", str(workspace)]) == DONE
    assert json.loads(capsys.readouterr().out)["consumer"] == "service"


@pytest.mark.skipif(
    os.name == "nt" or os.geteuid() == 0, reason="a folder's mode refuses no write on Windows, nor root's"
)
def test_a_cache_the_question_could_not_write_is_said_on_stderr_after_the_answer(
    workspace: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review round 2 of 0.5.5: the command line opens once and exits once it answers, so a cache its question could
    not write, a history at an impact, was said by no open. Said in a line on stderr after the answer, as the findings
    word it; the answer and its exit code as they were."""
    assert run(workspace, capsys, "repos")[0] == DONE  # every cache an open builds written
    folder = cache.folder_of(workspace)
    folder.chmod(0o500)
    try:
        code = main(["-C", str(workspace), "impact", "shared", "src/shared/models.py"])
    finally:
        folder.chmod(0o755)
    out, err = capsys.readouterr()
    assert code == DONE and "service: now" in out
    detail = "rag.shared.history.json could not be written (Permission denied): built again when asked"
    assert err == f"codegraph_rag: cache: .codegraph: {detail}\n"
    assert main(["-C", str(workspace), "impact", "shared", "src/shared/models.py"]) == DONE  # written now
    assert capsys.readouterr().err == ""


def test_each_command_s_help_says_what_it_answers(capsys: pytest.CaptureFixture[str]) -> None:
    """The read-only audit of 2026-12-23: a command's own help gave its usage alone, and `impact`'s `repo` no word."""
    (commands,) = [one for one in cli._parser()._actions if isinstance(one, argparse._SubParsersAction)]
    for name, command in commands.choices.items():
        assert command.description, name
        with pytest.raises(SystemExit) as done:
            main([name, "--help"])
        assert done.value.code == DONE and command.description in capsys.readouterr().out.replace("\n", " "), name
    impact = commands.choices["impact"]
    assert all(one.help for one in impact._actions if not one.option_strings)
