"""Duplicates and similar code across the workspace's repositories, each a lead with its score, never a link (as
codegraph never guesses, a copy is a finding to read, not a fact the graph holds):

- `duplicates`: the definitions of a definition, a file or a folder that another holds the same (`exact`: the same
  code, its names too), the same under other names and literals (`renamed`), or of the same shape for at least
  `NEAR` of its pieces (`near`), a file or a folder rolled up per other file or folder;
- `duplicate_groups`: every group of exact and of renamed copies, a class's methods folded into the class;
- `similar`: the definitions like one, ranked by the words codegraph_rag indexes for each (its name's, twice, its
  module's and its docstring's: BM25) fused with the imports its body uses (`IMPORTS` or more), with their scores.

Each function, method and class codegraph lists is read from its tree, never from its text: two 8-byte blake2b hashes
of its body (`exact`, its names and literals kept; `renamed`, its names numbered by first appearance and its literals
reduced to their type, so no secret reaches even a hash), its docstrings, comments, formatting and decorators left
out, the name it is defined by too; its size in statements of logic, a class's field declarations not counted; and
the names its body loads that an import or a definition of its file binds; and, for one of `RENAMED_FLOOR` statements
or more, its shape: its tree's nodes in pre-order, one character each for the node's type or a literal's (`_CODES`),
made in the same walk. Those are kept per file with the other caches (`cache.py`), by a hash of the file's text, as
its record is; no text of the code, a shape not even a name. A near copy is found from each definition's 5-node pieces
of its shape, made from the kept shapes at the first question that asks for one and held in memory, so a file is
parsed again only where its text changed (the principal audit of 2026-12-15, section 1.4, validated, and the owner's
approval of 2026-12-15: before 0.5.0 the shapes were never kept, and the first near question of each workspace, so of
each process and each edit, parsed every file again).

Measured by a prototype on the owner's three repositories (codegraph, adk_spec, adk_review) and arjancodes-examples,
each group read: exact groups at `EXACT_FLOOR` statements or more 27 of 29 real copies, none false; renamed groups at
`RENAMED_FLOOR` or more, outside the tests, 6 of 9 (below it, a pair of two statements matched any other pair of the
same form); near pairs at `NEAR` or more about half real outside the tests, and a class of field declarations alone
matched every other record, hence their not counting; similar leads, 26% relevant among the top 3. Measured again
on this module over the owner's workspace of 20 repositories (2026-12-08): the 298 before/after pairs of
arjancodes-examples identical in text hash alike, and the 206 of them above the floor are each found; fingerprints
take 1.4 s for adk_review's 3,560 definitions (one more parse of each file), 0.6 MB of JSON, 11-13 s for the
workspace's 38,500 made anew, then only an edited file's again (`prints`); the near pieces 6.6 s and 155 MB for its
25,500 definitions of 3 statements or more, 4.5 s of it parsing again, at the first question that asks; after it, an
answer takes 0.01-0.05 s. With the shapes kept (2026-12-15, eight repositories of 3,692 Python files, 30,643
definitions, 19,917 compared as near copies, at load averages of 8 to 17 on 12 CPUs): the first near question 1.2-1.3 s,
from 3.7-3.9 s; the fingerprints' cache 7.0 MiB, from 4.9 MiB; making it anew as before within the noise (CPU 4.9-5.7 s
against 5.0-6.3 s); the pieces 114 MB held and 159 MB at their peak, from 124 MB and 203 MB, a run of codes a smaller
key than a tuple of labels; every piece and every `duplicates` answer of the 23,359 definitions compared the same."""

from __future__ import annotations

import ast
import hashlib
import math
import sys
from collections import Counter, defaultdict
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from codegraph import Graph
from codegraph.extract import _blocks, _parsed  # how codegraph walks a module's statements: one rule for both
from codegraph.model import LOCALS
from codegraph.words import words_of

from . import cache, query, records, search
from .model import Finding, at_least_one, file_of, name_of, outer_of, repo_of
from .once import Once

if TYPE_CHECKING:
    from .workspace import Workspace

How = Literal["exact", "renamed", "near"]

#: The fewest statements of logic an exact copy has, and a renamed or a near one: below them, any two small
#: definitions of one form matched (measured in the module's docstring).
EXACT_FLOOR = 2
RENAMED_FLOOR = 3
#: The share of two definitions' pieces they hold in common (Jaccard) for a near copy; exact, as a fraction.
NEAR = Fraction(4, 5)
#: Nodes to a piece of a tree, a piece repeated counted as often as it is.
PIECE = 5
#: The fewest imported names a definition uses for their overlap to rank leads; with fewer, words alone rank them.
IMPORTS = 3
#: How many leads each ranking gives the fusion.
RANKED = 50
#: The strongest first: how a pair of definitions is matched is said once, by the strongest.
_ORDER: dict[str, int] = {"exact": 0, "renamed": 1, "near": 2}
#: The groups `duplicate_groups` makes, each kind at its floor.
_FLOORS: tuple[tuple[How, int], ...] = (("exact", EXACT_FLOOR), ("renamed", RENAMED_FLOOR))

