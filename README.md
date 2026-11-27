# codegraph

A small, deterministic graph of a Python repository's code, built from the files' text with the standard library's
`ast`: no I/O, no network, no dependency. It holds no source text beyond identifiers, paths and line numbers.

```python
from codegraph import build, looks_like_test

graph = build({"pkg/core.py": "class Engine: ...\n"}, commit="abc123", tests=looks_like_test)
graph.definition("Engine")  # every definition a name could be
graph.importers("pkg/core.py")  # who imports a file; transitive=True follows on
graph.tests_for("pkg/core.py")  # the test files that reach it
graph.ranked({"pkg/core.py": 1.0}, limit=20)  # files ranked for a request
graph.unparsed()  # what every answer is "at least" of
```

Each caller reads files its own way and passes their text: adk-spec from the files git lists in a working tree,
adk-review from git objects at a commit. Python 3.14 only; files of other languages are listed as unparsed.
