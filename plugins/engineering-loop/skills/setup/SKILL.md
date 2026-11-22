---
name: setup
description: One-time setup of a repo for the engineering loop. Asks where its specs go (a specs repo outside the production repo), detects the toolchain, writes the settings file there, finds Chock guardrails at the repo level and the agent level, and offers them once only if neither is there. Use when starting a new project or bringing an existing repo into the loop.
argument-hint: "[--new <repo-name> --template <owner/template>]"
---

# Engineering loop: setup

Input: $ARGUMENTS

Load `engineering-loop:rules` first. You are the orchestrator agent. No sub-agents are needed here.

## 1. The repo
- `--new <name> --template <owner/template>`: create the repo from the template with
  `gh repo create <name> --template <owner/template> --private --clone`, and work in it. A template that already has
  Chock committed gives a new project repo-level guardrails with no manual step.
- Otherwise work in the current repo. Confirm `git` and `gh auth status` work and find the default branch.

## 2. Where the specs go
Nothing of the loop is written into the production repo. Specs, plans, verify records, run summaries, working files
and this project's settings go to a **specs repo** the person names. One specs repo can serve many projects, each
in its own folder.
1. Run `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_paths.py" show` in the production repo. If it prints a
   specs repo, use it.
2. If none is set, ask the person once which repo to use: the folder of a clone, or `owner/name` to clone (clone it
   beside the production repo, never inside it). Then save it:
   `... loop_paths.py" set --specs [folder]`; add `--default` if they want it for all their projects, `--name` to
   choose this project's folder name.
3. With `--no-questions`, or if the person names none, use a local one:
   `... loop_paths.py" set --specs ~/.engineering-loop/specs --init`. Say in the report that it has no remote and so
   exists only on this machine.
4. The link is kept in the person's own folder (`~/.engineering-loop/repos.json`), in neither repo. A session on
   another machine needs it set again, or `ENGINEERING_LOOP_SPECS` in its environment.

## 3. Settings
Read the production repo (manifests, lockfiles, CI workflows, Dockerfiles, test folders) and write the settings
file, at the path `loop_paths.py show` printed, from `templates/config.md` in the rules skill: install, unit,
integration, end-to-end, lint and type-check commands, local run command, CI workflows. **Run each command once**
and record only commands that work.
- **Production repo:** the "production key" line `loop_paths.py show` printed, exactly. The project folder is
  claimed by the first repo that reserves a spec in it; another repo with the same name is then refused it.
- **Merge policy: pr-only.** Always, for a new settings file: the loop stops at an open, verified pull request.
  Do not write auto, and do not offer it. Tell the person in the report that they can change the line to auto
  themselves, and that the loop then merges only where GitHub enforces required status checks on the default
  branch and the loop's gate has recently run as a hook on this machine; otherwise it still stops at the pull request.
  An existing settings file keeps what it says.
- **Models:** write `explore [inherit] · write [inherit] · review [inherit]`. Do not ask: the person changes it
  later, or passes a flag on run.
- **Sensitive paths:** offer once: ask which folders or files are sensitive (sign-in, permissions, payments,
  secrets, anything they name) and write their globs; any change there, a deletion included, then gets the
  security pack and the security reviewer agent. With `--no-questions`, or no answer, write "none".

## 4. Guardrails (Chock)
Chock is the enforcement layer; the loop's own rules are only instructions. By Chock's design **only a person changes
what is enforced**: from an agent's shell `chock init`, `add`, `remove`, `enable`, `disable` and plain `sync` are
refused. Do not try to get round that (do not unset the agent marker, do not write `.chock/`, `.agents/` or hook
files by hand). What you may run: `chock status`, `chock check`, `chock doctor`, `chock sync --check`, and
`chock sync --committed`, which arms a clone from what is already committed.

Chock can sit at two levels, and they are offered as two separate choices. Neither is required, and the repo is
never the default.
- **Repo level:** `.chock/` and `chock.lock` committed in the repo. Guards every agent and every person who works in
  the repo: the agent's hook, the commit gate and the CI gate.
- **Agent level:** Chock plugins installed in the coding agent itself. Guards this person's agent in every repo, and
  writes nothing into the repo; there is no commit gate and no CI gate.

1. **Check both levels.** Install nothing in order to check.
   - Repo: `.chock/` and `chock.lock` exist in the repo.
   - Agent: the tool's own plugin list shows a Chock plugin (Claude Code: `claude plugin list`, a plugin from the
     `chock` marketplace or `chock-guardrails`); where the `chock` command is present, `chock bundle status` too.
2. **Chock is at the repo level:** arm this clone with `chock sync --committed`; then `chock doctor`, `chock check`,
   `chock status`. Record the policies and their tiers.