#: A node's fields that are no code: its context, a type comment, a literal's `u` prefix, a t-string's own text (its
#: field's tree is read), and its decorators, wiring rather than logic (`@pytest.fixture` on a helper otherwise the
#: same, measured).
_SKIPPED = frozenset({"ctx", "type_comment", "kind", "str", "decorator_list"})
_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
#: A class body's declarations, `x: int`, `x = 1`, `...`, `pass`: a record's shape, no logic.
_DECLARATIONS = (ast.AnnAssign, ast.Assign, ast.Pass, ast.Expr)
#: Literals that say what code does, kept in the renamed hash and a piece.
_KEPT = (bool, type(None), type(...))
#: The most bits of an integer the exact hash reads in decimal, past them in hexadecimal (`_literal`): one below 2**2000
#: has at most 603 decimal digits, which Python converts whatever its limit, never set below 640
#: (`sys.int_info.str_digits_check_threshold`).
_DECIMAL_BITS = 2000
#: What a near copy reads of a node (`_code`): its type's name, a literal's type's, or, for a literal `_KEPT`, the
#: literal as written. Every node class of the running Python's `ast` is one, by its module's names, never by
#: `ast.AST.__subclasses__()`, which a subclass any code in the process defines would change: a kept shape is read by
#: the codes of the process that wrote it (the cache's key holds Python's version and this module's source).
_LABELS = sorted(
    {value.__name__ for value in vars(ast).values() if isinstance(value, type) and issubclass(value, ast.AST)}
    - {"Constant"}
    | {"True", "False", "None", "Ellipsis", *(f"Constant:{one.__name__}" for one in (str, bytes, int, float, complex))}
)
#: One character for each label, none JSON escapes (`"`, `\`, a control): printable ASCII first, then Latin-1's
#: letters and Latin Extended-A, so a shape is one byte a node in memory and one or two in the cache (written so,
#: `cache.save`'s `utf8`), never the six of its escape (`\u00c0`). 141 labels on Python 3.14, of 284 characters.
_ALPHABET = [chr(at) for at in (*range(0x21, 0x7F), *range(0xC0, 0x180)) if chr(at) not in '"\\']
_CODES: dict[str, str] = dict(zip(_LABELS, _ALPHABET, strict=False))
_CODED = frozenset(_CODES.values())


@dataclass(frozen=True, slots=True)
class Print:
    """A definition's fingerprint: its two hashes (hex), its statements of logic, the names its body loads that its
    file binds by an import or a definition, and, where it has `RENAMED_FLOOR` statements or more, as a near copy is
    compared, its shape: its tree's nodes in pre-order, a code each (`_code`), so no text of the code, not even a
    name; empty for a smaller one."""

    exact: str
    renamed: str
    size: int
    names: tuple[str, ...]
    shape: str


@dataclass(frozen=True, slots=True, order=True)
class Clone:
    """A definition of the asked place, and another it matches: `how` (`exact`, `renamed`, `near`), and `score`, 1
    for the first two, the share of pieces in common for a near copy."""

    definition: str
    other: str
    how: How
    score: float


@dataclass(frozen=True, slots=True, order=True)
class Share:
    """How many of the asked place's `of` definitions large enough to compare have a copy in `place`."""

    place: str
    matched: int
    of: int


@dataclass(frozen=True, slots=True)
class Duplicates:
    """The copies of the asked place's definitions (`compared`: those large enough), a class's methods folded into
    the class where the two classes are copies; for a file, how many have one in each other file, for a folder, in
    each other folder; and what the answer is "at least" of: the files not parsed."""

    asked: str
    compared: int
    clones: tuple[Clone, ...]
    shares: tuple[Share, ...]
    unknown: tuple[Finding, ...]


@dataclass(frozen=True, slots=True, order=True)
class CloneGroup:
    """Definitions that are copies of one another, `how` (`exact` or `renamed`), of `statements` of logic each."""

    how: How
    statements: int
    members: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Groups:
    """Every group of copies, the largest code first, and the files not parsed; `within`, the place every group has
    a member in, where the question named one."""

    groups: tuple[CloneGroup, ...]
    unknown: tuple[Finding, ...]
    within: str = ""


