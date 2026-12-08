---
name: release
description: Cut a codegraph release - bump VERSION, regenerate uv.lock, commit on a branch in the project's style, review it as CLAUDE.md asks, push develop and wait for the ci workflow on Windows, Ubuntu and macOS, then fast-forward main, clean up, and tell adk-spec and adk-review. Use when a validated change is ready to leave the working tree.
---

# Release

1. **Version.** A change to what extraction or linking yields bumps `VERSION` in `src/codegraph/model.py` and
   `version` in `pyproject.toml` to the same string (test_serial.py checks they agree); a change to the JSON's shape
   bumps `SCHEMA` too. `VERSION` is the distribution's version, so a release of codegraph_rag alone bumps it as well.
   Then:

   ```bash
   uv lock
   uv sync --locked --all-extras
   ```

   `uv.lock` records the version: without `uv lock`, CI's `uv sync --locked` fails. `--all-extras` keeps the `mcp`
   extra, which the type check of `codegraph_rag/mcp_server.py` and `tests/rag/test_mcp.py` need.
2. **Gate.** Run `.github/skills/validate-change` in full.
3. **Commit** on a feature branch cut from `develop`, never straight on `main`. The subject starts `codegraph:` (or
   `ci:` for workflows); the body says what changed, why, where the finding came from (a review, a message such as
   `amb #764`), and what was measured: the tests that fail before, the records real code changes.
4. **Review.** Before the merge, the owner's rule in CLAUDE.md ("Before a branch merges into main"): one simplify
   pass, then review rounds by validated majors, at most three; skipped for a version-number bump, a very small
   change or a docs-only change, which the agent decides and says why. Run once over one branch that holds every
   approved task done in one go, never once a task, and never while a feature or request the owner asked for is still
   in progress: a feature joins `develop` by a rebase onto it and `git merge --ff-only`, with no gate or CI run of its
   own; the gate (step 2) runs on `develop`, and a release pushes `develop`, waits for its CI as step 5 says, and
   fast-forwards `main` to it; `develop` stays. Every approved task releases together: one still in progress holds
   the release, unless the owner explicitly approves releasing the rest apart.
5. **CI on `develop`, then merge** only on the owner's word: push `develop`, then find the run of the `ci` workflow
   on the pushed commit by its name, `gh run list --workflow ci --branch develop --commit <sha>`, never the commit's
   first run, which may be `copilot-setup-steps` (it runs when its own file changes, and once moved `main` before the
   tests had finished). Watch it (`gh run watch <id> --exit-status`) until Windows, Ubuntu and macOS all pass,
   rerunning a macOS job cancelled for runner capacity (`gh run rerun <id> --failed`); then `git fetch origin`, check
   that `origin/main` is an ancestor of `develop`, `git push origin develop:main`, and fast-forward the local `main`.
6. **Clean up** as the rule's step 7 says, once `main` holds the work: delete each merged feature branch, locally and on
   origin (`git push origin --delete <branch>`), with its worktree (`git worktree remove`), and the temporary files the
   work made; `git fetch --prune`. Then check the clean state (`git status`, `git stash list`, `git branch -a`,
   `git worktree list`): `main` and `develop` match `origin`; report any branch, worktree or stash the work did not
   make, and delete none of them; `develop` stays.
7. **Tell the callers** the pushed commit and, for each, what changes in what it uses: adk-spec pins codegraph by
   commit; adk-review runs the golden file. A graph kept by an earlier version is refused and built again.
