"""The words of names and of requests: what `Graph.matching` compares."""

from __future__ import annotations

import re
from collections.abc import Iterator

_WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


def words_of(text: str) -> Iterator[str]:
    """The words of `text`, identifiers split on underscores and case (`readFile`, `read_file`: `read`, `file`),
    case-folded, a word of one letter left out."""
    for word in _WORD.findall(text):
        if len(word) > 1:
            yield word.casefold()
