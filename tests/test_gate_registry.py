"""Tests that a broken saved-links file has a way out, a spec number is kept from the specs repo, and $'..' reads."""
import json
import os
import subprocess
import unittest

import test_loop_gate_blind_spots as base
from helpers import run_script

REPAIR = "loop_paths.py set --specs"
NUMBER = "is already the number of"


class Registry(base.Blind):
    """Review of #112, 1: unreadable saved links are moved aside by loop_paths.py set, which every refusal names."""

    def setUp(self):
        """Link the production repo by a saved setting only, then break the saved links file."""
        super().setUp()
        self.env = {key: value for key, value in self.env.items() if key != "ENGINEERING_LOOP_SPECS"}
        code, out, err = run_script("loop_paths.py", "set", "--specs", self.specs, "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.links = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "repos.json")
        with open(self.links, "w", encoding="utf-8") as handle:
            handle.write("not json")

    def powershell(self, cwd):
        """Return the hook's answer to a PowerShell call in a folder, or an empty string when it is silent."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "PowerShell", "cwd": cwd,
                   "tool_input": {"command": "Get-Date"}}
        return run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))[1]

    def test_the_refusal_names_the_file_and_the_command_that_repairs_it(self):
        self.dirty()
        for text in ("not json", "[]", '{"projects": []}'):
            with open(self.links, "w", encoding="utf-8") as handle:
                handle.write(text)
            said = self.hook("git commit -am x") or ""
            self.assertIn(self.links, said, text)
            self.assertIn(REPAIR, said, text)

    def test_set_moves_the_broken_file_aside_and_ordinary_work_elsewhere_passes_again(self):
        self.assertIn("not PowerShell", self.powershell(self.plain))
        code, out, err = run_script("loop_paths.py", "set", "--specs", self.specs, "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        kept = [name for name in os.listdir(os.path.dirname(self.links)) if name.startswith("repos.json.broken-")]
        self.assertEqual(len(kept), 1, kept)
        self.assertIn(kept[0], out + err)
        with open(os.path.join(os.path.dirname(self.links), kept[0]), encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "not json")
        with open(self.links, encoding="utf-8") as handle:
            saved = json.load(handle)
        self.assertEqual([entry["root"] for entry in saved["projects"].values()], [self.repo])
        self.assertEqual(self.powershell(self.plain).strip(), "")
        self.assertIsNone(self.hook("git push origin HEAD:feature", cwd=self.plain))
        self.assertIn("not PowerShell", self.powershell(self.repo))

    def test_an_agent_still_cannot_write_the_file(self):
        for command in (f"echo '{{}}' > {self.links}", f"rm {self.links}", f"mv {self.links} /x"):
            self.assertIn("repos.json", self.hook(command) or "", command)


class SpecNumberFromTheSpecsRepo(base.Blind):
    """Review of #112, 2: a second folder with a spec number in use is refused from the specs repo too."""

    def write(self, cwd):
        """Return the hook's answer to a Write of a third spec folder numbered 001, sent from a folder."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": cwd,
                   "tool_input": {"file_path": os.path.join(self.project, "001-third", "spec.md"), "content": "x"}}
        out = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))[1]
        return json.loads(out)["permissionDecisionReason"] if out.strip() else ""

    def test_both_folders_refuse_and_a_new_number_passes(self):
        for cwd in (self.repo, self.specs):
            self.assertIn(NUMBER, self.write(cwd), cwd)
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": self.specs,
                   "tool_input": {"file_path": os.path.join(self.project, "002-next", "spec.md"), "content": "x"}}
        self.assertEqual(run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))[1].strip(), "")


class LiteralAnsi(base.Blind):
    """Review of #112, 3: a look at the log with $'..' passes off a loop branch, as before; a push with one does not."""

    def test_a_log_format_passes_on_a_feature_branch_and_a_detached_head(self):
        for place in (["-b", "feature"], ["--detach", "HEAD"]):
            subprocess.run(["git", "-C", self.repo, "checkout", "-q", *place], check=True)
            self.assertIsNone(self.hook("git log --format=$'%h\\t%s'"), place)
            self.assertIn("cannot read", self.hook("git push origin HEAD:$'main'") or "", place)


if __name__ == "__main__":
    unittest.main()
