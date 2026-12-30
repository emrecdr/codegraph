"""What one file holds, read alone from its path and text: its symbols, its imports as written, its classes' bases, a
literal `__all__`, the folders its `sys.path` edits add where built from `__file__` (syspath.py), the names each
definition's code uses, and the pytest fixtures it may define and request (uses.py). Nothing in it depends on another
file or on the caller's rules, so a cache may keep it by the file's path, its text and `VERSION`, never by its text
alone, as each definition's id holds its path (the Graphify audit); `link` joins the files after it.

Statements are walked with an explicit stack, never by recursion, so no input the parser accepts can stop a walk;
this walk reads no expression past a signature's parts, a base's or a decorator's dotted name, a literal `__all__`,
and the attributes a method's assignments set on its object (`self.x = ...`). What each definition's code uses is
read by a walk of its own over statements and expressions, also with an explicit stack (uses.py), and kept with the
facts, each by a definition the file keeps. A reading that passes the stack or the memory all the same lists the file
unparsed (`facts_of`), so one file is lost, never the graph.

A class made inside a function is a definition, and so is each of its members, named as CPython's `__qualname__`
names them: `outer.<locals>.Cls`, `outer.<locals>.Cls.m`, `outer.<locals>.inner.<locals>.Cls` through a function
inside it, `Cls.m.<locals>.Inner` in a method (codegraph 0.5.0, item 5, amb #1214/#1215; the id agreed with
adk-review in #1219: adk-review's `self._answered(...)` in judge/config.py reached nothing, its class made inside
`_bounded`). A function inside a function, and a function's own variables and imports, stay none. So does a class
whose name its function declares `global`, which CPython binds at the module's top and names by its name alone (`C`,
`C.m`), and all inside it: 27 of the standard library's and site-packages' 6,413 class statements in functions (a
limit, named; its code stays its function's)."""

from __future__ import annotations

import ast
import re
import sys
from dataclasses import dataclass, field, replace
from typing import Literal

from .model import LOCALS, File, Kind, Symbol, listable, stem_of
from .sign import RawShape, params_of, shape_of
from .syspath import PathEdit, path_edits

# `EXPRESSION` and `_blocks` are read from here too: CLAUDE.md names the first, codegraph_rag's clones.py imports
# the second.
from .uses import (
    EXPRESSION,
    WRITING,
    RawFixture,
    RawRequest,
    RawType,
    RawUse,
    RawValue,
    _blocks,
    _branches,
    _dotted,
    _leaves,
    _names,
    declared_global,
    is_stub,
    pytest_facts,
    quiet_parse,
    typing_only,
    walk,
)

PYTHON = (".py", ".pyi")
Scope = Literal["module", "class", "function"]
#: What a syntax error may be, said beside its line: syntax newer than the running Python's, which parses the file (the
#: audit of 0.4.0: a file using Python 3.15's `lazy import` said only "syntax error at line 1", and its importers and
#: callers were gone, counted only as "at least"). The library's own words, never the parser's message; no parentheses,
#: as codegraph_rag puts a why in its own.
_NEWER = f", or syntax newer than Python {sys.version_info.major}.{sys.version_info.minor}"
#: Why a text holding a NUL character is unparsed: CPython 3.14 refuses one anywhere in a source before it reads a
#: line, a syntax error naming none (the read-only audit of 2026-12-23, P2: the why read "syntax error at line None").
_NUL = "not parsed: the text holds a NUL character"
#: A line's end as Python's tokenizer reads it: CRLF, as git checks files out on Windows, a lone CR, or LF.
_LINE_END = re.compile(r"\r\n|\r|\n")
#: The first line Databricks writes in a notebook kept as a `.py` source file, and the line that opens a cell of one
#: kept in Jupytext's or VS Code's percent format: adk-review's `core/text.py` (`DATABRICKS_MARK`, `PERCENT_CELL`),
#: whose notebook rule `_parsed` follows.
NOTEBOOK = "# Databricks notebook source"
_CELL = "# %%"
#: What opens a line IPython runs and Python cannot: a magic, `%pip` or `%run`, and a shell command, `!ls`
#: (adk-review's `IPYTHON_OPENERS`).
_IPYTHON = ("%", "!")
#: How many characters the parses of one notebook may take in all, its first among them: each line set aside parses
#: the whole text again, so a file of thousands of such lines costs the square of its length (1,000 of them in a
#: notebook of 2,000 lines took 1.6 s). About a second of parsing, measured at 7.7 M characters a second on 3.14; past
#: it the notebook is unparsed, with why, where adk-review, which sets no bound, parses it (codegraph 0.5.0).
_ASIDE_CHARS = 8_000_000
_TOO_MANY = "not parsed: a notebook with more lines IPython runs than are set aside"
#: Why a file that parses is listed unparsed all the same: its reading after the parse passed the stack or the memory
#: (`facts_of`), said as the parser's own `RecursionError` is (`_parse`).
_TOO_DEEP = "too deeply nested to read"
#: What a module's text names where it may bind names at its top by no statement read (`FileFacts.dynamic`), beside the
#: builtins its code reads (`uses.WRITING`) and the imports that give `sys.modules` by another name (`_the_modules`,
#: review round 3 of 0.5.7): `sys.modules`, and enum's `global_enum` and
#: `_convert_`, which write a class's members into the module by its name (CPython 3.14: `re`'s flags, `signal`'s,
#: `socket`'s, `ssl`'s and `calendar`'s constants), each a name of its own, never inside a longer one
#: (`_try_to_convert_date`: adk-review's planted changes, amb #1589, an import of a name such a module lacks went
#: unnamed). What stands before a name is looked at once the name is found: a pattern that starts by looking behind
#: tries every character, a tenth of site-packages' build (measured for 0.5.7). A limit, named: a helper elsewhere that
#: writes a module's names by its `__name__` otherwise is not read.
_DYNAMIC = re.compile(r"sys\.modules\b|global_enum\b(?<!\wglobal_enum)|_convert_\b(?<!\w_convert_)")
#: One of `uses.WRITING`, looked for in a text that names the module `builtins`, which may give it in any way:
#: `builtins.exec`, `from builtins import exec as run`, `getattr(builtins, "exec")`, `__builtins__`.
_BUILTINS = re.compile(r"\b(?:builtins|__builtins__)\b")
_WRITING = re.compile(rf"\b(?:{'|'.join(sorted(WRITING))})\b")


