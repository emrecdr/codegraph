---
applyTo: "src/codegraph/**/*.py"
---

# The library's source

- Standard library only: `dependencies = []` stays empty. `build` reads no file; only `store` does I/O, and `store`
  imports `tempfile` inside its writer, so a caller that never saves never pays for it.
- No recursion over input. Statements are walked with explicit stacks (`_Walker.walk`, `_blocks_of`, `_set_on`,
  `_attributes`), and statements and expressions together by uses.py's `_Walk`, its stack four lists so that it makes
  few objects the garbage collector counts; a declared type and a callee are unwound with loops, a callee's written
  name from its last `uses.PARTS` parts, so a chain of calls is not unwound again at each call; a `sys.path` edit's
  folder is unwound one step at a time, at most `syspath._STEPS`. Configuration comes as text (`build`'s `config`),
  read by config.py.
- A use is never resolved by a name matched across files: what scopes, imports and `Graph.lookup` do not reach stays
  `unresolved`, a call kept by its name as written.
- No source text in the graph: identifiers, paths and 1-based lines only. A message (`File.why`) is in the library's
  own words, never the parser's, which may quote the file. A base that is no name is written `callee()` or
  `extract.EXPRESSION`, never with its arguments, and a callee that is none so too (`make().run`); a string is read
  only where it is a dotted name.
- Never guess. Where Python's answer depends on what runs first, or two answers stand, the answer is unknown (`""`,
  `link._UNKNOWN`, `ambiguous` with `candidates`), never one picked.
- Deterministic: every record tuple sorted; no set's order reaches the output.
- McCabe complexity at most 10, line length 120. Python 3.14 syntax: `except A, B:` without parentheses is PEP 758.
- Docstrings and comments say why, and cite the review, the message (`amb #NNN`) or the measurement behind a rule.
- A change to what extraction or linking yields bumps `VERSION` in model.py and `version` in pyproject.toml, then
  `uv lock`. A change to the JSON's shape bumps `SCHEMA`. adk-spec imports `extract.PYTHON`, `model.stem_of`,
  `model.module_parts` and `words.words_of`: keep them as they are.
