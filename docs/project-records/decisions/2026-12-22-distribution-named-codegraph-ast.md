---
title: "The distribution is named codegraph-ast; the import names stay codegraph and codegraph_rag"
status: proposed
date: 2026-12-22
applies_to:
  - "pyproject.toml"
  - "README.md"
rejected:
  - "Keep the distribution name codegraph - PyPI's codegraph is another author's project (1.2.0, xnuinside), so pip install codegraph[mcp] fetched it (bcfdf8e)"
revisit_when: "The name codegraph-ast is taken on PyPI, or the owner chooses another name to publish under"
supersedes: []
superseded_by:
---

## Context

Decided on 2026-12-09, recorded here on 2026-12-22. The audit of 0.4.0 found that `pip install "codegraph[mcp]"`, the line the MCP server's docstring gave, fetched another author's project from PyPI (`bcfdf8e`).

## Decision

The distribution is `codegraph-ast`, free on PyPI and installed from git. The import names `codegraph` and `codegraph_rag`, and the MCP server's name, stay as they were (`bcfdf8e`). The owner's choice of 2026-12-09.

## Alternatives

Keep `codegraph` (tried: it was the name until `bcfdf8e`): an install fetched the wrong project.

## Consequences

Callers pin `codegraph-ast @ git+...`. A pin under the old name no longer installs: uv refuses it (`.github/skills/release/SKILL.md`, step 7). The code's own imports did not change.