@dataclass(frozen=True, slots=True)
class RawImport:
    """An import as the file writes it: `level` leading dots, `module` after them, `name` imported from it (empty for
    `import x`, `*` for a star), the name it binds."""

    line: int
    level: int
    module: str
    name: str
    bound: str
    lazy: bool
    type_checking: bool


@dataclass(frozen=True, slots=True)
class RawBase:
    """A class's base as written, a dotted name, by the class's qualified name. `shadowed` where it names the class's
    own name on a class that defines it again: the earlier class, bound as the base is read and forgotten since."""

    qualname: str
    line: int
    base: str
    shadowed: bool = False


@dataclass(frozen=True, slots=True)
class FileFacts:
    """What one file holds, read alone (`extract`, `facts_of`): public, so a caller that builds several graphs of mostly
    the same files parses each text once (adk-review, a commit's graph and its parent's: amb #1179-#1181, the owner's
    approval of 2026-12-09). Opaque: its fields are the library's own, and change with `VERSION`. A caller hands it
    back to `build` alone (`extracted`), and keys it by the file's path, its text and `VERSION`, never by the text
    alone, as each definition's id holds its path."""

    file: File
    symbols: tuple[Symbol, ...] = ()
    imports: tuple[RawImport, ...] = ()
    bases: tuple[RawBase, ...] = ()
    exports: tuple[str, ...] | None = None
    #: The folders the file adds to `sys.path` itself, built from `__file__` (`syspath`): read only where its text
    #: names `sys.path`, as the extends below are read only where it names `__path__`.
    path_edits: tuple[PathEdit, ...] = ()
    # A package's `__init__.py` that may extend its `__path__`, so other roots' folders of its name are the same
    # package (`pkgutil.extend_path`, `__path__ +=` or `.append`, `pkg_resources.declare_namespace`): any mention of
    # the two names, as one may be written many ways; a mention in a comment costs a rule's answer, never a wrong one
    # (review round 2 of 0.3.2).
    extends_path: bool = False
    #: What each definition's code uses, as written, for `link` to resolve (uses.py).
    uses: tuple[RawUse, ...] = ()
    #: The classes the file declares or makes its definitions' values of, for `link` to read (uses.py's `RawType`).
    types: tuple[RawType, ...] = ()
    #: pytest's fixtures the file may define, the fixtures its functions may request, and the values its classes'
    #: `parametrize` marks give, as written (uses.py): read only where its text names a fixture, defines a `test`
    #: function or names `parametrize`, as a class's mark reaches the classes below it, in any file.
    fixtures: tuple[RawFixture, ...] = ()
    requests: tuple[RawRequest, ...] = ()
    values: tuple[RawValue, ...] = ()
    #: The names a mark of a test, a class or the module (`""`) may pass as values, `UNREAD` where its names are not
    #: read (uses.py's `_marks`): a parameter pytest may fill so is of no class (link's `_Fixtures.unseen`).
    passed: tuple[RawValue, ...] = ()
    #: What each definition's statement says of how it is called, its decorators, a class's fields, for sign.py
    #: (codegraph 0.5.0, item 3): only those that say anything, by qualified name, in the order of `symbols`.
    shapes: tuple[RawShape, ...] = ()
    #: Whether the module may bind names at its top as it runs, by no statement read (its text names one of `_DYNAMIC`),
    #: and the names its top binds only as its code runs (uses.py's walk: a loop's, a `with`'s, a match capture's or a
    #: walrus's target, a function's or a class body's `global`): `link` reads an import of a name such a module may
    #: bind as never `missing` (codegraph 0.5.0, item 11: CPython 3.14 runs `from re import IGNORECASE`, which
    #: `@enum.global_enum` binds, `from mimetypes import types_map`, set by `init()` through `global`, and, review round
    #: 1 of 0.5.0, a loop's `VALUE`). A mention in a comment or a string costs an answer, never makes a wrong one, and
    #: so does a loop's name a `del` takes away after it. An exception's name is none, deleted as its handler ends
    #: (codegraph 0.5.8): only an import that runs inside the handler would find it, a limit.
    dynamic: bool = False
    loose: tuple[str, ...] = ()