@dataclass(frozen=True, slots=True, order=True)
class Lead:
    """A definition like the one asked about, at `rank` (1 first): its fused `score`, and its two parts, the BM25
    score of its words and the weighted share of the imports both use (0 where that ranking does not hold it)."""

    rank: int
    definition: str
    score: float
    words: float
    imports: float


def duplicates(workspace: Workspace, target: str, *, tests: bool = False) -> Duplicates:
    """The copies of `target`'s definitions across the workspace: `target` a definition's id (a class with its
    methods), a file's (`repo/path`) or a folder's (`repo/folder`, or a repository); copies in tests only where
    `tests`, as are a folder's own tests. `ValueError` for a target the workspace does not hold, naming those it may
    be."""
    held = workspace.clones
    asked, place = _asked(workspace, target)
    keys = [key for key in held.under(asked, place) if tests or place != "folder" or not held.test(key)]
    compared = [key for key in keys if held.prints[key].size >= EXACT_FLOOR]
    found = [one for key in compared for one in held.clones_of(key, tests)]
    pairs = {(one.definition, one.other) for one in found}
    inside = set(compared)  # a pair inside the asked place is said once
    kept = tuple(
        one for one in found if not _folded(one, pairs) and (one.other not in inside or one.definition < one.other)
    )
    return Duplicates(asked, len(compared), kept, _shares(found, asked, place, len(compared)), held.unknown)


def duplicate_groups(workspace: Workspace, *, tests: bool = False, within: str = "") -> Groups:
    """Every group of exact copies, and of renamed ones that are no exact group, the definitions in tests only where
    `tests`; a group whose every member is inside a class of a group of its kind is folded into it. Given `within` (a
    repository, a folder or a file), the groups with a member there alone, each whole, as its copies elsewhere are the
    lead: on four repositories, 836 groups and 237 KB of JSON, with nothing to narrow them (the audit of 0.4.0).
    `ValueError` for a place the workspace does not hold, naming its repositories."""
    place, kind = _place(workspace, within) if within else ("", "")
    held = workspace.clones
    found: list[CloneGroup] = []
    for how, floor in _FLOORS:
        by_hash: dict[str, list[str]] = defaultdict(list)
        for key, one in sorted(held.prints.items()):
            if one.size >= floor and (tests or not held.test(key)):
                by_hash[one.exact if how == "exact" else one.renamed].append(key)
        groups = [keys for keys in by_hash.values() if len(keys) > 1]
        if how == "renamed":  # an exact group is said once, as exact
            groups = [keys for keys in groups if len({held.prints[key].exact for key in keys}) > 1]
        grouped = {key for keys in groups for key in keys}
        found += [
            CloneGroup(how, held.prints[keys[0]].size, tuple(keys))
            for keys in groups
            if not all(outer_of(key) & grouped for key in keys)
        ]
    found.sort(key=lambda one: (-one.statements, _ORDER[one.how], one.members))
    if place:
        there = set(held.under(place, kind))
        found = [one for one in found if not there.isdisjoint(one.members)]
    return Groups(tuple(found), held.unknown, place)


def _place(workspace: Workspace, given: str) -> tuple[str, str]:
    """A repository, a folder or a file the workspace holds, as `duplicate_groups` narrows to it, and which it is
    (`file`, or `folder` for a repository too, as `Clones.under` reads them); `ValueError` naming the repositories
    otherwise."""
    place = given.rstrip("/")
    if place in workspace.files:
        return place, "file"
    if any(one.startswith(f"{place}/") for one in workspace.files):
        return place, "folder"
    raise ValueError(
        f"no repository, folder or file {given!r} in the workspace: give repo, repo/folder or repo/path; the "
        f"repositories are {', '.join(sorted(workspace.repos))}"
    )


def similar(workspace: Workspace, definition: str, *, limit: int = 10, tests: bool = False) -> tuple[Lead, ...]:
    """The definitions like `definition`, best first: its name's and its docstring's words against every other's
    (BM25 over the words codegraph_rag indexes), fused (reciprocal rank) with the share of the imports both use,
    weighed by how rare each is, where it uses `IMPORTS` or more; none in its own file, and none in a test unless
    `tests`. Leads to read, never links. `ValueError` for a limit below 1, which found none and said none is like it
    (the audit of 0.4.0)."""
    at_least_one(limit=limit)
    held = workspace.clones
    key = _definition(workspace, definition)
    allowed = {one for one in held.prints if file_of(one) != file_of(key) and (tests or not held.test(one))}
    asked = [*words_of(name_of(key)), *words_of(held.docstring(key))]
    by_words = {one: score for one, score in workspace.definition_index.scores(asked).items() if one in allowed}
    by_imports = held.overlap(key, allowed) if len(held.uses[key]) >= IMPORTS else {}
    rankings = [search.ranked(scores)[:RANKED] for scores in (by_words, by_imports) if scores]
    fused = sorted(search.fused(*rankings).items(), key=lambda one: (-one[1], one[0]))[:limit]
    return tuple(
        Lead(rank, one, score, by_words.get(one, 0.0), by_imports.get(one, 0.0))
        for rank, (one, score) in enumerate(fused, 1)
    )


