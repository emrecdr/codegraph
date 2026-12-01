---
name: release
description: Cut a codegraph release - bump VERSION, regenerate uv.lock, commit in the project's style, merge and push, watch CI, and tell adk-spec and adk-review. Use when a validated change is ready to leave the working tree.
---

# Release

1. **Version.** A change to what extraction or linking yields bumps `VERSION` in `src/codegraph/model.py` and
   `version` in `pyproject.toml` to the same string; a change to the JSON's shape bumps `SCHEMA` too. Then:

   ```bash
   uv lock
   uv sync --locked
   ```

   `uv.lock` records the version: without `uv lock`, CI's `uv sync --locked` fails.
2. **Gate.** Run `.github/skills/validate-change` in full.
3. **Commit** on a branch, never straight on `main`. The subject starts `codegraph:` (or `ci:` for workflows); the
   body says what changed, why, where the finding came from (a review, a message such as `amb #764`), and what was
   measured: the tests that fail before, the records real code changes.
4. **Merge and push** only on the owner's word: `git fetch origin`, check that `origin/main` is an ancestor of the
   branch, `git merge --ff-only`, `git push origin main`, then delete the branch.
5. **CI.** Watch the run on Windows, Ubuntu and macOS (`gh run watch <id> --exit-status`) until all three pass.
6. **Tell the callers** the pushed commit and, for each, what changes in what it uses: adk-spec pins codegraph by
   commit; adk-review runs the golden file. A graph kept by an earlier version is refused and built again.
