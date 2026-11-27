"""Files ranked for a request: the seeds and what they touch first, the same answer every time."""

from __future__ import annotations

from conftest import graph

FILES = {
    "a/seed.py": "from a.near import x\n",
    "a/near.py": "x = 1\n",
    "a/user.py": "from a.seed import y\n",
    "b/far.py": "z = 1\n",
    "b/other.py": "from b.far import z\n",
}


def test_the_seed_and_its_neighbours_outrank_an_unrelated_file() -> None:
    ranked = [path for path, _score in graph(FILES).ranked({"a/seed.py": 1.0}, limit=5)]
    assert ranked[0] == "a/seed.py"
    assert set(ranked[1:3]) == {"a/near.py", "a/user.py"}
    assert ranked.index("b/far.py") > ranked.index("a/near.py")


def test_ranking_is_the_same_every_time_and_takes_its_limit() -> None:
    g = graph(FILES)
    first = g.ranked({"a/seed.py": 1.0, "b/far.py": 0.5}, limit=3)
    assert first == g.ranked({"b/far.py": 0.5, "a/seed.py": 1.0}, limit=3) and len(first) == 3


def test_no_seed_ranks_the_whole_graph() -> None:
    assert len(graph(FILES).ranked({}, limit=10)) == 5
