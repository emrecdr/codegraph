# Vision

<!-- One page. Written once by a human. When the purpose changes, change it here and tell the reason in STORY.md. -->

## Why this project exists

`codegraph` builds a deterministic graph of a Python repository from the text of its files. adk-spec and adk-review build on it. `codegraph_rag` answers questions about several repositories from these graphs.

Who has the need: adk-spec and adk-review. The first commit (`d19c257`) says the library was agreed between their two sessions, built by adk-spec's session and reviewed by adk-review's. What they did before: adk-review resolved imports with its own resolver, `core/blast.py`, whose rules codegraph took over in its first review round (`8c26f0e`).

Not recorded yet: the problem in the owner's own words, and what adk-spec used before.

## What success looks like

Not recorded yet.

## What we will not build

- A ranking of results: ranking belongs to the caller, by the owner's decision. See decision `2026-12-22-ranking-left-to-callers`.
- Embeddings in `codegraph_rag`'s search, unless a variant passes the owner's gate. See decision `2026-12-22-search-without-embeddings`.
- Other languages than Python: v1 is Python only, by the owner's decision of 27 November 2026 (`d19c257`). Not reopened in writing since.

## Where it came from

The owner's decisions of 27 November 2026, after the adk-spec and adk-review sessions agreed on a shared graph library on the messageboard (#699-#710). Source: commit `d19c257`.
