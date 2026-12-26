"""The steps that read or write a tests lock, an approval or a reservation, with the records inside the project: each
looks first, and what it writes is in the copy of the loop's home before it is in the folder."""
import json
import os
import re
import unittest

import records_known
from helpers import run_script, write
from lean_walk import LeanWalk


class Steps(LeanWalk):
    """A project whose records folder is inside, and one feature with a spec."""

    def specs_repo(self):
        """Make the records repository inside the project."""
        return records_known.make(self)

    def setUp(self):
        super().setUp()
        del self.env["ENGINEERING_LOOP_SPECS"]
        records_known.known(self.env["ENGINEERING_LOOP_HOME"], self.repo, os.path.basename(self.project))
        for role in ("AUTHOR", "COMMITTER"):  # a records folder made here has no name of its own
            self.env.update({f"GIT_{role}_NAME": "Pat", f"GIT_{role}_EMAIL": "test@example.com"})
        self.top = os.path.join(self.project, "single", "top")
        write(self.project, ".layout", "specs-layout: 2\n")
        write(self.project, "single/split.md", "kind: single\n")
        write(self.top, "feature.md", "# Feature: top\n")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "a feature", repo=self.specs)
        write(self.repo, "tests/test_one.py", "import unittest\n")
        self.commit("a test")

    def script(self, name, *words):
        """Run a script of the loop in the project; return (exit code, what it printed)."""
        code, out, err = run_script(name, *words, env=self.env, cwd=self.repo)
        return code, out + err

    def lock(self, name="tests/test_one.py", task="T01"):
        """Lock a test as a pin, which needs no red run."""
        return self.script("check_tests_locked.py", "lock", self.top, "--task", task, "--also", name, "--pin", name)

    def held(self):
        with open(os.path.join(self.top, "tests-lock.json"), encoding="utf-8") as handle:
            return json.load(handle)


class Locks(Steps):
    """The tests lock."""

    def test_a_changed_lock_is_put_back_before_it_is_checked(self):
        self.assertEqual(self.lock()[0], 0)
        true = self.held()
        text = re.sub(r"[0-9a-f]{64}", "0" * 64, json.dumps(true))
        write(self.top, "tests-lock.json", text)
        code, out = self.script("check_tests_locked.py", "verify-lock", self.top)
        self.assertEqual(code, 0, out)
        self.assertIn("were put back: ", out)
        self.assertIn("tests-lock.json (changed)", out)
        self.assertEqual(true, self.held())
        self.assertNotIn("put back", self.script("check_tests_locked.py", "verify-lock", self.top)[1])

    def test_a_lock_that_is_gone_still_holds_its_tests(self):
        self.assertEqual(self.lock()[0], 0)
        os.remove(os.path.join(self.top, "tests-lock.json"))
        write(self.repo, "tests/test_one.py", "import unittest  # weaker\n")
        code, out = self.script("check_tests_locked.py", "verify-lock", self.top)
        self.assertEqual(code, 1, out)
        self.assertIn("tests/test_one.py", out)

    def test_a_second_task_builds_on_the_true_lock(self):
        self.assertEqual(self.lock()[0], 0)
        write(self.repo, "tests/test_two.py", "import unittest\n")
        write(self.top, "tests-lock.json", "{\"changes\": [], \"tasks\": {}}\n")
        code, out = self.lock("tests/test_two.py", "T02")
        self.assertEqual(code, 0, out)
        self.assertEqual({"T01", "T02"}, set(self.held()["tasks"]))

    def test_without_the_copy_a_lock_is_not_believed(self):
        self.assertEqual(self.lock()[0], 0)
        copies = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "witness")
        os.rename(copies, copies + "-away")
        code, out = self.script("check_tests_locked.py", "verify-lock", self.top)
        self.assertEqual(code, 2, out)
        self.assertIn("holds no copy of the notes", out)
        self.assertNotIn("Traceback", out)


class Reservations(Steps):
    """The features of the full path, and an old project's folder beside it."""

    def test_a_folder_beside_the_project_gets_no_copy(self):
        home = self.env["ENGINEERING_LOOP_HOME"]
        beside = self.repo + "-specs"
        self.assertFalse(os.path.exists(beside))
        code, out = self.script("loop_paths.py", "set", "--init", "--specs", beside)
        self.addCleanup(os.rename, beside, os.path.join(home, "beside"))
        self.assertEqual(code, 0, out)
        for words in (("split", "add", "--single"), ("add", "--name", "slug-words", "--split", "single")):
            code, out = self.script("loop_features.py", *words)
            self.assertEqual(code, 0, out)
        self.top = re.search(r"feature folder: (.+)", out).group(1).strip()
        self.assertTrue(os.path.realpath(self.top).startswith(os.path.realpath(beside)))
        self.assertEqual(self.lock()[0], 0)
        self.assertFalse(os.path.exists(os.path.join(home, "witness")))


class Approvals(Steps):
    """An approval nobody gave through the loop."""

    def test_an_approval_that_was_not_written_by_the_loop_is_none(self):
        self.assertEqual(self.lock()[0], 0)
        write(self.top, "approval.json", json.dumps({"feature": "top", "files": {}, "split_content": "0" * 64}))
        code, out = self.script("check_backlog.py", "verify-approval", self.top)
        self.assertEqual(code, 1, out)
        self.assertIn("approval.json (not written by the loop)", out)
        self.assertIn("has not been approved", out)


if __name__ == "__main__":
    unittest.main()
