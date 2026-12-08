"""Search: what a file's and a definition's words are, how they rank, and what never enters the index."""

from __future__ import annotations

from codegraph import build
from codegraph_rag.search import Index, fused, question, ranked, search, words_of_repo

FILES = {
    "shop/store.py": (
        '"""Keeping orders."""\n\n\ndef save(order):\n    """Write the order to disk, whole or not at all."""\n'
        '    token = "hunter2-password"  # never indexed: a string\n    return order  # flush the journal\n'
    ),
    "shop/api.py": "from shop.store import save\n\n\ndef submit(order):\n    return save(order)\n",
    "shop/other.py": "def unrelated():\n    pass\n",
    "tests/test_store.py": '"""Write the order to disk, whole or not at all."""\nfrom shop.store import save\n',
}


def indexed() -> tuple[Index, Index, dict[str, set[str]]]:
    graph = build(FILES, commit="c")
    words = words_of_repo("r", FILES, graph)
    near = {"r/shop/api.py": {"r/shop/store.py"}, "r/shop/store.py": {"r/shop/api.py", "r/tests/test_store.py"}}
    return Index(words.files), Index(words.definitions), near


def test_a_docstring_s_and_a_comment_s_words_are_found_and_a_string_s_never() -> None:
    files, definitions, _ = indexed()
    assert {"disk", "journal", "flush", "keeping"} <= files.holds("r/shop/store.py")
    assert not {"hunter", "password"} & files.holds("r/shop/store.py")
    assert ranked(definitions.scores(question("write it to disk")))[0] == "r/shop/store.py::save"


def test_a_question_s_words_leave_out_those_that_name_nothing() -> None:
    assert question("Where is the order written to the disk?") == ["order", "written", "disk"]


def test_a_test_counts_for_half_unless_tests_rank_as_code() -> None:
    files, definitions, near = indexed()
    words = question("whole")  # in the test's docstring, and in save's
    test = "r/tests/test_store.py"
    lowered = [hit.file for hit in search(words, files, definitions, near, 10, demoted={test})]
    as_code = [hit.file for hit in search(words, files, definitions, near, 10)]
    assert lowered[0] == as_code[0] == "r/shop/store.py"
    assert lowered.index(test) > as_code.index(test)


def test_one_step_along_the_graph_brings_a_neighbour_that_says_nothing_itself() -> None:
    """The step carries a definition's score to the files next to its own: `disk` is in save's docstring alone."""
    files, definitions, near = indexed()
    found = [hit.file for hit in search(question("disk"), files, definitions, near, 5)]
    assert found[0] == "r/shop/store.py"
    assert "r/shop/api.py" in found
    assert "r/shop/other.py" not in found


def test_a_hit_says_its_best_definitions_and_the_words_it_matched() -> None:
    files, definitions, near = indexed()
    hit = search(question("save the order to disk"), files, definitions, near, 1)[0]
    assert (hit.rank, hit.file, hit.definitions[0]) == (1, "r/shop/store.py", "r/shop/store.py::save")
    assert hit.matched == ("disk", "order", "save")


def test_ranks_are_the_same_however_ties_fall() -> None:
    scores = fused(["b", "a"], ["a", "b"])
    assert scores["a"] == scores["b"]
    assert ranked(scores) == ["a", "b"]
    assert ranked({"x": 0.0, "y": 1.0}) == ["y"]


def test_a_definition_in_an_if_or_a_try_has_its_docstring_s_words() -> None:
    """The review of 0.3.0: a walk of definitions' bodies alone left these without their words."""
    files = {
        "m.py": 'import sys\nif sys.version_info >= (3, 14):\n    class Engine:\n        """A turbine."""\n'
        'try:\n    @staticmethod\n    def run():\n        """A quasar."""\nexcept ImportError:\n    pass\n'
    }
    words = words_of_repo("r", files, build(files, commit="c"))
    assert "turbine" in words.definitions["r/m.py::Engine"]
    assert "quasar" in words.definitions["r/m.py::run"]
