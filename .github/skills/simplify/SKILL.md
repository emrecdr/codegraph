---
name: simplify
description: One cleanup pass over a branch's diff before it merges - reuse, simplification, efficiency and altitude - leaving what the code does as it was; step 1 of the owner's finishing rule. Use once per branch, before the code-review skill.
---

# Simplify a branch, once

<!-- shared word for word by codegraph, adk-spec and adk-review, front matter and title too; changed only together -->
Run it once per branch, over all of the branch's tasks, on `git diff main...HEAD` and any changes not yet committed.
Never while any feature or request the owner asked for is still in progress: only once every one is implemented, in
`develop` and ready to deploy, or when the owner clearly approves or asks to deploy what `develop` holds now. Once
running, it stops for a change request only if it has just started, and the owner is told; one that has run a while or
is near its end keeps running while the agent asks the owner whether to stop it, saying how long it has run, how far it
has got, what stopping would lose, and what it recommends. It is no bug hunt, which is `.github/skills/code-review`:
every change it makes leaves what the code does as it was.

Step 1 of the owner's rule, which `.github/skills/code-review` holds word for word, for an agent without Claude
Code's `/simplify`.

## How the pass runs

- **Four angles:**
  - **Reuse:** new code that does what a helper already does; name the helper to call instead.
  - **Simplification:** state that can be derived, copy and paste with a slight change, deep nesting, dead code (grep
    every caller), a convoluted condition, a docstring that restates the code; name the simpler form.
  - **Efficiency:** work repeated for every item that a cache or one pass would do once, anything that grows with the
    square of its input; measure before calling it costly.
  - **Altitude:** a special case laid over shared machinery where one rule at the right depth would serve; two places
    that decide one question, which drift apart.
- **Apply** each finding that holds up. Skip one that would change behaviour (it is the code review's) or reach well
  outside the diff, and say so.
- **Prove nothing moved** with this repository's proof below. One pass only. Report what was applied, what was
  skipped, and why.
- **Never** run a command that calls a model or spends the owner's quota without the owner's word, nor one this
  repository's limits forbid; each repository lists those commands in its own section.
<!-- end shared -->

## This repository

codegraph's own, below the shared part.

- **Helpers to reuse.** In link.py: `one`, `found`, `_module`, `_dotted`, `_names_imported`, `_bindings`,
  `_star_source`, `_stars_of`, `_holds`, `_imports_of`; in model.py the cached indexes (`_tests`, `_into`, `_into_may`,
  `_kinds`, `_bases`, `_takes`, `_covered`, `_by_last`), `_file_of` and `_private`; in extract.py `_end`; in uses.py
  `_leaves`, `_names`, `_blocks` and `EXPRESSION` (extract.py imports them, syspath.py `_blocks` and `_names`). In
  codegraph_rag: `discover.git` and `_run` for any git call; `once.Once` for a lazy index; `render.Page`,
  `_paged`, `_listed`, `_at_least` and `bounded` for an answer's lists; `query.known`, `at_least_one` and `_first`;
  `cli._between` and `_paging` for an option and its bounds.
- **Efficiency here.** Time `link` on facts extracted once, over the standard library and over a crafted worst case.
  Under about 5% of `build` on real code is no finding, unless a crafted file stalls a caller; then a timed test
  beside those in tests/test_golden.py holds it.
- **What a cleanup keeps.** The standard library alone, the same bytes for the same code, explicit stacks over input,
  McCabe complexity at most 10, lines of 120. `_binds_itself`, `_holds` and `_star_holds` are asked while `_bindings`
  is being built: they never follow an import's binding, which would ask it again. Python 3.14 syntax such as
  `except A, B:` is valid. In codegraph_rag, what 0.4.1 made safe stays so, however plain another form looks: a
  `Once` never goes back to a `cached_property` (each thread made its own), the MCP server opens through
  `workspace.Opener` alone, every git call goes through `discover._run` (`_GIT`), and each option of `_DIFF` and each
  setting `_unfiltered` gives stays, as each was probed (`tests/rag/test_diff.py`); each list of an answer stays cut
  on its own, what it is at least of first.
- **The proof.** Every answer the graph gives stays as it was:

  ```bash
  uv run pytest -q
  uv run python .github/skills/validate-change/corpus_diff.py main ../adk_spec ../adk_review
  ```

  The corpus diff must say no record changed: a change that moves a record is no cleanup. It builds codegraph's
  graphs alone: in codegraph_rag, `tests/rag` holds its answers (`test_concurrency.py` its threads, `test_diff.py`
  what git is asked, `test_answers.py` its pages), and a cleanup near its search or index runs
  `.github/skills/rag-benchmark`, whose scores must not move.
- **Limits.** codegraph runs no model. adk-spec and adk-review are read from here, never run: no `uv run` or
  `python` inside them.
