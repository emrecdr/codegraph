"""The files that usually change with a changed one, from the repository's history, never the graph: read with git
only when an impact is asked, kept in the cache by HEAD's commit, and listed apart from what the graph finds."""

from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path

import pytest
from rag_helpers import commit, editable, git, repo

from codegraph import VERSION
from codegraph_rag import CoChange, Workspace, discover, impact, render
from codegraph_rag.cache import folder_of
from codegraph_rag.cli import main
from codegraph_rag.discover import BIG, history
from codegraph_rag.query import Impact, RepoImpact

#: lib's files at its first commit: `c.py` and `tests/test_a.py` import `a.py`, the graph lists them for it.
LIB = {
    "pkg/__init__.py": "",
    "pkg/b.py": "B = 0\n",
    "pkg/c.py": "from pkg.a import A\n",
    "pkg/d.py": "D = 0\n",
    "pkg/e.py": "E = 0\n",
    "pkg/f.py": "F = 0\n",
    "tests/test_a.py": "from pkg.a import A\n",
}


def changes(root: Path, *commits: tuple[str, ...]) -> None:
    """One commit for each tuple, changing those of lib's files (a new one defines `A`)."""
    for number, paths in enumerate(commits, 1):
        commit(root, {path: f"{LIB.get(path, 'A = 0\n')}N = {number}\n" for path in paths})


def lib(tmp_path: Path) -> Path:
    """`pkg/a.py` changed in five commits: with `b.py` in three (0.6), with its importer `c.py` and its test in three,
    with `e.py` in three before it was deleted, with `f.py` in two (0.4), with `d.py` in one."""
    root = repo(tmp_path, "lib", LIB)
    changes(
        root,
        ("pkg/a.py", "pkg/b.py", "pkg/c.py", "pkg/e.py"),
        ("pkg/a.py", "pkg/b.py", "pkg/c.py", "pkg/e.py", "tests/test_a.py"),
        ("pkg/a.py", "pkg/b.py", "pkg/e.py", "pkg/f.py", "tests/test_a.py"),
        ("pkg/a.py", "pkg/c.py", "pkg/d.py", "pkg/f.py"),
        ("pkg/a.py", "tests/test_a.py"),
    )
    git(root, "rm", "-q", "pkg/e.py")
    git(root, "commit", "-q", "-m", "e is gone")
    return root


def test_history_lists_each_commit_s_python_files_but_merges_and_commits_of_more_than_big(tmp_path: Path) -> None:
    """The measurement of 0.4.0: a commit of more than 30 Python files (a reformat, a move) says nothing of which
    belong together, as ROSE leaves out large transactions; a merge's files are its parents' changes, counted there."""
    root = repo(tmp_path, "r", {"a.py": "", "README.md": ""})
    commit(root, {"a.py": "x = 1\n", "b.py": "", "notes.txt": "n\n"})
    commit(root, {"README.md": "words\n"})
    git(root, "checkout", "-q", "-b", "side")
    commit(root, {"c.py": ""})
    git(root, "checkout", "-q", "main")
    commit(root, {"b.py": "y = 1\n", "s.pyi": ""})
    git(root, "merge", "-q", "--no-ff", "side", "-m", "merge")
    commit(root, {f"many/m{n:02}.py": "" for n in range(BIG + 1)})
    commit(root, {f"many/m{n:02}.py": "x = 1\n" for n in range(BIG)})
    found = history(root, git(root, "rev-parse", "HEAD"))
    assert found is not None
    assert sorted(found) == [
        ("a.py",),
        ("a.py", "b.py"),
        ("b.py", "s.pyi"),
        ("c.py",),
        tuple(f"many/m{n:02}.py" for n in range(BIG)),
    ]


def test_history_reads_a_repository_rooted_below_its_git_top_by_its_own_paths(tmp_path: Path) -> None:
    """A package of a monorepo is a repository of its own (`members`): its history is its folder's, by its paths."""
    root = repo(tmp_path, "mono", {"pkg/a.py": "", "pkg/b.py": "", "other/c.py": "", "top.py": ""})
    commit(root, {"pkg/a.py": "x = 1\n", "other/c.py": "x = 1\n"})
    found = history(root / "pkg", git(root, "rev-parse", "HEAD"))
    assert found is not None and sorted(found) == [("a.py",), ("a.py", "b.py")]


def test_history_takes_a_whole_commit_id_alone(tmp_path: Path) -> None:
    """Its key in the cache: a branch moves, and a revision a repository could name never reaches git as an option."""
    root = repo(tmp_path, "r", {"a.py": ""})
    written = tmp_path / "pwned.txt"
    assert history(root, "HEAD") is None
    assert history(root, f"--output={written}") is None
    assert history(root, "0" * 40) is None
    assert not written.exists()


