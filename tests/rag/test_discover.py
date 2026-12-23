"""Finding and reading the workspace's repositories, from real git repositories in a temporary folder."""

from __future__ import annotations

import contextlib
import os
import re
import socket
import subprocess
import sys
import threading
from pathlib import Path

import pytest
from rag_helpers import commit, git, partial_clone, repo, tripwire, write

from codegraph_rag import Workspace, cli, discover, query, render
from codegraph_rag.discover import MANIFEST, WITHHELD, contains, drift, members, read
from codegraph_rag.model import Finding

#: A control character an answer's text may not hold: any but the newline that ends its own lines.
RAW = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]")


def test_every_repository_is_found_and_a_second_working_tree_of_one_is_skipped(tmp_path: Path) -> None:
    """The review of the plan: `adk_review-adk2151`, a worktree of adk_review, would have made every import of
    `adk_review` ambiguous."""
    first = repo(tmp_path, "first", {"a.py": ""})
    repo(tmp_path, "second", {"b.py": ""})
    git(first, "worktree", "add", "-q", str(tmp_path / "first-copy"))
    (tmp_path / "not-a-repo").mkdir()
    found, skipped = members(tmp_path)
    assert [one.name for one in found] == ["first", "second"]
    assert skipped == [Finding("worktree", "first-copy", 0, "a second working tree of first, skipped")]


def test_the_manifest_adds_a_repository_found_elsewhere_and_leaves_one_out(tmp_path: Path) -> None:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    repo(workspace, "kept", {"a.py": ""})
    repo(workspace, "dropped", {"a.py": ""})
    repo(tmp_path, "elsewhere", {"b.py": ""})
    manifest = '[workspace]\nexclude = ["dropped"]\n\n[[repo]]\nname = "far"\npath = "../elsewhere"\n'
    manifest += 'withhold = ["**/secret*.py"]\npackages = ["b.py"]\n\n[[repo]]\nname = "../bad"\npath = "x"\n'
    (workspace / MANIFEST).write_text(manifest)
    found, _ = members(workspace)
    assert [(one.name, one.root.name, one.withhold, one.packages) for one in found] == [
        ("far", "elsewhere", ("**/secret*.py",), ("b.py",)),
        ("kept", "kept", (), ()),
    ]


def test_a_manifest_that_does_not_parse_is_said(tmp_path: Path) -> None:
    (tmp_path / MANIFEST).write_text("[workspace\n")
    with pytest.raises(ValueError, match="does not parse"):
        members(tmp_path)


def test_a_manifest_nested_too_deep_to_read_is_said_by_its_path(tmp_path: Path) -> None:
    """The read-only audit of 2026-12-23: `tomllib` raised RecursionError on a deep nest of arrays, which took every
    tool down with the reason hidden, and gave the command line a traceback."""
    (tmp_path / MANIFEST).write_text("x = " + "[" * 2000 + "]" * 2000 + "\n")
    with pytest.raises(ValueError, match=re.escape(f"{tmp_path / MANIFEST} does not parse: nested too deep")):
        members(tmp_path)


#: Where the process may not search a folder it lacks permission to: POSIX, as anyone but root (who may search any).
UNSEARCHABLE = pytest.mark.skipif(
    os.name == "nt" or os.geteuid() == 0, reason="a folder's mode refuses no one on Windows, nor root"
)


def test_a_manifest_not_utf_8_is_said_by_its_path(tmp_path: Path) -> None:
    """The principal audit of 2026-12-15, validated: `codegraph_rag: 'utf-8' codec can't decode byte 0xff in position
    24`, naming no file."""
    (tmp_path / MANIFEST).write_bytes(b'[workspace]\nexclude = ["\xff"]\n')
    with pytest.raises(ValueError, match=re.escape(f"{tmp_path / MANIFEST} could not be read: not UTF-8")):
        members(tmp_path)


@UNSEARCHABLE
def test_a_manifest_or_a_workspace_that_cannot_be_read_is_said_by_its_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The principal audit of 2026-12-15, validated: chmod 000 on either gave the command line a traceback and exit 1,
    and every MCP tool "Error executing tool workspace", the reason withheld; a `ValueError` naming it is a question
    asked wrongly to both, exit 2 and a tool error that says why."""
    (tmp_path / MANIFEST).write_text("[workspace]\n")
    (tmp_path / MANIFEST).chmod(0)
    with pytest.raises(ValueError, match=re.escape(f"{tmp_path / MANIFEST} could not be read: Permission denied")):
        members(tmp_path)
    assert cli.main(["-C", str(tmp_path), "repos"]) == cli.USAGE
    assert capsys.readouterr().err == f"codegraph_rag: {tmp_path / MANIFEST} could not be read: Permission denied\n"
    (tmp_path / MANIFEST).unlink()
    tmp_path.chmod(0)
    try:
        with pytest.raises(ValueError, match=re.escape(f"{tmp_path} could not be read: Permission denied")):
            members(tmp_path)
    finally:
        tmp_path.chmod(0o700)


@UNSEARCHABLE
def test_a_folder_that_cannot_be_searched_for_git_is_said(tmp_path: Path) -> None:
    """`(child / ".git").exists()` is False where the folder may not be searched (EACCES), as for a folder of no
    repository: a repository behind it vanished, the answer "0 repositories" and "No findings" (the principal audit of
    2026-12-15, validated)."""
    repo(tmp_path, "kept", {"a.py": ""})
    hidden = repo(tmp_path, "hidden", {"a.py": ""})
    repo(tmp_path, "excluded", {"a.py": ""}).chmod(0)
    (tmp_path / MANIFEST).write_text('[workspace]\nexclude = ["excluded"]\n')
    hidden.chmod(0)
    try:
        found, skipped = members(tmp_path)
    finally:
        hidden.chmod(0o700)
        (tmp_path / "excluded").chmod(0o700)
    assert [one.name for one in found] == ["kept"]
    assert skipped == [Finding("skipped", "hidden", 0, discover.UNSEARCHED)]


@UNSEARCHABLE
def test_a_workspace_of_no_repository_still_lists_the_folders_it_left_out(tmp_path: Path) -> None:
    """`findings` said "No findings: no repository was read" whenever no repository was, and so hid what was left out:
    a folder that may not be searched, the one repository of the workspace, answered "No findings" and nothing else."""
    hidden = repo(tmp_path, "hidden", {"a.py": ""})
    hidden.chmod(0)
    try:
        workspace = Workspace.open(tmp_path, use_cache=False)
    finally:
        hidden.chmod(0o700)
    assert render.findings(workspace) == (
        f"No repository was read below {tmp_path}; its findings say what was left out:\n"
        f"- skipped: hidden: {discover.UNSEARCHED}"
    )


def test_a_repository_git_lists_no_python_file_in_is_said_as_left_out(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The read-only audit of 2026-12-23: a git repository of no Python file (a site, a repository of documents)
    vanished from the workspace unsaid, though every folder left out is said; and alone in it, the command line said
    there were no git repositories. It is a `skipped` finding, kept while the workspace is held, and gone once the
    repository holds Python."""
    repo(tmp_path, "site", {"index.html": "<p></p>\n", "README.md": "# Site\n"})
    alone = Workspace.open(tmp_path, use_cache=False)
    left = Finding("skipped", "site", 0, discover.NO_PYTHON)
    assert (alone.repos, alone.findings) == ({}, (left,))
    why = f"No repository was read below {tmp_path}; its findings say what was left out"
    listed = f"{why}:\n- skipped: site: {discover.NO_PYTHON}"
    assert render.findings(alone) == listed
    assert cli.main(["-C", str(tmp_path), "repos"]) == cli.DONE
    said = f"codegraph_rag: no repository was read below {tmp_path}; its findings say what was left out\n"
    # one wording, the answers' (`render.none_read`; the simplify pass of 0.5.4), and no advice to pass -C, as the
    # folder holds the repository left out (review round 1 of 0.5.4)
    assert capsys.readouterr().err == said
    repo(tmp_path, "kept", {"a.py": ""})
    workspace = Workspace.open(tmp_path, use_cache=False)
    assert (list(workspace.repos), workspace.findings) == (["kept"], (left,))
    assert Workspace.open(tmp_path, use_cache=False, previous=workspace) is workspace
    commit(tmp_path / "site", {"build.py": ""})
    again = Workspace.open(tmp_path, use_cache=False, previous=workspace)
    assert (sorted(again.repos), again.findings) == (["kept", "site"], ())


