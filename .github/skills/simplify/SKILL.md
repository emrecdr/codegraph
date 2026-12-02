---
name: simplify
description: One cleanup pass over a branch's diff before it merges - reuse, simplification, efficiency and altitude - applying only what keeps every answer the same. Use once per branch, before the code-review skill (CLAUDE.md, "Before a branch merges into main").
---

# Simplify a branch, once

Run it once per branch, on `git diff main...HEAD` and any changes not yet committed. It is no bug hunt, which is
`.github/skills/code-review`: every change it makes leaves every answer the graph gives as it was.

## Look from four angles

- **Reuse.** New code that does what a helper already does. In link.py: `one`, `found`, `_module`, `_dotted`,
  `_names_imported`, `_bindings`, `_star_source`, `_stars_of`, `_holds`; in model.py the cached indexes (`_tests`,
  `_into`, `_kinds`, `_bases`, `_takes`, `_covered`, `_by_last`) and `_file_of`; in extract.py `_end`, `_leaves`,
  `_names`, `_blocks`. Name the helper to call instead.
- **Simplification.** State that can be derived, copy and paste with a slight change, deep nesting, dead code (grep
  every caller), a convoluted condition, a docstring that restates the code. Name the simpler form.
- **Efficiency.** Work repeated for every name or import that a cache per module would do once; anything that grows
  with the square of a module's names, imports or stars. Measure before calling it costly: time `link` on facts
  extracted once, over the standard library and over a crafted worst case. Under about 5% of `build` on real code is
  no finding, unless a crafted file stalls a caller; then a timed test beside those in tests/test_golden.py holds it.
- **Altitude.** A special case laid over shared machinery where one rule at the right depth would serve; two places
  that decide one question, which drift apart.

## What a cleanup keeps

- The standard library alone, the same bytes for the same code, explicit stacks over input, McCabe complexity at most
  10, lines of 120.
- `_binds_itself`, `_holds` and `_star_holds` are asked while `_bindings` is being built: they never follow an
  import's binding, which would ask it again.
- Python 3.14 syntax such as `except A, B:` is valid.

## Apply, then prove nothing moved

Apply each finding that holds up. Skip one that would change an answer (it is the code review's) or reach well outside
the diff, and say so. Then:

```bash
uv run pytest -q
uv run python .github/skills/validate-change/corpus_diff.py main ../adk_spec ../adk_review
```

The corpus diff must say no record changed: a change that moves a record is no cleanup. One pass only. Report what
was applied, what was skipped, and why.
