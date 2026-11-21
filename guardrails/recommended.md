# Recommended Chock policies for a repo run by the engineering loop

Chock is optional and can sit at the repo level, the agent level, both or neither; the person chooses.
`python setup_guardrails.py` installs this set at the repo level, and a person runs it once per repo. The same
policy ids can be installed at the agent level as plugins from the `chock-*-plugins` marketplaces. Policy ids are
from `chock-catalog`.

- **Core (every repo):** protect-main-branch, block-no-verify, protect-agent-config, scan-secrets,
  block-destructive-commands, protect-test-integrity, block-test-skips, block-invisible-unicode, block-curl-pipe-sh,
  block-unguarded-agent-spawn, protect-ci-workflows, pin-github-actions, block-hook-bypass-in-files,
  block-wildcard-agent-permissions
- **By stack:** Java or Kotlin → java-security · Python or JavaScript → block-unsafe-code-execution · a lockfile →
  lockfile-integrity, compromised-package-ioc, package-lifecycle-scripts · Dockerfile or compose →
  dockerfile-compose-security · GitHub Actions → ci-github-actions-security · infrastructure code →
  block-wildcard-iam · agent or MCP code → agentic-code-security, block-unpinned-agent-components · web UI →
  no-a11y-regression
- **Strict (`--strict`; needs lists you curate):** verify-dependency-exists, block-unapproved-egress,
  limit-diff-size, guard-deletion, scan-suppression-markers
