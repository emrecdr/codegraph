---
applyTo: "src/codegraph/**/*.py"
---

# The library's source

- Standard library only: `dependencies = []` stays empty. `build` reads no file; only `store` does I/O, and `store`
  imports `tempfile` inside its writer, so a caller that never saves never pays for it.
- No recursion over input. Statements are walked with explicit stacks (`_Walker.walk`, `_blocks_of`, `_set_on`,
  `_attributes`); expressions are not walked, past a signature's parts, a base's or a decorator's dotted name, a
  literal `__all__` and the attributes a method sets on its object; a `sys.path` edit's folder is unwound one step at
  a time, at most `syspath._STEPS`. Configuration comes as text (`build`'s `config`), read by config.py.
- No source text in the graph: identifiers, paths and 1-based lines only. A message (`File.why`) is in the library's
  own words, never the parser's, which may quote the file. A base that is no name is written `callee()` or
  `extract.EXPRESSION`, never with its arguments.
- Never guess. Where Python's answer depends on what runs first, or two answers stand, the answer is unknown (`""`,
  `link._UNKNOWN`, `ambiguous` with `candidates`), never one picked.
- Deterministic: every record tuple sorted; no set's order reaches the output.
- McCabe complexity at most 10, line length 120. Python 3.14 syntax: `except A, B:` without parentheses is PEP 758.
- Docstrings and comments say why, and cite the review, the message (`amb #NNN`) or the measurement behind a rule.
- A change to what extraction or linking yields bumps `VERSION` in model.py and `version` in pyproject.toml, then
  `uv lock`. A change to the JSON's shape bumps `SCHEMA`. adk-spec imports `extract.PYTHON`, `model.stem_of`,
  `model.module_parts` and `words.words_of`: keep them as they are.
