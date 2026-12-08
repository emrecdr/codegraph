"""Finding code by what a question says: BM25 over each file's words (its names, comments and docstrings) and over
each definition's (its qualified name, twice, its module's and its docstring's), the second given one step along the
graph, the two rankings fused (reciprocal rank fusion), a test file counting for half where the question asks for the
code itself. Pure: words in, ranks out.

Measured with `.github/skills/rag-benchmark` on 150 commits of codegraph, adk_spec and adk_review, each commit's
message the question and the non-test files it changed the answer (the owner's decision of 2026-12-08): a changed
file in the top 10 for 0.99 of the messages and 0.96 of their subjects with the code words taken out (MRR 0.89 and
0.75); the plan's identifier words with a plain count, 0.54 and 0.59 (MRR 0.15 and 0.25). Tests at half: MRR +0.20
and +0.21, the intervals above zero; with the tests a commit changed counted as answers too, no difference (-0.01 and
-0.02, the intervals holding zero), so `impact` gives a change's tests, from the graph. One step along the graph:
MRR +0.06 (the first measurement, 170 commits). String literals other than docstrings left out cost nothing and keep
a secret written into code out of the index; a file's folder names added nothing (-0.01, the interval holding zero).
Ranking is this package's own: codegraph leaves it to its callers."""

from __future__ import annotations

import ast
import io
import math
import tokenize
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass

from codegraph import Graph
from codegraph.extract import _parsed  # the parse that silences the parser's warnings, one rule for both packages
from codegraph.model import module_parts
from codegraph.words import words_of

from .model import file_of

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
    """The words of a repository's parsed files and of its definitions."""
    parsed = {one.path for one in graph.files if one.parsed}
    docs: dict[tuple[str, int], str] = {}
    files: dict[str, Bag] = {}
    for path in sorted(parsed & texts.keys()):
        tree, _why = _parsed(texts[path])
        found = _docstrings(tree) if tree else {}
        docs.update({(path, line): doc for line, doc in found.items()})
        bag = Counter(_lexical(texts[path]))
        bag.update(word for doc in found.values() for word in words_of(doc))
        files[f"{repo}/{path}"] = dict(bag)
    definitions = {}
    for symbol in graph.symbols:
        bag = Counter(list(words_of(symbol.qualname)) * 2)
        bag.update(_module_words(symbol.path))
        bag.update(words_of(docs.get((symbol.path, symbol.first), "")))
        definitions[f"{repo}/{symbol.id}"] = dict(bag)
    return Words(files, definitions)


def question(text: str) -> list[str]:
    """A question's words, as code's are split, those that name nothing left out."""
    return [word for word in words_of(text) if word not in STOP]


class Index:
    """BM25 over a bag of words per key: an inverted list per word, built once."""

    def __init__(self, bags: Mapping[str, Bag], k1: float = 1.2, b: float = 0.75) -> None:
        self._bags = bags
        self._k1, self._b = k1, b
        self._lengths = {key: sum(bag.values()) for key, bag in bags.items()}
        # Never 0, which only bags of no word make: a count of 0 divided by it (an outside review of 0.3.0, F4).
        self._average = sum(self._lengths.values()) / max(1, len(bags)) or 1.0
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
) -> list[Hit]:
    """The files the words find, best first, each with its best definitions: the file ranking fused with the
    definitions' ranking by file, after one step along the graph (`near`: each file's neighbours). A file in
    `demoted` counts for `DEMOTED` of its score."""
    by_definition = definitions.scores(words)
    best: dict[str, float] = {}
    for key, score in by_definition.items():
        file = file_of(key)
        best[file] = max(best.get(file, 0.0), score)
    stepped = {
        file: best.get(file, 0.0) + HOP * max((best.get(other, 0.0) for other in near.get(file, ())), default=0.0)
        for file in best.keys() | {other for file in best for other in near.get(file, ())}
    }
    scores = fused(ranked(files.scores(words)), ranked(stepped))
    lowered = demoted if isinstance(demoted, set | frozenset) else set(demoted)
    weighed = {file: score * (DEMOTED if file in lowered else 1.0) for file, score in scores.items()}
    order = ranked(weighed)[: max(limit, 0)]  # a negative limit sliced from the end (an outside review, F7)
    per_file: dict[str, list[str]] = defaultdict(list)
    for key in ranked(by_definition):
        per_file[file_of(key)].append(key)
    asked = set(words)
    return [
        Hit(rank, file, tuple(per_file.get(file, ())[:3]), tuple(sorted(asked & files.holds(file))))
        for rank, file in enumerate(order, 1)
    ]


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
    a walk of definitions' bodies alone left those without their words). `ast.walk` keeps no recursion over input."""
    found = {0: ast.get_docstring(tree) or ""}
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and (doc := ast.get_docstring(node)):
            found[min([node.lineno, *(one.lineno for one in node.decorator_list)])] = doc
    return found


def _module_words(path: str) -> list[str]:
    """A module's words, a package's by its folder, never `init`, which matched every package's definitions
    (codegraph's measured reason, `Graph.matching`)."""
    return [word for part in module_parts(path) for word in words_of(part)]
