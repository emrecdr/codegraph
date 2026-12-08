---
name: rag-benchmark
description: Measure codegraph_rag's search on real repositories' history before and after a change to its ranking or its index, or before adding a retriever such as embeddings. Use after editing src/codegraph_rag/search.py.
---

# Measure the search

The question is a commit's message; the answer, the non-test Python files the commit changed. For each sampled commit
the parent is read from git's objects (the working tree is never touched) and indexed as codegraph_rag indexes a
repository; each method ranks files.

```bash
uv run python -P .github/skills/rag-benchmark/benchmark.py --per-repo 60 \
  ~/Projects/playground/codegraph ~/Projects/playground/adk_spec ~/Projects/playground/adk_review
uv run python -P .github/skills/rag-benchmark/benchmark.py --tests ...   # count the tests a commit changed too
```

It prints, for whole messages and for subjects with the code words taken out (closer to a person's question: messages
name identifiers), hit@5, hit@10, recall@10 and MRR, and each method's MRR against the shipped search's with a paired
bootstrap 95% interval.

## When a change lands

- A change to ranking or to the index lands only where its interval is above zero, on both kinds of question, and
  where `--tests` shows no loss beyond its interval.
- A new retriever (embeddings) lands only with 5 points of recall@10 on the subjects with the code words taken out,
  its interval above zero (the owner's gate of 2026-12-08).
- Add the variant to `rankers()` in `benchmark.py`, run it, and cite the numbers in `search.py`'s docstring.

## Measured on 2026-12-08 (150 commits of codegraph, adk_spec and adk_review)

| method | hit@10 | MRR, whole message | hit@10 | MRR, subject without code words |
| --- | --- | --- | --- | --- |
| shipped (`find`, `context`) | 0.99 | 0.89 | 0.96 | 0.75 |
| tests ranked as code (`find --tests`) | 0.97 | 0.68 | 0.87 | 0.53 |
| the plan's identifier words, plain count | 0.54 | 0.15 | 0.59 | 0.25 |
