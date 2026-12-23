# Checks: infra

Applies when a task changes how the project is built, tested, configured, packaged or deployed: CI workflows, build
files, container files, deployment or infrastructure code, environment configuration.

Source, read 2026-12-23: GitHub Docs on Actions (secure use; `pull_request_target`).

## Plan
- Say what runs differently after the change, and where: every developer's machine, CI, production.
- Give the way back and how long it takes.
- A change to CI or to anything a guardrail protects needs a person: put it in the guardrail forecast.
- Name every new setting, its default, and what happens when it is missing.

## Tests
- Run the changed build, test or packaging command for real and keep its output.
- A missing or malformed setting fails at start with a message naming it, not later with a different error.
- A workflow or build file is checked by its linter where the repo has one.

## Code
- Pin what is fetched: actions by commit, images by sha256 digest (a `docker://` ref in a workflow with only a tag, exact or not, is flagged), tools by exact version.
- Give a job or a service only the permissions it uses.
- No secret in a build file, an image layer, a log or a default value.
- Do not remove or loosen a check so that the change passes.
- Containers do not run as root unless the plan says why.

## Review
- Flag: a floating tag or branch for something fetched; widened permissions; a check removed, skipped or made
  non-blocking; a secret or a real hostname in a file; a step that runs fetched code without verifying it.
- Flag: a setting with no default and no failure message; a change that works only on the author's machine.
- Flag: a stranger's text (title, body, branch) in `${{ }}` inside `run:`; via `env:`, quoted, passes.
- Flag: `pull_request_target` or `workflow_run` with secrets or write access running a stranger's code or files; reading them as data passes.
- Flag, as a warning and never a blocker: a run-once package runner (npx, npm exec, pnpm dlx, yarn dlx, bunx, uvx, uv tool run, pipx run) added to a CI or build file with no version or with the latest tag; a pinned version, or an npm package a lockfile holds, passes.

## Verify
- Run the full pipeline the change affects, on CI where it can only run there, and record the result.
