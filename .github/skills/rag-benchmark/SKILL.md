---
name: rag-benchmark
description: Measure codegraph_rag's search on real repositories' history before and after a change to its ranking or its index, or before adding a retriever such as embeddings. Use after editing src/codegraph_rag/search.py.
---

# Measure the search

Every file is read from git's objects (the working tree is never touched) and indexed as codegraph_rag indexes a
repository; each method ranks files.

```bash
uv run python -P .github/skills/rag-benchmark/benchmark.py --per-repo 60 \
  ~/Projects/playground/codegraph ~/Projects/playground/adk_spec ~/Projects/playground/adk_review
uv run python -P .github/skills/rag-benchmark/benchmark.py --tests ...   # count the tests a commit changed too
```

The kinds of question:

- **whole message**: a sampled commit's message, asked of its parent; the answer, the non-test Python files the commit
  changed.
- **subject, code words taken out**: the same commit's subject without the words written as code, closer to a
  person's question (messages name identifiers).
- **by name** (at each repository's HEAD): `--per-repo` names of definitions outside the tests that one file alone
  defines, each asked three ways: the name alone, "where is NAME defined", "what does NAME do"; the answer, the
  defining file.
- **asks for a test** (at HEAD): `--per-repo` test functions, "which test checks that" and the words of the test's
  name (the first sentence of its docstring, code words taken out, where the name says fewer than three words); the
  answer, the test's file.

It prints hit@1, hit@5, hit@10, recall@10 and MRR for each kind, and each method's MRR against the shipped search's
with a paired bootstrap 95% interval.

## When a change lands

- A change to ranking or to the index lands only where its MRR interval is above zero on the kind of question it aims
  at, and every other kind, `--tests` among them, loses nothing beyond its interval (its interval against the shipped
  search holds zero, or is above it): the owner's reading of 2026-12-08, as a change aimed at names cannot gain on the
  subjects, whose code words are taken out. A fix for a defect a probe shows, which the benchmark's questions never
  reach, may land with no measured gain where it loses nothing (the owner's word of 2026-12-08, for the exact-name
  tier's caps).
- A new retriever (embeddings) lands only with 5 points of recall@10 on the subjects with the code words taken out,
  its interval above zero (the owner's gate of 2026-12-08). Measured for 0.4.0 on 180 commits, pinned at codegraph
  527a24c, adk_spec 0276eb5 and adk_review c682c15, no variant passed, so none was added. Fused into the shipped
  search: bge-small-en-v1.5 on the index's text -0.5 points; bge-small on code text +0.7 [-1.7, +3.0]; and
  jina-embeddings-v2-base-code on code text +0.3. Alone, every one lost 7 to 9 points, and names' MRR fell 0.22 to
  0.51. The shipped search already finds a changed file in the top 10 for 0.98 of the subjects: what recall@10 misses
  is the other files of a commit that changes several, which embeddings did not find. Code text fused lifted the
  subjects' MRR by 0.04-0.06, with the interval above zero, but code text is outside the index (names, comments and
  docstrings alone). The vectors moved with batching (4 of 2,880 top-10 lists), so the rankings are not
  byte-reproducible; and the runtime is 155 MB, peaking at 2 GB of memory.
- Add the variant to `rankers()` in `benchmark.py`, run it, and cite the numbers in `search.py`'s docstring.

## Measured on 2026-12-08 (170 commits; 60 names and 60 tests per repository at HEAD; codegraph, adk_spec, adk_review)

MRR, and the defining file or the test first (hit@1) for the questions at HEAD:

| method | whole message | subject without code words | name alone | where is NAME defined | what does NAME do | which test checks that ... |
| --- | --- | --- | --- | --- | --- | --- |
| shipped (`find`, `context`) | 0.84 | 0.71 | 1.00 (1.00) | 0.88 (0.82) | 0.93 (0.89) | 0.03 (0.00) |
| tests ranked as code (`--tests`) | 0.71 | 0.51 | 1.00 (1.00) | 0.86 (0.81) | 0.92 (0.88) | 0.93 (0.88) |
| the plan's identifier words, plain count | 0.14 | 0.27 | 0.85 (0.77) | 0.65 (0.48) | 0.85 (0.77) | 1.00 (1.00) |
| names not ranked first (before 0.3.3) | 0.84 | 0.71 | 0.80 (0.68) | 0.63 (0.46) | 0.80 (0.68) | 0.03 (0.00) |

hit@10 for the shipped search: 0.98 of the messages, 0.95 of the subjects. The plan's plain count answers the tests
perfectly only because the question is the test's own name, which it alone weighs whole.

A name comes first only where at most three files define it (review round 1 of 0.3.3: `__init__` put twelve files
first). On 172 commits, against every defining file first, at most 1, 2 and 3 files gave the whole messages MRR +0.009
[-0.002, +0.024], +0.007 [+0.000, +0.019] and +0.000, and left every other kind as it was, with `--tests` too (+0.010,
+0.007 and +0.000 on the messages); 3 is kept, the largest that lost nothing. `names first, however many define them`
measures it again. Names whose files are more than three together come first neither (review round 2 of 0.3.3: twelve
names, one file's each, filled every slot); on the same 174 commits and 180 names before and after, every kind's MRR
stayed as it was, and with tests ranked as code, the whole messages' went down 0.003.
