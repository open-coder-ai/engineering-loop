# The gate as a hook in other agents

`loop_gate.py hook --agent NAME` runs the same gate as the Claude Code hook (`claude-hooks.json`, unchanged). It reads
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
| Codex | `codex-hooks.json` | `PreToolUse` | `{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","permissionDecisionReason":…}}` | `onFailure: "block"` | openai/codex `codex-rs/hooks/schema/generated/pre-tool-use.command.{input,output}.schema.json`, `codex-rs/protocol/src/hooks.rs`, `codex-rs/core/src/tools/handlers/apply_patch.rs` @ef5c017 | docs only |
| OpenCode | `opencode-gate.js` | `tool.execute.before` | throws an `Error` whose message is the reason | yes: any failure throws | anomalyco/opencode `services/site/src/docs/content/build/plugins/migrate-v1.mdx` @f80ae16 | docs only |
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
  (chock-codex-plugins README). `apply_patch` sends `tool_input.command` as the patch text; the adapter judges the files
  its `*** Add/Update/Delete File:` and `*** Move to:` lines name.
- OpenCode: written for the V1 plugin API (`tool.execute.before(input, output)`); a V2 plugin needs `Plugin.define` and
  `ctx.tool.hook("execute.before")`, which this file does not provide. Not built.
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
