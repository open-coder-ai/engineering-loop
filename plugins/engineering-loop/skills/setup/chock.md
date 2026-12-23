# Step 4: guardrails (Chock)
The rules on what only a person changes stand under Musts in `SKILL.md`.

Chock can sit at two levels (repo, agent: `guardrails.md`), and they are offered as two separate choices. Neither is
required, and the repo is never the default. The agent level writes nothing into the repo and has no commit gate or CI
gate.


1. **Check both levels.** Install nothing in order to check.
   - Repo: `.chock/` is committed (`git ls-files .chock` lists a file). With nothing committed, run no `chock` command.
   - Agent: the tool's own plugin list shows a Chock plugin (Claude Code: `claude plugin list`, a plugin from the
     `chock` marketplace or `chock-guardrails`); where the `chock` command is present, `chock bundle status` too.
2. **Chock is at the repo level:** run `chock doctor`, `chock check`,
   `chock status`. Record the policies and their tiers.
3. **Chock is at the agent level:** record the plugins the list shows. There is nothing to arm.
4. **Chock is at either level, or both:** that is the person's setup. Write what you found into
   the settings file under "Guardrails" and carry on. Do not offer the level that is absent, and do not list
   missing policies, unless the person asks.
5. **Chock is at neither level:** ask once, as one question with four answers, and honor the answer:
   **repo**, **agent**, **both**, or **none**. With `--no-questions` do not ask; record "not asked".
   - *repo*: the block named under Musts in `SKILL.md`. Give the
     person ONE block to paste, built for this repo's stack:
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
   Record the answer in the settings file ("Guardrail offer").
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
