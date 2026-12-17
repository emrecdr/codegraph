"""Finding code by what a question says: BM25 over each file's words (its names, comments and docstrings) and over
each definition's (its qualified name, twice, its module's and its docstring's), the second given one step along the
graph, the two rankings fused (reciprocal rank fusion), a test file counting for half where the question asks for the
code itself; the files that define a name the question spells as code first, where few do. Pure: words in, ranks
out.

Measured with `.github/skills/rag-benchmark` on 170 commits of codegraph, adk_spec and adk_review, each commit's
message the question and the non-test files it changed the answer (the owner's decision of 2026-12-08): a changed
file in the top 10 for 0.98 of the messages and 0.95 of their subjects with the code words taken out (MRR 0.84 and
0.71; 0.89 and 0.75 when first measured, on 150 commits); the plan's identifier words with a plain count, 0.46 and
0.63 (MRR 0.14 and 0.27). Tests at half: MRR +0.12 and +0.20, the intervals above zero; with the tests a commit
changed counted as answers too, -0.04 on messages (the interval [-0.08, -0.01]) and -0.04 on subjects (holding zero),
so `impact` gives a change's tests, from the graph. One step along the graph: MRR +0.06 (the first measurement, 170
commits). String literals other than docstrings left out cost nothing and keep a secret written into code out of the
index; a file's folder names added nothing (-0.01, the interval holding zero).

A name spelled as code (`words_of`, `readFile`, `Graph.definition`: an underscore, a capital after a lower-case
letter, or a dot), or a question that is one name alone (`Workspace`), is looked up exactly against each definition's
qualified name and its last part (Graphify's exact-label bonus, `serve.py::_score_query`, and `terse.py::resolve`):
the files that define it rank first, a test among them too, and it first in its file, so `context`'s first snippet is
it. Asked by name at each repository's HEAD (60 names per repository, each defined by one file outside the tests),
the defining file came first for 0.68 -> 1.00 of the names alone, 0.46 -> 0.82 of "where is NAME defined" and 0.68 ->
0.89 of "what does NAME do" (MRR +0.20, +0.25 and +0.14, each interval above zero); whole messages +0.001 [-0.012,
+0.014], subjects and the questions asking for a test unchanged. A tier, not a third fused ranking: the two measured
the same, but a test's half is taken after fusion, so fused, a name only a test defines came first for 11 of 156 such
names, against 156 as a tier. Asked "which test checks that ..." (60 tests per repository), the test was in the top
10 for none of them with tests at half, and first for 0.88 with `tests`: the command line's and the MCP tools' help
says so. A name more than `NAMED_FILES` files define is no tier (review round 1 of 0.3.3: `__init__` put twelve files
first): on 172 commits, at most 1, 2 or 3 files took whole messages' MRR +0.009 [-0.002, +0.024], +0.007 [+0.000,
+0.019] and +0.000 against every defining file first, and left every other kind as it was, `--tests` too; 3 is kept,
the largest that lost nothing. Nor are names whose files are more than `NAMED_FILES` together (review round 2 of
0.3.3: twelve names, one file's each, filled every slot): on 174 commits and 180 names, before and after on the same
commits, every kind's MRR stayed as it was (whole messages 0.85, subjects 0.71; by name 1.00, 0.88 and 0.92), and
with tests ranked as code, whole messages' went down 0.003. Ranking is this package's own: codegraph leaves it to its
callers."""

from __future__ import annotations

import ast
import functools
import io
import math
import re
import tokenize
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass

from codegraph import Graph, Import
from codegraph.extract import _parsed  # the parse that silences the parser's warnings, one rule for both packages
from codegraph.model import _MAY_NAME_FILE as MAY_NAME_FILE  # the statuses of a record that may reach a file here
from codegraph.model import LOCALS, Symbol, _named_parts
from codegraph.words import words_of

from .model import Link, file_of, in_repo, name_of

#: Words a question holds that name nothing in code.
_STOP_WORDS = (
    "a an the of to in on is it its for by and or from this that what where which who how does do with be are as at "
    "not no but so if when then than into each one two was were has have had can may now only also all any more most "
    "same other such their them they there these those we our you your my me"
)
STOP = frozenset(_STOP_WORDS.split())
#: How strongly a definition's best neighbour lifts it, against its own score: the measured setting.
HOP = 0.5
#: What a demoted file's score counts for (a test, where a question asks for the code itself).
DEMOTED = 0.5
#: Reciprocal rank fusion's constant, as in its paper (Cormack et al., 2009).
FUSE_K = 60
#: How many files may define a name the question spells as code, or all its names together, for those files to come
#: first (`defining`): the largest of 1, 2 and 3 that lost nothing on any kind of question (measured in the module's
#: docstring).
NAMED_FILES = 3
#: A name as code spells it, its dotted parts too (`Graph.definition`).
_NAME = re.compile(r"[^\W\d]\w*(?:\.[^\W\d]\w*)*")
#: What tells a name from a word: an underscore, a capital after a lower-case letter (camelCase), or a dot.
_SPELLED = re.compile(r"_|[a-z][A-Z]|\.")
#: What may stand around a question that is one name: spaces, quotes, backticks, punctuation, a call's brackets.
_AROUND = " \t\r\n`'\"?!.,:;()"

