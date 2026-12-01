---
applyTo: ".github/workflows/**"
---

# Workflows

- Pin every action by its full commit SHA, the tag it was beside it in a comment: `uses: owner/action@<sha> # vX.Y.Z`.
- `permissions: contents: read` at the top; `actions/checkout` with `persist-credentials: false`.
- uv is pinned (`version:` on `astral-sh/setup-uv`), as `required-version` alone takes the newest uv each run.
- The gate is `ci.yml`: `uv sync --locked`, `ruff check`, `ruff format --check`, `pyrefly check` for the host and for
  `--python-platform windows`, then `pytest -q`, on Windows, Ubuntu and macOS. A new step keeps that order.
- `copilot-setup-steps.yml` prepares Copilot's cloud agent: it must keep a single job named `copilot-setup-steps`,
  and only `steps`, `permissions`, `runs-on`, `services`, `snapshot` and `timeout-minutes` (59 at most) are honoured.
