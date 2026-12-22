# Hard rules

<!--
Rules that must never break. Only a human changes this file.
Start with three to five. A preference is not a hard rule.
Other texts call them invariants.
"Enforced by" names a file in backticks, and that file must contain the ID. If no check is possible, write: review - who checks it, and when.
Never delete an entry. Add "- Status: retired, REASON" to it.

Example:
  RULE-001: Webhooks are idempotent
  - Rule: A repeated webhook MUST change nothing.
  - Why: The payment provider sends duplicates. See docs/project-records/incidents/2026-03-02-double-refund.md.
  - Enforced by: `tests/test_webhook.py`
Write the ID line as a level-two heading.
-->

## RULE-001: The same code gives the same bytes
- Rule: `to_json()` MUST be identical for the same files, in any file order and with any hash seed.
- Why: Other tools compare and cache graphs. A random order looks like a change.
- Enforced by: `tests/test_invariants.py`

## RULE-002: Never guess
- Rule: An import that two files can answer MUST be `ambiguous` and name each candidate.
- Why: A wrong answer that looks sure is worse than an open one. A review or a spec would trust it.
- Enforced by: `tests/test_imports.py`, `tests/test_golden.py` (the golden file adk-review runs too)

## RULE-003: No source text in the graph
- Rule: A graph MUST hold no source text beyond identifiers, paths and line numbers.
- Why: Not recorded. The rule was set in v1 (`d19c257`), by the owner's decisions of 27 November 2026.
- Enforced by: `tests/test_symbols.py`

## RULE-004: No runtime dependency and no network
- Rule: The package `codegraph` MUST use only the standard library and none of its modules that reach the network, and `dependencies` MUST stay empty.
- Why: Not recorded. The rule was set in v1 (`d19c257`), by the owner's decisions of 27 November 2026.
- Enforced by: `tests/rag/test_boundaries.py`
