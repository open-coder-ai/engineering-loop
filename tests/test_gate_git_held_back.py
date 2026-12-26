"""The reason a refusal gives is true: git that is installed is not called missing.

Each line below is text given to the gate's hook: none is run."""
import json
import os
import shutil
import unittest

from helpers import run_script
from lean_walk import LeanWalk

GIT_HOME = os.path.dirname(shutil.which("git")).replace(os.sep, "/")


class GitInTheFolderNamed(LeanWalk):
    """The only git on PATH lies in the folder the command acts in, so the gate runs none."""

    def reason(self, command, path=GIT_HOME):
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.repo,
                   "tool_input": {"command": command}}
        code, out, err = run_script("loop_gate.py", "hook", env={**self.env, "PATH": path, "GIT_CEILING_DIRECTORIES": GIT_HOME}, stdin=json.dumps(payload))
        self.assertEqual(code, 0, out + err)
        return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"] if out.strip() else ""

    def test_the_refusal_says_why_git_was_not_run(self):
        for command in (f"git -C '{GIT_HOME}' push origin main",
                        f"""python3 -c "open('{GIT_HOME}/sh', 'w').write('x')" """):
            with self.subTest(command=command):
                said = self.reason(command)
                self.assertIn("refused", said)
                self.assertNotIn("not installed", said)
                self.assertNotIn("install git", said)
                self.assertIn("inside a folder this command acts in", said)


if __name__ == "__main__":
    unittest.main()
