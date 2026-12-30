# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

@AGENTS.md

## What this is

`codegraph` is a library (no CLI) that builds a deterministic graph of a Python repository from the files' text, using
only the standard library's `ast`. Two tools sit on top of it: **adk-spec** (reads the files git lists in a working
tree) and **adk-review** (reads git objects at a commit, and parses on several threads). The README's examples are the
public API; adk-spec also imports `extract.PYTHON`, `model.stem_of`, `model.LOCALS`, `config.NAMES`, `store` and
`codegraph_rag.repository`'s search and `codegraph_rag.search.question` directly (`adk_spec/workspace/`), and adk-review
`config.NAMES`, `VERSION` and `looks_like_test`. README's "The API adk-review and adk-spec rely on" writes down each
name the two read, with its shape (codegraph 0.5.0, adk-review's code map, amb #1214/#1215; the graph's own records and
lookups added on 2026-12-17, from both tools' code), and marks those offered that neither reads (`impact`, `code_lines`,
`callees`, `protocol_callers`, `tests_for`, `off_path`, `Delta.ambiguous`: adk-review's answer of 2026-12-23, amb
#1533): a change of any other is told to both on the messageboard before it lands, and
each release is an annotated tag `vX.Y.Z` on `main` from 0.4.1 on.

`codegraph_rag` (`src/codegraph_rag`, in the same distribution) answers questions about several repositories at once,
from codegraph's graphs: who depends on a repository and at which pin; what a change reaches, in its repository and in
every one that depends on it, and whether now or only on the next pin bump, by file and, given changed definitions, by
definition, with, apart, the tests and the documents that name the changed code and the files its history says usually
change with it, the change given by its files or read from git's diff (`impact_of_diff`, each changed line of code
mapped to the innermost definition holding it); what the next bump of a consumer's git pin breaks in its code, by
codegraph's `diff` (`bump`); how one file reaches another; every connection of a file, a definition,
a folder or a repository, typed and both ways, its calls and uses among them (`connections`, whose list of groups is
where more kinds slot in); who calls a definition, directly or on through its callers (`callers`), and what it calls,
directly or on down (`callees`); where the code a question names is, as snippets to hand a model, each with the tests
that reach its file; and which code is copied or alike, as leads with scores. It has a Python API,
`python -m codegraph_rag`, and an MCP server, the optional extra `codegraph-ast[mcp]` (the owner's choices of
2026-12-08), each command also a console script, `codegraph-rag` and `codegraph-mcp`; and, for a tool that builds
one repository's graph itself, the same search with no workspace and no git, each file's record as JSON and back
(`codegraph_rag.repository`, adk-spec's ask, amb #1316). codegraph never imports it.

## Commands

Python 3.14 only (`>=3.14,<3.15`), managed with uv (≥0.12; CI pins 0.13.12).

```bash
uv sync --locked --all-extras                          # dev deps and the MCP extra, exactly as locked
uv run pytest -q                                       # whole suite
uv run pytest -q tests/test_imports.py::test_name      # one test
uv run pytest -q tests/test_golden.py -k "relative"    # golden cases by name
```

The CI gate runs on Windows, Ubuntu and macOS. Run all of it on `develop` before it merges into `main`:

```bash
uv run ruff check . && uv run ruff format --check . \
  && uv run pyrefly check && uv run pyrefly check --python-platform windows \
  && uv run pytest -q
```

- pytest runs with `filterwarnings = ["error"]`: any warning fails the suite.
- pyrefly skips `tests/`, and runs a second time against the Windows target.
- ruff: line length 120, McCabe complexity ≤ 10. Split a function rather than raise the limit.
- `[tool.uv] exclude-newer = "P10D"`: uv takes no release younger than ten days. Keep it when bumping dev deps.
  Dependabot's `default-days` and the `--exclude-newer` of README's install commands name the same wait: move them
  together.
- `--all-extras` installs `mcp`, which the type check of `codegraph_rag/mcp_server.py` needs, and `tests/rag/test_mcp.py`
  to run (pyrefly skips `tests/`; without the extra the test file is skipped).

## Architecture

`build()` (build.py) is a two-stage pipeline over the files sorted by path:

1. **`extract(path, text)`** in extract.py: one file alone → `FileFacts` (symbols, an attribute a method sets on its
   object among them, and a class made inside a function with its members, each named as CPython's `__qualname__`
   names it, `outer.<locals>.Cls`, `Cls.m.<locals>.Inner` (codegraph 0.5.0, item 5; the id agreed with adk-review in
   amb #1219; a function inside a function, a function's own variable, and a class whose name its function declares
   `global`, which CPython names `C`, none),
   imports as written, each at its imported name's own line, the key a function's own import is found by in link.py
   (codegraph 0.5.6: the statement's first line gave adk-review two findings for one break, amb #1585), bases as
   written, a literal `__all__`, the folders its `sys.path` edits add where
   built from `__file__`, syspath.py, the names each definition's code uses, with where Python's scopes bind them, the
   classes it declares or makes its definitions' values of, and the pytest fixtures it defines and requests, uses.py).
   It depends on nothing but the path and text, so a caller may cache it by path, text and `VERSION`, never by text
   alone: each definition's id holds its path. It does **not** decide whether a file is a test; that is kept out of the
   facts on purpose. `facts_of(path, text, tree)` is its every step after the parse, for a caller that parsed the file
   already (codegraph_rag, which reads its words from the same tree), and `build(..., extracted={path: facts})` takes
   facts a caller kept as they are: a new fact goes in `facts_of`, so both get it. `facts_of` and `FileFacts` are public
   (`codegraph.__all__`, for adk-review's graphs of a commit and its parent, amb #1179-#1181): a `FileFacts` is opaque,
   handed back to `build` alone. `extract` stays in its module: exported, the function would hide `codegraph.extract`,
   which codegraph_rag's records hash. Every parse of a file's text, codegraph's and codegraph_rag's (records, words,
   copies, `symbols_of`), is `extract._parsed`: in a notebook kept as Python source (its first line `# Databricks
   notebook source`, or a `# %%` cell, as adk-review's `core/text.py` tells one), each line the parser refuses that
   opens with `%` or `!` (`%pip`, `%run`, `!ls`) is set aside and the text parsed again, a comment at the margin, `pass`
   in a block, every line keeping its number, adk-review's `core/blast.py` rule exactly (codegraph 0.5.0, adk-review's
   code map, amb #1214/#1215: one `%pip` line lost a notebook's every definition); a `%` or `!=` that continues an
   expression, and a line in a string, parse and stay; past `_ASIDE_CHARS` of parsing (about a second) the notebook is
   unparsed, where adk-review sets no bound. Limits, named: IPython's assignment from a magic or a shell (`files = !ls`)
   and a `%%` cell magic's body are refused lines that open otherwise, so such a notebook stays unparsed, as in
   adk-review.
2. **`link(facts, commit, tests, roots)`** in link.py: joins the files. It applies the caller's `tests` rule, resolves
   each import to a file (and the packages on the way, to a module outside too where its leading parts are packages
   here) and, through re-exports (up to `PASSED_ON` modules), to a definition, resolves class bases, and derives
   `Covers` (a test reaches a file by importing it, or by its name: `test_x.py` for `x.py`). `roots` are what `build`'s
   `config` (configuration files' text by path) and `installed` (folders on every file's path) declare, read by
   config.py: pytest's `pythonpath` and a packaged project's install roots (a `setup.py` in a package's folder that
   calls no `setup` an import binds to setuptools' or distutils' is a module of it, no project's, review round 1 of
   0.4.1), a uv workspace's members and root each taking every installed member's (`_workspaces`: a member packaged, or
   required by a workspace project, which uv then builds though it declares no build system; amb #1190). Then `_Uses`
   resolves each use through the same machinery (`_bindings`, `_follow`, packages, submodules) and `Graph.lookup` for a
   member. A class made inside a function reads its bases there: its `Inherit` is what the base's use reaches
   (`_Uses.inherit`, a pass on the module's classes' bases before the rest), the function's own import, a class it made
   before, a name of the module once the module has run, by the bindings that reach the class statement, never the
   module's reading at the statement's line (CPython 3.14: test_importlib's `class DummySourceLoader(SourceLoader)`
   after a function's own import, where the module defines a `SourceLoader` of its own).

model.py holds the result: frozen, sorted dataclasses inside `Graph`, whose lookups build their indexes once, lazily,
with `cached_property`. A `Use` is a name a definition's code uses (a call, a read, a base, a decorator, an annotation,
a module a string imports), by `path` and `user` (the definition's qualified name, empty for the module's own code,
`user_id` its path; a class made in a function is its code's user, its name a local of the function, read there by the
bindings that reach the load, and nothing outside reaches it by name), with what it reaches as an import's `status`
gives it: `symbol` (the deepest definition reached) or
`target` (a file), `candidates` where ambiguous, `on` on a call reaching a definition (what its last name was looked
up on, `class` or `object`, empty where nothing says; diff reads a method's binding by it, amb #1271), `dispatch` where
an override may run instead (`overrides`); an override
in a test file (the caller's `tests` rule) only where a way leads its object to the use (`model._Ways`,
`Graph._may_run`: one file reaches both the use's file and the override's, by imports, a string's import and fixture
requests; either side reaching an unparsed file or an unresolved fixture request keeps it), so a contract test's
`repo.add()` runs no other test file's `FakeRepo.add` (codegraph 0.5.0, adk-review's code map, amb #1214/#1215: its one
wrong caller of 40 sampled; on the standard library 68,382 of 88,794 such dispatches go, 2,635 of library code's 2,640
stay, a test's subclass its base's code runs). A call or a decorator whose name goes on past the definition it reaches
(`f.cache_clear()`, `self.writer.run()`, `@app.get("/")`) is two records: a `read` of that definition, and the call as
written, `unresolved`, or `external` past a class with a base outside (`link._Uses._stop`); never a call of the
definition (an outside report on 0.4.1). A patch's target is a `read` of what it names, by the name as written:
`mock.patch("a.b.c")`'s and `mocker.patch("a.b.c")`'s string, `monkeypatch.setattr("a.b.c", v)`'s and
`monkeypatch.delattr("a.b.c")`'s, read as `mock.patch` reads it (its longest module an absolute import from the file,
then names and members), and the member `patch.object(x, "m")`, `monkeypatch.setattr(x, "m", v)` and
`monkeypatch.delattr(x, "m")` name, read as any member is; only where `unittest.mock` or the `mock` package binds the
callee by every import of it, or pytest passes its own `monkeypatch` or pytest-mock's `mocker` (`link._Uses._patches`);
a target a module binds no way, or a class here does not define, kept, `unresolved`, as patching it raises
AttributeError and a comparison of two graphs looks for it (adk-review, amb #1180, #1187; the owner's approval of
2026-12-09), but no use where the patch says `create=True` or `raising=False` (any value but the default's literal) and
only its last part is missing, as it then runs (`link._Uses._let_be`, review round 1 of 0.4.1); by the same rule a name
`hasattr(x, "m")` asks for, or `getattr(x, "m", default)` reads, is no use where its module or its object's class lacks
it (codegraph 0.5.6, amb #1583, #1585: `diff` named `if hasattr(lib, "old")` broken once `old` was gone), nor one the
module may bind only as its code runs, a limit, as a patch is none of a name a statement there binds so, a loop's or a
`global`'s (`FileFacts.loose`, review round 3 of 0.5.7; one `globals()` binds in place of a definition removed is read
as broken, a limit); a call of what a `getattr` given a default gives, `getattr(x, "m",
default)()`, is the call `x.m()`, a lead, and broken in `diff` once `m` is gone, a limit (measured on 2026-12-25: one
such call in eleven code bases; review rounds 1 and 2 of 0.5.6). A `with`'s item is two calls the code does not write,
`__enter__` with no arguments and `__exit__` with three, or an `async with`'s `__aenter__` and `__aexit__`, by the item
as written, at its line, `on` its object (`uses._Walk._managed`, `RawUse.implied`, `_Uses._implied`; codegraph 0.5.6,
adk-review's yes on the shape, amb #1583, #1585): only where a class here is known to be the item's (`_Uses._lacking`:
one that lacks the method keeps the call, unresolved), none outside the repository, and none where nothing says what the
item is, a limit (review rounds 1 and 2 of 0.5.6: kept unresolved, each was a lead to every `__exit__` near it, and a
class made a function `contextlib.contextmanager` decorates left each `with` over it broken; codegraph 0.5.7: nor a
module's name of no value read, whose call reached the module's file as `local`), and a class itself managed, `super()`
or a module runs none (CPython 3.14: TypeError). A limit, named: no other special method Python runs by itself is read,
an operator's, a loop's, a builtin's or a call of an object (measured on 2026-12-25 against the calls that ran in five
projects' tests: 0 to 2 more calls a home repository), and codegraph_rag's `callers`, `impact` and `connections` say so
of one asked about (`calls.unwritten`). A `fixture` use is a
pytest fixture a test or a fixture requests (a parameter, a `usefixtures` mark, or `request.getfixturevalue` of a
literal name where pytest passes its own `request`, bound nowhere else in its code: uses.py's `_fixture_values`, amb
#1247), resolved as pytest 9.2 does, each rule checked with its `--fixtures-per-test` (link.py's `_Fixtures`, from
uses.py's `pytest_facts`); an autouse fixture is one use by each test
module's own code in its scope, or by a test class, standing for every test in it. `callers`, `callees`, `overrides` and
`used_by` answer the owner's questions: who calls this, what does it call, what is it connected to, what does a change
affect, `used_by` with `tests` walking through a conftest.py fixture to the tests that request it; `uses_of` gives the
records `used_by` reads, each saying how. `possible_callers` (adk-review, amb #1180) gives, apart, the calls resolved
nowhere whose written name ends in the definition's (`_written_as`, the class's for its `__init__`), in the files that
reach its file by imports or hold a caller (`_near`): leads, never in `callers`, `used_by` or `uses_of`; codegraph_rag
reads the same rule (`_written_as`, `_called_name`) and keeps its own scope across repositories. `off_path` (adk-review,
amb #1237 item 8, #1247) gives, apart too, each import `external` that a parsed `.py` file here would answer were its
folder on the path (`OffPath`: `<folder>/a/b.py` or `<folder>/a/b/__init__.py` for `a.b`, one lookup in `_answering`,
each file's module tails, none CPython passes over at its folder: `_answers_from`), its status kept, never one through a
package here or of a standard library name: a lead, never stored. A `read` of a method marked `property` or
`cached_property` runs its getter, so it is among `callers` and the reader's `callees`, and a call in the walk
(`_run_kind`: `ref_of` and codegraph_rag), the record still a `read` (a read through the class itself, which runs none,
and a setter's write, named limits; part B2, amb #1247). `protocol_callers` gives, apart, the calls reaching a
`typing.Protocol`'s method where the asked method's class defines, by `lookup`, every member the protocol declares
(`_protocols`, typing's own names out): leads, never callers. words.py splits identifiers on case and underscores
for `Graph.matching`, which reads a definition's module by its last part, a package's `__init__.py` and `__main__.py`
by the package's name (`model._named_parts`, codegraph_rag's search too: adk-spec's finding on 0.5.2, amb #1370).
store.py keeps a graph at `<root>/.codegraph/graph.json`, where both tools look (`save`, `load`,
`path_of`, each taking the folder as a string or any path-like; agreed with adk-review, amb #721-#725): a folder that
ignores itself, written whole or not at all, never through a link, read only from a regular file, up to a cap and only
as this version wrote it, every failure a `StoreError` (a NUL in the folder's path among them), its text held once in
memory as it is written, the closing LF written apart from the bytes, never added to them (the read-only audit of
2026-12-23; review round 1 of 0.5.5: added to the bytes, it copied them).

sign.py says how a definition is called (codegraph 0.5.0, SCHEMA 4, item 3, amb #1247/#1249/#1251/#1252; the owner's
approvals of 2026-12-15): `Symbol.params` (as Python writes them, names only, `/` and a bare `*` kept), `signed`
(whether a call is checked against them) and `marks` (`model.MARKS`). extract keeps what each definition's statement
says in `FileFacts.shapes` (`RawShape`: its decorators, a class's keywords, `model_config` and annotated fields, a
function's `wraps`, `again` where its scope binds its name again or it stands under `TYPE_CHECKING`), with no source
text: a literal is one of a few words or `?`. link's `Signs` reads each name by its file's own bindings once every use
is resolved: a decorator's and a base's by where the walk of uses found it bound (builtins where bound nowhere, else
the module's imports of a module outside; a name an import of a file here binds is none of the library's, so the
standard library's own graph marks no `dataclass`), a class's made `__init__` over its method order (`_Fixtures._mro`).
Signed: no decorator, or only `staticmethod`, `classmethod`, `abc.abstractmethod`, `typing.override`,
`functools.cache`/`lru_cache`, or a decorator here whose wrapper is `@functools.wraps(f)` passing `*args, **kwargs` on
whole; a dataclass by `dataclasses.dataclass` (base dataclasses' fields first, `ClassVar` out, a base's field
redeclared a `ClassVar` out of it and each class below, `InitVar` in, `KW_ONLY`,
`kw_only`, `init=False` taking a base's made `__init__`); a `typing.NamedTuple`; a pydantic model (keyword-only,
`**data` unless `extra="forbid"` as a literal, `X | None` with no default read as defaulted). Unsigned, as not read:
`overload` and any other decorator; a definition, or one holding it, bound again or under `TYPE_CHECKING`; a method
with a mangled `__x` parameter, or of a class whose metaclass is other than `abc.ABCMeta` (its own, a base here's, an
enum base); a class whose `__init__` or `__new__` is defined here (a dataclass's own, or a `__new__` up its order: a
plain base's `__init__` is no matter, CPython 3.14); a base outside but `typing.Generic`, `abc.ABC` and the makers', on
the class or, for a dataclass, any class up its method order, `typing.Protocol` there too (review round 2 of 0.5.0:
a plain class here over a dataclass outside passes its fields on);
a field under a statement, an annotation or keyword not read, a call default that may make a `Field` (any but
`dataclasses.field`, a class here, a builtin's or the standard library's); pydantic's alias, before or wrap validator,
`class Config`, configuration not read as a literal, pydantic 1; attrs, a named limit. Checked against CPython 3.14's
`inspect.signature` over site-packages: of 10,139 signed definitions 4 differ, 3 `inspect`'s own reading of a default
`Parameter.empty` as none, 1 sse_starlette replacing uvicorn's `Server.handle_exit` from outside (a limit). A call's
`Use.arguments` (`""` positional, a keyword's name, `*`, `**`, in written order) and each use's `last` (a call's to its
end) come from uses.py (`_arguments`, `_Shape`, kept by place in the walk's loads), so two calls of one name on one
line are two records. The status `missing`: `from m import name` where m is a file here that binds the name no way by
diff's own rule (`Graph._binds_not`, delta's too) and nothing else may bind it (`link._may_bind`: its `__getattr__`,
`FileFacts.dynamic`, code that reads the builtin `globals`, `vars()`, `locals` or `exec`, called or kept under another
name, by Python's scopes (`uses._Walk._writes`, never a parameter or another object's method of the name: two reviews in
a row found a way to them that a pattern over the text lacked, codegraph 0.5.7), a text naming one of the four beside
`builtins`, or `sys.modules`, by another name of either too, enum's `global_enum` or `_convert_`, none inside a longer
name (amb #1589),
`FileFacts.loose`, the names its top binds only as its code runs, a loop's, a `with`'s, a match capture's or a walrus's
target and a function's or a class body's `global`, never an exception's name, which Python deletes as its handler ends,
nor one a `del` alone names (`uses._Walk.lasting`, codegraph 0.5.8, adk-review's planted changes, amb #1672: it hid each
import behind a fallback on such a module; limits: a loop's name a later `del` takes away, an import that runs inside
the handler, and a read of the name past the handler in its own module, still read as the exception's), an imported
`__getattr__`, or a dunder); never where m is a package's `__init__.py`, whose submodule a file not listed may be, or a
stub, `.pyi`; never under
`TYPE_CHECKING`; `target` m's file and no `symbol`, counted by `importers` (`Import.local`), a use through it `missing`
too, a base through it unresolved. Measured against CPython 3.14: by `_binds_not` alone about 30 of the standard
library's 35 ran; review round 1 of 0.5.0 found four more shapes that run (a compiled submodule, a stub's compiled
module, a loop's target, an imported `__getattr__`), and none of the standard library, site-packages, adk-spec or
adk-review is `missing` now. A quoted `"None"` is None in `Optional[...]` and `Union[...]`, never beside a bar
(`uses.is_none`, one rule for a declared type and a pydantic field: `typing.get_type_hints` reads `Union[X, "None"]` as
`X | None`, and `X | "None"` raises TypeError). delta reads it as
reaching nothing in place of what was lost; codegraph_rag as reaching its file, its import edge saying so in words.

delta.py compares two graphs of one repository, before and after a change (`diff(base, head) -> Delta`, adk-review's
review of a change, amb #1179-#1181): pure, no text or I/O; `Delta` is no part of a stored graph, so `SCHEMA` holds.
`removed` and `added` by id; a use matched by path, user, name and kind, an import by path, module, name and bound,
lines ignored, pairing in line order (`_paired`), a base path read at its head path where the caller's `moved` (git's
rename detection) says the file moved (amb #1182), and a base `read` whose key the head lacks paired with the head's
call written the same (`_reads_called`: a call past a definition is a read and a call, and where the definition is gone
the call stays alone); broken where the base reached `lost`, gone at the head, and the head reaches nothing in its
place, `unresolved`, `external` for an import alone (a use outside is bound by an import of a module outside, which
raises where it lacks the name, or is a member a base outside may define; amb #1204; an import outside is none where its
module is the standard library's, `import json` with a local json.py deleted, `delta._standard`, review round 3 of
0.4.1, a named limit: an install of the same name may answer another, which diff does not read), or, for a use, only the
module `lost` was looked up in, which binds its name no way (`_After._binds_not`: read, no definition, import or star of
it that runs at its top, none under `TYPE_CHECKING` nor a function's, review round 3 of 0.4.1, no folder of the name),
`models.py` and `models/__init__.py` one module (`_After._forms`, adk-review, amb #1625); an import of a name is asked
of the module it names, whatever module `lost` stood in (`delta._unbound`, one rule since review round 1 of 0.5.7;
codegraph 0.5.7, adk-review's planted changes, amb #1589: jinja2's `from .runtime import concat`, `runtime.py` removed,
its `lost` the module, `_After.lost`): broken where that module may bind the name no way as it runs (`_Names`: no
definition, no submodule or folder of a package's, no import that reaches anything, each import and star that would bind
it broken or asking its own module in turn, once a name, so a chain of modules costs its length), so a name removed with
the `__init__.py`'s import that passed it on breaks each importer behind it, through stars too, and `from . import sub`
breaks with `sub.py`; never where a fallback or another import binds it there, nor a name only a broken star may have
brought that the base did not find (a loop's, `__name__`), nor the submodule itself (`from pkg import mod` asks `mod.py`
for nothing; `from x import x` reaching `x/x.py` may be either by its path, the module `x` in a folder `x` or the
submodule `x.x`, so it asks that module only where the base found the name there, `_asks`, review round 2 of 0.5.7); one
a module's `__getattr__` on the way may answer in `ambiguous`, though that module's own import of it breaks, as a `try:`
may catch that; none behind a module that may bind the name only as its code runs, as the status of the head's import of
it says, `local` where a name bound no way is `missing`, and the base found no other binding of it there
(`_Names._left_open`, review round 3 of 0.5.7: read without the base, a module that only names `sys.modules` hid each
import of what it lost, 18 of the breaks planted in nine packages, measured); measured on 7,274 made-up
projects, one change each, every import run alone under CPython 3.14: 2,437
named broken raise, 20 run, each of a folder of a package whose `__init__.py` alone went; limits, named: an import of
another name of a module that fails, fails with it, as the module's own import says it; and `import pkg`, `from pkg
import *` and `from pkg import folder`, `pkg/__init__.py` alone removed, are listed though CPython runs them, `pkg` a
namespace package then (amb #1618: no such import in 54 repositories' histories, measured); a name a module only passed
on and binds no more, its definition standing, is asked of that module by an import and a use alike (codegraph 0.5.10,
the owner's approval of 2026-12-30): `from mid import old`, a package's `__init__.py` or not, each import behind it,
`mid.old()` and a patch of `"mid.old"` are broken, `lost` `mid.py::old`, the name as mid.py's own, an id no definition
has (`_After.stopped`, `_After.dropped`), the definition's where that went too; a use an import of the name binds, a
bare `old()` or `json.loads()` of `from mid import json`, asks mid.py for nothing (`_After.given`); measured on the
histories of 27 repositories: three commits, seven uses, six of them a test's patch, one mended after months, each
raising; the module is asked for the part after those that name it, by the import that binds the first
(`_After._at`, `_naming`: `app.util.retry.time` asks for `time`, `link.link` for `link`, `app.app` after `from app
import app` for `app`, aiohttp's patch of `aiohttp.client_reqrep.http` for nothing; a call that reaches nothing only by
that import, as a parameter may be named as a module is; review round 1 of 0.5.10), never for a submodule no file listed
is, `from . import _core` (`_After.gave`), nor for a name an import that failed before the change was to bind, nor one
Python gives every module, `__doc__` (`model._every_module`, asked by `Graph._binds_not`; review round 2 of 0.5.10); an
import of a name the module may bind as its code runs since, a function's `global`, is in `ambiguous` (`_Names.maybe`),
a use of it broken all the same, a limit, as is an import where the module is a package's `__init__.py`, which the graph
gives as `local` whatever it binds (review round 3 of 0.5.10); limits, named: a name the module still imports under
`TYPE_CHECKING` (`_After.typed`: celery gives its own lazily), a name asked of a module an object holds that the head
resolves nowhere, a patch of one that is itself a module mid.py took through a second (`from api import tools`), a
patch of `"mid.old"` once mid.py itself is gone, a name a dropped star import from outside brought, a use through a
module whose own import of the name stands and breaks (`mid.old()`, `old` gone from utils.py: that import is the break,
each import behind it listed; one a `try:` catches leaves the use to raise AttributeError, CPython 3.14), and a bare
`old()` whose own file dropped its import, or took it through a star of a module that dropped it (NameError), are in no
list, nor (review round 2 of 0.5.10) are a name taken through a star import of the module that dropped it (`from app
import old`, `app.old()`), one dropped by a module that holds any star import too, one a dropped star import brought
that is a module or a name outside (review round 3), `pkg.old()` with `old` removed from a module the package takes by a
star, `pkg.sub.old()` once the package imports `sub` no more, a call of a function that shares its submodule's name once
the package passes on the module alone, a name a class body's import seems to bind at the module's top, and a fixture a
conftest.py imports no more, nor is a `with` over an object whose class lost `__enter__` or `__exit__` and defines
`__getattr__`, though Python asks the class alone (TypeError; ten classes lost one there, none of them with a
`__getattr__`); `ambiguous` apart, a candidate or the reach gone; `possibly_broken` the head's
`possible_callers` of each removed definition, and each use `unresolved` in a file where a star import that runs may
bind any name (`delta._open`: one from outside, from a file not read, or through a module such a star binds names in;
review round 1 of 0.4.1), its written name starting with the module's top name it lost (a star binds no attribute:
`self.go()` stays broken, `_After.starred`, review round 2 of 0.4.1; nor a function's local: a class a function made is
lost by its name there only once the head's function binds it no more, `_After._at_top`, codegraph 0.5.0); where the
module `lost` was looked up in holds its own `__getattr__` (PEP 562), a name read from outside it, `from m import old`
or `m.old()`, may be answered: such an import goes in `ambiguous` and such a use in
`possibly_broken`, a bare `old()` inside the module, which never asks it, still broken (`_After.asked`, review round 3
of 0.4.1). Where the class that lost a member defines a `__getattr__` or `__getattribute__` here, its own or a base's
(`Graph._late`, link's rule too), a use of the member on an object goes in `possibly_broken` too, and one through the
class, `super()` or a bare name in the class's body stays broken (`_After.answered`, codegraph 0.5.9, adk-review, amb
#1703; measured on the histories of 27 repositories: two commits, one of them werkzeug's, 27 uses named broken that ran;
a call by its `on`, a read by what the file binds the name before the member's to, `_After._a_class`, never by how it
is spelled, amb #1721 and review round 1 of 0.5.10; limits: a read through a variable that holds the class, a class
method's `cls` or a parameter declared `type[Client]` is a lead, as is one a `__getattr__` under `TYPE_CHECKING` alone
seems to answer, and a `__getattr__` a subclass alone or a metaclass defines is not weighed, amb #1710; one through a
parameter or a local named as a class of its own file is read as the class's; so is a use of a member every object has,
`super().__init__()`, a lead once a class still there drops its own, on the class and by `super()` too, as `object`
answers it, `model._EVERY_OBJECT`, review round 2 of 0.5.10, or `type`, on the class alone, `Kind.mro()`, `_EVERY_TYPE`,
round 3). A head record
reaching a definition still there is never broken, nor a use of a member of a class the change removes (gone at its head
path too) where a class at the head defines a member of that name or the removed class had a
base outside, as the object may be the class renamed: its own name, where read, is the break (amb #1204: a class renamed
alone listed each member read on a parameter of it), and the use left out is a lead where `possible_callers` holds it;
where no class may hold the member it stays broken (review round 3 of 0.4.1: renamed and the member removed at once), as
does one written through that name (`Workspace.make()`, `delta._on_object`, review round 2 of 0.4.1), nor a function's
annotation, in its body, as CPython never evaluates a local variable's, or in its signature, a parameter's or a
return's, which 3.14 defers (`_After.unevaluated`, review round 3 of 0.4.1; a named limit: `functools.singledispatch`'s
`register` and a framework that reads a signature evaluate it), nor a module's own variable's (`x: T = 1`), which raises
only where the module's `__annotations__` are read, a class body's still broken (review round 2 of 0.4.1); an import a
`try:` around it catches (`except ImportError:`) is listed as any other, though Python runs the fallback (a limit,
named: adk-review sets it aside by its own reading, and needs the record where it is, amb #1585), and so is one under
`if TYPE_CHECKING:`, which Python never runs and a type checker fails on (a limit, named: its `type_checking` says so),
asked of its module's imports under `TYPE_CHECKING` too, as a type checker reads them (`_Names.typed`, review round 3 of
0.5.7); a `read` of a builtin's name
that its module defines no more, `lib.open`, is a lead, never broken, as `mock.patch`
creates such a name on a module (`_After.made`, review round 2 of 0.5.7; a plain read and `monkeypatch`'s patch, which
raise, are such leads too, a limit), its call still broken; and a file
the head lists unparsed removes nothing, nor one the base lists so adds any, at its head path where git moved it (review
round 2 of 0.4.1).

Since codegraph 0.5.0 (amb #1247, #1249, #1251, #1252, #1248), `Delta.misfits` and `missing_imports`, each what the base
did not hold so. A misfit (`Misfit(use, symbol, why, name)`, `delta._Fits`) is a head call whose `arguments` no signed
definition it may run takes (`Symbol.params`), named in CPython 3.14's order (`initialize_locals`: keywords as written,
then too many, then the first required one missing): `too many`, `missing`, `unknown keyword`, `twice`,
`positional-only`, or `abstract`, a class created by itself whose bases are all here but `abc.ABC`, or whose statement
reads `abc.ABCMeta` (`metaclass=ABCMeta`), each by its file's own bindings (`_Fits._origin`, as sign.py's `origin`: no
definition of the name, no star, imports outside alone; review round 1 of 0.5.0), left abstract as `ABCMeta` reads it
(a plain mixin's abstract method is never enforced); paired as uses are and by arguments (`_call_pair_key`: an
inserted call never takes an unchanged one's base, review round 1 of 0.5.0), one to one (`_paired`'s `again` False: one
past the base's count is no pair, review round 3 of 0.5.0), one the base held a misfit is not the change's. Never a
call passing `*` or `**`; a call site's records are one call (`_call_key`: a diamond's or `super()`'s several
definitions), and with each override a dispatching call may run (a way leading to a test file's, `_may_run`) it is a
misfit only where it fits none, each
signed, named by the first by id; a `typing.Protocol`'s member dispatched is none. Bound: a function, a static method
and `__new__` never, a class method, `__init_subclass__` and `__class_getitem__` always, another method on an object and
never through its class, as the call's `Use.on` says (`object`, `class`; a bare name, a class body's own function, as
defined), and where `on` is empty both ways, a misfit only where neither fits (a limit: one positional argument too
many is missed there). `on` (amb #1271) is link's: `_Uses.on`, set where the call's last name is looked up, `_members`
on a class (`C.m`, an alias, `obj.Inner.m`), `_on` on a value, an object unless uses.py marks it the class itself
(`CLASS_OF`, from `_declared` crossing `type[...]`; a class method's `cls`, `__new__`'s, `__init_subclass__`'s and
`__class_getitem__`'s, `_Scope.receives`) or either (`EITHER_OF`, bindings that disagree), carried through `RawType`'s
chain, `_Typed`'s class (`_ITSELF`, `_EITHER`) and `RawUse.on`; empty on a receiver under a decorator `_RECEIVING` does
not name (by its name as written, a pytest mark kept), and on any record but a call reaching a definition (`from_json`
refuses one). Every other field reads as before: `type[C]` reaches `C.m` with dispatch, as it did. A class defined
again in one list is not settled for sign.py (extract's `again`): code before the second runs the first's methods;
nor is a method or a class an attribute its class sets on its object of the same name stands in front of (`self.handler
= cb`, review round 1 of 0.5.0; its callers stay, "at least"). A
class's creation drops its `__init__`'s or `__new__`'s first parameter, a `signed` class's made one taken as it is, a
plain subclass of one running its base's. Each only where the definition is what
runs: no base outside, maker or decorated class on another way up the bases (`_alone`: `Inherit` keeps no order of the
bases on one line), no metaclass read in a class statement (`_plain_headers`) nor on a metaclass's own receiver
(`_on_metaclass`), and for `super()` no class below the definition's off the user's class's way (`_super_runs`, C3).
Missing imports: each head import of status `missing` the base did not hold so, paired by path, module, name and bound
one to one;
one the change breaks by removing the name stays `broken_imports`', with its `lost`. Measured: no misfit in adk-spec,
adk-review, codegraph or site-packages; 66 in the standard library, 65 raising (its tests of TypeError), one a test's
`run.print_exception = fake` (a named limit: a definition replaced from outside its module is read as defined).

reach.py's `impact(base, head, changed, *, depth, budget, moved, tests, kinds) -> Impact` says what a change reaches,
from the same two graphs and the lines the change changes on each side (`Changed(base, head)`, `(first, last)` pairs by
the file's head path): adk-review's code map (codegraph 0.5.0, item 2, amb #1214/#1215), pure, outside the stored graph.
`changed`, each line's innermost definition on its own side (`innermost`), a line outside every definition its file's
module code (a variable bound again, in an `if` and its `else` or a loop, is one definition whose lines are its
first binding's, so a change to a later binding reads as the module's code: a limit, named, adk-review's question of
2026-12-23, amb #1554); the core holds no text, so a comment or a blank line reads as code, never less: a caller with
the text gives the lines of code alone (`code_lines`; every line where the text does not tokenize, one no UTF-8 holds
among them). `users`, breadth first from each changed definition and each inside one
(`within`: a class's methods, an attribute a changed method sets) through `uses_of`, past the first step only through
uses of `kinds` where given (the first through every kind: a changed constant's readers, amb #1234), to `depth`, a
head-side definition's read on the head and a base-side one's on the base, one both find listed once, the head's, a
changed one never, source before tests (tests only with `tests`), nearest first, the first `budget`; `tests`, those that
hold a changed definition, hold a user the walk through the tests finds, or reach a changed file (`tests_for`), by head
path; and what it is at least of: `unresolved` per step (the `possible_callers` of what the step before reached, but in
code listed already), `cut` per depth, `unparsed`; and apart, `overrides` (`Override(side, changed, override)`), each
override of a method a changed line is in, as `Graph.overrides` gives it, never of what `within` adds (a class's
decorator changed lists none), a changed one never, tests only with `tests` and where a dispatching call may run one
(`dispatched`, codegraph_rag's too), one both sides find the head's:
adk-review's ask (amb #1247, #1249). And `creators` (each a `User` at one step): for each changed field of a signed
dataclass, NamedTuple or pydantic model, each definition holding a call creating the class or a subclass that takes the
field (`_maker_of`, `_taking`), its `via` that call, where the change reaches its made `__init__` (the variable a
parameter, or the parameters changed: review round 2 of 0.5.0), the class not made changed (amb #1234 rank 4, #1247). A
file's importers run its module code and are no users (`Graph.importers`). codegraph_rag's `impact_of_diff` reads its
mapping and walk from here (`code_lines`, `innermost`, `within`, `ref_of`, `walk`, and the records `Ref` and `UseStep`):
one rule, never a copy.

### Import resolution

The rules are in link.py's module docstring, ported from adk-review's `core/blast.py`. Since 0.4.0 an absolute import
resolves only from the folders a run of its file puts on its path: its own folder and those above it, the roots its
configuration declares or an environment installs, the folders its own `sys.path` edits before it add, for a test,
pytest's `pythonpath` and each conftest.py's folder and edits above it, and for each file a test session imports,
pytest's `pythonpath` beside its other runs (`_Index.settle`: the files the tests reach by imports, read again with it
until none is added; adk-review's measurement, amb #1190, 64 imports of adk); a copy elsewhere in the tree is no answer
(50 wrong answers of arjancodes-examples and ruview, against CPython), unless a copy of a package on the way may extend
its `__path__` or was not read. A caller that passes no `config` gets no install root: a `src` layout's tests read their
package as outside. **`tests/golden/resolution.json` is a contract shared with adk-review**: both tools run it, and a
difference is a finding for both. When what an import, a call or a fixture request resolves to changes, add or adjust a
golden case, not only a unit test. Each case has `files` (path → text), `importers` (each file's direct importers, tests
included), `symbols` (per file, the definition ids its imports reach, in order) and `members` (per class id, each
member's definitions as `lookup` gives them, checked against CPython; adk-review's single pick in a diamond is a known
difference, amb #764), and may give `config` (configuration files' text by path, passed as `build`'s `config`). A case
may also give `callers` and `callees` (per definition id, the callers' ids as `callers(id, tests=True)` reads them, and
the ids its calls reach directly, as `callees` gives them): adk-review's ask, kept in this one file; each such case's
`from` names a real call. A fixture's request is a call: its `callers` are the tests and fixtures requesting it, each
case checked with pytest's `--fixtures-per-test`. A case may also give `head` (the files after a change, null for one
deleted), `moved` (base path to head path, as git's rename detection gives it) and `broken` (the lists `diff(base,
head)` gives, only those it checks: `uses`, `imports`, `ambiguous`, `possibly`, and since 0.5.0 `misfits` and
`missing_imports`), each checked against CPython 3.14 or
pytest: the base runs, the head raises, or runs where nothing breaks. A case may give `reads` too (per user id, per name
as written, each `[status, reached]` of its uses of that name, `reached` the definition's id, else the file, else
empty): a patch's target, checked by patching it under CPython.

## Invariants

- **No network or runtime dependency** (`dependencies = []`), **and no I/O but `store`'s.** `build` reads no file;
  callers pass text, the configuration's too (`config`). `store` imports `tempfile` inside its writer, so a caller
  that never saves does not pay for it. Paths are as git lists them (relative, `/`-separated); any other path is
  listed unparsed, never read, and never an import's or a test's target (link indexes listable paths alone). A file
  the caller withholds, `build(..., unread={path: why})`, is listed unparsed with the caller's words and never read,
  so an import of it still resolves to it.
- **No source text in the graph** beyond identifiers, paths and 1-based line numbers. That includes `File.why`: it
  is in the library's own words, because the parser's message can quote a character of the file, or, for a file the
  caller withholds, the caller's words, never the file's text; a syntax error's says its line and that the syntax may
  be newer than the running Python's (`extract._NEWER`: Python 3.15's `lazy import` read as a bare syntax error), with
  no parentheses, as codegraph_rag puts a why in its own, and a text holding a NUL character, which CPython refuses
  naming no line, says so (`extract._NUL`, the read-only audit of 2026-12-23: "line None"). A base that is no name is
  written by its callee, `namedtuple()`, or as `<expression>` (`extract.EXPRESSION`), never with its arguments, and is
  never resolved. A use's name is its dotted name, and a callee that is none is written so too, `make().run`,
  `job.items[].run`; a string is read (`import_module("a.b")`, `getattr(x, "m")`, a patch's target:
  `mock.patch("a.b.c")`, `monkeypatch.setattr("a.b.c", v)`, `patch.object(x, "m")`) only where it is a dotted name.
- **Deterministic**: the same code gives byte-identical `to_json()`, whatever order the files came in and whatever
  the process's hash seed (test_invariants.py builds the same trees under several seeds). Keep every record tuple
  sorted.
- **Never guess**: an import that two files answer is `ambiguous`, each in `candidates` (`importers` and `tests_for`
  count them only with `candidates=True`, a "may" answer; a regular package or a module on every run's path before
  another root's namespace portion, as CPython takes it in any order, so a file only the portion holds past it is no
  answer; two regular ones still ambiguous, and two folders above the file each a run's start); a name bound two ways
  (two imports, or a definition and an import that runs, as a `try:`/`except ImportError:` fallback binds it, or a star
  run after the definition that may pass it on), or passed on differently by two imports (two star imports, or an import
  and a star), binds nothing, as which runs last is not followed; an unparsed or withheld file stops re-export
  following, and a star from it, or from outside the repository, makes unknown any name it may pass on
  (`link._UNKNOWN`), so `from pkg import mod` reads no submodule where such a package may bind `mod` itself. Files that
  could not be read go in `unparsed()` with why, so every answer means "at least", never "none". Whether a name is bound
  two ways is asked of the imports that run alone (`_runs`); where it leads is followed through all. A limit, named: a
  name bound only under `TYPE_CHECKING` (an import, or a class defined there) is read as bound by the uses' walk, a
  call, a member read, a constructed object and a function's returned class alike, though CPython raises NameError (the
  patch and fixture rules, `_Uses._patcher` and `_Fixtures._bound`, read such an import as not run) (review round 3 of
  0.5.3: round 2's guard for a returned class alone read a star import, or a function's `global` import, that binds the
  name at runtime as none; measured: a returned one in none of the five corpora, where round 2's guard changed no
  record). A use is never resolved by a name matched across files: what Python's scopes, the imports and `lookup` do not
  reach stays `unresolved` (a call of it kept, by its name as written, and a read of a member the object's class here
  lacks, no base outside: review round 2 of 0.4.1), and a member of an object only where the object's class is one the
  code declares or makes, read from the bindings that may reach the use, each giving the same class (`uses._Flow`,
  codegraph 0.5.0, item 1, amb #1214/#1215/#1223-#1226: a parameter bound again by a loop types no use the loop's
  binding reaches; a declaration with no value binds nothing; a `nonlocal` name no binding types): a parameter's or a
  variable's annotation (`Optional` and `X | None` among them; None is no class, as a call on it raises; `Annotated[T,
  ...]` read as `T` wherever a declared type is, PEP 593, `uses._annotated`, the owner's approval of 2026-12-17), the
  class's constructor (one whose `__new__` is defined here may give a subclass's object), `self`/`cls`, `super()`; an
  attribute every declaration and `self.x =` of the class, the classes above it and, where a subclass's object may be
  it, those below agree on (`uses.RawType`, `link._Uses._attribute`); a function's declared return, and a method's
  called on `self`, `cls` or its class by name (`-> T`, `-> Self`, or the type variable of its `self` or `cls`, `def
  m(self: T) -> T`, `uses._Walk._own_type`, codegraph 0.5.6, one imported not read, nor a plain function's in a class
  body, `def field(v: T) -> T`), never a generator's or a coroutine's call
  (a limit:
  a method's called on any other object, `b.step().go()` on `b: B`, is not read, 0-2 calls a repository, measured); a
  function at the module's top with no return annotation, the one class every `return` gives by these rules (a
  constructor's object, a local's, a module's singleton, another function's return, `import_module` of a literal's
  module, `link._MODULE`, or the class itself where it returns a class here or a type alias of one, `return Repo`,
  `return Alias`, so `kind().create()` is `Repo.create`, `on` `class`: `link._Uses._named_value`, codegraph 0.5.3; a
  name outside the repository not read, as it may be a function, nor a variable whose value is one itself, `L = loads;
  return L`, a limit), a `return` of None or a bare one none, as `Optional` is read (`uses._Walk._undeclared`, the
  owner's approval of 2026-12-17: 118 calls of adk-spec and 311 of adk-review resolved, built with their configuration),
  never where a decorator but `staticmethod`, `classmethod`, `functools.cache` or `lru_cache` (by its name as written)
  may change it, the module binds the name again, or its call gives a generator or a coroutine; a function or a method
  defined several times, only where each definition gives the class (`uses._Walk._every_return`, codegraph 0.5.6: one
  whose return is not read is `unknown`, never silent, as click's `convert_type` read its first overload's class where
  the last definition returned another, found by comparing the graph with the calls that ran in its tests; a definition
  after its `@overload` stubs, or the one that runs beside one an `if TYPE_CHECKING:` holds, is declared by them, and
  one that gives only None is no evidence, `_gives_none`), and none where something but a definition binds the name too,
  a module's, a fixture's or, bound again in its class body, a method's (`make = other`; so is `make = cache(make)`, a
  limit; a `del`, codegraph 0.5.7, or an exception's name, 0.5.8, binds it to nothing else); a method's undeclared
  return is not read (a limit: an override may return another, `return self` among them); a value's class read through
  another's, as deep as the code goes, with an explicit stack (`link._Uses._settle`: the prototype's recursion raised
  RecursionError at 500 helpers), a reading that waits on a value not read yet keeping nothing (`_once`); a builtin
  container's subscript (`d: dict[str, int]`) is the builtin, as `d: dict` is (`uses._as_builtin`); a fixture's declared
  return or yield, or with no annotation, at the module's top, what it returns or each statement `yield` gives (`x =
  yield y` and `yield from` not read), for the test or fixture requesting it (pytest's own fixture's object is outside;
  none where pytest may pass a value not read, `link._Fixtures.unseen`: a `pytest_generate_tests` hook in the file or a
  conftest.py above, a `parametrize` mark whose names are no literal or a decorator of a test that may be a mark stored
  elsewhere, uses.py's `UNREAD`, and for a fixture's parameter any of these or a `parametrize` of its name in a file it
  serves (`_served`: each reaching its file by imports, a module imported by name or by a star among them, review round
  2 of 0.5.0, and each below a conftest.py among them); review round 1 of 0.5.0; a fixture a stored `fixture(...)` call
  marks is one, `uses._fixture_call`); a module's object one bare constructor makes once at its top, bound once, by a
  bare name (a tuple's or a list's part is its own element's, never the whole value's: review round 1 of 0.5.2, `(x,) =
  [Repo()]` read `x` as the list), under no condition, with no `global` or star import that may bind it again
  (Graphify's guards); a loop's element of a declared container (`list[T]`, `dict[K, V]`'s
  keys, values, items) and a `with`'s target by its context manager's declared `__enter__`. A tuple or list target
  given a tuple or list display of as many parts, no star on either side, binds each part as an assignment of its own
  would (`a, b = A(), B()` as `a = A()` and `b = B()`, CPython 3.14; `uses._paired`, nested ones alike, the walk and
  `_Flow` reading the same bindings; the owner's approval of 2026-12-17): a function's names and attributes, a class
  body's and a module's names; any other unpacking binds its names otherwise, a star's among them (a limit). A type
  alias bound once at a module's top, under no condition, with no star import or `global` that may bind it again, to
  one class's dotted name past `Annotated` or a union `_union` reads (`Alias = Repo`, `Dep = Annotated[Service,
  Depends(get)]`, `Alias: TypeAlias = Repo`, `type Dep = Service`, `Uni = A | B`), is read as its class where it
  annotates, here or through an import (uses.py's `ALIASED`, `link._Uses._aliased`; the owner's approval of
  2026-12-17), a union's as the union declared in its place; an alias of an alias (`B = Alias`, `C = B`) as the alias
  it names, as deep as the chain goes, read with an explicit stack (`_aliased`, codegraph 0.5.3), each step an alias
  so bound, a union's or `Annotated`'s part too, a class a declared type's alone where any step was, a chain that comes
  back to itself none; where the alias is the class itself, a dotted name past `Annotated`, its call makes the class's
  object and `Alias.m` is the class's member, `on` `class` (CPython 3.14: typing's alias passes both on), and the call
  itself is two records, as `Alias.m()` is: a `read` of the alias's variable, the definition passed, and the call
  reaching the class exactly as `Repo()`'s does, so `callers(Repo)`, its `__init__`, `impact` and `diff`'s misfits read
  it (`_Uses._made`, codegraph 0.5.3, the shape put to adk-review), and so is a call of any variable whose value is
  one class itself, not dispatching (`K = kind()`, `kind` returning `Repo`: review round 1 of 0.5.3); a read of a member
  every class holds (`__name__`, `__mro__`: `model._EVERY_TYPE`) on a value that is the class itself is no use, as one
  every object holds is (review round 1 of 0.5.3; a limit, named, for objects and classes alike: a class all of whose
  classes up its method order but `object` declare `__slots__` naming neither gives objects with no `__dict__` or
  `__weakref__` and is itself without `__weakref__` (CPython 3.14: AttributeError), and their reads are no use all the
  same (review round 3 of 0.5.3, measured: round 2's change touched no record of the corpora)); a `type` statement, a
  union and `Optional` are none Python calls (TypeError), so their calls read no class, one call reaching the variable.
  An alias of a subscripted generic, `type[...]`, a builtin's or a string is none. Named limits: an alias of an alias's
  or of a variable's value's member is not read (`link._Uses.naming`, so that no alias is read by recursion); a member
  the class lacks, read directly (`Repo.missing`), is one `read` of `Repo`, the member dropped, where read through an
  alias or a returned class (`Alias.missing`, `kind().missing`) it is `unresolved`, though CPython raises AttributeError
  for both (review round 3 of 0.5.3, `Alias.missing` older than 0.5.3, `kind().missing` new in it, as 0.5.2 gave it no
  record); an alias of a name outside reads as the name does, a call through it as the direct call
  (`loads = json.loads`, then `loads(t)` as `json.loads(t)`, `external`, beside the read of `loads`, and
  `loads(t).get()` as `json.loads(t).get()`, review round 2 of 0.5.2); a class whose base is an alias of a class here
  (`class Sub(Alias)`) has its `Inherit` reach the alias's variable, which `open_bases` reads as a base outside, so
  `Sub().save()` is `external` where CPython runs `Repo.save` (review round 1 of 0.5.3, kept as it is: `Inherit` is a
  stored record every lookup, override and diff reads; measured for 0.5.3: 19 classes in the standard library, none in
  site-packages, adk-spec, adk-review or codegraph). Where each binding gives a declared class but not one (`n =
  Email()` on one branch, `n = Sms()` on the other), the member is each class's as `lookup` gives it
  (`uses._Walk._classes`, `link._Uses._among`, `link._between`; adk-review's ask, amb #1234, its yes on the shape in
  #1240): `ambiguous` between two definitions or more, their ids its `candidates` (an ambiguous import's are files:
  `from_json` reads a candidate the graph lists as a file as one, else as a definition's id), dispatching to each
  candidate's overrides where a subclass's object may be one's, and each a call's `callers` list it; `local` where they
  are one definition; a class whose object lacks the member adds none, as it raises there; where none here holds it,
  outside where a class is, else unresolved; `diff` lists a candidate gone in `ambiguous`, never broken. A declared
  union of classes, a parameter's or a function's annotated variable's (`bill: Billing | Card`, `Optional[Union[A,
  B]]`, quoted), is read as its classes bound on branches apart are (`uses._union`, `_spread`; codegraph 0.5.1,
  adk-review's ask, amb #1294): `A | A` is `A`, a union of Python's own types is Python's own, and a parameter's union
  in which `uses` settles no class (`Config | dict`) is read as an undeclared parameter, by a fixture's value too; a
  union naming typing's `Self` or `Any`, `Optional` of two, or a quoted None beside a bar is of no class (review round
  1 of 0.5.1); a declared return's, an attribute's, a module variable's or a container element's union (a union
  alias's in a return or an attribute too; one a container's element names is read) and `type[A] | type[B]` are of no
  class, named limits, as is a test's parameter whose union names
  something here that is no class (a `TypeVar`, a variable), which `link` finds of no class after `uses` read it, so
  its fixture's value is not read (review round 2 of 0.5.1). A patch of a member none of an object's classes defines
  is kept, `unresolved`, as on one class's object, and is no use where told to let it be (`link._Uses._among`, review
  rounds 1 and 2 of 0.5.1); so is one on a fixture's value (`_requested`), and one of a name that the module a
  fixture's or a function's object is lacks (`_on`, review round 1 of 0.5.7). A class that lacks the member but defines
  `__getattr__` or `__getattribute__` here, its own or a base's, may answer it as the code runs, never where the value
  is the class itself: an object of several classes is then of no class known, for a call and a patch alike, two
  branches too, and a patch of it on one class's object runs, no use (`_late`, review rounds 3 to 5 of 0.5.1). Named
  limits: a class's `__getattribute__` is read as answering only what the class lacks; and a subclass here that
  defines a member its declared class lacks is not weighed, as a test file's way (`_Ways`), a constructor's exactness
  and `__new__`'s dispatch would each need reading. `x: A | B = A()` holds an `A`, read as `x: A = A()` is, narrowed
  as a type checker narrows on assignment (`uses._narrowed`). A member of
  an object of a type of Python's own is no use, never `external` (codegraph 0.5.0, the owner's approval of 2026-12-15,
  adk-review's yes on the shape in amb #1258): where every binding that may reach it gives a literal, a display or a
  comprehension (exact whatever the module binds `list` to), a builtin type declared or made (`uses._python`, `_OWN`:
  never `object`, `type` or `super`), a builtin function's documented own result (`_OWN_RESULTS`: `open`, `sorted`,
  `vars`, ...), the standard library's `re.compile`/`match`/`search`/`fullmatch` result (`link._FINAL`, final types), a
  function's declared builtin return, an attribute every assignment of which is one, or a module's name bound once at
  its top so (`_singleton`'s guards); the root `python` (a local's), or the class marker `link._PYTHON_CLASS` (a
  value's), read by `link._Uses._python`. Where the object may be a subclass's (declared, or `uses._LOOSE`: `str(x)` and
  its kin give what the value's own method returns) and a class here below the type, by its bases on up (`_below`),
  defines the member, a call stays unresolved and a read is no use (`_GUARDED`, adk-review's rule); a test file's such
  class only where a way leads its object to the call (`link._settled`, by `model._Ways` once the uses are made, as
  `Graph._may_run` weighs a test's override). What a member of such an object returns is of no class known
  (`_OWN_REACH`), and a definition an object's class chain passes through is read where the object is made, never at its
  uses (`_object`). Never a logger, a `Mapping`, an `Iterable` or a `Sequence`. Any other builtin function's result
  (`next`, `getattr`, `max`, `type(o)`) is of no class known, its member's call kept unresolved (0.4.1 dropped it). No
  field of its own. Limits, named: a candidate set holds this project's classes alone (a member a class outside may hold
  beside one here is none of them); a member past an attribute of each class, or a stop with parts left
  (`n.billing.charge()`, `n.cache.clear()`), is not joined part by part, the use untyped (none in the corpus of 0.5.0).
  A value of no class read here gives none; an assignment from outside the class or the module (`cart.billing = ...`, a
  test's patch) is not read, a limit; never through a call or a type that goes past a class (`Model.model_validate()`'s
  result, `x: Model.Missing`), which is of no class here. A name bound once, by assignment, to `import_module` of a
  literal, a function's local or at the module's top, is the module the string names, read on as an import's binding
  (amb #1176), and so is a call of such a call's result (`import_module("a.b").f()`, `uses._Walk._made`) where an
  import binds the callee, the module's or the function's own, and the file's imports make it `importlib.import_module`
  (`link._Uses._member`), and a module function's `return` of it where the module's top binds the callee
  (`uses._Walk._imported`, `_Uses._passing`); a method or a function here of the name is no importlib's, its result read
  as any call's (review round 1 of 0.5.2: `loader.import_module("m").run()` ran `m.run`). Limits, named: a name bound
  to it reads the callee by its last name alone, and a `return` of it under a function's own import is not read; any
  other
  result of `importlib.import_module` (a name bound twice or beside a star, a name that is no literal, a relative one,
  an attribute's) is of no class known, never an object of a class outside, as the module may be a file here
  (`link._UNTYPED`, the owner's approval of 2026-12-17: 29 of adk-review's calls read `external`); `__import__`, the top
  package, as before. So is a value declared the standard library's `types.ModuleType`, by its dotted name as the file
  imports it, no file here answering it (`link._DECLARED_UNTYPED`, from `uses.MODULE_TYPE`, asked by `_Uses._called`
  for a use and a declared return alike; the read-only audit of 2026-12-23, P2: a parameter, a variable, an attribute,
  `cast(ModuleType, x)`, a declared return), a member's call unresolved and a read no use, never `external`; a
  constructor's object, `ModuleType("m")`, a module of no file, outside as before, and a class here named `ModuleType`
  that class. A function or a fixture at the module's top declared `-> ModuleType` is read as an undeclared one is,
  where every return names one module (`uses.MODULE_RETURN`, `_Uses._module_returned`), and a test's or a fixture's
  own parameter declared so takes the requested fixture's value as an undeclared one does (`_Uses._requested`:
  adk-review declares each request of its module fixtures `azure: ModuleType`). A type alias of it (`Mod =
  ModuleType`, `TA: TypeAlias = ModuleType`, `type TS = ModuleType`, an alias of one, one imported) declares the same
  (`link._module_type`, `_Uses._declares_module`; review round 1 of 0.5.5: each read the class outside, `external`),
  and `Mod("m")` makes a module of no file, outside: uses.py knows no alias, so it keeps what each function at the
  module's top declared by a name returns, and each request declared by a name its declaration in `RawUse.classes`
  (`uses._Walk._declared_request`), which link reads as a declared local's where it is no `ModuleType`. What
  `typing.cast(T, x)`, `copy.copy(x)`, `copy.deepcopy(x)` and `dataclasses.replace(x, ...)` return is of the argument's
  class (`cast`'s declared `T`, a declaration), and `with contextlib.closing(x) as y` binds `x` (`closing(x)` itself is
  a `closing` object), as does `with y as z` over a name bound once to `closing(x)` (`uses._Walk._element`, review round
  1 of 0.5.2: read as the `closing` object's, outside), each by CPython 3.14: read by the callee's last name as written,
  bound at the module's top (`uses._Walk._passed`, `RawType.via`, the root `passed`), and by its dotted name as the
  file imports it, no file here answering it (`uses.PASSING`, `_Uses._passing`), else as the callee's call's result;
  where a class here on the object's way, or below it where a subclass's object may be it, defines `__copy__`
  (`__deepcopy__`), `__reduce_ex__` or `__reduce__`, or the argument is not read (an alias of the function, a
  function's own import of it, `deepcopy`'s `memo`, a name bound to two such calls, one inside another), the result is
  of no class known, never outside (`_UNTYPED`; the owner's approval of 2026-12-17: 36 `typing.cast` calls of
  site-packages read `external`). Limits, named: a base outside's `__copy__`, `copyreg`'s registrations and `replace`
  of an object that is no dataclass's (which raises TypeError) are not read. A call past a function, a
  variable, a method or a class whose rest no class here defines reads it and calls what no graph resolves, never it,
  where no class of its value is read as above; where one is, the rest is that object's, and the definition passed is
  read by the name written up to it (`self.writer` beside `self.writer.run()`), which `diff` pairs with a head's use
  written past it. The signal is where the walk stops with parts left, never names compared after:
  `self.compress.compress` goes past an attribute named as its method. A patch is one only where its callee is: `patch`
  bound by a helper here, by a local `mock.py`, by two imports that differ or beside a star that may bind it, and
  `monkeypatch` or `mocker` a fixture here answers, patch nothing.
- **Ranking belongs to the caller**: PageRank, word weights and hubs were removed by the owner's decision (8c26f0e).
  `matching` is a plain count of shared words.
- **Thread-safe parsing**: parser warnings are silenced by a `warnings.filterwarnings` keyed to the filename
  `<codegraph>`, not by `catch_warnings`, which changes state for the whole process. The filter is put first at every
  parse, a file's and a string annotation's alike, by one helper (`uses.quiet_parse`): one installed once is missing
  from a caller's own filters under `-X context_aware_warnings`, and `facts_of` reads a tree its caller parsed, with no
  parse of codegraph's before it (the read-only audit of 2026-12-23: adk-review's call printed the warnings, and lost
  an annotation's use where warnings are errors).
- **No recursion over input**: extract.py walks statements, and uses.py statements and expressions, each with an
  explicit stack, and `_Flow` a function's blocks with a stack of steps, a loop's body once (the bindings it holds,
  never a turn followed again, as 100 levels of loops parse), a loop's or a `with`'s target that more than
  `uses._REACHING` bindings reach being of no class, as is any name that many bind two ways, one they bind one way read
  by one of each kind (codegraph 0.5.7: a thousand lines of `with lock as lock`, or of `x = x.y`, in a loop took the
  square of the lines); `link._Uses._on` reads a member chain past an attribute a
  step a part, `PARTS_READ` deep at most; a declared type and a callee are unwound with loops, a callee's written name
  from its last `uses.PARTS` parts; syspath.py, only for a file whose text names `sys.path`, unwinds an edit's folder
  one step at a time, `_STEPS` at most. What a call that may return its argument gives (`copy.copy(x)`,
  `dataclasses.replace(x, ...)`, `contextlib.closing(x)`) reads one call, never one inside another, asked of the
  argument's bindings before any is read (`uses._Walk._argument_class`), and a module's fixtures are read through its
  star imports with a stack of generators (`link._Fixtures._bound`, `_binding`): read by recursion, about 170 lines of
  `cfg = replace(cfg, a=i)` in one function, and a chain of 1,000 modules each star-importing the next, raised
  RecursionError and lost the whole graph (the read-only audit of 2026-12-23); each module's fixtures read whole are
  kept, one whose reading a way coming back to a module on it cut (`seen`) not, so a lattice of star imports reads each
  module once (review round 1 of 0.5.4: read again on every way down to it, 36 files took 0.35 s, measured; a limit,
  named: a lattice a star-import cycle runs through is still read on every way). `RecursionError` or `MemoryError` from
  `ast.parse` makes the file unparsed, and so does one from any reading after it (`facts_of`, "too deeply nested to
  read"), a net under a walk that recurses, so that one file is lost, never the graph. The limits (`PARTS_READ`, the
  timed tests in test_golden.py) come from adk-review's measurements, and the star imports' from the audit of v0.2:
  `_follow` keeps each answer by module, name and depth, so names passed on star to star are looked for once each. The
  uses' walk keeps its stack as four lists and each load as one tuple: each object it makes is
  one the garbage collector counts, and its collections scan the file's whole tree (a tuple, a generator and a closure a
  node made 100,000 calls take 2.65 s, 0.53 s with no collection); a library may not turn it off. A walk breaks its own
  reference cycles as it ends (`_Walk._release`), so it and its tree are freed at once.

## codegraph_rag

- **Reads the workspace's repositories, never writes them.** Files as git lists them, git run with no optional lock,
  `core.fsmonitor` off and no transport (`protocol.allow=never`: a partial clone's lazy fetch ran the repository's own
  `core.sshCommand`), never as `git status` (which writes the index and runs hooks), `git log` never checking a
  signature (a repository's `log.showSignature` runs its own `gpg.program`), a revision never read as an option nor
  holding a character an answer cannot print, a lone surrogate among them, each where git is given it
  (`discover._revision`: a lone surrogate gave a codec's error, the simplify pass of 0.5.5), and `impact`'s commit
  refused, quoted (`query._commit_asked`: a newline forged a line of the answer), a link never followed, nor a folder on
  a file's way that leads out of the repository (`discover._Tree`: git's index listed `pkg/a.py` with `pkg` a link to a
  folder outside, and `context` showed its text), and a file opened as `codegraph.store` opens a graph, never waiting,
  read only where it is a regular one (`discover._text`: a named pipe hung the open; both the read-only audit of
  2026-12-23, P2; a socket, which opening refuses, said no regular file too, `discover._UNOPENED`, review round 1 of
  0.5.5); a diff (`discover.diff`) read by git's plumbing (`diff-index`, `diff-tree`), never `git diff`, which
  rewrote the index for a file whose stat alone changed, with every filter driver turned off (comparing the working tree
  ran a clean filter `.git/info/attributes` chose), no submodule asked (its `git status` ran its own filter), no missing
  blob fetched (`protocol.allow=never`: a partial clone's fetch ran its `core.sshCommand`), and no program
  `diff.external`, a diff driver or textconv names, each probed (`tests/rag/test_diff.py`); a pinned commit's files
  (`discover.read_at`, for `bump`) read from git's objects alone, by `ls-tree` and one `cat-file --batch`, with the same
  guards (`tests/rag/test_bump.py`); it writes only
  `<workspace>/.codegraph/rag.*.json`, by `codegraph.store`'s rules; a cache an open reads that is past what a reader
  takes (`LOAD_MAX_BYTES`) is built again at every open, so a `cache` finding says so (`cache.past_cap`), as one
  that could not be written does, at `.codegraph` (`cache.unwritten`: silent, every open built everything, the
  read-only audit of 2026-12-23, P2), built again at every open, or, for a cache no open builds (`cache.ASKED`: a
  history, copies' fingerprints), when asked again, and no more said once a later save of it is written (review
  round 1 of 0.5.5); kept till then, never taken by the open that says it, and said by an open that keeps the held
  workspace too (`workspace._restated`, a copy, never the held one changed), so the MCP server's next call says one
  its questions could not write; the command line, which opens once, says one its question could not write on stderr
  after the answer (`workspace.unwritten_since`; review round 2 of 0.5.5: no open said either). A second
  working tree of a repository is skipped, and a child folder that may not be searched for `.git` (EACCES, which
  `Path.exists` reads as no `.git`), or a repository git lists no Python file in (`discover.NO_PYTHON`; the read-only
  audit of 2026-12-23: it vanished unsaid) or none but those named so an answer cannot print them
  (`discover.UNPRINTED`; review round 1 of 0.5.4: it was said to hold none), is a `skipped` finding, never silence; a
  workspace or a manifest that cannot be read, or a manifest not UTF-8, is a `ValueError` naming it, as one that does
  not parse: exit 2, and a tool error saying why (the principal audit of 2026-12-15, validated: a traceback, and "Error
  executing tool workspace" from every tool, the reason withheld); so is a workspace folder that holds `.git` and no
  repository, refused by discovery with its parent named and each folder left out below it
  (`discover.ItselfARepositoryError`, `discover._itself`, the API's `Workspace.open` too; the MCP server does not start
  on it; the read-only audit of 2026-12-23, moved into discovery by the simplify pass of 0.5.4; review round 1 of 0.5.4:
  the refusal hid them; review round 2: refused only where none was left out, a repository holding a chmod 000 `pgdata/`
  was a workspace of no repository), unless it holds a workspace manifest and left one out, a workspace whose findings
  say why, and a workspace of no repository says why in one wording (`render.none_read`), the command line advising `-C`
  only where no finding says what was left out (`cli._elsewhere`). A TOML text nested too deep or too large for
  `tomllib` (RecursionError, MemoryError) does not parse either: a manifest so is that `ValueError`, a repository's
  pyproject.toml or uv.lock reads as none through codegraph's own reader (`config._toml`; the read-only audit of
  2026-12-23: a deep nest of arrays stopped every tool, the reason hidden). `discover.py` and `cache.py` hold all its
  I/O (`cache.source_hash` reads the package's own modules); `records.py` starts its pool's interpreters. Markdown
  files are read too, by the same rules, for `docs.py` alone, under a label of their own (`Source.docs_label`): a
  document edited alone is linked again, and nothing else is built again. A name an answer cannot print as it is
  (`model.CONTROL`: a control character, a line or paragraph separator, a bidi control, or a name that is not UTF-8), a
  file's or a child folder's, is never read, and is said
  escaped, and a manifest entry's is never taken (`discover._entry_name`; the principal audit of 2026-12-15, validated:
  one became a repository's name, raw in every id): a folder in a `skipped` finding, a folder an entry carves out of
  another escaped in its own, a repository's files in one `unparsed` finding (`discover._unprinted`; at a pin's commit,
  `read_at`'s Python files alone, said at the commit), which every answer about it is at least of (`query._unparsed`); a
  pin's rev, folder or group, a distribution's name and a path git's diff names are printed escaped (`model.escaped`).
  Printed raw, a file named `a\nfake_finding.py` forged a line of an answer (an outside report on 0.4.1), and one not
  UTF-8 stopped the MCP server (probed).
- **Each repository's own graph is built as it is, never under its name**: a golden case answers otherwise under a
  `<repo>/` prefix (the standard library's, which looks at the tree's top; two did in 0.3.2); every file of codegraph's
  configuration names (`config.NAMES`) git lists, at any depth, goes to `build` as `config`, and into the repository's
  label, so an edit to one builds it again. What crosses repositories comes from one more build, a consumer with its
  dependencies' library files (`link.py`), each dependency's package roots `installed` on the consumer's path, and only
  what crosses is kept.
- **What a pin's next bump breaks** (`query.bump`; the read-only audit of 2026-12-23: `impact` said when a change
  reaches a git-pinned consumer, `_pin_reach`, never whether its next bump breaks it, and the owner told adk-spec and
  adk-review on the messageboard by hand before a change to the API they read). That one build (`link.closure`, which
  the links read too) is made twice: with the dependency's library at the pinned commit, read from git's objects
  (`discover.read_at`, its exports read from its pyproject.toml there, the manifest's `withhold` and carved folders as
  at the open, `Workspace.members`), and as the workspace reads it now (`Workspace.unread` the files the open withheld),
  uncommitted work included, each file's facts extracted once a bump by path and text (`link.closure`'s `kept`).
  codegraph's `diff` of the two gives the answer, never a rule of this package's: its records on the consumer's own
  files (`Break`), broken uses and imports, misfits and missing imports, and apart, as leads, `ambiguous` and
  `possibly_broken`. A pin whose library files, their texts and the exports at its commit are those read now has
  nothing to check, and builds nothing; a commit the dependency's clone lacks, and a pin by a folder, an index or a URL,
  is `not checked`, said, never guessed, as is one of a workspace made by hand, which holds no folder of the
  dependency (review round 1 of 0.5.4: KeyError). At least: the files the two builds could not parse, now and at the
  pin, the files at the pin never read for their names (`read_at`'s Python files alone, said at the commit), and the
  consumer's and each checked dependency's findings of `query.FOLLOWED`'s kinds, `off_path` and the files never read
  for their names (review round 1 of 0.5.4: the consumer's `off_path` alone). No cache file: measured on clones of
  codegraph, adk-spec and adk-review, a check of two builds took 2.3 s and 3.8 s.
- **Never guess, as codegraph does not**: two repositories that answer an import stay `ambiguous`; an import of a
  repository with no dependency declared is a finding, never a link; a repository's imports read as outside that a file
  of its own would answer, were its folder on the path (codegraph's `Graph.off_path`), but those a link follows, are one
  `off_path` finding a repository, a lead every answer that follows imports or uses is at least of (`query.FOLLOWED`,
  `workspace._off_path`), never a link (the principal audit of 2026-12-15, validated: a src layout with no configuration
  answered "0 test(s)" with nothing in "At least"); a test crosses by import, never by its name; a change reaches a git
  pin only once the pin's commit holds it; a requirement names a repository by its distribution's name now or, pinned by
  git, by one it had: the repository that holds the commit and whose pyproject.toml declared that name there, as git
  says (`workspace._former`; 0.4.1's rename to `codegraph-ast` dropped adk-spec's pin), never by a folder's name or a
  remote's URL, and none where two did, said; an id that names nothing exactly is refused with what it may be, never
  taken (read without whitespace around it; a name its file, one of the workspace, does not define is said so, with
  the file's names closest to it, ignoring case, then the name's definitions in other files, and a bare name with the
  workspace's closest at `query.CLOSE`: `query._not_defined`, `_near`, the read-only audit of 2026-12-23, review round
  1 of 0.5.4; a name in a file not parsed is said not known, with why, never "no definition"); a document's code span,
  or link to a Python file, links to its own repository's code only where it names exactly one definition or file, with
  Graphify's guards for prose words (`docs.py`). What is read from text or from history is listed apart, never among the
  graph's files or tests: the tests naming a changed module in a string (`RepoImpact.mentioned`), the documents naming
  the changed code (`docs`) and the files that usually change with it (`changed_with`). Of the shortest chains of
  imports, `path` takes the one with the fewest ambiguous steps (an outside report on 0.4.1: it took one through an
  import two files answer over a clear one as short).
- **Calls and uses across repositories** (`calls.py`): a consumer's use that its own graph found outside the repository
  or resolved nowhere, and that its build with its dependencies resolves into another repository, is kept as codegraph's
  `Use` under workspace ids (`Workspace.uses`), in `rag.<consumer>.links.json` beside the links, read back field by
  field and each of a shape `_crossing_uses` keeps (`link.may_keep`, one rule: the read-only audit of 2026-12-23 found
  its unresolved calls refused there, a consumer holding one linked again at every open; a record of another shape, a
  cache without uses, or one whose link or use names a repository but the consumer and those it depends on, its key's
  (`workspace._named_in`: a use naming one outside made `impact` raise KeyError, the read-only audit of 2026-12-23,
  P2), is linked again); a use its own graph answers stands, and
  two repositories that answer stay `ambiguous`. A call its own graph found outside that the build resolves nowhere (it
  went past what it reaches in another repository, `ORDER.total()` on its module object) replaces the consumer's as that
  unresolved call, a possible call of the method there. Inside a repository, who may run or use a definition is what its
  graph's `uses_of` gives, each record saying how, never a reading of this package's (a kind the core adds flows in as
  it is); only what crosses is read here: a dispatching use's overrides and a class call's `__init__`, by `lookup` and
  `overrides` over the links' bases too, an override in a test file only where codegraph's rule (`model._Ways`) meets,
  read across repositories through the links (`calls._ways`, 0.5.0). A call no graph resolves (an attribute's or a
  module object's method, `self.writer.run()`, among them) is never an edge nor a caller: it is counted in what an
  answer is at least of, and, where its name as written ends in the asked definition's, listed apart as a
  `PossibleCall`, in the files the answer by file or by definition lists, the rest counted. A use that reads the asked
  definition as a value (a callback passed on, a `key=`, a patch's target, which no record marks: "read as a value,
  not called (passed on, kept, compared or patched)", review round 2 of 0.4.1) is listed apart from its callers
  (`Callers.values`), never a caller; where the tests are left out and only they call it, that is said
  (`Callers.test_callers`: "0 caller(s)" read as code nothing runs, the read-only audit of 2026-12-23, P2); the read
  half of a call written past it (`f.cache_clear()`, its call resolved nowhere or outside, or `Made()` of a type alias
  `Made = Order`, its call reaching another definition: review round 1 of 0.5.3) is none
  (`query._called_past`, review round 1 of 0.4.1), but the read beside a call that reaches it, `f(f)`'s, in its
  graph or through the links, is a value (review round 2 of 0.4.1). A limit, named: where the alias is also passed as a
  value on the call's line (`register(Alias, Alias())`), that read and the call's are one record, so it is no value
  either (review round 2 of 0.5.3: telling them apart would change a record's shape; measured for 0.5.3: none in the
  standard library, site-packages, adk-spec, adk-review or codegraph, by a text scan of each line holding a call through
  a variable that reaches a class).
  `callees` reads the same uses down (`calls.down`), a
  class call's `__init__` and a dispatching call's overrides among them, each `through` what it reaches, its code's
  unresolved calls counted; a dispatching step of a chain (`callers`, `callees`, `impact` by definition) says how
  many overrides may run instead, none where none may (`CountedStep.instead`, counted once as the answer is built,
  `UseIndex.counted`, a test file's override by codegraph's `reach.dispatched` over the use's own records into it, as
  `query._overridden` reads it: the read-only audit of 2026-12-23, P2, and the simplify pass of 0.5.5, which dropped a
  third copy of the rule); a folder's or a repository's collected tests read only with `tests`, a file or a definition
  asked by name always (`query._read`, review round 1 of 0.4.1). Which unresolved call is named like a definition is
  codegraph's rule (`model._written_as`, `_called_name`, `Graph.possible_callers`'), never a copy here; which files are
  looked in is this package's. `impact` given definitions adds, beside the answer by file (kept as it was), the
  definitions that may run or use them, transitively and across repositories, with each chain, and the tests that reach
  them: narrower than the answer by file, and never in its place, as replayed on history (`query._by_definition`); and,
  apart, each method that overrides a changed one, which a call dispatching to it may run instead, across repositories
  (`query._overridden`: `UseIndex.overrides`, connections' "overridden in" rule; a test file's only where codegraph's
  `_Ways` let a dispatching call meet it, as `UseIndex` keeps it; codegraph's `reach.Override`, the principal audit of
  2026-12-15, validated), a lead never a user. The walk (`calls.walk`, for `callers` and the answer by definition), the
  records it makes (`Ref`, `UseStep`) and `impact_of_diff`'s mapping (`code_lines`, `innermost`, `_inside`'s `within`)
  are codegraph's (`codegraph.reach`, which its `impact` reads), never a copy (`tests/rag/test_boundaries.py`; codegraph
  0.5.0, item 2: the answers were byte-identical when they moved).
- **Every answer says what it is at least of, first** (`render.py`), after its counts. Each list of an answer in text is
  cut on its own (`render.Page`: `limit` lines from `offset`, `LINES` unless asked, and fewer by `FITS` where the
  whole answer would not fit, said after its first line where a list was cut so: `render.fitted`, the read-only audit
  of 2026-12-23, review round 2 of 0.5.4: said at its end, `bounded` cut it), the rest counted
  with how to ask for it, so no list pushes another out before `bounded`'s last cut at `LIMIT`; the at-least list, and a
  diff's files not followed, from 0 again where the offset passes its end, so every page says them and a long one still
  pages (`render._kept`; the principal audit of 2026-12-15, validated: a second page read "... 1 before these" where the
  findings were); a chain is one step a line, nearest first, the whole chain where `detailed`; `impact` gives the
  changed repository first, then the soonest reached, and every repository's tests to run before any long list, each
  repository's under its reach (a pinned consumer's run the code its pin holds: the read-only audit of 2026-12-23,
  P2); JSON holds every record whole (the audit of 0.4.0: cut at its end, `duplicate_groups` lost its not-parsed files
  and `impact` a repository's tests to run). The command line refuses what the MCP schema refuses, exit 2
  (`cli._between`, its bounds shared; a group of `connections` one of `query.GROUP_NAMES`, `--group`'s choices and the
  schema's enum), and the API a limit, a budget or a depth below 1 (`model.at_least_one`).
- **Asked on several threads at once**: each MCP tool runs on a worker thread, and Claude Code sends read-only tools in
  parallel. One open runs at a time (`workspace.Opener`): a call that comes while one runs waits, then shares one more
  open with every call that came meanwhile, given the newest workspace as `previous`, so an answer is never older than
  the call and nothing is built twice; a question on an open workspace takes no lock. An open that fails raises in
  each call that waited for it a copy of its error, of its type and message, the error itself its cause (one object
  raised in each thread took every thread's frames: review round 3 of 0.4.1). A lazy index of `Workspace`,
  `Clones` or `UseIndex` is a `Once` (`once.py`), made by one thread under a lock of its own, never a `cached_property`,
  which since Python 3.12 lets each thread make its own (the audit of 0.4.0: six first calls at once took 10.6-10.9 s
  and 1.3 GB on nine repositories, each opening the workspace; 3.6-3.8 s and 0.57 GB since, as one after another).
  Every tool answers in text alone (`mcp_server._TextServer`, structured output off: each answer was sent twice). A
  folder is taken as a string or any path-like (`Workspace.open`, `Opener`).
- **Standard library and codegraph alone**, but `mcp_server.py` (the extra, at the `mcp` version the three
  repositories share). `tests/rag/test_boundaries.py` holds both directions. The console script `codegraph-mcp` is
  `cli.serve`, which imports the server only to serve, so where the extra is not installed it says how to install it,
  exit 2 (the read-only audit of 2026-12-23, P2: a traceback, ModuleNotFoundError), a dependency of its modules
  missing too, and an import of codegraph's or codegraph_rag's own raised as it is (`cli._OURS`, review round 2 of
  0.5.5: pydantic_core missing raised a traceback).
- **A file is parsed once, and only where its text changed** (`records.py`, 0.4.0): one parse gives a record, its
  facts (`facts_of`), its words and each definition's; it is codegraph's own (`extract._parsed`), so a notebook's
  record holds what `build` gives (0.5.0). `rag.<repo>.files.json` keeps each by path with a hash of its
  text, under `VERSION`, Python's version and a hash of the source of `records.MAKERS`, the modules that make a record
  (a module the record's code imports goes there: test_records checks); each record is checked field by field at each
  read, and one that does not read so is made again. A repository is always linked whole, from every file's record.
  A consumer's build with its dependencies (`link.closure`, every path under its repository's name, so no record's
  facts serve it) extracts each file once an open, for every consumer's build that reads it, and the workspace holds
  those facts in memory alone, never in a cache file (`Workspace.facts`, by path and text), for the next open
  (`previous`): a server's links built again extract only the files whose text changed, the first build in a process
  every file, and a file gone, withheld or of another text is held no more (`workspace._current`; the read-only audit
  of 2026-12-23, P2: measured on codegraph, adk_spec and adk_review, a re-open after one edit in adk_review, best of
  three on a loaded machine, 1.40 s from 2.87 s, its links 0.41 s from 1.74 s, one file extracted of 165, the links,
  uses and findings the same; 27 MiB held for 326 files, by tracemalloc). `bump` starts from a copy of them (the
  simplify pass of 0.5.5, measured on the same three after an open that built the links: adk_spec's 0.93-1.13 s from
  1.60-1.89 s, adk_review's 1.28-1.39 s from 2.37-2.66 s, the answers the same).
  Its graph and words, and a consumer's links, are kept under the repositories' labels, `VERSION` and a hash of the code
  that makes each (`cache.MADE_BY`, read once a process): a cache older code of the same version made is built again,
  once (develop's graph was served by the next commit, both 0.4.1; test_query checks the modules are all there). Many
  records are made on a pool of interpreters (Python 3.14's `InterpreterPoolExecutor`: threads, each with a GIL of its
  own), one per 1 MB of text up to the CPUs; here below two or below 20 files, and where the pool cannot start or
  breaks. A worker imports `records` alone, never the main module, so a script needs no `__main__` guard. Its workers
  print nothing: they share the MCP server's stdout. `test_records.py` holds records against `build` and
  `words_of_repo`, through the cache's JSON too.
- **Ranking is its own** (it is codegraph's caller), and measured: `.github/skills/rag-benchmark` replays the
  repositories' history. A change to ranking lands only where its interval is above zero on the kind of question it aims
  at, with no loss beyond its interval on the others (a defect fix the benchmark never reaches, with no loss: the
  owner's word of 2026-12-08); embeddings, only with 5 points of recall@10 on questions with the code words taken out
  (the owner's gate). Its index holds the words of names, comments and docstrings, no other text; snippets are read at
  the query, each line once: a definition whose lines shown overlap one given from its file is skipped, never counted
  as left out (`query.context`; an outside report on 0.4.1: a method and then its class gave lines 2-3 twice). A
  document's words never enter it (tried for 0.4.0: 0.047 of MRR lost).
- **One repository's search is the workspace's** (`repository.py`, adk-spec's ask, amb #1316, items 1 and 4): `indexed`
  makes each file's record (`records.made`, one parse for facts and words, kept records used as they are), links them
  with `build(extracted=...)`, and keys the words by the graph's own ids (`model.in_repo` with no repository); `ranked`
  calls `search.answer` with `search.near(graph)` and `search.named(ids)`, as `find` calls it with `Workspace.near` (its
  imports' one list, `forward`, through `search.neighbours`) and `Workspace.named`, the graph and the words linked by
  `repository.linked` for both: one rule, never a copy, so for one repository it gives `find`'s files in `find`'s order
  (`tests/rag/test_repository.py`; replayed on codegraph's history, every answer the same before and after), and a
  change to its ranking is `find`'s, under the benchmark's gate. Tests `"demoted"`, `"left out"` (dropped after ranking,
  the others' order kept) or `"as code"`; each answer's why from what the search knows (`defines`, `mentions`, else the
  neighbour whose definitions score best, `search.best_by_file`, by import either way). A record's JSON value
  (`record_to_json`) is keyed by its path, a hash of its text, `VERSION` and `cache.records_key()` (read once a process:
  the one read it makes, of this package's own modules), read back by `records.read`, None where any differs or the
  code's source cannot be read; the caller keeps the JSON. The value is in JSON's own shape, lists and dictionaries of
  its own, so it reads back kept in memory or pickled too, and an edit to it changes nothing else (review round 1 of
  0.5.2: `astuple`'s tuples read back as no record, and its `code` was the process's key itself). The package's
  `__init__` imports its names at their first use
  (PEP 562), so `import codegraph_rag.repository`, and each interpreter of the records' pool, loads none of the
  workspace's queries; its three lists (the imports a type checker reads, `__all__`, `_FROM`) are held alike by the same
  test.
- **Copies are leads with scores, never links** (`clones.py`: `duplicates`, `duplicate_groups`, `similar`). Its cache,
  `rag.<repo>.clones.json`, holds per function, method and class two 8-byte hashes of its tree (`exact`; `renamed`,
  names numbered and literals reduced to their type), its statements of logic, the names its body loads that its file
  binds and, from 3 statements, its shape (its nodes in pre-order, one character each for a node's or a literal's type,
  `clones._CODES`), by file and the hash of its text, as the records are: no source text, a shape not even a name. Near
  copies (Jaccard of 5-node pieces at 4/5 or more, found by prefix filtering, so none is missed) are made from the kept
  shapes at the first question that asks and held in memory, a file parsed again only where its text changed (the
  principal audit of 2026-12-15, section 1.4: 1.2 s from 3.7 s on eight repositories, the cache 7.0 MiB from 4.9 MiB,
  every answer the same). Floors and thresholds are the prototype's measurements (`clones.py`'s docstring); tests are
  compared only when asked.

## Versioning

- `SCHEMA` (model.py): bump it when the JSON shape changes; `from_json` refuses any other schema.
- `VERSION` (model.py): bump it when extraction or linking gives different facts under the same schema, since callers
  key caches by it and a stored graph is refused by it. It is the distribution's version too (`codegraph-ast`, its name
  since 0.4.1: PyPI's `codegraph` is another author's), so a release of `codegraph_rag` alone bumps it: a caller's saved
  graph rebuilds once (0.27 s for adk-spec, measured). `pyproject.toml`'s `version` holds the same string
  (test_serial.py checks the two agree), and `uv.lock` records it: change both, then run `uv lock`, or CI's
  `uv sync --locked` fails.
- `from_json` reads a record only with exactly its fields, each of its annotated type, and turns a JSON list back
  into a tuple by the annotation (`_record`, `_typed`): a new field's type must be one `_typed` knows. `_shape` reads
  the annotations as written through `annotationlib`'s `Format.STRING`, never `field.type`, so model.py reads a graph
  alike with or without its `from __future__ import annotations` (the read-only audit of 2026-12-23: without it every
  stored graph raised KeyError; test_serial.py runs model.py without it). A field that
  names a file goes in `_NAMING`, so a graph naming anything but its own files at paths git lists is refused. It
  also refuses another `generator`, as a file on disk may come from another hand or another version, and records
  that do not hold together as `link` makes them (`_as_written`): each list in order, no file or definition twice,
  every record on a file the graph read, every id a definition's, lines in order, each import's status agreeing with
  its target, candidates and packages, and each use's with what it reaches (`_uses_hold`: by a definition or its
  module's code, a definition or a file but never both where local, a dispatch only to a definition). A new rule a
  record must follow goes there too, measured first on real code.

## Before a branch merges into main

The owner's rule. `main` is production; `develop` gathers the work. Each approved task is built on its own feature
branch cut from `develop`, in its own worktree where several run at once, and joins `develop` with no gate, CI run,
simplify pass or review of its own: they run once, over `develop`. Every approved task, done or in progress, releases
together. A task approved while `develop` is open joins it, and a release in flight waits for it. The release waits for
each approved task still in progress or unable to join yet (it conflicts, or waits on another repository), unless the
owner explicitly approves releasing the rest apart: the agent asks, and says why. A task not approved yet stays on its
branch. Steps 1–5 never start while any feature or request the owner asked for is still in progress: the owner sees no
simplify pass and no code review until every one is implemented, in `develop` and ready to deploy, unless the owner
clearly approves or asks to deploy what `develop` holds now. A simplify pass or a code review already running is
valuable and costly: where a change request means stopping it under this rule, the agent first checks how far it has
got. One just started stops, and the owner is told; one that has run a while or is near its end keeps running while the
agent asks the owner whether to stop it, saying how long it has run, how far it has got, what stopping would lose, and
what it recommends. Then, before `develop` merges into `main` and before calling the work finished:

1. **Simplify, once.** Run `/simplify --fix` on the branch's diff. Apply what holds up. One pass only.
2. **Review round 1.** Run `/code-review xhigh --include-nits --include-pre-existing` on the branch, from the commit
   the last review round ran on, so that what an earlier release changed after its last round is read too. Only round 1
   runs at `xhigh`.
3. **Validate every finding before fixing it.** Reproduce it with a probe or a test that fails first. A finding that
   does not reproduce is reported, never fixed.
4. **Fix every valid finding.** Use the smallest sound fix. Where a fix would be large and the case is rare, a
   sentence in the guide that names the limit may be the fix. Name each declined finding with its reason. Before fixing
   a finding, look for the same defect elsewhere in the branch's change, and fix every case that reproduces at once.
   Where a fix changes what the code accepts or finds, run the code before the fix and the code after it over the same
   inputs, made-up ones among them, and explain each difference. Where two rounds in a row find a major in the same
   place, stop before patching it again: use a simpler design, take the code out or name the limit, and patch only
   where none of these fits, saying why.
5. **More rounds only for majors** (a major is a real defect at major severity or above):
   - **Round 2** runs only if round 1 found at least one major, with `/code-review high`.
   - **Round 3** runs only if round 2 found **two or more** majors, with `/code-review high`.
   - Otherwise, fix every valid finding of the last round and finish there.
   - **Round 4, then round 5,** run only where the round before found a major that the previous round's own fixes
     caused: code review alone, with `/code-review high`, over those fixes alone.
   - **Never run a sixth round.**
   - **Every round** runs with `--include-nits --include-pre-existing`, as the command leaves those findings out without
     them. The severity that counts is this repository's own definition, not the command's label.
6. **Gate and merge.** Run lint, the type check and the full test suite, then commit, push and wait for CI on all
   platforms. Merge `develop` into `main` only when CI is green.
7. **Clean up** once `main` holds the work: delete each merged feature branch, here and on `origin`, with its worktree,
   and remove the temporary files the work made; `git fetch --prune` drops what `origin` no longer holds. Then check the
   clean state: `main` and `develop` match `origin`, and nothing the work made is left: no branch, worktree, stash or
   uncommitted file of its own. Report any other branch, worktree or stash, and delete none the work did not make.
   `develop` stays.

**Skip steps 1–5** for a version-number bump, a very small change or a docs-only change. Steps 6 and 7 still apply. The
agent decides which case applies and says why.

**Simplest design first.** Build the simplest design that does what was asked. Name a harder one as an option for the
owner; never build it unasked.

A fix that cannot wait branches from `main`, with the owner's word, and merges under the same steps; `develop` then
takes it in.

Here, a finding about what an import, a base, a member or a call resolves to is validated against CPython, and one about
a fixture against pytest's `--fixtures-per-test` (`.github/skills/cpython-ground-truth`), and a fix that changes answers
is measured with the corpus diff (`.github/skills/validate-change`). The gate is the CI gate under Commands. A feature
joins `develop` rebased onto it and merged with `git merge --ff-only`; the gate runs on `develop`, and CI runs on each
push to `develop` and each pull request into `develop` or `main` (the default branch, where a pull request opened with
the default base goes), never on a push to `main`, which fast-forwards only to a commit `develop` passed, or, for a fix
that cannot wait, to the commit its pull request into `main` passed (the owner's choices of 2026-12-18 and 2026-12-22,
decision `2026-12-22-ci-on-develop-and-pull-requests`), so `develop` is pushed and every workflow run on it passed,
`ci` on Windows, Ubuntu and macOS, before `main` fast-forwards to it, by that commit (`git push origin <sha>:main`,
never `develop:main`: `.github/skills/release`). A dependency pin moved with its lock is a version-number change unless
it forces code to change. GitHub Copilot follows the same steps with `.github/skills/simplify` and
`.github/skills/code-review`, which state them for this repository: the rule above is the code-review skill's word for
word, shared with adk-spec and adk-review and changed in the three together.

## Conventions

- The code uses Python 3.14 syntax, such as the unparenthesized `except RecursionError, MemoryError:` (PEP 758). It is
  valid; don't "fix" it.
- Tests build graphs from inline `{path: text}` dicts through `graph()` in tests/conftest.py (imported as
  `from conftest import graph`). There are no fixture trees on disk. tests/test_invariants.py checks what every graph
  holds over seeded random trees of colliding names (`SEEDS`); a change must keep those properties, and a new rule may
  add one there. A timed test asserts on the process's CPU time, never the wall clock, which a busy machine stretches;
  tests/test_guards.py and tests/rag/test_rag_guards.py hold rules a wrong edit broke with every other test passing.
- Docstrings and comments say *why*, and cite where a rule or limit was measured or which review found it.
- No static number that describes the current state (a count of tests, cases, files, checks or lines, a run time) in a
  comment, a docstring or a doc where the text works without it: it goes stale at the next change. Name the thing, or
  the constant or command that gives the number. A measured result that explains a rule or limit, marked as measured,
  stays (the owner's rule of 2026-12-16).
- Commit subjects start with `codegraph:` or `ci:`. The body gives the rationale and where it came from (a review
  round, a messageboard thread such as `amb #715`).
- A change to a path `docs/project-records/tools/gate-paths.txt` lists carries a `Decision:` line, with
  `Rejected:` where an option was turned down, or `Docs-Impact: none, <reason>` where no choice was made: in the commit
  message on a push, in the description of a pull request. `project-records.yml` checks it on each push to `develop`
  and each pull request, beside the records themselves (`AGENTS.md`); a decision record changed while still `proposed`
  fails it.
- CI actions are pinned by commit SHA with the tag in a comment, under `permissions: contents: read` and
  `persist-credentials: false`; uv at a release the pinned setup-uv holds a checksum for. Python, uv, the cooldown and
  every tool or package the three share stay at one version in codegraph, adk-spec and adk-review (the owner's rule):
  a move is agreed on amb and made in all three. Dependabot proposes moves weekly, ten days after a release.
- GitHub Copilot is supported beside Claude Code: `.github/copilot-instructions.md` states this file's rules (change the
  two together), `.github/instructions/` holds path-specific rules (the two packages' source, tests, the golden file,
  workflows), `.github/agents/` a developer and a reviewer, `.github/skills/` the procedures (validate-change, with its
  `corpus_diff.py`; rag-benchmark; real-calls; add-golden-case; cpython-ground-truth; simplify; code-review; release;
  and record-decision, record-problem and audit-records for `docs/project-records/`), and
  `.github/workflows/copilot-setup-steps.yml` the cloud agent's environment.
