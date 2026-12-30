# codegraph

A deterministic graph of Python repositories, built from their files' text with the standard library's `ast` and no
other dependency, and the questions it answers across them: who calls a definition and what it calls; what a change
affects, by file, by definition or read from git's diff, in its own repository and in each one that depends on it, with
whether each consumer's pin holds it yet; what the next bump of a consumer's git pin breaks in its code; every
connection of a file, a definition, a folder or a repository; which code is copied or alike; and where the code a
question names is, as search hits or as snippets to hand a model. Every answer
says what it is "at least" of: what it could not resolve is counted, never guessed. It reads the repositories and never
writes them. Ask from Claude Code or another MCP client, from a terminal, or from Python.

## Install

Python 3.14. The distribution is `codegraph-ast`, installed from git: PyPI's `codegraph` is another author's project.
The import names stay `codegraph` and `codegraph_rag`. The extra `[mcp]` adds the MCP server; the library and the
command line need nothing more.

```bash
pip install "codegraph-ast[mcp] @ git+https://github.com/emrecdr/codegraph"         # in a Python 3.14 environment
uv add "codegraph-ast[mcp] @ git+https://github.com/emrecdr/codegraph"              # in a project on Python 3.14
# the commands, on PATH:
uv tool install --python 3.14 --exclude-newer P10D "codegraph-ast[mcp] @ git+https://github.com/emrecdr/codegraph"
```

`--exclude-newer P10D` takes no package younger than ten days, the wait this repository's own lock keeps:
`uv tool install` and `uvx` read no lock.

To pin a commit, end the URL with `@<sha>`. Two commands come with it: `codegraph-rag`, the command line (the same as
`python -m codegraph_rag`), and `codegraph-mcp`, the MCP server (`python -m codegraph_rag.mcp_server`), which, installed
without the extra or a module it needs, says how to install it and exits 2. `uvx` runs either with nothing installed:

```bash
uvx --python 3.14 --exclude-newer P10D --from "codegraph-ast[mcp] @ git+https://github.com/emrecdr/codegraph" \
  codegraph-rag -C ~/work repos
```

## MCP setup for Claude Code

```bash
claude mcp add --scope user codegraph -- codegraph-mcp --root ~/work
```

`--root` is the folder that holds the repositories, and the server answers for it alone. `--scope user` adds the server
to every project; leave it out to add it to the current one only. With nothing installed, `uvx` fetches it:

```bash
claude mcp add --scope user codegraph -- \
  uvx --python 3.14 --exclude-newer P10D --from "codegraph-ast[mcp] @ git+https://github.com/emrecdr/codegraph" \
  codegraph-mcp --root ~/work
```

In JSON, as a project's `.mcp.json` or another client's configuration holds it, with `codegraph-mcp` on PATH and the
root as a full path:

```json
{
  "mcpServers": {
    "codegraph": {"command": "codegraph-mcp", "args": ["--root", "/path/to/work"]}
  }
}
```

## Five questions from a terminal

Run in a folder of git repositories, here `~/work`, which holds a clone of codegraph and one of task-service, a FastAPI
service of 129 Python files. The output is real, its long lines cut with "…".

```console
$ cd ~/work
$ codegraph-rag repos
2 repositories in …/work:
- codegraph at 0bdd2f63e5bc (codegraph-ast): exports codegraph, codegraph_rag
- task-service at 8c14f4e1ffa1 (task-service): exports app

Dependencies between them:
- none declared

0 links cross repositories; 0 findings.
```

Who calls `link`, and who calls those, nearest first, each with the call that makes it a caller:

```console
$ codegraph-rag callers codegraph/src/codegraph/link.py::link --transitive
Who calls codegraph/src/codegraph/link.py::link, a definition (…): 14 caller(s), 0 possible, 0 read as a value

callers, nearest first:
  codegraph/src/codegraph/build.py::build, 1 call away: line 55 -> codegraph/src/codegraph/link.py::link (as link)
  …
  codegraph/src/codegraph_rag/link.py::consumer_links, 2 calls away: line 86 -> …/build.py::build (as build)
  …
  codegraph/src/codegraph_rag/workspace.py::_built, 3 calls away: line 360 -> …/workspace.py::_linked (as _linked)
  …
  codegraph/src/codegraph_rag/__main__.py, 6 calls away: line 5 -> …/cli.py::main (as main)
```

What `build` calls; a call that resolves to no definition is counted in what the answer is at least of:

```console
$ codegraph-rag callees codegraph/src/codegraph/build.py::build
What codegraph/src/codegraph/build.py::build, a definition, calls (directly, tests left out): 4 callee(s)

At least: what this answer could not follow
- …/build.py::build: 1 call(s) in its code resolve to no definition, e.g. …/build.py:53 withheld.items: it may call more

callees, nearest first:
  codegraph/src/codegraph/build.py::_withheld, 1 call away: codegraph/src/codegraph/build.py:53 build (as _withheld)
  codegraph/src/codegraph/config.py::declared, 1 call away: codegraph/src/codegraph/build.py:54 build (as declared)
  codegraph/src/codegraph/extract.py::extract, 1 call away: codegraph/src/codegraph/build.py:51 build (as extract)
  codegraph/src/codegraph/link.py::link, 1 call away: codegraph/src/codegraph/build.py:55 build (as link)
```

What a change affects, read from git's diff, here after one line of `ensure_utc` was edited and not committed: the
definitions its lines touch, the tests to run, what may run the changed code, and the documents that name it:

```console
$ codegraph-rag impact task-service --diff
The diff of task-service: the working tree against 8c14f4e1ffa1, 1 file(s) changed.

By definition:
  task-service/app/core/datetime_utils.py::ensure_utc

A change to task-service/app/core/datetime_utils.py:
Changed definitions: task-service/app/core/datetime_utils.py::ensure_utc

task-service: changed (…); 8 file(s), 20 test(s), 2 document(s) naming it; by definition: 26 definition(s), …

Tests to run (by file: each test that reaches a changed file, by its imports or by its name):
  task-service (changed):
    task-service/tests/contract/test_workflow_repository_interface.py
    task-service/tests/e2e/test_schemathesis.py
    …

task-service:
  by definition, what may run or use a changed one (calls; the files to check are by file):
    …/datetime_utils.py::iso_z, 1 use away: line 16 -> …/datetime_utils.py::ensure_utc (as ensure_utc)
    …
    task-service/app/main.py::app, 5 uses away: line 114 -> task-service/app/main.py::create_app (as create_app)
    …
  documents that name a changed definition or file (check them):
    task-service/README.md:84
    task-service/docs/TIS.md:386
```

Every connection of a file, here two kinds of them:

```console
$ codegraph-rag connections task-service/app/core/datetime_utils.py --group "imported by" --group "called by"
Connections of task-service/app/core/datetime_utils.py, a file:
  imported by: 5
  called by: 3

At least: what this answer could not follow
- task-service/app/core/datetime_utils.py: 1 call(s) in its code resolve to no definition, e.g. …

imported by:
  task-service/app/core/diagnose.py:30, takes iso_z
  task-service/app/services/tags/application/dto.py:6, takes IsoUtcDatetime
  task-service/app/services/tasks/application/dto.py:7, takes IsoUtcDatetime
  task-service/app/services/workflows/application/dto.py:5, takes IsoUtcDatetime
  task-service/app/services/workflows/infrastructure/repository.py:9, takes ensure_utc

called by:
  task-service/app/core/diagnose.py:111 diagnose -> iso_z, as iso_z
  task-service/…/repository.py:65 SQLModelWorkflowRepository.get_active -> ensure_utc, as ensure_utc
  task-service/…/repository.py:85 SQLModelWorkflowRepository.replace_active -> ensure_utc, as ensure_utc
```

The other questions are `dependents`, `bump`, `path`, `find`, `context`, `duplicates`, `duplicate-groups`, `similar` and
`findings`; `codegraph-rag --help` lists them, `codegraph-rag <command> --help` says what each answers, and `--json`
answers any of them as records (`-C`, `--json` and `--no-cache` go before the command or after it). `path` gives the
shortest chain of imports, of those the one with the fewest steps that may go to another file.

## Workspace, cache and exit codes

- **The workspace** is the folder given with `-C` (the server's `--root`); else, run inside a repository, the folder
  that holds it, so the repository and its siblings; else the current folder. Each child folder that is a git
  repository is one of its repositories, and a `codegraph-workspace.toml` there may name others. A folder given that
  is itself a git repository, holding none, is refused, its parent named and never taken in its place, with each
  folder it left out below it: the command exits 2, the server does not start, saying why on stderr, and
  `Workspace.open` raises the same `ValueError`. Where it holds a `codegraph-workspace.toml` and left repositories
  out (excluded by the manifest, for instance), it is a workspace, and its findings say each.
- **The cache** is `<workspace>/.codegraph/`: JSON files written whole or not at all, in a folder git ignores, and one
  that cannot be read is built again. Measured for 0.4.1, for the two repositories above (192 Python files) it held
  9.1 MB, 9.4 MB once history and copies were asked for; the first run took 0.64 s and each later one 0.20 s. For
  0.4.0, twelve repositories of about 3,950 Python files measured 113 MB, 7.9 s on the first run and 2.3 s after.
  `--no-cache` reads and builds everything again and writes nothing.
- **Exit codes**: 0, an answer; 1, no answer (`path` found no chain of imports); 2, a question asked wrongly (an option
  out of its range, an id or a repository the workspace does not hold, a `codegraph-workspace.toml` that does not
  parse, a workspace that is itself a repository), with the reason on stderr.

## Licence

Apache-2.0: see [LICENSE](LICENSE).

---

The rest of this page is the reference: [the library](#the-library-codegraph),
[how names resolve](#resolution-rules) and [codegraph_rag](#several-repositories-at-once-codegraph_rag).

## The library: codegraph

A small, deterministic graph of a Python repository's code, built from the files' text with the standard library's
`ast`: no network, no dependency, and no I/O but `store`'s. It holds no source text beyond identifiers, paths and
line numbers (1-based).

```python
from codegraph import build

files = {
    "pkg/__init__.py": "",
    "pkg/core.py": "class Engine:\n    def run(self): ...\n",
    "pkg/app.py": "from pkg.core import Engine\n\n\ndef start():\n    Engine().run()\n",
}
graph = build(files, commit="abc123")  # a query of a path or an id the graph does not hold gives ()
graph.definition("Engine")  # every definition a name could be
graph.importers("pkg/core.py")  # who imports a file (tests=True, transitive=True, candidates=True)
graph.users("pkg/core.py")  # its importers, and who takes its definitions through a re-export (tests=True)
graph.tests_for("pkg/core.py")  # the tests that import it, name it or take its definitions (transitive=, candidates=)
graph.parents("pkg/core.py::Engine")  # a class's bases
graph.lookup("pkg/core.py::Engine", "run")  # where a member is defined: its own, else the nearest up each base
graph.open_bases("pkg/core.py::Engine")  # bases no class here answers, by their import's full name where one binds them
graph.matching("start the engine")  # definitions whose names or module (a package's by its name) share words, how many
graph.callers("pkg/core.py::Engine.run")  # the call sites that may run it (tests=True), each a Use
graph.callees("pkg/app.py::start")  # every call site in its code, resolved or not (a module's code by its path)
graph.possible_callers("pkg/core.py::Engine.run")  # calls resolved nowhere, named like it, near it: leads (tests=True)
graph.overrides("pkg/core.py::Engine.run")  # the subclasses' definitions a dispatching call may run instead
graph.protocol_callers("pkg/core.py::Engine.run")  # calls through a Protocol its class meets: leads (tests=True)
graph.off_path()  # imports outside that a file here would answer, were its folder on the path: leads
graph.used_by("pkg/core.py::Engine", transitive=True)  # the definitions whose code uses it, and theirs (tests=True)
graph.uses_of("pkg/core.py::Engine")  # the Use records behind used_by, each saying how (tests=True)
graph.unparsed()  # what every answer is "at least" of
```

### Records

A graph holds six kinds of record, each a frozen dataclass, every tuple sorted:

- `File(path, test, parsed, why, main)`: each file passed; `why` says why one is unparsed, `main` marks an entry point
  (`__main__.py`, or `if __name__ == "__main__":`).
- `Symbol(path, qualname, kind, first, head, last, params, signed, marks)`, its `id` `path::qualname`: a function,
  class, method or variable (a class's attribute a method sets on its object among them), from its first decorator
  (`first`) through its signature's colon (`head`) to its last line (`last`). How it is called (0.5.0): `params`, a
  function's or a method's parameters as Python writes them, names only, a bare `*` and `/` kept, `self` and `cls` too
  (`def f(a, /, b=1, *args, c, d=2, **kw)` gives `("a", "/", "b=", "*args", "c", "d=", "**kw")`), and a class's where
  Python makes its `__init__`, that `__init__`'s without `self`; `signed` where `params` is what a call is checked
  against (below); `marks`, what a builtin's or the standard library's decorator or base, or pydantic, makes of it, by
  its file's own bindings: `property`, `cached_property`, `staticmethod`, `classmethod`, `abstract`, `overload`,
  `dataclass`, `namedtuple` (a `typing.NamedTuple` base), `pydantic` (a `BaseModel`, or a model here, as a base) and
  `protocol` (`typing.Protocol`). A local `property`, or one re-exported through a module here, is no mark.
  A class made inside a function is one too, with its members, named as CPython's `__qualname__` names it (0.5.0):
  `outer.<locals>.Local`, `outer.<locals>.Local.run`, `Holder.make.<locals>.Made` in a method,
  `outer.<locals>.helper.<locals>.Deep` through a function inside a function. That function is none, nor is a
  function's own variable; nor a class whose name its function declares `global`, which CPython names `C` (a limit: 27
  of the standard library's and site-packages' 6,413 class statements in functions), its code its function's.
- `Import(path, line, module, name, bound, status, target, symbol, packages, candidates, lazy, type_checking)`: `line`
  is the imported name's own, in an import over several lines too (0.5.6; the statement's first line before); `status`
  is `local` (`target` the file it names), `external`, `ambiguous` (`candidates` each file that answers, or one behind a
  module of no package that keeps another from standing alone) or `unresolved`; `symbol` the definition a name reaches
  through re-exports, empty where unknown; `packages` the `__init__.py` files it runs on the way, an import outside's
  too where its leading parts are packages here (`pkg.fast._native`, compiled); `lazy` inside a function,
  `type_checking` under `TYPE_CHECKING`; or `missing` (0.5.0): `from m import name` where m is a file here that binds
  `name` no way, so Python runs m and raises ImportError, `target` m's file and no `symbol`, its importers counting it
  as before. Never where m may bind the name otherwise: a star import, its own `__getattr__`, defined or imported, a
  folder of the name, a write to its globals (its code reads the builtin `globals`, `vars()`, `locals` or `exec`, called
  or kept under another name, or its text names one of them beside `builtins`, or `sys.modules`, by another name of
  either too, enum's `global_enum` or
  `_convert_`: `_try_to_convert_date`, `db.exec(...)` and a parameter named `vars` are none, 0.5.7), a loop's, a
  `with`'s, a match capture's or a walrus's target at its top, a function's or a class body's `global` of the name, or a
  dunder (`__file__`); an exception's name, `except ValueError as old:`, is none, as Python deletes it when the handler
  ends (0.5.8); never where m may answer more than its file holds, a package's `__init__.py`
  (Python then tries the name as its submodule, which a compiled or generated file the caller does not list may be) or a
  stub, `.pyi`; and never under `TYPE_CHECKING` (review round 1 of 0.5.0: so the standard library's, site-packages' and
  adk-spec's imports read `missing` before, each of a package's name, are not).
- `Inherit(symbol, line, base, target)`: a class's base as written (`namedtuple()` for a call, `<expression>` for
  anything else no name writes), `target` its definition's id where resolved.
- `Covers(test, target, via)`: a test file that reaches a file, `via` `imports` or `name` (`test_x.py` for `x.py`).
- `Use(path, user, line, name, kind, status, target, symbol, candidates, dispatch, arguments, last, on)`: a name a
  definition's code uses, `user` its qualified name (empty for the module's own code; `user_id` is the definition's id,
  or the path), `name` as written (`self.run`, `Repo().save`, `super().step`, `job.items[].run` for a callee that is no
  name), `kind` `call`, `read`, `base`, `decorator`, `annotation`, `import` (a module a string names) or `fixture` (a
  pytest fixture a test or a fixture requests: by a parameter, a `usefixtures` mark or `request.getfixturevalue("name")`
  of a literal name); `status` as an import's, `local` reaching `symbol` (the deepest definition the name reaches) or
  `target` (a file reached as a module), `candidates` where `ambiguous`: each file an ambiguous import answers, or each
  definition a member of an object of one of several classes may be (below); `dispatch` where it is a member of an
  object a subclass may make, so each of `overrides(symbol)`, or of each candidate's, may run instead (one in a test
  file where a way leads its object to the use, as `callers` reads it). A call or a decorator whose name goes on past
  the definition it reaches (`f.cache_clear()`, `self.writer.run()`) is two records: a `read` of it, and the call,
  `unresolved` (`external` past a class with a base outside); where its value's class is read (below), the read is by
  the name written up to it (`self.writer`) and the call reaches that class's member. A patch's target is a `read` by
  the name as written (`mock.patch("app.db.save")`, `patch.object(Repo, "save")`, `monkeypatch.setattr(Repo, "save",
  fake)`), `unresolved` where renamed, and no use where the patch says `create=True` or `raising=False` and only the
  target's last part is missing, as it then runs. A `with` statement's item gives the two calls Python makes (0.5.6):
  `lock.__enter__` with no arguments and `lock.__exit__` with three (`__aenter__` and `__aexit__` for `async with`), by
  the item as written, at its line, on its object; `unresolved` where the item's class is one here that lacks the
  method, and no record where what runs is outside the repository or nothing says what the item is, a limit, nor over
  `super()` or a module, which Python refuses (0.5.7). A use through a `missing` import is `missing` too, reaching that
  file. A call's `arguments` (0.5.0) are each as written, in order, `""` positional, the keyword's name, `*` for `*x`,
  `**` for `**x` (`f(1, x, key=2, **opts)` gives `("", "", "key", "**")`), none on any other kind; `last`, the use's
  last line, a call's to the end of its arguments, 0 only in a record a caller builds. Uses alike in every field at one
  place are one record, as a graph's records are a set: `f(1) or f(2)` is one record, `f(1) + f(x=2)` two, each with its
  arguments, so calls on a line are counted by distinct records, never as CPython makes them (amb #1281). `on` (0.5.0,
  amb #1271), on a call reaching a definition alone: what its last name was looked up on, `class` (`C.m`, `mod.C.m`, an
  alias, a class method's `cls.m` and `super()` in it, `__new__`'s, `__init_subclass__`'s and `__class_getitem__`'s, a
  `type[C]` declaration's, a function's declared to return one, `obj.Inner.m`), so Python passes a plain method no
  object, or `object` (a plain method's `self.m` and `super().m`, `obj.m` of `obj: C` or `obj = C()`, `C().m`, a
  function's declared to return an instance, an attribute's or a variable's value's), so it does; empty for a call
  looked up on no class or object (a function, a module's member, a class called), and where nothing settles which: a
  method's receiver under a decorator not read (by its name as written: `property`, `classmethod`, `abstractmethod`,
  `functools.cache`, a pytest mark and their kin are read), or bindings that disagree. `callers` and every other field
  read as before.

