"""The documents to check when code changes: each Markdown file's code spans (`` `Order.total` ``, `` `store.py` ``)
and links to Python files (`[text](store.py#L10)`) linked exactly to its repository's definitions and files, as
Graphify links them (`markdown_resolution.py`, and `extractors/markdown.py`'s `_code_span_mention` with its guards),
through codegraph's `Graph.definition`. Pure: the graph and the documents' text in, records out; `discover` reads the
documents, `workspace` caches the records.

A span is kept only where it names exactly one target, never a guess: a name two definitions share, a builtin, a
dotted name whose qualifiers disagree with the definition (`Graph.definition` holds that rule), prose (a span with a
space) and a fenced block's text name nothing. Prose words are guarded, as Graphify guards them: a bare method name
(`total`) names its method only where the section, one holding it, or the page cites its class; a bare one-word
name (`run`) names its definition only where they cite its file or another definition of it; a name with an
underscore or in camelCase is no word of prose. A path is read from the document's folder, then whole, then as the one
file it ends at a folder's edge; a dotted name may be a module's (`pkg.store`). A Markdown link to a Python file names
it as a cited path does, its anchor and query string left out, never an image's or an external URL's: the prototype
read them, strictly from the document's folder, which named none in the three repositories measured; read as a path,
they name 101 more in adk-spec, written from the repository's top in one research note. No other text is read, so a
document's words never reach the search index (tried for 0.4.0: they lost 0.047 of MRR).

Measured by replaying 1,010 commits of three repositories (codegraph, adk-spec, adk-review): of the documents naming
a definition a commit changed, the class holding it, or its file, 0.12 changed in the same commit (0.24 within the
next three), and 0.73 of the documents a commit changed were among them; naming any definition of a changed file, 0.11
and 0.75. By repository, 0.20 and 0.44 in codegraph, 0.24 and 0.85 in adk-review, 0.02 and 0.39 in adk-spec, whose
15.9 documents a commit were mostly archived plans. About 2,800 distinct links, about 100 checked by eye, none wrong."""

from __future__ import annotations

import builtins
import posixpath
import re
from collections import defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from codegraph import Graph
from codegraph.model import Symbol, module_parts

#: The suffixes of a Markdown file, in any case (`docs/Guide.MD`).
MARKDOWN = (".md", ".mdx")
#: A run of backticks: a code span opens at one and closes at the next of as many (CommonMark).
_TICKS = re.compile(r"`+")
#: A line's end, as CommonMark ends one: LF, CRLF, or a lone CR.
_LINE_END = re.compile(r"\r\n|\r|\n")
#: A fence opening or closing a code block, whose text is code, not prose.
_FENCE = re.compile(r"\s*(`{3,}|~{3,})")
#: An ATX heading: its level is all a section needs.
_HEADING = re.compile(r" {0,3}(#{1,6})(?:[ \t]|$)")
#: `path/to/file.py::Name.member`, `::` or `.` between its names, maybe called.
_PATH_NAME = re.compile(r"([A-Za-z0-9_./\-]+\.py)::([A-Za-z_]\w*(?:(?:::|\.)[A-Za-z_]\w*)*)(?:\(\))?")
_PATH = re.compile(r"[A-Za-z0-9_./\-]+\.py")
#: A link's opening bracket, a closing one with its destination (and a title), or a closing one alone: one pass over a
#: line, as a destination here holds no bracket, parenthesis or space.
_LINK = re.compile(r"""\[|\]\(([^()\[\]\s]+)(?:\s+"[^"]*")?\)|\]""")
#: A name, maybe dotted, maybe called.
_NAME = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*(?:\(\))?")
_CAMEL = re.compile(r"[a-z][A-Z]")
_BUILTINS = frozenset(dir(builtins))


@dataclass(frozen=True, slots=True, order=True)
class Citation:
    """A document's first line naming one definition or file of its repository exactly: `target` a definition's id
    (`path::Name`) or a file's path, as the repository's own graph names them. No text of the document."""

    doc: str
    line: int
    target: str


