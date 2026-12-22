"""The hand seal of a run whose agents no hook sees, and the gate's refusal of the Agent hook run as a command."""
import json
import os
import shlex
import unittest

from helpers import SCRIPTS, run_script, write
from quick_walk import AGENT, SESSION, Walk, read


class HookCommand(Walk):
    """The Agent hook is the app's to run."""

    def test_the_hook_run_as_a_command_is_refused_by_the_gate(self):
        line = shlex.join(["python3", os.path.join(SCRIPTS, "run_log_hook.py"), "post"])
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": line},
                   "cwd": self.repo, "session_id": SESSION}
        _, out, _ = run_script("loop_gate.py", "hook", env={**self.env, **AGENT}, cwd=self.repo,
                               stdin=json.dumps(payload))
        self.assertIn('"deny"', out)


class NoHook(Walk):
    """A tool with no Agent hook: the lead seals by hand, once for each verify."""

    def agent(self, out, name, reply="done", work=None):
        """Stand in for an Agent call no hook sees; save the reply where the lead is told to."""
        lines = out.splitlines()
        at = next(i for i, line in enumerate(lines) if line.startswith(f"Start engineering-loop:{name},"))
        self.typed.append("\n".join(lines[at + 1:at + 3]))
        (inputs,) = shlex.split(lines[at + 2].split("Your inputs are in ")[1].split(". Read")[0])
        given = read(inputs)
        stage = lines[at + 1].partition("stage=")[2].split()[0]
        words = ["--stage", stage, "--agent", name, "--model", "sonnet"]  # recorded by hand, as the lead text says
        words += ["--task", "T01"] if " task=" in lines[at + 1] else []
        findings = lines[at + 1].partition("findings=")[2].split(" head=")[0]
        words += ["--findings-file", findings] if findings else []
        code, said, err = run_script("collect_run_summary.py", "begin", self.spec_folder(), *words, env=self.env,
                                     cwd=self.repo)
        self.assertEqual(code, 0, said + err)
        if work:
            work(given)
        if name in ("critic-agent", "reviewer-agent"):
            write(self.spec_folder(), ".run/reply-" + (os.path.basename(findings) or name + ".md"), reply)
        return given

    def test_one_hand_seal_for_each_verify(self):
        spec = self.approved()
        self.build(spec)
        self.commit_reviewed()
        out = self.q("verify")
        self.agent(out, "verifier-agent", work=lambda _: write(spec, "verify.md", self.table(spec, fail=("R2",))))
        self.assertIn("run the `seal` command once", self.q("sealed", code=2))
        self.q("seal")
        self.q("sealed", code=1)
        text = read(spec, "verify.md").replace("| fail | the test does not show it |", "| pass |  |")
        write(spec, "verify.md", text)
        self.assertIn("sealed once already", self.q("seal", code=2))
        self.assertIn("changed after its table was sealed", self.q("sealed", code=2))


if __name__ == "__main__":
    unittest.main()
