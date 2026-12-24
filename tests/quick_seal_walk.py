"""The fixture of the test_quick_seal modules: a walked run with its reviewed task committed."""
import json
import os
import shlex

from helpers import SCRIPTS, run_script, write
from quick_walk import AGENT, Walk, read


class Sealing(Walk):
    """A walked run with its reviewed task committed; every case opens its own `verify`."""

    def setUp(self):
        super().setUp()
        self.spec = self.approved()
        self.build(self.spec)
        self.commit_reviewed()

    def hook(self, event, prompt, **extra):
        """Send the Agent hook one call's event, as the app does."""
        call = {"tool_name": "Agent", "tool_input": {"prompt": prompt, "model": "sonnet"}, "cwd": self.repo,
                "hook_event_name": "PreToolUse" if event == "pre" else "PostToolUse", **extra}
        code, out, err = run_script("run_log_hook.py", event, env={**self.env, **AGENT}, cwd=self.repo,
                                    stdin=json.dumps(call))
        self.assertEqual(code, 0, out + err)
        return out

    def verifier(self, fail=()):
        """Run `verify` and its verifier, which fails the named requirements; return the prompt it was started with."""
        out = self.q("verify")
        self.agent(out, "verifier-agent", "written",
                   lambda _: write(self.spec, "verify.md", self.table(self.spec, fail=fail)))
        return self.typed[-1]

    def started(self):
        """Run `verify`; return the prompt it prints for the verifier."""
        return "\n".join(self.q("verify").splitlines()[-3:-1])

    def rewrite_to_pass(self):
        """Do what a dishonest lead would do to a failed row."""
        text = read(self.spec, "verify.md").replace("| fail | the test does not show it |", "| pass |  |")
        write(self.spec, "verify.md", text.replace("Pass: 1 · Fail: 1", "Pass: 2 · Fail: 0"))

    def record(self, *words):
        """Run verify_record.py as the lead types it; return (exit code, output)."""
        return self.shell(shlex.join(["python3", os.path.join(SCRIPTS, "verify_record.py"), *words]))

    def refused(self, says="changed after its table was sealed"):
        """Assert `sealed` and the gate's pull request check refuse the table."""
        self.assertIn(says, self.q("sealed", code=2))
        self.assertIn(says, self.shell(f"{self.gate_script()} check pr")[1])


def forget_seals(home):
    """Remove the seals of the agents' returns from the loop's home: a run of the version before has none."""
    name = "close-review-accepted.json"
    record = json.loads(read(home, name))
    record.pop("agent_seals", None)
    write(home, name, json.dumps(record))
