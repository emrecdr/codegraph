"""Shared helpers: a graph built from files given as text."""

from __future__ import annotations

from pathlib import Path

from codegraph import Graph, build, looks_like_test


def graph(files: dict[str, str], commit: str = "abc123") -> Graph:
    return build(files, commit=commit, tests=looks_like_test)


def applied(files: dict[str, str], head: dict[str, str | None]) -> dict[str, str]:
    """`files` after `head`, a file's text by its path, None for one deleted."""
    return {path: text for path, text in {**files, **head}.items() if text is not None}


def write(root: Path, files: dict[str, str]) -> None:
    for path, text in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode())