@pytest.mark.skipif(os.name == "nt", reason="a program runs by its shebang on POSIX alone")
def test_history_runs_no_program_a_repository_names_to_check_signatures(tmp_path: Path) -> None:
    """Reproduced for 0.4.0: a repository's `log.showSignature` made `git log` run its own `gpg.program` on a signed
    commit; no repository's configuration runs a program of its choosing."""
    root = repo(tmp_path, "r", {"a.py": ""})
    marker = tmp_path / "ran"
    program = tmp_path / "gpg"
    program.write_text(f"#!/bin/sh\ntouch {marker}\nexit 1\n")
    program.chmod(0o755)
    signed = tmp_path / "signed.txt"
    signed.write_text(
        f"tree {git(root, 'rev-parse', 'HEAD^{tree}')}\nparent {git(root, 'rev-parse', 'HEAD')}\n"
        "author t <t@t.invalid> 1700000000 +0000\ncommitter t <t@t.invalid> 1700000000 +0000\n"
        "gpgsig -----BEGIN PGP SIGNATURE-----\n \n iQEzBAABCAAdFiEE\n -----END PGP SIGNATURE-----\n\nsigned\n"
    )
    head = git(root, "hash-object", "-t", "commit", "-w", str(signed))
    git(root, "update-ref", "HEAD", head)
    git(root, "config", "gpg.program", str(program))
    git(root, "config", "log.showSignature", "true")
    git(root, "log", "-1", "--format=%H")  # the probe: git itself runs it
    assert marker.exists()
    marker.unlink()
    assert history(root, head) == (("a.py",),)
    assert not marker.exists()


def test_impact_lists_apart_the_files_that_usually_change_with_a_changed_one(tmp_path: Path) -> None:
    """Support 2 and confidence 0.5, measured for 0.4.0. Never a file the graph lists already (`c.py` imports the
    change, `test_a.py` is its test), nor one the repository no longer holds (`e.py`); never among `files` or
    `tests`. `d.py` changed in two commits: with `c.py` and `f.py` in both, with `a.py` and `b.py` in one, no rule."""
    lib(tmp_path)
    workspace = Workspace.open(tmp_path)
    (found,) = impact(workspace, {"lib": ["pkg/a.py"]}).repos
    assert found.changed_with == (CoChange("lib/pkg/b.py", 3, 5, "lib/pkg/a.py"),)
    assert [one.file for one in found.files] == ["lib/pkg/c.py"]
    assert found.tests == ("lib/tests/test_a.py",)
    (found,) = impact(workspace, {"lib": ["pkg/d.py"]}).repos
    assert found.changed_with == (
        CoChange("lib/pkg/c.py", 2, 2, "lib/pkg/d.py"),
        CoChange("lib/pkg/f.py", 2, 2, "lib/pkg/d.py"),
    )


def test_the_strongest_five_are_listed_strongest_first_and_a_changed_file_never(tmp_path: Path) -> None:
    """With several changed files, each listed file by its strongest rule (`x5.py`: with `y.py` in 4 of its 5
    commits, not with `a.py` in 2 of its 3), and the changed file it comes from; ties by name."""
    others = tuple(f"pkg/x{n}.py" for n in range(7))
    root = repo(tmp_path, "lib", {"pkg/__init__.py": "", "pkg/y.py": ""})
    changes(root, ("pkg/a.py", "pkg/y.py", *others), ("pkg/a.py", "pkg/y.py", *others), ("pkg/a.py", "pkg/x6.py"))
    changes(root, ("pkg/y.py", "pkg/x5.py"), ("pkg/y.py", "pkg/x5.py"))
    (found,) = impact(Workspace.open(tmp_path), {"lib": ["pkg/a.py", "pkg/y.py"]}).repos
    assert found.changed_with == (
        CoChange("lib/pkg/x6.py", 3, 3, "lib/pkg/a.py"),
        CoChange("lib/pkg/x5.py", 4, 5, "lib/pkg/y.py"),
        CoChange("lib/pkg/x0.py", 2, 3, "lib/pkg/a.py"),
        CoChange("lib/pkg/x1.py", 2, 3, "lib/pkg/a.py"),
        CoChange("lib/pkg/x2.py", 2, 3, "lib/pkg/a.py"),
    )