class Clones:
    """A workspace's fingerprints, joined: every definition's, by id, and by each hash; its near pieces made at the
    first question that asks for them; and the files not parsed, whose code no answer compares (`unknown`). It holds
    what it reads of the workspace, never the workspace: through `Workspace.clones`, that was a cycle, which kept a
    replaced workspace's near pieces (129-155 MB on the owner's workspace) until the cycle collector ran (the simplify
    pass over 0.4.0)."""

    def __init__(self, workspace: Workspace) -> None:
        self._graphs, self._texts, self._tests = workspace.graphs, workspace.texts, workspace.tests
        self.unknown = tuple(query._unparsed(workspace, workspace.graphs))
        self.prints: dict[str, Print] = {}
        for name, graph in sorted(workspace.graphs.items()):
            held = prints(workspace.root, name, workspace.texts.get(name, {}), graph, workspace.use_cache)
            self.prints.update((f"{name}/{key}", one) for key, one in sorted(held.items()))
        self._exact: dict[str, list[str]] = defaultdict(list)
        self._renamed: dict[str, list[str]] = defaultdict(list)
        for key, one in self.prints.items():
            self._exact[one.exact].append(key)
            self._renamed[one.renamed].append(key)

    def test(self, key: str) -> bool:
        return file_of(key) in self._tests

    def under(self, asked: str, place: str) -> list[str]:
        """The definitions of the asked place: a definition and those inside it, a file's, or a folder's."""
        if place == "definition":
            return [key for key in self.prints if key == asked or key.startswith(f"{asked}.")]
        if place == "file":
            return [key for key in self.prints if file_of(key) == asked]
        return [key for key in self.prints if file_of(key).startswith(f"{asked}/")]

    def clones_of(self, key: str, tests: bool) -> list[Clone]:
        """The definitions `key` matches, each by its strongest kind, none inside it or holding it."""
        one = self.prints[key]
        found: dict[str, Clone] = {}
        if one.size >= EXACT_FLOOR:
            found |= {other: Clone(key, other, "exact", 1.0) for other in self._exact[one.exact]}
        if one.size >= RENAMED_FLOOR:
            for other in self._renamed[one.renamed]:
                found.setdefault(other, Clone(key, other, "renamed", 1.0))
            for other, score in self.near.like(key):
                found.setdefault(other, Clone(key, other, "near", score))
        # `query._takes`: one of the two holds the other (a class and its method), or they are one
        kept = (
            one for other, one in found.items() if not query._takes(key, {other}) and (tests or not self.test(other))
        )
        return sorted(kept, key=lambda one: (_ORDER[one.how], -one.score, one.other))

    @Once
    def near(self) -> Near:
        """Every definition of `RENAMED_FLOOR` statements or more, by its pieces, made from the shapes kept with the
        fingerprints: no file is parsed again (the principal audit of 2026-12-15, section 1.4: each new workspace,
        so each edit, parsed every file again here)."""
        return Near({key: one.shape for key, one in self.prints.items() if one.size >= RENAMED_FLOOR})

    @Once
    def uses(self) -> dict[str, frozenset[str]]:
        """What each definition's body uses: the definition an import takes, the file it binds, or the module outside
        the repository it names (`ext:` its dotted name), or a definition of its own file."""
        bound = {
            file: names for repo, graph in self._graphs.items() for file, names in _bound(graph, f"{repo}/").items()
        }
        found = {}
        for key, one in self.prints.items():
            names = bound.get(file_of(key), {})
            found[key] = frozenset(names[name] for name in one.names if name in names)
        return found

    @Once
    def holders(self) -> dict[str, list[str]]:
        """The definitions that use each use."""
        found: dict[str, list[str]] = defaultdict(list)
        for key, uses in self.uses.items():
            for use in sorted(uses):
                found[use].append(key)
        return dict(found)

    @Once
    def weights(self) -> dict[str, float]:
        """How rare each use is: its inverse document frequency over every definition."""
        return {use: math.log(len(self.uses) / len(keys)) for use, keys in self.holders.items()}

    def overlap(self, key: str, allowed: Collection[str]) -> dict[str, float]:
        """Each other definition's share of the uses both hold, each use weighed by how rare it is, summed in sorted
        order so the floats are the same in every process."""
        mine = self.uses[key]
        found = {}
        for other in sorted({other for use in mine for other in self.holders[use]} & set(allowed)):
            theirs = self.uses[other]
            union = sum(self.weights[use] for use in sorted(mine | theirs))
            shared = sum(self.weights[use] for use in sorted(mine & theirs))
            if union > 0 and shared > 0:
                found[other] = shared / union
        return found

    def docstring(self, key: str) -> str:
        """A definition's docstring, read from the text the workspace holds."""
        repo, path = repo_of(key), file_of(key).partition("/")[2]
        tree, _why = _parsed(self._texts.get(repo, {}).get(path, ""))
        if tree is None:
            return ""
        for qualname, node in _definitions(tree):
            if f"{file_of(key)}::{qualname}" == key:
                return ast.get_docstring(node) or ""
        return ""


