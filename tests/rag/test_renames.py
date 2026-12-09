"""A git pin by a name its repository had: 0.4.1 renamed codegraph's distribution `codegraph-ast`, and adk-spec's pin,
by the old name in its pyproject.toml and uv.lock, named no repository (an outside report on 0.4.1: no pin, no link, no
crossing use, and a wrong `undeclared` finding). Git says which repository holds the pinned commit and what its
pyproject.toml declared there, so the pin is found by that, never by a folder's name or a remote's URL."""

from __future__ import annotations

from pathlib import Path

import pytest
from rag_helpers import SHARED, commit, git, repo, service

from codegraph_rag import Workspace, dependents, discover
from codegraph_rag.model import Finding, Pin

#: shared's pyproject.toml once its distribution is renamed.
RENAMED = SHARED["pyproject.toml"].replace("Shared_Lib", "shared-core")


def renamed(workspace: Path) -> tuple[Path, str]:
    """shared, pinned at a commit whose distribution was `Shared_Lib`, renamed `shared-core` after it."""
    shared = repo(workspace, "shared", SHARED)
    pinned = git(shared, "rev-parse", "HEAD")
    commit(shared, {"pyproject.toml": RENAMED}, "renamed")
    return shared, pinned


def consumer(workspace: Path, pinned: str) -> Path:
    """service, on shared by its old name at `pinned`, in pyproject.toml and in uv.lock, as uv writes them."""
    files = service(f"shared-lib @ git+https://example.invalid/shared@{pinned}")
    source = f"https://example.invalid/shared?rev={pinned}#{pinned}"
    files["uv.lock"] = f'[[package]]\nname = "shared-lib"\nversion = "1"\nsource = {{ git = "{source}" }}\n'
    return repo(workspace, "service", files)


def undeclared(workspace: Workspace) -> list[Finding]:
    return [one for one in workspace.findings if one.kind == "undeclared"]


def test_a_git_pin_finds_a_renamed_repository_by_the_commit_it_pins(tmp_path: Path) -> None:
    _shared, pinned = renamed(tmp_path / "renamed")
    consumer(tmp_path / "renamed", pinned)
    workspace = Workspace.open(tmp_path / "renamed")
    assert workspace.pins == (Pin("service", "shared", "git", pinned, ""),)
    assert undeclared(workspace) == []
    # The links and the crossing uses are those of a pin by the name shared has now.
    plain = repo(tmp_path / "plain", "shared", SHARED)
    consumer(tmp_path / "plain", git(plain, "rev-parse", "HEAD"))
    expected = Workspace.open(tmp_path / "plain")
    assert workspace.links == expected.links != ()
    assert workspace.uses == expected.uses != ()
    found, said = dependents(workspace, "shared")
    assert [(one.repo, one.kind, one.rev, one.behind) for one in found] == [("service", "git", pinned, 1)]
    assert said == ()


def test_a_repository_that_does_not_hold_the_pinned_commit_is_no_pin_until_it_does(tmp_path: Path) -> None:
    """A clone that has not fetched the commit cannot say what was declared there: no pin, and the import stays
    undeclared; once it holds the commit, git says."""
    upstream = repo(tmp_path / "upstream", "shared", SHARED)
    root = tmp_path / "ws" / "shared"
    git(tmp_path, "clone", "-q", str(upstream), str(root))
    commit(root, {"pyproject.toml": RENAMED}, "renamed")
    pinned = commit(upstream, {"README.md": "shared\n"})  # only upstream holds it
    consumer(tmp_path / "ws", pinned)
    before = Workspace.open(tmp_path / "ws")
    assert before.pins == ()
    assert [one.about for one in undeclared(before)] == ["shared"]
    git(root, "fetch", "-q", str(upstream), "main")
    after = Workspace.open(tmp_path / "ws")
    assert after.pins == (Pin("service", "shared", "git", pinned, ""),)
    assert undeclared(after) == []


def test_a_repository_whose_pyproject_at_the_pinned_commit_declares_another_name_is_no_pin(tmp_path: Path) -> None:
    """shared holds the commit, where it was `Shared_Lib`: a requirement of another name at it is no pin on shared,
    and the requirement of its name at it is."""
    _shared, pinned = renamed(tmp_path)
    files = service(f"other-lib @ git+https://example.invalid/other@{pinned}")
    files["pyproject.toml"] += f'[project.optional-dependencies]\nx = ["shared-lib @ git+https://x/shared@{pinned}"]\n'
    repo(tmp_path, "service", files)
    assert Workspace.open(tmp_path).pins == (Pin("service", "shared", "git", pinned, "extra:x"),)


def test_two_repositories_that_held_the_name_at_the_pinned_commit_are_neither_pinned_and_it_is_said(
    tmp_path: Path,
) -> None:
    """Two clones of one library both hold the commit, and both declared the name there: which one the consumer
    installs is not known, so neither is matched, as two repositories of one name now are not."""
    shared, pinned = renamed(tmp_path)
    git(tmp_path, "clone", "-q", str(shared), str(tmp_path / "copy"))
    consumer(tmp_path, pinned)
    workspace = Workspace.open(tmp_path)
    assert workspace.pins == ()
    said = [(one.where, one.detail) for one in workspace.findings if one.kind == "duplicate"]
    assert said == [
        ("shared-core", "copy, shared share it; none is matched"),
        ("shared-lib", f"copy, shared each declared it at a commit service pins ({pinned}); none is matched"),
    ]


def test_a_pyproject_is_read_at_a_whole_commit_alone_never_at_a_rev_that_reads_as_an_option(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A rev comes from a repository's own pyproject.toml or uv.lock (the code review of 0.3.0: one became
    `git diff --output=...`). Only a whole commit id reaches git, and only a commit's tree is read, the repository's
    own folder's pyproject.toml in it (a package of a monorepo reads its own)."""
    root = repo(tmp_path, "r", {"pyproject.toml": '[project]\nname = "outer"\n', "pkg/pyproject.toml": "[project]\n"})
    head, tree = git(root, "rev-parse", "HEAD"), git(root, "rev-parse", "HEAD^{tree}")
    written = tmp_path / "pwned.txt"
    asked: list[tuple[str, ...]] = []
    real = discover._run

    def recorded(where: Path, *args: str, input: bytes | None = None) -> object:
        asked.append((*args, (input or b"").decode()))
        return real(where, *args, input=input)

    monkeypatch.setattr(discover, "_run", recorded)
    revs = [head, f"--output={written}", "main", head[:7], head.upper(), tree, "0" * 40]
    assert discover.pyprojects(root, revs) == {head: '[project]\nname = "outer"\n'}
    assert discover.pyprojects(root / "pkg", [head]) == {head: "[project]\n"}
    assert not written.exists()
    told = " ".join(arg for args in asked for arg in args)
    assert not any(rev in told for rev in ("--output", "main", f"{head[:7]}^", head.upper()))

    # In a workspace, a rev that reads as an option is no pin, and git is never asked of it.
    repo(tmp_path / "ws", "shared", {**SHARED, "pyproject.toml": RENAMED})
    repo(tmp_path / "ws", "service", service("shared-lib @ git+https://example.invalid/shared@--output=pwned.txt"))
    asked.clear()
    assert Workspace.open(tmp_path / "ws").pins == ()
    assert asked != [] and not any("--output" in arg for args in asked for arg in args)
    assert not (tmp_path / "ws" / "shared" / "pwned.txt").exists()
