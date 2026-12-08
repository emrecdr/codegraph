---
name: cpython-ground-truth
description: Check what Python itself does with a layout of files, to decide whether codegraph's answer for an import, a re-export, a class member, a call or a pytest fixture is right. Use before calling a resolution finding a bug, and for every expected answer in a golden case.
---

# What CPython says

codegraph reads code without running it; CPython is the judge of what an import binds, which definition a member or a
call reaches, and pytest of which fixture a request takes. Run the same files as real modules in a temporary folder.

1. Write the files under a fresh temporary folder, exactly as the case gives them.
2. Add an entry script that imports what the case asks and prints where it came from: for a name,
   `print(repr(name.__module__))`; for a member of a class, the first class in `cls.__mro__` whose `vars()` holds it;
   for an attribute a method sets, `vars(instance)` after building one with no arguments; for a call, the
   `__module__` and `__qualname__` of what it calls, `type(obj).m` for a method on an object.
3. Run it with `python3 -E -s entry.py` from that folder. Never `-I`: isolated mode drops the script's own folder from
   `sys.path`, and every import then fails for the wrong reason.
4. Where the answer depends on the run's path (0.4.0), run the importing file the ways it runs: as a script
   (`python3 -E -s tools/run.py`), with `-m` from each folder above it, a test under pytest. A root a configuration
   declares goes on `sys.path` as its tool puts it: pytest's `pythonpath` by pytest itself, a packaged project's
   install root by the entry inserting it first, as an install does (`-E` ignores `PYTHONPATH`).
5. For a fixture request, run pytest's own `--fixtures-per-test` on the test (`-v` shows a fixture whose name starts
   with `_`): it lists each fixture a test takes and the file that defines it.

Read the result honestly:

- Where Python's answer depends on how the program runs (as a script or with `-m`, on which platform or version,
  whether an optional module imports), codegraph's honest answer is unknown, ambiguous or "at least": it is right to
  give none rather than one.
- Where Python's answer is certain and codegraph's differs, that is a defect: reproduce it in a unit test, fix it,
  and add the case to the golden file.
- Classes defined in alternative branches (`if sys.platform == "win32":` / `else:`) are both real: keeping both
  bodies' members is the "at least" answer; in one list of statements the later class is the one Python binds.