def test_history_is_the_changed_repository_s_alone(tmp_path: Path) -> None:
    """A consumer's history says what changes with its own files, not with a dependency's: never read for it."""
    editable(tmp_path)
    found = impact(Workspace.open(tmp_path), {"shared": ["src/shared/models.py"]})
    assert {one.repo: one.changed_with for one in found.repos}["service"] == ()
    assert (folder_of(tmp_path) / "rag.shared.history.json").is_file()
    assert not (folder_of(tmp_path) / "rag.service.history.json").exists()


def test_history_is_read_when_an_impact_asks_and_kept_by_head_s_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Opening a workspace reads no history (0.08-0.46 s a repository, measured): the first impact does, and keeps
    it in the cache by HEAD's commit, from which the next workspace answers alike."""
    root = lib(tmp_path)
    kept = folder_of(tmp_path) / "rag.lib.history.json"
    workspace = Workspace.open(tmp_path)
    assert not kept.exists()
    first = impact(workspace, {"lib": ["pkg/a.py"]})
    assert json.loads(kept.read_text())["key"] == git(root, "rev-parse", "HEAD")
    monkeypatch.setattr(discover, "history", lambda *_: pytest.fail("read again"))
    assert impact(Workspace.open(tmp_path), {"lib": ["pkg/a.py"]}) == first


def test_no_cache_reads_history_again_and_writes_none(tmp_path: Path) -> None:
    lib(tmp_path)
    found = impact(Workspace.open(tmp_path, use_cache=False), {"lib": ["pkg/a.py"]})
    assert found.repos[0].changed_with and not (folder_of(tmp_path) / "rag.lib.history.json").exists()


def test_a_history_cache_of_the_wrong_shape_is_read_again(tmp_path: Path) -> None:
    root = lib(tmp_path)
    kept = folder_of(tmp_path) / "rag.lib.history.json"
    kept.parent.mkdir()
    head = git(root, "rev-parse", "HEAD")
    kept.write_text(json.dumps({"key": head, "value": {"commits": [["pkg/a.py", 1]]}, "version": VERSION}))
    (found,) = impact(Workspace.open(tmp_path), {"lib": ["pkg/a.py"]}).repos
    assert found.changed_with == (CoChange("lib/pkg/b.py", 3, 5, "lib/pkg/a.py"),)
    assert ["pkg/a.py", 1] not in json.loads(kept.read_text())["value"]["commits"]


def test_files_that_usually_change_with_it_are_rendered_apart_last_and_counted() -> None:
    """History, never the graph: under a heading of its own after the graph's tests and those named in a string, each
    with its evidence, and counted in the summary, which stays first."""
    together = (CoChange("lib/pkg/b.py", 3, 5, "lib/pkg/a.py"), CoChange("lib/pkg/f.py", 2, 2, "lib/pkg/a.py"))
    found = RepoImpact(
        "lib", "changed", "the change is made here", (), ("lib/tests/test_a.py",), (), changed_with=together
    )
    text = render.impact(Impact(("lib/pkg/a.py",), (found,), ()))
    assert "lib: changed (the change is made here); 0 file(s), 1 test(s), 2 more usually changed with it (history)" in (
        text
    )
    assert text.endswith(
        f"\n\n{render.TESTS_TO_RUN}:\n  lib:\n    lib/tests/test_a.py\n\n"
        "lib:\n  usually changes with (history, not the graph):\n"
        "    lib/pkg/b.py: in 3 of the 5 commits that changed lib/pkg/a.py\n"
        "    lib/pkg/f.py: in 2 of the 2 commits that changed lib/pkg/a.py"
    )


def test_the_command_line_and_its_json_carry_them(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    lib(tmp_path)
    main(["-C", str(tmp_path), "impact", "lib", "pkg/a.py"])
    assert "usually changes with (history, not the graph):\n    lib/pkg/b.py: in 3 of" in capsys.readouterr().out
    main(["-C", str(tmp_path), "--json", "impact", "lib", "pkg/a.py"])
    (found,) = json.loads(capsys.readouterr().out)["repos"]
    assert found["changed_with"] == [{"changed": "lib/pkg/a.py", "commits": 5, "file": "lib/pkg/b.py", "together": 3}]


def test_the_mcp_server_s_impact_shows_them(tmp_path: Path) -> None:
    pytest.importorskip("mcp")
    from codegraph_rag.mcp_server import build_server

    lib(tmp_path)
    server = build_server(tmp_path)
    result = asyncio.run(server.call_tool("impact", {"repo": "lib", "paths": ["pkg/a.py"]}))
    text = "\n".join(getattr(block, "text", "") for block in getattr(result, "content", ()))
    assert "usually changes with (history, not the graph):\n    lib/pkg/b.py: in 3 of the 5 commits" in text