A definition is `signed`, checked against CPython 3.14's `inspect.signature` and pydantic 2.14 (sign.py says each rule):
a function or a method with no decorator, or only `staticmethod`, `classmethod`, `abc.abstractmethod`,
`typing.override`, `functools.cache` or `functools.lru_cache`, or a decorator here whose wrapper is
`@functools.wraps(f)` and passes `*args, **kwargs` on whole to `f`; a dataclass by `dataclasses.dataclass` (its fields
in order, its base dataclasses' first, `field(init=False)` and `ClassVar` out, a base's field redeclared a `ClassVar`
out of it and each class below, `InitVar` in, `KW_ONLY`, `kw_only`, no class up its method order with a base outside but
`typing.Generic`, `abc.ABC` and `typing.Protocol` (review round 2 of 0.5.0: a plain class here over a dataclass outside
passes its fields on, CPython 3.14), and with `init=False` the `__init__` a base made); a `typing.NamedTuple` class; a
pydantic model, every field keyword-only, `**data` unless its configuration says `extra="forbid"` as a literal, a field
`X | None` or `Optional[X]` with no default read as having one (pydantic 1 and 2 differ). Never: an `overload`, any
other decorator, a definition whose name its scope binds again, or an attribute its class's method sets on its object
(`self.handler = cb` beside `def handler`, which the object's own attribute stands in front of), or that stands under
`TYPE_CHECKING` (or one inside such a class), a method with a parameter Python mangles (`__x`), a method or a made
`__init__` of a class whose metaclass is other than `abc.ABCMeta` (its own, a base here's, or an enum base's), a class
whose `__init__` or `__new__` is defined here (its `__init__` is checked in its place; a dataclass over a plain base's
`__init__` makes its own, CPython 3.14), a base outside but `typing.Generic`, `abc.ABC` and the makers', a pydantic
model with an alias, a before or wrap validator, a `class Config` or a configuration not read as a literal, a pydantic 1
model, and attrs (a limit, below).

`graph.to_json()` writes it, its keys and records sorted, the same bytes for the same code; `Graph.from_json(text)`
reads back only what this version wrote (`SCHEMA`, `VERSION`), its records holding together as it writes them (in
order, each on a file the graph read, each id a definition's), `ValueError` otherwise.

### What `build` takes

A file the caller lists but will not give, as one holding a private key, is passed by its path and the caller's words,
`build(sources, commit=sha, unread={"app/keys.py": "holds a private key"})`: listed unparsed with them, never read, its
text ignored where `sources` holds it too, so an import of it still resolves to it.

A caller that builds several graphs of mostly the same files, as a commit's and its parent's, keeps each file's facts
(`codegraph.extract.extract(path, text)`) and passes those it kept: only the other files are parsed, and every file is
linked again. A `FileFacts` is opaque: it is handed back to `build` alone, kept by the file's path, its text and
`VERSION`, never by the text alone, as each definition's id holds its path. One that parses a file for its own reasons
too gets the same facts from its tree, `codegraph.facts_of(path, text, tree)` (the text with a byte-order mark taken
off, as `extract` reads it, and its parse; a notebook's with the lines IPython runs set aside, as below).

```python
from codegraph import VERSION, build
from codegraph.extract import extract

kept = {}  # (path, text, VERSION) -> FileFacts


def graph_of(sources, commit):
    facts = {}
    for path, text in sources.items():
        if (key := (path, text, VERSION)) not in kept:
            kept[key] = extract(path, text)
        facts[path] = kept[key]
    return build(sources, commit=commit, extracted=facts)


base, head = graph_of(sources_at_parent, "abc123"), graph_of(sources_at_commit, "def456")  # one parse a text
```

An absolute import resolves only from the folders a run of its file puts on its path, so the files that say how the code
runs are passed as text too, by path as git lists them:
`build(sources, commit=sha, config={"pyproject.toml": text, "tests/pytest.ini": text})`, any of `pyproject.toml`,
`setup.cfg`, `setup.py`, `pytest.toml`, `.pytest.toml`, `pytest.ini`, `.pytest.ini` and `tox.ini`. pytest's `pythonpath`
reaches the tests below the file that configures pytest and every file a session of them imports, directly or through
other files, beside that file's other runs, never a script no test imports; a packaged project's install root (a
`[build-system]`, or a `setup.py`, never one in a package's folder that calls no `setup` of setuptools' or distutils', a
module of it: setuptools' `package-dir` and `packages.find`, hatch's wheel `packages`, poetry's `from`, uv_build's
`module-root`, setup.cfg's or setup.py's `package_dir`, else `src` where it holds Python, else the project's folder)
reaches every file of that project, never another's, but in a uv workspace (a root `pyproject.toml`'s
`[tool.uv.workspace]`, its `members` less its `exclude`), whose installed members' roots reach every member's files and
the root's: uv installs a member that is
packaged, or that a workspace project requires, though it declares no build system. Left out, a `src` layout's tests
read their package as outside, and `graph.off_path()` says apart which files would answer each such import, were their
folder on the path: `OffPath(path, line, module, files)`, the import by its path, line and module as written, and each
parsed `.py` file whose path ends in the module's parts (`<folder>/pkg/mod.py` or `<folder>/pkg/mod/__init__.py` for
`pkg.mod`, any folder, the top too), the import's status kept `external`. A lead, as `possible_callers` are, never kept
in the graph; never a relative import, one through a package here on its path (a compiled `pkg._native`, which a copy
elsewhere answers only as a regular package put first), nor one of the standard library's names, as link reads them
(`tools/json.py` is noise for `import json`). A file is none where CPython passes over it at its folder, which takes a
package's `__init__.py`, else a module, else a folder of neither: a module beside a package of its name, or below a
folder a module of its name stands in for (`a/b.py` beside `a.py` and no `a/__init__.py` is no `a.b`).
`installed=["dep/src"]` puts folders on every file's path, as an environment installs a dependency built in the same
tree. A file's own `sys.path.insert` or `.append`, built from `__file__`, reaches the imports written after it, each
step taken as CPython takes it (`os.path.dirname` and `.parent` drop the last part as written, a literal `..` among
them), and a conftest.py's the tests below it; one relative to the working directory is not followed.

### What a change breaks: `diff`

`diff(base, head, moved=None)` compares two graphs of one repository, its code before a change and after it, each
built by the caller (the facts of the files the change leaves alone kept, as above): two graphs in, no text, no git.
`moved` maps each file the change moved from its base path to its head path, as git's rename detection gives it
(`git diff -M --name-status`): a use or an import there is matched under its head path, so a break inside a moved file
is found; without it, that break has no counterpart. Its `Delta` holds sorted tuples:

- `removed` and `added`: the definitions only one side holds, by id; one moved to another file is one of each.
- `broken_uses` and `broken_imports`, each a `BrokenUse` or `BrokenImport` of `base`, `head` and `lost`: a use matched
  by its path, user, name and kind, or an import by its path, module, name and the name it binds, its line ignored,
  whose base reached `lost`, a definition or a file the head holds no more, and whose head reaches nothing in its place:
  unresolved; for an import, outside the repository, but where the standard library answers its module (`import json`
  with a local json.py deleted runs; an install of the same name may answer another, which diff does not read, so it is
  broken: a named limit), and never for a use (a use outside is bound by an import of a module outside, which raises
  where the module lacks the name, never the use, `def cache` replaced by `from functools import cache`; or is a member
  a base outside may define, a renamed override of `dict.get` or Django's `Model.save` leaving `self.get()` running the
  base's); or only the module `lost` was in, which binds the name no way (read, with no definition, import or star
  import of it that runs at its top: one under `if TYPE_CHECKING:` or in a function binds nothing for an importer),
  `models.py` and the `models/` it was split into one module.
  Python raises there: AttributeError, ImportError, NameError, or pytest's "fixture not found" for each test requesting
  a renamed fixture. An import of a name is asked of the module it names, whatever module defined it (0.5.7): where
  core.py loses `old`, which mid.py passes on, `from mid import old` is listed, `lost` that definition, whether mid.py
  still imports `old`, a star import brought it, or mid.py's import went with it, and so on through every module that
  passes it; `from .runtime import concat`, runtime.py removed and `concat` in utils.py, is listed with the module as its
  `lost`, and so is each import behind it; and `from . import sub` in a package's `__init__.py`, sub.py removed. It is
  none where mid.py binds the name otherwise too (a fallback's `old = None`), where a submodule or a folder of the
  package answers, or for a name the base never found through a star import that broke. An import of another name of
  mid.py, or of mid.py itself, fails with it and is not listed: mid.py's own import says it. Where mid.py only stops
  passing `old` on and its definition stands (0.5.10), `from mid import old`, each import behind it, `mid.old()` and a
  patch of `"mid.old"` are listed too, `lost` the name as mid.py's own, `mid.py::old`; what the import bound, a bare
  `old()`, is not, as the import is the break. An import is in `ambiguous` instead where mid.py may bind the name as its
  code runs, its import moved into a function that declares it `global`; a use there is listed as broken all the same,
  and so is an import where mid.py is a package's `__init__.py`, as the graph cannot tell the two apart: each a
  limit. Limits, named: such a name is not listed where mid.py still imports it under `if TYPE_CHECKING:`, as a package
  that gives its names lazily does, where an object holds the module and nothing says so, in a patch of one that is
  itself a module mid.py took through a second (`from api import tools`), in a patch of `"mid.old"` once mid.py itself
  is gone, or where a star import from outside the repository brought it; nor is `mid.old()` where mid.py's own import
  of `old` stands and breaks, `old` gone behind it, as that import is the break, though one a `try:` catches leaves
  `mid.old()` to raise; nor a bare `old()` whose own file dropped its import of `old`, or took it through a star of a
  module that dropped it (NameError); nor a name taken through a star import of the module that dropped it (`from app
  import old`, `app/__init__.py` holding `from app.mid import *`), one dropped by a module that holds any star import
  too, one a dropped star import brought that is a module or a name outside, `pkg.old()` where `old` is removed from a
  module the package takes by a star, `pkg.sub.old()` once the package imports `sub` no more, a function that shares its
  submodule's name once the package passes on the module alone, a name a class body imports too, nor a fixture a
  conftest.py imports no more; a `with` over an object whose class lost `__enter__` or `__exit__` and defines
  `__getattr__` is in no list,
  though Python raises TypeError, as it asks the class alone; and a package whose `__init__.py` alone goes is a
  namespace package, so `import pkg`, `from pkg import *` and `from pkg import folder` run, and are listed all the same.
  A name asked for by `hasattr(m, "old")`, or read by `getattr(m, "old", default)`, is no use once it is gone, so never
  broken (0.5.6); called on the spot, `getattr(m, "old", default)()`, it is listed
  as `m.old()` is, a limit, and so is a use such a check keeps from running, `if hasattr(m, "old"): m.old()`. Another
  limit, named: an import a `try:` around it catches (`except ImportError:`) is listed
  as any other, though Python runs the fallback; a caller that holds the text sets it aside, as adk-review does. So is
  one under `if TYPE_CHECKING:`, which Python never runs, but on which a type checker fails; its `type_checking` says
  so, and it is in no list where its module still finds the name by an import under `TYPE_CHECKING` too (0.5.7). A use
  of a member of a class
  the change removes, gone at its head path too, is none where a class at the head
  defines a member of that name, or the removed class had a base outside, which may: the class renamed, an object of it still
  holds its members, and the class's own name, where it is read (its import, a call, a class body's annotation), is the
  break; such a use is a lead where `possible_callers` holds it. Where no class may hold the member, the use stays
  broken: `Workspace` renamed and its `graphs` removed at once leaves `w.graphs()` raising AttributeError. So does a
  member written through the class's name, `Workspace.make()` or `a.Workspace.make()`, which reads it (NameError,
  AttributeError). Nor is a function's annotation: in its body CPython never evaluates a local variable's (`y: T = v`,
  `z: T`, `self.x: T = v`), and in its signature 3.14 defers a parameter's and a return's, `def f(x: T) -> T` defined
  and called with `T` gone; what reads a signature as the code runs, `functools.singledispatch`'s `register` or a
  framework's handler, evaluates it, and is not followed, so such a break may be missed, never one added. Nor is a
  module's own variable's, `x: T = 1` or a bare `w: T` at its top: it raises only where the module's `__annotations__`
  are read (`typing.get_type_hints`); a class body's still is, as pydantic and others evaluate those.
- `ambiguous`: such records whose base or head is ambiguous, a candidate (a file, or a definition an object of one of
  several classes may run) or the reach gone, uses first: apart, never broken, as which a run takes turns on how the
  code runs; and an import of a name its module holds no more where that module's own `__getattr__` (PEP 562), or that of
  a module it takes the name from, may answer it, as what it returns is not read.
- `possibly_broken`: the head's calls no graph resolves named like a removed definition (`possible_callers`), and each
  use that lost its definition in a file where a star import may bind any name (one from outside the repository, from
  a file not read, or through a module such a star binds names in): leads. `def join` removed under
  `from os.path import *` leaves `join()` running `os.path.join`, and a name the module lacks raises NameError. Only a
  name the star may bind is so, the first of the use's written name: a star binds no object's attribute, so `self.go()`,
  `go` renamed, stays broken (AttributeError). And each use read from outside a module whose own `__getattr__` may
  answer the name it lost, `m.old()` or `old()` bound by `from m import old`, as `calendar.January` still answers after
  its rename to `JANUARY`; a bare `old()` inside that module never asks it, and stays broken (NameError). So may a
  class's own `__getattr__` or `__getattribute__`, or a base's here, answer a member the class lost (0.5.9):
  `client.old()` on an object is a lead, as what it returns is not read; `Client.old(client)`, `super().old()` and a
  patch of the class never ask it, and stay broken (AttributeError). A `__getattr__` that only a subclass or a metaclass
  defines is not weighed, a limit, and one under `if TYPE_CHECKING:` alone is read as answering, a lead. So may `object`
  answer a method every object has, `__init__` or `__repr__`, once a class still there defines its own no more:
  `super().__init__()` is a lead (0.5.10), as `object`'s may take other arguments, and so is what `type` answers on the
  class itself, `Kind.mro()`. And each read
  of a builtin's name that its module defines no more, `lib.open`, as
  `mock.patch("lib.open")` creates such a name on a module (0.5.7), and no graph tells the patch from a read or from
  `monkeypatch`'s patch, which raise; a call of it, `lib.open()`, is broken.
- `misfits` (0.5.0): `Misfit(use, symbol, why, name)`, each head call whose arguments no signed definition it may run
  takes (`Symbol.params`), so CPython raises TypeError: `use` the head's call, `symbol` the definition it misfits (a
  function, a method, a plain class's `__init__` or `__new__`, the class itself where Python makes its `__init__` or
  where it is left abstract), `why` and `name` as CPython 3.14 reads the call, keywords first in the order written,
  then positional arguments, then the parameters not passed: `too many` (positional arguments, no `*args`; `name`
  empty), `unknown keyword` (no `**kwargs`), `positional-only` (passed by keyword), `twice` (by position and by
  keyword), `missing` (a required parameter), or `abstract` (`name` the method left abstract). A call that passes `*x`
  or `**x` is none. Python binds a method as it is called: a function, a static method and `__new__` never, a class
  method, `__init_subclass__` and `__class_getitem__` always, any other method on an object (`self.m(x)`, `C().m(x)`)
  and never through its class (`C.m(obj, x)`), as the call's `on` says (`object` or `class`); a class's creation drops
  its `__init__`'s `self`, a dataclass's, NamedTuple's or pydantic model's made `__init__` taken as it is, a plain
  subclass of one running its base's. Where `on` is empty, as on a method whose decorator is not read (a class
  property, a framework's worker) may be given its class or its object, both are read, and it misfits only where
  neither fits: a call that passes one positional argument too many there is missed, a limit. A call that may run
  several definitions (a diamond's, `super()`'s on two bases, one of several classes' members, a dispatching call's
  overrides a way leads to) misfits only where it fits none of them, each signed, named by the first by id; a
  `typing.Protocol`'s member called on a declared object is none, as an object of any class holding the members may
  stand for it. A class created by itself is `abstract` where `ABCMeta` would refuse it: its bases all here but
  `abc.ABC`, or its statement or a base's reading `abc.ABCMeta` (`metaclass=ABCMeta`), each by its file's own
  bindings as `Symbol.marks` reads them, so a module that defines the name itself or star-imports is not read (a miss:
  `from abc import *`), and its decorators read so too (`abstractmethod` alone enforces
  nothing), and a method marked abstract left so up its bases (an abstract method of a plain mixin is never
  enforced); `cls()` in a class method may make a subclass that is not, and is none. Never guessed: a definition is
  read only where it is what runs, no base outside the repository, maker or decorated class standing on another way up
  the bases (a graph keeps no order of the bases written on one line: `class E(Exception, Base)` runs Exception's
  `__init__`), no metaclass named in a class statement, never on a metaclass's own receiver, and for `super()` no
  class below the definition's off the caller's class's own way, which C3 may put between them. One the base held a
  misfit too, paired as uses are and by its arguments, one to one, is not the change's: an unchanged call meets its
  own base, and one the change inserts beside it, with other arguments or past the base's count of the same, is told.
