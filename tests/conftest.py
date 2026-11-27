"""Shared helpers: a graph built from files given as text."""

from __future__ import annotations

from codegraph import Graph, build, looks_like_test


def graph(files: dict[str, str], commit: str = "abc123") -> Graph:
    return build(files, commit=commit, tests=looks_like_test)
