---
title: "codegraph_rag searches by BM25 over names, comments and docstrings with one step along imports, with no embeddings"
status: proposed
date: 2026-12-22
applies_to:
  - "src/codegraph_rag/search.py"
  - "src/codegraph_rag/repository.py"
  - ".github/skills/rag-benchmark/**"
rejected:
  - "Identifier words alone (the plan's search) - a changed file in the top 10 for 0.54 of commit messages against 0.99 for the shipped search (e20f651)"
  - "Embeddings (bge-small-en-v1.5, jina-embeddings-v2-base-code) - the best gained 0.7 points of recall@10, its interval holding zero, against the owner's gate of 5 points (e26662e)"
  - "Document words in the search index - 0.047 of MRR lost, tried for 0.4.0 (CLAUDE.md, section codegraph_rag)"
revisit_when: "A variant passes the gate in .github/skills/rag-benchmark: 5 points of recall@10 on subjects without code words, its interval above zero"
supersedes: []
superseded_by:
---

## Context

Decided on 2026-12-08, recorded here on 2026-12-22. The owner reviewed another agent's plan for a multi-repository search and decided each choice after measuring it (`e20f651`). The measurement replays real commits of codegraph, adk-spec and adk-review: `.github/skills/rag-benchmark`.

## Decision

BM25 over names, comments and docstrings, by file and by definition, fused after one step along the import graph, a test counting for half (`e20f651`). A change to ranking lands only where the benchmark's gate says so (`.github/skills/rag-benchmark`, "When a change lands"). Measured for 0.3.0: a changed file in the top 10 for 0.99 of the messages and 0.96 of the subjects without code words.

## Alternatives

Identifier words alone (tried): the plan's own search; 0.54 and 0.59 in the top 10, MRR 0.15 and 0.25 (`e20f651`).

Embeddings (tried): measured on 180 commits against the owner's gate; none passed. The numbers are kept in `.github/skills/rag-benchmark/SKILL.md` (`e26662e`).

Document words in the index (tried for 0.4.0): 0.047 of MRR lost (`CLAUDE.md`, section "codegraph_rag").

## Consequences

The search needs no model and no runtime dependency, and its rankings are deterministic. It misses questions that share no word with the code. A new retriever must pass the same gate before it lands.
