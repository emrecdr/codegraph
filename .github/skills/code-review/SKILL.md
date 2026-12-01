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
