---
name: release
description: Cut a codegraph release - bump VERSION, regenerate uv.lock, commit on a branch in the project's style, review it as CLAUDE.md asks, push develop and wait for every workflow run on the pushed commit (ci on Windows, Ubuntu and macOS among them), then fast-forward main, clean up, and tell adk-spec and adk-review. Use when a validated change is ready to leave the working tree.
---

# Release

1. **Version.** A change to what extraction or linking yields bumps `VERSION` in `src/codegraph/model.py` and
   `version` in `pyproject.toml` to the same string (test_serial.py checks they agree); a change to the JSON's shape
   bumps `SCHEMA` too. `VERSION` is the distribution's version (`codegraph-ast`, its name since 0.4.1: PyPI's
   `codegraph` is another author's), so a release of codegraph_rag alone bumps it as well. Then:

   ```bash
   uv lock
   uv sync --locked --all-extras
   ```

   `uv.lock` records the version: without `uv lock`, CI's `uv sync --locked` fails. `--all-extras` keeps the `mcp`
   extra, which the type check of `codegraph_rag/mcp_server.py` needs, and `tests/rag/test_mcp.py` to run.
2. **Gate.** Run `.github/skills/validate-change` in full.
3. **Commit** on a feature branch cut from `develop`, never straight on `main` (a fix that cannot wait branches from
   `main`, with the owner's word, its CI run through a pull request into `main`, as `ci.yml` runs on pushes to
   `develop` and on pull requests into `develop` or `main` alone; `main` fast-forwards to the commit that pull request
   passed, and `develop` then takes it in). The subject starts `codegraph:` (or `ci:` for
   workflows); the body says what changed, why, where the finding came from (a review, a message such as `amb #764`),
   and what was measured: the tests that fail before, the records real code changes.
4. **Review.** Before the merge, the owner's rule in CLAUDE.md ("Before a branch merges into main"): one simplify
   pass, then review rounds by validated majors, at most three, then a fourth and a fifth, code review alone, only
   where the round before found a major the previous round's own fixes caused, never a sixth; skipped for a
   version-number bump (a dependency pin moved with its lock is one, unless it forces code to change), a very small
   change or a docs-only change, which the agent decides and says why. Run once over one branch that holds every
   approved task done in one go, never once a task, and never while a feature or request the owner asked for is still
   in progress, unless the owner clearly approves or asks to deploy what `develop` holds now; one already running
   stops for a change request only if it has just started, else the agent asks the owner first. A feature joins
   `develop` by a rebase onto it and `git merge --ff-only`, with no gate or CI run of its own; the gate (step 2) runs
   on `develop`, and a release pushes `develop`, waits for its CI as step 5 says, and fast-forwards `main` to it;
   `develop` stays. Every approved task releases together: one still in progress holds the release, unless the owner
   explicitly approves releasing the rest apart.
5. **CI on `develop`, then merge** only on the owner's word: push `develop`, then list every workflow run on the
   pushed commit, `gh run list --branch develop --commit <sha>`: `ci` on Windows, Ubuntu and macOS, `project-records`
   (its gate: `.github/instructions/workflows.instructions.md`), and `copilot-setup-steps` where its own file changed,
   which may be the commit's first run (waiting on the first run alone once moved `main` before the tests had
   finished). A run appears some seconds after the push: list again until each workflow named here is there, then
   watch each (`gh run watch <id> --exit-status`) until every one passes, rerunning a macOS job cancelled
   for runner capacity (`gh run rerun <id> --failed`); then `git fetch origin`, check
   that `origin/main` is an ancestor of `<sha>`, `git push origin <sha>:main` by the commit whose runs passed, never
   `develop:main` (another session may commit on the local `develop` meanwhile: on 2026-12-22 one such commit reached
   `main` before its CI), and fast-forward the local `main` to it.
   Then tag it, an annotated tag on that commit, pushed once `main` holds it: `git tag -a vX.Y.Z -m "codegraph X.Y.Z"
   -m "Last review round: <the commit the last round ran on>" <sha>`, `git push origin vX.Y.Z` (every release from 0.4.1 on: adk-review pins a commit and its tag, README's "The
   API adk-review and adk-spec rely on"). The next release's review starts from the commit that last line names
   (`.github/skills/code-review`); a release with no round repeats the line of the one before.
6. **Clean up** as the rule's step 7 says, once `main` holds the work: delete each merged feature branch, locally and on
   origin (`git push origin --delete <branch>`), with its worktree (`git worktree remove`), and the temporary files the
   work made; `git fetch --prune`. Then check the clean state (`git status`, `git stash list`, `git branch -a`,
   `git worktree list`): `main` and `develop` match `origin`; report any branch, worktree or stash the work did not
   make, and delete none of them; `develop` stays.
7. **Tell the callers** the pushed commit and, for each, what changes in what it uses: adk-spec pins codegraph by
   commit, as `codegraph-ast @ git+https://github.com/emrecdr/codegraph@<sha>` from 0.4.1 on (a pin under the old
   name, `codegraph @ ...`, no longer installs: uv refuses it, "Package metadata name `codegraph-ast` does not match
   given name `codegraph`"); adk-review runs the golden file. A graph kept by an earlier version is refused and built
   again. The MCP server runs from a tag with no environment to manage, by the console script pyproject.toml's
   `[project.scripts]` names:

   ```bash
   uvx --python 3.14 --exclude-newer P10D --from "codegraph-ast[mcp] @ git+https://github.com/emrecdr/codegraph@<tag>" codegraph-mcp --root <workspace>
   ```
