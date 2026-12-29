---
applyTo: ".github/workflows/**"
---

# Workflows

- Pin every action by its full commit SHA, the tag it was beside it in a comment: `uses: owner/action@<sha> # vX.Y.Z`.
- `permissions: contents: read` at the top; `actions/checkout` with `persist-credentials: false`.
- uv is pinned (`version:` on `astral-sh/setup-uv`), as `required-version` alone takes the newest uv each run, to a
  release the pinned setup-uv holds a checksum for: one it does not know is checked only against the checksum its
  server gives. adk-spec and adk-review pin the same uv; the three move together.
- `.github/dependabot.yml` proposes the actions' and the packages' moves weekly, each release ten days old at least,
  as `[tool.uv]`'s `exclude-newer = "P10D"` does for the lock, and as adk-spec and adk-review keep theirs.
  README's `uv tool install` and `uvx` commands name the same wait, `--exclude-newer P10D`, as neither reads a lock.
- The gate is `ci.yml`: `uv sync --locked --all-extras` (the `mcp` extra, which the type check and its tests need),
  `ruff check`, `ruff format --check`, `pyrefly check` for the host and for `--python-platform windows`, then
  `pytest -q`, on Windows, Ubuntu and macOS. A new step keeps that order. `copilot-setup-steps.yml` syncs the same.
  The sync installs the project itself, whose console scripts `tests/rag/test_scripts.py` runs: no
  `--no-install-project`.
- `ci.yml` runs on each push to `develop` and each pull request into `develop` (where `.github/dependabot.yml` sends
  its proposals) or `main` (the default branch, where a pull request opened with the default base goes), never on a
  push to `main` or a feature branch: `main` fast-forwards only to a commit `develop` passed, so a run there would test
  it again (the owner's choices of 2026-12-18 and 2026-12-22, decision `2026-12-22-ci-on-develop-and-pull-requests`).
  A fix branched from `main` gets its CI through a pull request into `main`, and `main` fast-forwards to the commit
  that pull request passed.
- A release waits for every workflow run on the pushed commit, `ci`'s and `project-records`' among them, never the
  commit's first run alone: a change to `copilot-setup-steps.yml` runs that workflow too (`.github/skills/release`).
- `project-records.yml` checks `docs/project-records/` on each push to `develop` and each pull request: the checker's
  self-test, the records (`records.py check`), and the gate (`records.py gate`). A change to a path
  `docs/project-records/tools/gate-paths.txt` lists, a workflow among them, passes the gate only with a new decision
  record, or a `Decision:` or `Docs-Impact:` line in the commit messages pushed (in a pull request, its description);
  a decision changed while still `proposed` fails it; dependabot's proposals skip it. Once a month it runs
  `records.py check --strict` on the default branch, which fails where a record waits too long as a draft.
- `copilot-setup-steps.yml` prepares Copilot's cloud agent: it must keep a single job named `copilot-setup-steps`,
  and only `steps`, `permissions`, `runs-on`, `services`, `snapshot` and `timeout-minutes` (59 at most) are honoured.