#: The fields of a statement, a handler and a case that hold statements, in each node's own order of fields.
_HOLDING = ("body", "handlers", "orelse", "finalbody", "cases")

Bag = dict[str, int]


@dataclass(frozen=True, slots=True)
class Words:
    """A repository's words: each file's and each definition's, by id (`<repo>/<path>`, `<repo>/<path>::<name>`)."""

    files: Mapping[str, Bag]
    definitions: Mapping[str, Bag]


@dataclass(frozen=True, slots=True, order=True)
class Hit:
    """A file a question finds, at `rank` (1 first), with its definitions the question names, best first."""

    rank: int
    file: str
    definitions: tuple[str, ...]
    matched: tuple[str, ...]


def words_of_repo(repo: str, texts: Mapping[str, str], graph: Graph) -> Words:
    """The words of a repository's parsed files and of its definitions, by the workspace's ids, or by the graph's own
    where `repo` is empty (`model.in_repo`). `Workspace.open` makes them a file at a time, from the parse that gives its
    facts (`records`); this is the same, from a graph already built."""
    parsed = {one.path for one in graph.files if one.parsed}
    docs: dict[str, dict[int, str]] = {}
    files: dict[str, Bag] = {}
    for path in sorted(parsed & texts.keys()):
        files[in_repo(repo, path)], docs[path] = file_words(texts[path], _parsed(texts[path])[0])
    definitions = {in_repo(repo, one.id): definition_words(one, docs.get(one.path, {})) for one in graph.symbols}
    return Words(files, definitions)


def reaching(graph: Graph) -> Iterator[Import]:
    """The graph's imports that reach a file here: those that may name one (`MAY_NAME_FILE`), and one outside the
    repository that still runs the packages here on the way to it (codegraph 0.4.1: `from pkg.fast._native import
    encode`, compiled, runs pkg's and pkg/fast's)."""
    return (one for one in graph.imports if one.status in MAY_NAME_FILE or one.packages)


def files_named(one: Import | Link) -> set[str]:
    """The files an import names, in its graph's ids (a link's are the workspace's): the module, the file of the
    definition it takes, each file that may answer it; never the packages it only runs on the way."""
    return {one.target, file_of(one.symbol) if one.symbol else "", *one.candidates} - {""}


def edges(graph: Graph) -> Iterator[tuple[str, set[str]]]:
    """Each import that reaches a file (`reaching`), as its file and the files it reaches, the packages it runs on the
    way among them, by the graph's own paths: one repository's (`near`, `repository.ranked`'s why); a workspace reads
    the same imports, by its ids, in its one list (`Workspace.forward`)."""
    for one in reaching(graph):
        yield one.path, {*files_named(one), *one.packages}


def neighbours(found: Iterable[tuple[str, Iterable[str]]]) -> dict[str, set[str]]:
    """Each file's neighbours by import, both ways, from each import's file and the files it reaches (`edges`): what
    search's one step along the graph follows (`search`'s `near`), a file never its own."""
    near: dict[str, set[str]] = defaultdict(set)
    for importer, files in found:
        for file in files:
            if file != importer:
                near[importer].add(file)
                near[file].add(importer)
    return dict(near)


def near(graph: Graph) -> dict[str, set[str]]:
    """A repository's files' neighbours by import, both ways (`neighbours` of `edges`), for one repository's search
    (`repository.ranked`): a workspace's are its imports' one list read by the same `neighbours`, the links between
    repositories among them (`Workspace.near`)."""
    return neighbours(edges(graph))


def named(definitions: Iterable[str]) -> dict[str, tuple[str, ...]]:
    """The definitions by qualified name and by its last part (`Graph.definition`, `definition`), each name's sorted:
    one lookup for the names a question spells as code (`defining`), one rule for one repository's search (the ids
    of its graph) and a workspace's (`Workspace.named`)."""
    found: dict[str, list[str]] = defaultdict(list)
    for key in sorted(definitions):
        qualname = name_of(key)
        for name in {qualname, qualname.rpartition(".")[2]} - {""}:
            found[name].append(key)
    return {name: tuple(keys) for name, keys in found.items()}


def file_words(text: str, tree: ast.Module | None) -> tuple[Bag, dict[int, str]]:
    """A parsed file's words, from its text and its tree (None where the text as given does not parse, as one holding
    a byte-order mark), and its docstrings, by the first line of what each documents."""
    found = _docstrings(tree) if tree else {}
    bag = Counter(_lexical(text))
    bag.update(word for doc in found.values() for word in words_of(doc))
    return dict(bag), found


