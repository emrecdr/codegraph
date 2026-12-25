---
applyTo: "tests/**/*.py"
---

# The tests

- Build graphs from inline `{path: text}` dicts with `graph()` from tests/conftest.py (`from conftest import graph`),
  or `build(..., commit="c")` where a test needs `unread=`, `config=` or `installed=`. There are no fixture trees on
  disk.
- pytest runs with `filterwarnings = ["error"]`: a warning anywhere fails the run.
- A test for a fix must fail on the commit before the fix. Check it: extract that commit's `src` with `git archive`
  into a temporary folder and run the test with `PYTHONPATH` set to it (see `.github/skills/validate-change`).
- Name a test by what it holds, as a sentence; its docstring says which review or message found the case.
- tests/test_invariants.py checks properties every graph holds over seeded random trees of colliding names (`SEEDS`),
  and byte-identical output under several hash seeds. A change must keep them; a new rule may add a property there.
- The timed tests in tests/test_golden.py come from measured limits (a cycle of 3,000 imports, a path 1,000 folders
  deep, star imports passing names to each other, many copies of one package, a list of 50,000 names and a chain of
  calls as deep as the platform's parser takes, 50,000 calls of one function and one method, fixtures requested under
  400 folders of conftest.py files, a notebook of 3,000 lines IPython runs, among others): keep their bound at 5 s,
  but the module of many imports and classes, whose wider bound was measured on GitHub's macOS runner (its docstring),
  and the star imports and the dispatching calls, at 1 s, as at 5 s each still passed without its cache (measured on
  2026-12-25). Each asserts on the process's CPU time (`time.process_time`), never the wall clock, which a busy machine
  stretches: given an eighth of a CPU, two that take about 1 s took 7 and 10 s by the wall clock, 1.1 and 1.5 s by CPU
  time (measured). The parser's depth follows the C stack, 20,000 calls on macOS and Linux, 5,000 on Windows: a test that needs one input on
  every system asks the parser first.
- tests/test_guards.py and tests/rag/test_rag_guards.py hold rules a wrong edit broke with every other test passing: a line
  a test runs is not a line a test checks. For a new guard, make the wrong edit in a scratch copy of `src` (drop it, or
  swap its `and` and `or`) and see a test fail.
- tests/ is not type-checked by pyrefly, but ruff checks and formats it.
- `tests/rag/` holds codegraph_rag's tests: real git repositories made in `tmp_path` by `rag_helpers.py` (discovery,
  commit labels, pins and the cache all ask git), their files inline text. `test_mcp.py` runs where the `mcp` extra
  is installed (`uv sync --locked --all-extras`), and is skipped where it is not; `test_scripts.py` runs the console
  scripts `uv sync` installed with the project. `test_concurrency.py` asks a workspace from `THREADS` threads at once, a
  slow fake open or index making each thread ask while the first is still at it: a new lazy index or shared state is
  tested so. `test_diff.py` keeps, beside each assertion that a git call runs or writes nothing, a probe that git
  itself does without the guard (a filter, a submodule's `git status`, a partial clone's fetch): a new guard gets one.
