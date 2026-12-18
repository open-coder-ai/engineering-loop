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
| Codex | `codex-hooks.json` | `PreToolUse` | `{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":…}}` | no: fail-open per the vendor docs (unverified against docs here); `onFailure: "block"` is kept, from the schema | openai/codex `codex-rs/hooks/schema/generated/pre-tool-use.command.{input,output}.schema.json`, `codex-rs/protocol/src/hooks.rs`, `codex-rs/core/src/tools/handlers/apply_patch.rs` @ef5c017 | docs only |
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
- Codex: a hook is untrusted until the user approves it in `/hooks`; a plugin hook that cannot run at all fails open
  (chock-codex-plugins README). The 2026-12-18 record (learn.chatgpt.com/docs/hooks) says `onFailure` is not in the
  documented schema, a failing PreToolUse run "continues the tool call", hosted tools (WebSearch) are not hookable, and
  the matcher `Bash|apply_patch` omits MCP and other local tools: unverified against docs from this build (host
  unreachable), so the file keeps `onFailure` and the matcher, and fail-open is recorded here and in vendors.json. `apply_patch` sends `tool_input.command` as the patch text; the adapter judges the files
  its `*** Add/Update/Delete File:` and `*** Move to:` lines name.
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