def definition_words(symbol: Symbol, docs: Mapping[int, str]) -> Bag:
    """A definition's words: its qualified name's, twice, CPython's `<locals>` none of them (a class made in a function,
    codegraph 0.5.0), its module's and its docstring's (`docs`, its file's), as `Graph.matching` reads them."""
    bag = Counter(list(words_of(symbol.qualname.replace(LOCALS, ""))) * 2)
    bag.update(_module_words(symbol.path))
    bag.update(words_of(docs.get(symbol.first, "")))
    return dict(bag)


def question(text: str) -> list[str]:
    """A question's words, as code's are split, those that name nothing left out."""
    return [word for word in words_of(text) if word not in STOP]


def defining(asked: Iterable[str], named: Mapping[str, Sequence[str]], most: int = NAMED_FILES) -> list[str]:
    """The definitions each name of `asked` is exactly (`named`: `Workspace.named`), where at most `most` files define
    it: a name many define says not which one is meant (review round 1 of 0.3.3: `__init__`, defined in twelve files,
    put them all first and the file the question's words find out of the top 10); none where those names' files are
    more than `most` together (review round 2 of 0.3.3: twelve names, one file's each, did the same)."""
    found = []
    for name in asked:
        keys = named.get(name, ())
        if len({file_of(key) for key in keys}) <= most:
            found += keys
    return found if len({file_of(key) for key in found}) <= most else []


def names(text: str) -> tuple[str, ...]:
    """The names a question spells as code (`words_of`, `readFile`, `Graph.definition`), sorted; the whole question
    where it is one name (`Workspace`): a name alone was first for 0.89 of the names asked without that rule, 1.00 with
    it. A plain word inside a sentence is no name, as `find` is English as often."""
    whole = text.strip(_AROUND)
    if _NAME.fullmatch(whole):
        return (whole,)
    return tuple(sorted({one for one in _NAME.findall(text) if _SPELLED.search(one)}))


class Index:
    """BM25 over a bag of words per key: an inverted list per word, built once."""

    def __init__(self, bags: Mapping[str, Bag], k1: float = 1.2, b: float = 0.75) -> None:
        self._bags = bags
        self._k1, self._b = k1, b
        self._lengths = {key: sum(bag.values()) for key, bag in bags.items()}
        self._average = sum(self._lengths.values()) / max(1, len(bags))
        self._holding: dict[str, list[str]] = defaultdict(list)
        for key in sorted(bags):
            for word in bags[key]:
                self._holding[word].append(key)

    def holds(self, key: str) -> set[str]:
        """The words `key`'s bag holds."""
        return set(self._bags.get(key, {}))

    def scores(self, words: Iterable[str]) -> dict[str, float]:
        """Each key's score for the words: summed in the words' sorted order, so the floats, and the ties they
        break, are the same in every process (a set's order is the hash seed's)."""
        found: dict[str, float] = defaultdict(float)
        count = len(self._bags)
        for word in sorted(set(words)):
            keys = self._holding.get(word, ())
            if not keys:
                continue
            weight = math.log(1 + (count - len(keys) + 0.5) / (len(keys) + 0.5))
            for key in keys:
                tf = self._bags[key][word]
                norm = self._k1 * (1 - self._b + self._b * self._lengths[key] / self._average)
                found[key] += weight * tf * (self._k1 + 1) / (tf + norm)
        return found


def answer(
    text: str,
    files: Index,
    definitions: Index,
    near: Mapping[str, set[str]],
    limit: int,
    *,
    demoted: Collection[str],
    named: Callable[[], Mapping[str, Sequence[str]]],
) -> list[Hit]:
    """The files a question finds (`search`), from its text: its words (`question`), and first the files that define a
    name it spells as code (`names`, `defining`), the definitions by name (`named`) read only where it spells one, as
    `defining` of none is none. One setup for a workspace's search (`query.find`) and one repository's
    (`repository.ranked`), whose `named` makes them anew at each question."""
    spelled = names(text)
    first = defining(spelled, named()) if spelled else []
    return search(question(text), files, definitions, near, limit, demoted=demoted, named=first)


def ranked(scores: Mapping[str, float]) -> list[str]:
    """Keys by score, best first, then by key; those that scored nothing left out."""
    return [key for key, score in sorted(scores.items(), key=lambda one: (-one[1], one[0])) if score > 0]


def fused(*rankings: Sequence[str]) -> dict[str, float]:
    """Reciprocal rank fusion: each key's 1/(k + rank) summed over the rankings that hold it."""
    found: dict[str, float] = defaultdict(float)
    for ranking in rankings:
        for at, key in enumerate(ranking, 1):
            found[key] += 1 / (FUSE_K + at)
    return found