def extract(path: str, text: str) -> FileFacts:
    """The facts of the file at `path`: unparsed, with why, where its path is none git lists, it is no Python, or it
    does not parse. Whether it is a test is the caller's rule, which `link` applies. A caller may keep them by the
    path, the text and `VERSION`, and hand them back to `build` (`extracted`)."""
    text = text.removeprefix("\ufeff")  # a byte-order mark, as Windows editors save it: Python's import takes it
    tree, why = _tree(path, text)
    if tree is None:
        return FileFacts(File(path, test=False, parsed=False, why=why))
    return facts_of(path, text, tree)


def symbols_of(path: str, text: str) -> tuple[Symbol, ...] | None:
    """The definitions `extract` gives the file at `path`, read alone: the parse and the walk of its statements, and
    none of its other facts (its uses, its fixtures, its `sys.path` edits); None where `extract` gives it unparsed.
    For a caller that reads no other fact: codegraph_rag's diff reads a file's text as it was for its definitions."""
    text = text.removeprefix("\ufeff")
    tree, _why = _tree(path, text)
    return None if tree is None else tuple(_walked(path, text, tree).symbols.values())


def _tree(path: str, text: str) -> tuple[ast.Module | None, str]:
    """The file's tree, or why there is none: its path is none git lists, it is no Python, or it does not parse."""
    if not listable(path):
        return None, "not a path git lists"
    if not path.endswith(PYTHON):
        return None, "not Python"
    return _parsed(text)


def facts_of(path: str, text: str, tree: ast.Module) -> FileFacts:
    """What `extract` gives for a file it parses, from the tree a caller parsed already: `text` as `extract` reads it,
    a byte-order mark taken off, and `tree` its parse (`ast.parse(text)`; a notebook's with each line IPython runs set
    aside, as `_parsed` gives it and adk-review's own parse does). A caller that reads more of the same tree
    parses each file once: codegraph_rag's words, which, with a walk of statements alone for the docstrings, took 20
    repositories' graphs and words from 18.7-19.5 s of CPU to 11.9-12.7 s (measured for 0.4.0); adk-review's own
    resolver, which parses each file too (amb #1179-#1181). Kept as `extract`'s are, by path, text and `VERSION`.

    A reading that passes the stack or the memory lists the file unparsed, with why in the library's own words, as a
    parse that passes them does (`_parse`), and as `extract` gives it, nothing but why, so a caller keeping the facts
    reads it alike: no input stops the graph. Every walk here is meant to hold no recursion over input; this is the
    net under one that does (the read-only audit of 2026-12-23: a chain of `replace` calls read by recursion raised
    RecursionError out of `extract`, and `build` lost the whole graph)."""
    try:
        return _facts(path, text, tree)
    except RecursionError, MemoryError:
        return FileFacts(File(path, test=False, parsed=False, why=_TOO_DEEP))


def _facts(path: str, text: str, tree: ast.Module) -> FileFacts:
    """`facts_of`'s reading, which may pass the stack or the memory."""
    walker = _walked(path, text, tree)
    main = walker.main or stem_of(path) == "__main__"
    held = (tuple(walker.symbols.values()), tuple(walker.imports), tuple(walker.bases), walker.exports)
    extends = stem_of(path) == "__init__" and ("__path__" in text or "declare_namespace" in text)
    edits = path_edits(path, tree) if "sys.path" in text else ()
    used, typed, loose, writes = walk(tree)
    uses = _by_definitions(used, walker.symbols, unique=True)
    pytest = "fixture" in text or "def test" in text or "parametrize" in text
    dynamic = writes or bool(
        _DYNAMIC.search(text)
        or any(_the_modules(one, text) for one in walker.imports)
        or ("builtins" in text and _BUILTINS.search(text) and _WRITING.search(text))
    )
    fixtures, requests, values, passed = pytest_facts(tree) if pytest else ([], [], [], [])
    return FileFacts(
        File(path, test=False, parsed=True, main=main),
        *held,
        path_edits=edits,
        extends_path=extends,
        uses=uses,
        types=tuple(typed),
        fixtures=tuple(fixtures),
        requests=_by_definitions(requests, walker.symbols),
        values=tuple(dict.fromkeys(values)),
        passed=tuple(dict.fromkeys(passed)),
        shapes=walker.shapes(),
        dynamic=dynamic,
        loose=loose,
    )


def _the_modules(one: RawImport, text: str) -> bool:
    """Whether an import gives `sys.modules` by another name: `from sys import modules`, or `import sys as s` in a text
    that names a `.modules`. Read from the imports, as a pattern over the text missed one written over two lines or
    beside a comment, and took the square of the text (review round 1 of 0.5.10)."""
    if one.module != "sys" or one.level:
        return False
    return one.name == "modules" or (not one.name and one.bound != "sys" and ".modules" in text)


