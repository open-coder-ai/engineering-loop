---
name: setup
description: One-time setup of a repo for the engineering loop. Detects the toolchain, writes .engineering-loop.md, arms the Chock guardrails that are committed, and says exactly what is missing. Use when starting a new project or bringing an existing repo into the loop.
argument-hint: "[--new <repo-name> --template <owner/template>]"
---

# Engineering loop: setup

Input: $ARGUMENTS

Load `engineering-loop:rules` first. You are the orchestrator agent. No sub-agents are needed here.

## 1. The repo
- `--new <name> --template <owner/template>`: create the repo from the template with
  `gh repo create <name> --template <owner/template> --private --clone`, and work in it. A template that already has
  Chock committed gives a new project its guardrails with no manual step.
- Otherwise work in the current repo. Confirm `git` and `gh auth status` work and find the default branch.

## 2. Settings
Read the repo (manifests, lockfiles, CI workflows, Dockerfiles, test folders) and write `.engineering-loop.md` from
`templates/config.md` in the rules skill: install, unit, integration, end-to-end, lint and type-check commands, local
run command, CI workflows, merge policy `auto`. **Run each command once** and record only commands that work.

## 3. Guardrails (Chock)
Chock is the enforcement layer; the loop's own rules are only instructions. By Chock's design **only a person changes
what is enforced**: from an agent's shell `chock init`, `add`, `remove`, `enable`, `disable` and plain `sync` are
refused. Do not try to get round that (do not unset the agent marker, do not write `.chock/`, `.agents/` or hook
files by hand). What you may run: `chock status`, `chock check`, `chock doctor`, `chock sync --check`, and
`chock sync --committed`, which arms a clone from what is already committed.

1. If the `chock` command is missing, install it: `pipx install chock` (or `pip install chock`).
2. **Chock is committed in the repo** (`.chock/` and `chock.lock` exist):
   - arm this clone: `chock sync --committed`; then `chock doctor`, `chock check`, `chock status`;
   - write the installed policies and their tiers into `.engineering-loop.md` under "Guardrails";
   - compare with the recommended set below for the
     stack you found, and list what is missing as a suggestion with the exact `chock add` lines for the person.
3. **Chock is not in the repo:** write "Guardrails: none (instructions only)" in `.engineering-loop.md`, and give
   the person ONE block to paste in their own terminal, built for this repo's stack:
   ```
   pipx install chock
   chock init . --agents claude
   chock add <each policy id> --skip-compile
   chock sync --repo . --ci
   git add -A && git commit -m "Add Chock guardrails"
   ```
   The loop can run before they do; it then relies on its own rules, and the run summary says so.

### Recommended set
- **Core (every repo):** protect-main-branch, block-no-verify, protect-agent-config, scan-secrets,
  block-destructive-commands, protect-test-integrity, block-test-skips, block-invisible-unicode, block-curl-pipe-sh,
  block-unguarded-agent-spawn, protect-ci-workflows, pin-github-actions, block-hook-bypass-in-files,
  block-wildcard-agent-permissions
- **By stack (add when you find it):** Java or Kotlin → java-security · Python or JavaScript →
  block-unsafe-code-execution · a lockfile → lockfile-integrity, compromised-package-ioc, package-lifecycle-scripts ·
  Dockerfile or compose → dockerfile-compose-security · GitHub Actions → ci-github-actions-security ·
  cloud IAM or infrastructure code → block-wildcard-iam · agent or MCP code → agentic-code-security,
  block-unpinned-agent-components · web UI → no-a11y-regression
- **Strict (only if the person wants to curate lists):** verify-dependency-exists (needs
  `.chock/dependency-allowlist.txt`), block-unapproved-egress (needs an egress allowlist), limit-diff-size,
  guard-deletion, scan-suppression-markers

## 4. Commit and report
Commit `.engineering-loop.md` on a branch `loop/000-setup`, open a pull request and merge it by the merge policy.
Report: the commands found, guardrails armed (policy and tier), and the paste block if one is needed.
