---
name: validate-change
description: Validate a change to codegraph before calling it done. Use after editing src/codegraph, to run the CI gate, prove each new test fails on the commit before, and compare the graphs of real code (the stdlib, site-packages, adk-spec, adk-review) before and after, explaining every changed record.
---

# Validate a change

A change is done when all four steps pass and every difference they show is explained.

## 1. The gate, as CI runs it on Windows, Ubuntu and macOS

```bash
uv sync --locked
uv run ruff check . && uv run ruff format --check . \
  && uv run pyrefly check && uv run pyrefly check --python-platform windows \
  && uv run pytest -q
```

## 2. Each new test fails on the commit before

A test that also passes before the fix tests nothing. Unpack the earlier `src` and run the new tests against it:

```bash
before=$(mktemp -d) && git archive HEAD src | tar -x -C "$before"
PYTHONPATH="$before/src" uv run pytest -q -p no:cacheprovider -k "<the new tests>" tests/
rm -rf "$before"
```

Each new test should fail there for the reason its name gives; a guard that pins behaviour already right passes on
both, and says so.

## 3. The graphs of real code, before and after

```bash
uv run python .github/skills/validate-change/corpus_diff.py <commit before> ../adk_spec ../adk_review
```

It builds each corpus with both versions and prints, per record kind, the records only one side holds, and each side's
build time, measured once. Every changed record must be explained: a fix changes what it set out to change and nothing
else. A build markedly slower than the commit's is measured properly before the change is called done. Expect the two
callers' own code to change rarely; where they do, say how in the commit and to them.

Pitfalls met before: comparing records by a key (path, line, name) collides where one line imports two modules;
compare whole records, as the script does. A corpus that another session edits between the two builds moves on its
own; the script builds both sides back to back.

## 4. The documents

README.md (the API and what a graph holds), CLAUDE.md and `.github/copilot-instructions.md` (the same rules, changed
together), the docstrings of what changed, and, for a resolution change, a golden case
(`.github/skills/add-golden-case`). A change of facts bumps `VERSION` (`.github/skills/release`).
