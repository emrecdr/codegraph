---
title: "The ci workflow runs on pushes to develop and pull requests into it, never on main"
status: superseded
date: 2026-12-22
applies_to:
  - ".github/workflows/ci.yml"
  - ".github/skills/release/SKILL.md"
rejected:
  - "CI on every push, main included - main only fast-forwards to a commit develop passed, so each release ran the suite twice (c677f32)"
  - "CI on the push to main alone - it tests after main, which is production, has moved (the owner's discussion with codegraph's session, 2026-12-18)"
  - "A pull request from develop into main - more steps for each release, and CI still runs twice (the same discussion)"
revisit_when: "main receives a commit that develop's CI did not pass, or a fix branched from main needs CI without a pull request"
supersedes: []
superseded_by: 2026-12-22-ci-on-develop-and-pull-requests
---

## Context

Decided on 2026-12-18, recorded here on 2026-12-22. `main` is production and fast-forwards only to a commit `develop` passed on Windows, Ubuntu and macOS (`CLAUDE.md`, section "Before a branch merges into main"). Each release then ran the same commit's suite twice, and waited twice for GitHub's macOS runners.

## Decision

`ci.yml` runs on each push to `develop` and each pull request into it, never on `main` (`c677f32`), the owner's choice of 2026-12-18. Dependabot sends its proposals as pull requests into `develop` (`.github/dependabot.yml`).

## Alternatives

CI on every push (tried: the trigger until `c677f32`): two runs of one commit for each release.

CI on the push to main alone (considered only): the tests would run after production had moved.

A pull request from develop into main (considered only): more steps, still two runs.

## Consequences

Each release runs the suite once, before `main` moves. A fix branched from `main` gets its CI through a pull request into `develop` (`.github/instructions/workflows.instructions.md`). A direct push to `main` would run no CI: the release skill moves `main` only to a commit `develop` passed.

## Updates

- 2026-12-22: the owner added pull requests into `main` to `ci.yml`, after the code review of the work since 0.5.3. `main` is the default branch, so a pull request opened with the default base, Copilot's among them, ran no tests. A fix branched from `main` now gets its CI through a pull request into `main`, on `main`'s code. A push to `main` still runs no CI, and a release pushes `main` directly, so no commit runs twice.
