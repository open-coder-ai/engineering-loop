"""Tests that the gate keeps the loop's state, its settings links and a spec's number safe on every branch."""
import os
import sys
import types
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, write
from test_state_integrity import MARKER, StateGateBase

sys.path.insert(0, SCRIPTS)
import interpreter  # noqa: E402
import loop_gate  # noqa: E402

NUMBER = "is already the number of"


class EveryBranch(StateGateBase):
    """Carbon 3: off a loop branch, on the project branch or the default one, the state files are still refused."""

    def test_the_state_files_are_refused_off_a_loop_branch(self):
        for place in (["main"], ["-b", "project/demo", "main"]):
            self.git("checkout", "-q", *place)
            for target in self.targets():
                for tool in ("Write", "Edit"):
                    said = self.file_tool(tool, target) or {}
                    self.assertIn(MARKER, said.get("permissionDecisionReason", ""), (place, tool, target))
                self.assertTrue(self.state_refused(f"echo x > {target}"), (place, target))

    def test_the_settings_file_and_a_spec_stay_writable_off_a_loop_branch(self):
        self.git("checkout", "-q", "main")
        for name in ("engineering-loop.md", "001-export/spec.md", "002-next/spec.md", "notes.md"):
            self.assertIsNone(self.file_tool("Write", os.path.join(self.folder, name)), name)
        self.assertIsNone(self.file_tool("Write", os.path.join(self.repo, "src", "app.py")))


class CorruptFolder(StateGateBase):
    """Carbon 2: a project folder the loop cannot read keeps the repo known, and a second number is refused."""

    def test_a_second_folder_with_a_number_in_use_is_refused(self):
        for name in ("001-dup/note.md", "1-dup/spec.md", "0001-x/plan.md"):
            said = self.file_tool("Write", os.path.join(self.folder, name)) or {}
            self.assertIn(NUMBER, said.get("permissionDecisionReason", ""), name)
        self.assertTrue(any(NUMBER in item for item in self.refusals(f"echo x > {self.folder}/001-dup/x.md")))
        self.assertIsNone(self.file_tool("Write", os.path.join(self.folder, "002-next", "spec.md")))
        self.assertIsNone(self.file_tool("Write", os.path.join(self.spec, "plan.md")))

    def test_a_duplicate_number_or_a_claim_for_another_repo_keeps_the_repo_known(self):
        write(self.folder, "001-dup/note.md", "x\n")
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, self.env):
            self.assertTrue(loop_gate.known(self.repo))
        self.assertIn(MARKER, (self.file_tool("Write", os.path.join(self.inner, "approval.json")) or {}).get(
            "permissionDecisionReason", ""))
        self.assertTrue(any("force" in item for item in self.refusals("git push --force origin +HEAD:main")))
        self.assertTrue(self.refusals("git commit -m x"))
        write(self.folder, ".production-key", "example.com/someone/else\n")
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, self.env):
            self.assertTrue(loop_gate.known(self.repo))

    def test_a_repo_with_no_specs_repo_set_is_still_unknown(self):
        loop_gate.known.cache_clear()
        empty = {**self.env, "ENGINEERING_LOOP_SPECS": "", "ENGINEERING_LOOP_HOME": self.inner}
        with mock.patch.dict(os.environ, empty):
            self.assertFalse(loop_gate.known(self.repo))
            self.assertFalse(loop_gate.known(self.specs))
        loop_gate.known.cache_clear()


class SavedLinks(StateGateBase):
    """Carbon 8: the person's saved links, repos.json in the loop home, are not an agent's to write."""

    def test_a_write_to_the_saved_links_is_refused_from_anywhere(self):
        target = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "repos.json")
        self.assertTrue(os.path.exists(target))
        for tool in ("Write", "Edit"):
            said = self.file_tool(tool, target) or {}
            self.assertIn("repos.json", said.get("permissionDecisionReason", ""), tool)
        for command in (f"echo '{{}}' > {target}", f"cp /etc/hostname {target}", f"rm {target}"):
            self.assertTrue(any("repos.json" in item for item in self.refusals(command)), command)
            self.assertTrue(any("repos.json" in item for item in self.refusals(command, cwd=self.specs)), command)
        code, out, err = run_script("loop_paths.py", "show", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)


class HardLinkIds(StateGateBase):
    """Carbon 5: a hard link to a driver record is found by the record's own file id, not the folder listing's."""

    def test_the_ids_come_from_the_file_not_the_listing(self):
        record = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "project-run", "demo-abc.state.json")
        write(os.path.dirname(record), os.path.basename(record), "{}\n")
        real = os.stat(record)
        listing = [types.SimpleNamespace(name=os.path.basename(record), path=record,
                                         stat=lambda **_: types.SimpleNamespace(st_dev=0, st_ino=0))]
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, self.env), mock.patch.object(loop_gate.os, "scandir", lambda _: listing):
            found = loop_gate.Judge().protected_ids(self.repo)
        self.assertIn((real.st_dev, real.st_ino), found)
        self.assertNotIn((0, 0), found)


class GhProgram(unittest.TestCase):
    """Carbon 11: gh is found on PATH as a program the system runs (gh.cmd on Windows); without one gh says nothing."""

    def test_gh_is_resolved_and_a_missing_gh_is_unknown(self):
        judge = loop_gate.Judge()
        with mock.patch.object(interpreter, "present", return_value=None) as which, \
                mock.patch.object(loop_gate.subprocess, "run") as run:
            self.assertIsNone(judge.head_of(".", "12", None))
            self.assertIsNone(judge.base_of(".", "12", None))
        run.assert_not_called()
        which.assert_called_with("gh")
        done = types.SimpleNamespace(returncode=0, stdout="loop/001-x\n")
        with mock.patch.object(interpreter, "present", return_value="/tools/gh.cmd"), \
                mock.patch.object(loop_gate.subprocess, "run", return_value=done) as run:
            self.assertEqual(loop_gate.Judge().head_of(".", "13", None), "loop/001-x")
            self.assertEqual(loop_gate.Judge().base_of(".", "13", None), "loop/001-x")
        self.assertEqual({call.args[0][0] for call in run.call_args_list}, {"/tools/gh.cmd"})


if __name__ == "__main__":
    unittest.main()
