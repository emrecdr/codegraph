---
title: "codegraph ranks nothing: ranking belongs to each caller"
status: proposed
date: 2026-12-22
applies_to:
  - "src/codegraph/**"
rejected:
  - "PageRank, word weights and hubs inside codegraph - shipped in v1 (d19c257), taken out by the owner's call in its first review round (8c26f0e)"
revisit_when: "adk-spec and adk-review both need the same ranking and ask for it in the library"
supersedes: []
superseded_by:
---

## Context

Decided on 2026-11-27, recorded here on 2026-12-22. v1 (`d19c257`) shipped `ranked` (a personalised PageRank near its seeds), `hubs`, and word weights in `matching`. Its own measurement: on seven real requests the file asked about stood at place 5.7 on average, from 20.4 before matching and ranking were tuned.

## Decision

The owner's call in v1's review round (`8c26f0e`): ranking (PageRank, word weights) and hubs belong to each caller. `rank.py`, `ranked` and `hubs` left the library, and `matching` became a plain count of shared words. `CLAUDE.md`, section "Invariants", keeps the rule. The reason behind the call is not recorded beyond these words.

## Alternatives

Ranking inside codegraph (tried): shipped in v1 and removed one review round later. No measurement is recorded for why it left.

## Consequences

codegraph stays a plain lookup, and each caller ranks as it needs. `codegraph_rag` ranks its own search as a caller of codegraph (`CLAUDE.md`, section "codegraph_rag"), under its benchmark gate: see decision `2026-12-22-search-without-embeddings`. A request to put PageRank, hubs or clusters back into the core reopens this decision.
