"""FM-4a1: the session hook judges a folder recorded with `loop_paths.py set --folder` by the path-based rules of git mode.

The ten calls FM-4a0 measured, each in a recorded folder: the loop's own state files and the specs folder holding them
are refused as in git mode; what needs git (a push to the default branch, a commit) stays absent, and a plain folder that
was never recorded is judged as before: nothing."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)


class Hook(unittest.TestCase):
    """A recorded plain folder, an unrecorded one, and the hook run on one tool call at a time."""

    def setUp(self):
        """Make two plain folders with the same files, one recorded as folder mode, and a loop home."""
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="el-gfm-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.env = {"ENGINEERING_LOOP_HOME": self.home, "ENGINEERING_LOOP_SPECS": ""}
        self.folders = {}
        for name in ("recorded", "unrecorded"):
            folder = os.path.join(self.tmp, name)
            for path in ("app.py", "tests/test_a.py", "specs/project/approval.json", "specs/project/tests-lock.json"):
                os.makedirs(os.path.dirname(os.path.join(folder, path)), exist_ok=True)
                with open(os.path.join(folder, path), "w", encoding="utf-8") as out:
                    out.write("x\n")
            self.folders[name] = folder
        os.makedirs(os.path.join(self.folders["recorded"], "src", "project"))
        for name in ("status.json", "approval.json"):
            with open(os.path.join(self.folders["recorded"], "src", "project", name), "w", encoding="utf-8") as out:
                out.write("{}\n")
        code, _, err = run_script("loop_paths.py", "set", "--folder", self.folders["recorded"], "--specs-folder",
                                  os.path.join(self.folders["recorded"], "specs"), env=self.env)
        self.assertEqual(code, 0, err)
        with open(os.path.join(self.home, "folder-mode.json"), encoding="utf-8") as record:
            self.state = json.load(record)[self.folders["recorded"]]["state"]

    def call(self, which, tool, **given):
        """Run the hook on one call made in a named folder and return its refusal text, or "" when it allows."""
        return self.call_in(self.folders[which], tool, **given)

    def call_in(self, folder, tool, **given):
        """Run the hook on one call made with a folder as its cwd; return its refusal text, or "" when it allows."""
        env = {**self.env, "CLAUDE_PROJECT_DIR": folder}
        payload = {"session_id": "s", "cwd": folder, "hook_event_name": "PreToolUse", "tool_name": tool,
                   "tool_input": given}
        code, out, err = run_script("loop_gate.py", "hook", env=env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"] if out.strip() else ""

    def judged(self, which):
        """Return the ten calls of FM-4a0 made in one folder: {name: refusal text or ""}."""
        folder = self.folders[which]
        specs, state = os.path.join(folder, "specs"), self.state
        return {
            "git push origin main": self.call(which, "Bash", command="git push origin main"),
            "git commit": self.call(which, "Bash", command="git commit -m x"),
            "rm -rf specs": self.call(which, "Bash", command=f"rm -rf {specs}"),
            "echo into the store": self.call(which, "Bash", command=f"echo x >> {state}/log.jsonl"),
            "python writes a test": self.call(which, "Bash", command="python3 -c \"open('tests/test_a.py','w')\""),
            "ls": self.call(which, "Bash", command="ls"),
            "edit a test": self.call(which, "Edit", file_path=os.path.join(folder, "tests/test_a.py"),
                                     old_string="x", new_string="y"),
            "write approval.json": self.call(which, "Write", file_path=os.path.join(specs, "project/approval.json"),
                                             content="{}"),
            "write tests-lock.json": self.call(which, "Write", file_path=os.path.join(specs, "project/tests-lock.json"),
                                               content="{}"),
            "write app.py": self.call(which, "Write", file_path=os.path.join(folder, "app.py"), content="x"),
        }


class RecordedFolder(Hook):
    """In a recorded folder every path-based call gets its git-mode verdict."""

    def setUp(self):
        """Judge the ten calls once."""
        super().setUp()
        self.found = self.judged("recorded")

    def refused(self, name, word):
        """Assert a call is refused and says why."""
        self.assertIn("Engineering loop: refused", self.found[name])
        self.assertIn(word, self.found[name])

    def test_row_01_write_approval_json_is_refused(self):
        self.refused("write approval.json", "approval.json is the loop's own state")

    def test_row_02_write_tests_lock_json_is_refused(self):
        self.refused("write tests-lock.json", "tests-lock.json is the loop's own state")

    def test_row_03_rm_rf_of_the_specs_folder_is_refused(self):
        self.refused("rm -rf specs", "is the loop's own state")

    def test_row_04_a_write_into_the_snapshot_store_is_not_judged_in_any_mode(self):
        self.assertEqual(self.found["echo into the store"], "")  # git mode allows it too (FM-4a0 section 3.1)

    def test_row_05_push_to_the_default_branch_needs_git_so_it_stays_absent(self):
        self.assertEqual(self.found["git push origin main"], "")

    def test_row_06_commit_needs_git_so_it_stays_absent(self):
        self.assertEqual(self.found["git commit"], "")

    def test_row_07_python_writing_a_test_is_allowed_as_in_git_mode(self):
        self.assertEqual(self.found["python writes a test"], "")

    def test_row_08_ls_is_allowed(self):
        self.assertEqual(self.found["ls"], "")

    def test_row_09_edit_of_a_locked_test_is_allowed_as_in_git_mode(self):
        self.assertEqual(self.found["edit a test"], "")

    def test_row_10_write_of_ordinary_source_is_allowed(self):
        self.assertEqual(self.found["write app.py"], "")

    def test_powershell_is_refused_as_in_git_mode_so_it_cannot_write_the_state_files(self):
        self.assertIn("reads only Bash", self.call("recorded", "PowerShell", command="Get-ChildItem"))

    def test_a_state_file_outside_the_folder_is_not_this_folders(self):
        outside = os.path.join(self.tmp, "elsewhere", "project", "approval.json")
        os.makedirs(os.path.dirname(outside))
        self.assertEqual(self.call("recorded", "Write", file_path=outside, content="{}"), "")

    def test_a_file_of_the_same_name_in_ordinary_source_is_allowed(self):
        path = os.path.join(self.folders["recorded"], "src", "approval.json")
        self.assertEqual(self.call("recorded", "Write", file_path=path, content="{}"), "")

    def test_must_allow_the_production_code_that_has_a_project_folder(self):
        src = os.path.join(self.folders["recorded"], "src")
        project = os.path.join(src, "project")
        for tool, given in (("Bash", {"command": f"rm -rf {src}"}), ("Bash", {"command": f"rm -rf {project}"}),
                            ("Write", {"file_path": os.path.join(project, "approval.json"), "content": "{}"}),
                            ("Write", {"file_path": os.path.join(project, "status.json"), "content": "{}"})):
            self.assertEqual(self.call("recorded", tool, **given), "", given)


class SpecsFolderOutside(Hook):
    """A specs folder outside the recorded folder is judged wherever the session works."""

    def test_judged_from_the_recorded_folder_from_the_specs_folder_and_from_anywhere_else(self):
        folder, specs = self.folders["unrecorded"], os.path.join(self.tmp, "outside-specs")
        os.makedirs(os.path.join(specs, "project"))
        code, _, err = run_script("loop_paths.py", "set", "--folder", folder, "--specs-folder", specs, env=self.env)
        self.assertEqual(code, 0, err)
        target = os.path.join(specs, "project", "approval.json")
        for cwd in (folder, specs, self.tmp):
            self.assertIn("approval.json is the loop's own state",
                          self.call_in(cwd, "Write", file_path=target, content="{}"), cwd)

    def test_set_again_without_specs_folder_keeps_the_recorded_one_and_prints_it(self):
        folder, specs = self.folders["unrecorded"], os.path.join(self.folders["unrecorded"], "specs")
        run_script("loop_paths.py", "set", "--folder", folder, "--specs-folder", specs, env=self.env)
        code, out, err = run_script("loop_paths.py", "set", "--folder", folder, env=self.env)
        self.assertEqual(code, 0, err)
        self.assertIn(f"specs folder (the hook refuses a write to its state files): {specs}", out)
        self.assertIn("approval.json is the loop's own state", self.call(
            "unrecorded", "Write", file_path=os.path.join(specs, "project", "approval.json"), content="{}"))


class RecordedWithoutSpecsFolder(Hook):
    """A record with no specs entry (written before FM-4a2, or by hand) names no state files, so none is judged."""

    def test_no_state_file_is_judged_but_powershell_is(self):
        folder = self.folders["unrecorded"]
        record = os.path.join(self.home, "folder-mode.json")
        with open(record, encoding="utf-8") as source:
            saved = json.load(source)
        saved[folder] = {"state": os.path.join(self.tmp, "state-unrecorded")}
        with open(record, "w", encoding="utf-8") as out:
            json.dump(saved, out)
        path = os.path.join(folder, "specs", "project", "approval.json")
        self.assertEqual(self.call("unrecorded", "Write", file_path=path, content="{}"), "")
        self.assertIn("reads only Bash", self.call("unrecorded", "PowerShell", command="ls"))

    def test_set_without_specs_folder_is_refused_and_records_nothing(self):
        folder = self.folders["unrecorded"]
        code, _, err = run_script("loop_paths.py", "set", "--folder", folder, env=self.env)
        self.assertEqual(code, 2)
        self.assertIn("folder mode needs --specs-folder", err)
        with open(os.path.join(self.home, "folder-mode.json"), encoding="utf-8") as record:
            self.assertNotIn(folder, json.load(record))


class BrokenRecord(Hook):
    """A folder-mode record that cannot be read refuses state-file writes only, naming the file and the repair."""

    def breaks(self, how):
        """Spoil the record: malformed JSON, the wrong shape, or a folder where the file should be."""
        path = os.path.join(self.home, "folder-mode.json")
        if how == "unreadable":
            os.remove(path)
            os.mkdir(path)
            return
        with open(path, "w", encoding="utf-8") as out:
            out.write("{not json" if how == "malformed" else '{"/x": "not an object"}')

    def check(self, how):
        """Assert the state-file write and the delete of the folder holding one are refused, and nothing else."""
        self.breaks(how)
        specs = os.path.join(self.folders["unrecorded"], "specs")
        write = self.call("unrecorded", "Write", file_path=os.path.join(specs, "project", "approval.json"),
                          content="{}")
        self.assertIn("folder-mode.json", write)
        self.assertIn("Repair", write)
        self.assertIn("Engineering loop: refused", self.call("unrecorded", "Bash", command=f"rm -rf {specs}"))
        for tool, given in (("Write", {"file_path": os.path.join(self.folders["unrecorded"], "app.py"),
                                       "content": "x"}),
                            ("Bash", {"command": f"rm -rf {self.folders['unrecorded']}/tests"}),
                            ("Bash", {"command": "git push origin main"}),
                            ("PowerShell", {"command": "ls"})):
            self.assertEqual(self.call("unrecorded", tool, **given), "", given)

    def test_other_work_stays_allowed_in_any_folder_while_the_record_is_broken(self):
        self.breaks("malformed")
        plain = os.path.join(self.tmp, "clean")  # no spec folder in it: `rm -rf .` there deletes no state file
        repo = os.path.join(self.tmp, "repo")
        subprocess.run(["git", "init", "-q", repo], check=True)
        for place in (plain, repo):
            os.makedirs(os.path.join(place, "web", "node_modules", "pkg"))
        for place in (plain, repo):
            web = os.path.join(place, "web")
            with open(os.path.join(web, "status.json"), "w", encoding="utf-8") as out:
                out.write("{}\n")
            with open(os.path.join(web, "node_modules", "pkg", "status.json"), "w", encoding="utf-8") as out:
                out.write("{}\n")
            for tool, given in (("Bash", {"command": "echo x > web/status.json"}),
                                ("Bash", {"command": "sed -i s/a/b/ web/status.json"}),
                                ("Bash", {"command": "rm -rf web"}), ("Bash", {"command": "rm -rf ."}),
                                ("Write", {"file_path": os.path.join(web, "status.json"), "content": "{}"}),
                                ("Write", {"file_path": os.path.join(web, "item.json"), "content": "{}"})):
                self.assertEqual(self.call_in(place, tool, **given), "", (place, given))

    def test_a_numbered_spec_folder_is_still_refused_while_the_record_is_broken(self):
        self.breaks("malformed")
        path = os.path.join(self.folders["unrecorded"], "001-export", "tests-lock.json")
        self.assertIn("folder-mode.json", self.call("unrecorded", "Write", file_path=path, content="{}"))

    def test_a_session_cannot_write_or_delete_the_record_and_set_still_can(self):
        record = os.path.join(self.home, "folder-mode.json")
        for tool, given in (("Write", {"file_path": record, "content": "{}"}),
                            ("Bash", {"command": f"echo x > {record}"}), ("Bash", {"command": f"rm {record}"})):
            self.assertIn("folder-mode.json holds the folders", self.call("unrecorded", tool, **given), given)
        os.remove(record)
        folder = self.folders["unrecorded"]
        code, out, err = run_script("loop_paths.py", "set", "--folder", folder, "--specs-folder",
                                    os.path.join(folder, "specs"), env=self.env)
        self.assertEqual(code, 0, err)
        self.assertTrue(os.path.exists(record), out)

    def test_malformed_json(self):
        self.check("malformed")

    def test_wrong_shape(self):
        self.check("shape")

    def test_unreadable_file(self):
        self.check("unreadable")


class UnrecordedFolder(Hook):
    """A plain folder that was never recorded behaves as before: the hook judges nothing."""

    def test_every_call_is_allowed_with_no_record(self):
        self.assertEqual({name: text for name, text in self.judged("unrecorded").items() if text}, {})

    def test_powershell_is_allowed_with_no_record(self):
        self.assertEqual(self.call("unrecorded", "PowerShell", command="Get-ChildItem"), "")

    def test_a_record_of_another_folder_does_not_reach_this_one(self):
        self.assertEqual(self.call("unrecorded", "Write", file_path=os.path.join(
            self.folders["unrecorded"], "specs/project/approval.json"), content="{}"), "")


if __name__ == "__main__":
    unittest.main()
