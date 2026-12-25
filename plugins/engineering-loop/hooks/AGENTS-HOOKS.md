# The gate as a hook in other agents

`loop_gate.py hook --agent NAME` runs the same gate as the Claude Code hook (`claude-hooks.json`; its gate hook sets `onFailure: "block"`, so a crash or a timeout refuses the call, docs:
code.claude.com/docs/en/hooks). It reads
that agent's pre-tool input as Claude Code's, and prints the refusal in the shape that agent reads. With no `--agent`
the input and the refusal are Claude Code's, byte for byte. A hook file runs only the gate, with the input on stdin and
never through a shell, and where the agent lets a hook fail closed the file asks for it.

Every file calls `python3 -E -s … || py -3 -E -s … || python -E -s …` and then exits 2 (a refusal). It uses `-E -s`
and not `-I`: `-I` drops the script's folder from the import path, and `loop_gate.py` then stops with
`ModuleNotFoundError: No module named 'check_backlog'` (measured).

Tier: none of these ran in the agent itself. "docs only" is a hook format read in the vendor's own documentation or
source; "sample-shaped" is an input shape seen in a recorded session (org-plan `handoff/samples/v-d3-copilot-vscode`)
and a refusal shape from the vendor's documentation.

| Agent | Hook file | Event | Refusal shape | Fails closed | Source (read 2026-12-13) | Tier |
|---|---|---|---|---|---|---|
| GitHub Copilot | `copilot-hooks.json` | `preToolUse` | `{"permissionDecision":"deny","permissionDecisionReason":…}` | yes: a non-zero exit denies; a timeout does not | github/docs `content/copilot/reference/hooks-reference.md` @9fb6558; sample `v-d3-copilot-vscode` | sample-shaped |
| Cursor | `cursor-hooks.json` | `preToolUse` | `{"permission":"deny","user_message":…,"agent_message":…}` | `failClosed: true` | open-coder-ai/chock-cursor-plugins @c6d2ae5 (`cursor/block-destructive-commands`); cursor.com/docs not reachable | docs only (secondary) |
| Codex | `codex-hooks.json` | `PreToolUse` | `{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":…}}` | by its source, once a person trusts it: a crash, a timeout and exit 2 refuse (`onFailure: "block"`); until then the hook is skipped, which is fail-open; unverified in a live run | openai/codex `codex-rs/hooks/schema/generated/pre-tool-use.command.{input,output}.schema.json`, `codex-rs/hooks/src/events/{common,pre_tool_use}.rs`, `codex-rs/hooks/src/engine/{command_runner,discovery}.rs` @f8cc658d (read 2026-12-25) | docs only |
| OpenCode | `opencode-gate.js` | `tool.execute.before` | throws an `Error` whose message is the reason | yes if it loads: any failure throws; a V1 file may not load on a V2 OpenCode (unverified against docs) | anomalyco/opencode `services/site/src/docs/content/build/plugins/migrate-v1.mdx` @f80ae16 | docs only |
| Factory Droid | `droid-hooks.json` | `PreToolUse` | `{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":…}}` | exit 2 only | Factory-AI/factory `docs/reference/hooks-reference.mdx` @ddd7d36 | docs only |
| Kimi Code | `kimi-hooks.toml` | `PreToolUse` | same nested form as Droid | no: a crash or timeout is allowed (documented) | MoonshotAI/kimi-cli `docs/en/customization/hooks.md` (main) | docs only |
| Gemini CLI | `gemini-hooks.json` | `BeforeTool` | `{"decision":"deny","reason":…}` | exit 2 only | google-gemini/gemini-cli `docs/hooks/reference.md`, `docs/extensions/reference.md` (main) | docs only |

Notes on what each source does not settle:

- Copilot: the CLI sends `toolName` and `toolArgs`; the VS Code agent host sent `toolCalls[]` with `id`, `name` and `args`
  (measured in the sample); the adapter reads both. The plugin-root variable `PLUGIN_ROOT` is from the chock-copilot-plugins
  hook files, not from the reference page. The `powershell` command is unmeasured on Windows (it needs PowerShell 7).
- Cursor: the format is from a sibling repository that records a partial live run (2026-09-23); the vendor's own page was
  not reachable from the build network, so the shape is "shape_inferred" there. `CURSOR_PLUGIN_ROOT` is from the same files.
