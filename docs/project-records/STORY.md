# Project story

<!--
How the project got here. Add one entry when a milestone closes, the direction changes or a phase is abandoned.
Not for each pull request. At most ten lines for each entry. Newest entry last. Link to records, do not repeat them.

Format:
  YYYY-MM-DD: milestone name (commit)       <- write this line as a level-two heading
  - Where we stood:
  - What we set out to do:
  - What happened:
  - What changed our mind:                  <- link the decisions, incidents and lessons
  - Where we stand now:
-->

## 2026-11-27: v1 and v0.2 (d19c257)
- Where we stood: adk-review resolved imports with its own resolver, `core/blast.py` (`8c26f0e`).
- What we set out to do: one deterministic graph library that adk-spec and adk-review both build on (`d19c257`).
- What happened: v1 shipped with a PageRank ranking. Its one review round moved ranking to the callers and took adk-review's resolution rules, with a golden file both tools run (`8c26f0e`). v0.2 kept the graph in `.codegraph/` (`2304838`).
- What changed our mind: decision `2026-12-22-ranking-left-to-callers`.
- Where we stand now: a plain lookup library; each caller ranks.

## 2026-12-08: codegraph_rag 0.3.0 and imports by run path (e20f651)
- Where we stood: one repository's graph at a time.
- What we set out to do: answer questions about several repositories at once, by the owner's decisions of 2026-12-08 (`e20f651`).
- What happened: `codegraph_rag` 0.3.0 (`e20f651`). Embeddings were measured and none passed the owner's gate (`e26662e`). An import resolves only from the folders a run puts on the path (`527a24c`). 0.4.0 with schema 3 (`2bc4fec`).
- What changed our mind: decisions `2026-12-22-search-without-embeddings` and `2026-12-22-imports-resolve-from-run-path`.
- Where we stand now: cross-repository answers from codegraph's own resolution.

## 2026-12-10: licence, name and the first tag (v0.4.1)
- What happened: Apache-2.0 and the distribution renamed `codegraph-ast` (`bcfdf8e`). From 0.4.1, each release is an annotated tag on `main` (`CLAUDE.md`, section "What this is").
- What changed our mind: decision `2026-12-22-distribution-named-codegraph-ast`.

## 2026-12-16: 0.5.0, adk-review's code map (v0.5.0)
- What we set out to do: make codegraph adk-review's code map (`CLAUDE.md` cites amb #1214/#1215).
- What happened: schema 4 with signatures, call arguments and misfits, a review-ready impact view, and receiver types from declared evidence (`CLAUDE.md`, section "Architecture").
- Where we stand now: adk-review pins codegraph by commit and tag.

