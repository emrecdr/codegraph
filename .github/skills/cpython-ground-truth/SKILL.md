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
3. Run it with `python3.14 -E -s entry.py` from that folder: the Python codegraph runs on and its answers were checked
   against (`requires-python`), never a bare `python3`, which may be a newer one (3.15, where `lazy import` parses).
   Never `-I`: isolated mode drops the script's own folder from `sys.path`, and every import then fails for the wrong
   reason.
4. Where the answer depends on the run's path (0.4.0), run the importing file the ways it runs: as a script
   (`python3.14 -E -s tools/run.py`), with `-m` from each folder above it, a test under pytest, and library code a test
   imports under pytest too, as the session's path is every file's it imports. A root a configuration declares goes on
   `sys.path` as its tool puts it: pytest's `pythonpath` by pytest itself, a packaged project's install root, and
   each installed member's of a uv workspace, by the entry inserting it first, as an install does (`-E` ignores
   `PYTHONPATH`); which members uv installs, `uv lock` says (`editable`, never `virtual`), with `--offline` in a
   scratch copy.
5. A namespace portion (a folder of no `__init__.py`) against a regular package or a module of the same name at
   another root (0.4.1): put the roots on `sys.path` from the entry, in each order in turn (`sys.path[:0] = roots`),
   import the dotted name, catching `ImportError`, and print the first part's `__file__` (None for a namespace
   package) and its `__path__` where it is a package. A regular package or a module on the path wins in either order
   and a portion is never imported: the name is the regular copy's file, or `ModuleNotFoundError` where that copy
   lacks the rest (`'mod' is not a package` behind a module); only with no regular one on the path is the portion's
   file the answer. codegraph takes the regular one only where it is on every run's path of the importing file (step
   4's runs); where the answer moves with the run or the order (two regular copies, or copies at two folders above the
   file), its honest answer is ambiguous.
6. A package on the way to a module the tree lacks (an import outside, a compiled `_native`, a folder of no
   `__init__.py`): put `print("ran", __name__)` in each `__init__.py` on the way; Python prints each before it loads
   the rest or raises, and those are the `packages` the import lists.
7. An import, or any answer, read from a diff (`impact_of_diff`): check each side in its own tree, as each line is
   mapped on its own side. The text as it was comes from git's objects (`git archive <base> | tar -x -C <folder>`, or
   `git show <base>:<path>` for one file), the text as it is from the working tree, or `git archive <head>` for a
   range. A changed line outside every definition, an import among them, runs when the module is imported, so the
   file is followed whole: a `print` on that line shows it running at the entry's import, where one inside a function
   runs only once it is called.
8. For a fixture request, run pytest's own `--fixtures-per-test` on the test (`-v` shows a fixture whose name starts
   with `_`): it lists each fixture a test takes and the file that defines it.

Read the result honestly:

- Where Python's answer depends on how the program runs (as a script or with `-m`, on which platform or version,
  whether an optional module imports), codegraph's honest answer is unknown, ambiguous or "at least": it is right to
  give none rather than one.
- Where Python's answer is certain and codegraph's differs, that is a defect: reproduce it in a unit test, fix it,
  and add the case to the golden file.
- Classes defined in alternative branches (`if sys.platform == "win32":` / `else:`) are both real: keeping both
  bodies' members is the "at least" answer; in one list of statements the later class is the one Python binds.
