---
applyTo: "tests/golden/**"
---

# The golden file: a contract shared with adk-review

`tests/golden/resolution.json` is run by codegraph (tests/test_golden.py) and by adk-review's own resolver. A
difference between the two is a finding for both, never a test to loosen on one side.

- Each case: `name`, `from` (where it came from: the CPython-checked answer and a real import it stands for), `files`
  (path to text), and any of `config` (configuration files' text by path, passed as `build`'s `config`), `importers`
  (each file's direct importers, tests included), `symbols` (per file, the definition ids its imports reach, in import
  order, `""` where unknown) and `members` (per class id, each member's definitions as `Graph.lookup` gives them).
- Every resolution change adds or adjusts a case here, not only a unit test.
- Check each expected answer against CPython by running the files as real modules (`.github/skills/
  cpython-ground-truth`). Where Python's answer depends on how the program runs, the expected answer is the unknown
  one codegraph gives, and the case says so in its name.
- A known difference with adk-review is recorded in the file's `about` (a diamond's single pick, a star import it does
  not follow), never by weakening a case.
- Write the file with `json.dumps(..., indent=2, ensure_ascii=False)` and a trailing newline, as it is.