- `missing_imports` (0.5.0): each head `Import` of status `missing` (`from m import name`, m a file here that binds the
  name no way: ImportError) the base did not hold so, paired by path, module, name and the name bound, one to one: one
  the change adds (a second of the same, in another function, too), or changes to a name the module never binds. One
  the change breaks by removing the name, or by the module's no longer passing it on (0.5.10), is in `broken_imports`,
  with what it lost, and never listed twice.

```python
from codegraph import diff

delta = diff(base, head, {"svc.py": "service.py"})  # a commit's parent's graph and its own; svc.py git moved
for one in delta.broken_uses:
    print(f"{one.head.path}:{one.head.line} {one.head.name} reached {one.lost}, which is gone")
```

Several uses of one key in a definition pair up in line order, one the head adds past the base's count with the base's
last. A call written past the definition it reaches (`self.writer.run()`, `a.f.cache_clear()`) is a read of that
definition and a call resolved nowhere, or, where the value's class is read, a read written up to it (`self.writer`) and
a call of that class's member; where the change removes the definition, the head keeps the call alone, so the base's
read pairs with the head's call written the same, or past it, by the same user, and its break is found. Never guessed: a
head record that reaches a definition still there is not broken, as Python may run that one; a file the head lists
unparsed is not known, so none of its definitions is removed, nor one the base lists unparsed added, each at its head
path where git moved it. Measured: 10-15 ms for codegraph's own tree (0.4.0's 3b19aae against develop); a median of 13
ms over adk-review's history, about 20 ms for its largest change, 345 definitions removed. Over all 956 commits of
codegraph's and adk-review's history, each with git's renames as `moved`, nothing broken, as each rename was finished in
its commit: 2,384 uses and imports whose definition or module moved reached it at its new place (1,659 of them in the 31
files git moved, matched through the map alone), and 13 calls were possibly broken, none of the five checked by hand in
fact (a method moved up to its base, a name another class or pathlib shares). Three renames made by hand in codegraph's
tree without their callers (`Graph.lookup`, `words_of`, `syspath.py` moved) broke 18 uses and 8 imports, each of the
five tried raising in CPython 3.14; two more of what code calls past (the attribute `_Uses.graph`, the field
`Workspace.graphs`) broke 19 calls, found through that pairing alone. A plain read of a renamed attribute
(`workspace.graphs[repo]`) was not found then, as the head kept no record of a member no class holds; it keeps one now
(review round 2 of 0.4.1), and the field's rename at develop's afa31db breaks 13 such reads beside its 15 calls.

