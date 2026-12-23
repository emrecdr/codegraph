"""Search: what a file's and a definition's words are, how they rank, and what never enters the index."""

from __future__ import annotations

from pathlib import Path

from rag_helpers import repo

from codegraph import build
from codegraph_rag import Workspace, context, find
from codegraph_rag.search import Index, fused, names, question, ranked, search, words_of_repo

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


def test_a_package_s_main_module_is_read_by_its_package_never_by_main() -> None:
    """adk-spec's finding on 0.5.2 (amb #1370): every definition in a `__main__.py` had the word `main`, so a request
    saying "the main database connection" ranked each one; `python -m pkg` runs it, the package's as `__init__.py`
    is."""
    texts = {"pkg/__main__.py": "def run():\n    pass\n", "pkg/db.py": "def connect():\n    pass\n"}
    words = words_of_repo("r", texts, build(texts, commit="c"))
    files, definitions = Index(words.files), Index(words.definitions)
    assert definitions.holds("r/pkg/__main__.py::run") == {"pkg", "run"}
    assert search(question("the main database connection"), files, definitions, {}, 10) == []


def test_a_definition_in_an_if_or_a_try_has_its_docstring_s_words() -> None:
    """The review of 0.3.0: a walk of definitions' bodies alone left these without their words."""
    files = {
        "m.py": 'import sys\nif sys.version_info >= (3, 14):\n    class Engine:\n        """A turbine."""\n'
        'try:\n    @staticmethod\n    def run():\n        """A quasar."""\nexcept ImportError:\n    pass\n'
    }
    words = words_of_repo("r", files, build(files, commit="c"))
    assert "turbine" in words.definitions["r/m.py::Engine"]
    assert "quasar" in words.definitions["r/m.py::run"]


#: A name asked for in a file that says less about the question's words than one that uses it.
NAMED = {
    "lib/words.py": (
        "def defined_words(text):\n"
        '    """The words a text has defined."""\n'
        "    return [word for word in words_of(text) if word]\n\n\n"
        "def words_of(text):\n"
        "    return text.split()\n"
    ),
    "lib/count.py": (
        "from lib.words import words_of\n\n\n"
        "def count_words(text):\n"
        '    """How many words a text holds, words as defined above: words defined once count once."""\n'
        "    return len(words_of(text))  # the words, defined\n"
    ),
    "tests/test_count.py": (
        "def counted_text():\n    return 'one two'\n\n\ndef test_count():\n    assert counted_text()\n"
    ),
}


def test_a_name_the_question_spells_puts_its_file_and_its_definition_first(tmp_path: Path) -> None:
    """Graphify's exact-label bonus (`serve.py::_score_query`): by words alone the file that uses `words_of` ranked
    first, and in its own file a definition with more of the question's words came before it."""
    repo(tmp_path, "r", NAMED)
    workspace = Workspace.open(tmp_path)
    hit = find(workspace, "where is words_of defined?")[0]
    assert (hit.file, hit.definitions[0]) == ("r/lib/words.py", "r/lib/words.py::words_of")
    entries, _ = context(workspace, "where is words_of defined?")
    assert entries[0].definition == "r/lib/words.py::words_of"


def test_a_question_that_is_one_name_puts_the_file_defining_it_first_a_test_too(tmp_path: Path) -> None:
    """A test counts for half after fusion, which left a name only a test defines below the code (measured on the
    three repositories: first for 11 of 156 such names as a third ranking, 156 of 156 as a tier)."""
    repo(tmp_path, "r", NAMED)
    workspace = Workspace.open(tmp_path)
    assert find(workspace, "counted_text")[0].file == "r/tests/test_count.py"
    assert find(workspace, "count_words")[0].file == "r/lib/count.py"


def test_the_names_a_question_spells_are_those_written_as_code_or_the_whole_question() -> None:
    assert names("where is words_of defined?") == ("words_of",)
    assert names("what does readFile do, and Graph.definition()") == ("Graph.definition", "readFile")
    assert names("`Workspace`?") == ("Workspace",)
    assert names("where is the workspace opened") == ()


def test_a_name_many_files_define_puts_none_of_them_first(tmp_path: Path) -> None:
    """Review round 1 of 0.3.3: `__init__`, which twelve classes define, put their twelve files first, and the file
    the question's words find fell out of the top 10."""
    files = {f"lib/kind{i}.py": f"class Kind{i}:\n    def __init__(self):\n        pass\n" for i in range(12)}
    files["lib/store.py"] = 'def write_orders(orders):\n    """Write the orders to disk."""\n'
    repo(tmp_path, "r", files)
    workspace = Workspace.open(tmp_path)
    assert find(workspace, "where are orders written to disk after __init__")[0].file == "r/lib/store.py"


def test_names_that_together_more_files_define_put_none_of_them_first(tmp_path: Path) -> None:
    """Review round 2 of 0.3.3: twelve names, each one file's, put their twelve files first, and the file the
    question's words find, first without them, out of the top 10."""
    files = {f"pkg/m{i}.py": f"def fn_{i}():\n    pass\n" for i in range(12)}
    files["pkg/orders.py"] = 'def ship(order):\n    """Ship the orders to the customers who placed them."""\n'
    repo(tmp_path, "r", files)
    asked = "how are orders shipped to customers? see " + " ".join(f"fn_{i}" for i in range(12))
    assert "r/pkg/orders.py" in [hit.file for hit in find(Workspace.open(tmp_path), asked)]


def test_a_hit_that_matches_no_word_of_the_question_says_no_words(tmp_path: Path) -> None:
    """Review round 1 of 0.3.3: a file first for the name it defines may hold none of the question's words, and its
    line ended "(words: )"."""
    from codegraph_rag import render

    repo(tmp_path, "r", {"lib/act.py": "def do_it():\n    pass\n"})
    found = find(Workspace.open(tmp_path), "do_it")
    assert render.hits(found) == "1. r/lib/act.py - do_it"


def test_a_hit_s_definitions_say_their_first_lines(tmp_path: Path) -> None:
    """The read-only audit of 2026-12-23, P2: a hit named its definitions with no line (`workspace.py -
    Workspace.open; _Open.workspace`), so each took a read of its file to find. Each says its first line, its first
    decorator's where it has one, as codegraph's `Symbol.first` holds it, where the workspace is given."""
    from codegraph_rag import render

    code = "import os\n\n\ndef do_it():\n    pass\n\n\nclass Box:\n    @staticmethod\n    def do_it():\n        pass\n"
    repo(tmp_path, "r", {"lib/act.py": code})
    workspace = Workspace.open(tmp_path)
    found = find(workspace, "do_it")
    assert render.hits(found, workspace) == "1. r/lib/act.py - Box.do_it:9; do_it:4"