## 2026-12-17: 0.5.1 to 0.5.3 (v0.5.3)
- What happened: declared unions read as candidates (0.5.1, amb #1294). One-repository search for adk-spec, `codegraph_rag.repository` (0.5.2, amb #1316). Type aliases and `__main__.py` words (0.5.3, amb #1370).
- Where we stand now: both tools pin v0.5.3.

## 2026-12-18: CI on develop alone (c677f32)
- What happened: the `ci` workflow runs on pushes to `develop` and pull requests into it, never on `main`.
- What changed our mind: decision `2026-12-22-ci-on-develop-only`.

## 2026-12-22: project records added (6f83d98)
- Where we stood: the project works, and its history is in Git and in `CLAUDE.md`.
- What we set out to do: keep decisions, rejected options and lessons where every coding agent finds them.
- What happened: the records system was added. See decision `2026-12-22-project-records`. Each push to `develop` checks the decisions (`8f5b8bd`). The owner chose what success looks like (`VISION.md`, `635d02b`). The code review of the work since 0.5.3 added CI on pull requests into `main`: decision `2026-12-22-ci-on-develop-and-pull-requests`.
- Where we stand now: the path up to today is in the entries above, from Git history and `CLAUDE.md`.

## 2026-12-23: the audit's hardening and the bump check (v0.5.4)
- Where we stood: 0.5.3 released; a read-only audit looked at the core, codegraph_rag, the architecture, the answers and the market.
- What we set out to do: build the audit's validated P1 items, by the owner's word of 2026-12-23. No P0 item survived validation.
- What happened: no recursion over input in two more readers, and a file the walk cannot finish is listed unparsed. codegraph_rag's links cache is read back, and a nested TOML text, a repository with no Python file and a workspace that is itself a repository are said. Answers fit their lists under the cut and suggest close names. A new question, `bump`, says what the next pin bump breaks in a consumer, by codegraph's diff. No graph record changed.
- Where we stand now: both tools pin v0.5.3; the audit's P2 items wait for the owner's word.

## 2026-12-23: the audit's P2 items and modules declared ModuleType (v0.5.5)
- Where we stood: 0.5.4 released; the audit's P2 items waited for the owner's word, and adk-review's brainstorm named the calls in its own tests that codegraph read as outside.
- What we set out to do: build the P2 items worth their cost, by the owner's word of 2026-12-23, and the one codegraph-side option the brainstorm measured.
- What happened: codegraph_rag reads no file through a link out of the repository and waits on no pipe, checks every revision, says a cache that could not be written, and parses again only the files that changed between two opens. Its answers say an override only where one may run, label each repository's tests by reach, and say each fact once. A value declared `types.ModuleType`, or an alias of it, is of no class known, and a fixture or function so declared that returns `import_module` of a literal is that module: adk-review agreed the golden case (amb #1558). No other graph record changed.
- Where we stand now: adk-spec keeps its pin of v0.5.3's code; adk-review takes v0.5.5 in its release 2.5.0.

## 2026-12-25: the graph compared with the calls that ran (v0.5.6)
- Where we stood: 0.5.5 released; every rule was checked on shapes someone had thought of.
- What we set out to do: look for improvements from several angles, by the owner's word of 2026-12-25, validate each, and build those worth their cost.
- What happened: the calls that ran in five projects' tests were recorded and set against the graph. It showed one certain answer that was wrong, a function's earlier definition read for its last, and the shape missed most often, a `with` statement, which now calls its item's `__enter__` and `__exit__`. An import's line is its own name's, and a name asked for by `hasattr` is no break. The comparison is kept as a skill, `real-calls`. Two review rounds found majors in the same two places: a `with` over an object of no class known, and a call of what `getattr` with a default gives. So the first gives no record now, and the second is read as before, each a named limit, in place of a third patch. Wrong edits made on purpose showed rules no test held, and each has a test now. adk-review agreed the shapes (amb #1585).
- What we left out, with what was measured: operators, loops, builtins and calls of an object (0 to 2 more calls a home repository), named as a limit; an import a `try:` guards, kept as a break because adk-review reads it there; a name defined at a module's top and imported again under `if __name__ == "__main__":` (two names in eleven code bases).
- Where we stand now: adk-spec and adk-review both pin v0.5.5's commit, and each decides when it takes v0.5.6.

## 2026-12-29: the findings the review tool had not shown (v0.5.7)
- Where we stood: 0.5.6 released after three review rounds, the last with nothing to report.
- What we set out to do: fix what those rounds had found and not said. `/code-review` leaves out nits and bugs older than the change unless it is asked for them, and the reviewers' own notes held many. The owner approved the fixes, the release and the new review rule.
- What happened: each finding was reproduced before its fix. adk-review's planted changes showed an import behind a module that only passes a name on, which `diff` now lists, by one rule: an import is asked of the module it names. Three review rounds, each with every finding shown, found majors in that rule's edges, and each was fixed. The shared review rule now asks for every finding in every round, and starts where the last round ended; adk-spec and adk-review agreed the text.
- What changed our mind: the first fix of the last round passed every test, and hid 18 real breaks in nine packages, as a comment that names `sys.modules` was enough to call a module's names unknown. Planted removals in real packages showed it; it is a test now.
- What we left out, with what was measured: `import pkg` where `pkg/__init__.py` alone goes is still listed as broken though Python runs it (no such import in the histories of 54 repositories); a use through a module that drops a re-export while the definition stays, `mid.old()`, is not named, an option for later.
- Where we stand now: adk-spec and adk-review both pin v0.5.5's commit; adk-review's next release takes v0.5.7.

## 2026-12-29: a name Python deletes is no name to import (v0.5.8)
- Where we stood: 0.5.7 released; adk-review's run of it had found one break `diff` did not name.
- What we set out to do: name it, by the owner's word of 2026-12-29.
- What happened: `except ValueError as old:` was read as a name its module may keep. Python deletes it when the handler ends, so an import or a patch of it now counts as broken. Inside the handler nothing changed. No record of the standard library, site-packages, adk-spec or adk-review changed.
- Where we stand now: adk-spec pins v0.5.5's commit; adk-review's next release takes v0.5.8.

## 2026-12-29: a class that answers a removed member itself (v0.5.9)
- Where we stood: 0.5.8 released; adk-review's release review found one use `diff` named broken that still ran.
- What we set out to do: measure how often real code holds the shape, then fix it if it does.
- What happened: a class lost a method, and its own `__getattr__` still answered the name. The histories of 27 repositories held two such commits; one, werkzeug's, had 27 uses named broken, and each still ran. Such a use on an object is now a lead in `possibly_broken`. A use through the class or `super()` stays broken, as Python never asks `__getattr__` there.
- What we left out: a `__getattr__` that a subclass alone defines, as no commit measured held it.
- Where we stand now: adk-review 2.7.0 pins v0.5.8, and names the shape as a limit in its guide until it takes this version.

## 2026-12-30: a name a module stops passing on (v0.5.10)
- Where we stood: 0.5.9 released; `mid.old()`, where mid.py drops its import of `old` and the definition stays, was a named limit since 0.5.7.
- What we set out to do: measure how often real code breaks so, then close it, by the owner's word of 2026-12-30.
- What happened: the histories of 27 repositories held three such commits. Two took an unused import out of a module whose tests patch the name there; one was mended after three days, one after three and a half months. The third, in pytest, left a plain use behind. `diff` now asks the module a name is read through, for an import and a use alike, and says `mid.py::old` is gone. An import of such a name moved from `missing_imports` to `broken_imports`.
- What changed our mind: the tests passed while real code still held false alarms. Planted removals in real packages showed two shapes, and a replay of real commits two more: celery's names under `TYPE_CHECKING`, which it gives lazily, and an aiohttp patch that names a module itself. Each is a test now.
- What the simplify pass found: comparing a graph with itself named a break where a folder holds both `models.py` and `models/__init__.py`. The rule now asks the file Python takes. The cleaned rule also takes less time than 0.5.9's `diff` did.
- What the first review round found: six wrong answers. Three were the new rule's own: it asked a module for a part of the module's own name, took a parameter for the module of its name, and called a submodule the graph does not list gone. The rule now reads which parts name the module off the import that binds the first one.
- What the second review round found: two more wrong answers and a slow case. An import that had failed before the change was blamed on it, `from pkg import __doc__` was called broken though Python gives every module that name, and thousands of modules of one name took the square of the time. The same look found an older one: a class that drops its own `__init__` still runs `object`'s, so such a use is a lead now. Six older gaps are named as limits, each held by a test.
- What the third review round found: two more wrong answers. A module another file knows by the very name it drops was asked for that name, so the guess behind it was taken out where nothing proves it. A package that binds a name only as its code runs is still read as dropping it: the graph cannot tell, no commit measured holds it, and it is a named limit.
- What we measured last: of 13,303 commits, none breaks through the gaps left open behind a star import, a submodule or a fixture, and one breaks by reading a removed constant off its class.
- What we left out: a `with` over an object whose class lost `__enter__` and defines `__getattr__`, as no commit measured held it; and a bare name whose own file dropped its import, which a linter names.
- Where we stand now: released by the owner's word, after adk-review compared it with 0.5.9 on 15,249 commits of 18 public projects and found no wrong break. adk-review 2.7.1 pins v0.5.9 and takes this version in its next release if its owner agrees; adk-spec pins v0.5.8's commit.
