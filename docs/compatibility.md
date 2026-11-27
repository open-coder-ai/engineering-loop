# Compatibility

Which agents and systems the loop works with, and how we know. Plugin 0.12.7 on `main`.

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
- **The project driver.** `headless.json` holds a headless command for `claude` only. Another agent needs
  `--agent-command`, which has not been tried.

## Operating systems

| System | Tier | Evidence |
| --- | --- | --- |
| Windows, PowerShell 5.1 | Witnessed, with Claude Code | The six project dry runs ran on Windows with PowerShell 5.1 and Python 3.14.3. Only Claude Code on Windows PowerShell 5.1 was witnessed in live dry runs |
| Windows, other shells | Tested | Tests cover Windows-shaped paths, console encoding, read-only checkout removal and Git Bash drive paths such as `/c/...`. A CI job on `windows-2025` runs the suite when scripts, the hook, tests or the workflow change. No live run used another shell |
| Linux | Tested | The suite runs on `ubuntu-24.04` in CI. No live run on Linux is recorded here |
| macOS | None | No check and no recorded run. The driver has a code path for a platform without `os.waitid`, which its comments name as macOS |

On a `loop/` branch the gate refuses a PowerShell tool call unread, because it reads POSIX shell only. The hook
command also needs a POSIX shell. In run 1 the gate refused the judging session's commit, so the hook did run on
Windows; which shell Claude Code ran it under is not recorded here.

## Hosts and tools

| Need | Tier | Note |
| --- | --- | --- |
| Python 3.9 or later | None | The plugin README states the minimum. Live runs used 3.14.3; nothing was run on 3.9 |
| git | Witnessed | Used in every dry run |
| GitHub through `gh` | None | The dry runs push to a bare repository on disk, so pull requests, CI, branch protection and the merge policy's question to GitHub were never exercised. The merge policy's decisions are tested against stand-in answers |
| Merge queue | None | Never exercised |
| Chock | None | Preflight's Chock check (the lock and the allowlist) has unit tests. `setup_guardrails.py` has none, and every dry run ran with Chock off |

## The six project dry runs

Each ran the built-in `project-three-items` case in a sandbox. They are one small case, not an average, and not a
real repository. Figures are as the driver or the sessions reported them; a date is the local date the run started.

| Run | Date | Plugin | Mode | Merged | Report | Tokens | USD | Wall clock |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 2026-11-24 | 0.12.0 | strict | 1 of 3 | FAIL, 13 of 23 | 5,025,882 | 13.5759 | 34 min 59 s |
| 2 | 2026-11-25 | 0.12.1 | strict | 1 of 3 | FAIL, 15 of 23 | 2,497,610 | 15.8399 | 1 h 42 min 19 s |
| 3 | 2026-11-25 | 0.12.3 | strict | 3 of 3 | PASS, 23 of 23 | 7,450,953 | 29.7679 | 1 h 52 min 10 s |
| 4 | 2026-11-25 | 0.12.4 | strict | 3 of 3 | FAIL, 22 of 23 | 26,193,389 | 38.7235 | 1 h 57 min 33 s |
| 5 | 2026-11-26 | 0.12.5 | auto | 2 of 3 | FAIL, 19 of 23 | 11,869,058 | 23.6372 | 1 h 24 min 3 s |
| 6 | 2026-11-26 | 0.12.6 | auto | 3 of 3 | PASS, 23 of 23 | 9,936,382 | 25.1089 | 1 h 22 min 5 s |

- Run 2's spend excludes the session stopped at its time limit, which reported nothing; the driver now recovers
  such spend from transcripts. Run 6 figures exclude the judging session (USD 0.8662).
- Strict mode denied item sessions 45 commands in run 4; auto mode denied 1 in run 5 and 0 in run 6.
- Each failed run's findings were fixed before the next. The run 4 failure was the judging script's record format.
- Run 5 parked W003 because its session ran an arming command that left uncommitted files; fixed in 0.12.6.

## Report what you saw

A run on a system not in the Witnessed rows would move a row. Open an issue with the "I ran the loop" form: the agent
and its version, your OS, and the numbers from `run-summary.md`.
