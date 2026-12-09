"""Opening a workspace, as a caller of the Python API names it."""

from __future__ import annotations

from pathlib import Path

from rag_helpers import editable

from codegraph_rag import Workspace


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
