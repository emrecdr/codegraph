---
applyTo: "tests/golden/**"
---

# The golden file: a contract shared with adk-review

`tests/golden/resolution.json` is run by codegraph (tests/test_golden.py) and by adk-review's own resolver. A
difference between the two is a finding for both, never a test to loosen on one side.

- Each case: `name`, `from` (where it came from: the CPython-checked answer and a real import it stands for), `files`
  (path to text), and any of `config` (configuration files' text by path, passed as `build`'s `config`), `importers`
  (each file's direct importers, tests included, as `graph.importers(path, tests=True)` gives them: binding semantics,
  a package run on the way among them, an ambiguous import's candidates never), `symbols` (per file, the definition
  ids its imports reach, in import order, `""` where unknown), `members` (per class id, each member's definitions as
  `Graph.lookup` gives them), `callers` (per definition id, the ids of the definitions whose calls may run it, as
  `sorted({one.user_id for one in graph.callers(id, tests=True)})`) and `callees` (per definition id, the ids its calls
  reach directly, as `sorted({held for one in graph.callees(id) for held in (one.symbol, *one.candidates) if held in
  ids})`, `ids` the graph's definitions', an ambiguous call reaching each candidate, codegraph 0.5.0), `reads` (per
  user id, per name as written, `[status, reached]` of each of its uses of that name, sorted, `reached` the symbol,
  else the target, else `""`: a patch's target, checked by patching it under CPython, amb #1180), and for the graph
  diff (amb #1179-#1181)
  `head` (the files after a change, a text by path, null for a file deleted, any other as `files` holds it), `moved`
  where a file moved (base path to head path, as git's rename detection gives it, passed as `diff`'s `moved`, amb #1182)
  and `broken` (what `diff(base, head, moved)` gives, holding only the lists the case checks: `uses` `[path, user, name,
  kind, lost]` and `imports` `[path, module, name, bound, lost]`, each by the head's record, `ambiguous` the same after
  `"use"` or `"import"`, `possibly` `[path, user, name, line]`, and since codegraph 0.5.0 (amb #1247-#1252, #1248)
  `misfits` `[path, user, name, kind, symbol, why, name]`, the head's call, the definition it misfits, why and the name
  it gives, and `missing_imports` `[path, module, name, bound]`; the base checked to run and the head to raise, or to
  run where nothing breaks). A call case's `from`
  names a real call it stands for: repository, file and line. adk-review's runner reads the keys it knows, so a new
  key breaks none of it. A fixture request is a call too: a fixture case is checked with pytest's own
  `--fixtures-per-test` (`-v` shows a fixture whose name starts with `_`).
- Every change of what an import, a call or a fixture request resolves to adds or adjusts a case here, not only a
  unit test (`.github/skills/add-golden-case`).
- Check each expected answer against CPython by running the files as real modules
  (`.github/skills/cpython-ground-truth`). Where Python's answer depends on how the program runs, the expected answer
  is the unknown one codegraph gives, and the case says so in its name.
- A known difference with adk-review is recorded in the file's `about` (a diamond's single pick, a star import it does
  not follow, a run path it does not read: no configuration and no `sys.path` edit, amb #1150), never by weakening a
  case.
- Write the file with `json.dumps(..., indent=2, ensure_ascii=False)` and a trailing newline, as it is.
