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
  `sorted({one.user_id for one in graph.callers(id, tests=True)})`) and `callees` (per definition id, the ids its
  calls reach directly, as `sorted({one.symbol for one in graph.callees(id) if one.symbol})`). A call case's `from`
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