class Near:
    """Each definition's pieces, as a bag (a piece repeated counted as often), and an index of the rarest of them:
    a pair whose Jaccard is `NEAR` or more holds one of the rarest pieces of each (prefix filtering, so none is
    missed), and each candidate's Jaccard is counted exactly."""

    def __init__(self, shapes: Mapping[str, str]) -> None:
        numbers: dict[object, int] = {}
        self.keys = sorted(shapes)
        self.sets = [_pieces(shapes[key], numbers) for key in self.keys]
        self.at = {key: at for at, key in enumerate(self.keys)}
        held = Counter(piece for pieces in self.sets for piece in pieces)
        rank = {piece: at for at, piece in enumerate(sorted(held, key=lambda piece: (held[piece], piece)))}
        self.rarest = [sorted(pieces, key=rank.__getitem__)[: _prefix(len(pieces))] for pieces in self.sets]
        self.index: dict[int, list[int]] = defaultdict(list)
        for at, rarest in enumerate(self.rarest):
            for piece in rarest:
                self.index[piece].append(at)

    def like(self, key: str) -> Iterator[tuple[str, float]]:
        """Every other definition whose pieces are `NEAR` or more the same as `key`'s, with that share."""
        at = self.at.get(key)
        if at is None:
            return
        mine = self.sets[at]
        candidates = {other for piece in self.rarest[at] for other in self.index[piece]}
        for other in sorted(candidates - {at}):
            theirs = self.sets[other]
            if not (NEAR * len(theirs) <= len(mine) and NEAR * len(mine) <= len(theirs)):
                continue
            shared = len(mine & theirs)
            if Fraction(shared, len(mine) + len(theirs) - shared) >= NEAR:
                yield self.keys[other], shared / (len(mine) + len(theirs) - shared)


def prints(root: Path, repo: str, texts: Mapping[str, str], graph: Graph, use_cache: bool) -> dict[str, Print]:
    """A repository's fingerprints by definition id (`path::qualname`): each file's from the cache where it holds them
    for the file's text now (`records.digest`), as the record cache holds records, the others made and kept there. A
    file's are its text's alone: its definitions, their first lines and the names it binds are its own facts. Kept by
    the repository's label, one edit fingerprinted the whole repository again (the simplify pass over 0.4.0, five
    repositories' fingerprints after one edit in adk_review: 0.96 s, then 0.07 s by file; with no edit, 0.04 s, then
    0.06 s, every file's text hashed)."""
    name = f"{repo}.clones.json"
    key = cache.code_key((*records.MAKERS, sys.modules[__name__])) if use_cache else None
    held = (cache.load(root, name, key) if key is not None else None) or {}
    digests = {path: records.digest(texts[path]) for path in sorted(_listed(graph).keys() & texts.keys())}
    by_file: dict[str, dict[str, Print]] = {}
    for path, digest in digests.items():
        if (kept := _kept(held.get(path), path, digest)) is not None:
            by_file[path] = kept
    if changed := [path for path in digests if path not in by_file]:
        by_file |= {path: {} for path in changed}
        for one, made in prints_of_repo({path: texts[path] for path in changed}, graph).items():
            by_file[file_of(one)][one] = made
        if key is not None:
            value = {
                path: [digests[path], {one: _written(made) for one, made in found.items()}]
                for path, found in by_file.items()
            }
            cache.save(root, name, key, value, utf8=True)
    return {one: made for found in by_file.values() for one, made in found.items()}


def _written(made: Print) -> list:
    """A fingerprint as the cache writes it, in JSON: a list of its fields, in their order (`_PRINT` reads it back)."""
    return [made.exact, made.renamed, made.size, list(made.names), made.shape]


def prints_of_repo(texts: Mapping[str, str], graph: Graph) -> dict[str, Print]:
    """The fingerprint of every function, method and class in the repository's files of `texts` that parse, by id."""
    bound = _bound(graph)
    firsts = {one.id: one.first for one in graph.symbols}
    return {
        key: _print(node, bound.get(file_of(key), {}).keys()) for key, node in _nodes(texts, _listed(graph), firsts)
    }