def test_files_are_read_as_git_lists_them_and_some_are_listed_unread(tmp_path: Path) -> None:
    root = repo(tmp_path, "r", {".gitignore": "ignored.py\n", "a.py": "x = 1\n", "pyproject.toml": "[project]\n"})
    write(root, {"untracked.py": "", "ignored.py": "", "secret_key.py": "", "latin.py": ""})
    (root / "latin.py").write_bytes(b"s = '\xe9'\n")
    found, _ = members(tmp_path)
    source = read(type(found[0])(found[0].name, found[0].root, withhold=("secret*.py",)))
    assert sorted(source.files) == ["a.py", "untracked.py"]
    assert source.unread == {"latin.py": "not UTF-8", "secret_key.py": WITHHELD}
    assert source.pyproject == "[project]\n"
    assert source.uv_lock is None


@pytest.mark.skipif(os.name == "nt", reason="a symbolic link needs a privilege on Windows")
def test_a_link_is_never_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside.py"
    outside.write_text("secret = 1\n")
    (tmp_path / "outside.ini").write_text("[pytest]\npythonpath = /\n")
    root = repo(tmp_path, "r", {"a.py": ""}, commit=False)
    (root / "link.py").symlink_to(outside)
    (root / "pytest.ini").symlink_to(tmp_path / "outside.ini")
    source = read(members(tmp_path)[0][0])
    assert source.unread == {"link.py": "a link, never followed"}
    assert source.config == {}


@pytest.mark.skipif(os.name == "nt", reason="a symbolic link needs a privilege on Windows")
def test_a_file_reached_through_a_folder_linked_out_of_the_repository_is_never_read(tmp_path: Path) -> None:
    """The read-only audit of 2026-12-23, P2: git's index lists `pkg/a.py` where `pkg` is now a link to a folder outside
    the repository, and the last part alone was asked whether it is a link, so the outside file's text was read, and
    `context` showed it. A file whose real path is not under the repository's real folder is listed, never read; one
    a link inside it leads to stays read."""
    outside = tmp_path / "outside"
    write(outside, {"a.py": "secret = 1\n", "README.md": "secret\n", "pytest.ini": "[pytest]\npythonpath = /\n"})
    files = {"pkg/a.py": "", "pkg/README.md": "", "pkg/pytest.ini": "[pytest]\n", "own/b.py": "kept = 1\n"}
    root = repo(tmp_path / "ws", "r", files)
    for folder in ("pkg", "own"):
        for path in (root / folder).iterdir():
            path.unlink()
        (root / folder).rmdir()
    (root / "pkg").symlink_to(outside, target_is_directory=True)
    write(root, {"real/b.py": "kept = 1\n"})
    (root / "own").symlink_to(root / "real", target_is_directory=True)
    source = read(members(tmp_path / "ws")[0][0])
    assert source.unread == {"pkg/a.py": discover.OUTSIDE}
    assert "own/b.py" in source.files and "pkg/a.py" not in source.files
    assert (source.docs, source.config) == ({}, {})


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no named pipe in a folder on Windows")
def test_a_file_replaced_by_a_named_pipe_is_listed_never_read_and_never_waited_on(tmp_path: Path) -> None:
    """The read-only audit of 2026-12-23, P2: a tracked `x.py` replaced by a named pipe (mkfifo) hung the open for
    good, opening it waiting for a writer. Opened as `codegraph.store` opens a graph, never waiting, it is listed
    unread, as no regular file; so is a document or a configuration file."""
    root = repo(tmp_path, "r", {"a.py": "", "x.py": "", "README.md": "", "pytest.ini": "[pytest]\n"})
    pipes = [root / "x.py", root / "README.md", root / "pytest.ini"]
    for pipe in pipes:
        pipe.unlink()
        os.mkfifo(pipe)
    done: list[discover.Source] = []
    reader = threading.Thread(target=lambda: done.append(read(members(tmp_path)[0][0])), daemon=True)
    reader.start()
    reader.join(30)
    waited = reader.is_alive()
    while reader.is_alive():  # opening each pipe's other end lets the read go on, so the test ends
        for pipe in pipes:
            with contextlib.suppress(OSError):
                os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK))
        reader.join(0.1)
    assert not waited, "the read waited on a named pipe"
    assert done[0].unread == {"x.py": discover.NOT_REGULAR}
    assert (done[0].docs, done[0].config) == ({}, {})


