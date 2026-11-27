"""Words of names and of requests, and a personalised PageRank: pure Python, deterministic."""

from __future__ import annotations

import math
import re
from collections.abc import Iterator, Mapping, Sequence

_WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")


def words_of(text: str) -> Iterator[str]:
    """The words of `text`, identifiers split on underscores and case (`readFile`, `read_file`: `read`, `file`),
    case-folded, a word of one letter left out."""
    for word in _WORD.findall(text):
        if len(word) > 1:
            yield word.casefold()


def pagerank(
    nodes: Sequence[str],
    links: Mapping[str, Mapping[str, float]],
    seeds: Mapping[str, float],
    *,
    damping: float = 0.85,
    iterations: int = 30,
) -> dict[str, float]:
    """Each node's rank: a walk that follows `links` by weight and restarts at `seeds`, by weight, or at every node
    where no seed is among them. Fixed iterations and sorted orders, so the answer is the same every time."""
    ordered = sorted(set(nodes))
    if not ordered:
        return {}
    restart = _restart(ordered, seeds)
    out = {node: math.fsum(links.get(node, {}).values()) for node in ordered}
    rank = dict(restart)
    for _ in range(iterations):
        dangling = math.fsum(rank[node] for node in ordered if not out[node])
        step = {node: (1 - damping + damping * dangling) * restart[node] for node in ordered}
        for node in ordered:
            if out[node]:
                for target, weight in sorted(links[node].items()):
                    if target in step:
                        step[target] += damping * rank[node] * weight / out[node]
        rank = step
    return rank


def _restart(nodes: Sequence[str], seeds: Mapping[str, float]) -> dict[str, float]:
    held = {node: weight for node, weight in seeds.items() if node in set(nodes) and weight > 0}
    total = math.fsum(held[node] for node in sorted(held))
    if not total:
        return dict.fromkeys(nodes, 1 / len(nodes))
    return {node: held.get(node, 0.0) / total for node in nodes}