def _listed(graph: Graph) -> dict[str, set[str]]:
    """The functions, methods and classes codegraph lists, by id, by file."""
    found: dict[str, set[str]] = defaultdict(set)
    for one in graph.symbols:
        if one.kind != "variable":
            found[one.path].add(one.id)
    return found


def _nodes(
    texts: Mapping[str, str], wanted: Mapping[str, Collection[str]], firsts: Mapping[str, int]
) -> Iterator[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef]]:
    """Each wanted definition's tree, by its id under its file's key in `texts` and `wanted`, each file parsed once; of
    two defined by one name, the one codegraph keeps (`_first`)."""
    for file in sorted(wanted.keys() & texts.keys()):
        tree, _why = _parsed(texts[file])
        if tree is None:
            continue
        left = set(wanted[file])
        for qualname, node in _definitions(tree):
            if (key := f"{file}::{qualname}") in left and _first(node) == firsts[key]:
                left.discard(key)
                yield key, node


def _print(root: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, bound: Collection[str]) -> Print:
    """A definition's fingerprint, its tree walked once with an explicit stack (no recursion over input): pre-order,
    each node's children closed, so two trees hash alike only where they are alike; the same walk codes its shape,
    kept only where near copies compare it."""
    exact, renamed = hashlib.blake2b(digest_size=8), hashlib.blake2b(digest_size=8)
    numbers: dict[str, int] = {}
    shape: list[str] = []
    loaded: set[str] = set()
    size = 0
    stack: list[tuple[ast.AST | None, bool]] = [(root, False)]
    while stack:
        node, in_class = stack.pop()
        if node is None:
            exact.update(b")\x1f")
            renamed.update(b")\x1f")
            continue
        children, scalars = _read(node)
        shape.append(_code(node))
        spelled, numbered = _labels(node, scalars, node is root, numbers)
        exact.update(spelled.encode("utf-8", "surrogatepass") + b"\x1f")
        renamed.update(numbered.encode("utf-8", "surrogatepass") + b"\x1f")
        if isinstance(node, ast.stmt) and node is not root and not (in_class and isinstance(node, _DECLARATIONS)):
            size += 1
        if isinstance(node, ast.Name) and node.id in bound and isinstance(node.ctx, ast.Load):
            loaded.add(node.id)
        stack.append((None, False))
        held = isinstance(node, ast.ClassDef)
        stack.extend((child, held) for child in reversed(children))
    kept = "".join(shape) if size >= RENAMED_FLOOR else ""
    return Print(exact.hexdigest(), renamed.hexdigest(), size, tuple(sorted(loaded)), kept)


def _read(node: ast.AST) -> tuple[list[ast.AST], list[tuple[str, object]]]:
    """A node's children that are its code, in order, and its other fields: never its decorators, nor a
    definition's docstring; where a list of nodes has a hole (`{**a}`'s key, a keyword argument with no default),
    where it is, as a field, so `{**a, **b}` and `{a: b}` differ."""
    children: list[ast.AST] = []
    scalars: list[tuple[str, object]] = []
    for field in node._fields:
        if field in _SKIPPED:
            continue
        value = getattr(node, field, None)
        if isinstance(value, ast.AST):
            children.append(value)
        elif isinstance(value, list) and any(isinstance(one, ast.AST) for one in value):
            if field == "body" and isinstance(node, _DEFINITIONS) and _is_docstring(value[0]):
                value = value[1:]
            children.extend(one for one in value if isinstance(one, ast.AST))
            if None in value:
                scalars.append((field, "".join("_" if one is None else "n" for one in value)))
        else:
            scalars.append((field, value))
    return children, scalars


def _labels(node: ast.AST, scalars: list[tuple[str, object]], root: bool, numbers: dict[str, int]) -> tuple[str, str]:
    """A node's label as each hash reads it: its type and its fields that are no node; names spelled, or numbered by
    first appearance (an attribute's apart from a variable's: `.x` and `x`); literals as written, or by their type
    alone; the name a definition is defined by left out, as a copy may be named anew."""
    exact, renamed = [type(node).__name__], [type(node).__name__]
    for field, value in scalars:
        if root and field == "name":
            continue
        if isinstance(node, ast.Constant):
            exact.append(_literal(value))
            renamed.append(repr(value) if isinstance(value, _KEPT) else type(value).__name__)
        elif isinstance(value, str) or (isinstance(value, list) and value):  # a name, or names (`global a, b`)
            spelled = [value] if isinstance(value, str) else [str(one) for one in value]
            exact.append(",".join(spelled))
            renamed.append(",".join(f"#{numbers.setdefault(_named(field, one), len(numbers))}" for one in spelled))
        else:  # a number (`level`, `conversion`), None, or an empty list
            exact.append(repr(value))
            renamed.append(repr(value))
    return "\x1e".join(exact), "\x1e".join(renamed)


