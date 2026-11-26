---
name: customize-guardrails
description: Show which guardrails of the engineering-loop-guardrails bundle are on or off, and give the exact `chock bundle on|off` command a person runs to switch one. Use for "customize guardrails", "turn off <policy>", "which guardrails are on". Never writes the toggle file.
---

# Customize guardrails (engineering-loop-guardrails)

This plugin is the chock bundle `engineering-loop-guardrails`. Each member below can be switched on or off; an absent
entry is on. The file that switches them is `.chock/guardrails.json` in a repository (committed, so a
pull request that turns one off is reviewed as a loosening) or `~/.chock/guardrails.json` outside one.
A repository's own file governs it; the user file counts only where the repository has none.

A switch applies from the next session: a session honours an `off` only if its file and record were
already in place when the session started, and the session start lists every member that is off.
In a repository an `off` also needs a commit: it applies only once `.chock/guardrails.json` is committed
(HEAD's copy must hold it too), and from the next session. Until then the member stays on, and
`chock bundle status` and the session start say so. The user file has no commit rule. This is
not a security boundary against an agent running as the person.

## Members

| Policy | What it does in this agent |
|---|---|
| `scan-secrets` | blocks: blocks on an agent's file writes and at turn end |
| `scan-secret-files` | blocks: blocks on an agent's file writes and at turn end |
| `block-secret-store-reads` | blocks: refuses a matched shell command before it runs |
| `protect-agent-config` | blocks: refuses a matched shell command before it runs. Blocks on an agent's file writes and at turn end |
| `agent-permissions-scan` | blocks: blocks on an agent's file writes and at turn end |
| `block-wildcard-agent-permissions` | blocks: blocks on an agent's file writes and at turn end |
| `block-hook-bypass-in-files` | blocks: blocks on an agent's file writes and at turn end |
| `block-no-verify` | blocks: refuses a matched shell command before it runs |
| `block-destructive-commands` | blocks: refuses a matched shell command before it runs |
| `block-curl-pipe-sh` | blocks: refuses a matched shell command before it runs |
| `block-unguarded-agent-spawn` | blocks: refuses a matched shell command before it runs |
| `block-invisible-unicode` | blocks: blocks on an agent's file writes and at turn end |
| `lockfile-integrity` | blocks: blocks on an agent's file writes and at turn end |
| `compromised-package-ioc` | blocks: blocks on an agent's file writes and at turn end |
| `package-lifecycle-scripts` | blocks: blocks on an agent's file writes and at turn end |
| `pin-github-actions` | blocks: blocks on an agent's file writes and at turn end |
| `protect-ci-workflows` | asks: refuses a matched shell command before it runs. Asks on an agent's file writes and at turn end |
| `ci-github-actions-security` | blocks: blocks on an agent's file writes and at turn end |
| `java-security` | blocks: blocks on an agent's file writes and at turn end |
| `no-a11y-regression` | blocks: blocks on an agent's file writes and at turn end |

The self-protection that refuses an agent's write to the toggle file is built in and is not a member:
it cannot be switched off.

## Procedure

1. Show the current state: run `chock bundle status` (it only reads), or read the governing file; a
   file that is invalid, or that differs from what `chock bundle` last recorded, switches nothing off,
   so every member is on. Show every member with its state
   and the label above.
2. When the person picks a member to switch, print the exact command for them to run in their own
   shell, one per member:
   - `chock bundle off <policy-id> --bundle engineering-loop-guardrails` (add `--scope user` outside a repository);
   - `chock bundle on <policy-id> --bundle engineering-loop-guardrails` to switch it back.
   In a repository that carries its own file, give no `--scope user` command: say the repository
   governs itself and give the repo-scope command for a pull request instead.
3. Stop there. The person runs the command.
4. If a turn end is refused because a toggle file "was changed outside `chock bundle`", say so and give
   the person both ways out: re-apply the intended state with `chock bundle on|off`, or review the file
   and run `chock bundle status --adopt`. Do not repair or adopt it yourself.

## Never

- Never write, edit, move, copy, link or delete `.chock/guardrails.json` or `~/.chock/guardrails.json`,
  its record or a session's binding (`guardrails-session-*.json`) under `.chock/state/`, and never run
  `chock bundle on`, `chock bundle off` or
  `chock bundle status --adopt` yourself, even when asked: the built-in guard
  refuses it, and a guardrail switched off by the agent it constrains is no guardrail. Offer the
  command instead.
- Never put a pattern, path or rule in the file: it holds `on` or `off` per policy and nothing else.
- Never decide on the person's behalf which member to switch off; show the rows and let them choose.
