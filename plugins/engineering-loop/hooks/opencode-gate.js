// The engineering loop's gate as an OpenCode plugin: before a tool runs, the gate judges it, and a refusal is thrown.
// OpenCode reads a refusal from this hook as a thrown Error (V1 plugin API, `tool.execute.before`); there is no JSON
// form. V1 only: OpenCode's docs say V1 plugins do not run in V2, so on a V2 OpenCode this gate may not load
// (unverified against docs here; no V2 file is shipped).
// Keep this file beside the plugin's scripts/ folder (symlink it into .opencode/plugins/); it runs only the gate.
import { spawnSync } from "node:child_process"
import path from "node:path"
import { fileURLToPath } from "node:url"

const GATE = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "scripts", "loop_gate.py")
const PYTHONS = [["python3"], ["py", "-3"], ["python"]]
const COULD_NOT_RUN = "Engineering loop: refused. The gate could not run (no working python, or it stopped), " +
  "so it cannot judge this call."

// Return the gate's refusal for one tool call, "" when it allows, or COULD_NOT_RUN when it gave no usable answer.
// The call goes in on stdin as JSON; nothing from it reaches a shell, and the interpreter is started without one.
function judge(tool, args, cwd) {
  const input = JSON.stringify({ tool, args, cwd })
  for (const [exe, ...lead] of PYTHONS) {
    const done = spawnSync(exe, [...lead, "-E", "-s", GATE, "hook", "--agent", "opencode"],
      { input, encoding: "utf8", timeout: 60000 })
    if (done.error || done.status !== 0) continue
    const out = (done.stdout || "").trim()
    if (!out) return ""
    try {
      const answer = JSON.parse(out)
      // OpenCode has no prompt, so an "ask" is a refusal that carries the prompt's text (what the person is asked to run)
      const refused = answer.permissionDecision === "deny" || answer.permissionDecision === "ask"
      return refused ? String(answer.permissionDecisionReason) : COULD_NOT_RUN
    } catch {
      return COULD_NOT_RUN
    }
  }
  return COULD_NOT_RUN
}

export const EngineeringLoopGate = async ({ directory }) => ({
  "tool.execute.before": async (input, output) => {
    const reason = judge(input.tool, output.args, directory || process.cwd())
    if (reason) throw new Error(reason)
  },
})
