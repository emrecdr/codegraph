---
title: "The ci workflow runs on pushes to develop and on pull requests into develop or main, never on a push to main"
status: accepted
date: 2026-12-22
applies_to:
  - ".github/workflows/ci.yml"
  - ".github/skills/release/SKILL.md"
rejected:
  - "CI on every push, main included - main only fast-forwards to a commit develop passed, so each release ran the suite twice (c677f32)"
  - "CI on the push to main alone - it tests after main, which is production, has moved (the owner's discussion with codegraph's session, 2026-12-18)"
  - "A pull request from develop into main - more steps for each release, and CI still runs twice (the same discussion)"
  - "Pull requests into develop alone - main is the default branch, so a pull request opened with the default base ran no tests (c677f32 to this decision)"
revisit_when: "main receives a commit that neither develop's CI nor a pull request into main passed, or main stops being the default branch"
supersedes:
  - "2026-12-22-ci-on-develop-only"
superseded_by:
---

## Context

Decided on 2026-12-18 for pushes (`c677f32`), and on 2026-12-22 for pull requests into `main`. `main` is production and fast-forwards to a commit `develop` passed on Windows, Ubuntu and macOS (`CLAUDE.md`, section "Before a branch merges into main"). A run on the push to `main` tested the same commit again, so each release ran the suite twice and waited twice for GitHub's macOS runners. The code review of the work since 0.5.3 then found that `main` is the default branch: after `c677f32`, a pull request opened with the default base, Copilot's among them, ran no tests.

## Decision

`ci.yml` runs on each push to `develop` and each pull request into `develop` or `main`, never on a push to `main`: the owner's choices of 2026-12-18 and 2026-12-22. Dependabot sends its proposals as pull requests into `develop` (`.github/dependabot.yml`). A fix that cannot wait branches from `main`, with the owner's word, and gets its CI through a pull request into `main`, which tests it on `main`'s code; `main` then fast-forwards to the commit that pull request passed, and `develop` takes it in.

## Alternatives

CI on every push (tried: the trigger until `c677f32`): two runs of one commit for each release.

CI on the push to main alone (considered only): the tests would run after production had moved.

A pull request from develop into main (considered only): more steps, still two runs.

Pull requests into develop alone (tried: from `c677f32` to this decision): a pull request into `main` ran no tests.

## Consequences

Each release runs the suite once, before `main` moves. A direct push to `main` runs no CI: `main` moves only to a commit `develop` passed or, for a fix that cannot wait, to the commit its pull request into `main` passed (`.github/skills/release`).
