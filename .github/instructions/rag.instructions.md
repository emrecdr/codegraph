---
applyTo: "src/codegraph_rag/**/*.py"
---

# codegraph_rag's source

- Standard library and codegraph alone, but `mcp_server.py`, the optional extra `codegraph-ast[mcp]` (`mcp` at the
  version codegraph, adk-spec and adk-review share). `tests/rag/test_boundaries.py` checks it, and that codegraph never
  imports codegraph_rag.
- All I/O is in `discover.py` (git, and reading the repositories' files) and `cache.py`
  (`<workspace>/.codegraph/rag.*.json`, written by `codegraph.store`'s rules). The repositories are read, never written;
  git runs with no optional lock, `core.fsmonitor` off and no transport (`protocol.allow=never`), never as `git status`,
  `git log` with `--no-show-signature`, and no revision reaches it as an option or holding a character an answer
  cannot print, a lone surrogate among them (`discover._revision`; `impact`'s commit is refused, quoted:
  `query._commit_asked`); a link is never followed, nor a
  folder on a file's way that leads out of the repository (`discover._Tree`), and a file is opened as
  `codegraph.store` opens a graph, never waiting, and read only where it is a regular one (`discover._text`: a named
  pipe hung the open; both the read-only audit of 2026-12-23, P2). A diff
  (`discover.diff`) is read by `diff-index` or `diff-tree`, never `git diff` (it rewrote `.git/index`), with each option
  of `_DIFF` for a reason given beside it, every filter driver turned off (`_unfiltered`), and no transport, as every
  git call has (`_GIT`); a new git call that reads a blob or the working tree takes the same guards, each probed in
  `tests/rag/test_diff.py` (a pinned commit's files, `discover.read_at`, in `tests/rag/test_bump.py`). A workspace or a
  manifest that cannot be read is a `ValueError` naming it, never an
  `OSError` (a traceback, and a tool error with no reason), one nested too deep or too large for `tomllib` among them
  (RecursionError, MemoryError: a repository's pyproject.toml or uv.lock so reads as none, through codegraph's
  `config._toml`), and so is a workspace folder that holds `.git` and no repository (`discover.ItselfARepositoryError`,
  refused by `discover.members`, its parent named and each folder left out below it, `discover._itself`; review
  round 2 of 0.5.4), unless it holds a workspace manifest and left one out, a workspace whose findings say why
  (review round 1 of 0.5.4); a child folder that may not be searched for `.git` (`discover._children`),
  and a repository git lists no Python file in (`discover.NO_PYTHON`) or none but those named so an answer cannot print
  them (`discover.UNPRINTED`), is a `skipped` finding (the read-only audit of 2026-12-23: a deep nest of arrays
  stopped every tool, and a repository of no Python file vanished unsaid). Every other module is pure: text and graphs
  in, records out; `records.py` alone starts a pool, of interpreters, whose workers print nothing (they share the MCP
  server's stdout), and imports it
  only to start one (a Python built without interpreters makes the records here). Every file of codegraph's
  configuration names (`codegraph.config.NAMES`) git lists, at any depth, is read and passed to `build` as `config`, in
  the code's label (`discover._configuration`). Markdown files are read for `docs.py` alone, under a label of their own
  (`Source.docs_label`), so a document edited alone rebuilds nothing else: their code spans and links to Python files
  become `Citation`s, never words of the search index (tried for 0.4.0: 0.047 of MRR lost). A cache an open reads that
  is past what a reader takes (`codegraph.store.LOAD_MAX_BYTES`) is refused and built again at every open: a `cache`
  finding says so (`cache.past_cap`), as it does at `.codegraph` for one that could not be written
  (`cache.unwritten`; a history's or copies' fingerprints', `cache.ASKED`, built again when asked, and none once a
  later save of it is written; said by an open that keeps the held workspace too, in a copy, `workspace._restated`,
  and by the command line on stderr after the answer where its question could not write one,
  `workspace.unwritten_since`). A name an answer cannot print as it is (`model.CONTROL`: a control character, a
  line or paragraph separator, a bidi control, or a name that is not UTF-8), a file's or a child folder's, is never
  read, and is said escaped, and a manifest entry's is never taken (`discover._entry_name`): a folder in a `skipped`
  finding, a folder an entry carves out of another escaped in its own, a repository's files in one `unparsed` finding
  (`discover._unprinted`), which every answer about it is at least of (`query._unparsed`); what an answer prints from a
  repository's configuration (a pin's rev, folder and group, a distribution's name) and a path git's diff names are
  escaped (`model.escaped`). Printed raw, a newline forged a line of an answer (an outside report on 0.4.1), and a name
  not UTF-8 stopped the MCP server: its stdio writer cannot write a lone surrogate (probed).
- A file's record (`records.py`) is its facts and words from one parse, codegraph's own (`extract._parsed`, as every
  parse here: a notebook's IPython lines set aside as `build` sets them, 0.5.0), kept by path and text hash under
  `VERSION`, Python's version and the hash of `records.MAKERS`' source: a module the record's code imports goes in
  `MAKERS`. The
  graph, the words and a consumer's links are kept under the labels, `VERSION` and a hash of the code that makes each
  (`cache.MADE_BY`, checked by test_query like `MAKERS`): a module that code imports goes there.
- Each repository's own graph is built with its paths as they are, never under a `<repo>/` prefix: a golden case of
  codegraph's answers otherwise (link.py's docstring). Only `link.consumer_links` builds under prefixes, and keeps only
  what crosses repositories. Its files' facts are extracted once an open for every consumer and held in memory alone
  (`Workspace.facts`, by prefixed path and text, `link.closure`'s `kept`), taken by the next open (`previous`): a
  re-open extracts again only the files whose text changed, and holds none gone or changed (`workspace._current`); no
  cache file (the read-only audit of 2026-12-23, P2). `bump`'s builds start from a copy of them (`query._Now.facts`).
- Never guess: two repositories that answer an import stay `ambiguous`; an undeclared import is a `Finding`, never a
  `Link`; an import read as outside that a file of the repository would answer (`Graph.off_path`) is a lead, one
  `off_path` finding a repository (`workspace._off_path`) that each answer following imports or uses is at least of
  (`query.FOLLOWED`; copies follow none), never a link; a test crosses by import (`via == "imports"`), never by its
  name; a git pin holds a change only where git says its commit holds it. A requirement names a repository by its
  distribution's name now (`manifest.py`) or, pinned by git, by one it had: the repository that holds the commit and
  whose pyproject.toml declared that name there, as git says (`workspace._former`, `discover.pyprojects`: 0.4.1's rename
  to `codegraph-ast` dropped adk-spec's pin); never by a folder's name or a remote's URL, which a local clone or an ssh
  remote does not share; two that did are neither, a `duplicate` finding. A document's code span or link to a Python
  file counts only where it names exactly one definition or file, with Graphify's guards for prose words. An answer says
  what it is "at least" of. What history says (`RepoImpact.changed_with`) is listed apart, never among the graph's files
  or tests. Of the shortest chains of imports, `path` takes the one with the fewest ambiguous steps, then the first
  found (`query._chains`).
- Calls and uses (`calls.py`): inside a repository, take whatever codegraph's `uses_of` gives, each record saying how;
  never copy its rule here (a kind the core adds, a pytest fixture, must flow in unchanged). Only what crosses
  repositories is read here: the links' uses (`link._crossing_uses`, kept where the consumer's own graph found the use
  outside or nowhere, and a call it found outside that the build resolves nowhere, as that unresolved call; the links'
  cache reads each back by the same rule, `link.may_keep`, and is linked again where a link or a use names a
  repository but the consumer and those it depends on, `workspace._named_in`), overrides
  and a class call's `__init__` across repositories, an override in a test file only where codegraph's `model._Ways`
  meets, built here from the workspace's imports and uses (`calls._ways`, 0.5.0): its rule, never a copy. A call no
  graph resolves (the core reads an attribute's or a module object's method, `self.writer.run()`, as a read of it and
  such a call) is counted in an answer's "at least" and, named like the asked definition, listed apart as a
  `PossibleCall`; never an edge, never a caller nor a callee. Which call is named like a definition is codegraph's rule
  (`model._written_as`, `_called_name`, the core's `possible_callers`), never a copy here; which files are looked in
  stays this package's. A special method asked of that Python runs where no code names it, and codegraph does not read
  (`__len__`, `__eq__`), is said in the "at least" (`calls.unwritten`), and so is
  `__exit__` and its kin, which a `with` over an object of no class known runs unread. A use that reads the asked definition as a value (a patch's target among them, which no record
  marks, so said "read as a value, not called (passed on, kept, compared or patched)", review round 2 of 0.4.1) is
  listed apart from its callers (`Callers.values`), never a caller, nor the read half of a call written past it
  (`f.cache_clear()`, its call resolved nowhere or outside, or `Made()` of a type alias, its call reaching another definition, review
  round 1 of 0.5.3; `query._called_past`, review round 1 of 0.4.1), though the read beside a call
  that reaches it, `f(f)`'s, in its graph or through the links, is (review round 2 of 0.4.1); a limit, named: an alias
  also passed as a value on the line of a call through it (`register(Alias, Alias())`) is one record with the call's
  read, so no value either (review round 2 of 0.5.3: telling them apart would change a record's shape; measured for
  0.5.3: none in the standard library, site-packages, adk-spec, adk-review or codegraph, by a text scan of each line
  holding a call through a variable that reaches a class);
  `callees` reads the uses
  down (`calls.down`), a dispatching call marked, a folder's or a repository's collected tests read only with `tests`, a
  file or a definition asked by name always (`query._read`, review round 1 of 0.4.1). A dispatching step of a chain
  says how many overrides may run instead (`CountedStep.instead`, counted once by `UseIndex.counted` through
  codegraph's `reach.dispatched`, as `query._overridden` reads a test file's: one rule). `impact`'s answer by file stays
  exactly as it was; the answer by definition comes beside it.
- `impact_of_diff` maps each changed line of code (tokenized: a comment or a blank line outside a string is none) to
  the innermost definitions holding it, by codegraph's rule (`codegraph.reach.code_lines` and `innermost`, which
  codegraph's `impact` reads; the walk, `calls.walk`, is `reach.walk`, and `Ref` and `UseStep` are its records: never a
  copy here, `tests/rag/test_boundaries.py`), each line on its own side: the old text's from git's objects, the new text's
  from the graph (or git's objects, for a range). A file changed outside its definitions, or losing one, is followed
  whole; an added, renamed, binary or unparsed one too; a deleted one, one of another language, or one changing no line
  of code (comments, blank lines, its mode) is said, never followed. Then it calls `impact` unchanged, with a range's
  end as `commit`.
- `bump` (`query.bump`) reads what a pin's next bump breaks in a consumer from codegraph's `diff` of two builds of its
  graph with its dependencies (`link.closure`, the one build the links read): the dependency's library at the pinned
  commit, from git's objects (`discover.read_at`), and as the workspace reads it now, each file's facts extracted once
  a bump (`link.closure`'s `kept`); its records on the consumer's own
  files kept, `ambiguous` and `possibly_broken` apart as leads. Never a rule of its own: what breaks is `diff`'s. A pin
  it cannot check (a commit the clone lacks, a folder, an index, a URL) is said, never guessed.
- Ranking is measured: run `.github/skills/rag-benchmark` before and after a change to `search.py`, and keep it only
  where its MRR interval is above zero on the kind of question it aims at, with no loss beyond its interval on the
  others. Embeddings need 5 points of recall@10 on questions with the code words taken out (the owner's gates of
  2026-12-08).
- `repository.py` is one repository's search with no workspace and no git (adk-spec's ask, amb #1316): `indexed` makes
  the records and links them by `repository.linked`, which `workspace._linked` calls too, and `ranked` calls
  `search.answer` with `search.near(graph)` and `search.named(ids)`, as `find` does: one rule, never a copy, so a change
  to its ranking is `find`'s, under the benchmark's gate, and `tests/rag/test_repository.py` holds its answers to
  `find`'s. A record's JSON value (`record_to_json`) is in JSON's own shape, keyed by its path, a hash of its text,
  `VERSION` and `cache.records_key()`, the one read it makes, in `cache.py`; `record_from_json` reads it back field by
  field, None where any differs (review round 1 of 0.5.2). The package's `__init__` imports its names at their first
  use (PEP 562), so importing `codegraph_rag.repository`, or a worker of the records' pool, loads none of the
  workspace's queries: a new public name goes in each of its lists (the type checker's imports, `__all__`, `_FROM`),
  which `tests/rag/test_repository.py` holds alike.
- `context` gives each line once: a definition whose lines shown overlap those of one given from its file is skipped,
  never counted as left out for the budget (an outside report on 0.4.1: a method, then its class, gave lines 2-3
  twice); a method below the lines its class shows is still given.
- The MCP server asks a workspace on several threads at once: it opens through `workspace.Opener`, one open at a time,
  never `Workspace.open` alone, an open's error raised in each call that waited for it as a copy of its own, of its
  type, the error its `__cause__` (review round 3 of 0.4.1: one object took every thread's frames into its
  traceback), and a lazy index of `Workspace`, `Clones` or `UseIndex` is a `Once` (`once.py`), never
  a `cached_property`
  (which lets each thread make its own: the audit of 0.4.0 measured six first calls at once each building the
  workspace and its indexes); `tests/rag/test_concurrency.py` holds each with threads. Every tool is registered on
  `mcp_server._TextServer`, structured output off, so it answers in text alone (the audit of 0.4.0: each answer was
  sent twice, as `structuredContent` too).
- A function that takes a folder takes `str | os.PathLike` and makes it a `Path` at once (`Workspace.open`, `Opener`;
  the audit of 0.4.0: a string raised AttributeError). `cli.main` and `mcp_server.main` take an optional `argv`;
  `cli.main` and `cli.serve`, which runs `mcp_server.main` or, without the extra or a dependency of its modules, says
  how to install it (exit 2; an import of codegraph's or codegraph_rag's own raised as it is, `cli._OURS`), are
  the console scripts `codegraph-rag` and `codegraph-mcp` (pyproject.toml's `[project.scripts]`,
  `tests/rag/test_scripts.py`), which exit with what `main` returns.
- An answer stays under `render.LIMIT` characters and says what it left out: what it is at least of first, after its
  counts, and each list cut on its own (`render.Page`, `limit` and `offset`; unasked, fewer lines where the whole
  answer would not fit, `render.fitted`), the rest counted with how to ask for it,
  so no list pushes another out, the at-least list on every page (`render._kept`); a chain one step a line, nearest
  first, whole where `detailed`; in `impact`, every repository's tests to run before any long list, each under its
  reach. A new option goes in
  the command line and the MCP tool alike, with the same bounds (`cli._between`; a `Field` with `ge`/`le`), refused with
  exit 2 on the command line; a choice among names is one tuple both read (`query.GROUP_NAMES`: `--group`'s choices, the
  MCP schema's enum). An MCP tool never takes a folder: the workspace is the one the server was started for.
- Deterministic: every record tuple sorted, BM25 summed in the words' sorted order, ties broken by id.
- Copies (`clones.py`) are leads with scores, never links; its cache holds hashes, sizes, the names a body uses and
  shapes (a code for each node's type, `clones._CODES`), per file by the hash of its text, as the records are, never
  source text (the renamed hash reduces a literal to its type); near copies are made from the kept shapes, in memory, a
  file parsed again only where its text changed.
- McCabe complexity at most 10, line length 120. Docstrings say why, and cite the measurement or decision behind a
  rule.
