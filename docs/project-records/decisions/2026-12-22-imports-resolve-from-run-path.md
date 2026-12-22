---
title: "An absolute import resolves only from the folders a run of its file puts on the path"
status: accepted
date: 2026-12-22
applies_to:
  - "src/codegraph/link.py"
  - "src/codegraph/config.py"
  - "src/codegraph/syspath.py"
rejected:
  - "Any single file in the tree that answers the module (adk-review's lone-file fallback) - 50 wrong local answers against CPython 3.14, arjancodes-examples 45 and ruview 5 (527a24c)"
revisit_when: "A corpus checked against CPython shows a wrong local answer that the run-path rule causes"
supersedes: []
superseded_by:
---

## Context

Decided on 2026-12-08, recorded here on 2026-12-22. codegraph had taken adk-review's resolution rules (`8c26f0e`). Checked against CPython 3.14 over the standard library, adk-spec, adk-review, codegraph, arjancodes-examples and ruview, every wrong local answer came from one rule: a module that a single file anywhere in the tree answers was taken, though no run of the importer reaches it (`527a24c`).

## Decision

An absolute import resolves only from the folders a run of its file puts on the path: its own folder and those above it, the roots its configuration declares or an environment installs (passed as text, `build(config=..., installed=...)`), and the folders its own `sys.path` edits add. The full rule is in `CLAUDE.md`, section "Import resolution", and in `link.py`'s docstring.

## Alternatives

adk-review's lone-file fallback (tried: it was the rule until `527a24c`): 50 wrong local answers against CPython.

## Consequences

Answers match CPython where the old rule guessed. A caller must pass its configuration's text: with none, a `src` layout's tests read their package as outside (`CLAUDE.md`). `Graph.off_path` names the files that would answer such an import (`2343aae`). adk-review's resolver reads no configuration, so some golden cases are known differences, listed in the golden file's `about`.
