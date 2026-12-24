"""The repository the no-leak tests run the gate in: on a loop branch, with a plan, a manifest and a plain folder."""
import json
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor

from helpers import RepoCase, fake_gh, run_script, write

PLAN = """# Plan

## Tasks

### T01
Do: add `httpx` and `zod`; run `npm install left-pad`.
"""


class NoLeakCase(RepoCase):
    """A judged repository on loop/001-export, its specs repo with a plan, and a folder the loop never ran in."""

    def setUp(self):
        """Branch for spec 001, with a manifest of each common kind committed."""
        super().setUp()
        write(self.repo, "package.json", json.dumps({"dependencies": {"react": "^18.0.0", "@types/node": "^20"}}))
        write(self.repo, "requirements.txt", "requests==2.32.0\n")
        write(self.repo, "pyproject.toml", '[project]\nname = "demo"\nversion = "0"\ndependencies = ["rich>=13"]\n')
        self.commit("manifests")
        self.git("checkout", "-q", "-b", "loop/001-export")
        self.specs, project = self.specs_repo()
        write(project, "001-export/plan.md", PLAN)
        self.settings = os.path.join(project, "engineering-loop.md")
        write(project, "engineering-loop.md", "# settings\n\n- Allowed without asking: nothing\n")
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": home.name}
        fake_gh(self, self.env)
        plain = tempfile.TemporaryDirectory()
        self.addCleanup(plain.cleanup)
        self.plain = plain.name

    def reason(self, command, cwd=None, tool="Bash"):
        """Return the refusal text for a shell command, or "" when the gate says nothing."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {"command": command},
                   "cwd": cwd or self.repo}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["permissionDecisionReason"] if out.strip() else ""

    def reasons(self, commands, cwd=None):
        """Return {command: refusal text} for many commands, judged side by side."""
        with ThreadPoolExecutor(8) as pool:
            return dict(zip(commands, pool.map(lambda command: self.reason(command, cwd), commands)))

    def assert_all_pass(self, commands, cwd=None):
        """Every command passes in silence."""
        self.assertEqual({command: found for command, found in self.reasons(commands, cwd).items() if found}, {})

    def assert_all_refused(self, commands, word):
        """Every command is refused with a text holding word, and passes in a folder the loop never ran in."""
        found = self.reasons(commands)
        self.assertEqual({command: text for command, text in found.items() if word not in text}, {})
        self.assert_all_pass(commands, cwd=self.plain)