@pytest.mark.skipif(os.name == "nt", reason="a Unix socket in a folder is POSIX's")
def test_a_file_replaced_by_a_unix_socket_is_listed_as_no_regular_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review round 1 of 0.5.5: a tracked `x.py` replaced by a Unix socket was listed as one that could not be read,
    as opening a socket fails before its kind is asked (EOPNOTSUPP on macOS, ENXIO on Linux); it is no regular file,
    as a named pipe is. Bound by its name in its folder: a socket's path has a short limit, which `tmp_path` passes."""
    root = repo(tmp_path, "r", {"a.py": "", "x.py": ""})
    (root / "x.py").unlink()
    monkeypatch.chdir(root)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as bound:
        bound.bind("x.py")
        monkeypatch.undo()
        assert read(members(tmp_path)[0][0]).unread == {"x.py": discover.NOT_REGULAR}


def test_the_files_that_say_how_the_code_runs_are_read_at_any_depth_as_git_lists_them(tmp_path: Path) -> None:
    """Review round 1 of 0.4.0, F3: only the top's pyproject.toml and setup.py were passed to codegraph, so pytest's
    `pythonpath` in any other of its files, and any configuration below the top, was never read. Every file of
    codegraph's configuration names is (`codegraph.config.NAMES`), as git lists it: never an ignored one, nor one the
    manifest withholds."""
    files = {
        ".gitignore": "ignored/\n",
        "pyproject.toml": "[project]\n",
        "pytest.ini": "[pytest]\n",
        "setup.py": "import setuptools\n",
        "sub/tox.ini": "[pytest]\n",
        "sub/deeper/setup.cfg": "[tool:pytest]\n",
        "sub/deeper/.pytest.toml": "[pytest]\n",
        "secret/pytest.ini": "[pytest]\n",
        "ignored/pytest.ini": "[pytest]\n",
        "notes/pytest.ini.bak": "[pytest]\n",
    }
    repo(tmp_path, "r", files)
    found = members(tmp_path)[0][0]
    source = read(type(found)(found.name, found.root, withhold=("secret/*",)))
    left = ("secret/pytest.ini", "ignored/pytest.ini", "notes/pytest.ini.bak", ".gitignore")
    assert source.config == {path: text for path, text in sorted(files.items()) if path not in left}


#: A project that is not packaged (no `[build-system]`), whose tests import its `src` folder by pytest's `pythonpath`.
PYTEST_SRC = {
    "pyproject.toml": '[project]\nname = "app"\n',
    "src/app/__init__.py": "",
    "src/app/core.py": "def f():\n    pass\n",
    "tests/test_core.py": "from app.core import f\n",
}


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("pytest.ini", "[pytest]\npythonpath = src\n"),
        (".pytest.ini", "[pytest]\npythonpath = src\n"),
        ("pytest.toml", '[pytest]\npythonpath = ["src"]\n'),
        ("tox.ini", "[pytest]\npythonpath = src\n"),
        ("setup.cfg", "[tool:pytest]\npythonpath = src\n"),
    ],
)
@pytest.mark.parametrize("folder", ["", "app/"], ids=["at the top", "below it"])
def test_pytest_s_pythonpath_is_read_from_each_of_its_files_at_any_depth(
    tmp_path: Path, path: str, text: str, folder: str
) -> None:
    """Review round 1 of 0.4.0, F3, the reviewer's reproduction: the import resolved in codegraph given the same
    pytest.ini, and in 0.3.3, and read as outside the repository in the workspace."""
    repo(tmp_path, "app", {f"{folder}{name}": text for name, text in {**PYTEST_SRC, path: text}.items()})
    (one,) = Workspace.open(tmp_path).graphs["app"].imports
    assert (one.path, one.status, one.target) == (f"{folder}tests/test_core.py", "local", f"{folder}src/app/core.py")


def test_editing_pytest_ini_builds_the_graph_again(tmp_path: Path) -> None:
    """Review round 1 of 0.4.0, F3: a configuration file is in the repository's label, so a graph is built again, from
    the disk's cache or a workspace held, when one changes."""
    root = repo(tmp_path, "app", {**PYTEST_SRC, "pytest.ini": "[pytest]\n"})
    first = Workspace.open(tmp_path)
    assert first.graphs["app"].imports[0].status == "external"
    write(root, {"pytest.ini": "[pytest]\npythonpath = src\n"})
    for again in (Workspace.open(tmp_path), Workspace.open(tmp_path, previous=first)):
        assert again.repos["app"].commit != first.repos["app"].commit
        assert again.graphs["app"].imports[0].status == "local"


def test_the_label_is_head_and_a_hash_of_what_was_read(tmp_path: Path) -> None:
    """The code review of 0.3.0: a label from `git status`, taken after the read, could name a clean tree for an edit
    undone in between; the label is what was read, whatever git's status."""
    root = repo(tmp_path, "r", {"a.py": "x = 1\n"})
    member = members(tmp_path)[0][0]
    head = git(root, "rev-parse", "HEAD")
    clean = read(member).commit
    write(root, {"a.py": "x = 2\n"})
    edited = read(member).commit
    write(root, {"a.py": "x = 1\n"})
    assert clean.startswith(f"{head}+") and edited.startswith(f"{head}+")
    assert edited != clean and read(member).commit == clean


def test_git_says_whether_a_pin_holds_a_change_and_how_far_a_pin_is_behind(tmp_path: Path) -> None:
    root = repo(tmp_path, "r", {"src/r/a.py": "", "README.md": ""})
    pinned = git(root, "rev-parse", "HEAD")
    later = commit(root, {"README.md": "words\n"})
    commit(root, {"src/r/a.py": "x = 1\n"})
    assert contains(root, pinned, later) is True
    assert contains(root, later, pinned) is False
    assert contains(root, "0" * 40, pinned) is None
    assert drift(root, pinned, ("src/r/a.py",)) == (2, 0, ("src/r/a.py",))
    assert drift(root, later, ("src/r/b.py",)) == (1, 0, ())