- Codex: a hook is untrusted, and skipped, until the user approves it at the start ("Hooks need review") or in `/hooks`;
  a changed file of the plugin asks again. Its source reads `onFailure: "block"` and refuses the call when the hook
  crashes, times out or exits with another code. An older record of its documents (2026-12-18, learn.chatgpt.com/docs/hooks)
  said a failing run "continues the tool call"; the page was not read again. Hosted tools (WebSearch) are not hookable, and
  the matcher `Bash|apply_patch` omits MCP and other local tools. `apply_patch` sends `tool_input.command` as the patch text; the adapter judges the files
  its `*** Add/Update/Delete File:` and `*** Move to:` lines name.
- A finished helper, for the second reader. Codex: `spawn_agent` does not wait, so the helper's text comes only in
  `SubagentStop` (`last_assistant_message`), and what it was asked only in its session file (`agent_transcript_path`).
  `run_log_hook.py stop --agent codex` reads both and counts the helper only when the file shows one order, the program's,
  given by the session itself to a plain helper without the session's history. `codex-hooks.json` registers it (**not seen
  in a real Codex run**); a run-log line is added only where a start was recorded, and no Codex hook records one. An order
  the file holds encrypted is never counted. Copilot: `PostToolUse` of its `task` tool (named `Agent` there) gives
  `tool_result.text_result_for_llm`; it is counted when `agent_type` is the plugin's reader. That key is from the CLI's
  changelog; whether the reader's file registers there is not known.
- OpenCode: written for the V1 plugin API (`tool.execute.before(input, output)`); a V2 plugin needs `Plugin.define` and
  `ctx.tool.hook("execute.before")`, which this file does not provide. Not built. The 2026-12-18 record
  (docs: "V1 plugin implementations do not run in V2") means this V1 gate may not load on a current OpenCode, and a
  gate that does not load blocks nothing: unverified against docs from this build (host unreachable), no V2 file shipped.
- Devin: not shipped. The 2026-12-18 record (docs.devin.ai/cli/extensibility/hooks/overview) says the Devin CLI has
  PreToolUse hooks (exit 2 blocks; any other exit, a timeout or unreadable output does not), in `.devin/hooks.v1.json`
  or `~/.config/devin/config.json`, and plugins can bundle hooks. Unverified against docs from this build (host
  unreachable): the input shape and tool names are not known, so no hook file is written; a wrapper must turn every
  failure into exit 2, as the Droid one does.
- Droid: any exit other than 2 does not block, so the command turns every failure into exit 2. Plugin hooks use
  `${DROID_PLUGIN_ROOT}`.
- Kimi: hooks are read only from `~/.kimi/config.toml`; the file is a block to append, with the plugin path to fill in.
  Its docs say every hook failure and timeout is allowed (fail open); a refusal in the nested form is a block.
- Gemini: an extension's hooks are `hooks/hooks.json` and `${extensionPath}` is substituted there.
- Gemini and OpenCode name the folder a shell call runs in: Gemini's `run_shell_command` takes `dir_path`, OpenCode's
  shell tool `workdir` (read from the vendors' published tool schemas, not measured in a live agent). The adapter judges
  the call in that folder (a relative one against the session folder); a value that is not text is refused.
- OpenCode has no prompt, so an `ask` answer of the gate is thrown as a refusal with the prompt's text.
- Tools the adapter does not name (a read, a search, an agent's own tool) pass through as a call with no command: they are
  not judged, as in the Claude Code hook, whose matcher names only the shell and file-writing tools.

## What the program tells the person itself

A small run leaves the lines the person should read before the work (its branch, its tests, where its notes lie, who
builds) in the loop's home. The gate's hook hands them out once, at the session's next call it lets through, as
`systemMessage`: a field for the person, not for the model. A refusal or a question goes out alone, and a helper's call
hands out nothing. The lines count as shown only where the client is known to show them; everywhere else the run's last
message holds what the lead did not write to the person.

| Client | What the person sees of `systemMessage` | Counts as shown |
|---|---|---|
| Claude Code in a terminal | the message (code.claude.com/docs/en/hooks, "Warning message shown to the user", read 2026-12-25) | yes |
| Claude Code's desktop app and remote sessions | nothing, by a report on version 2.1.209 (anthropics/claude-code issue 77518, closed as a duplicate); not tried here | no |
| Claude Code in VS Code | not known | no |
| `claude -p` | only a line of its JSON stream, by the same page | no |
| Codex | a warning, by its hooks page as a web search quoted it (2026-12-25); not tried, and not used: the lines are left by Claude Code's session id | no |
| Cursor, Copilot, the others | the sources above name no message beside an allowed call; not used | no |

The client is read from `CLAUDE_CODE_ENTRYPOINT`, which is `cli` in a terminal. Any other value, or none, does not count.