3. **Chock is at the agent level:** record the plugins the list shows. There is nothing to arm.
4. **Chock is at either level, or both:** that is the person's setup. Write what you found into
   the settings file under "Guardrails" and carry on. Do not offer the level that is absent, and do not list
   missing policies, unless the person asks.
5. **Chock is at neither level:** ask once, as one question with four answers, and honor the answer:
   **repo**, **agent**, **both**, or **none**. With `--no-questions` do not ask; record "not asked".
   - *repo*: give the person ONE block to paste in their own terminal, built for this repo's stack:
     ```
     pipx install chock
     chock init . --agents claude
     chock add <each policy id> --skip-compile
     chock sync --repo . --ci
     git add -A && git commit -m "Add Chock guardrails"
     ```
   - *agent*: give the person the lines for their tool, one per policy they want from the set below (Claude Code:
     `/plugin marketplace add open-coder-ai/chock-claude-plugins`, then `/plugin install <policy id>@chock`), or
     point them to the builder at https://chock.sh/coding/builder/, which makes one plugin from a selection.
   - *both*: both blocks. Tell them to use one route per policy: a policy installed twice runs twice.
   - *none*: give no block and do not raise it again.
   Record the answer in the settings file ("Guardrail offer"). The person runs the block when they choose; the
   loop does not wait for it and never runs it for them.
6. Whatever the answer, the loop runs. With no Chock at either level it relies on its own rules, and the run
   summary says "guardrails: none (instructions only)".

### Recommended set
Used only to build the block the person asked for in step 5, or when they ask what to add.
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

## 5. Optional: a verification check that GitHub enforces
Offer this once; with `--no-questions` skip it. A person does every part of it: you print the instructions and the
filled template, and nothing more. Do not create the secret, do not change branch rules, and do not commit the
workflow or write to the specs repo's `.github/` folder.
1. Print `templates/verify-status.yml` with `__ENGINEERING_LOOP_REF__` replaced by the full commit of the
   engineering-loop plugin the person wants pinned (ask them for it; never write a branch or tag name there).
2. Tell the person to copy it into the **specs repo** as `.github/workflows/engineering-loop-verify.yml`.
3. Tell the person to create the repository variable `ENGINEERING_LOOP_PROJECTS` in the specs repo: one
   `project=owner/name` per line, the project folder and the production repo it belongs to. Nothing is judged for a
   project not listed, and its `.production-key` must agree with its line.
4. Tell the person to create the environment `engineering-loop` in the specs repo, restrict its deployment branches
   to the default branch only, and store `ENGINEERING_LOOP_STATUS_TOKEN` there, not as a repository secret: a
   fine-grained token on the production repo with `Commit statuses: read and write` and `Contents: read`, and
   nothing else. It must not be the token this agent uses. The stronger choice: add themselves as a required
   reviewer of the environment, so every posting run waits for a person.
5. Tell the person to require the status `engineering-loop/verified` in the production repo's branch rules, and
   `engineering-loop/all-pass` as well if the loop may auto-merge (the merge policy asks for it).
6. Say these three are PREREQUISITES, alongside the two above, and that the check holds only when a person has
   done all of them: (1) forbidden force pushes and deletion on the specs repo's default branch, because the lock
   rules and the revoking of old commits read that history and an agent that can rewrite it can get success for a
   weakened locked test; (2) protected the workflow, the `.github/` folder (a push rule on file paths, where the plan
   offers it) or a required reviewer on the environment, because the agent commits directly to that branch and could
   otherwise change the workflow and post any status; (3) made sure the agent's credential cannot write commit
   statuses on the production repo or bypass its rules. None is checked by the code and none has been tried on
   GitHub: do not say any is in place. A force push posts error on every loop tip, but only for the run that the
   rewriting push triggers. Also say: when the specs history cannot be read in full, old successes cannot be revoked
   in that run and every tip shows error until a person acts.
7. Tell the person what it costs: a required status refuses a head commit with no success status unless they list
   bypass actors, and a status follows the commit to any branch. A new loop branch shows failure until verified.
To see what the workflow would post, without posting, from the specs repo checkout:
`python "${CLAUDE_SKILL_DIR}/../../scripts/verify_record.py" ci-status --specs [specs repo] --work [empty folder]
--allow [project]=[owner]/[name] --spec-folder [project]/[nnn]-[slug] --print`. It needs no token for a public
production repo; it lists the repo's `loop/` branches and fetches the branch tip into the folder it is given.

## 6. Commit and report
Commit the settings file in the specs repo, directly on its default branch, and push, as the rules skill says.
Nothing is committed to the production repo.
Report: where the specs go, the merge policy and how to change it, the sensitive paths, the commands found, the guardrails found at each level (policy and tier, or plugin), the person's answer if
they were asked, and the block for the level they chose. If you printed the verification check's instructions, say so.