def search(
    words: Sequence[str],
    files: Index,
    definitions: Index,
    near: Mapping[str, set[str]],
    limit: int,
    *,
    demoted: Collection[str] = (),
    named: Iterable[str] = (),
) -> list[Hit]:
    """The files the words find, best first, each with its best definitions: the file ranking fused with the
    definitions' ranking by file, after one step along the graph (`near`: each file's neighbours). A file in
    `demoted` counts for `DEMOTED` of its score. The files that define one of `named` (the definitions a name the
    question spells as code is exactly: `names`, looked up in `Workspace.named`) come first, a test among them too,
    and in each file those definitions."""
    by_definition = definitions.scores(words)
    best = best_by_file(by_definition)
    stepped = {
        file: best.get(file, 0.0) + HOP * max((best.get(other, 0.0) for other in near.get(file, ())), default=0.0)
        for file in best.keys() | {other for file in best for other in near.get(file, ())}
    }
    scores = fused(ranked(files.scores(words)), ranked(stepped))
    lowered = demoted if isinstance(demoted, set | frozenset) else set(demoted)
    weighed = {file: score * (DEMOTED if file in lowered else 1.0) for file, score in scores.items()}
    exact = sorted(set(named), key=lambda key: (-by_definition.get(key, 0.0), key))
    first = {file_of(key) for key in exact}
    order = sorted(  # the named files, then the rest by score, those that scored nothing left out as `ranked` does
        (file for file in weighed.keys() | first if file in first or weighed[file] > 0),
        key=lambda file: (file not in first, -weighed.get(file, 0.0), file),
    )[: max(limit, 0)]  # a negative limit sliced from the end (an outside review, F7)
    # Only the definitions of the files answered: grouped over all, 2.40 ms a question on average (median 0.32 ms),
    # 0.74 ms so (0.13 ms), on 666 questions of a workspace of 20 repositories (the simplify pass over 0.3.3).
    shown = set(order)
    scored = {key: score for key, score in by_definition.items() if file_of(key) in shown}
    per_file: dict[str, list[str]] = defaultdict(list)
    for key in dict.fromkeys([*exact, *ranked(scored)]):
        per_file[file_of(key)].append(key)
    asked = set(words)
    return [
        Hit(rank, file, tuple(per_file.get(file, ())[:3]), tuple(sorted(asked & files.holds(file))))
        for rank, file in enumerate(order, 1)
    ]


def best_by_file(scores: Mapping[str, float]) -> dict[str, float]:
    """Each file's best definition's score: what the one step along the graph carries to its neighbours (`search`),
    and which neighbour carried it (`repository.ranked`'s why)."""
    best: dict[str, float] = {}
    for key, score in scores.items():
        file = file_of(key)
        best[file] = max(best.get(file, 0.0), score)
    return best


def _lexical(text: str) -> list[str]:
    """The words of a file's names and comments; its string literals' left out (a docstring is taken from the tree)."""
    found: list[str] = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type in (tokenize.NAME, tokenize.COMMENT):
                found += words_of(token.string)
    except tokenize.TokenError, SyntaxError:  # a file that ends mid-token keeps the words before it
        pass
    return found


def _docstrings(tree: ast.Module) -> dict[int, str]:
    """Each docstring by the first line of what it documents, as codegraph's `Symbol.first` is (its first
    decorator's, else its own), the module's at 0: every definition, in an `if` or a `try` too (the review of 0.3.0:
    a walk of definitions' bodies alone left those without their words). A definition is a statement, so only
    statements are walked, breadth first with a queue, never by recursion: `ast.walk`'s order (a handler and a case a
    level of their own), so a file's words come in the same order; 0.3.3 walked every expression too. With one parse
    for the facts and the words, 20 repositories' graphs and words took 35% less CPU (records.py, measured for
    0.4.0)."""
    found = {0: ast.get_docstring(tree) or ""}
    todo: deque[ast.AST] = deque(tree.body)
    while todo:
        node = todo.popleft()
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and (doc := ast.get_docstring(node)):
            found[min([node.lineno, *(one.lineno for one in node.decorator_list)])] = doc
        for name in _HOLDING:
            todo.extend(getattr(node, name, None) or ())
    return found


@functools.lru_cache(maxsize=1)
def _module_words(path: str) -> tuple[str, ...]:
    """A module's words, by codegraph's `_named_parts`, one rule for both: a package's by its folder, never `init` nor
    a `__main__.py`'s `main` (`Graph.matching`'s measured reason). The last path's kept alone: a file's definitions
    are read one after another (`records.record`, `words_of_repo` over the graph's sorted ids), so each file's are made
    once (the simplify pass of 0.5.3, measured on the standard library: about half of `definition_words`' time)."""
    return tuple(word for part in _named_parts(path) for word in words_of(part))
