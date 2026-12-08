"""Finding and reading the workspace's repositories, from real git repositories in a temporary folder."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from rag_helpers import commit, git, repo, write

from codegraph_rag.discover import MANIFEST, WITHHELD, contains, drift, members, read
from codegraph_rag.model import Finding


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
    root = repo(tmp_path, "r", {"a.py": ""}, commit=False)
    (root / "link.py").symlink_to(outside)
    source = read(members(tmp_path)[0][0])
    assert source.unread == {"link.py": "a link, never followed"}


def test_the_label_is_head_and_a_hash_of_what_was_read_where_the_tree_differs(tmp_path: Path) -> None:
    root = repo(tmp_path, "r", {"a.py": "x = 1\n"})
    member = members(tmp_path)[0][0]
    head = git(root, "rev-parse", "HEAD")
    assert read(member).commit == head
    write(root, {"a.py": "x = 2\n"})
    edited = read(member).commit
    write(root, {"a.py": "x = 3\n"})
    assert edited.startswith(f"{head}+") and read(member).commit not in (edited, head)


def test_git_says_whether_a_pin_holds_a_change_and_how_far_a_pin_is_behind(tmp_path: Path) -> None:
    root = repo(tmp_path, "r", {"src/r/a.py": "", "README.md": ""})
    pinned = git(root, "rev-parse", "HEAD")
    later = commit(root, {"README.md": "words\n"})
    commit(root, {"src/r/a.py": "x = 1\n"})
    assert contains(root, pinned, later) is True
    assert contains(root, later, pinned) is False
    assert contains(root, "0" * 40, pinned) is None
    assert drift(root, pinned, ("src/r/a.py",)) == (2, ("src/r/a.py",))
    assert drift(root, later, ("src/r/b.py",)) == (1, ())