@pytest.mark.skipif(os.name == "nt", reason="a program runs by its shebang on POSIX alone")
def test_drift_in_a_partial_clone_fetches_nothing_and_runs_no_ssh_command_of_its_own(tmp_path: Path) -> None:
    """Probed for 0.4.1 (the diff-impact work): `git diff --name-only pin HEAD` detects renames, and in a partial clone
    that fetched the missing blobs, running the repository's own `core.sshCommand`. Every git call now refuses every
    transport (`protocol.allow=never`), so where a blob is missing git cannot say, and drift says so."""
    source = repo(tmp_path / "source", "lib", {"src/lib/a.py": "".join(f"x{i} = {i}\n" for i in range(40))})
    pinned = git(source, "rev-parse", "HEAD")
    (source / "src/lib/a.py").rename(source / "src/lib/b.py")
    commit(source, {"src/lib/b.py": (source / "src/lib/b.py").read_text() + "y = 1\n"})
    root = partial_clone(source, tmp_path / "ws" / "lib")
    program, marker = tripwire(tmp_path, "ssh", then="exit 1")
    git(root, "config", "core.sshCommand", str(program))
    git(root, "config", "remote.origin.url", "ssh://example.invalid/lib")
    drift(root, pinned, ("src/lib/b.py",))
    assert not marker.exists()


def test_a_rev_that_looks_like_an_option_never_reaches_git_as_one(tmp_path: Path) -> None:
    """The code review of 0.3.0: a pin's rev, from a repository's own pyproject, became `git diff --output=...`."""
    root = repo(tmp_path, "r", {"a.py": ""})
    written = tmp_path / "pwned.txt"
    assert drift(root, f"--output={written}", ()) == (None, None, None)
    assert contains(root, f"--output={written}", "HEAD") is None
    assert not written.exists()
    # nor one UTF-8 cannot encode, which raised UnicodeEncodeError (the simplify pass of 0.5.5)
    assert drift(root, "\ud800", ()) == (None, None, None)
    assert contains(root, "HEAD", "\ud800") is None


@pytest.mark.skipif(os.name == "nt", reason="a hook runs by its shebang on POSIX alone")
def test_reading_writes_nothing_in_a_repository_and_runs_none_of_its_hooks(tmp_path: Path) -> None:
    """The code review of 0.3.0: `git status` rewrote `.git/index` and ran the repository's post-index-change hook."""
    root = repo(tmp_path, "r", {"a.py": "x = 1\n"})
    marker = tmp_path / "hook_ran"
    hook = root / ".git" / "hooks" / "post-index-change"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    index = root / ".git" / "index"
    before = index.stat().st_mtime_ns
    os.utime(root / "a.py", ns=(before + 10**9, before + 10**9))  # a stat git would refresh
    read(members(tmp_path)[0][0])
    assert not marker.exists()
    assert index.stat().st_mtime_ns == before


def test_the_label_is_what_was_read_and_what_the_manifest_withholds(tmp_path: Path) -> None:
    """The code review of 0.3.0: the label ignored the manifest's `withhold`, so a cache kept a withheld file."""
    repo(tmp_path, "r", {"a.py": "x = 1\n", "secret.py": "token = 1\n"})
    member = members(tmp_path)[0][0]
    plain = read(member)
    withheld = read(type(member)(member.name, member.root, withhold=("secret.py",)))
    assert plain.commit != withheld.commit and withheld.unread == {"secret.py": WITHHELD}
    assert read(member).commit == plain.commit


def test_a_pin_to_a_branch_is_asked_again_once_the_branch_moves(tmp_path: Path) -> None:
    """The code review of 0.3.0: an answer kept for the process stood after the branch it named moved."""
    root = repo(tmp_path, "r", {"a.py": ""})
    git(root, "branch", "release")
    change = commit(root, {"a.py": "x = 1\n"})
    assert contains(root, change, "release") is False
    git(root, "branch", "-f", "release", "main")
    assert contains(root, change, "release") is True


def test_drift_reads_a_repository_rooted_below_its_git_top(tmp_path: Path) -> None:
    """The code review of 0.3.0: git printed paths from the top, the library's are from the repository's folder."""
    top = repo(tmp_path, "mono", {"pkg/lib/a.py": "", "README.md": ""})
    pinned = git(top, "rev-parse", "HEAD")
    commit(top, {"pkg/lib/a.py": "x = 1\n"})
    assert drift(top / "pkg", pinned, ("lib/a.py",)) == (1, 0, ("lib/a.py",))


def test_a_repository_git_refuses_is_a_finding_and_a_string_is_one_glob(tmp_path: Path) -> None:
    """The code review of 0.3.0: a repository git would not read was dropped saying nothing; a `withhold` written as
    a string was split into its characters."""
    workspace = tmp_path / "ws"
    workspace.mkdir()
    (tmp_path / "not-a-repo").mkdir()
    repo(workspace, "kept", {"a.py": ""})
    manifest = '[[repo]]\nname = "lost"\npath = "../not-a-repo"\n\n[[repo]]\nname = "kept"\npath = "kept"\n'
    (workspace / MANIFEST).write_text(manifest + 'withhold = "secret*.py"\n')
    found, findings = members(workspace)
    assert [one.name for one in found] == ["kept"]
    assert found[0].withhold == ("secret*.py",)
    assert [(one.kind, one.where) for one in findings] == [("skipped", "lost")]


def test_a_manifest_entry_for_a_second_working_tree_is_read_in_place_of_the_first(tmp_path: Path) -> None:
    """The code review of 0.3.0, round 2: both working trees were read, and every import of them was ambiguous; one
    is read, the one the manifest names, with its settings (an outside review of 0.3.0, F2: the other lost its
    `withhold`)."""
    workspace = tmp_path / "ws"
    workspace.mkdir()
    first = repo(workspace, "first", {"a.py": ""})
    git(first, "worktree", "add", "-q", str(tmp_path / "copy"))
    (workspace / MANIFEST).write_text(
        '[[repo]]\nname = "again"\npath = "../copy"\n\n[[repo]]\nname = "twice"\npath = "../copy"\n'
    )
    found, skipped = members(workspace)
    assert [one.name for one in found] == ["again"]
    assert [(one.kind, one.where) for one in skipped] == [("worktree", "first"), ("worktree", "twice")]


