"""Opening a workspace, as a caller of the Python API names it."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from rag_helpers import editable, repo

from codegraph_rag import Workspace, cache, repository
from codegraph_rag.workspace import Opener


def test_a_workspace_given_as_a_string_or_any_path_like_opens_as_its_path(tmp_path: Path) -> None:
    """The audit of 0.4.0: `Workspace.open("dir")` raised AttributeError."""

    class Folder:
        def __fspath__(self) -> str:
            return str(tmp_path)

    root = editable(tmp_path)
    by_path = Workspace.open(root)
    for given in (str(root), Folder()):
        opened = Workspace.open(given)
        assert (opened.root, opened.repos, opened.findings) == (by_path.root, by_path.repos, by_path.findings)


def test_a_cache_past_the_reader_s_cap_is_a_finding_as_it_is_built_again_at_every_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The audit of 0.4.0: a graph cache past `LOAD_MAX_BYTES` (256 MB, about 30,000 Python files) was refused at each
    read and written again at each open, silently; with a 1 MB cap, three opens each built everything."""
    root = editable(tmp_path)
    assert [one for one in Workspace.open(root).findings if one.kind == "cache"] == []
    built: list[str] = []
    real = repository.build

    def counted(sources: dict[str, str], **kwargs: object) -> object:
        built.append(min(sources))
        return real(sources, **kwargs)

    monkeypatch.setattr(repository, "build", counted)
    monkeypatch.setattr(cache, "LOAD_MAX_BYTES", 1_000)  # each of the two repositories' graphs is larger
    for _ in range(2):
        found = [one for one in Workspace.open(root).findings if one.kind == "cache"]
        assert [(one.where, one.line) for one in found] == [("service", 0), ("shared", 0)]
        assert all("past the 1,000 bytes a reader takes: built again at every open" in one.detail for one in found)
    assert len(built) == 2 + 2


@pytest.mark.skipif(
    os.name == "nt" or os.geteuid() == 0, reason="a folder's mode refuses no write on Windows, nor root's"
)
def test_a_cache_folder_that_cannot_be_written_is_a_finding_as_it_is_built_again_at_every_open(tmp_path: Path) -> None:
    """The read-only audit of 2026-12-23, P2: a cache folder that cannot be written made every open cold, and nothing
    said so, as `cache._saved` let the error go; said as one past the reader's cap is."""
    root = editable(tmp_path)
    folder = cache.folder_of(root)
    folder.mkdir()
    folder.chmod(0o555)
    try:
        for _ in range(2):
            found = [one for one in Workspace.open(root).findings if one.kind == "cache"]
            assert [(one.where, one.line) for one in found] == [(".codegraph", 0)]
            assert found[0].detail.endswith(" could not be written (Permission denied): built again at every open")
    finally:
        folder.chmod(0o755)
    assert [one for one in Workspace.open(root).findings if one.kind == "cache"] == []


@pytest.mark.skipif(
    os.name == "nt" or os.geteuid() == 0, reason="a folder's mode refuses no write on Windows, nor root's"
)
def test_a_cache_written_once_the_disk_is_freed_is_no_finding_and_one_no_open_builds_is_built_when_asked(
    tmp_path: Path,
) -> None:
    """Review round 1 of 0.5.5: a cache that could not be written stayed a finding after a later save of it was
    written, and the caches no open builds, a history at an impact and copies' fingerprints at a question of copies,
    were said to be built again at every open, where they are built when asked again."""
    root = editable(tmp_path)
    opened = Workspace.open(root)
    folder = cache.folder_of(root)
    folder.chmod(0o555)
    try:
        cache.save(root, "service.history.json", "head", {"commits": []})
    finally:
        folder.chmod(0o755)
    cache.save(root, "service.history.json", "head", {"commits": []})
    assert [one for one in Workspace.open(root).findings if one.kind == "cache"] == []
    folder.chmod(0o555)
    try:
        assert opened.history("service") and opened.clones.prints
    finally:
        folder.chmod(0o755)
    found = [one for one in Workspace.open(root).findings if one.kind == "cache"]
    assert [(one.where, one.detail) for one in found] == [
        (
            ".codegraph",
            "rag.service.clones.json and 2 more could not be written (Permission denied): built again when asked",
        )
    ]


@pytest.mark.skipif(
    os.name == "nt" or os.geteuid() == 0, reason="a folder's mode refuses no write on Windows, nor root's"
)
def test_a_held_workspace_opened_again_says_a_cache_its_questions_could_not_write_till_it_is_written(
    tmp_path: Path,
) -> None:
    """Review round 2 of 0.5.5: an open that keeps the held workspace, as the MCP server's does while nothing changed,
    returned it before it asked which caches could not be written, so a history refused at an impact was never said,
    and one written since stayed said. Said by that open, in a copy, the held one unchanged as other threads read it;
    the same workspace kept while nothing more changes; and no more said once a later save of it is written."""

    def cached(workspace: Workspace) -> list[tuple[str, str]]:
        return [(one.where, one.detail) for one in workspace.findings if one.kind == "cache"]

    opened = Opener(editable(tmp_path))  # as the MCP server opens it at each call
    held = opened()
    folder = cache.folder_of(held.root)
    folder.chmod(0o500)
    try:
        assert held.history("service")
    finally:
        folder.chmod(0o755)
    said = ".codegraph", "rag.service.history.json could not be written (Permission denied): built again when asked"
    again = opened()
    assert (cached(again), cached(held)) == ([said], [])
    assert (again.repos, again.graphs, again.texts) == (held.repos, held.graphs, held.texts)
    assert opened() is again
    assert again.history("service")  # asked again, the folder writable: written
    assert cached(opened()) == []


def test_a_repository_whose_toml_nests_too_deep_to_read_is_read_by_its_layout(tmp_path: Path) -> None:
    """The read-only audit of 2026-12-23: `tomllib` raised RecursionError on a deep nest of arrays, which no reader
    of a repository's pyproject.toml or uv.lock caught, so the workspace did not open: every tool failed, the reason
    hidden, and the command line printed a traceback. Each reads as a text that does not parse."""
    nested = "x = " + "[" * 2000 + "]" * 2000 + "\n"
    repo(tmp_path, "shop", {"pyproject.toml": nested, "uv.lock": nested, "shop/__init__.py": "", "shop/core.py": ""})
    workspace = Workspace.open(tmp_path)
    assert (workspace.repos["shop"].packages, workspace.repos["shop"].dist) == (("shop",), "")