def is_markdown(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in MARKDOWN


def citations(graph: Graph, docs: Mapping[str, str]) -> tuple[Citation, ...]:
    """Each document's links to `graph`'s definitions and files, once per target at its first line, sorted."""
    resolver = _Resolver(graph)
    first: dict[tuple[str, str], int] = {}
    for path, text in docs.items():
        for line, target in resolver.resolve(_parse(path, text)):
            first[(path, target)] = min(first.get((path, target), line), line)
    return tuple(sorted(Citation(doc, line, target) for (doc, target), line in first.items()))


@dataclass(frozen=True, slots=True)
class _Mention:
    section: int
    line: int
    span: str
    kind: str  # "path" (`file.py::Name`), "file" (`file.py`, or a link to it), "name"


@dataclass(slots=True)
class _Doc:
    path: str
    parents: list[int] = field(default_factory=lambda: [-1])  # each section's parent; section 0, the page, none
    mentions: list[_Mention] = field(default_factory=list)

    def chain(self, section: int) -> set[int]:
        """The section, those holding it, and the page."""
        found = {0}
        while section > 0:
            found.add(section)
            section = self.parents[section]
        return found


def _parse(path: str, text: str) -> _Doc:
    """Sections by ATX heading, and each code span or link outside fenced blocks that may name code, by its line."""
    doc = _Doc(path)
    stack = [(0, 0)]  # (level, section)
    fence = ""
    for number, line in enumerate(_LINE_END.split(text), 1):
        if (opened := _FENCE.match(line)) is not None and (not fence or _closes(opened.group(1), fence)):
            fence = "" if fence else opened.group(1)
            continue
        if fence:
            continue
        if (heading := _HEADING.match(line)) is not None:
            level = len(heading.group(1))
            while stack[-1][0] >= level:
                stack.pop()
            doc.parents.append(stack[-1][1])
            stack.append((level, len(doc.parents) - 1))
        # Most lines hold neither: ruview's 11.8 MB of Markdown took 3.2 s before this, 1.3 s after.
        if "`" in line or "](" in line:
            doc.mentions += [_Mention(stack[-1][1], number, span, kind) for span, kind in _typed(line)]
    return doc


def _closes(run: str, fence: str) -> bool:
    return run[0] == fence[0] and len(run) >= len(fence)


def _typed(line: str) -> Iterator[tuple[str, str]]:
    """Each code span of the line that may name code, with its kind, none holding a space, which is prose; then each
    link to a Python file outside them, a cited file too."""
    spans = list(_spans(line)) if "`" in line else []
    for _start, _end, text in spans:
        span = text.strip()
        if not span or " " in span:
            continue
        if _PATH_NAME.fullmatch(span):
            yield span, "path"
        elif _PATH.fullmatch(span):
            yield span, "file"
        elif _NAME.fullmatch(span):
            yield span, "name"
    if "](" in line:
        yield from ((path, "file") for path in _links(_outside(line, spans)))


def _outside(line: str, spans: list[tuple[int, int, str]]) -> str:
    """The line less its code spans, where no link is (the prototype's `SPAN.sub("", line)`)."""
    kept, at = [], 0
    for start, end, _text in spans:
        kept.append(line[at:start])
        at = end
    return "".join([*kept, line[at:]])


def _links(text: str) -> Iterator[str]:
    """Each Markdown link's destination that is a Python file, its anchor and query string left out (`x.py#L10`, as
    GitHub links a line): never an image's, nor an external URL's. Each bracket is met once: the prototype's pattern
    scanned to the line's end from each `[`, 2.8 s for a line of 80,000, growing with the square of the line."""
    opened = -1  # where the link's text opens: the first `[` since the last `]`
    for match in _LINK.finditer(text):
        if match.group(0) == "[":
            opened = match.start() if opened < 0 else opened
            continue
        destination = match.group(1) or ""
        path = destination.partition("#")[0].partition("?")[0]
        image = opened > 0 and text[opened - 1] == "!"
        if opened >= 0 and not image and path.endswith(".py") and "://" not in destination:
            yield path
        opened = -1


def _spans(line: str) -> Iterator[tuple[int, int, str]]:
    """A line's code spans, each where it starts and ends and its text, as CommonMark reads them: a run of backticks
    opens one, and the next run of as many closes it; a run no later one matches is text. Each run is met once: the
    prototype's pattern, with a backreference, took 4 s for a line of 420 KB, its time growing faster than the line."""
    runs = [(one.start(), one.end()) for one in _TICKS.finditer(line)]
    following: list[int] = [0] * len(runs)  # the next run of as many backticks, 0 where none
    latest: dict[int, int] = {}
    for index in range(len(runs) - 1, -1, -1):
        size = runs[index][1] - runs[index][0]
        following[index] = latest.get(size, 0)
        latest[size] = index
    index = 0
    while index < len(runs):
        if not (close := following[index]):
            index += 1
            continue
        yield runs[index][0], runs[close][1], line[runs[index][1] : runs[close][0]]
        index = close + 1


class _Resolver:
    """Exact links: a span names the one definition or file of the graph it can, or nothing."""

    def __init__(self, graph: Graph) -> None:
        self.graph = graph
        self.symbols = {one.id: one for one in graph.symbols}
        self.files = frozenset(one.path for one in graph.files if one.path.endswith(".py"))
        self.by_name: dict[str, list[str]] = defaultdict(list)  # each file by its name, for a path's end
        self.by_module: dict[str, list[str]] = defaultdict(list)  # each file by its dotted names of two parts or more
        for path in sorted(self.files):
            self.by_name[posixpath.basename(path)].append(path)
            parts = module_parts(path)
            for start in range(len(parts) - 1):
                self.by_module[".".join(parts[start:])].append(path)

    def resolve(self, doc: _Doc) -> Iterator[tuple[int, str]]:
        """Each mention's line and its one target: explicit evidence first (a path, a dot, `()`), classes and names
        that are no word of prose (an underscore, camelCase); then a bare method only where the section's chain cites
        its class, and a bare one-word name only where it cites its file or another definition of that file."""
        cited: dict[int, set[str]] = defaultdict(set)  # section: its targets
        held: list[tuple[_Mention, Symbol]] = []
        for mention in doc.mentions:
            found = self.candidates(mention, doc.path)
            if len(found) != 1:
                continue
            target = found[0]
            symbol = self.symbols.get(target)
            if symbol is None or not _prose(mention, symbol):
                cited[mention.section].add(target)
                yield mention.line, target
            else:
                held.append((mention, symbol))
        for mention, symbol in held:
            near = {one for section in doc.chain(mention.section) for one in cited.get(section, ())}
            if self._vouched(symbol, near):
                yield mention.line, symbol.id

    def _vouched(self, symbol: Symbol, near: set[str]) -> bool:
        """Whether the targets cited near a prose-like mention make it the definition's: its class, for a method or
        a class's attribute; else its file, or another definition of that file."""
        if "." in symbol.qualname:
            return f"{symbol.path}::{symbol.qualname.rpartition('.')[0]}" in near
        return any(self._file(one) == symbol.path for one in near)

    def _file(self, target: str) -> str:
        held = self.symbols.get(target)
        return held.path if held is not None else target

    def candidates(self, mention: _Mention, doc: str) -> list[str]:
        """Every target the span may name: files' paths and definitions' ids."""
        if mention.kind == "file":
            return self.file(mention.span, doc)
        if mention.kind == "path":
            cited, _, names = mention.span.removesuffix("()").partition("::")
            files = self.file(cited, doc)
            if len(files) != 1:
                return files
            target = f"{files[0]}::{names.replace('::', '.')}"
            return [target] if target in self.symbols else []
        name = mention.span.removesuffix("()")
        if "." not in name and name in _BUILTINS:
            return []
        found = {one.id for one in self.graph.definition(name)}
        if "." in name:
            found.update(self.by_module.get(name, ()))
        return sorted(found)

    def file(self, cited: str, doc: str) -> list[str]:
        """Graphify's `_match_cited_file`: relative to the document's folder; one written `./` or `../` that alone;
        else the path whole; else every file it ends, at a folder's edge."""
        relative = posixpath.normpath(posixpath.join(posixpath.dirname(doc), cited))
        if relative in self.files:
            return [relative]
        if cited.startswith(("./", "../")):
            return []
        if cited in self.files:
            return [cited]
        return [one for one in self.by_name.get(posixpath.basename(cited), ()) if one.endswith(f"/{cited}")]


def _prose(mention: _Mention, symbol: Symbol) -> bool:
    """Whether a span naming a definition may be a word of prose: a bare name, uncalled, of a method or a class's
    attribute, or of one word that is neither a class nor written with an underscore or in camelCase."""
    name = mention.span
    if mention.kind != "name" or "." in name or name.endswith("()") or symbol.kind == "class":
        return False
    return "." in symbol.qualname or not ("_" in name or _CAMEL.search(name))