def _literal(value: object) -> str:
    """A literal as the exact hash reads it: as written (`repr`), but an integer of more than `_DECIMAL_BITS` bits in
    hexadecimal, which no decimal `repr` can be. Review round 1 of 0.4.0, F8: `repr` of an integer past Python's limit
    on decimal digits (4,300 by default, `sys.get_int_max_str_digits`) raised ValueError, though `0x` and 3,700 f's
    parse, and every question of copies in the workspace failed. A size, not that limit, says which: the limit is the
    process's own setting, and a fingerprint is the same in every process. The renamed hash reads an integer by its
    type alone."""
    if isinstance(value, int) and value.bit_length() > _DECIMAL_BITS:
        return hex(value)
    return repr(value)


def _named(field: str, name: str) -> str:
    return f".{name}" if field == "attr" else name


def _is_docstring(node: ast.AST) -> bool:
    return isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)


def _code(node: ast.AST) -> str:
    """A node as a near copy reads it, one character (`_CODES`): its type, a literal's type (or the literal, for those
    `_KEPT`); no name, no other literal."""
    if isinstance(node, ast.Constant):
        value = node.value
        return _CODES[repr(value) if isinstance(value, _KEPT) else f"Constant:{type(value).__name__}"]
    return _CODES[type(node).__name__]


def _pieces(shape: str, numbers: dict[object, int]) -> frozenset[int]:
    """A shape's runs of `PIECE` nodes (`PIECE` codes) as a bag: each piece, and each piece with its repeat's count (so
    three fields and six differ), numbered in the order the workspace's definitions are read, so every process numbers
    them alike, and each number one object every set holding it shares: 155 MB held for the 25,495 definitions of the
    owner's workspace, against 223 MB with a number made for each set (measured). A run of codes is numbered where a
    run of labels was before 0.5.0: one code a label, so the numbers, and every answer, are the same."""
    seen: Counter[int] = Counter()
    found = set()
    for at in range(max(1, len(shape) - PIECE + 1)):
        piece = numbers.setdefault(shape[at : at + PIECE], len(numbers))
        seen[piece] += 1
        found.add(numbers.setdefault((piece, seen[piece]), len(numbers)))
    return frozenset(found)


def _prefix(size: int) -> int:
    """How many of a set's rarest pieces any set `NEAR` or more like it shares one of."""
    return size - math.ceil(NEAR * size) + 1


def _definitions(tree: ast.Module) -> Iterator[tuple[str, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef]]:
    """Each function and class a module or a class defines, with its qualified name, as codegraph walks them: in an
    `if`, a `try`, a loop or a `with` too, never inside a function. A class made in a function, a definition of
    codegraph's since 0.5.0 (`outer.<locals>.Cls`), is compared as part of its function's tree, never on its own: a
    copy of the function holds it, and no fingerprint of it alone is cached (a limit, named)."""
    stack: list[tuple[ast.stmt, str]] = [(one, "") for one in reversed(tree.body)]
    while stack:
        node, prefix = stack.pop()
        if isinstance(node, _DEFINITIONS):
            yield f"{prefix}{node.name}", node
            if isinstance(node, ast.ClassDef):
                stack.extend((one, f"{prefix}{node.name}.") for one in reversed(node.body))
        else:
            stack.extend((one, prefix) for one in reversed(_blocks(node)))


