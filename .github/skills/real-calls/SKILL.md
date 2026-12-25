---
name: real-calls
description: Compare codegraph's calls with the calls that really ran in a project's tests, to find wrong answers, false zeros and shapes codegraph does not read. Use when looking for what to improve next, or to measure a change to how a call resolves.
---

# What really ran

The tests of this repository check the shapes someone thought of. This check finds the others: CPython records which
definition each call of a project ran while the project's own tests run, and the graph is asked about each. On
2026-12-25 it found in an hour a certain answer that was wrong (click's `convert_type`, read by an earlier overload)
and the shape missed most often (`with x:`), which every review round before it had passed.

1. **Choose projects**, public ones with a fast test suite and different styles, beside this repository. This runs
   their code: only a project you trust, in a scratch copy, never in adk-spec's or adk-review's own folder.
2. **Make each its own environment** in the scratch folder, with Python 3.14, the project's test dependencies and the
   project itself installed editable (or its `src` on `PYTHONPATH`), so that the copy recorded is the copy compared.
3. **Record**, from the project's folder, its own test options after `-p record_calls`:

   ```bash
   CALLS_ROOT=$PWD CALLS_OUT=<scratch>/calls.json PYTHONPATH=<codegraph>/.github/skills/real-calls \
     <its python> -m pytest -q -p record_calls
   ```

   Its tests must pass as they do without the plugin. Run them in one process: where the project's options start
   pytest-xdist (`-n auto`), add `-n 0`, as each process writes `CALLS_OUT` and the last one's calls stand alone. A
   suite too slow to record whole is recorded in parts.
4. **Compare**, from codegraph's folder, and show examples of each answer that is not `found`:

   ```bash
   uv run python .github/skills/real-calls/compare_calls.py <project> <scratch>/calls.json 20
   ```

   For a change, run it twice, the second time with the earlier `src` first on `PYTHONPATH`
   (`.github/skills/validate-change` unpacks one).
5. **Read every `another definition` and `outside`.** Each is a wrong answer, or a definition that ran under another
   name: a class whose `__module__` its package sets (httpx), a function a test replaced, a class behind a
   `typing.Protocol`, whose method `Graph.protocol_callers` lists apart as a lead (`sign.py`'s `_Index`, here). Reproduce
   a wrong one with a few lines under CPython (`.github/skills/cpython-ground-truth`) before calling it a bug.
6. **Count `not said` by shape**, never one by one: a shape codegraph does not read is worth reading where many
   projects hold it, the ones that use codegraph among them. Name the shape as a limit where it is not.

Limits: a call no test runs is not seen, so this never shows that an edge codegraph lists is wrong; a call is matched by
its file and line, so two calls on one line stand for each other, as do those in one call written over several lines; a
nested function and a lambda are no definitions of the graph, and are left out; and a call of an object (its
`__call__`) and one of a function `functools.cache` holds are not recorded, as CPython calls the object, whose code it
does not say.
