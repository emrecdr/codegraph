---
name: add-golden-case
description: Add or change a case in tests/golden/resolution.json, the resolution contract codegraph shares with adk-review. Use whenever a change alters how an import resolves, which definition a name reaches, or where a class member is defined.
---

# Add a golden case

`tests/golden/resolution.json` is run by codegraph and by adk-review's resolver; a difference is a finding for both.

1. Write the smallest layout that shows the rule, as `files` (path to text).
2. Check each expected answer against CPython (`.github/skills/cpython-ground-truth`).
3. Give the answers under the keys the case needs:
   - `importers`: per file, its direct importers, tests included, as `graph.importers(path, tests=True)`;
   - `symbols`: per file, the definition ids its imports reach, in import order, `""` where unknown;
   - `members`: per class id, per member, `list(graph.lookup(cls, member))`;
   - `callers`: per definition id, `sorted({one.user_id for one in graph.callers(id, tests=True)})`;
   - `callees`: per definition id, `sorted({one.symbol for one in graph.callees(id) if one.symbol})`. A call case's
     `from` names a real call it stands for (repository, file, line), checked by reading it.
4. Give it a `name` that says the rule as a sentence, and a `from` naming the test or the message it came from, the
   answer CPython gave, and one real import the case stands for (repository, file and line), which adk-review runs
   its own resolver on. A case that needs configuration gives it as `config` (path to text), passed as `build`'s
   `config`.
5. Append it with `json.dumps(held, indent=2, ensure_ascii=False)` and a trailing newline, then run
   `uv run pytest -q tests/test_golden.py -k "<a word of its name>"`.
6. Tell adk-review the case and why: its runner meets it next. A difference it keeps on purpose is recorded in the
   file's `about`, never by weakening the case.