def test_a_workspace_that_is_no_folder_is_said() -> None:
    with pytest.raises(ValueError, match="no folder"):
        members(Path("/nonexistent/workspace"))


def test_a_workspace_that_is_itself_a_repository_is_refused_by_discovery_naming_its_parent(tmp_path: Path) -> None:
    """The simplify pass of 0.5.4: the command line and the MCP server each asked whether a workspace of no repository
    is a repository itself, and the Python API asked nothing, `Workspace.open(<repo>)` holding no repository unsaid.
    Discovery refuses it, so each says it alike; a folder holding the repository, or holding none, is read as before."""
    one = repo(tmp_path, "one", {"a.py": ""}).resolve()
    whole = f"{one} is itself a git repository: give the folder that holds your repositories (its parent)"
    with pytest.raises(discover.ItselfARepositoryError, match=f"^{re.escape(whole)}$"):  # nothing left out to say
        members(one)
    with pytest.raises(ValueError, match=re.escape(whole)):
        Workspace.open(one, use_cache=False)
    assert [found.name for found in members(tmp_path)[0]] == ["one"]
    (tmp_path / "empty").mkdir()
    assert members(tmp_path / "empty") == ([], [])


def test_a_workspace_that_is_a_repository_whose_repositories_are_left_out_says_them(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review round 1 of 0.5.4: discovery refused a workspace that is a repository wherever it read none, though it
    found repositories in it and left each out (excluded by its manifest, a folder that may not be searched, a name an
    answer cannot print, a second working tree), so their findings vanished behind "give its parent". It is refused
    only where nothing was found; else what was left out is said, and the command line gives no advice to pass `-C`,
    which named the folder already."""
    whole = repo(tmp_path, "ws", {MANIFEST: '[workspace]\nexclude = ["child"]\n'})
    repo(whole, "child", {"a.py": ""})
    assert members(whole) == ([], [Finding("skipped", "child", 0, "excluded by the workspace manifest")])
    assert cli.main(["-C", str(whole), "repos"]) == cli.DONE
    err = capsys.readouterr().err
    assert "its findings say what was left out" in err and "pass -C" not in err, err
    (tmp_path / "empty").mkdir()
    assert cli.main(["-C", str(tmp_path / "empty"), "repos"]) == cli.DONE
    assert "pass -C" in capsys.readouterr().err  # no repository below it: another folder may be meant


def test_a_repository_holding_no_manifest_is_refused_whatever_it_left_out_and_says_each(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review round 2 of 0.5.4: round 1 refused a workspace that is a repository only where nothing was left out, so a
    repository holding a folder git cannot read, or one that may not be searched (a chmod 000 `pgdata/`, a docker
    volume), was taken as a workspace of no repository, and the answers blamed that folder. With no workspace manifest
    it is refused, and the refusal says each folder left out, so nothing is unsaid; with one, the folder is meant as a
    workspace, and its findings are the answer (the test before)."""
    one = repo(tmp_path, "one", {"a.py": ""}).resolve()
    (one / "broken").mkdir()
    (one / "broken" / ".git").write_text("nonsense\n")
    itself = f"{one} is itself a git repository: give the folder that holds your repositories (its parent)"
    whole = f"{itself}; left out below it:\n- skipped: broken: git cannot read it as a repository"
    with pytest.raises(discover.ItselfARepositoryError, match=f"^{re.escape(whole)}$"):
        members(one)
    assert cli.main(["-C", str(one), "repos"]) == cli.USAGE
    said = capsys.readouterr()
    assert said.out == "" and said.err == f"codegraph_rag: {whole}\n", said.err


@UNSEARCHABLE
def test_a_repository_holding_a_folder_that_may_not_be_searched_is_refused_naming_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Review round 2 of 0.5.4, its probe: a repository holding a chmod 000 `pgdata/` (a docker volume) was read as a
    workspace of no repository, whose one finding was that folder."""
    one = repo(tmp_path, "one", {"a.py": ""}).resolve()
    (one / "pgdata").mkdir()
    (one / "pgdata").chmod(0)
    try:
        with pytest.raises(discover.ItselfARepositoryError) as refused:
            members(one)
        assert cli.main(["-C", str(one), "repos"]) == cli.USAGE
    finally:
        (one / "pgdata").chmod(0o700)
    itself = f"{one} is itself a git repository: give the folder that holds your repositories (its parent)"
    assert str(refused.value) == f"{itself}; left out below it:\n- skipped: pgdata: {discover.UNSEARCHED}"
    assert capsys.readouterr().err == f"codegraph_rag: {refused.value}\n"


def test_a_python_file_deleted_from_the_working_tree_is_no_name_left_out(tmp_path: Path) -> None:
    """Review round 2 of 0.5.4: a repository whose one Python file git lists with a name an answer can print, deleted
    from the working tree, beside one whose name it cannot print, was said to have its Python files all left out for
    their names (`UNPRINTED`). It is said as one git lists no Python file in to read (`NO_PYTHON`), beside the finding
    for the name."""
    root = repo(tmp_path, "gone", {"a.py": "x = 1\n", "a\u2028b.py": "y = 1\n"})
    (root / "a.py").unlink()
    source = read(members(tmp_path)[0][0])
    assert (source.why, source.files, source.unread) == ("", {}, {})
    workspace = Workspace.open(tmp_path, use_cache=False)
    assert [one.detail for one in workspace.findings if one.kind == "skipped"] == [discover.NO_PYTHON]


def test_a_repository_whose_python_files_are_all_left_out_for_their_names_says_so(tmp_path: Path) -> None:
    """Review round 1 of 0.5.4: a repository whose only Python files have names an answer cannot print was said to be
    one git lists no Python file in, beside the finding that left them out for their names."""
    repo(tmp_path, "only", {"a\u2028b.py": "x = 1\n", "README.md": "# r\n"})
    workspace = Workspace.open(tmp_path, use_cache=False)
    [left] = [one for one in workspace.findings if one.kind == "skipped"]
    assert left.where == "only" and "git lists no Python file" not in left.detail, left
    assert left.detail.startswith("its Python files are all left out for their names"), left


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="macOS and Windows hold no name that is not UTF-8")
def test_a_file_whose_name_is_no_utf_8_is_never_read_and_is_said_escaped(tmp_path: Path) -> None:
    """The code review of 0.3.0, round 2: its name decoded to U+FFFD, it was dropped as gone, and no answer said so.
    Listed unread since, its lone surrogate in an answer stopped the MCP server (0.4.1, probed: `test_mcp.py`)."""
    root = repo(tmp_path, "r", {"a.py": ""}, commit=False)
    (root / os.fsdecode(b"caf\xe9.py")).write_text("x = 1\n")
    source = read(members(tmp_path)[0][0])
    detail = "1 file(s) whose name an answer cannot print as it is, never read, e.g. caf\\udce9.py"
    assert source.unread == {} and source.findings == (Finding("unparsed", "r", 0, detail),)


def test_two_packages_of_one_monorepo_are_two_repositories(tmp_path: Path) -> None:
    """The code review of 0.3.0, round 3: two folders of one git repository share its common folder, and the second
    was skipped as a second working tree."""
    repo(tmp_path, "mono", {"packages/a/a.py": "", "packages/b/b.py": ""})
    workspace = tmp_path / "ws"
    workspace.mkdir()
    manifest = (
        '[[repo]]\nname = "a"\npath = "../mono/packages/a"\n\n[[repo]]\nname = "b"\npath = "../mono/packages/b"\n'
    )
    (workspace / MANIFEST).write_text(manifest)
    found, skipped = members(workspace)
    assert [one.name for one in found] == ["a", "b"] and skipped == []


@pytest.mark.skipif(os.name == "nt", reason="a symbolic link needs a privilege on Windows")
def test_a_linked_child_folder_is_never_followed(tmp_path: Path) -> None:
    """The code review of 0.3.0, round 3: a link among the workspace's folders was read as one of its repositories."""
    elsewhere = repo(tmp_path, "elsewhere", {"a.py": ""})
    workspace = tmp_path / "ws"
    repo(workspace, "kept", {"b.py": ""})
    (workspace / "linked").symlink_to(elsewhere, target_is_directory=True)
    assert [one.name for one in members(workspace)[0]] == ["kept"]


def test_a_pin_ahead_of_the_checkout_is_said_ahead(tmp_path: Path) -> None:
    """The code review of 0.3.0, round 3: a pin past HEAD read as HEAD being 0 commits past it, files changed."""
    root = repo(tmp_path, "r", {"src/r/a.py": ""})
    git(root, "checkout", "-q", "-b", "next")
    ahead = commit(root, {"src/r/a.py": "x = 1\n"})
    git(root, "checkout", "-q", "main")
    assert drift(root, ahead, ("src/r/a.py",)) == (0, 1, ("src/r/a.py",))


def test_a_manifest_entry_for_a_found_repository_configures_it(tmp_path: Path) -> None:
    """An outside review of 0.3.0 (F2): an entry naming a found repository anew was skipped as a second working tree,
    so the repository was read without its `withhold`, and the file withheld was read."""
    repo(tmp_path, "app", {"app/__init__.py": "", "app/secrets.py": "TOKEN = 1\n"})
    (tmp_path / MANIFEST).write_text('[[repo]]\nname = "my_app"\npath = "app"\nwithhold = ["app/secrets.py"]\n')
    found, findings = members(tmp_path)
    assert [(one.name, one.withhold) for one in found] == [("my_app", ("app/secrets.py",))]
    assert [(one.kind, one.where) for one in findings] == [("worktree", "app")]
    assert read(found[0]).unread == {"app/secrets.py": WITHHELD}


def test_a_manifest_entry_git_cannot_read_leaves_its_name_to_no_other_folder(tmp_path: Path) -> None:
    """The review of 0.3.1, round 1: an entry with a mistyped path gave its name back to the folder of that name,
    which was read without the entry's `withhold`."""
    repo(tmp_path, "app", {"app/__init__.py": "", "app/secrets.py": "TOKEN = 1\n"})
    (tmp_path / MANIFEST).write_text('[[repo]]\nname = "app"\npath = "apps/app"\nwithhold = ["app/secrets.py"]\n')
    found, findings = members(tmp_path)
    assert found == []
    assert sorted(one.kind for one in findings) == ["skipped", "skipped"]


def test_a_folder_whose_name_the_manifest_gives_another_repository_is_said(tmp_path: Path) -> None:
    """The review of 0.3.1, round 1: the folder was dropped with no finding."""
    repo(tmp_path, "a", {"a.py": ""})
    repo(tmp_path, "b", {"b.py": ""})
    (tmp_path / MANIFEST).write_text('[[repo]]\nname = "a"\npath = "b"\n')
    found, findings = members(tmp_path)
    assert [(one.name, one.root.name) for one in found] == [("a", "b")]
    assert {(one.kind, one.where) for one in findings} == {("skipped", "a"), ("worktree", "b")}


def test_two_manifest_entries_of_one_name_read_the_first_and_say_the_second(tmp_path: Path) -> None:
    """The review of 0.3.1, round 1: the second overwrote the first, whose folder was then said "read as x"."""
    repo(tmp_path, "p1", {"a.py": ""})
    repo(tmp_path / "outside", "p2", {"b.py": ""})
    (tmp_path / MANIFEST).write_text('[[repo]]\nname = "x"\npath = "p1"\n\n[[repo]]\nname = "x"\npath = "outside/p2"\n')
    found, findings = members(tmp_path)
    assert [(one.name, one.root.name) for one in found] == [("x", "p1")]
    assert [(one.kind, one.where) for one in findings if one.where == "x"] == [("skipped", "x")]


def test_a_copy_is_said_a_copy_and_only_the_folder_the_manifest_names_is_read_as_it(tmp_path: Path) -> None:
    """The review of 0.3.1, round 1: a second working tree was said "read as first"."""
    first = repo(tmp_path, "first", {"a.py": ""})
    git(first, "worktree", "add", "-q", str(tmp_path / "copy"))
    (tmp_path / MANIFEST).write_text('[[repo]]\nname = "first"\npath = "first"\n')
    found, findings = members(tmp_path)
    assert [one.name for one in found] == ["first"]
    assert [(one.where, one.detail) for one in findings] == [("copy", "a second working tree of first, skipped")]


def test_a_manifest_entry_with_no_usable_path_keeps_its_name_from_every_folder(tmp_path: Path) -> None:
    """The review of 0.3.1, round 2: an entry with a name and no path claimed nothing, and the folder of its name was
    read without the entry's `withhold`."""
    repo(tmp_path, "app", {"s.py": "TOKEN = 1\n"})
    (tmp_path / MANIFEST).write_text('[[repo]]\nname = "app"\nwithhold = ["s.py"]\n')
    found, findings = members(tmp_path)
    assert found == []
    assert ("skipped", "app") in {(one.kind, one.where) for one in findings}


@pytest.mark.skipif(sys.platform.startswith("linux"), reason="a case-insensitive disk: macOS's and Windows'")
def test_a_manifest_path_in_another_case_is_the_same_folder(tmp_path: Path) -> None:
    """The review of 0.3.1, round 2: `path = "App"` for the folder `app` said it a second working tree of itself."""
    repo(tmp_path, "app", {"a.py": ""})
    (tmp_path / MANIFEST).write_text('[[repo]]\nname = "app"\npath = "App"\n')
    found, findings = members(tmp_path)
    assert [one.name for one in found] == ["app"] and findings == []


def test_two_manifest_entries_for_one_folder_are_said_so(tmp_path: Path) -> None:
    """The review of 0.3.1, round 2: they were said a second working tree, though there was one."""
    repo(tmp_path, "app", {"a.py": ""})
    (tmp_path / MANIFEST).write_text('[[repo]]\nname = "one"\npath = "app"\n\n[[repo]]\nname = "two"\npath = "app"\n')
    findings = members(tmp_path)[1]
    assert ("two", "a second manifest entry for the folder of one, skipped") in {(f.where, f.detail) for f in findings}


def test_a_repository_the_manifest_names_inside_another_is_read_by_it_alone(tmp_path: Path) -> None:
    """The review of 0.3.1, round 2: an entry for a folder inside a child repository left the child read whole, with
    the file the entry withholds, and every file of the entry read twice."""
    repo(tmp_path, "mono", {"top.py": "", "pkgA/ok.py": "", "pkgA/secret.py": "TOKEN = 1\n"})
    (tmp_path / MANIFEST).write_text('[[repo]]\nname = "pkgA"\npath = "mono/pkgA"\nwithhold = ["secret.py"]\n')
    found = {one.name: read(one) for one in members(tmp_path)[0]}
    assert sorted(found) == ["mono", "pkgA"]
    assert sorted(found["mono"].files) == ["top.py"]
    assert (sorted(found["pkgA"].files), found["pkgA"].unread) == (["ok.py"], {"secret.py": WITHHELD})


@pytest.mark.skipif(sys.platform.startswith("linux"), reason="a case-insensitive disk: macOS's and Windows'")
def test_a_repository_named_inside_another_in_another_case_is_still_carved_out(tmp_path: Path) -> None:
    """The review of 0.3.1, round 3: `path = "Mono/pkgA"` for the folder `mono/pkgA` was not seen inside `mono`, and
    `mono` read the file `pkgA` withholds."""
    repo(tmp_path, "mono", {"top.py": "", "pkgA/ok.py": "", "pkgA/secret.py": "TOKEN = 1\n"})
    (tmp_path / MANIFEST).write_text('[[repo]]\nname = "pkgA"\npath = "Mono/pkgA"\nwithhold = ["secret.py"]\n')
    found = {one.name: read(one) for one in members(tmp_path)[0]}
    assert sorted(found["mono"].files) == ["top.py"]


def test_a_repository_carved_out_of_another_is_said_where_it_was(tmp_path: Path) -> None:
    """The review of 0.3.1, round 3: the outer repository's imports into the folder vanished, and nothing said so."""
    repo(tmp_path, "mono", {"top.py": "from pkgA.pkga import ok\n", "pkgA/pkga/ok.py": ""})
    (tmp_path / MANIFEST).write_text('[[repo]]\nname = "pkgA"\npath = "mono/pkgA"\n')
    findings = members(tmp_path)[1]
    assert ("skipped", "mono/pkgA") in {(one.kind, one.where) for one in findings}


@pytest.mark.skipif(os.name == "nt", reason="Windows holds no control character in a folder's name")
def test_a_manifest_name_an_answer_cannot_print_is_never_taken_and_a_folder_it_carves_is_said_escaped(
    tmp_path: Path,
) -> None:
    """The principal audit of 2026-12-15, validated: `_entry_name` took any name but a path's, so `"bad\\u001b[31mname
    \\nfake"` was said raw, an escape sequence and a newline that forged a line of `findings`; given a path, it became a
    repository's name, raw in `repos` and beginning every id of it; and the folder an entry's path carves out of another
    repository was said raw too."""
    repo(tmp_path, "good", {"a.py": "def f():\n    return 1\n"})
    repo(tmp_path, "outer", {"top.py": "", "inner\x1b[31mRED/c.py": "x = 1\n"})
    manifest = '[[repo]]\nname = "bad\\u001b[31mname\\nfake"\npath = "good"\n\n[[repo]]\nname = "nopath\\u001b[1m"\n\n'
    (tmp_path / MANIFEST).write_text(manifest + '[[repo]]\nname = "carved"\npath = "outer/inner\\u001b[31mRED"\n')
    workspace = Workspace.open(tmp_path, use_cache=False)
    assert sorted(workspace.repos) == ["carved", "good", "outer"]
    left = "has no name a repository could take, left out"
    assert {one for one in workspace.findings if one.where in (MANIFEST, "outer/inner\\x1b[31mRED")} == {
        Finding("skipped", MANIFEST, 0, f"entry 1 {left}"),
        Finding("skipped", MANIFEST, 0, f"entry 2 {left}"),
        Finding("skipped", "outer/inner\\x1b[31mRED", 0, discover.CARVED.format(name="outer", other="carved")),
    }
    answers = [render.repos(workspace), render.findings(workspace), render.callees(query.callees(workspace, "good"))]
    for text in answers:
        assert not RAW.search(text) and not any(line.startswith("fake") for line in text.splitlines()), text


def test_each_folder_left_out_is_said_excluded_or_unread_by_its_entry(tmp_path: Path) -> None:
    """The review of 0.3.1, round 3: an excluded folder was said nowhere; a folder whose name an unread entry claims
    was said given to another repository; two bad entries were said once."""
    repo(tmp_path, "old", {"a.py": ""})
    repo(tmp_path, "app", {"b.py": ""})
    manifest = (
        '[workspace]\nexclude = ["old"]\n\n[[repo]]\nname = "app"\n\n[[repo]]\nname = "a/b"\n\n[[repo]]\nname = ".."\n'
    )
    (tmp_path / MANIFEST).write_text(manifest)
    said = {(one.where, one.detail) for one in members(tmp_path)[1]}
    assert ("old", "excluded by the workspace manifest") in said
    assert ("app", "the workspace manifest's entry of this name could not be read, so the folder is left out") in said
    assert len([one for one in said if one[0] == MANIFEST]) == 2


def test_git_starts_by_its_full_path_with_no_stdin_and_by_posix_spawn_where_cpython_may(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CPython starts a program by posix_spawn, not fork, only where it is named by its path, no `cwd` is given, and
    descriptors are not to be closed where posix_spawn cannot close them itself (macOS); git's stdin is /dev/null,
    never the MCP server's own stream."""
    root = repo(tmp_path, "r", {"a.py": ""})
    head = git(root, "rev-parse", "HEAD")
    runs: list[tuple[list[str], dict]] = []
    spawned: list[str] = []
    run, spawn = subprocess.run, getattr(os, "posix_spawn", None)

    def recorded_run(command, **options):
        runs.append((command, options))
        return run(command, **options)

    def recorded_spawn(path, *args, **kwargs):
        spawned.append(path)
        return spawn(path, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", recorded_run)
    if spawn is not None:
        monkeypatch.setattr(os, "posix_spawn", recorded_spawn)
    assert discover.git(root, "rev-parse", "HEAD") == f"{head}\n"
    [(command, options)] = runs
    assert options["stdin"] == subprocess.DEVNULL
    if os.name != "nt":
        assert os.path.isabs(command[0])
    if subprocess._USE_POSIX_SPAWN:  # CPython's own rule: macOS, and glibc 2.24 or later
        assert spawned == [command[0]]


def test_git_s_other_descriptors_are_closed_but_where_posix_spawn_starts_it_and_cannot(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review round 1 of 0.3.3: where CPython never starts a program by posix_spawn (musl, FreeBSD, glibc before
    2.24), it forks either way, and descriptors were left open on every system lacking `POSIX_SPAWN_CLOSEFROM`."""
    monkeypatch.delattr(os, "POSIX_SPAWN_CLOSEFROM", raising=False)
    monkeypatch.setattr(subprocess, "_USE_POSIX_SPAWN", False, raising=False)
    assert discover._closes_fds()
    monkeypatch.setattr(subprocess, "_USE_POSIX_SPAWN", True, raising=False)
    assert not discover._closes_fds()
    monkeypatch.setattr(os, "POSIX_SPAWN_CLOSEFROM", 0, raising=False)
    assert discover._closes_fds()


@pytest.mark.skipif(os.name == "nt", reason="Windows holds no control character in a file's name")
def test_a_file_whose_name_holds_a_control_character_is_never_read_and_is_said_escaped(tmp_path: Path) -> None:
    """An outside report on 0.4.1: git lists `a\\nfake_finding.py`, which was read, and every answer naming it printed
    it raw, a line of its own forged (`fake_finding.py (syntax error ...)`); an escape character reached a terminal."""
    files = {
        "a\nfake_finding.py": "def broken(:\n",
        "b\x1b[31mred.py": "def broken(:\n",
        "docs/c\x85.md": "See `ok.py`.\n",
        "notes\x07.txt": "not read whatever its name\n",
        "ok.py": "x = 1\n",
    }
    repo(tmp_path, "evil", files)
    workspace = Workspace.open(tmp_path, use_cache=False)
    assert sorted(workspace.files) == ["evil/ok.py"] and workspace.docs == {"evil": ()}
    detail = "3 file(s) whose name an answer cannot print as it is, never read, e.g. a\\nfake_finding.py"
    said = Finding("unparsed", "evil", 0, detail)
    assert [one for one in workspace.findings if one.where == "evil"] == [said]
    connections = query.connections(workspace, "evil/ok.py")
    assert said in connections.unknown  # an answer is at least of them: one may import ok.py, or be a test
    for text in (render.findings(workspace), render.repos(workspace), render.connections(connections)):
        assert not RAW.search(text) and "\nfake_finding" not in text, text


@pytest.mark.skipif(os.name == "nt", reason="Windows holds no control character in a folder's name")
def test_a_folder_whose_name_holds_a_control_character_is_left_out_and_said_escaped(tmp_path: Path) -> None:
    """An outside report on 0.4.1: a repository's folder name begins every id an answer prints."""
    repo(tmp_path, "bad\x1b[2Jname", {"a.py": ""})
    repo(tmp_path, "good", {"a.py": ""})
    found, skipped = members(tmp_path)
    assert [one.name for one in found] == ["good"]
    said = "its name an answer cannot print as it is, never read"
    assert skipped == [Finding("skipped", "bad\\x1b[2Jname", 0, said)]


@pytest.mark.parametrize(
    ("mark", "written"), [("\u2028", "\\u2028"), ("\u202e", "\\u202e")], ids=["line separator", "bidi override"]
)
def test_a_name_holding_a_line_separator_or_a_bidi_control_is_never_read_and_is_said_escaped(
    tmp_path: Path, mark: str, written: str
) -> None:
    """The follow-up to an outside report on 0.4.1: a renderer may break a line at U+2028, and a bidi control reorders
    what a reader sees (Trojan Source), so a name holding one forges an answer as a newline does."""
    repo(tmp_path, "evil", {f"a{mark}fake.py": "x = 1\n", "ok.py": "y = 1\n"})
    workspace = Workspace.open(tmp_path, use_cache=False)
    assert sorted(workspace.files) == ["evil/ok.py"]
    detail = f"1 file(s) whose name an answer cannot print as it is, never read, e.g. a{written}fake.py"
    assert [one for one in workspace.findings if one.where == "evil"] == [Finding("unparsed", "evil", 0, detail)]
    for text in (render.findings(workspace), render.connections(query.connections(workspace, "evil"))):
        assert mark not in text and written in text, text
