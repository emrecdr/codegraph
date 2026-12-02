---
name: release
description: Cut a codegraph release - bump VERSION, regenerate uv.lock, commit on a branch in the project's style, review it as CLAUDE.md asks, wait for CI on the branch, then merge and push, and tell adk-spec and adk-review. Use when a validated change is ready to leave the working tree.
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
3. **Commit** on a feature branch cut from `develop`, never straight on `main`. The subject starts `codegraph:` (or
   `ci:` for workflows); the body says what changed, why, where the finding came from (a review, a message such as
   `amb #764`), and what was measured: the tests that fail before, the records real code changes.
4. **Review.** Before the merge, the owner's rule in CLAUDE.md ("Before a branch merges into main"): one simplify
   pass, then review rounds by validated majors, at most three; skipped for a version-number bump, a very small
   change or a docs-only change, which the agent decides and says why. Run once over one branch that holds every
   approved task done in one go, never once a task: a feature joins `develop` by a rebase onto it and
   `git merge --ff-only`, with no gate or CI run of its own; the gate (step 2) runs on `develop`, and a release
   pushes `develop`, waits for its CI as step 5 says, and fast-forwards `main` to it; `develop` stays.
5. **CI on `develop`, then merge** only on the owner's word: push `develop` and watch its run on Windows, Ubuntu and
   macOS (`gh run watch <id> --exit-status`) until all three pass, rerunning a macOS job cancelled for runner capacity
   (`gh run rerun <id> --failed`); then `git fetch origin`, check that `origin/main` is an ancestor of `develop`,
   `git push origin develop:main`, and fast-forward the local `main`.
6. **Clean up** once `main` holds the work: delete each merged feature branch, locally and on origin
   (`git push origin --delete <branch>`), with its worktree (`git worktree remove`), and the scratch files the work
   left; `git fetch --prune`; `develop` stays. Then check the clean state: `main` and `develop` match `origin`, no
   stash, no other branch or worktree, and nothing the work made is left uncommitted. (`git status`, `git stash list`,
   `git branch -a`, `git worktree list`).
7. **Tell the callers** the pushed commit and, for each, what changes in what it uses: adk-spec pins codegraph by
   commit; adk-review runs the golden file. A graph kept by an earlier version is refused and built again.
