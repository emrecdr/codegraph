---
name: add-golden-case
description: Add or change a case in tests/golden/resolution.json, the resolution contract codegraph shares with adk-review. Use whenever a change alters how an import resolves (its run path among it), which definition a name reaches, where a class member is defined, what a call reaches, or which pytest fixture a request takes.
---

# Add a golden case

`tests/golden/resolution.json` is run by codegraph and by adk-review's resolver; a difference is a finding for both.

1. Write the smallest layout that shows the rule, as `files` (path to text). A case whose answer depends on how the
   code runs gives the configuration too, as `config` (path to text: a `pyproject.toml`, a `setup.py`, a
   `pytest.ini`...), which the runner passes as `build`'s `config`.
2. Check each expected answer against CPython 3.14 (`.github/skills/cpython-ground-truth`: each root first in turn
   where a namespace portion meets a regular package); a fixture request against pytest's own `--fixtures-per-test`
   (`-v` shows a fixture whose name starts with `_`).
3. Give the answers under the keys the case needs:
   - `importers`: per file, its direct importers, tests included, as `graph.importers(path, tests=True)`: binding
     semantics, an import that runs it as a package on the way among them, an ambiguous one's candidates never (the
     runner never asks `candidates=True`, a "may" answer);
   - `symbols`: per file, the definition ids its imports reach, in import order, `""` where unknown;
   - `members`: per class id, per member, `list(graph.lookup(cls, member))`;
   - `callers`: per definition id, `sorted({one.user_id for one in graph.callers(id, tests=True)})`;
   - `head` and `broken`, for what a change breaks (`codegraph.diff`): `head` the files after it, null for one deleted;
     `moved`, where git moved a file, its base path to its head path, as `git diff -M --name-status` gives it;
     `broken` the lists `diff` gives that the case checks, `uses`, `imports`, `ambiguous`, `possibly`, `misfits` and
     `missing_imports`, as
     `.github/instructions/golden.instructions.md` writes them; run the entry on both trees, the base running and the
     head raising, or running where nothing breaks;
   - `callees`: per definition id, `sorted({held for one in graph.callees(id) for held in (one.symbol, *one.candidates)
     if held in ids})`, `ids` the graph's definitions' (an ambiguous call reaches each candidate, codegraph 0.5.0). A
     fixture's request is a call: its `callers` are the tests and fixtures requesting it, a test module's path where an
     autouse fixture runs for its tests;
   - `reads`: per user id, per name as written, `[status, reached]` of each of its uses of that name, sorted, as
     `sorted({(one.status, one.symbol or one.target) for one in graph.uses if (one.user_id, one.name) == (user,
     name)})` gives them: a patch's target (`mock.patch("a.b.c")`), checked by patching it under CPython 3.14 and
     printing what `temp_original` is, or the AttributeError entering the patch raises.
4. Give it a `name` that says the rule as a sentence, and a `from` naming the test or the message it came from, the
   answer CPython (or pytest) gave, and one real import, call or request the case stands for (repository, file and
   line), checked by reading it, which adk-review runs its own resolver on.
5. Append it with `json.dumps(held, indent=2, ensure_ascii=False)` and a trailing newline, then run
   `uv run pytest -q tests/test_golden.py -k "<a word of its name>"`.
6. Tell adk-review the case and why: its runner meets it next, and reads the keys it knows, so a new key breaks none
   of it. A difference it keeps on purpose is recorded in the file's `about`, never by weakening the case.