Misfits and missing imports, measured for 0.5.0: 50 commits of adk-spec's and adk-review's history, each against its
parent with git's renames, gave none, as each change was finished in its commit. 39 signatures changed by hand in their
trees (a required parameter dropped, or a keyword-only one added) misfit all 122 of their calls, and nothing else (119
before `on`: three were a method's whose binding no record said); 20 sampled each raised TypeError, its why's, under
CPython 3.14. Read at one graph, every call of adk-spec, adk-review, codegraph and site-packages fits; 66 of the
standard library's do not, each shape raising as said under CPython 3.14, 65 in its own tests of TypeError
(`A().method_two_args("x", "y", x="oops")`) or skipped ones, and one false: idlelib's test sets
`run.print_exception = fake` before calling it with an argument, a definition replaced from outside its module, which
the graph keeps no record of (a limit). The asyncio transports' `super().__init__(extra, loop)`, a mixin's `__init__`
first in their method order, and `EnumType.__call__`'s `cls.__new__(cls, value)`, the enum's own, are none. Calls of a
signed instance method left with `on` empty, so read both ways: 0 of adk-spec's 548, 76 of adk-review's 851 (8.9%,
each in a Textual `@work` method), 0 of codegraph's 640, 35 of site-packages' 6,659 and 9,872 of the standard
library's 121,320 (8.1%, nearly all in test methods under decorators not read); before `on`, 80%, 41% and 15% of the
first three were.

### What a change reaches: `impact`

`impact(base, head, changed, *, depth=2, budget=200, moved=None, tests=False, kinds=None)` reads what a change reaches
from the same two graphs `diff` takes and the lines the change changes: two graphs and line numbers in, no text, no
git. `kinds` keeps the steps past the first to uses of those kinds, the first taking every kind, as each direct user
is reached by the change (`{"call"}`: a changed constant's readers, then their callers, as adk-review takes one step of
every use and calls past it for its models, amb #1230, #1234); the tests that reach the change are found through every
kind. `changed`
maps each changed file, by its head path (a deleted file by its base path), to `Changed(base, head)`: on each side, its
changed lines as `(first, last)` pairs, 1-based and inclusive, as a diff's hunks give them (`git diff -U0`), none for
an added file's base or a deleted file's head; `moved` is `diff`'s, so a moved file's base lines are read where it was.
Its `Impact` holds sorted tuples:

- `changed`: `Touched(side, id)`, the innermost definition holding each changed line, read on its side's own graph (a
  method, never its class, but where the line is the class's own; an attribute a method sets beside the method), or
  the file's path for a line outside every definition, its module's own code. A variable bound again (in an `if` and
  its `else`, or a loop) is one definition at its first binding, so a change to a later binding is its module's code,
  a limit. A file that does not parse knows no
  definition, so its lines are its module's code; a file of another language changes no code. The core holds no text
  and cannot tell a comment or a blank line from code: inside a definition such a line changes it, and outside every
  one it is the module's code, an answer of more, never less. A caller that holds the text gives the lines of code
  alone, `codegraph.reach.code_lines(text)`, as codegraph_rag does; text that does not tokenize gives every line.
- `users`: `User(side, definition, hops, via)`, each definition (a file's path for its module's code) that may run or
  use a changed one, as `uses_of` reads it, to `depth` uses away, once, by its shortest chain `via`, a tuple of
  `UseStep(user, line, used, name, kind, through, dispatch, ambiguous)` from the changed definition outward; the source
  code's first, then the tests' (with `tests` alone), each nearest first, the first `budget`. The walk starts from each
  changed definition and each inside it (a class's methods; an attribute a changed method sets). A head-side
  definition's users are read on the head and a base-side one's on the base, so a removed definition's users are the
  base's; a user both sides find is listed once, the head's, and a changed definition is never a user. A file's
  importers run its module's code too, which `Graph.importers` gives; they are no users.
- `tests`: the tests that reach a changed definition, by their head paths: each holding one, each holding a user the
  walk through the tests finds (a conftest.py fixture and the tests requesting it among them), and each that imports,
  names or takes from a changed file (`tests_for`); a test the change deletes is none.
- `overrides`: `Override(side, changed, override)`, each override of a method a changed line is in, as its side's
  `Graph.overrides` gives it: what a call dispatching to the changed method may run instead, so a review sees whether
  each still agrees. Only the methods the changed lines are in, never those inside a changed class (its decorator
  changed lists none); one the change changes too is none, one in a test file only with `tests` and where a call
  dispatching to the method may run it, one file reaching both the call's file and the fake's (`reach.dispatched`,
  codegraph_rag's rule too, as `callers` reads the ways), and one both sides find is listed once, the head's; source
  before tests.
- `creators`: `User(side, definition, 1, via)`, for each changed field of a signed dataclass, NamedTuple or pydantic
  model (a variable in its body that `changed` holds, never an attribute a method sets), each definition holding a call
  that creates the class, its `via` that call: a field is a parameter of the `__init__` Python makes, so adding a
  required one breaks `Outcome("t")` (TypeError, CPython 3.14). Only where the change reaches the made `__init__`: the
  variable is among its parameters, or its parameters differ between the two sides, as a line that is none may change
  them (`_: KW_ONLY`, `model_config`'s `extra="forbid"`); a ClassVar, a `field(init=False)` or a pydantic private `_x`
  changed alone leaves every creation running, and lists none. A subclass here whose creation runs a made `__init__`
  that takes the field, as CPython runs the first up its method order, is followed, and its creators listed too, `via`'s
  `used` the class created: walked up its bases, each way ends at a class maker's taking the field (a dataclass over a
  plain base's `__init__` makes its own, which stands before it), with no `__new__` of its own on the way, and no
  `__init__` where a way ends at a dataclass or a pydantic model, whose made `__init__` it replaces (a NamedTuple's made
  method is `__new__`, which runs first: `NTSub(1)`, `NTSub` defining `__init__`, raises from `NT.__new__` once a field
  is required), no base outside and no class decorator, any of which may run or make another (`class MixinFirst(Mixin,
  DC)` runs `Mixin.__init__`). The class is not made changed, so its other users are not swept in, and the field's
  readers stay its users. One the change changes too is none, one in a test file only with `tests`, one both sides find
  listed once, the head's; a definition once for each class it creates, by its first call of it (`u()` creating `A(...)`
  and `B(...)`, a field of each changed, is listed twice); source before tests, listed whole. Limits, named: the graph
  keeps no order of bases written on one line, so `class DCFirst(DC, Mixin)`, which CPython runs through `DC`, is left
  out as `MixinFirst` is; a subclass with its own `__init__` is not followed, though its `super().__init__(...)` breaks
  too, as that call reaches no definition (the made `__init__` is none); a class created another way
  (`dataclasses.replace`, `model_validate`, `_make`) is not read.
- What it is at least of: `unresolved`, at each step from the first, the calls no graph resolves that may run what the
  step before reached (`possible_callers`), but those in code listed already; `cut`, at each depth from the first, the
  users the budget left out; and `unparsed`, the files not parsed on a side read.

```python
from codegraph import Changed, impact

found = impact(base, head, {"svc.py": Changed(base=((12, 14),), head=((12, 15),))}, moved={"old.py": "svc.py"})
for one in found.users:
    print(one.side, one.definition, one.hops, " <- ".join(f"{step.user}:{step.line}" for step in one.via))
```

Measured over the last 50 commits of codegraph and adk-review, each against its first parent with git's renames and the
lines of code alone: at depth 2 without tests, a median of 4 and 8.5 users a commit, 33 and 25 at the 90th percentile,
51 and 111 at most, none cut (by calls alone, 2 and 7, 14 and 16, 22 and 41); `impact` took a median of 0.5 and 0.9 ms,
the first on a pair of graphs, which builds their indexes, 13 and 35 ms, and building both graphs 0.19 and 0.57 s.

### Keeping a graph: `store`

The graph may be kept where every tool looks for it, `.codegraph/graph.json` under the project, a folder that
ignores itself (`store` is the library's only I/O; `build` reads nothing); the project's folder is a string or any
path-like:

```python
from codegraph import store

store.save(graph, project_root)  # whole or not at all; LF and UTF-8 on every system
store.load(project_root)  # None where none; StoreError: another schema, a link, no regular file, past the cap
store.load(project_root, commit=sha)  # None too where it was built from another commit, or from unsaved work
```

A graph's `commit` says what it was built from: a commit, with `+dirty` where the work was not committed. A reader
uses a kept graph only for that commit, and only as leads it confirms by its own reading.

Each caller reads files its own way and passes their text: adk-spec from the files git lists in a working tree,
adk-review from git objects at a commit, codegraph_rag from the files git lists in each repository of a workspace.
Ranking, weighing and what to read are each caller's own policy.

### Paths, platforms and line endings

Python 3.14 only, on Windows, macOS and Linux alike. Pass each path as git lists it, relative and with `/`, on
Windows too (`git ls-files`, or `PurePath.as_posix()`): a backslash is a letter of a file's name, as on POSIX, never a
separator. Line endings (LF, CRLF as git checks files out on Windows, a lone CR) and a byte-order mark are read as
Python reads them. A file of another language, one that does not parse, or one whose path git would not list is listed
unparsed, with why (for one that does not parse, its line and that its syntax may be newer than the running Python's:
`syntax error at line 2, or syntax newer than Python 3.14`; for one holding a NUL character, which Python refuses
naming no line, `not parsed: the text holds a NUL character`); one whose path git would not list is never an import's
target either. A file nested too deeply for the parser, or for the reading of what it holds after the parse, is listed
unparsed too (`too deeply nested to parse`, `too deeply nested to read`): one file is lost, never the graph.

A notebook kept as a `.py` file, Databricks' (its first line `# Databricks notebook source`) or one with a `# %%` cell
(Jupytext's and VS Code's percent format), holds lines IPython runs and Python refuses: a magic, `%pip install x` or
`%run ./other`, or a shell command, `!ls`. Each such line the parser refuses is set aside (a comment at the margin,
`pass` in a block, a line it continues with a backslash blank), and the file is read with every line at its number, as
adk-review reads it. A `%` or a `!=` that continues an expression, and a line in a string, parse, and stay. A notebook
whose error is Python's own, or one with IPython's assignment from a shell (`files = !ls`) or a `%%` cell magic's body
written out, stays unparsed, at the line Python stops; so does one of thousands of such lines, past about a second of
parsing. Any other file is read as it is.

### The API adk-review and adk-spec rely on

adk-review builds its review of a change on codegraph, pinned by commit and tag; adk-spec builds its reading of a
repository on it too, and codegraph_rag's one-repository search is made for it (amb #1316).
These shapes hold from one release to the next:

- `build(sources, *, commit, tests=looks_like_test, unread=None, extracted=None, config=None, installed=()) -> Graph`,
  adk-review passing `commit`, `config` and `extracted`; `facts_of(path, text, tree) -> FileFacts`, and `FileFacts`,
  opaque, handed back to `build` alone and kept by path, text and `VERSION`.
- `diff(base, head, moved=None) -> Delta`, and `Delta`'s `broken_uses`, `broken_imports` and `ambiguous`: tuples of
  `BrokenUse` and `BrokenImport`, each of `base` and `head` (the record at each side, a `Use` or an `Import`) and
  `lost` (the definition's id or the file's path the base reached, or, from 0.5.10, `mid.py::old` for a name mid.py only
  passed on and binds no more, an id no definition of either graph has); since 0.5.0 (amb #1247-#1252, #1248) `misfits`,
  a tuple of `Misfit(use, symbol, why, name)`, `why` one of `too many`, `missing`, `unknown keyword`, `twice`,
  `positional-only` and `abstract`, and `missing_imports`, a tuple of `Import`, each with a default, so a `Delta` built
  by keyword still builds; `ambiguous` is offered, with no caller, as `impact` is. Limits, named: a candidate set, and a
  dispatching call's overrides, hold this project's classes alone, so an override outside the project (a plugin's
  subclass) is not weighed; a method whose call's `on` is empty is read both ways, so one positional argument too many
  is missed there; a definition replaced from outside its module (`module.f = fake` in a test) is read as defined; a
  metaclass outside the standard library's, on a receiver, is not read.
- Offered, with no caller, so a change to it needs no notice (neither tool reads it: adk-review's answer of 2026-12-23,
  amb #1533, and adk-spec's code, checked the same day):
  `impact(base, head, changed, *, depth=2, budget=200, moved=None, tests=False, kinds=None) -> Impact`, `changed`
  mapping a path to `Changed(base, head)`, each a tuple of `(first, last)`; and `Impact`'s `changed` (`Touched(side,
  id)`), `users` (`User(side, definition, hops, via)`, `via` a tuple of `UseStep(user, line, used, name, kind, through,
  dispatch, ambiguous)`), `tests`, `unresolved`, `cut`, `unparsed`, `overrides` (`Override(side, changed,
  override)`) and `creators` (0.5.0, a tuple of `User`, each at one step); `codegraph.reach.code_lines(text)`.
- `Graph.callers(symbol, *, tests=False)` and `callees(user)`, each a tuple of `Use`, a `read` of a method marked
  `property` or `cached_property` among them from 0.5.0 (it runs the getter; the record stays a `read`; amb #1247,
  #1249); `protocol_callers(symbol, *, tests=False)`, a tuple of `Use`, leads apart, never callers (0.5.0);
  `used_by(target, *, tests=False, transitive=False)` and `tests_for(path, *, transitive=False, candidates=False)`,
  each a tuple of ids or paths; and `symbols`, the graph's tuple of `Symbol`. Limits, named: a setter's write is no
  use; a read through the class itself (`C.size`, `patch.object(C, "size")`), which gives the property and runs no
  getter, is listed too, as no record tells it (6 of the standard library's 1,353 property reads, all in its tests;
  none in codegraph, adk-spec, adk-review or site-packages). `callees`, `protocol_callers` and `tests_for` are offered,
  with no caller, as `impact` is.
- Offered, with no caller, as `impact` is: `Graph.off_path() -> tuple[OffPath, ...]`, each `OffPath(path, line, module,
  files)`: an import outside, by its path, line and module as written, and `files`, sorted, the files here that would
  answer it, were their folder on the path.
- SCHEMA 4 (0.5.0, amb #1247, #1249, #1251, #1252), each new field with a default, so a record a caller builds
  (`Use(path=, user=, line=, name=, kind=, status=, symbol=)`) still builds: `Symbol.params`, `signed` and `marks`;
  `Use.arguments`, `last` and `on` (amb #1271: `class`, `object` or empty, on a call reaching a definition alone); the
  status `missing`, an import's and a use's (code that matches every status meets it); and in codegraph_rag, an import
  edge's words for it, "a name it binds no way, ImportError". Limits, named: attrs' classes are never signed; a plain
  subclass of a dataclass or a NamedTuple is unsigned, though its call runs the base's made method; a base outside whose
  own metaclass makes methods otherwise, and a definition another module replaces by assignment (sse_starlette's
  `Server.handle_exit = ...` of uvicorn's), are not read; `missing` reads a module's names by its own statements and
  text alone, so a helper elsewhere that writes them by its `__name__` (but enum's) is not read, nor another module that
  sets the name on it before the import runs (`import m; m.X = 1`, `setattr(m, "X", 1)`: CPython 3.14 runs `from m
  import X` after it, review round 3 of 0.5.0), as the graph keeps no record of an attribute stored on a module; `diff`,
  read from the two graphs alone, reads a module that binds a name only so (`globals()`, `exec(`, `sys.modules`, a
  loop's target, a function's or a class body's `global`, a dunder), its definition removed, as breaking an import and a
  use of it, a limit; one that bound it so before the change too breaks no import behind it (0.5.7), but where it is a
  package's `__init__.py`, asked by a star alone, or holds an import of the name that broke; a loop's name that a `del`
  after it takes away is still read as one the module may bind, and an exception's name as one no import finds, though
  one that runs inside its handler does, and past its handler, in its own module, as the exception still; a name
  re-exported through a module here is no mark, and a top-level file here named as a standard-library module (the
  standard library's own graph) answers for it, so its decorators make none.
- The records' fields, in order: `Use(path, user, line, name, kind, status, target, symbol, candidates, dispatch,
  arguments, last, on)`, with `user_id`, a `fixture` use a request by a parameter, a `usefixtures` mark or (0.5.0, amb
  #1247, #1249) `request.getfixturevalue` of a literal name, a use's `candidates` each a file the graph lists or else a
  definition's id (0.5.0: a member of an object of one of several classes, `dispatch` then each candidate's overrides;
  no field of its own; a limit: a candidate set holds this project's classes alone, so a member a class outside may hold
  beside one here is none of them); no `Use` for a member of an object of a type of Python's own, never `external`
  (0.5.0, amb #1258), and for an object declared a builtin (a parameter's `d: dict[str, str]`) or made by `str(x)`,
  `bytes(x)`, `int(x)`, `float(x)` or `complex(x)` of a value (`str()` too, as a call's arguments are not kept with its
  binding), whose object may be a subclass's, none unless a class here below that builtin defines the member called: the
  call is then kept, unresolved; limits: a subclass a library outside defines, passed where the builtin is declared or
  returned by `__str__`, `__bytes__`, `__int__`, `__float__` or `__complex__`, is not weighed; what a member of such an
  object returns is of no class known; an assignment to `self.x` from outside its class is not read; `Import(path, line,
  module, name, bound, status, target, symbol, packages, candidates, lazy, type_checking)`; `Symbol(path, qualname,
  kind, first, head, last, params, signed, marks)`, with `id`, a `qualname` holding `<locals>` for a class made inside a
  function and its members (0.5.0, the id agreed with adk-review in amb #1219): `path::outer.<locals>.Cls` and
  `path::outer.<locals>.Cls.m`, as CPython's `__qualname__` gives them, `<locals>` after each function on the way
  (`Cls.m.<locals>.Inner`).
- The graph's own records and lookups (read by name in both tools' code, checked on 2026-12-17): `Graph.files`,
  `imports` and `uses`, the graph's sorted tuples of `File(path, test, parsed, why, main)`, `Import` and `Use`, adk-spec
  reading a file's `path`, `test` and `parsed` and an import's `local`, adk-review a file's `path` and `parsed` and each
  use; `Import.local`, whether the import names another file here (`missing` among them since 0.5.0, as Python runs
  that file before it raises); `Graph.unparsed() -> tuple[File, ...]`, the files not parsed, each with its `why`;
  `Graph.importers(path, *, transitive=False, tests=False, candidates=False)` and `users(path, *, tests=False)`, each a
  sorted tuple of paths, `users` adding the files that take a definition of `path` through another file's re-export;
  `Graph.lookup(cls, name) -> tuple[str, ...]`, the ids that define `name` for the class `cls`: its own, else the
  nearest up each base here, every one, a private `__x` the class's own alone;
  `Graph.uses_of(target, *, tests=False) -> tuple[Use, ...]`, the records behind `used_by`, each saying how
  (adk-review's); `Graph.definition(name) -> tuple[Symbol, ...]`, every definition a name could be (adk-spec's); and
  `Graph.open_bases(cls) -> tuple[str, ...]`, sorted, the bases up from `cls` that are no class here, each by the
  dotted name of the import that binds it, else as written, or by its id where another kind of definition stands
  there, never `object`.
- adk-spec's: `codegraph.extract.PYTHON` (`(".py", ".pyi")`), `codegraph.model.stem_of(path)` and
  `codegraph.model.LOCALS` (`"<locals>"`, the part CPython's `__qualname__` gives a definition made in a function); and
  `codegraph.store.save(graph, root) -> Path`, the graph written whole or not at all at `<root>/.codegraph/graph.json`,
  `root` a string or any path-like, `store.StoreError` where it could not be written.
- Both tools': `codegraph.config.NAMES`, a frozenset of the basenames `build`'s `config` reads (`pytest.toml`,
  `.pytest.toml`, `pytest.ini`, `.pytest.ini`, `pyproject.toml`, `tox.ini`, `setup.cfg` and `setup.py`), by which each
  picks the configuration files it passes; and adk-review's `codegraph.VERSION`, the release's version as a string
  (`"X.Y.Z"`), which its code map's cache key holds beside a hash of codegraph's own code; and adk-review's
  `codegraph.looks_like_test(path) -> bool` (`codegraph.build` imports it too), the rule `build`'s `tests` takes by
  default, which its cross-check script reads (amb #1533).
- adk-spec's one-repository search (amb #1316), `codegraph_rag.repository`: `indexed(sources, *, commit, config=None,
  unread=None, kept=None) -> Indexed`, `Indexed(graph, words, records)`, `records` a mapping of path to `Record`
  (opaque, handed back to `indexed` as `kept` and to `record_to_json` alone) and `words` a `Words(files, definitions)`
  (opaque, handed to `ranked` alone); `ranked(graph, words, text, *, limit=10, tests="demoted") -> list[Ranked]`,
  `Ranked(rank, path, why)`, `tests` one of `"demoted"`, `"left out"` and `"as code"`, `why` one of `` defines `X` ``
  (up to three, comma-separated), `mentions w1, w2`, `` imports `path` ``, `` imported by `path` `` and `next to a file
  the question names` (a file a left-out test lifts); `record_to_json(record, text) -> dict`, its keys `path`, `text`,
  `version`, `code` and `record`, and `record_from_json(value, path, text) -> Record | None`. Its ranking is `find`'s: a
  change to it is a change to `find`'s, under the rag-benchmark's gate, and is told to adk-spec before it lands. And
  `codegraph_rag.search.question(text) -> list[str]`, a request's words as code's are split
  (`codegraph.words.words_of`), those that name nothing (`search.STOP`) left out, by which adk-spec names the words a
  file shares with a request.

A change to any of these shapes but those offered, with no caller, is told to adk-review and adk-spec on the
messageboard before it lands. `SCHEMA` moves
with the shape of a graph's JSON, and `VERSION` with what extraction or linking gives, as callers key their caches by
it. From 0.4.1 on, each release is an annotated tag `vX.Y.Z` on `main`.

## Resolution rules

### Imports

Resolution follows adk-review's measured rules: relative imports by the file's own folder; absolute ones by the last
parts of a path, only from an import root (never from inside a package), and only from a root a run of the file puts on
its path: its own folder or one above it, a root its configuration declares or an environment installs, a folder its
`sys.path` edits add (a copy elsewhere in the tree is no answer, unless a copy of a package on the way may extend its
`__path__` or was not read, where every copy stays a candidate); a regular package or a module on every run's path
(where the file starts, a root its configuration declares or an environment installs, a folder its edits add) before
another root's namespace portion of its name (a folder of no `__init__.py`), in any order, as Python takes portions only
where no root holds a regular one, so a file only a portion holds past it is no answer (Python raises), several regular
ones ambiguous, as are a regular copy and a portion at two folders above the file, each a run's start; a
standard-library name only on a file at the top; for library code in a package's own folder, a name whose first part is
its own top package from that package's own copy, never another copy in the tree, unless a root above the own one holds
the name, another root's copy of the top package may extend its `__path__` or was not read, or, for a module under the
top, the own copy of a package on the way may (the package a name ends in is never asked: its parent's `__path__` says
which copy runs), or the tree's top is a package; the importing file's own folder for a script outside any package and
for a test, unless a `sys.path` edit's folder holds the name too; a dotted name no root answers from the nearest folder
above that holds it, for a file whose own folder is no package and for a test; never a pick where several answer, each
listed in `candidates`, nor another folder's submodule for a module the tree holds once, nor any submodule of a module
that is no package (`a.py` beside a folder `a/`), however it is imported; a package over a module of the same name; a
name a package binds itself (a definition, a name it imports, another module it imports under that name, or one a star
import may pass on) over its submodule of that name, as `from unittest import main` is the function, and never the
submodule where the package was not read; every package's `__init__.py` on the way, never the importing file's own, to a
module outside the repository too (a compiled or unlisted submodule), as Python runs each before it loads the rest or
raises.

`importers` and `tests_for` count an import for the one file it names; with `candidates=True`, an ambiguous import
counts for each of its candidates too, a "may" answer (on ruview, 22 importer edges more, 21 of them some run's against
CPython, and 14 tests).

### Names, bases and members

A name an import takes is followed to its definition through what its module imports, four modules deep; to none where
the module both defines and imports it (an optional dependency's `try:`/`except ImportError:` fallback), or a star
import run after the definition may pass it on (`operator`'s `from _operator import *`), or two imports there pass it on
differently (two star imports, or an import and a star), or one that may pass it on cannot be read (a file not read, a
star from outside the repository): Python keeps the last, but which runs last is not followed. `users` takes no
definition through a star import, which imports the package alone.

A class's base is read where Python reads it, a nested class's in the body around it first, never a definition the
module makes after the class, and none where a star import run between the base's definition or import and the class may
bind it again (a limit: an import in a class body is read as the module's, and a star and an import in two branches,
`try:` and `except ImportError:` or an `if` and its `else`, as both run, so the later stands); its members are looked up
as Python's own (`lookup`), every nearest definition up its bases where a diamond gives several, a private `__x` the
class's own alone, as Python mangles it, and none of `object`'s, never an open base. A member defined under a condition
(`if TYPE_CHECKING:`, a platform's `if`) is taken as the class's own, where Python takes a base's when it is false. A
method's bare annotation, `self.x: int`, sets nothing; a class body's, `x: int`, is a member, as a dataclass, a
NamedTuple or a pydantic model declares one. A class defined in the same list of statements as a plain name of its own,
`Enum = None` before `class Enum`, is the class; in another branch, an alternative.

A class made inside a function reads its base where the function reads the name, as its class statement runs there
(0.5.0): a parameter's value or a local bound otherwise is no class here, the function's own import and a class it made
before are theirs, by the bindings that reach the statement (`del B` after it takes nothing away), and a name of the
module's top is what the module binds once it has run, one it defines after the function among them (CPython 3.14). A
base reached through a local class's inherited member is none: those bases are read before local classes' own are
known, a limit.

### Uses and calls

What a definition's code uses is read with Python's scopes (a function's names are those it binds anywhere in it, a
class body's are read by the body alone, a comprehension, a lambda and type parameters have their own) and resolved as
its imports are, never by a name matched across files. A class made inside a function is a definition of its own
(0.5.0), its code's uses its own and its methods' theirs, and its name a local of the function: called there, read,
named by a declared type or made into an object whose members are read, by the bindings that reach the load (a class the
function binds again to another value reaches nothing where either may reach); nothing outside the function reaches it
by name (CPython: NameError, or the module's own class of that name). A function inside a function is still none, its
code its enclosing definition's. Each use is resolved so: a name of the module, an import's (`from x import f`, `import
a.b`, `import a.b as c`, a function's own import), through re-exports, packages and submodules; a member of `self` or
`cls` as `lookup` gives it for the method's class, of `super()` for its bases; a member of an object whose class the
code declares or makes, read from the bindings that may reach the use, each giving the same (a parameter declared `Repo`
and bound again by a loop is no `Repo` in it, after it, or past an `if` that rebinds it; a declaration with no value
binds nothing; None is no class): declared (`r: Repo`, `Optional[Repo]`, `Repo | None`, `"Repo"`, `Annotated[Repo,
...]`, a variable's annotation), made by the class (`r = Repo()`, `Repo().save()`, and each part of `r, o = Repo(),
Other()`), an attribute every class-body declaration, dataclass
field and `self.x = ...` of its classes agree on (`self.repo.save()`), a function's declared return, and a method's
called on `self`, `cls` or its class by name (`make().save()`, `self.load().save()`, `Repo.load().save()`, `-> Self`,
or the type variable its `self` or `cls` is declared by, `def m(self: T) -> T`, 0.5.6, one imported not read, a limit;
never a generator's or a coroutine's call; a limit: a method's called on any other object, a declared or a constructed
one's, is not read, so `b.step().go()` on `b: B` stays unresolved, 0-2 calls a repository, measured), a function at the
module's top with no return annotation where every `return` gives one class by these rules (`def make(): return
Repo()`, a module's singleton, another such function's call, `import_module("a.b")`'s module), or the class itself
where it returns a class here or a type alias of one (`def kind(): return Repo`, so `kind().create()` is
`Repo.create`; a name outside the repository is not read, as it may be a function; a name bound only under
`TYPE_CHECKING` is read as bound, as every call and member read reads it, though CPython raises NameError, a limit), a
`return` of None none, never through a decorator but `staticmethod`, `classmethod`, `functools.cache` or `lru_cache`, a
name the module binds again, a generator or a coroutine (a method's undeclared return is not read, a limit: an override
may return another), a name defined several times only where each definition gives it (0.5.6: one whose return is not
read leaves the call of no class, where an earlier one answered for it; `@overload` stubs declare the definition after
them, as the one an `if TYPE_CHECKING:` holds declares the one its `else:` runs, 0.5.7; one that returns only None says
nothing, and `make = other` after a `def make`, or an import or a loop that binds a method's name again in its class
body, leaves its call of no class), a pytest fixture's declared return or yield for the test requesting it, or with no
annotation what it returns or yields (`Iterator[Repo]`; pytest's own fixture's object is outside; none
where pytest may pass the parameter a value not read: a `pytest_generate_tests` hook in its file or a conftest.py above,
a `parametrize` mark imported or given names that are no literal, and, for a fixture's parameter, any of these or a
`parametrize` of its name in a file the fixture serves, each reaching its own by imports and each below a conftest.py
among them; a hook a plugin defines and a mark a call returns are not read, a limit), a module's object one bare
constructor makes once at its top (`REPO = Repo()`, bound once, under no condition), a loop's element of a declared
container (`for r in repos` over `list[Repo]`, a dict's keys, `.values()`, `.items()`) and a `with`'s target by its
context manager's declared `__enter__`. A tuple or list target given a tuple or list display of as many parts, no star
on either side, binds each part as an assignment of its own would (`a, b = Repo(), Other()`, `self.a, self.b = repo,
[]`, nested ones alike), in a function, a class body or a module's top; any other unpacking (`a, *b = ...`, `a, b =
pair()`) binds its names to no class known. A type alias bound once at a module's top, under no condition, with no
star import or `global` that may bind it again, reads as its class where it annotates, here or through an import:
`Alias = Repo`, `Dep = Annotated[Repo, Depends(get)]`, `Alias: TypeAlias = Repo`, `type Alias = Repo`, and a union's
(`Either = Repo | Other`) as the union declared in its place; so does an alias of an alias (`Store = Alias`), as deep
as the chain goes, each step bound so, a union's part too. Where the alias is the class itself (the first three, and a
chain of them), `Alias()` is a call of `Repo`, as `Repo()` is, beside a `read` of the alias's variable, so `callers`
of `Repo` and of its `__init__` list it, and `Alias.load()` is `Repo.load`, as CPython runs them; a `type`
statement's, a union's and `Optional`'s alias raise when called, so their calls reach the alias's variable alone. An
alias of a subscripted generic (`list[Repo]`, `type[Repo]`), of a builtin or of a string reads as before. Limits,
named: an alias of an alias's or of a variable's value's member (`Inner = Alias.Inner`) is not read; a member the class
lacks, read directly (`Repo.missing`), is one `read` of `Repo`, the member dropped, where read through an alias or a
returned class (`Alias.missing`, `kind().missing`) it is `unresolved`, though CPython raises AttributeError for both
(review round 3 of 0.5.3, `Alias.missing` older than 0.5.3, `kind().missing` new in it, as 0.5.2 gave it no record); an
alias of a name outside reads as that name does, so a call through it gives what the direct call gives (`loads =
json.loads`: `external`, beside the read of `loads`); and a class whose base is an alias (`class Sub(Alias)`) reads that
base as one outside, so `Sub().save()` is `external` where CPython runs `Repo.save` (measured for 0.5.3: 19 classes in
the standard library, none in site-packages, adk-spec, adk-review or codegraph). A variable bound to a function's return
of a class (`K = kind()`) is called as the class is, `K()` a call of `Repo`; `__name__`, `__mro__` and the other
members every class holds, read on the class itself (`cls.__name__`), are no use, as those every object holds are,
`self.__dict__` among them (a limit: a class all of whose classes up its method order but `object` declare `__slots__`
naming neither gives objects with no `__dict__` or `__weakref__` and is itself without `__weakref__` (CPython 3.14:
AttributeError), and their reads are no use all the same (review round 3 of 0.5.3, measured: round 2's change touched no
record of the corpora)). Where each binding gives a declared class but not one (`n = Email()` on one branch, `n = Sms()`
on the other), the member is each class's as `lookup` gives it: `ambiguous` between two definitions or more, their ids
its `candidates`, a "may" answer as an import two files answer is, each a call's `callers` list, or `local` where they
are one (a method each inherits), a class whose object lacks the member adding none (it raises there), and where none
here holds it, outside where a class is outside, else unresolved; a value of no class read here gives none, nor does a
member past an attribute of each class (`n.billing.charge()`, none in the corpus). A declared union of classes, a
parameter's or a function's annotated variable's (`bill: Billing | Card`, `Optional[Union[Billing, Card]]`, quoted or
not), is read as its classes bound on branches apart are (0.5.1, adk-review's ask, amb #1294): `bill.charge()` is
`ambiguous` between `Billing.charge` and `Card.charge`, each method's `callers` listing it, `Billing | Billing` is
`Billing`, and a union of Python's own types is Python's own. A union naming typing's `Self` or `Any`, or `Optional` of
two, gives no class, and a test's parameter so declared, or declared as a union in which no class settles (`Config |
dict`), takes its fixture's value as an undeclared one does. Limits, named: a declared return's, an attribute's, a
module variable's or a container element's union (a union alias's in a
return or an attribute too; one a container's element names is read), and `type[A] | type[B]`, give no class, and a
test's parameter whose union names a `TypeVar` or a variable here takes no fixture's value. A patch of a member no class
of the object defines is kept, `unresolved`, as on one class's object, and so is one on a fixture's value,
  or of a name the module a fixture's or a function's object is lacks (0.5.7). A class that
lacks the member but defines `__getattr__` here may answer it, so the object is of no class known and a patch of it runs
(a subclass that defines it is not weighed). A variable declared `x: Billing | Card = Billing()` holds a `Billing`, as
`x: Billing = Billing()` does. A member of an object of a type of Python's own is no use, never outside, as `",
".join()` is (codegraph 0.5.0, the owner's approval of 2026-12-15, adk-review's yes on the shape in amb #1258), where
every binding that may reach it gives one: a literal, a display or a comprehension (`x = []`, whatever the module binds
`list` to), a builtin type declared (`d: dict`, `d: dict[str, int]`) or made (`dict()`, `dict(x)`, `dict.fromkeys(x)`),
a builtin function's result CPython documents as its own type (`open()`, `sorted()`, `vars()`, `len()`, ...), what the
standard library's `re.compile`, `re.match`, `re.search` and `re.fullmatch` give (final types), a function's declared
builtin return (`-> bytes`), an attribute every assignment of which is one (`self.items = []`), or a module's name one
binds once at its top (`NAMES: list[str] = []`, `TABLE = dict()`); where the object may be a subclass's (declared, or
made by `str(x)`, `bytes(x)`, `int(x)`, `float(x)`, `complex(x)`, `repr(x)` or `format(x)`, which give what the value's
own method returns) and a class here below that type, by its bases on up, defines the member called, the call stays,
unresolved, a lead (adk-review's rule: a `CaseInsensitiveDict(dict)` that defines `get`), and a read is no use; a test
file's such class counts only where a way leads its object to the call, as a test's override is weighed for a
dispatching call. Never a logger (`logging.setLoggerClass` may make it a class here's), an object declared `Mapping`,
`Iterable` or `Sequence`, which a class here may implement, nor one of `object` or `type`; and what a member of Python's
own object returns (`d.get(k)`) is of no class known. Any other builtin function's result (`next(it)`, `getattr(o,
"a")`, `max(items)`, `type(o)`, `__import__`) may be an object of a class here: a member's call on it is kept,
unresolved (0.4.1 dropped it). Never by a call past it (`Repo.load()`, a classmethod's or an outside factory's
undeclared result, is of no class here). A module `importlib.import_module("a.b")` or `__import__` names, and a name
bound once to `import_module("a.b")`, a function's local or the module's own, or a call of its result
(`import_module("a.b").f()`, where the file's imports make the callee importlib's: a method or a function here of the
name is not), as that module (CPython's answer); any other `import_module` result, a name bound twice or to no literal,
is of no class known, never outside, as the module may be a file here, and so is a value declared `types.ModuleType`
(a parameter, a variable, `cast(ModuleType, x)`; `ModuleType("m")`'s object is outside, a class here so named that
class, a type alias of it, `Mod = ModuleType` or `type TS = ModuleType`, alike), but for a function or a fixture at
the module's top declared `-> ModuleType` whose returns all name one module, read as an undeclared one, and a test's
or a fixture's parameter declared `ModuleType`, which takes the requested fixture's value as an undeclared one does;
the object `typing.cast(T, x)` (declared a `T`),
`copy.copy(x)`, `copy.deepcopy(x)` and `dataclasses.replace(x, ...)` return, of `x`'s class, and the one `with
contextlib.closing(x) as y` binds, `x` (as `with y as z` does, `y = closing(x)`), by the callee's dotted name as the
file imports it, of no class known where a class here defines `__copy__` (`__deepcopy__`), `__reduce_ex__` or
`__reduce__` or the argument is not read, never outside; a member `getattr(x, "m")` names, and one `hasattr(x, "m")`
asks for or `getattr(x, "m", default)` reads only where its module or its object's class may hold it, as Python answers
False or gives the default (0.5.6; called on the spot, `getattr(x, "m", default)()` is the call `x.m()`); a patch's
target, a `read` of what `mock.patch("a.b.c")`, `mocker.patch("a.b.c")`, `monkeypatch.setattr("a.b.c", value)` or
`monkeypatch.delattr("a.b.c")` names, read as `mock.patch` reads it (the longest module, then its names and members), or
of the member `patch.object(x, "m")`, `monkeypatch.setattr(x, "m", value)` or `monkeypatch.delattr(x, "m")` names, read
as any member is, where `unittest.mock` or the `mock` package binds the callee by every import of it, or pytest passes
its own `monkeypatch` or pytest-mock's `mocker`: a patch reads its target and replaces it, never calls it, and one a
module binds no way, or a class here does not define, is kept, `unresolved`, as entering the patch raises AttributeError
(CPython 3.14), unless the patch is told to make it or let it be (`create=True`, `raising=False`): it then runs, and is
no use, where only the target's last part is missing. Past a function or a variable a name stops there where its value's
class is not read as above, so a use reaches the deepest definition it can. A member no class here defines is outside
the repository where a base is, as Python finds it there; unresolved otherwise. Of the special methods Python runs where
no code names them, a call of a class (`__init__`, `__new__`) and a `with` over an object of a class known here
(`__enter__`, `__exit__` and their async kin) are read; a limit, named: a `with` over any other object, an operator (`a
== b`), a loop (`__iter__`), a builtin (`len(shop)`) and a call of an object (`shop(1)`, kept as a call no graph
resolves) are not, so such a method's `callers` are only those that name it (measured
on 2026-12-25 against the calls that ran in five projects' tests: 0 to 2 more calls in each of the owner's
repositories). A call or a decorator whose name goes on past the definition it reaches (`f.cache_clear()`,
`logger.info()`, `self.writer.run()`, `Model.model_validate()`,
`@app.get("/")`) reads that definition and calls what no graph resolves, so it is never among the definition's callers,
nor a call of a class's `__init__`. A call of what cannot be known (an untyped parameter's member, a local bound
otherwise, a callee that is no name) is kept, `unresolved`, by its name as written, so `callees` is "at least"; a
builtin's call, a literal's method (`", ".join`) and a local's own value are no use, as they reach no code here. Calling
a class runs its `__init__` and `__new__`, which `callers` reads; a call that dispatches may run each override
(`self.step()` in a base, a subclass's `step`), one in a test file only where its object may come: where a file reaches
both the call's file and the test file, by imports (a module a string imports among them) and fixture requests, on
through each, each file reaching itself. So a fake runs for a call in its own file, one that imports it or requests a
fixture that does, the base's own code its test subclasses (`self.unknown_decl()` in `_markupbase`, a test's
`EventCollector`), and code a test hands it to (`save(Fake())`); never for a contract test no way joins to another test
file's fake (task-service's `repo.add(...)`, adk-review's one wrong caller of 40 sampled). Where the call's side or the
fake's reaches a file not parsed or a fixture request no fixture here answers (a plugin's, one `pytest_plugins` names),
it may be handed anything, and every override stays. On the standard library, 68,382 of 88,794 such dispatches go, 2,635
of library code's 2,640 stay. `possible_callers` lists apart, as leads, never callers, the calls resolved nowhere whose
name as written ends in the definition's (the class's for its `__init__` or `__new__`), in its own file, each file that
reaches it by imports (on through each, an import taking another definition of its file alone not counted) and each file
holding one of its callers: `def load(r): r.get_user()` in a file that imports `Repo`. A read of a method marked
`property` or `cached_property` (`c.size`, `self.total.get(k)`) runs its getter, so it is among `callers`, and the
getter among the reader's `callees`, the record still a `read`; a setter's write is no use. `protocol_callers` lists
apart, as leads too, the calls that reach a `typing.Protocol`'s method where the asked method's class defines, by
`lookup`, every member the protocol declares (each name its body or its protocol bases define or annotate, but typing's
own): a call through `Sized.size` runs the `size` of whatever object it is given, `Box.size` for a `Box` that meets
`Sized` and names it not (CPython 3.14). One `callers` holds already (a class naming the protocol as its base) is none,
nor is a protocol's own method.

Measured at HEAD (December 2026) on codegraph, adk-spec and adk-review, built with no configuration: of the call sites
that can reach repository code (all but the 17-33% outside it; codegraph's tests read its `src` package as outside with
no `config`), 60%, 63% and 55% resolve to a definition (66%, 67% and 58% before 0.4.1 read a call past the definition it
reaches as unresolved: 2-4% of all call sites). Of all call sites, 35-53% resolve by a name of the module or an import
(measured before that, 1-3 points fewer since), 1-7% on `self` or `cls`, 1% on a declared type and under 1% on a
constructor's object; unresolved are calls of a local bound otherwise (9-18%), an untyped parameter (2-9%), an object a
function returns (3-5%: a function's declared return type was not read then), a callee that is no name (3-5%) and a
call past the definition it reaches (2-4%). A build takes about twice as long as with no uses, and its JSON is 4-7 times
the size. 0.5.0 reads the classes above, item 1: of all call sites, those resolved nowhere fell from 35.3% to 30.0% on
adk-review,
31.7% to 21.5% on adk-spec and 27.8% to 24.6% on codegraph (most to code outside, pytest's fixtures' objects among
them), and the standard library's build took 2-4% longer. Several declared classes for one name as candidates resolved
44 calls of the standard library, site-packages and five repositories that were resolved nowhere: 11 ambiguous, 18 to
one definition and 15 outside. A builtin container's subscript read as the builtin made 1,920 calls of its methods no
use, those resolved nowhere then 22.1% on codegraph, 20.9% on adk-spec and 28.9% on adk-review. Python's own receivers
made 10,231 calls of the seven corpora no use (5,821 of the standard library), 154 of them outside before, and kept 397
more resolved nowhere (298 a builtin function's result, 99 a declared builtin a class here below it defines the member
of): calls resolved nowhere then 17.2% on codegraph, 17.0% on adk-spec and 26.3% on adk-review.
0.5.0 names the classes made inside functions, item 5: 6,022 in the standard library, 36 in site-packages, 46 in
adk-review, 11 in adk-spec and 6 in codegraph, each by the name CPython's own compiler gives it (`co_qualname`, checked
over the standard library and site-packages whole). Their code's uses moved to them, 14,068 of the standard library's
uses and 62 of adk-review's now reach one, and no other record moved but uses resolved through one (its object, a
class below a base, an attribute holding one), and 16 calls of a declared builtin's member a test function's own
subclass of it defines, kept unresolved by adk-review's guard where a way leads that class's object to the call (13
of the standard library's, 1 of codegraph's, 2 of adk-spec's; weighed so, 117 others came back to no use, 111 of
them codegraph's under its test_concurrency.py's `SlowDict(dict)`). The standard library's build took 9.7% more CPU,
best of nine runs a side at a load of 4-7 (9.41 s and 10.32 s, against 9e0ef6b; the medians 10.75 s and 11.22 s, 4.4%
more).

### pytest fixtures

A test that requests a pytest fixture runs it, so the request is a use too, of kind `fixture`, resolved as pytest 9.2
resolves it (each rule checked with its `--fixtures-per-test`): a fixture is a function its module's imports make
`pytest.fixture` or `pytest_asyncio.fixture` mark, with or without a call, or a call of either given no function and
bound to a name at the module's top (`module_fixture = pytest.fixture(scope="module")`, then `@module_fixture`), known
by its `name=` or the name its module binds it by; a parameter of a test (a `test*` function, at the top or in `Test*`
classes, of a file the caller's rule marks a test) or of a fixture requests the fixture of its name, and so does a
`pytest.mark.usefixtures` string on a test, a test class, a class a test class inherits from (wherever it is defined, as
pytest gives a class's marks to each class below it) or a test module's `pytestmark`, and a mark bound to a name at the
module's top where the name is applied, as a decorator or in a `pytestmark`. A module's or a class's mark is looked up
from the class of each test below it, as pytest looks it up from each test: it is the module's or the class's request
where that class finds what it finds, and that class's, at its first line, where it finds another. So does
`request.getfixturevalue("name")` in a test's or a fixture's code (a function nested in it among it), at the call's
line, resolved as its own parameter of that name would be, and none for a name a `parametrize` gives as a value, which
the call returns: only for a string literal that is a name, by position or as `argname=`, and only where `request` is
the definition's own parameter, which pytest passes its own `request` (a fixture here of that name, which pytest 9.2
refuses, makes it none), bound nowhere else in its code (amb #1247, yes in #1249).

The nearest answers: the test's class and its bases, in Python's method order (C3, from the bases as written), each
class around it with its bases, its module (what it defines or imports, a star import passing a fixture on by the name
its module binds it by, never by its `name=`), then conftest.py in its folder and in each folder above, up to the folder
of the file that configures pytest (its default `confcutdir`), else the top; a fixture requesting its own name takes the
next one up. Where a class up a test class's bases writes a base that is no class here before one that is, Python's
order may hang on that base's own bases, never read, so a name two of the classes here define, neither a base of the
other, is unknown. A name the module binds two ways, a definition and an import of it, or a definition and a star import
run after it, is unknown, as for any name: Python, and so pytest, keeps the last binding, which is not followed. An
unknown name's request is `unresolved`.

Not requests, as pytest reads them: a parameter with a default, a positional-only one, a method's first, the arguments
`mock.patch` and Hypothesis's `@given` fill, and a name a `parametrize` mark gives as a value (one bound to a name at
the module's top, one a module's or a class's `pytestmark` gives to every function in it, and one a class's mark gives
to every function of each class below it, wherever the class is defined, among them), never one it passes to the fixture
of its name (`indirect=True`, or in its `indirect` list; an `indirect` written any other way keeps every request).
pytest's own fixtures (`tmp_path`, `monkeypatch`, `request` and the rest) reach nothing; a name no fixture here answers
is `unresolved`, a plugin's or one `pytest_plugins` names, which are not followed.

An autouse fixture is one use by each test module's own code in its scope, at line 1, or by a test class: a use by a
test module's or class's own code stands for every test in it. A fixture's `name=` that is a string but no identifier is
a name no request can give, so the fixture answers none, and only its autouse runs count, by its function's name, so
that no text of the string enters the graph. So `callers` of a fixture are the tests and fixtures that request it, and
`used_by(..., tests=True, transitive=True)` walks through a conftest.py fixture to them, as it walks every test file's
code with `tests`.

Limits: a fixture's own requests are read from where it is defined, where pytest reads them from each test using it
(none of seven repositories differs), its `request.getfixturevalue` calls too; `request.getfixturevalue` of a name made
as the code runs (adk-review's three calls, each of a parameter `clone`), in a helper pytest never calls, or where
`request` is bound again in the code, is not read; a fixture's `name=` that is no literal is read as none, the fixture
known by its
function's name; the file that configures pytest is taken as the nearest one up from the test, so a run pytest
configures from a folder above it reads more conftest.py files; a parameter of a `test*` method of a `unittest.TestCase`
class is read as a request, which pytest never passes (140 unresolved in the standard library, whose helpers fill such
parameters; none in the seven); and a `test*` method a test class inherits is read for the class defining it alone: one
a class that is no test class defines (a mixin of tests) requests nothing, one a test class defines is looked up from
that class, so a class below it that defines a fixture of the name is not reached, and a test class whose every test is
inherited has no autouse use of its own (one instance in ten repositories: arjancodes-examples' `PaymentContract`, whose
four tests three test classes inherit, 12 requests of each class's own `method` not read); and, each checked with pytest
9.2 and found nowhere in the ten repositories, these read another fixture than pytest's or none: a class fixture
requesting its own name where a base class defines it too (pytest skips the base's copy for the conftest's), a conftest
autouse fixture a test class overrides by a plain fixture of its name (the module still reads the conftest's, the
class's is not read), a stored mark or `fixture(...)` call imported from another module, `fixture` bound to a name with
no call, and a fixture made by assignment (`x = pytest.fixture(f)`).

Measured on 40 commits each of seven repositories (33 of task-service), the test files changed with a commit or its next
three that impact reaches by definition rose from 84% to 90% in adk-spec, 80% to 86% in adk-review and 43% to 74% in
task-service, and stayed in four.

### The golden cases

The cases both tools run are in `tests/golden/resolution.json`: imports (a case's configuration among them), the
definitions they reach, members, calls (`callers`, `callees`), fixture requests and what a change breaks (`head`, the
files after it, and `broken`, what `diff` gives), each checked against CPython, pytest's `--fixtures-per-test` or by
reading, each call case standing for a real call.

## Several repositories at once: codegraph_rag

`codegraph_rag`, in the same distribution, answers questions about a workspace: a folder of git repositories (every
child folder that is one, a second working tree of one skipped), with an optional `codegraph-workspace.toml` that names
repositories first (found elsewhere, or a child folder under another name), each with the files it withholds and what it
exports, and leaves folders out; every folder left out is said, one that may not be searched for a repository and a
repository git lists no Python file in among them. A workspace or a manifest that cannot be read, or a manifest not
UTF-8 or nested too deep or too large to read, is an error naming it; a repository's pyproject.toml or uv.lock so is
read as one that does not parse. A repository it
names inside another is read by it alone: the outer repository's imports into it are not followed, and a finding says
so. It reads the repositories, never writes them: no git call it makes takes an optional lock, fetches
(`protocol.allow=never`) or runs a program a repository's configuration names. A file it reads is never one reached
through a link, at its own name or at a folder on its way that leads out of the repository, nor one that is no regular
file (a named pipe, a socket): each is listed unread, with why. It keeps its caches in
`<workspace>/.codegraph/rag.*.json`: each repository's graph and words, and each file's facts and words by a hash of its
text, so a re-open parses only the files whose text changed, and a document edited alone, which has a label of its own,
builds nothing else again. The links between repositories come from one more build of each consumer with its
dependencies' files, under the repositories' names: a process that keeps its workspace and opens it again with it
(`previous`, as the MCP server does) holds those files' facts in memory, never on disk, so a consumer's links built
again parse only the files whose text changed too, from the second build in the process on. A repository's graph or
words past what a reader takes (256 MB), or a cache that could not be written (a folder made read-only, say), is
built again at every open, or, for a history or copies' fingerprints, which no open builds, when asked again, and a
`cache` finding says so until a later save of it is written: the MCP server's next call says one its questions could
not write, and the command line, which opens once, says it on stderr after the answer. The files to parse are
parsed on a pool of Python 3.14's interpreters where they are 20 or more and hold more than a million characters, an
interpreter a million up to the CPUs.

### Python API

```python
from pathlib import Path

from codegraph_rag import (
    Workspace,
    bump,
    callees,
    callers,
    connections,
    context,
    dependents,
    duplicate_groups,
    duplicates,
    find,
    impact,
    impact_of_diff,
    path,
    similar,
)

workspace = Workspace.open(Path("~/work").expanduser())
dependents(workspace, "shared")  # who declares shared, by which pin, how far behind its HEAD each pin is
impact(workspace, {"shared": ["src/shared/models.py"]})  # what the change reaches here and in each consumer, and when
impact(workspace, {"shared": ["src/shared/models.py"]}, commit=sha)  # whether each git pin already holds the change
# (ValueError for a commit git may not be given, a space or a leading '-', or one holding a control character)
path(workspace, "service/service/api.py", "shared/src/shared/models.py::Order")  # import by import, with lines
connections(workspace, "shared/src/shared/models.py::Order")  # every connection, typed, both ways, across repositories
callers(workspace, "shared/src/shared/models.py::Order.total", transitive=True)  # who calls it, and on, nearest first
callees(workspace, "service/service/report.py::page", transitive=True)  # what it calls, and what those call, downward
impact(workspace, {"shared": ["src/shared/models.py"]}, symbols=["src/shared/models.py::Order.total"])  # by definition
impact_of_diff(workspace, "shared")  # the uncommitted work's, by the definitions its changed lines touch
impact_of_diff(workspace, "shared", "v1.2..HEAD")  # a range's, and whether each git pin holds its end
bump(workspace, "service")  # what the next bump of each of service's git pins breaks in its code
bump(workspace, "service", "shared")  # its pin on shared alone
find(workspace, "where are orders written to disk")  # files and their definitions, best first
context(workspace, "where are orders written to disk")  # the definitions' code, lines and neighbours, for a model
duplicates(workspace, "shared/src/shared")  # its code's copies elsewhere: exact, renamed or near, per other folder
duplicate_groups(workspace)  # every group of exact and of renamed copies, a class's methods folded into it
duplicate_groups(workspace, within="shared")  # those with a member in a repository, a folder or a file
similar(workspace, "shared/src/shared/models.py::Order")  # definitions like it, by words and imports, with scores
```

### Ids, pins and what every answer holds

Ids are `<repo>/<path>` and `<repo>/<path>::<Name>`, as `find_code` (`find`) gives them; one that names nothing
exactly is refused, naming what it may be (a misspelt name, its file's names closest to it, then the name's
definitions in other files), and never taken; a name in a file that was not parsed is said not known, with why. A
consumer's pin says when a change reaches it: a folder (`path`, `editable`, a uv workspace member) at once; a git
commit once the commit holds it, else on its next pin bump; a version from an index on a release. What crosses
repositories is found by codegraph's own resolution, never guessed: an import two repositories answer stays ambiguous,
and an import of a repository the consumer declares no dependency on is a finding, never a link. A repository's imports
read as outside that a file of its own would answer, were its folder on the path (`graph.off_path()`), but one a link
follows into another repository, are one `off_path` finding a repository: a lead to configure (pytest's `pythonpath`, a
packaged project), never a link, which every answer that follows imports or uses is at least of. Every answer says what
it is "at least" of, first, after its counts. Each list of an answer in text shows its first 30 lines, or fewer where
the whole answer would not fit otherwise (said after its first line, where a list was cut so; a `limit` asked is kept),
and counts the rest, paged with `limit` and `offset` (`--limit`, `--offset`), so a long list never pushes out the next,
and what the answer is at least of shows on every page; JSON holds every record whole.

### `impact`

`impact` lists the repository the change is made in first, then the soonest the change reaches, and every repository's
tests to run (the answer by file's) before any long list, each repository's under its reach (`service (on the next pin
bump)`: its tests run the code its pin holds until then). `impact`'s chain of imports names the definition each import
takes, one import a line (the one that reaches the file, from a file listed above it: `service/api.py:1, 2 imports away:
takes Big from service/orders.py`), the chain whole with `detailed` (`--detailed`).

`impact` also lists, apart from the tests the graph finds, each other test that names a changed module by its dotted
name in a string (`import_module("shared.models")`, `mock.patch("shared.models.Order")`), once, at its first such line,
in each repository the change reaches and each whose pin names a changed one: this list reads the string as text, never
resolving it, so these are to check. The graph's uses resolve such a string too, `import_module`'s and a patch's, so
where `impact` is given definitions, a test that names one of them so is in the answer by definition as well (below);
the list leaves out only the tests the answer by file holds, as it did.

And, apart again, the documents to check: each Markdown file git lists in a changed repository whose code spans or links
to Python files name a changed file or a definition in it (`Order.total`, `src/shared/models.py`,
`[text](src/shared/models.py#L1)`), at its first such line; given definitions, only those naming one of them, one inside
it or the class holding it. A span or link counts only where it names one definition or file exactly (a link read as a
path is, its anchor left out), a bare method only where its class is cited in the same section or one holding it, and a
bare word (`run`) only where its file or another of its definitions is. Measured on 1,010 commits of three repositories,
0.12 of the documents listed changed in the same commit (0.24 within the next three), and 0.73 of the documents a commit
changed were listed. A document's words never enter the search index.

Last, under a heading of its own, it lists up to five files of a changed repository that its history says usually change
with the change (`RepoImpact.changed_with`, each with the commits that say so): changed together in two or more of its
last 1,000 commits, and in half or more of those that changed the changed file, a merge and a commit of more than 30
Python files left out; never a file the answer lists already. History is read only when an impact asks, and kept by
HEAD's commit; it is never mixed into the graph's answer. Replayed on 454 commits of three repositories, each rule mined
from the commit's ancestors alone, it listed for each change 0.34 files that changed with it against 0.9 that did not,
found a file the graph missed in 35% of the commits, and raised impact's recall from 0.56 to 0.62.

### `connections`

`connections` takes a file, a definition, a folder (`repo/path`) or a repository and lists, by kind, what it imports and
what imports it (each with the definition the import takes, through re-exports too), the tests that reach it, its bases
and subclasses, what a method overrides and where it is overridden, what it calls and uses and who calls and uses it
(the tests apart, as for imports), and a repository's pins; a definition's calls are its own code's, and a folder or a
repository adds up its files', leaving out the edges inside it; an id that names none of these exactly is refused with
what it may be. It answers the groups asked for alone with `groups` (`--group`), each one of the names
`query.GROUP_NAMES` holds, which the command takes as its choices and the MCP tool's schema as an enum.

### Search: `find` and `context`

Search ranks by BM25 over names, comments and docstrings with one step along the import graph, a test counting for half
unless asked for (`--tests`), and the files defining a name the question spells exactly first, where at most three do;
measured on 170 commits of three repositories, a changed file was in the top 10 for 98% of the commit messages, and a
name asked for was its defining file's first for 100% of bare names (`.github/skills/rag-benchmark`). `find` names
each file's best definitions at their first lines (`workspace.py - Workspace.open:88; _Open.workspace:277`).

`context` names, under the first snippet of each file, its neighbours and the tests that reach it (four, the rest
counted), and gives each line once: a definition whose lines overlap a snippet given from its file, a class after its
method, is skipped. Each snippet's heading is its id and its lines (`## shared/src/shared/models.py::Order (lines
1-5)`).

### One repository's search: `codegraph_rag.repository`

For a tool that builds the graph of one repository itself and keeps its own caches (adk-spec's ask, amb #1316): the
same search as `find`, with no workspace and no git. The caller passes the texts and stores what it keeps; the one file
read is this package's own source, once a process, for the hash a record's JSON is keyed by.

```python
from codegraph_rag.repository import indexed, ranked, record_from_json, record_to_json

held: dict[str, object] = {}  # the JSON values the caller kept, by path: none the first time
kept = {p: one for p, value in held.items() if p in sources and (one := record_from_json(value, p, sources[p]))}
made = indexed(sources, commit=sha, config=config, unread={"keys.py": "withheld: a key"}, kept=kept)
held = {path: record_to_json(one, sources[path]) for path, one in made.records.items()}  # JSON values to keep
for answer in ranked(made.graph, made.words, "where are orders written to disk", limit=12, tests="left out"):
    print(answer.rank, answer.path, answer.why)  # 1 shop/store.py defines `save`
```

- `indexed(sources, *, commit, config=None, unread=None, kept=None) -> Indexed(graph, words, records)` parses each
  file once, for the facts `build` links and the words the search reads (`build`'s own graph, with `extracted`): the
  texts by path as git lists them (the caller's, a secret-shaped span replaced in place, may be given), the
  configuration's as `build` takes them, the files withheld (listed unparsed with the caller's words, never parsed nor
  indexed), and the records kept, used as they are, so only the others are parsed (on a pool of interpreters where
  they are many, as a workspace's are). `records` holds every file's record but those withheld, by path.
- `ranked(graph, words, text, *, limit=10, tests="demoted") -> list[Ranked(rank, path, why)]`: the files `text` names,
  best first, as `find` ranks them, by the graph's own paths; `tests` is `"demoted"` (a test counts for half, `find`'s
  default), `"left out"` (the others' order kept, ranked from 1) or `"as code"` (`find --tests`). `why`, in the
  library's words: `` defines `save`, `load` `` (the definitions the question names, best first, at most three), else
  `mentions disk, journal` (the question's words its names, comments and docstrings hold), else `` imports `a/b.py` ``
  or `` imported by `a/b.py` `` (the file next to it by import whose definitions the question names, which lifts it).
  `ValueError` for a limit below 1 or another `tests`.
- `record_to_json(record, text)` gives a file's record as a JSON value under its key: its path, a hash of the text,
  `VERSION`, and a hash of Python's version and of the code that makes a record, in JSON's own shape (lists, and
  dictionaries of its own), so it reads back kept in memory or pickled as well as through JSON;
  `record_from_json(value, path, text)`
  reads it back field by field, each of its type, or None where the key or a field differs, or where this process
  cannot read its own code's source (a zipapp), so a record of another release, code or text is made again.

The search is the workspace's, by the same functions (one rule for both, never a copy): for the same repository the
same files in the same order as `find` (`tests/rag/test_repository.py`), and replayed on codegraph's history with each
commit's subject the question and the graph built at its parent (212 requests, measured), every answer was the same
before and after. Measured on adk-spec's 159 files, `indexed` took 0.54 s against 0.78 s for `build` and the words
made apart, and 0.24 s with every record read back from its JSON; a question, 10 ms.
`import codegraph_rag.repository` loads codegraph and the modules a record is made by: the package's names are
imported at their first use.

### `callers`, `callees` and `impact` by definition

Who calls a definition, and what a change to it affects, are read from codegraph's uses: inside a repository, what its
graph's `callers` and `used_by` answer; across repositories, each use of a consumer's that its own graph found outside,
as its build with its dependencies resolves it (kept beside the links: an answer of the consumer's own stands, and two
repositories that answer stay ambiguous), and the overrides and the `__init__` a call may run in another repository.

`callers` lists who calls a definition (or a file's, a folder's, a repository's), directly or on through their callers
(`transitive`, or `max_depth` calls away at most), nearest first, the tests left out unless asked, each with the call
that makes it a caller (`report.py::page, 2 calls away: line 9 -> report.py::summary (as summary)`, leading to a
caller listed above it; the whole chain with `detailed` and in JSON), and apart, the code that reads it as a value
without calling it (`pool.map(chunk, rows)`: a callback passed on, a `key=`, a registry), which may run it later where
no graph follows; never the read half of a call written past it (`chunk.cache_clear()`), which calls what it holds.
Where the tests are left out and only they call it, the answer says so (`No caller outside the tests, 2 in them; ask
with tests for theirs.`), counted in `Callers.test_callers`. Where the definition is a special method Python runs with
no code naming it (`__len__` for `len(shop)`, `__eq__`, `__call__`), `callers`, `impact` by definition and `connections`
say so in what the answer is at least of (0.5.6, `connections` since 0.5.7), as codegraph reads such a run only for a
call of a class and a `with` over an object whose class it knows; `__exit__` and its kin are said so too, for a `with`
over any other object.

`callees` answers the other way: what a definition's code (or a file's, a folder's, a repository's) calls, directly or
on down (`transitive`, `max_depth`), across repositories, a call of a class running its `__init__`, and a dispatching
call with each override it may run, saying how many where any may (`dispatches: 2 overrides may run instead`; JSON's
`dispatch` marks every dispatching call, as codegraph's `Use` does, and each step's `instead` holds the count, a
`CountedStep`); the calls no graph resolves in the code it reads are counted in what it is at least of, never callees.
A folder's or a repository's tests a runner collects are read only with `tests`; a file or a definition asked by name
is read whatever it is.

`impact` given definitions adds, beside the answer by file, which stays as it was, the answer by definition: the
definitions that may run or use a changed one (a class's methods, and the attributes a changed method sets, change with
it), transitively and across repositories, each with its chain, and the tests that reach them (each that calls or uses
one, or imports its file taking one or the module whole); and apart, each method that overrides a changed one, in this
repository or another, which a call dispatching to it may run instead (a test file's only where such a call may meet it,
codegraph's rule for a test's fakes): a lead to check that each still agrees, never a user, its count beside the others
(`RepoImpact.overrides`, each an `Override(changed, override, line)`). A call no graph resolves is never a caller:
counted in what the answer is at least of, and, where its name as written ends in a changed definition's and its file is
one either answer lists, listed apart as a possible caller, to check; one elsewhere is counted, as an object passed in
may run the definition there too. Replayed on 223 commits of codegraph, adk-spec and adk-review that change a function's
or a method's body (the changed definitions those whose lines the diff touches), against the files and tests the commit
or its next three changed: the answer by definition lists 3.2, 4.5 and 7.6 code files where the answer by file lists
8.1, 10.2 and 24.1, and 7.5, 21.7 and 7.6 tests where it lists 9.9, 30.3 and 11.6, at about its precision; it holds
0.09-0.16 fewer of the changed tests and 0.15-0.49 fewer of the changed code files (codegraph's the most: a file there
that imports any module runs the package, which imports every module). 97% of the code files it leaves out hold no use
of the code the change runs that a graph resolves, and no unresolved call named like it: they change with it as one
piece of work; of the tests it leaves out in adk-review, 30 of 48 reach it through a call no graph resolves. It says
what runs the change, and never replaces the answer by file.

### `impact` from a diff

`impact_of_diff` (`impact REPO --diff [REV]`, and the MCP tool of that name) reads the change from git's diff instead
of being told it: by default the uncommitted work against HEAD, staged or not, untracked files as added; given a
revision, the work against it; given `A..B`, the commits after A up to B, whose end is the change's commit, so each git
pin says whether it holds the change. Each changed line of code (a comment or a blank line outside a string is none) is
mapped to the innermost definition holding it, by the rule codegraph's `impact` reads (`codegraph.reach`, whose walk
`callers` and the answer by definition read too), on its own side of the change: the old text's read from git's objects,
so a definition the change removes is seen. Those definitions give the answer by definition and narrow their file's
importers, as `symbols` do. A file is followed whole where a changed line lies outside every definition (code that runs
at import, a module's docstring among it, as `__doc__` is read at run time), a definition it held is gone, or it is
added, renamed, binary or not parsed; a deleted file, one of another language and one whose code did not change
(comments, blank lines, its mode) are said and not followed. git reads it by its plumbing, never `git diff`, which
rewrote the index, with every filter driver turned off, no submodule asked and no missing blob fetched. Measured on five
codegraph commits: in each of their 18 Python files the definitions found were those a plain `ast` mapping of the
commit's diff found, but module constants, which codegraph keeps as definitions; 14 files were followed by definition
and 4 whole (two module docstrings, an import, a method the commit removed); git's part took 13-15 ms for a range, and
the command 0.2 s with a warm cache.

### What a pin bump breaks: `bump`

`bump(workspace, consumer, dependency=None)` (`bump CONSUMER [DEPENDENCY]`, and the MCP tool `pin_bump`) says what the
next bump of each git pin a consumer holds on a workspace repository breaks in the consumer's code, where `impact` says
only when a change reaches it. The consumer's graph with its dependencies' library files is built twice, as the links
between repositories are: once with the dependency's files at the pinned commit, read from git's objects (`ls-tree` and
one `cat-file --batch`, no filter run and no blob fetched), and once as the workspace reads it now, uncommitted work
included. codegraph's `diff` of the two gives the answer, its records on the consumer's own files kept, each with its
file and line: a use or an import of what the bump removes, a call whose arguments no longer fit (a misfit), an import
of a name the module no longer binds; and apart, the leads that may break (a candidate gone, a call no graph resolves
named like what the bump removes). A pin whose library files at its commit are those read now has nothing to check. A
commit the dependency's clone does not hold is said, never guessed: fetch it, then ask again. A pin by a folder takes
the dependency as it is now, and one by an index or a URL installs code not read here, so neither is checked, each said
so, as is one of a workspace made by hand rather than by `Workspace.open`, which holds no folder to read the commit
from. What the answer is at least of: the files not parsed, in the graph now and in the dependency's library at the
pin; the files never read for their names, at the pin and now; and the imports of the consumer, and of each dependency
checked, read as outside that a file of its own would answer.

```console
$ codegraph-rag bump adk_spec
What the next pin bump breaks in adk_spec: 1 pin(s), 1 checked, 3 break(s), 0 lead(s)
- codegraph, by git at 06e95526a4af: 3 break(s), 0 lead(s); codegraph's library at 06e95526a4af against codegraph …

At least: what this answer could not read
- adk_spec: 2 import(s) read as outside that a file here would answer were its folder on the path, e.g. …

Breaks on the next bump of codegraph at 06e95526a4af:
  adk_spec/adk_spec/workspace/graph.py:22 codegraph.model.stem_of: imports …/model.py::stem_of, gone after the bump
  adk_spec/adk_spec/workspace/graph.py:293 stem_of: calls …/model.py::stem_of, gone after the bump
  adk_spec/tests/test_graph.py:566 path_of: its arguments no longer fit …/store.py::path_of: missing name
```

Measured on clones of codegraph, adk-spec and adk-review, both pinning codegraph by git at 0.5.3: with develop's library
unchanged since, nothing to check, in 0.08 s; with `stem_of` renamed and a parameter `name` added to `store.path_of`,
uncommitted, it named adk-spec's three breaks above and none in adk-review, which uses neither, in 2.3 s and 3.8 s, two
builds each, so no cache file is kept for it.

### Copies and similar code

Copies are leads with scores, never links. `duplicates` takes a definition (a class with its methods), a file or a
folder, and finds each of its functions, methods and classes another holds `exact` (the same code: docstrings, comments,
formatting and decorators aside), `renamed` (the same code under other names and literals) or `near` (80% or more of its
5-node pieces of tree in common, the share given), a file or folder rolled up per other file or folder ("7 of 8
definitions are in ..."); code in tests only with `tests=True` (`--tests`). `duplicate_groups` keeps, with `within`
(`--within`), the groups with a member in a repository, a folder or a file, each whole. A definition is compared from 2
statements of logic for an exact copy and 3 for the others, a class's field declarations not counted, as smaller ones
matched any other of their form. `similar` ranks definitions by the words of their names and docstrings fused with the
imports both use (where it uses 3 or more). Measured on four repositories: exact groups 27 of 29 real copies and none
false, renamed 6 of 9 outside the tests, near about half, similar's top 3 a quarter relevant. Each definition's two
8-byte hashes, size, the names it uses that its file binds and, from 3 statements, its shape (a code for each node's
type, no name or literal) are cached per file beside the graph, by a hash of the file's text, never its text (the
renamed hash reduces a literal to its type); near copies are found from the kept shapes at the first question that
asks, held in memory, a file parsed again only where its text changed (measured: 1.2 s and 114 MB for 19,917
definitions in eight repositories, 3.7 s when each file was parsed again).

### Command line

From a terminal, or an agent's shell (`--json` for records), as `codegraph-rag` or, the same, `python -m codegraph_rag`:

```bash
python -m codegraph_rag -C ~/work repos
python -m codegraph_rag impact shared src/shared/models.py --commit abc1234
python -m codegraph_rag connections shared/src/shared/models.py::Order
python -m codegraph_rag callers shared/src/shared/models.py::Order.total --transitive --tests --limit 50
python -m codegraph_rag callees service/service/report.py::page --max-depth 3 --detailed
python -m codegraph_rag impact shared src/shared/models.py --symbol src/shared/models.py::Order.total
python -m codegraph_rag impact shared --diff  # or --diff REV, or --diff A..B
python -m codegraph_rag bump service shared  # what the next bump of service's pin on shared breaks
python -m codegraph_rag context "where are orders written to disk"
python -m codegraph_rag duplicates shared/src/shared --tests
python -m codegraph_rag duplicate-groups --within shared --offset 30
python -m codegraph_rag similar shared/src/shared/models.py::Order
```

### MCP server

As an MCP server, with the optional extra `codegraph-ast[mcp]` (read-only tools, each taking what its command takes;
the workspace is fixed when the server starts, and no tool names another folder): `codegraph-mcp --root <workspace>`,
the same as `python -m codegraph_rag.mcp_server --root <workspace>`, over stdio,
set up as under [MCP setup for Claude Code](#mcp-setup-for-claude-code). Each call reads the workspace again, from the
cache where nothing changed, so an answer is never older than the call; calls that come at once, as Claude Code sends
read-only tools in parallel, share one open. Every tool answers in text alone. The server's instructions tell the agent
when to use it: before changing or removing a definition (`callers`, `impact`), before a commit (`impact_of_diff`, with
the tests to run), before bumping a pin or changing an API other repositories read (`pin_bump`), and for any question
across repositories, `find_code` first for the ids; each tool's description starts with the words an agent looks for
(references, usages, affected code, breaking changes).

The tools, each with the command it answers as: `workspace` (`repos` and `findings`), `dependents`, `impact`,
`impact_of_diff` (`impact --diff`), `pin_bump` (`bump`), `import_path` (`path`), `connections`, `callers`, `callees`,
`find_code` (`find`), `code_context` (`context`), `duplicates`, `duplicate_groups` (`duplicate-groups`) and
`similar_code` (`similar`).