def _walked(path: str, text: str, tree: ast.Module) -> _Walker:
    """The walk of the file's statements: its definitions, imports, bases and `__all__`."""
    walker = _Walker(path, _LINE_END.split(text) if "\r" in text else text.split("\n"))  # str.split: 5x faster
    walker.walk(tree)
    return walker


def _by_definitions[T: (RawUse, RawRequest)](
    made: list[T], symbols: dict[str, Symbol], *, unique: bool = False
) -> tuple[T, ...]:
    """Each use, or fixture request, by a definition the file keeps: what one it does not keep makes, a name an
    augmented assignment alone binds (`X += 1`) or a class defined again in the same list (`_forget`), goes to the
    nearest definition around it that is kept, or the module's own code, so that every user is a definition's id or
    its module's path. Each user's is found once, as one definition makes many uses. Each once: where `made` holds
    each once already (`unique`, the walk's uses), only a user moved may make two alike, so they are made once again
    only then (the efficiency review of 0.5.0: 0.12 s of the standard library's extraction)."""
    kept: dict[str, str] = {}
    found: list[T] = []
    moved = False
    for one in made:
        if one.user not in kept:
            held = one.user
            while held and held not in symbols:
                held = held.rpartition(".")[0]
            kept[one.user] = held
        if kept[one.user] == one.user:
            found.append(one)
        else:
            found.append(replace(one, user=kept[one.user]))
            moved = True
    return tuple(found) if unique and not moved else tuple(dict.fromkeys(found))


def _parsed(text: str) -> tuple[ast.Module | None, str]:
    """The file's tree, or why there is none, in the library's own words: the parser's message may hold a character
    of the file. Every parse of a file's text, codegraph's and codegraph_rag's (its records, words, copies), is this
    one, so they never differ.

    In a notebook (`_notebook`), each line the parser refuses that opens as IPython's, a magic or a shell command,
    is set aside and the text parsed again, one such line at a time, each line keeping its number: adk-review's rule
    (`core/blast.py`'s `parse`, `core/text.py`'s `set_aside`), so the two read a notebook alike (codegraph 0.5.0,
    adk-review's code map, amb #1214/#1215: one `%pip` line left a Databricks notebook unparsed, every definition in it
    lost). A `%` or a `!=` that continues an expression, and a line in a string, parse, so they are never set aside;
    a file that is no notebook, or whose error is Python's own, is unparsed, at the line Python stops, and so is one
    whose lines set aside would cost more parsing than `_ASIDE_CHARS`."""
    tree, why, line = _parse(text)
    if tree is None and line and _notebook(rows := _LINE_END.split(text)):
        spent = len(text)
        while tree is None and 0 < line <= len(rows) and rows[line - 1].lstrip().startswith(_IPYTHON):
            if (spent := spent + len(text)) > _ASIDE_CHARS:
                return None, _TOO_MANY
            _set_aside(rows, line)
            tree, why, line = _parse("\n".join(rows))
    return tree, why


def _parse(text: str) -> tuple[ast.Module | None, str, int]:
    """One parse: the tree, or why there is none and the line the parser stopped at (0 where it names none). The
    parser's warnings are silenced for codegraph's parses alone (`uses.quiet_parse`, a string annotation's too)."""
    try:
        return quiet_parse(text), "", 0
    except SyntaxError as exc:
        return None, _refused(text, exc.lineno), exc.lineno or 0
    except RecursionError, MemoryError:  # checked on 3.14.10: a 200,000-term expression
        return None, "too deeply nested to parse", 0
    except ValueError:
        return None, "not parsed: the parser refused the text", 0


def _refused(text: str, line: int | None) -> str:
    """Why the parser refused `text` as a syntax error, in the library's own words: at its line, where it names one;
    else a NUL character (`_NUL`), which it refuses before reading any line."""
    if line:
        return f"syntax error at line {line}{_NEWER}"
    return _NUL if "\0" in text else f"syntax error{_NEWER}"


def _notebook(rows: list[str]) -> bool:
    """Whether a file of these lines is a notebook IPython runs, kept as Python source, as adk-review's
    `core/text.py` tells one: a Databricks notebook, its first line the mark (a byte-order mark and blanks around it
    aside; Databricks reads it on the first line alone, so a comment above it makes the file a plain module), or one
    with a `# %%` cell, Jupytext's and VS Code's percent format."""
    return rows[0].lstrip("\ufeff").strip() == NOTEBOOK or any(row.startswith(_CELL) for row in rows)


def _set_aside(rows: list[str], number: int) -> None:
    """The IPython line `number` set aside, in place, as adk-review's `core/text.py` `set_aside` sets it aside: at the
    margin a comment, inside a block `pass` at its indentation, so the block still holds a statement; and each line it
    continues onto with a closing backslash blank, so every line keeps its number. What it held is never read: a
    comment and `pass` are no fact."""
    row = rows[number - 1]
    at = len(row) - len(row.lstrip())
    rows[number - 1] = f"{row[:at]}pass" if at else f"#{row[1:]}"
    while row.rstrip().endswith("\\") and number < len(rows):
        row, rows[number] = rows[number], ""
        number += 1


