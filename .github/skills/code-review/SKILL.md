---
name: code-review
description: Review a change to codegraph against its invariants and its validation discipline. Use when reviewing a pull request or a diff of this repository.
---

# Review a codegraph change

Report a finding only after reproducing it with a probe; say what was checked and how.

## The invariants

- No network, no runtime dependency, no I/O outside `store`; `build` reads no file.
- No source text in the graph: identifiers, paths and 1-based lines only; messages in the library's own words; a base
  that is no name written `callee()` or `<expression>`, never with its arguments.
- Never guess: where Python's answer depends on what runs, or two answers stand, the answer is unknown or ambiguous,
  never one picked. Check try/except fallbacks, star imports, names bound twice, alternative branches.
- Deterministic: sorted records, no set's order in the output, the same bytes under any hash seed.
- No recursion over input: explicit stacks; McCabe complexity at most 10; line length 120.
- Thread-safe parsing: the warnings filter keyed to `<codegraph>`, never `catch_warnings`.

## The discipline

- Each new test fails on the commit before (`.github/skills/validate-change`, step 2).
- Real code's graphs compared before and after, every changed record explained (step 3).
- A resolution change has a golden case (`.github/skills/add-golden-case`), checked against CPython.
- A change of facts bumps `VERSION` in model.py and pyproject.toml, and `uv.lock` is regenerated.
- README.md, CLAUDE.md and `.github/copilot-instructions.md` say the change, the last two alike.
- adk-spec imports `extract.PYTHON`, `model.stem_of`, `model.module_parts` and `words.words_of`: they stay as they
  are.
- Windows: paths are git's, with `/`; CRLF and a byte-order mark are read as Python reads them.

## Rounds before a merge

CLAUDE.md's "Before a branch merges into main", as this skill runs it, after one pass of `.github/skills/simplify`:

1. **Round 1** reviews the branch's diff against `main`.
2. **Validate every finding before fixing it**: reproduce it with a probe or a test that fails first. One that does
   not reproduce is reported, never fixed.
3. **Fix every valid finding** with the smallest sound fix. Where a fix would be large and the case rare (measure it
   on real code), a sentence in the guide that names the limit may be the fix. Name each declined finding with its
   reason.
4. **A major** is a real defect at major severity or above: a wrong definite answer, a broken invariant above, a crash
   or a hang on some input, or a graph `store` should refuse and reads. A missing answer where one is certain, a
   documented limit or a nit is no major.
5. **Round 2** runs only if round 1 found at least one major; **round 3** only if round 2 found two or more.
   Otherwise the last round's valid findings are fixed and the review ends there. Never a fourth round.
6. A version-number bump, a very small change or a docs-only change skips the rounds, which the reviewer decides and
   says why. The gate, CI on the branch and the merge follow either way (`.github/skills/release`).
