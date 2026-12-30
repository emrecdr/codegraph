---
applyTo: "src/codegraph/**/*.py"
---

# The library's source

- Standard library only: `dependencies = []` stays empty. `build` reads no file; only `store` does I/O, and `store`
  imports `tempfile` inside its writer, so a caller that never saves never pays for it. `store` takes a folder as a
  `str` or any path-like, a `Path` at once (`path_of`; the audit of 0.4.0: a string raised TypeError); its every
  failure is a `StoreError`, a NUL in the folder's path among them, and `save` holds the graph's text once, the
  closing LF written apart from the bytes (`store._write`'s `end`; the read-only audit of 2026-12-23, review round 1
  of 0.5.5).
- No recursion over input. Statements are walked with explicit stacks (extract.py's `_Walker.walk`, `_blocks_of` and
  `_set_on`, syspath.py's `_statements`, uses.py's `pytest_facts`), an assignment's targets by uses.py's `_leaves`,
  which extract.py imports with `_blocks` and `_names`, and syspath.py those two, so that each walk is written once, and
  statements and expressions together by uses.py's `_Walk`, its stack four lists so that it makes few objects the
  garbage collector counts; a declared type and a callee are unwound with loops, a callee's written name from its
  last `uses.PARTS` parts, so a chain of calls is not unwound again at each call; a `sys.path` edit's folder is
  unwound one step at a time, at most `syspath._STEPS`; what a call that may return its argument gives reads one call,
  never one inside another, asked of the argument's bindings before any is read (`uses._Walk._argument_class`), and a
  module's fixtures through its star imports are read with a stack of generators (`link._Fixtures._bound`, the
  read-only audit of 2026-12-23), each module's read whole kept, one a way coming back to a module on it cut not
  (review round 1 of 0.5.4: a lattice of star imports was read again on every way down). A `RecursionError` or `MemoryError` from any reading after the parse lists the file
  unparsed (`extract.facts_of`), a net, never a reason to recurse. Configuration comes as text (`build`'s `config`), read by
  config.py; a `setup.py` in a package's folder that calls no `setup` an import binds to setuptools' or distutils' is a
  module of it, no project's (`config._module_of`, `_calls_setup`), and a uv workspace's members and root each take
  every installed member's roots (`config._workspaces`), only as uv declares them, each checked with uv itself.
- An absolute import resolves only from the folders a run of its file puts on its path (link.py's docstring). pytest's
  `pythonpath` is on the path of each file a test session imports too, found by reading the imports again until no file
  is added (`_Index.settle`), beside its other runs, never in `_every_run`; what is kept is dropped only where a
  session's new roots hold a module an import asked for (`_moves`, `_forget`), and an answer kept that hangs on a root
  goes in `_forget`'s list. A regular package or a module on every run's path comes before another root's namespace
  portion of its name (`_regular`, `_every_run`), and an import outside lists the packages here it runs on the way
  (`_on_the_way`), each checked against CPython 3.14. `Graph.importers` and `tests_for` keep binding semantics by
  default, as adk-spec and adk-review read them: an ambiguous import counts for its candidates only with
  `candidates=True`.
- A dispatching use may run each override (`Graph._runs`), one in a test file only where a way leads its object to the
  use (`_Ways.meet`, `Graph._may_run`; codegraph 0.5.0, amb #1214/#1215): one file reaches both, by imports as
  `_reaching` reads them, a module a string imports and the file of each fixture requested; an unparsed file or an
  unresolved fixture request on either side keeps it. codegraph_rag builds the same `_Ways` across repositories: a new
  way goes in `_Ways.add`, for both.
- A local's class is read from the bindings that may reach the use, each giving the same (`uses._Flow`, codegraph
  0.5.0, item 1, amb #1223-#1226): a function's blocks read in the order Python runs them, a loop's body, a `try`'s
  handlers and what follows a `with` reached by every binding they hold (`_region`), a walrus and a capture adding
  themselves; a declaration with no value binds nothing; a `nonlocal` name no binding types; Python's bindings found
  again by statements and read only where they are exactly those the walk found (`sure`). No flow is read for a name
  whose ways cannot differ (`_may_differ`, `_hopeless`): measure a change to it on the standard library's build. The
  classes a value is declared or made of are `RawType`s (an attribute's, a class's or a module's variable's, a
  function's return, a fixture's value), each `unknown` where no class is read, agreed in `link` (`_agreed`): exactly
  one class, or none. A definition passed on the way to its value's member is read by the name written up to it
  (`_written_up_to`), so two reads of one name never stand for two definitions, and `delta._reads_called` pairs it.
- A declared union of classes, a parameter's or a function's annotated variable's (`bill: Billing | Card`,
  `Optional[Union[A, B]]`, quoted), is read as its classes bound on branches apart are (`uses._union`, `_spread`,
  `link._Uses._among`; codegraph 0.5.1, amb #1294): `ambiguous` between two definitions or more, `local` where they are
  one. A union naming `Self` or `Any`, a return's, an attribute's, a module variable's or a container element's is of
  no class, named limits; a parameter's in which no class settles (`Config | dict`) reads as an undeclared one. A class
  lacking the member but defining `__getattr__` or `__getattribute__` here, its own or a base's, may answer it as the
  code runs: an object of several classes is then of no class known, never where the value is the class itself
  (`_Uses._late`, review rounds 3 to 5 of 0.5.1). `x: A | B = A()` holds an `A` (`uses._narrowed`).
- A tuple or list target given a display of as many parts, no star on either side, binds each part as an assignment of
  its own would (`a, b = A(), B()`, `uses._paired`, codegraph 0.5.2), the walk and `_Flow` reading the same bindings;
  a part is never the whole value's singleton (`(x,) = [Repo()]`, review round 1 of 0.5.2); any other unpacking binds
  no class, a limit. `Annotated[T, ...]` is `T` wherever a declared type is (`uses._annotated`). A type alias bound
  once at a module's top, under no condition, with no star import or `global` that may bind it again (`Alias = Repo`,
  `Dep = Annotated[Service, Depends(get)]`, `X: TypeAlias = Repo`, `type X = Repo`, `Uni = A | B`), is read as its
  class, a union's as the union, where it annotates, here or through an import (`uses.ALIASED`, `link._Uses._aliased`);
  only one that is the class itself makes its object when called (a `type` statement, a union and `Optional` raise
  TypeError), and its call is a `read` of the alias's variable beside the call of the class, exactly as `Repo()`
  records it (`_Uses._made`, codegraph 0.5.3; so is a call of a variable whose value is one class itself, not
  dispatching, `K = kind()`, review round 1 of 0.5.3); the others' call reaches the variable alone. A read of a member
  every class holds (`_EVERY_TYPE`) on a value that is the class itself is no use, as one every object holds is; a
  limit, named, for objects and classes alike: a class all of whose classes up its method order but `object` declare
  `__slots__` naming neither gives objects with no `__dict__` or `__weakref__`
  and is itself without `__weakref__` (CPython 3.14: AttributeError), and their reads are no use all
  the same (review round 3 of 0.5.3, measured: round 2's change touched no record of the corpora). An
  alias of an alias is read as deep as the chain goes, with an explicit stack (`_aliased`), never by recursion: an
  alias of an alias's or a variable's value's member is not read (`_Uses.naming`, a limit); a member the class lacks,
  read directly (`Repo.missing`), is one `read` of `Repo`, the member dropped, where read through an alias or a returned
  class (`Alias.missing`, `kind().missing`) it is `unresolved`, though CPython raises AttributeError for both (review
  round 3 of 0.5.3, `Alias.missing` older than 0.5.3, `kind().missing` new in it, as 0.5.2 gave it no record), a limit;
  an alias of a name outside reads as the name does, a call through it as the direct call (review round 2 of 0.5.2). A
  limit, named: a class over an alias base (`class Sub(Alias)`) has its `Inherit` reach the variable, read as a base
  outside, so its members past the alias are `external` (kept: `Inherit` is a stored record; measured for 0.5.3: 19
  classes in the standard library, none in site-packages, adk-spec, adk-review or codegraph).
- A use is never resolved by a name matched across files: what scopes, imports and `Graph.lookup` do not reach stays
  `unresolved`, a call kept by its name as written, and a read of a member an object's known class (`self`/`cls`, a
  declared type, a constructor's object) lacks, no base outside (`link._Uses._object`'s `read`, review round 2 of
  0.4.1); an object of no class known, read, is no use. A call or a decorator whose name goes on past the definition it
  reaches (`f.cache_clear()`, `self.writer.run()`) is a `read` of it and the call, `unresolved` (`external` past a
  class with a base outside), never a call of it (`link._Uses._stop`): the signal is where the walk stops with parts
  left, never names compared after, as a renamed re-export or `self.compress.compress` breaks any comparison. An object
  whose type is a call or a name past a class, `Model.model_validate()`, is of no class here. A name bound once, by
  assignment, to `import_module` of a literal is the module it names (`uses.Root`'s `dynamic`, amb #1176), as is a call
  of such a call's result where the file's imports make the callee importlib's (`link._Uses._member`, `_passing`: a
  method or a function here of the name is not, review round 1 of 0.5.2); never one bound twice, beside a star, by
  `__import__` (the top package) or to a relative name, any other `importlib.import_module` result of no class known,
  never outside (`link._UNTYPED`), as is a value declared `types.ModuleType` (`link._DECLARED_UNTYPED`) or a type
  alias of it (`link._module_type`, review round 1 of 0.5.5), but for a module-level function or fixture declared so
  whose returns name one module (`uses.MODULE_RETURN`, kept for each declared by a name) and a test's or a fixture's
  parameter declared so, which takes the fixture's value (`uses._Walk._declared_request`, every request declared by a
  name, read as a declared local's where no `ModuleType`). What `typing.cast`, `copy.copy`, `copy.deepcopy`, `dataclasses.replace` and `with
  contextlib.closing(x) as y` (or `with y as z`, `y = closing(x)`) give is the
  argument's class (`uses.PASSING`, `RawType.via`), by the callee's dotted name as the file imports it, none where a
  class here may give another or the argument is not read, never outside. A module-level function's undeclared return,
  and a fixture's, is the one class every `return` (a fixture's statement `yield`) gives by these rules, or the class
  itself where it returns a class here or a type alias of one (`return Repo`, `_Uses._named_value`, codegraph 0.5.3; a
  name outside not read, as it may be a function, nor a variable whose value is one itself, `L = loads; return L`,
  review round 1 of 0.5.3) (`uses._Walk._undeclared`; never through a decorator not read, a name
  bound again, a generator or a coroutine; a method's not read, a limit); a function or a method defined several times
  gives a class only where each definition does, one not read `unknown`, never silent (`uses._Walk._every_return`,
  codegraph 0.5.6; `@overload` stubs declare the definition after them, and the one an `if TYPE_CHECKING:` holds the one
  that runs beside it, 0.5.7; one that gives only None no evidence; none where something but a definition binds the name
  too, a module's, a fixture's or, again in its class body, a method's, `make = other`); a
  value's class is read through another's
  with an explicit stack (`link._Uses._settle`),
  never by recursion. A fixture request resolves as
  pytest 9.2 resolves it (`link._Fixtures`), checked with its `--fixtures-per-test`. A patch's target
  (`uses._patch_target`: `mock.patch("a.b.c")`, `mocker.patch`, `monkeypatch.setattr("a.b.c", v)` and `delattr`,
  `patch.object(x, "m")`, `monkeypatch.setattr(x, "m", v)` and `delattr(x, "m")`, `_patched_member`) is a `read`,
  kept with its callee (`RawUse.patcher`) for `link._Uses._patches` to say
  whether that is a patch, by every import that binds it or pytest's request (amb #1180, #1187); a string is read as
  `mock.patch` reads it (`_Uses._patched`), and a target renamed stays an `unresolved` read, never dropped
  (`_walk`'s and `_object`'s `strict`), but where the patch says `create=True` or `raising=False` (`uses._lets_be`:
  any value but the default's literal, or `**` keywords) and only its last part is missing, as the patch then runs
  (`_Uses._let_be`, review round 1 of 0.4.1, pytest 9.2). A name `hasattr(x, "m")` asks for, or `getattr(x, "m",
  default)` reads, is `lenient` too (codegraph 0.5.6): no use where its module or its object's class lacks it; a
  call of what `getattr` gives, `getattr(x, "m", default)()`, is the call `x.m()`, a limit (`uses._getattr`).
- A `with`'s calls (`RawUse.implied`) are kept only where a class here is known to be the item's
  (`_Uses._implied`, `_lacking`): never add a lead where nothing says what the item is (review round 2 of 0.5.6).
- An import's `line` is its imported name's own (codegraph 0.5.6), one key in three places: `extract._imported`,
  `uses._Walk._import` and `uses._bound_by`, by which `link._Uses._imported` finds a function's own import.
- codegraph_rag imports some private helpers from here, one rule for both packages (`extract._parsed` and `_blocks`,
  `link._packages_of`, `model._private`, `store._write` among them): a rename moves its imports too.
- Every parse of a file's text is `extract._parsed`, codegraph_rag's too (records, words, copies): in a notebook kept
  as Python source (first line `# Databricks notebook source`, or a `# %%` cell, adk-review's `core/text.py`), each line
  the parser refuses that opens with `%` or `!` is set aside (`_set_aside`: a comment at the margin, `pass` in a block,
  the lines it continues with a backslash blank) and the text parsed again, adk-review's `core/blast.py` rule exactly
  (codegraph 0.5.0, amb #1214/#1215); never a line the parser accepts, nor any line of another file; past
  `_ASIDE_CHARS` of parsing the notebook is unparsed (a guard adk-review lacks). A new reader of a file's code parses it
  there too. Every parse, a file's or a string annotation's, puts the warnings filter keyed to `<codegraph>` first
  (`uses.quiet_parse`, one helper for both): `facts_of` reads a tree its caller parsed, with no parse of codegraph's
  before it (the read-only audit of 2026-12-23).
- No source text in the graph: identifiers, paths and 1-based lines only. A message (`File.why`) is in the library's
  own words, never the parser's, which may quote the file: a syntax error says its line and that the syntax may be
  newer than the running Python's (`extract._NEWER`), with no parentheses, as codegraph_rag puts a why in its own,
  and a NUL character, which the parser refuses naming no line, that the text holds one (`extract._NUL`). A
  base that is no name is written `callee()` or `extract.EXPRESSION`, never with its arguments, and a callee that is
  none so too (`make().run`); a string is read only where it is a dotted name, and only as a module
  `import_module` imports, a member `getattr` reads, or a patch's target.
- Never guess. Where Python's answer depends on what runs first, or two answers stand, the answer is unknown (`""`,
  `link._UNKNOWN`, `ambiguous` with `candidates`), never one picked. A limit, named: a name bound only under
  `TYPE_CHECKING` (an import, or a class defined there) is read as bound by the uses' walk, a call, a member read, a
  constructed object and a function's returned class alike, though CPython raises NameError (the patch and fixture
  rules, `_Uses._patcher` and `_Fixtures._bound`, read such an import as not run) (review round 3 of 0.5.3: round 2's
  guard for a returned class alone read a star import, or a function's `global` import, that binds the name at runtime
  as none; measured: a returned one in none of the five corpora, where round 2's guard changed no record). A use's
  `candidates` are files for an ambiguous import, definition ids for a member of an object of one of several declared
  classes (codegraph 0.5.0, amb
  #1234): every reader tells the two apart by whether the graph lists the candidate as a file (`model._named`,
  `_uses_hold`, `delta._judged`), and reads a definition candidate as it reads a symbol (`Graph._runs`, `callers`).
  Python's own is no use only where every binding shows it (codegraph 0.5.0, amb #1258): a builtin function's result
  that may be any object (`next`, `getattr`, `type(o)`) is of no class known, never Python's own. `diff` (delta.py)
  calls a record broken only where Python raises, each rule a golden case run in CPython at both sides; what may not
  raise is `ambiguous` or a lead. An import of a name is asked of the module it names, never of the one its definition
  stood in (`delta._unbound`, `_Names`, 0.5.7): broken where nothing there may bind the name as the module runs, each
  import and star that would bind it broken or asking its own module in turn. A name a module only passed on, its
  definition standing, is asked of that module by an import and a use alike (0.5.10: `_After.stopped`, `_After.dropped`,
  `lost` `mid.py::old`), never one an import that failed before was to bind, nor one Python gives every module
  (`model._every_module`). A removed member its class may still answer is a lead: by a `__getattr__` here (0.5.9), or
  one every object has, `super().__init__()` (`_After.answered`, `model._EVERY_OBJECT`, 0.5.10). A gap left open is a
  limit, named in delta.py's docstring, README, CLAUDE.md and `.github/copilot-instructions.md`, and held by a test.
- `impact` (reach.py, codegraph 0.5.0, item 2, amb #1214/#1215) holds no text: a changed line is mapped to the
  innermost definition holding it on its own side's graph, a line outside every one to its file, so a comment or a
  blank line reads as code (more, never less); a variable bound again (in an `if` and its `else`, or a loop) is one
  definition at its first binding's lines, so a change to a later binding reads as the module's code (a limit, named,
  amb #1554); `code_lines` is the rule for a caller with the text, every line where
  it does not tokenize (one no UTF-8 holds among them). Users are read
  through `uses_of` on each side's own graph, a removed definition's on the base, one both sides find once (the
  head's), a changed definition never. codegraph_rag reads the mapping and the walk from here (`code_lines`,
  `innermost`, `within`, `ref_of`, `walk`, `Ref`, `UseStep`): a change to one changes both, and codegraph_rag's answers
  stay byte-identical unless the change means them to move.
- SCHEMA 4 (codegraph 0.5.0, amb #1247-#1252): a definition's `params`, `signed` and `marks` come from sign.py, each
  name read by its file's own bindings, never its spelling; signed only where every rule reads it, else unsigned,
  never guessed, each rule checked against CPython 3.14's `inspect.signature` or pydantic 2.14 (sign.py's docstring). A
  call's `arguments` and each use's `last` come from uses.py's walk. An import or a use is `missing` only where diff's
  `_binds_not` holds and nothing else may bind the name (`link._may_bind`); every reader that matches a status meets
  it, as `local` reaching its file.
- Deterministic: every record tuple sorted; no set's order reaches the output.
- McCabe complexity at most 10, line length 120. Python 3.14 syntax: `except A, B:` without parentheses is PEP 758.
- Docstrings and comments say why, and cite the review, the message (`amb #NNN`) or the measurement behind a rule.
- A change to what extraction or linking yields bumps `VERSION` in model.py and `version` in pyproject.toml, then
  `uv lock`. A change to the JSON's shape bumps `SCHEMA`. README's "The API adk-review and adk-spec rely on" names
  each function, record and field the two read (adk-spec's `extract.PYTHON`, `model.stem_of`, `model.LOCALS`,
  `config.NAMES` and `store` among them, adk-review's `config.NAMES`, `VERSION` and `looks_like_test`): a change of any
  of their shapes but those it marks offered, with no caller, is told to both on the messageboard before it lands
  (codegraph 0.5.0, amb #1214/#1215; adk-review's answer of 2026-12-23, amb #1533). `from_json` reads each field's
  annotation as written (`_shape`, through `annotationlib`'s `Format.STRING`), so model.py reads a graph alike with or
  without its `from __future__ import annotations` (the read-only audit of 2026-12-23). `codegraph.__all__` never names a function after
  one of the package's modules (`extract`): bound in `__init__.py`, it hides the module, which codegraph_rag's
  `records.MAKERS` hashes; `build` is the one such name, kept as it was.
