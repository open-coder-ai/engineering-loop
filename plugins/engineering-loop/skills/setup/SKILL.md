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
- Otherwise work in the current repo. Confirm `git` works and find the default branch. Test GitHub access with a real
  call, never `gh auth status` (it reports no login where a proxy supplies the credential):
  `gh api "repos/[owner]/[repo]" --jq .full_name`, with the owner and name from the `origin` remote. Both must match
  `^[A-Za-z0-9._-]+$`; if either does not, stop and report it, and never put it in the command. When the call fails,
  report its own error text as the reason GitHub is not reachable. Skip the call when `origin` is not on
  github.com or there is no `origin`.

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
  themselves, and that the loop then merges only where GitHub requires a verification check the person named
  (up to date or queued) and the loop's gate has recently run as a hook on this machine; otherwise it still stops at
  the pull request. Do not offer the `- Verification check: [name]` line (and `- Verification app: [id]`) by
  default; mention it in one sentence for people who have their own trusted check.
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
     chock init . --agents claude cursor copilot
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

## 5. Git hooks (recommended; only with the person's yes)
The loop's gate also runs in Claude Code as a hook that reads the text of the agent's shell commands before they run.
That hook is a guard against mistakes, not a boundary: it judges the tree as it was before the command and cannot see
every way of building a command. Git hooks in the production clone judge what is actually committed, merged and
pushed, by any program, so they are the local enforcement; recommend them. They are still not a guarantee:
`--no-verify` skips them, and an agent that can write files can delete them or set another hooks path. Ask once, never
install without a clear yes, and with `--no-questions` skip this step and record "not asked".
- Show the state first: `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_gate.py" git-hooks status`.
- On a yes, run `... loop_gate.py" git-hooks install`. It writes `pre-commit`, `commit-msg`, `pre-merge-commit` and
  `pre-push` in the clone's own hooks folder, never changes `core.hooksPath` and never touches a tracked file. It
  refuses to replace a hook it did not write and says which file: tell the person, who chains it themselves. Do not
  delete or edit it.
- They are silent off a `loop/` branch and where the loop knows no specs repo for the clone. The plugin moving to
  another folder leaves them pointing at the old path; they say so and let the commit through, and the person runs
  install again.

## 6. Commit and report
**Identity first.** Run `python "${CLAUDE_SKILL_DIR}/../../scripts/loop_paths.py" identity` in the production repo.
On exit 1 ("git identity: REFUSED") commit nothing, in either clone, and report the line it printed: the person sets
`user.name` and `user.email` in that clone (`git config user.name "[name]"`, `git config user.email "[email]"`), and
setup is run again. Never set them yourself, never commit with an identity passed on the command line.

Commit the settings file in the specs repo, directly on its default branch, and push, as the rules skill says.
Nothing is committed to the production repo.
Report: where the specs go, the merge policy and how to change it, the sensitive paths, the commands found, the guardrails found at each level (policy and tier, or plugin), the person's answer if
they were asked, whether git hooks were installed, and the block for the level they chose.
