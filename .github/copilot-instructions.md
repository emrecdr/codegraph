# codegraph: instructions for GitHub Copilot

`CLAUDE.md` at the repository's root is the full guide; Copilot's cloud agent reads it too. This file states the same
rules for every Copilot surface. **Change both together**: a rule in one and not the other is a defect.

## What this is

A library, no CLI, that builds a deterministic graph of a Python repository from the files' text with the standard
library's `ast` alone. Two tools sit on top of it: **adk-spec** (reads the files git lists in a working tree) and
**adk-review** (reads git objects at a commit, parses on several threads). The README's examples are the public API;
adk-spec also imports `extract.PYTHON`, `model.stem_of`, `model.LOCALS`, `config.NAMES`, `store` and
`codegraph_rag.repository`'s search and `codegraph_rag.search.question` directly, and adk-review `config.NAMES`,
`VERSION` and `looks_like_test`. README's "The API adk-review and adk-spec rely on" writes down each name the two read,
with its shape (codegraph 0.5.0, adk-review's code map, amb #1214/#1215; the graph's own records and lookups added on
2026-12-17, from both tools' code), and marks those offered that neither reads (`impact`, `code_lines`, `callees`,
`protocol_callers`, `tests_for`, `off_path`, `Delta.ambiguous`: adk-review's answer of 2026-12-23, amb #1533): a change
of any other is told to both on the messageboard before it lands, and each release is an annotated tag `vX.Y.Z` on `main` from 0.4.1 on.

`codegraph_rag` (`src/codegraph_rag`, the same distribution) answers questions about several repositories at once from
codegraph's graphs: who depends on a repository and at which pin, what a change reaches across them and when (by file,
and by definition given changed definitions; apart, the tests and documents naming the changed code and the files that
usually change with it; the change given by its files or read from git's diff, `impact_of_diff`), what the next bump
of a consumer's git pin breaks in its code (`bump`, by codegraph's `diff`), how one file reaches
another, every connection of a file, a definition, a folder or a
repository, typed and both ways, its calls and uses among them (`connections`, whose list of groups is where more kinds
slot in), who calls a definition (`callers`) and what it calls (`callees`), where the code a question names is, each
snippet with the tests that reach its file, and which code is copied or alike. It has a Python API,
`python -m codegraph_rag` and an MCP server, the optional extra `codegraph-ast[mcp]`, each command also a console script
(`codegraph-rag`, `codegraph-mcp`); and, for a tool that builds one repository's graph itself, the same search
with no workspace and no git, each file's record as JSON and back (`codegraph_rag.repository`, adk-spec's ask, amb
#1316). codegraph never imports it.

## Commands

Python 3.14 only, managed with uv. The gate CI runs on Windows, Ubuntu and macOS; run all of it before calling a
change done:

```bash
uv sync --locked --all-extras                         # the MCP extra too: the type check and its tests need it
uv run ruff check . && uv run ruff format --check . \
  && uv run pyrefly check && uv run pyrefly check --python-platform windows \
  && uv run pytest -q
uv run pytest -q tests/test_imports.py::test_name    # one test
uv run pytest -q tests/test_golden.py -k "relative"  # golden cases by name
```

`ruff format --check` also checks the Python blocks in Markdown files. pytest turns every warning into an error.
ruff: line length 120, McCabe complexity at most 10: split a function rather than raise the limit.

## Architecture

`build(sources, commit=, tests=, unread=, extracted=, config=, installed=)` runs two stages over the files sorted by
path:

