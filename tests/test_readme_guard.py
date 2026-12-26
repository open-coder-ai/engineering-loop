"""The README says the guard begins after setup: in a project nobody set up, a push and a merge go through."""
import json
import os
import subprocess
import tempfile
import unittest

from helpers import SCRIPTS, run_script


class BeforeSetup(unittest.TestCase):
    def test_the_guard_lets_a_push_and_a_merge_through_and_the_readme_says_so(self):
        with tempfile.TemporaryDirectory() as repo:
            subprocess.run(["git", "init", "-q", "-b", "main", repo], check=True)
            for command in ("git push origin main", "gh pr merge 1 --merge"):
                with self.subTest(command):
                    event = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": repo, "session_id": "new"}
                    code, out, err = run_script("loop_gate.py", "hook", stdin=json.dumps(event))
                    self.assertEqual((code, out), (0, ""), err)
        with open(os.path.join(SCRIPTS, *[os.pardir] * 3, "README.md"), encoding="utf-8") as handle:
            self.assertIn("in a project you have not set up, it lets a push or a merge through", handle.read())


if __name__ == "__main__":
    unittest.main()
