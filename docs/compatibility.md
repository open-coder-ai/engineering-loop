# Compatibility

Which agents and systems the loop works with, and how we know. State of `main`.

## Evidence tiers

| Tier | Meaning |
| --- | --- |
| Witnessed | Seen in a live run with an agent, and recorded |
| Tested | An automated check exercises it: a unit test in `tests/` or a CI job. No live agent is involved |
| Packaged | A manifest for it is generated and checked to be current. The agent has never installed it |
| None | No check and no run |

Tested is not witnessed. A passing unit test shows the script does what its test says; it does not show an agent
runs the skill, or that a hook fires in a real session.

## Agents

| Agent | Tier | Evidence |
| --- | --- | --- |
| Claude Code | Witnessed | One single-feature dry run on 2026-11-22 in Claude Code 2.1.330 (13 of 13 checks). Six project dry runs, 2026-11-24 to 2026-11-26, in Claude Code 2.1.331 and 2.1.332. `claude plugin validate` runs in CI (tested) |
| Copilot | Packaged | Reads the Claude Code package as it is. Whether it registers the plugin's agent files has not been seen |
| Cursor | Packaged | `.cursor-plugin/plugin.json` generated and checked |
| Codex | Packaged | `.codex-plugin/plugin.json` generated and checked |
| Devin | Packaged | `.devin-plugin/plugin.json` generated and checked |
| Factory Droid | Packaged | `.factory-plugin/plugin.json` generated and checked |
| Kimi Code | Packaged | `kimi.plugin.json` generated and checked |
| OpenHands | Packaged | Reads the Claude Code package as it is |
| Grok | Packaged | Finds `skills/` in the plugin folder |
| Goose | Packaged | A folder built on your machine with `build_packaging.py --build goose` |
| Antigravity | Packaged | A folder built on your machine with `--build antigravity` |

For the ten packaged agents, the install command is in the plugin README and has never been run. Where an agent
cannot start a named sub-agent, the orchestrator starts a fresh session with the agent's file; how well each tool
does that is not tested.

Two parts are Claude Code only today:

- **The gate as a hook.** The hook is wired for Claude Code. In every other agent the rules are checked only when the
  orchestrator runs `loop_gate.py`, as the skills tell it to. That is an instruction, not enforcement.
- **The project steps.** The lead agent is a Claude Code skill, and `headless.json` holds a headless command for
  `claude` only, which `project_step.py run` uses for each item. Another agent would need the older driver's
  `project_run.py --agent-command`, which has not been tried.

## Operating systems

Linux is supported; macOS is untested; Windows is not supported yet, because its test
suite and strict mode are not green there. The Windows notes and code paths below stay; Windows is unsupported for now.
The tiers below are the evidence, not the support decision.

| System | Tier | Evidence |
| --- | --- | --- |
| Windows, PowerShell 5.1 | Witnessed, with Claude Code | The six project dry runs ran on Windows with PowerShell 5.1 and Python 3.14.3. Only Claude Code on Windows PowerShell 5.1 was witnessed in live dry runs |
| Windows, other shells | Tested, on Linux only | Tests cover Windows-shaped paths, console encoding, read-only checkout removal and Git Bash drive paths such as `/c/...`, run on Linux. A CI job on `windows-2025` runs only when started by hand (owner decision, 2026-12-01). Its first hosted runs (2026-12-01) were not green: main's had 94 failures and 16 errors of 2,479 tests; the fixes wait in draft pull request 131. No live run used another shell |
| Linux | Tested | The suite runs on `ubuntu-24.04` in CI. No live run on Linux is recorded here |
| macOS | None | No check and no recorded run. The project steps (and the older driver) have a code path for a platform without `os.waitid`, which its comments name as macOS |

When python runs the gate, it refuses a PowerShell tool call unread on every branch of a production repo the loop
knows and in a dry run, because it reads POSIX shell only; elsewhere it lets one through. With no python, the hook
refuses only on a `loop/` branch. The hook command also needs a POSIX
shell. In run 1 the gate refused the judging session's commit, so the hook did run on Windows; which shell Claude
Code ran it under is not recorded here.

## Hosts and tools

| Need | Tier | Note |
| --- | --- | --- |
| Python 3.9 or later | None | The plugin README states the minimum. Live runs used 3.14.3; nothing was run on 3.9 |
| git | Witnessed | Used in every dry run |
| GitHub through `gh` | None | The dry runs push to a bare repository on disk, so pull requests, CI, branch protection and the merge policy's question to GitHub were never exercised. The merge policy's decisions are tested against stand-in answers |
| Merge queue | None | Never exercised |
| Chock | None | Preflight's Chock check (the lock and the allowlist) has unit tests. `setup_guardrails.py` has none, and every dry run ran with Chock off |

## The six project dry runs

The built-in `project-three-items` case ran six times, 2026-11-24 to 2026-11-26, on Windows with PowerShell 5.1.
The last two merged 3 of 3 items in auto permission mode, and run 6 passed 23 of 23 report checks. They ran in a
sandbox, not on a real repository. The table and notes are in [Live project dry runs](dry-runs.md).

## Report what you saw

A run on a system not in the Witnessed rows would move a row. Open an issue with the "I ran the loop" form: the agent
and its version, your OS, and the numbers from `run-summary.md`.