def _first(node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> int:
    """A definition's first line, its first decorator's, as codegraph's `Symbol.first`: of two defined by one name (a
    property and its setter), the one codegraph keeps."""
    return min([node.lineno, *(one.lineno for one in node.decorator_list)])


def _bound(graph: Graph, prefix: str = "") -> dict[str, dict[str, str]]:
    """What each name a file binds by an import or a definition at its top is, by the file's path after `prefix`: the
    definition an import takes, else the file it names, else the module outside the repository (`ext:` its dotted
    name); a definition of the file itself. Of two imports of one name, the first. Its names are those a body's use
    may be resolved by (`_print`)."""
    found: dict[str, dict[str, str]] = defaultdict(dict)
    for one in graph.imports:
        if one.symbol or one.target:
            use = f"{prefix}{one.symbol or one.target}"
        else:
            use = f"ext:{'.'.join(part for part in (one.module, one.name) if part)}"
        found[f"{prefix}{one.path}"].setdefault(one.bound, use)
    for one in graph.symbols:
        if one.kind in ("function", "class"):
            found[f"{prefix}{one.path}"].setdefault(one.qualname, f"{prefix}{one.id}")
    return found


#: How a cached fingerprint is read back (`records.reader`).
_PRINT = records.reader(Print)


def _kept(value: object, path: str, digest: str) -> dict[str, Print] | None:
    """A file's cached fingerprints, or None where they are of another text or do not read as this version writes
    them: each a definition of the file, each field of its type, each shape as `_print` makes it (`_shaped`)."""
    if not (isinstance(value, list) and len(value) == 2 and value[0] == digest and isinstance(value[1], dict)):
        return None
    try:
        found = {key: _PRINT(one) for key, one in value[1].items()}
    except records.UnreadError:
        return None
    return found if all(file_of(key) == path and _shaped(one) for key, one in found.items()) else None


def _shaped(one: Print) -> bool:
    """Whether a kept shape is one `_print` makes: codes alone, and there exactly where near copies compare it. One
    read otherwise would pair definitions no parse pairs."""
    return (one.size >= RENAMED_FLOOR) == bool(one.shape) and _CODED.issuperset(one.shape)


#: What each question of copies takes, said where it is asked of none: `similar` takes a definition alone, and was told
#: to give a file or a folder, which it refuses (the read-only audit of 2026-12-23).
TAKES_DEFINITION = f"give repo/path::Name, a function, method or class; {query.FINDS}"
TAKES_PLACE = f"give repo/path::Name, a file's repo/path or a folder; {query.FINDS}"


def _asked(workspace: Workspace, target: str) -> tuple[str, str]:
    """The asked place and what it is (`definition`, `file`, `folder`), read without whitespace around it, as
    `query._subject` reads an id; `ValueError` naming what it may be."""
    target = target.strip()
    if target in workspace.files:
        return target, "file"
    folder = target.rstrip("/")
    if folder and any(one.startswith(f"{folder}/") for one in workspace.files):
        return folder, "folder"
    return _definition(workspace, target, TAKES_PLACE), "definition"


def _definition(workspace: Workspace, given: str, advice: str = TAKES_DEFINITION) -> str:
    """A function's, method's or class's id, read without whitespace around it; `ValueError` naming those it may be,
    never taking one: in a file of the workspace, its functions and classes named closest to it, ignoring case, then
    those of the name in other files (`query._not_defined`, the read-only audit of 2026-12-23: they were named in their
    order alone; review round 1 of 0.5.4), and in a file not parsed, that what it defines is not known; a file given
    where a definition is asked, said so; else those its name is, or is closest to, and the files it may be, with
    `advice`."""
    given = given.strip()
    held = workspace.clones.prints
    if given in held:
        return given
    if given in workspace.definitions and (cut := given.find(f".{LOCALS}.")) != -1:
        # A class made inside a function is codegraph's definition, which `callers` takes, but its copies are read as
        # part of its function's tree (`_definitions`): said so, never "no function or class" (review round 1 of 0.5.0).
        raise ValueError(f"{given!r} is made inside a function, compared as part of it: give {given[:cut]}")
    if (refused := query._not_defined(workspace, given, held, "function or class", advice)) is not None:
        raise refused
    if given in workspace.files:
        raise ValueError(f"{given!r} is a file: similar takes a function, method or class, as repo/path::Name")
    found = [one for one in query._named(workspace, given) or query._near(workspace, given) if one in held]
    roots = {f"{key}/": Path(repo.root) for key, repo in workspace.repos.items()}
    file = file_of(given)
    found += [one for one in query._like(file, roots, workspace.files) if one != file]
    raise ValueError(f"no function or class {given!r} in the workspace: {advice}{query._did_you_mean(found)}")


def _folded(clone: Clone, pairs: set[tuple[str, str]]) -> bool:
    """Whether a match is one of two classes' that match, a method into its class."""
    return any((mine, other) in pairs for mine in outer_of(clone.definition) for other in outer_of(clone.other))


def _shares(found: Sequence[Clone], asked: str, place: str, compared: int) -> tuple[Share, ...]:
    """For a file, how many of its compared definitions have a copy in each other file; for a folder, in each other
    folder (the folder that holds the copy), none inside it."""
    if place == "definition":
        return ()
    held: dict[str, set[str]] = defaultdict(set)
    for one in found:
        other = file_of(one.other)
        where = other if place == "file" else other.rpartition("/")[0]
        if where != asked and not where.startswith(f"{asked}/"):
            held[where].add(one.definition)
    ranked = sorted(held.items(), key=lambda one: (-len(one[1]), one[0]))
    return tuple(Share(where, len(keys), compared) for where, keys in ranked)