1. `extract(path, text)` (extract.py): one file alone gives `FileFacts`: symbols (a method's `self.x` attributes among
   them, and a class made inside a function with its members, named as CPython's `__qualname__` names it,
   `outer.<locals>.Cls`, `Cls.m.<locals>.Inner`: codegraph 0.5.0, item 5, the id agreed with adk-review in amb #1219; a
   function inside a function, a function's own variable, and a class whose name its function declares `global`, none),
   imports and bases as written, a literal `__all__`, the folders its `sys.path` edits add where built from
   `__file__` (syspath.py), the names each definition's code uses with where Python's scopes bind them, the classes it
   declares or makes its definitions' values of (`RawType`), and the pytest fixtures it defines and requests (uses.py).
   A cache keys it by path, text and `VERSION`. `facts_of(path, text, tree)` is every step after the parse, for a caller
   that parsed already (codegraph_rag); `build`'s `extracted` takes facts a caller kept as they are. A new fact goes in
   `facts_of`. `facts_of` and `FileFacts` are public (adk-review, amb #1179-#1181), a `FileFacts` opaque, handed back to
   `build` alone; `extract` stays in its module, as exported it would hide `codegraph.extract`, which codegraph_rag's
   records hash. Every parse of a file's text, codegraph's and codegraph_rag's, is `extract._parsed`: in a notebook kept
   as Python source (first line `# Databricks notebook source`, or a `# %%` cell, as adk-review's `core/text.py` tells
   one), each line the parser refuses that opens with `%` or `!` is set aside (a comment at the margin, `pass` in a
   block, every line keeping its number) and the text parsed again, adk-review's `core/blast.py` rule exactly (codegraph
   0.5.0, amb #1214/#1215); a `%` or `!=` that continues an expression, and a line in a string, parse and stay; past
   `_ASIDE_CHARS` of parsing (about a second) it is unparsed. Limits: `files = !ls` and a `%%` cell magic's body leave a
   notebook unparsed, as in adk-review.
2. `link(facts, commit, tests, roots)` (link.py): resolves each import to a file (and the packages on the way, to a
   module outside too where its leading parts are packages here) and, through re-exports, to a definition; resolves
   bases (a class made inside a function's by what the base's use reaches, read in the function: `_Uses.inherit`);
   derives `Covers`; resolves each use through the same machinery and `Graph.lookup` (`_Uses`). `roots` are
   what `config` (configuration files' text by path) and `installed` (folders on every file's path) declare, read by
   config.py (a `setup.py` in a package's folder that calls no `setup` an import binds to setuptools' or distutils' is
   a module of it, no project's, review round 1 of 0.4.1; a uv
   workspace's members and root each take every installed member's roots, `_workspaces`: a member packaged, or
   required by a workspace project, which uv then builds though it declares no build system).

An absolute import resolves only from the folders a run of its file puts on its path (0.4.0): its own folder and those
above it, the roots its configuration declares or an environment installs, its own `sys.path` edits before it, for a
test pytest's `pythonpath` and each conftest.py's folder and edits above it, and for each file a test session imports
pytest's `pythonpath` beside its other runs (`_Index.settle`: the files the tests reach by imports, read again with it
until none is added; adk-review's measurement, amb #1190). A copy elsewhere in the tree is no answer, unless a copy of a
package on the way may extend its `__path__` or was not read. A regular package or a module on every run's path comes
before another root's namespace portion (a folder of no `__init__.py`), in any order (0.4.1), so a file only the portion
holds past it is no answer, as Python raises (0.4.1); two folders above the file are each a run's start, never one path.
With no `config`, a `src` layout's tests read their package as outside.

model.py holds the frozen records (`File`, `Symbol`, `Import`, `Inherit`, `Covers`, `Use`) inside `Graph`, whose
queries (`definition`, `importers`, `users`, `tests_for`, `parents`, `lookup`, `open_bases`, `matching`, `callers`,
`possible_callers`, `callees`, `overrides`, `used_by`, `uses_of`, `off_path`, `unparsed`) build their indexes lazily.
`matching` reads a definition's module by its last part, a package's `__init__.py` and `__main__.py` by the package's
name (`model._named_parts`, codegraph_rag's search too: adk-spec's finding on 0.5.2, amb #1370).
`possible_callers` (adk-review, amb #1180) lists apart, as leads, the calls resolved nowhere named like a definition
(`_written_as`), in the files that reach its file by imports or hold a caller; codegraph_rag reads the same rule.
`off_path` (adk-review, amb #1237 item 8, #1247) lists apart too each import `external` that a parsed `.py` file here
would answer were its folder on the path (`<folder>/a/b.py`, `<folder>/a/b/__init__.py`, none CPython passes over at its
folder), its status kept, never one through a package here or of a standard library name; never stored. A `read` of a
method marked `property` or `cached_property` runs its getter, so it is among `callers` and the reader's `callees`, and
a call in the walk (`_run_kind`: `ref_of` and codegraph_rag), the record still a `read` (a read through the class
itself, which runs none, and a setter's write, named limits; part B2, amb #1247). `protocol_callers` gives, apart, the
calls reaching a `typing.Protocol`'s method where the asked method's class defines, by `lookup`, every member the
protocol declares (`_protocols`, typing's own names out): leads, never callers. A
`Use` is a name a definition's code uses (`user` its qualified name, empty for the module's own code; a class made in a
function its code's user, its name a local of the function, read by the bindings that reach the load and reached by
name nowhere else), with what it
reaches as an import's `status` says: `symbol` or `target`, `candidates` where ambiguous, `on` on a call reaching a
definition (`class` or `object`, what its last name was looked up on; empty where nothing says), `dispatch` where an
override may run instead; an override in a test file only where a way leads its object to the use (`model._Ways`: one
file reaches both files, by imports, a string's import and fixture requests; an unparsed file or an unresolved fixture
request on either side keeps it; codegraph 0.5.0, amb #1214/#1215: a contract test's `repo.add()` ran another test
file's `FakeRepo.add`). A call or a decorator whose name goes on past the definition it reaches (`f.cache_clear()`,
`self.writer.run()`) is a `read` of it and the call as written, `unresolved` (`external` past a class with a base
outside), never a call of it. A patch's target is a `read` of what it names, by the name as written:
`mock.patch("a.b.c")`, `mocker.patch("a.b.c")`, `monkeypatch.setattr("a.b.c", v)` and `monkeypatch.delattr("a.b.c")` by
their string, read as `mock.patch` reads it, and `patch.object(x, "m")`, `monkeypatch.setattr(x, "m", v)` and
`monkeypatch.delattr(x, "m")` by their member, read as any member is; only where `unittest.mock` or the `mock` package
binds the callee by every import of it, or pytest passes its own `monkeypatch` or pytest-mock's `mocker`
(`link._Uses._patches`); a target a module binds no way, or a class here does not define, kept `unresolved`, as patching
it raises AttributeError and a comparison of two graphs looks for it (adk-review, amb #1180, #1187; the owner's approval
of 2026-12-09), but no use where the patch says `create=True` or `raising=False` (any value but the default's literal)
and only its last part is missing, as it then runs (`link._Uses._let_be`, review round 1 of 0.4.1); by the same rule a
name `hasattr(x, "m")` asks for, or `getattr(x, "m", default)` reads, is no use where its module or its object's class
lacks it (0.5.6, amb #1583, #1585); a call of one, `getattr(x, "m", default)()`, is the call `x.m()`, a limit (review
rounds 1 and 2 of 0.5.6). A `with`'s item is two calls the code does not write, `__enter__` and `__exit__` (`__aenter__`
and `__aexit__`), read as if written (`uses._Walk._managed`, `RawUse.implied`, 0.5.6, amb #1583, #1585): only where a
class here is known to be the item's, none outside the repository, none where nothing says what the item is, a limit (a
module's name of no value read among them, 0.5.7), and none over a class itself, `super()` or a module (TypeError);
no other special method Python runs by itself is read (an operator's, a loop's, a builtin's, a call of an object: a
limit, which codegraph_rag's `callers`, `impact` and `connections` name, `calls.unwritten`). A `fixture` use is a
pytest fixture a test or a fixture requests (a parameter, a `usefixtures` mark, or `request.getfixturevalue` of a
literal name where pytest passes its own `request`, bound nowhere else in its code, amb #1247), resolved as pytest 9.2
does, each rule checked with its `--fixtures-per-test` (link.py's `_Fixtures`); an autouse fixture is one use by each
test module's own code in its
scope, or by a test class, standing for every test in it. store.py keeps a graph at
`<root>/.codegraph/graph.json` (`save`, `load`, `path_of`, each taking the folder as a string or any path-like): the
library's only I/O, every failure a `StoreError` (a NUL in the folder's path among them), the text held once as it is
written, the closing LF written apart from the bytes (the read-only audit of 2026-12-23; review round 1 of 0.5.5).
delta.py's `diff(base, head) -> Delta` (adk-review, amb #1179-#1181)
compares two graphs of one
repository, before and after a change, pure and outside the stored graph (`SCHEMA` holds): `removed` and `added` by id;
uses and imports matched by what they are, lines ignored (an import's `line` its imported name's own, 0.5.6; one a
`try:` around it catches, or one under `if TYPE_CHECKING:`, asked of its module's imports under it too, listed as any
other, a limit, amb #1585), a moved file at
its head path where the caller's `moved` says
so (git's rename detection, amb #1182), a base read the head lacks paired with the head's call written the same (a call
past a definition is a read and a call), broken where the base reached what the head holds no more and the head reaches
nothing in its place (`unresolved`, `external` for an import alone, as a use outside is bound by an import of a module
outside, which raises where it lacks the name, or is a member a base outside may define, amb #1204, and an import
outside whose module is the standard library's is none, review round 3 of 0.4.1, an install of the same name answering
another not read: a named limit; or, for a use, only the module it was looked up in, which binds its name no way, by no
import or star that runs at its top, none under `TYPE_CHECKING` nor a function's, review round 3 of 0.4.1, `models.py`
and `models/__init__.py` one module, `_After._forms`, amb #1625); an import of a name is asked of the module it names,
whatever module what it lost stood in (`delta._unbound`, `_Names`, `_asks`, one rule since review round 1 of 0.5.7, amb
#1589): broken where that module may bind the name no way as it runs, each import and star that would bind it broken or
asking its own module in turn, so through every module that passes it on or drops it with the definition; never where a
definition, a fallback, another import, or a package's submodule or folder answers, nor for a name only a broken star
may have brought that the base did not find, nor the submodule itself (`from x import x` reaching `x/x.py` asks it only
where the base found the name there, `_asks`), nor behind a module that may bind the name only as its code runs, by its
import's status, and held it no other way at the base (`_Names._left_open`); one a module's `__getattr__` on the way may
answer in `ambiguous`; a limit: `import pkg` and `from pkg import folder`, `pkg/__init__.py` alone removed, listed
though they run, `pkg` a namespace package (amb #1618); a name a module only passed on and binds no more, its definition
standing, is asked of that module by an import and a use alike (0.5.10): `from mid import old`, each import behind it,
`mid.old()` and a patch of `"mid.old"` are broken, `lost` `mid.py::old`, an id no definition has (`_After.stopped`,
`_After.dropped`), never a use an import of the name binds (`_After.given`); the module is asked for the part after
those that name it, by the import that binds the first (`_After._at`, `_naming`), never for a submodule no file
listed is, nor for a name an import that failed before the change was to bind (`_After.gave`), nor one Python gives
every module, `__doc__` (`model._every_module`, 0.5.10); an import of a name it may bind as its code runs since is in
`ambiguous` (`_Names.maybe`), a use of it broken all the same, a limit, as is an import where the module is a package's
`__init__.py`; limits: a name the module still imports under `TYPE_CHECKING` (`_After.typed`), a name asked of a module
an object holds that the head resolves nowhere, a patch of one that is itself a module mid.py took through a second, a
patch of `"mid.old"` once mid.py itself is gone, a name a dropped star import from outside brought, a use through a
module whose own import of the name stands and breaks (that import is the break), a bare `old()` whose own file dropped
its import or took it through a star of a module that dropped it, a name taken through a star import of the module that
dropped it, one dropped by a module that holds any star import too, one a dropped star import brought that is a module
or a name outside, `pkg.old()` with `old` removed from a module the package takes by a star, `pkg.sub.old()` once the
package imports `sub` no more, a function that shares its submodule's name once the package passes on the module alone,
a name a class body imports too, a fixture a conftest.py imports no more, and a `with` over an object whose class lost
`__enter__` or `__exit__` and defines `__getattr__` are in no list; `ambiguous` apart; `possibly_broken`, the head's
`possible_callers` of each removed definition, and each use `unresolved` in a file where a star import that runs may
bind any name (`delta._open`: from outside, from a file not read, or through a module such a star binds names in; review
round 1 of 0.4.1), its written name starting with the module's top name it lost (a star binds no attribute: `self.go()`
stays broken, review round 2 of 0.4.1; nor a function's local: a class a function made is lost by its name there only
once the head's function binds it no more, `_After._at_top`, codegraph 0.5.0); where the module it lost was looked up in
holds its own `__getattr__` (PEP 562), an import of the name from outside it goes in `ambiguous` and a use read so in
`possibly_broken`, as is a `read` of a builtin's name its module defines no more, which `mock.patch` creates
(`_After.made`), a bare name inside the module, which never asks it, still broken (`_After.asked`, review round 3 of
0.4.1). Where the class that lost a member defines a `__getattr__` or `__getattribute__` here, its own
or a base's, a use of the member on an object goes in `possibly_broken` too, and one through the class or `super()`
stays broken (`_After.answered`, 0.5.9, amb #1703; a read by what the file binds the name before the member's to,
`_After._a_class`, 0.5.10, amb #1721), but a member every object has, `super().__init__()`, a lead there too once a
class still there drops its own (`model._EVERY_OBJECT`, 0.5.10), or `type` on the class alone (`_EVERY_TYPE`). A head
record reaching a definition still there is never broken, nor a use of a member of a class the change removes (gone at
its head path too) where a class at the head defines a member of that name or the removed class had a base outside: its
own name, where read, is the break (amb
#1204), and the use is a lead where `possible_callers` holds it; where no class may hold the member, it stays broken
(review round 3 of 0.4.1), as does one written through that name
(`Workspace.make()`, review round 2 of 0.4.1), nor a function's annotation, in its body, as CPython never evaluates a
local variable's, or in its signature, which 3.14 defers (review round 3 of 0.4.1; a named limit:
`functools.singledispatch`'s `register` and a framework that reads a signature evaluate it), nor a module's own
variable's (`x: T = 1`), which raises only where the module's `__annotations__` are read, a class body's still broken
(review round 2 of 0.4.1); and a file the head lists unparsed removes nothing, nor one the base lists so adds any, at
its head path where git moved it (review round 2 of 0.4.1). Since codegraph 0.5.0 (amb #1247-#1252, #1248):
`misfits`, each head call no signed definition it may run takes (`Misfit(use, symbol, why, name)`, `delta._Fits`), why
in CPython 3.14's order and words (`too many`, `missing`, `unknown keyword`, `twice`, `positional-only`) or `abstract`
(a class created by itself, its bases all here but `abc.ABC` or its statement reading `abc.ABCMeta`, left abstract as
`ABCMeta` reads it), never a call passing `*` or `**`, a call site's several records one call (`_call_key`), with each
override a dispatching call may run a misfit only where it fits none (each signed, named by the first by id), never a
Protocol's member dispatched; bound as Python binds (a function, a static method and `__new__` never, a class method
always, another method on an object, never through its class, as the call's `Use.on` says, amb #1271), where `on` is
empty both ways, a misfit only where neither fits (a limit: one positional argument too many is missed there); a
creation drops `__init__`'s or `__new__`'s first parameter; only where the definition is what runs (`_alone`,
`_plain_headers`, `_on_metaclass`, `_super_runs`); and `missing_imports`, each head import of status `missing` the base
did not hold so, one the change breaks by removing the name left to `broken_imports`. Each what the base did not hold
so, paired as uses and imports are, a call by its arguments too (review round 1 of 0.5.0), both one to one (review
round 3 of 0.5.0: one past the base's count is the change's); `abc.ABC`, `ABCMeta` and
an abstract method's decorators read by the file's own bindings (`_Fits._origin`). A named limit: a definition
replaced from outside its module (a test's `module.f = fake`) is read as defined (the standard library's one of 66).
`Use.on` is link's (`_Uses.on`): `class` where the call's last name is looked up on a class (`C.m`, an alias, a class
method's `cls`, `__new__`'s, `__init_subclass__`'s, `__class_getitem__`'s, a `type[C]` declaration, uses.py's `CLASS_OF`
carried through `RawType`'s chain and `_Typed`'s class), `object` on an object (a plain method's receiver, `super()` in
it, a declared or made object, a value), empty elsewhere (a receiver under a decorator `_RECEIVING` does not name,
bindings that disagree) and on any record but a call reaching a definition, which `from_json` refuses; every other field
reads as before. A class defined again in one list is not settled for sign.py (extract's `again`), nor a method an
attribute its class sets on its object stands in front of (`self.handler = cb`, review round 1 of 0.5.0).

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
name, by Python's scopes (`uses._Walk._writes`, 0.5.7), a text naming one of the four beside `builtins`, or
`sys.modules`, by another name of either too, enum's `global_enum` or `_convert_`, none inside a longer name,
`FileFacts.loose`, the names its top
binds only as its code runs, a loop's, a `with`'s, a match capture's or a walrus's target and a function's or a class
body's `global`, never an exception's name, which Python deletes as its handler ends, nor one a `del` alone names
(`uses._Walk.lasting`, 0.5.8), an imported `__getattr__`, or a dunder); never where m
is a package's `__init__.py`, whose submodule a file not listed may be, or a stub, `.pyi`; never under
`TYPE_CHECKING`; `target` m's file and no `symbol`, counted by `importers` (`Import.local`), a use through it `missing`
too, a base through it unresolved. Measured against CPython 3.14: by `_binds_not` alone about 30 of the standard
library's 35 ran; review round 1 of 0.5.0 found four more shapes that run (a compiled submodule, a stub's compiled
module, a loop's target, an imported `__getattr__`), and none of the standard library, site-packages, adk-spec or
adk-review is `missing` now. A quoted `"None"` is None in `Optional[...]` and `Union[...]`, never beside a bar
(`uses.is_none`, one rule for a declared type and a pydantic field: `typing.get_type_hints` reads `Union[X, "None"]` as
`X | None`, and `X | "None"` raises TypeError). delta reads it as
reaching nothing in place of what was lost; codegraph_rag as reaching its file, its import edge saying so in words.

reach.py's `impact(base, head, changed, *, depth, budget, moved, tests, kinds) -> Impact` says what a change reaches,
from the same two graphs and the lines the change changes on each side (`Changed(base, head)`, `(first, last)` pairs by
the file's head path): adk-review's code map (codegraph 0.5.0, item 2, amb #1214/#1215), pure, outside the stored graph.
`changed`, each line's innermost definition on its own side (`innermost`), a line outside every definition its file's
module code (a variable bound again, in an `if` and its `else` or a loop, is one definition whose lines are its
first binding's, so a change to a later binding reads as the module's code: a limit, named, adk-review's question of
2026-12-23, amb #1554); the core holds no text, so a comment or a blank line reads as code, never less: a caller with the text
gives the lines of code alone (`code_lines`; every line where the text does not tokenize, one no UTF-8 holds among
them). `users`, breadth first from each changed definition and each inside one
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

`tests/golden/resolution.json` is a **contract shared with adk-review**: both tools run it. A change of what an
import, a call or a fixture request resolves to gets a golden case, not only a unit test (see
`.github/instructions/golden.instructions.md`). A case may give `config`, and the calls too, `callers` and `callees`
per definition id, each such case's `from` naming a real call; a fixture's request is a call, checked with pytest's
`--fixtures-per-test`. A case of the graph diff gives `head` (the files after a change, null for one deleted), `moved`
where a file moved, and `broken` (what `diff` gives, the lists it checks), checked against CPython or pytest at both
sides. A case may give `reads` too, per user id and name as written, each `[status, reached]`: a patch's target, checked
by patching it under CPython.

## Invariants: never break these

- No network, no runtime dependency (`dependencies = []`), no I/O but `store`'s: callers pass text, the
  configuration's too (`config`). Paths are as git lists them: relative, `/`-separated; any other path is listed
  unparsed and is no import's target.
- No source text in the graph beyond identifiers, paths and 1-based line numbers: `File.why` is the library's or the
  caller's words (a syntax error's its line and that the syntax may be newer than the running Python's,
  `extract._NEWER`, with no parentheses; a NUL character's that the text holds one, `extract._NUL`), a base that is
  no name is written `callee()` or `<expression>`, a callee that is none so too (`make().run`, `job.items[].run`), and
  a string read only where it is a dotted name (`import_module("a.b")`, `getattr(x, "m")`, a patch's target:
  `mock.patch("a.b.c")`, `patch.object(x, "m")`).
- Deterministic: the same code gives byte-identical `to_json()`, whatever the files' order or the hash seed.
- Never guess: ambiguous imports list `candidates`, which `importers` and `tests_for` count only with `candidates=True`,
  a "may" answer; a name bound two ways (a star after a definition among them), or passed on differently, or by a file
  not read or a star from outside, is unknown, and is never a package's submodule; unparsed files go in `unparsed()`, so
  every answer means "at least". Whether a name is bound two ways is asked of the imports that run alone (`_runs`);
  where it leads is followed through all of them. A limit, named: a name bound only under `TYPE_CHECKING` (an import,
  or a class defined there) is read as bound by the uses' walk, a call, a member read, a constructed object and a
  function's returned class alike, though CPython raises NameError (the patch and fixture rules, `_Uses._patcher` and
  `_Fixtures._bound`, read such an import as not run) (review round 3 of 0.5.3: round 2's guard for a returned class
  alone read a star import, or a function's `global` import, that binds the name at runtime as none; measured: a
  returned one in none of the five corpora, where round 2's guard changed no record). A use is never resolved by a name
  matched across files: what scopes, imports and `lookup` do not reach stays `unresolved` (a call kept by its name as
  written, and a read of a member the object's known class lacks, review round 2 of 0.4.1); an object's member only
  where its class is one the code declares or makes, read from the bindings that may reach the use, each giving the same
  (`uses._Flow`, codegraph 0.5.0, item 1, amb #1223-#1226): declared (`Annotated[T, ...]` as `T`, `uses._annotated`),
  constructed, each part of a tuple or list target given a display of as many parts with no star, as an assignment of
  its own (`a, b = A(), B()`, `uses._paired`, the walk and `_Flow` alike; the owner's approval of 2026-12-17), never the
  whole value's at a module's top (review round 1 of 0.5.2: `(x,) = [Repo()]` read `x` as the list), `self`, `cls`,
  `super()`, an attribute every declaration and `self.x =` of its classes agree on, a function's declared return and a
  method's on `self`, `cls` or its class by name (not on another object: a limit; `-> Self`, or the type variable of
  its `self` or `cls`, `def m(self: T) -> T`, `uses._Walk._own_type`, 0.5.6, one imported not read, nor a plain
  function's in a class body, `def field(v: T) -> T`), a module-level function's undeclared
  return where every `return` gives one class by these rules, or the class itself where it returns a class here or a
  type alias of one (`return Repo`, `link._Uses._named_value`, 0.5.3; a name outside not read, nor a variable whose
  value is one itself, `L = loads; return L`, review round 1 of 0.5.3) (`uses._Walk._undeclared`; no decorator but
  `staticmethod`, `classmethod`,
  `functools.cache`/`lru_cache`, no generator or coroutine, a name bound once; a method's not read, a limit), read with
  an explicit stack (`link._Uses._settle`), a function or a method defined several times only where each definition
  gives the class, one not read `unknown`, never silent (`uses._Walk._every_return`, 0.5.6; its `@overload` stubs, or
  the one an `if TYPE_CHECKING:` holds, 0.5.7, declare the one that runs; none where something but a definition binds
  the name too, a module's, a fixture's or, again in its class body, a method's, `make = other`), a fixture's declared value
  or, undeclared, what it returns or yields (none
  where pytest may pass a value not read: a `pytest_generate_tests` hook, a `parametrize` mark whose names are not read,
  review round 1 of 0.5.0), a module's object one constructor makes once at its top (Graphify's guards), a loop's
  element of a declared container, a
  `with`'s target by `__enter__`, a type alias bound once at a module's top as a singleton is guarded (`Alias = Repo`,
  `Dep = Annotated[Repo, ...]`, `X: TypeAlias = Repo`, `type X = Repo`, a union's as the union, an alias of an alias as
  deep as the chain goes, read with an explicit stack, `_aliased`, 0.5.3), where it annotates, here or through an
  import, and, where the alias is the class itself, its call's object and `Alias.m` the class's, the call itself a
  `read` of the alias's variable beside the call of the class, as `Repo()` records it (`_Uses._made`, 0.5.3: `callers`
  of the class list it; so is a call of a variable whose value is one class itself, `K = kind()`, review round 1 of
  0.5.3), a read of a member every class holds on the class itself no use (`_EVERY_TYPE`; a limit, named: a class all of
  whose classes up its method order but `object` declare `__slots__` naming neither gives objects with no `__dict__` or
  `__weakref__` and is itself without `__weakref__` (CPython 3.14: AttributeError), and their reads are no use all the
  same (review round 3 of 0.5.3, measured: round 2's change touched no record of the corpora)) (a `type` statement, a
  union, `Optional`: none Python calls, their call reaching the variable; uses.py's `ALIASED`, `link._Uses._aliased`;
  limits: an alias of an alias's or a variable's value's member is not read, `naming`; a member the class lacks, read
  directly (`Repo.missing`), is one `read` of `Repo`, the member dropped, where read through an alias or a returned
  class (`Alias.missing`, `kind().missing`) it is `unresolved`, though CPython raises AttributeError for both (review
  round 3 of 0.5.3, `Alias.missing` older than 0.5.3, `kind().missing` new in it, as 0.5.2 gave it no record); an alias
  of a name outside read as the name, a call through it as the direct call, `external`; a class over an alias base,
  `class Sub(Alias)`, reads it as a base outside, `Inherit` kept, measured for 0.5.3: 19 classes in the standard
  library, none in site-packages, adk-spec, adk-review or codegraph); where each binding
  gives a declared class but not one, `ambiguous` between each class's member as `lookup` gives it, their definition ids
  its `candidates` (an ambiguous import's are files), dispatching to each candidate's overrides where a subclass's
  object may be one's, `local` where they are one, a class lacking the member adding none (amb #1234/#1240; limits: a
  candidate set holds this project's classes alone, and a member past an attribute of each class is untyped); a declared
  union of classes, a parameter's or a function's annotated variable's (`bill: Billing | Card`), read as its classes
  bound on branches apart are (`uses._union`, `_spread`; 0.5.1, amb #1294; one naming `Self` or `Any` of no class; a
  parameter's in which `uses` settles no class, as an undeclared parameter, by a fixture's value too; a patch of a
  member no class of the object defines kept `unresolved`, as on one class's object; limits: a declared return's, an
  attribute's, a module variable's or a container element's union (a union alias's in a return or an attribute too, one
  a container's element names read), `type[A] | type[B]`, of no class, and a test's parameter whose union names a
  `TypeVar` or a variable here takes no fixture's value; a class lacking the member but defining `__getattr__` or
  `__getattribute__` here leaves the object of no class, for a call and a patch alike, and a patch of it no use (never
  where the value is the class itself; a subclass defining it not weighed, a limit); `x: A | B = A()` holds an `A`, as
  `x: A = A()` does); a member of
  an object of a type of Python's own (a literal or display, a builtin
  type declared or made, a builtin function's documented own result, `re.compile`'s and `re.match`'s, a declared builtin
  return, such an attribute or module name) is no use, never `external`, unless the object may be a subclass's and a
  class here below the type defines the member called: the call then stays unresolved (amb #1258), a test file's such
  class only where a way leads its object to the call (`link._settled`, by `model._Ways`); any other builtin function's
  result (`next`, `getattr`, `type(o)`) is of no class known, its member's call kept; never a logger, a `Mapping`, an
  `Iterable` or a `Sequence`; a value of no class read here gives none; never a call or a type past a class
  (`Model.model_validate()`'s result); a name bound once to `import_module` of a literal is the module it names, read on
  as an import's binding (amb #1176), and so is a call of such a call's result where an import binds the callee and the
  file's imports make it `importlib.import_module` (`link._Uses._member`), and a module function's `return` of it where
  the module's top binds the callee (`uses._Walk._imported`): a method or a function here of the name is no importlib's
  (review round 1 of 0.5.2; a name bound to it reads the callee by its last name alone, a limit); any other
  `importlib.import_module` result is of no class known, never outside (`link._UNTYPED`, the owner's approval of
  2026-12-17), and so is a value declared the standard library's `types.ModuleType` (`link._DECLARED_UNTYPED`, from
  `uses.MODULE_TYPE`, the read-only audit of 2026-12-23, P2; a constructor's `ModuleType("m")` outside, a class here
  so named that class; a type alias of it, `Mod = ModuleType` or `type TS = ModuleType`, alike, `link._module_type`,
  review round 1 of 0.5.5),
  but a module-level function or fixture declared `-> ModuleType` is read as an undeclared one where every return
  names one module (`uses.MODULE_RETURN`, kept for every such function declared by a name, as uses.py knows no
  alias), and a test's or a fixture's parameter declared so takes the requested fixture's value (`_Uses._requested`;
  `uses._Walk._declared_request` keeps every request declared by a name, read as a declared local's where no
  `ModuleType`); what `typing.cast`, `copy.copy`, `copy.deepcopy` and `dataclasses.replace` return is the argument's class
  (`cast`'s declared type), and `with contextlib.closing(x) as y` binds `x`, as does `with y as z` over a name bound
  once to `closing(x)` (review round 1 of 0.5.2), by the callee's dotted name as the file imports it (`uses.PASSING`,
  uses.py's `RawType.via`), none where a class here may give another (`__copy__`, `__reduce_ex__`, ...) or the argument
  is not read, never outside. A call past a function, a variable, a method or a class whose rest no class here
  defines reads it and calls what no graph resolves, the signal taken where the walk stops with parts left, never by
  names compared. A patch is one only where its callee is: `patch` bound by a helper here, a local `mock.py`, two
  imports that differ or beside a star that may bind it, and `monkeypatch` or `mocker` a fixture here answers, patch
  nothing.
- Ranking, weighing and what to read belong to the callers: the queries stay plain lookups.
- Thread-safe parsing: the warnings filter keyed to `<codegraph>` put first at every parse, a file's and a string
  annotation's alike, by one helper (`uses.quiet_parse`), as `facts_of` reads a tree its caller parsed (the read-only
  audit of 2026-12-23). No recursion over input: statements and expressions are walked with explicit stacks (extract.py,
  uses.py; `_Flow` a function's blocks, a loop's body once, a loop's or a `with`'s target more than `uses._REACHING`
  bindings reach being of no class, as is any name so bound two ways, 0.5.7), a declared type and a callee unwound with loops, and a
  `sys.path` edit's folder one step at a time (syspath.py); what a call that may return its argument gives reads one
  call, never one inside another, asked of the argument's bindings before any is read (`uses._Walk._argument_class`),
  and a module's fixtures are read through its star imports with a stack of generators (`link._Fixtures._bound`): each
  read by recursion raised RecursionError and lost the whole graph (the read-only audit of 2026-12-23); each module's
  fixtures read whole are kept, so a lattice of star imports reads each module once (review round 1 of 0.5.4; a limit,
  named: a lattice a star-import cycle runs through is still read on every way). A
  `RecursionError` or `MemoryError` from the parse, or from any reading after it (`facts_of`), lists the file
  unparsed, so one file is lost, never the graph. The uses' walk makes few objects the garbage collector counts (its
  stack four lists, each load one tuple), as its collections scan the whole tree, and breaks its own reference cycles
  as it ends (`_release`).

## codegraph_rag: its own invariants

- It reads the workspace's repositories and never writes them (files as git lists them, git with no optional lock,
  `core.fsmonitor` off, no transport (`protocol.allow=never`: a partial clone's lazy fetch ran the repository's own
  `core.sshCommand`) and never as `git status`, `git log` never checking a signature, as a repository's
  `log.showSignature` runs its own `gpg.program`, no revision read as an option nor holding a character an answer
  cannot print, a lone surrogate among them (`discover._revision`), and `impact`'s commit refused, quoted
  (`query._commit_asked`), no link followed, nor a folder
  on a file's way that leads out of the repository (`discover._Tree`), and a file opened as `codegraph.store` opens a
  graph, never waiting, read only where it is a regular one (`discover._text`: a named pipe hung the open; both the
  read-only audit of 2026-12-23, P2; a socket, which opening refuses, no regular file too, `discover._UNOPENED`);
  a diff read by git's
  plumbing, `diff-index` and `diff-tree`, never `git diff`, which rewrote the index, with every filter driver turned
  off, no submodule asked, no missing blob fetched (`protocol.allow=never`) and no program a diff driver names, each
  probed in `tests/rag/test_diff.py`; a pinned commit's files, for `bump`, by `ls-tree` and one `cat-file --batch` with
  the same guards, `discover.read_at`, probed in `tests/rag/test_bump.py`); it writes only
  `<workspace>/.codegraph/rag.*.json`, by `codegraph.store`'s rules,
  and a cache an open reads past what a reader takes (`LOAD_MAX_BYTES`), built again at every open, is a `cache` finding
  (`cache.past_cap`), as is one that could not be written, at `.codegraph` (`cache.unwritten`; one no open builds,
  `cache.ASKED`, said built again when asked, and none once a later save of it is written; said by an open that keeps
  the held workspace too, in a copy, `workspace._restated`, and by the command line on stderr after the answer where
  its question could not write one, `workspace.unwritten_since`). All its I/O is in
  `discover.py` and `cache.py` (`records.py` starts its pool's interpreters); a
  second working tree of a repository is skipped, and a child folder that may not be searched for `.git`, or a
  repository git lists no Python file in (`discover.NO_PYTHON`) or none but those named so an answer cannot print them
  (`discover.UNPRINTED`), is a `skipped` finding; a workspace or a manifest that cannot be read, or a manifest not
  UTF-8, is a `ValueError` naming it (exit 2, a tool error saying why), as is a workspace folder that holds `.git` and
  no repository, refused by discovery with its parent named and each folder left out below it
  (`discover.ItselfARepositoryError`: the API too, and the MCP server does not start on it; review round 2 of 0.5.4:
  refused only where none was left out, a repository holding a chmod 000 `pgdata/` was a workspace), unless it holds
  a workspace manifest and left one out, a workspace whose findings say why (review round 1 of 0.5.4), and a
  workspace of no repository says why in one wording (`render.none_read`), the command line advising
  `-C` only where no finding says what was left out; a TOML text nested too deep or too large for `tomllib` does
  not parse either (a manifest so is that `ValueError`, a repository's pyproject.toml or uv.lock reads as none through
  codegraph's `config._toml`; the read-only audit of 2026-12-23). Markdown files are read too, by the same
  rules, for `docs.py` alone, under a label of their own: a document edited alone is linked again, and nothing else is
  built again. A name an answer cannot print as it is
  (`model.CONTROL`: a control character, a line or paragraph separator, a bidi control, or a name that is not UTF-8), a
  file's or a child folder's, is never read, and is said escaped, and a manifest entry's is never taken
  (`discover._entry_name`): a folder in a `skipped` finding, a folder an entry carves out of another escaped in its own,
  a repository's files in one `unparsed` finding (at a pin's commit, its Python files alone, said at the commit), which
  every answer about it is at least of; a pin's rev, folder or
  group, a distribution's name and a path git's diff names are printed escaped (`model.escaped`). Printed raw, a file
  named `a\nfake_finding.py` forged a line of an answer (an outside report on 0.4.1), and one not UTF-8 stopped the MCP
  server (probed).
- A file is parsed once, and only where its text changed (`records.py`), by codegraph's own parse (`extract._parsed`, a
  notebook's IPython lines set aside as `build` sets them, 0.5.0): one record of facts and words per file, kept in
  `rag.<repo>.files.json` by path and text hash under `VERSION`, Python's version and the hash of `records.MAKERS`'
  source (a module the record's code imports goes there), checked field by field at each read; a repository is always
  linked whole; a consumer's build with its dependencies (`link.closure`, its paths prefixed, so no record serves it)
  extracts each file once an open for every consumer, its facts held in memory alone (`Workspace.facts`, by path and
  text, no cache file) for the next open (`previous`), so a server's links built again extract only the files whose
  text changed, the first build in a process every file, a file gone or changed held no more (the read-only audit of
  2026-12-23, P2, measured: a re-open after one edit in adk_review 1.40 s from 2.87 s, 27 MiB held for 326 files), and
  `bump` starting from a copy of them (the simplify pass of 0.5.5, measured: adk_review's 1.28-1.39 s from
  2.37-2.66 s); its graph and words, and a consumer's links, under the labels, `VERSION` and a hash of the code that
  makes each (`cache.MADE_BY`), so a cache older code of the same version made is built again. Many records are made on
  a pool of interpreters (`InterpreterPoolExecutor`, one per 1 MB up to the CPUs), else here: below two workers or 20
  files, and where the pool cannot start or breaks. A worker imports `records` alone, never the main module, and prints
  nothing (the MCP server's stdout).
- Each repository's own graph is built as it is, never under its name (a golden case answers otherwise under a
  prefix), every file of codegraph's configuration names (`config.NAMES`) git lists, at any depth, passed as `config`
  and held in its label, so an edit to one builds it again; what crosses repositories comes from one more build of a
  consumer with its dependencies' library files, their package roots `installed` on its path.
- What a pin's next bump breaks (`query.bump`, the read-only audit of 2026-12-23): that one build (`link.closure`) made
  twice, with the dependency's library at the pinned commit from git's objects (`discover.read_at`, its exports read
  there, the manifest's rules as at the open, `Workspace.members`) and as read now (`Workspace.unread`), uncommitted
  work included, each file's facts extracted once a bump (`link.closure`'s `kept`);
  codegraph's `diff` of the two gives the answer, never a rule of this package's: its records on the consumer's files
  (`Break`), broken uses and imports, misfits and missing imports, and apart, as leads, `ambiguous` and
  `possibly_broken`. A pin whose library at its commit is the one read now has nothing to check, and builds nothing; a
  commit the clone lacks, a pin by a folder, an index or a URL, and one of a workspace made by hand, is `not checked`,
  said, never guessed. At least: the files the builds could not parse, now and at the pin, those at the pin never read
  for their names, said at its commit, and the consumer's and each checked dependency's findings of `query.FOLLOWED`'s
  kinds (review round 1 of 0.5.4). No cache file (measured: 2.3 s and 3.8 s a check on adk-spec and adk-review).
- Never guess: two repositories that answer stay ambiguous; an undeclared import is a finding, never a link; a
  repository's imports read as outside that a file of its own would answer (`Graph.off_path`), but those a link follows,
  are one `off_path` finding a repository, a lead every answer that follows imports is at least of (`query.FOLLOWED`),
  never a link; a test crosses by import, never by name; a change reaches a git pin only once the pin's commit holds it;
  a requirement names a repository by its distribution's name now or, pinned by git, by one it had: the repository that
  holds the commit and whose pyproject.toml declared that name there, as git says (`workspace._former`; 0.4.1's rename
  to `codegraph-ast` dropped adk-spec's pin), never by a folder's name or a remote's URL, and none where two did, said;
  an id that names nothing exactly is refused with what it may be, never taken (read without whitespace around it; a
  name its file does not define with the file's closest names, ignoring case, then the name's definitions elsewhere,
  and a bare name with the workspace's closest at `query.CLOSE`: `query._not_defined`, `_near`; a name in a file not
  parsed said not known, with why); a
  document's code span, or link to a
  Python file, links to its own repository's code only where it names exactly one definition or file, with Graphify's
  guards for prose words (`docs.py`). What is read from text or from history is listed apart, never among the graph's
  files or tests: the tests naming a changed module in a string (`RepoImpact.mentioned`), the documents naming the
  changed code (`docs`) and the files that usually change with it (`changed_with`). Of the shortest chains of imports,
  `path` takes the one with the fewest ambiguous steps (an outside report on 0.4.1: it took one through an import two
  files answer over a clear one as short).
- Calls and uses across repositories (`calls.py`): a consumer's use its own graph found outside or resolved nowhere,
  that its build with its dependencies resolves into another repository, is kept as codegraph's `Use` under workspace
  ids, in `rag.<consumer>.links.json` beside the links, read back field by field and by `link.may_keep`, the shapes
  `_crossing_uses` keeps, its unresolved calls among them, and linked again where a link or a use names a repository
  but the consumer and those it depends on (`workspace._named_in`); its own graph's answer stands, and two
  repositories that answer stay ambiguous; a call its own graph found outside that the build resolves nowhere (past what
  it reaches there) replaces the consumer's as that unresolved call. Inside a repository, who may run or use a
  definition is what `uses_of` gives, each record saying how, never a reading of this package's; only what crosses is
  read here (overrides and a class call's `__init__` across repositories, an override in a test file only where
  codegraph's `model._Ways` meets, read through the links: `calls._ways`, 0.5.0). A call no graph resolves
  (`self.writer.run()` among them) is never an edge nor a caller: counted in what an answer is at least of, and, named
  like the asked definition by codegraph's rule (`model._written_as`), listed apart as a `PossibleCall`; a use that
  reads it as a value (a patch's target among them, which no record marks: "read as a value, not called (passed on, kept,
  compared or patched)", review round 2 of 0.4.1) is listed apart from its callers (`Callers.values`), never a caller;
  where the tests are left out and only they call it, that is said (`Callers.test_callers`, the read-only audit of
  2026-12-23, P2); the read half of a call written past it (`f.cache_clear()`, its call resolved nowhere or outside, or `Made()` of a type alias,
  its call reaching another definition, review round 1 of 0.5.3) is none (`query._called_past`, review round 1 of
  0.4.1), but the read beside a call that reaches it, `f(f)`'s, in its graph or through the links, is a value (review
  round 2 of 0.4.1); a limit, named: an alias also passed as a value on the line of a call through it
  (`register(Alias, Alias())`) is one record with the call's read, so no value either (review round 2 of 0.5.3,
  measured for 0.5.3: none in the standard library, site-packages, adk-spec, adk-review or codegraph, by a text scan of
  each line holding a call through a variable that reaches a class). `callees` reads the same uses down (`calls.down`),
  a class
  call's `__init__` and a dispatching call's overrides among them; a dispatching step of a chain (`callers`, `callees`,
  `impact` by definition) says how many overrides may run instead, none where none may (`CountedStep.instead`, counted
  once as the answer is built, `UseIndex.counted`, a test file's override by codegraph's `reach.dispatched`, as
  `query._overridden` reads it: one rule, the simplify pass of 0.5.5); a folder's or a repository's collected tests read
  only with `tests`, a file or a definition asked by name always (`query._read`, review round 1 of 0.4.1). `impact`
  given definitions adds the answer by definition beside the answer by file, which stays as it was: narrower, and never
  in its place, as replayed on history (`query._by_definition`), and apart each method that overrides a changed one
  (`query._overridden`: `UseIndex.overrides`, a test file's only where codegraph's `_Ways` let a dispatching call meet
  it), a lead never a user. The walk (`calls.walk`), the records it makes (`Ref`, `UseStep`) and `impact_of_diff`'s
  mapping (`code_lines`, `innermost`, `within`) are codegraph's (`codegraph.reach`, which its `impact` reads), never a
  copy (`tests/rag/test_boundaries.py`; codegraph 0.5.0, item 2).
- Every answer says what it is at least of, first, after its counts (`render.py`). Each list of an answer in text is cut
  on its own (`render.Page`: `limit` lines from `offset`; unasked, fewer where the whole answer would not fit, said
  after its first line where a list was cut so, `render.fitted`), the rest counted with how to ask for it, so no list pushes
  another out before `bounded`'s last cut; the at-least list, and a diff's files not followed, from 0 again where the
  offset passes its end, so every page says them (`render._kept`); a chain is one step a line, nearest first, whole
  where `detailed`; `impact` gives the changed repository first, then the soonest reached, and every repository's tests
  to run before any long list, each repository's under its reach (the read-only audit of 2026-12-23, P2); JSON holds
  every record. The command line refuses what the MCP schema refuses, exit 2
  (`cli._between`; a group one of `query.GROUP_NAMES`, `--group`'s choices and the schema's enum), and the API a limit,
  a budget or a depth below 1 (`model.at_least_one`).
- Asked on several threads at once (each MCP tool runs on a worker thread; Claude Code sends read-only tools in
  parallel): one open at a time (`workspace.Opener`), a call that comes meanwhile sharing the next one, given the
  newest workspace as `previous`, so an answer is never older than the call and nothing is built twice, an open's
  error raised in each call that waited as a copy of its own, the error its cause (review round 3 of 0.4.1); a lazy
  index of `Workspace`, `Clones` or `UseIndex` is a `Once` (`once.py`), never a `cached_property`, which lets each
  thread make its own (the audit of 0.4.0: six first calls at once, 10.6-10.9 s and 1.3 GB on nine repositories, now
  3.6-3.8 s and 0.57 GB). Every tool answers in text alone (`mcp_server._TextServer`, structured output off); a folder
  is taken as a string or any path-like (`Workspace.open`, `Opener`).
- Standard library and codegraph alone, but `mcp_server.py`, the extra (`mcp` at the version the three share). The
  console script `codegraph-mcp` is `cli.serve`, which imports the server only to serve, so where the extra is not
  installed it says how to install it, exit 2 (the read-only audit of 2026-12-23, P2), a dependency of its modules
  missing too, and an import of codegraph's or codegraph_rag's own raised as it is (`cli._OURS`, review round 2 of
  0.5.5).
- Its ranking is measured with `.github/skills/rag-benchmark`: a change to it lands only where its interval is above
  zero on the kind of question it aims at, with no loss beyond its interval on the others (a defect fix the benchmark
  never reaches, with no loss, as the owner allowed on 2026-12-08); embeddings only with 5 points of recall@10 on
  questions with the code words taken out. A document's words never enter the index (tried for 0.4.0: 0.047 of MRR
  lost). `context` gives each line once: a definition whose lines shown overlap one given from its file is skipped,
  never counted as left out (an outside report on 0.4.1: a method and then its class gave lines 2-3 twice).
- One repository's search is the workspace's (`repository.py`, adk-spec's ask, amb #1316, items 1 and 4): `indexed`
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
  code's source cannot be read; the caller keeps the JSON, in JSON's own shape, which reads back kept in memory or
  pickled too, and whose edit changes nothing else (review round 1 of 0.5.2). The package's `__init__` imports its names
  at their first use (PEP 562), so `import codegraph_rag.repository`, and each interpreter of the records' pool, loads
  none of the workspace's queries; its three lists (the imports a type checker reads, `__all__`, `_FROM`) are held alike
  by the same test.
- Copies are leads with scores, never links (`clones.py`: `duplicates`, `duplicate_groups`, `similar`). Its cache,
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

`SCHEMA` (model.py) changes with the JSON's shape. `VERSION` (model.py) changes whenever extraction or linking gives
different facts, and with each release of `codegraph_rag` (it is the distribution's version too, `codegraph-ast`'s);
`pyproject.toml`'s `version` holds the same string (a test checks the two agree); run `uv lock` after changing it,
or CI's `uv sync --locked` fails. `Graph.from_json` refuses a graph whose records do not hold
together as `link` makes them (`_as_written`): a new rule a record follows goes there too. It reads each field's
annotation as written through `annotationlib` (`_shape`), so model.py reads a graph alike with or without its
`from __future__ import annotations` (the read-only audit of 2026-12-23).

## Before a branch merges into main

The owner's rule, as CLAUDE.md states it: (1) one pass of `.github/skills/simplify` over the branch's diff, applying
what holds up; (2) a review round with `.github/skills/code-review`, which holds the rounds (the rule word for word, in
a part shared with adk-spec and adk-review and changed in the three together); (3) every finding validated
before it is fixed, by a probe or a test that fails first, and one that does not reproduce reported, never fixed; (4)
every valid finding fixed by the smallest sound fix, or, where the fix is large and the case rare, a sentence in the
guide naming the limit, and each declined finding named with its reason, the same defect looked for elsewhere in the
branch's change and every case that reproduces fixed at once, a fix that changes what the code accepts or finds checked
by running the code before it and after it over the same inputs, made-up ones among them, each difference explained,
and, where two rounds in a row find a major in the same place, a simpler design, the code taken out or the limit named
before another patch, made only where none of these fits, saying why; (5) every round with `--include-nits
--include-pre-existing`, as the command leaves those findings out, from the commit the last review round ran on, a
finding's severity by this repository's own definition, the first round at `xhigh` and any later
one at `high`: a second round only if the first found a major (a real defect at major severity or above), a third only
if the second found two or more, a fourth and then a fifth only if the round before found a major the previous round's
own fixes caused, code review alone over those fixes at `high`, never a sixth; (6) lint, the type check and the full
suite, then commit, push `develop` and wait for CI on all platforms (CI runs on each push to `develop` and each pull
request into `develop` or `main`, never on a push to `main`, the owner's choices of 2026-12-18 and 2026-12-22); merge
only when every workflow run on that commit passed, by that commit (`git push origin <sha>:main`, never `develop:main`:
`.github/skills/release`), then delete the branch
and its worktree. Steps 1–5 are skipped for a version-number bump, a very small change or a docs-only change, which the
agent decides and says why; steps 6 and 7 always apply. `main` is production and `develop` gathers the work: each
approved task on its own feature branch from `develop`, joining it with no gate or CI run of its own, both run once on
`develop`; steps 1–5 run once over `develop` before it merges into `main`, never once a task, and never while any
feature or request the owner asked for is still in progress, unless the owner clearly approves or asks to deploy what
`develop` holds now; a simplify pass or review already running stops for a change request only if it has just started,
the owner told, else it keeps running while the agent asks the owner whether to stop it, saying how long it has run, how
far it has got, what stopping would lose and what it recommends; every approved task, done or in progress, releases
together: a task approved while `develop` is open joins it and a release in flight waits for it, and the release waits
for each approved task still in progress or unable to join yet unless the owner explicitly approves releasing the rest
apart, the agent asking and saying why; a task not approved yet stays on its branch. A fix that cannot wait branches
from `main`, with the owner's word, under the same steps: its CI runs through a pull request into `main`, `main`
fast-forwards to the commit that pull request passed, and `develop` then takes it in. (7) Once `main` holds the work, each merged feature branch is
deleted here and on origin, with its worktree and the temporary files the work made, then the clean state is checked:
`main` and `develop` match `origin` and nothing the work made is left; any other branch, worktree or stash is reported,
never deleted; `develop` stays. The simplest design that does what was asked comes first; a harder one is named as an
option, never built unasked.

## How a change is made here

A finding is reproduced before it is fixed; Python's own behaviour is checked against CPython, and pytest's fixtures
against its `--fixtures-per-test`; the new test fails on the commit before; the graphs of real code (the stdlib, the
venv, adk-spec, adk-review) are compared before and after, and every changed record is explained. The skills in
`.github/skills/` hold each step.

Docstrings and comments say *why*, and cite the review or the measurement behind a rule. Commit subjects start
`codegraph:` or `ci:`; the body gives the rationale and where it came from. A change to a path
`docs/project-records/tools/gate-paths.txt` lists carries a `Decision:` line, with `Rejected:` where an
option was turned down, or `Docs-Impact: none, <reason>` where no choice was made: in the commit message on a push, in
a pull request's description; `project-records.yml` checks it on each push to `develop` and each pull request, beside
the records themselves (`AGENTS.md`); a decision record changed while still `proposed` fails it. Actions in workflows
are pinned by commit
SHA with the tag in a comment, under `permissions: contents: read` and `persist-credentials: false`; uv at a release
the pinned setup-uv holds a checksum for. Python, uv, the cooldown and every shared tool or package stay at one
version in codegraph, adk-spec and adk-review, moved in all three together. The code uses
Python 3.14 syntax such as `except A, B:` (PEP 758): it is valid. No static number that describes the current state (a
count of tests, cases, files or lines, a run time) goes in a comment, a docstring or a doc where the text works without
it; name the thing, or the constant or command that gives it; a measured result that explains a rule stays.

## Project records

`AGENTS.md` says when to read and write the records in `docs/project-records/`. When you review a pull request, report these two problems:

- A change that breaks a hard rule, or goes against an accepted decision, in `docs/project-records/`.
- A choice between real alternatives that has no decision record and no `Decision:` line.