@dataclass
class _Walker:
    path: str
    lines: list[str]
    symbols: dict[str, Symbol] = field(default_factory=dict)  # by qualified name: the first kept, but as `_add` says
    stubs: set[str] = field(default_factory=set)  # the qualified names whose kept definition is an `@overload`
    #: Each attribute a method sets on its object, `(qualname, first, last)`: added after the walk, where no method or
    #: variable of the class holds the name, so an attribute never takes a definition's id.
    attributes: list[tuple[str, int, int]] = field(default_factory=list)
    #: Each statement's list, by identity, and every list each kept name is defined in: a class is defined again
    #: only by one in a list that defines it, never by one in another branch of an `if` or a `try`, which is an
    #: alternative to it, and so over a plain name, `A = None` or `def A`, only in a list that holds it. Every
    #: list, not the first: `if win32: A = 1`, then `A = None` and `class A` in one list, kept A a variable (the
    #: code review of 0.2.11-0.2.12).
    block_of: dict[int, int] = field(default_factory=dict)
    defined_in: dict[str, set[int]] = field(default_factory=dict)
    #: Every qualified name a class statement defined, in any branch: only such a name holds members, bases or
    #: attributes for `_forget` to drop.
    classes: set[str] = field(default_factory=set)
    #: The class statements, by identity, whose name their function declares `global`: none of the graph's (`_class`).
    unnamed: set[int] = field(default_factory=set)
    imports: list[RawImport] = field(default_factory=list)
    bases: list[RawBase] = field(default_factory=list)
    exports: tuple[str, ...] | None = None
    main: bool = False
    #: Each kept definition's shape where it says anything (sign.py), and the qualified names its scope binds again
    #: after the definition kept, or kept under `TYPE_CHECKING`, so that one may not be what runs (`RawShape.again`).
    shaped: dict[str, RawShape] = field(default_factory=dict)
    again: set[str] = field(default_factory=set)

    def walk(self, tree: ast.Module) -> None:
        self._blocks_of(tree)
        stack: list[tuple[ast.stmt, tuple[str, ...] | None, Scope, bool]] = [
            (one, (), "module", False) for one in tree.body
        ]
        stack.reverse()
        while stack:
            node, prefix, scope, typing = stack.pop()
            # `prefix` is None inside a class none of the graph's (`_class`), where nothing is named (`_unnamed`)
            held = self._unnamed(node, typing) if prefix is None else self._visit(node, prefix, scope, typing)
            stack.extend(reversed(held))
        # An attribute set at several places is where the first line sets it. One set over a method or a class of its
        # name comes first in the object's lookup (`self.handler = cb` beside `def handler`), so that definition may
        # not be what runs, as one bound again is (sign.py; review round 1 of 0.5.0, CPython 3.14: the object's own
        # attribute runs).
        for qualname, first, last in sorted(self.attributes, key=lambda one: (one[1], one[0])):
            if qualname not in self.symbols:
                self.symbols[qualname] = Symbol(self.path, qualname, "variable", first, first, last)
            elif self.symbols[qualname].kind != "variable":
                self.again.add(qualname)

    def _visit(self, node: ast.stmt, prefix: tuple[str, ...], scope: Scope, typing: bool) -> list:
        """The statements under `node` still to walk, each with its context, after taking what `node` says."""
        match node:
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                self._function(node, prefix, scope, typing)
                # what the function defines inside is named under it, as CPython names a class made there
                return [(one, (*prefix, node.name, LOCALS), "function", typing) for one in node.body]
            case ast.ClassDef():
                return self._class(node, prefix, typing)
            case ast.Assign() | ast.AnnAssign():
                self._assigned(node, prefix, scope)
                return []
            case ast.TypeAlias():  # `type Vector = list[float]` (PEP 695): a name, as `Vector: TypeAlias = ...` is
                if scope != "function":
                    self._variable(prefix, node.name.id, node)
                return []
            case ast.Import() | ast.ImportFrom():
                self._imported(node, lazy=scope == "function", typing=typing)
                return []
            case ast.If():
                return self._if(node, prefix, scope, typing)
        return [(one, prefix, scope, typing) for one in _blocks(node)]

    def _function(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef, prefix: tuple[str, ...], scope: Scope, typing: bool
    ) -> None:
        """A function or a method of the module's, and the attributes a method sets on its object; one under
        `TYPE_CHECKING` never runs, so is not the one a call runs (sign.py)."""
        if scope != "function":
            named = self._define(node, prefix, "function" if scope == "module" else "method")
            if typing:
                self.again.add(named)
        if scope == "class":
            self.attributes += _set_on(node, prefix)

    def _unnamed(self, node: ast.stmt, typing: bool) -> list:
        """A statement inside a class none of the graph's: nothing it defines is named, and its imports are its
        function's, read as any function's are."""
        if isinstance(node, ast.Import | ast.ImportFrom):
            self._imported(node, lazy=True, typing=typing)
            return []
        if isinstance(node, ast.If):
            return self._if(node, None, "function", typing)
        held = node.body if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) else _blocks(node)
        return [(one, None, "function", typing) for one in held]

    def _class(self, node: ast.ClassDef, prefix: tuple[str, ...], typing: bool) -> list:
        if id(node) in self.unnamed:  # bound at the module's top by its function: none of the graph's (`_unnamed`)
            return [(one, None, "function", typing) for one in node.body]
        named = ".".join((*prefix, node.name))
        # Defined again in the same list, over a class or a plain name: Python binds this class there, and the earlier
        # is none of it (the audit of 0.2.11: enum.py binds `Enum = None` before `class Enum`, which was kept a
        # variable holding the class's members, and 44 standard-library classes named `enum.Enum` an open base).
        # Only a class replaces: a plain name after a class of its own wraps it, `X = total_ordering(X)`, as each
        # of the 4 in the standard library and site-packages does (the review of 0.2.11-0.2.12).
        if again := self.block_of.get(id(node), 0) in self.defined_in.get(named, ()):
            self._forget(named)
        qualname = self._define(node, prefix, "class")
        # never runs, or is not the one code before it runs (sign.py): `x = X()` between a function's two `class X`
        # runs the first's methods (codegraph 0.5.0, diff's misfits: the standard library's test_super)
        if typing or again:
            self.again.add(qualname)
        for base in node.bases:
            written = _base_written(base)
            # The name the class statement binds, its own body's: `class R(R)` defining a nested `R` again reads the
            # earlier `Outer.R`, as a module's does its earlier `R`.
            self.bases.append(RawBase(qualname, base.lineno, written, shadowed=again and written == node.name))
        return [(one, (*prefix, node.name), "class", typing) for one in node.body]

    def _blocks_of(self, tree: ast.Module) -> None:
        """Each statement's list, a module's, a class's, a function's, or a branch's of an `if`, a `try`, a loop, a
        `with` or a `match`, walked with an explicit stack, each with the function whose own statements it holds. In a
        function's lists, outside a class made there, only a class statement is kept: nothing else there defines a name
        the graph holds; and one whose name the function declares `global` is none of the graph's (`unnamed`). Only a
        compound statement's lists are asked for: the standard library's walk took 0.33 s asking every statement for
        them, 0.23-0.24 s so, where reading no function's body took 0.07 s (codegraph 0.5.0, item 5, measured)."""
        stack: list[tuple[list[ast.stmt], ast.FunctionDef | ast.AsyncFunctionDef | None]] = [(tree.body, None)]
        declared: dict[int, frozenset[str]] = {}
        while stack:
            block, function = stack.pop()
            for node in block:
                # each statement's kind asked once, by its type: asked by `isinstance` up to three times, the standard
                # library's walk took 0.28-0.31 s, 0.17-0.19 s so (the efficiency review of 0.5.0)
                kind = type(node)
                if function is None or kind is ast.ClassDef:
                    self.block_of[id(node)] = id(block)
                if kind in _COMPOUND:
                    stack += [(held, function) for held in _branches(node)]
                elif kind not in _DEFINED:
                    continue
                elif isinstance(node, ast.ClassDef):
                    if function is not None:
                        self._made_in(node, function, declared)
                    stack.append((node.body, None))
                elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                    stack.append((node.body, node))

    def _made_in(
        self, node: ast.ClassDef, function: ast.FunctionDef | ast.AsyncFunctionDef, declared: dict[int, frozenset[str]]
    ) -> None:
        """A class a function makes: none of the graph's where its name is one the function declares `global`
        (`unnamed`), the function's names read once (`declared`)."""
        if (held := declared.get(id(function))) is None:
            held = declared[id(function)] = declared_global(function)
        if node.name in held:
            self.unnamed.add(id(node))

    def _forget(self, qualname: str) -> None:
        """A class defined again in the same list of statements, and all it held: its members, its bases and the
        attributes its methods set. Python binds the later class there, so the earlier one's members are none of it
        (adk-review's member cases, amb #764: `class A: def run` then `class A: def go` gave `A.run`, where CPython's A
        has no `run`). One in another branch of an `if` or a `try` is an alternative, and both are kept: the stdlib
        holds 15, a platform's or a version's, and 10 defined again in one list, all in its tests. A plain name no
        class statement defined holds nothing, and goes alone: scanning every symbol for it made 20,000 `A = None`
        each then `class A` take 10.9 s (the review of 0.2.11-0.2.12)."""
        names = [qualname]
        if qualname in self.classes:
            inside = f"{qualname}."
            names = [one for one in self.symbols if one == qualname or one.startswith(inside)]
            self.bases = [one for one in self.bases if one.qualname != qualname and not one.qualname.startswith(inside)]
            self.attributes = [one for one in self.attributes if not one[0].startswith(inside)]
        for name in names:
            del self.symbols[name]
            self.stubs.discard(name)
            self.defined_in.pop(name, None)
            self.shaped.pop(name, None)
            self.again.discard(name)

    def _if(self, node: ast.If, prefix: tuple[str, ...] | None, scope: Scope, typing: bool) -> list:
        if scope == "module" and _is_main(node.test):
            self.main = True
        under = typing or typing_only(node)
        return [(one, prefix, scope, under) for one in node.body] + [
            (one, prefix, scope, typing) for one in node.orelse
        ]

    def _define(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, prefix: tuple, kind: Kind) -> str:
        qualname = ".".join((*prefix, node.name))
        first = min([node.lineno, *(one.lineno for one in node.decorator_list)])
        params = () if isinstance(node, ast.ClassDef) else params_of(node.args)
        symbol = Symbol(self.path, qualname, kind, first, self._head(node), node.end_lineno or node.lineno, params)
        self._add(symbol, node, stub=is_stub(node))
        if self.symbols[qualname] is symbol:  # kept: what it says of how it is called
            if (shape := shape_of(node, qualname)) is not None:
                self.shaped[qualname] = shape
            else:
                self.shaped.pop(qualname, None)
        if kind == "class":
            self.classes.add(qualname)
        return qualname

    def shapes(self) -> tuple[RawShape, ...]:
        """Each kept definition's shape that says anything, `again` where its scope binds its name again, in order."""
        found = []
        for qualname in self.symbols:
            shape = self.shaped.get(qualname)
            if qualname in self.again:
                shape = replace(shape or RawShape(qualname), again=True)
            if shape is not None:
                found.append(shape)
        return tuple(found)

    def _head(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> int:
        """The line the signature ends on, its colon's: the first colon after its last part (an argument, a default,
        the return's annotation, a base), never one in a comment, in a string a part holds, or in a body on the
        colon's own line (the audit of v0.2: `"a:#b"` as a default, and `): return a`, each ended it a line early).
        `ast` gives columns in UTF-8 bytes, so a line is cut as bytes."""
        if isinstance(node, ast.ClassDef):
            parts: list[ast.AST] = [*node.bases, *node.keywords, *node.type_params]
        else:
            parts = [node.args, *node.type_params, *([node.returns] if node.returns else [])]
        line, column = max([(node.lineno, node.col_offset), *(_end(one) for one in parts)])
        body = node.body[0]
        for number in range(line, min(body.lineno, len(self.lines)) + 1):
            held = self.lines[number - 1].encode()
            held = held[column if number == line else 0 : body.col_offset if number == body.lineno else len(held)]
            if b":" in held.split(b"#", 1)[0]:
                return number
        return line

    def _assigned(self, node: ast.Assign | ast.AnnAssign, prefix: tuple[str, ...], scope: Scope) -> None:
        """The names an assignment at a module's or a class's top defines. A bare annotation, `x: int`, is one too, on
        purpose: it is how a dataclass, a NamedTuple, a TypedDict or a pydantic model declares its members, which
        lookup answers, though Python binds no class attribute there (the code review of 0.2.11-0.2.12 asked).
        A method's `self.x: int` is no such declaration, and sets nothing (`_set_by`). A limit: a name a class body
        declares `global` is read as the class's member, though Python binds the module's (review round 3 of 0.5.10;
        measured: one class body of the standard library and site-packages holds a `global`, of `__class__`)."""
        if scope == "function":
            return
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        names = [one.id for target in targets for one in _names(target)]
        if scope == "module" and names == ["__all__"] and (listed := _literal_names(node.value)) is not None:
            self.exports = listed
        for name in names:  # a name, never its value
            self._variable(prefix, name, node)

    def _variable(self, prefix: tuple[str, ...], name: str, node: ast.stmt) -> None:
        last = node.end_lineno or node.lineno
        self._add(Symbol(self.path, ".".join((*prefix, name)), "variable", node.lineno, node.lineno, last), node)

    def _imported(self, node: ast.Import | ast.ImportFrom, *, lazy: bool, typing: bool) -> None:
        """Each name an import binds, at its own line, which may be below the statement's first: a reader is sent to
        the name, never to the bracket above it. uses.py binds the name by the same line (`_Walk._import`,
        `_bound_by`), and `link` finds a function's own import by it."""
        for alias in node.names:
            if isinstance(node, ast.Import):
                held = (0, alias.name, "", alias.asname or alias.name.split(".")[0])
            else:
                held = (node.level, node.module or "", alias.name, alias.asname or alias.name)
            self.imports.append(RawImport(alias.lineno, *held, lazy=lazy, type_checking=typing))

    def _add(self, symbol: Symbol, node: ast.stmt, *, stub: bool = False) -> None:
        """A name defined again, as a property's setter, keeps its first definition; but an `@overload` stub gives way
        to the next definition that is no stub, the one Python runs (the audit of v0.2: the first stub was kept).
        The list it is first defined in is kept beside it, as `_class` asks."""
        name = symbol.qualname
        self.defined_in.setdefault(name, set()).add(self.block_of.get(id(node), 0))
        if name not in self.symbols:
            self.symbols[name] = symbol
            if stub:
                self.stubs.add(name)
        elif name in self.stubs and not stub:
            self.symbols[name] = symbol
            self.stubs.discard(name)
        elif name not in self.stubs:  # bound again after the one kept, which may not be what runs (sign.py)
            self.again.add(name)


#: The statements that hold lists of statements, besides a definition: what `_Walker._blocks_of` reads into.
_COMPOUND = frozenset(
    {ast.If, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith, ast.Try, ast.TryStar, ast.Match}
)
#: The definitions `_Walker._blocks_of` reads into: a function's body, a class's.
_DEFINED = frozenset({ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef})


def _base_written(base: ast.expr) -> str:
    """A base as the graph writes it: its dotted name, past any subscripts (`Base[int][str]`, `Generic[T]`); a call by
    its callee's dotted name and `()` (`namedtuple('P', 'x y')` is `namedtuple()`, `six.with_metaclass(...)`
    `six.with_metaclass()`), never its arguments, as the graph holds no source text; anything else `EXPRESSION`.
    Every base is written, so one the graph cannot name is still a base no class here answers (adk-spec, amb #766:
    `class Point(namedtuple(...))` gave no base, and open_bases said none)."""
    while isinstance(base, ast.Subscript):
        base = base.value
    if dotted := _dotted(base):
        return dotted
    if isinstance(base, ast.Call) and (callee := _dotted(base.func)):
        return f"{callee}()"
    return EXPRESSION


def _set_on(method: ast.FunctionDef | ast.AsyncFunctionDef, prefix: tuple[str, ...]) -> list[tuple[str, int, int]]:
    """Each attribute `method` sets on its object through its first parameter, `self.x = ...` or a class method's
    `cls.x = ...`, an annotated one's with a value, `+=`, a loop's or a `with`'s, unpacked from a tuple or a starred
    name too: never a static method's, nor in a function nested in it, whose `self` may be another's. adk-spec's
    question (amb #740) and Graphify's `_python_self_attr_bindings`: a member a class sets in `__init__` read as
    defined nowhere."""
    me = _receiver(method)
    found: list[tuple[str, int, int]] = []
    stack: list[ast.stmt] = list(method.body) if me else []
    while stack:
        node = stack.pop()
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        targets, last = _set_by(node)
        found += [(".".join((*prefix, name)), node.lineno, last) for name in _attributes(targets, me)]
        stack.extend(_blocks(node))
    return found


def _set_by(node: ast.stmt) -> tuple[list[ast.expr], int]:
    """What a statement sets, and the line its setting ends on: an assignment's targets, `+=` and an annotated one with
    a value among them, to its end; a loop's target or a `with`'s names, to the end of its header's last part, the
    iterable's or the last context manager's, never the block's (the code review of 0.2.5: `for self.i in` and `with
    ... as self.fh` named nothing; adk-review, amb #776: a header over several lines ended at the target's)."""
    match node:
        case ast.Assign():
            return list(node.targets), node.end_lineno or node.lineno
        case ast.AnnAssign(value=None):  # `self.x: int` declares, and sets nothing (the code review of 0.2.10)
            return [], node.lineno
        case ast.AnnAssign() | ast.AugAssign():
            return [node.target], node.end_lineno or node.lineno
        case ast.For() | ast.AsyncFor():
            return [node.target], _end(node.iter)[0]
        case ast.With() | ast.AsyncWith():
            names = [item.optional_vars for item in node.items if item.optional_vars is not None]
            last = node.items[-1]
            return names, _end(last.optional_vars or last.context_expr)[0]
    return [], node.lineno


def _attributes(targets: list[ast.expr], me: str) -> list[str]:
    """The attributes of `me` among `targets`: `self.a, *self.rest = ...` and `(self.p, (self.q, self.r)) = ...` set
    each."""
    return [
        one.attr
        for one in _leaves(targets)
        if isinstance(one, ast.Attribute) and isinstance(one.value, ast.Name) and one.value.id == me
    ]


def _receiver(method: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """The name a method's object goes by, its first parameter; none for a static method or one with no parameter."""
    if any(_dotted(one).rsplit(".", 1)[-1] == "staticmethod" for one in method.decorator_list):
        return ""
    held = [*method.args.posonlyargs, *method.args.args]
    return held[0].arg if held else ""


def _literal_names(node: ast.expr | None) -> tuple[str, ...] | None:
    """A literal `__all__`'s names, a list or tuple of strings; None for any other value, which is not read."""
    if not isinstance(node, ast.List | ast.Tuple):
        return None
    names = tuple(one.value for one in node.elts if isinstance(one, ast.Constant) and isinstance(one.value, str))
    return names if len(names) == len(node.elts) else None


def _end(node: ast.AST) -> tuple[int, int]:
    """Where a part of a signature ends, its line and its column in UTF-8 bytes: `ast.arguments` has no place of its
    own, so its parts are asked."""
    if isinstance(node, ast.arguments):
        held: list[ast.AST | None] = [*node.posonlyargs, *node.args, *node.kwonlyargs, node.vararg, node.kwarg]
        held += [*node.defaults, *node.kw_defaults]
        return max((_end(one) for one in held if one is not None), default=(0, 0))
    return getattr(node, "end_lineno", 0) or 0, getattr(node, "end_col_offset", 0) or 0


def _is_main(test: ast.expr) -> bool:
    """`__name__ == "__main__"`, either way round."""
    if not (isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq)):
        return False
    sides = [test.left, test.comparators[0]]
    names = [one.id for one in sides if isinstance(one, ast.Name)]
    texts = [one.value for one in sides if isinstance(one, ast.Constant)]
    return names == ["__name__"] and texts == ["__main__"]
