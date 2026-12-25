---
name: code-review
description: Review a branch before it merges, in rounds by validated majors as the owner's finishing rule asks - each finding reproduced before it is fixed, given a severity, and fixed or declined with its reason. Use on a branch, a pull request or a diff of this repository.
---

# Review a branch

<!-- shared word for word by codegraph, adk-spec and adk-review, front matter and title too; changed only together -->
Report each defect that you cannot rule out, with the input or the state that would show it; its severity says how much
it matters. Say whether you reproduced it, and how.

## The owner's rule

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

## How a round runs

Steps 2 to 5 of the rule, for an agent without Claude Code's `/code-review`.

- **Scope:** after the simplify pass, the branch's diff from the commit the last review round ran on. The release's
  commit or tag names it in its message (`Last review round: <sha>`); a release with no round repeats the line of the
  one before. Where none names it, start at an earlier commit that is surely read. Rounds 2 and 3 start at the same
  commit as round 1.
- **Each finding** carries: the file and line; what is wrong; its **severity**, one of blocker, major, minor,
  pre-existing or nit, where a blocker or a major is a real defect at major severity or above, as this repository
  defines it below; **how it was validated**, the probe or the test that fails first; and its **verdict**: valid, not
  reproduced (reported, never fixed), or declined with its reason.
- **Fix** every valid finding with the smallest sound fix; for a large fix of a rare case, a sentence in the guide
  that names the limit may be the fix.
- **Count the majors**, blockers among them, in a round's valid findings: round 2 only if round 1 found at least one,
  round 3 only if round 2 found two or more, round 4 and then round 5 only if the round before found a major the
  previous round's own fixes caused, code review alone over those fixes at `high`; never a sixth.
- **Report** each round's findings in that form, the majors counted, and whether another round runs.
- **Never** run a command that calls a model or spends the owner's quota without the owner's word, nor one this
  repository's limits forbid; each repository lists those commands in its own section.
<!-- end shared -->

## This repository

codegraph's own, below the shared part.

### A major here

A wrong definite answer (an import, a definition, a member or a call Python resolves otherwise, or a fixture pytest
takes otherwise, checked with `.github/skills/cpython-ground-truth`); a broken invariant below; a crash or a hang on
some input; a graph that `store` should refuse and reads. In codegraph_rag, a write into a repository it reads, a git
call that fetches or runs a program a repository's configuration names, a race that gives one thread's answer from
an older workspace or makes an index twice at once, an answer whose cut drops what it is at least of, or a link or an
answer it guesses (CLAUDE.md, "codegraph_rag"). A missing answer where one is certain, a documented limit or a nit is
no major.

### The invariants

- No network, no runtime dependency, no I/O outside `store`; `build` reads no file.
- No source text in the graph: identifiers, paths and 1-based lines only; messages in the library's own words; a base
  that is no name written `callee()` or `<expression>`, never with its arguments.
- Never guess: where Python's answer depends on what runs, or two answers stand, the answer is unknown or ambiguous,
  never one picked. Check try/except fallbacks, star imports, names bound twice, alternative branches. A use is never
  resolved by a name matched across files, and an import only from the folders a run of its file puts on its path.
- Deterministic: sorted records, no set's order in the output, the same bytes under any hash seed.
- No recursion over input: explicit stacks; McCabe complexity at most 10; line length 120.
- Thread-safe parsing: the warnings filter keyed to `<codegraph>`, never `catch_warnings`.

### Where codegraph_rag breaks (0.4.1)

Read each of these with its tests, and probe what the tests do not hold:

- **Several threads at once.** The MCP server answers each tool on a worker thread, and Claude Code sends read-only
  tools in parallel. One open runs at a time (`workspace.Opener`): look for two opens at once, an older workspace kept
  over a newer one, a call answered by an open that started before it came, an open's error lost or raised in a call
  it did not answer. A lazy index of `Workspace`, `Clones` or `UseIndex` is a `Once` (`once.Once`, `_lock_of`), never a
  `cached_property`, which since Python 3.12 lets each thread make its own; `history` reads each repository under a
  lock of its own. `tests/rag/test_concurrency.py` holds each with threads; a new lazy index or shared state is
  probed the same way, with a slow fake and its `THREADS` threads.
- **git.** Every call goes through `discover._run`, so through `_GIT` (no optional lock, `core.fsmonitor` off,
  `protocol.allow=never`: a partial clone's fetch ran its own `core.sshCommand`); never `git status`; a diff by
  plumbing alone (`diff-index`, `diff-tree`), with every option of `_DIFF` and every filter driver turned off
  (`_unfiltered`); a revision never read as an option nor holding a control character or a lone surrogate
  (`_revision`), a diff's resolved to its whole commit id first
  (`_commit`) and given after `--end-of-options`. A new call that reads a blob or the working tree takes the same
  guards, and its probe in `tests/rag/test_diff.py` shows git itself running or writing the thing the guard stops,
  beside the assertion that this read does not.
- **Paging and cut answers.** Every answer says what it is at least of first, after its counts; each list is cut on
  its own (`render.Page`, `LINES` unless asked, fewer where the whole answer would not fit: `render.fitted`), the rest
  counted with how to ask for it, and `bounded` cuts at `LIMIT` only as a last resort. Look for a list that pushes another out, an offset past the end, a count that disagrees with
  what was listed, and a JSON answer that is cut (it holds every record whole). The command line refuses what the MCP
  schema refuses (`cli._between`, its bounds shared with `mcp_server`), and the API a limit, a budget or a depth below
  1 (`model.at_least_one`); every tool answers in text alone (`mcp_server._TextServer`).

### The discipline

- Each new test fails on the commit before (`.github/skills/validate-change`, step 2).
- Real code's graphs compared before and after, every changed record explained (step 3).
- A change of what an import, a call or a fixture request resolves to has a golden case
  (`.github/skills/add-golden-case`), checked against CPython or pytest.
- A change to codegraph_rag's ranking or index lands only through `.github/skills/rag-benchmark`'s gate.
- A change of facts, or a release of codegraph_rag alone, bumps `VERSION` in model.py and pyproject.toml, and
  `uv.lock` is regenerated.
- README.md, CLAUDE.md and `.github/copilot-instructions.md` say the change, the last two alike, and
  `.github/instructions/` where it guards the files changed.
- The names adk-spec and adk-review read (README's "The API adk-review and adk-spec rely on": adk-spec's
  `extract.PYTHON`, `model.stem_of`, `model.LOCALS`, `config.NAMES`, `store` and `codegraph_rag.repository`'s search
  among them) keep their shapes, or the change is told to both on the messageboard before it lands.
- Windows: paths are git's, with `/`; CRLF and a byte-order mark are read as Python reads them.

### Limits

codegraph runs no model. adk-spec and adk-review are read from here, never run: no `uv run` or `python` inside them.
A change that moves an answer is measured with the corpus diff (`.github/skills/validate-change`) before it is called
done.
