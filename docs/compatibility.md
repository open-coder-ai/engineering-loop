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
| Claude Code | Witnessed | One single-feature dry run on 2026-11-22 in Claude Code 2.1.330 (13 of 13 checks). Fifteen project dry runs, listed in [`runs.json`](runs.json): twelve led by the driver, 2026-11-24 to 2026-12-02, in Claude Code 2.1.331 to 2.1.333 where the record names a version, and three led by an agent on 2026-12-04, in 2.1.336. `claude plugin validate` runs in CI (tested) |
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
| Windows, PowerShell 5.1 | Witnessed, with Claude Code | The first six project dry runs (2026-11-24 to 2026-11-26) ran on Windows with PowerShell 5.1 and Python 3.14.3; `runs.json` lists driver-7 and driver-8 as "Windows" and driver-12 as native Windows in the desktop app, with no shell recorded. Only Claude Code was witnessed |
| Windows, other shells | Tested, on Linux only | Tests cover Windows-shaped paths, console encoding, read-only checkout removal and Git Bash drive paths such as `/c/...`, run on Linux. A CI job on `windows-2025` runs only when started by hand (owner decision, 2026-12-01). Its first hosted runs (2026-12-01) were not green: main's had 94 failures and 16 errors of 2,479 tests; the fixes wait in draft pull request 131. No live run used another shell |
| Linux | Tested, and witnessed with Claude Code | The suite runs on `ubuntu-24.04` in CI. Three dry runs led by an agent on Linux (2026-12-04, Claude Code 2.1.336): one passed 29 of 29 report checks, one failed 17 of 29 and one has no report. Three driver-led runs on WSL Ubuntu (2026-12-01 and 2026-12-02): one passed 28 of 28, two failed |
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
| Folder mode (a folder with no git) | Tested | One test runs the scripts of spec, plan, build, verify and ship in a plain folder with no agent (`tests/test_folder_mode_e2e.py`). No agent has run it. It is best-effort: a change to your files is found when a snapshot is compared, never refused when it is written; the session hook refuses a write to the loop's own state files in the specs folder a recorded folder names with `--specs-folder` (none named, none judged) (`tests/test_gate_folder_mode.py`), and the guards that need git are absent |
| The example verify-record workflow | Tested | A test checks that `docs/examples/verify-record.yml` pins its actions, uses `pull_request` with read-only permissions and builds a real `verify_record.py ci` command line. The example file itself is not run here; the `verify-record-dogfood` CI job runs the same `verify_record.py ci` on GitHub Actions against a forged and a genuine fixture. No check reads a real project's record, and no adopter has reported one |
| Chock | Tested, in part | Preflight's Chock check (the lock and the allowlist) has unit tests. `setup_guardrails.py` has three: a success (it prints the next step and exits 0), a failed policy add and a failed final check; nothing runs it against a real Chock install, and every dry run ran with Chock off |

## The project dry runs

The built-in `project-three-items` case ran 15 times, 2026-11-24 to 2026-12-04; each run, with what its record does not
state marked "unmeasured", is in [`runs.json`](runs.json). The first six ran on Windows with PowerShell 5.1: runs 3, 4
and 6 merged 3 of 3 items, and runs 3 and 6 passed 23 of 23 report checks. All ran in a sandbox, not on a real
repository. The table and notes of the first six are in [Live project dry runs](dry-runs.md).

## Report what you saw

A run on a system not in the Witnessed rows would move a row. Open an issue with the "I ran the loop" form: the agent
and its version, your OS, and the numbers from `run-summary.md`.
