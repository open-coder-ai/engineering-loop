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
| Gemini CLI | Packaged | A folder built on your machine with `--build gemini` |
| OpenCode | Packaged | Reads `skills/` from a clone |

For the twelve packaged agents, the install command is in the plugin README and has never been run. Where an agent
cannot start a named sub-agent, the orchestrator starts a fresh session with the agent's file; how well each tool
does that is not tested.

Two parts have been seen in Claude Code only:

- **The gate as a hook.** By their documents, Copilot loads the Claude Code hook file and Codex, Cursor and Factory Droid
  the one their manifest names; nobody has seen one fire. In an agent that gets no hook the rules are checked only when
  the orchestrator runs `loop_gate.py`, as the skills tell it to. That is an instruction, not enforcement.
- **The project steps.** The lead agent is a Claude Code skill, and `headless.json` holds a headless command for
  `claude` only, which `project_step.py run` uses for each item. Another agent would need the older driver's
  `project_run.py --agent-command`, which has not been tried.

## Other agents (2026-12-13)

Three things were added today for agents other than Claude Code: the gate as a pre-tool hook (`loop_gate.py hook
--agent NAME`, with a hook file per agent), a reader for other agents' session files (`run_trace.py summary --file`),
and one headless command (Gemini CLI only). Each is checked by unit tests. None has run inside the agent it names, so
no row below is Witnessed. The hook files' per-agent source, refusal shape and fail-closed rule are in
[`plugins/engineering-loop/hooks/AGENTS-HOOKS.md`](../plugins/engineering-loop/hooks/AGENTS-HOOKS.md).

The run_trace readers were each checked against one owner-run session sample (PR #543), not against a live run in
this session. "Not evaluated" means no entry was tried, not that one was refused.

| Agent | Gate hook | run_trace | Headless | Tier | Not done |
| --- | --- | --- | --- | --- | --- |
| GitHub Copilot (CLI and VS Code) | `copilot-hooks.json`, `preToolUse`. Input shape: VS Code from a recorded sample; CLI from docs | Reads `events.jsonl`; exit from `shellExecution.exitCode`. A compound command keeps its exit only in Copilot's `$LASTEXITCODE` guard form | None: no text read says a call that would prompt is refused under `-p` | Tested (hook and reader) | No hook fired live. The `powershell` command is unmeasured on Windows |
| Cursor | `cursor-hooks.json`, `preToolUse`. Shape from a sibling repo's partial live run, not ours; the vendor page was unreachable | Reads the transcript. It records no result, so every shell exit is unknown | None: Cursor CLI docs unreachable from the session's network | Tested (hook and reader) | No hook fired live. Shell exits never known |
| Codex | `codex-hooks.json`, `PreToolUse`. Schema from openai/codex source; docs only | Reads the rollout; exit from `CommandExecution.exit_code`, kept only when exactly one command ran and its text matches | None: `codex exec` documents no per-run tool or command restriction, and no text says an approval is refused in exec | Tested (hook and reader) | Hook is untrusted until approved in `/hooks`. No hook fired live. How to be the first: [Try the loop in Codex](try-in-codex.md) |
| OpenCode | `opencode-gate.js`, `tool.execute.before`. Written for the V1 plugin API; docs only | Reads the session export; exit from `state.metadata.exit` | None: rules live in a config file, not a flag | Tested (hook and reader) | V2 plugin API not built. No hook fired live |
| Factory Droid | `droid-hooks.json`, `PreToolUse`. Docs only | None | Not evaluated | Tested (hook) | No hook fired live. No transcript reader |
| Kimi Code | `kimi-hooks.toml`, `PreToolUse`. Docs only; hooks read only from `~/.kimi/config.toml` | None | Not evaluated | Tested (hook) | Fails open by vendor design: a crash or timeout lets the call through. No hook fired live |
| Gemini CLI | `gemini-hooks.json`, `BeforeTool`. Docs only | None | The one entry: `strict` gives `--approval-mode default`, `auto` gives `auto_edit`, never `yolo`. Shell commands are not granted, only the file tools | Tested (rendered command and hook) | The command was never run. Deny-by-default for a tool with no policy rule is unmeasured. No per-session limit is documented, so a driver limit is refused |
| Antigravity | None | Reads the transcript; exit only from the result header's `Command exited with code N.` line | Not evaluated | Tested (reader) | No hook. Its one sample is the only evidence |
| Devin | None | Reads the session export. The sample ran no shell command, so a shell exit is unknown | Not evaluated | Tested (reader) | No hook. No shell exit seen in the sample |

Not done, for all of them:

- No hook has fired in a live session of any agent other than Claude Code.
- The OpenCode V2 plugin API is not built.
- Kimi hooks fail open by the vendor's design.
- Codex needs its hook trusted at the start or in `/hooks` before it runs. By its source (2026-12-25) a trusted hook that
  crashes or times out refuses the call.
- A second reader's answer is counted in Claude Code. For Codex and Copilot it is checked by unit tests only
  (`tests/test_run_log_clients.py`); the event Codex needs is registered; not seen in a real Codex run.
- The Windows failure in `test_headless_rules` is being fixed separately, in [PR #546](https://github.com/open-coder-ai/engineering-loop/pull/546). Nothing here changes it.

The start word differs by agent: see "Supported agents" in the
[plugin's README](../plugins/engineering-loop/README.md#supported-agents).

## Operating systems

Linux is supported; macOS is untested. The loop's tests pass on native Windows; a person's real run there is still missing. For now use WSL for real work.
Strict mode needs Linux. The tiers below are the evidence, not the support decision. On 2026-12-23 one real run on native
Windows reached its pull request, on the full path.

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
| GitHub through `gh` | None | The dry runs push to a bare repository on disk, so pull requests, CI, branch protection and preflight's question to GitHub about required checks were never exercised. That question is tested against stand-in answers |
| Merge queue | None | Never exercised |
| Folder mode (a folder with no git) | Tested | One test runs the scripts of spec, plan, build, verify and ship in a plain folder with no agent (`tests/test_folder_mode_e2e.py`). No agent has run it. It is best-effort: a change to your files is found when a snapshot is compared, never refused when it is written; the session hook refuses a write to the loop's own state files in the specs folder a recorded folder names with `--specs-folder` (required) (`tests/test_gate_folder_mode.py`), and the guards that need git are absent |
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
