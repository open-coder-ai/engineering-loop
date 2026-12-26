"""The steps that read or write a tests lock, an approval or a reservation, with the records inside the project: each
looks first, and what it writes is in the copy of the loop's home before it is in the folder."""
import json
import os
import re
import subprocess
import unittest

import records_known
from helpers import SH, TEST_HOME, bashed, run_script, write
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

    def loop(self, name, *words):
        """Run a script of the loop in the project; return (exit code, what it printed)."""
        code, out, err = run_script(name, *words, env=self.env, cwd=self.repo)
        return code, out + err

    def lock(self, name="tests/test_one.py", task="T01"):
        """Lock a test as a pin, which needs no red run."""
        return self.loop("check_tests_locked.py", "lock", self.top, "--task", task, "--also", name, "--pin", name)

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
        code, out = self.loop("check_tests_locked.py", "verify-lock", self.top)
        self.assertEqual(code, 0, out)
        self.assertIn("were put back: ", out)
        self.assertIn("tests-lock.json (changed)", out)
        self.assertEqual(true, self.held())
        self.assertNotIn("put back", self.loop("check_tests_locked.py", "verify-lock", self.top)[1])

    def test_a_lock_that_is_gone_still_holds_its_tests(self):
        self.assertEqual(self.lock()[0], 0)
        os.remove(os.path.join(self.top, "tests-lock.json"))
        write(self.repo, "tests/test_one.py", "import unittest  # weaker\n")
        code, out = self.loop("check_tests_locked.py", "verify-lock", self.top)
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
        code, out = self.loop("check_tests_locked.py", "verify-lock", self.top)
        self.assertEqual(code, 2, out)
        self.assertIn("holds no copy of the notes", out)
        self.assertNotIn("Traceback", out)


class Logs(Steps):
    """The run log, and what is read from it."""

    def record(self, *words):
        return self.loop("collect_run_summary.py", "record", self.top, *words)

    def log(self):
        with open(os.path.join(self.top, ".run", "run-log.jsonl"), encoding="utf-8") as handle:
            return [json.loads(line) for line in handle]

    def full(self):
        """Make the feature a full run's: a spec, a lock and two events."""
        write(self.top, "spec.md", "# Spec top\n")
        self.assertEqual(self.lock()[0], 0)
        for words in (("lead", "--model", "opus"), ("stage", "--stage", "ship")):
            code, out = self.record(*words)
            self.assertEqual(code, 0, out)

    def test_a_changed_log_is_put_back_before_it_is_counted_and_added_to(self):
        self.full()
        for lay in ("{\"kind\": \"lead\", \"model\": \"other\"}\n", ""):
            with self.subTest(lay=lay):
                before = self.log()
                write(self.top, ".run/run-log.jsonl", lay)
                code, out = self.record("stage", "--stage", "ship")
                self.assertEqual(code, 0, out)
                self.assertIn("run-log.jsonl (changed)", out)
                self.assertEqual(before, self.log()[:-1])

    def test_a_deleted_run_folder_brings_its_log_back(self):
        self.full()
        before = self.log()
        self.assertEqual(self.loose(f"rm -r '{self.top}/.run'"), 0)
        code, out = self.loop("collect_run_summary.py", "budget", self.top, "--runs", "80")
        self.assertIn("run-log.jsonl (gone)", out)
        self.assertEqual(before, self.log())

    def loose(self, line):
        """Run a line past the gate, as a script or a person's own terminal does."""
        return subprocess.run([SH, "-c", line], cwd=self.repo, check=False).returncode

    def test_a_small_run_starts_no_copy_and_its_log_stops_no_full_one(self):
        code, out = self.record("lead", "--model", "opus")
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "witness")))
        small, self.top = self.top, os.path.join(self.project, "single", "full")
        write(self.top, "feature.md", "# Feature: full\n")
        code, out = self.lock()
        self.assertEqual(code, 0, out)
        self.assertTrue(os.path.exists(os.path.join(self.env["ENGINEERING_LOOP_HOME"], "witness")))
        self.top = small
        write(self.top, ".run/run-log.jsonl", "")
        self.assertIn("run-log.jsonl (changed)", self.record("lead", "--model", "opus")[1])
        self.assertEqual(2, len(self.log()))

    def test_the_agent_hook_says_what_was_put_back(self):
        self.full()
        write(self.top, ".run/run-log.jsonl", "{\"kind\": \"swept\"}\n")
        call = {"tool_name": "Agent", "tool_use_id": "toolu_1", "tool_input": {
            "subagent_type": "engineering-loop:planner-agent", "description": "plan", "model": "opus",
            "prompt": f"Do your job.\nRUN-LOG: spec={bashed(self.top)} stage=plan agent=planner-agent"}}
        said = self.hook("run_log_hook.py", call, "pre")
        self.assertIn("started", said)
        self.assertIn("run-log.jsonl (changed)", said)
        self.assertEqual(["lead", "stage", "start"], [event["kind"] for event in self.log()])

    def test_a_kept_log_is_the_program_s_and_the_run_folder_goes_for_good(self):
        self.full()
        code, out = self.loop("keep_run_log.py", self.top)
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.top, "run-log.jsonl"), encoding="utf-8") as handle:
            kept = handle.read()
        write(self.top, "run-log.jsonl", "")
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "an empty log", repo=self.specs)
        code, out = self.loop("keep_run_log.py", self.top, "--remove-run")
        self.assertIn("run-log.jsonl (changed)", out)
        self.assertNotEqual(code, 0, out)  # the true log is not the one that was committed
        self.git("add", "-A", repo=self.specs)
        self.git("commit", "-q", "-m", "the kept log", repo=self.specs)
        code, out = self.loop("keep_run_log.py", self.top, "--remove-run")
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.top, "run-log.jsonl"), encoding="utf-8") as handle:
            self.assertEqual(kept, handle.read())
        self.assertNotIn("put back", self.loop("check_tests_locked.py", "verify-lock", self.top)[1])
        self.assertFalse(os.path.exists(os.path.join(self.top, ".run")))


class Gate(Steps):
    """The gate, which reads the lock itself when it judges a commit, a push or a pull request."""

    def setUp(self):
        super().setUp()
        self.assertEqual(self.lock()[0], 0)
        self.git("checkout", "-q", "-b", "loop/top")
        write(self.repo, "tests/test_one.py", "import unittest  # weaker\n")
        self.git("add", "-A")

    def test_a_commit_is_judged_by_a_lock_that_was_deleted(self):
        for judged in (lambda: self.gate('git commit -m "feat: x"'), lambda: self.loop("loop_gate.py", "check", "commit")[1]):
            os.remove(os.path.join(self.top, "tests-lock.json"))
            said = judged()
            self.assertIn("tests locked: tests/test_one.py", said)
            self.assertTrue(os.path.isfile(os.path.join(self.top, "tests-lock.json")))

    def test_what_the_hook_put_back_is_said_by_the_next_step_once(self):
        os.remove(os.path.join(self.top, "tests-lock.json"))
        self.gate('git commit -m "feat: x"')
        said = [self.loop("check_tests_locked.py", "verify-lock", self.top)[1] for _ in range(2)]
        self.assertIn("tests-lock.json (gone)", said[0])
        self.assertNotIn("put back", said[1])

    def test_a_copy_that_cannot_vouch_is_a_refusal_with_a_way_on(self):
        copies = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "witness")
        os.rename(copies, copies + "-away")
        code, out = self.loop("loop_gate.py", "check", "commit")
        self.assertNotEqual(code, 0, out)
        for said in (self.gate('git commit -m "feat: x"'), out):
            self.assertIn("holds no copy of the notes", said)
            self.assertIn("A person reads them and then runs: ", said)
            self.assertIn("records_accept.py accept-notes --repo", said)
            self.assertNotIn("Traceback", said)

    def test_another_command_is_not_looked_at_for(self):
        os.remove(os.path.join(self.top, "tests-lock.json"))
        self.assertNotIn('"deny"', self.gate("ls"))
        self.assertFalse(os.path.exists(os.path.join(self.top, "tests-lock.json")))


class NoHome(LeanWalk):
    """`check pr` as CI runs it: the specs repo is named in the environment, and there is no loop home."""

    def test_check_pr_says_the_same_and_makes_no_home(self):
        top = os.path.join(self.project, "single", "top")
        write(self.project, ".layout", "specs-layout: 2\n")
        write(self.project, "single/split.md", "kind: single\n")
        write(top, "feature.md", "# Feature: top\n")
        write(top, "spec.md", "# Spec top\n")
        write(top, "tests-lock.json", json.dumps({"changes": [], "tasks": {"T01": {"files": {
            "tests/test_old.py": "0" * 64}}}}))
        self.git("checkout", "-q", "-b", "loop/top")
        write(self.repo, "slug.py", "def slugify(text):\n    return text.lower()\n")
        self.commit("feat: lower")
        said = [run_script("loop_gate.py", "check", "pr", env=env, cwd=self.repo) for env in (
            self.env, {name: value for name, value in self.env.items() if name != "ENGINEERING_LOOP_HOME"})]
        self.assertEqual(said[0], said[1])
        self.assertEqual(said[1][0], 1, said[1])
        whole = said[1][1] + said[1][2]
        self.assertIn("tests locked: tests/test_old.py", whole)
        for word in ("Traceback", "loop's home", "put back"):
            self.assertNotIn(word, whole)
        self.assertFalse(os.path.exists(os.path.join(TEST_HOME, ".engineering-loop", "witness")))


class Reservations(Steps):
    """The features of the full path, and an old project's folder beside it."""

    def test_a_folder_beside_the_project_gets_no_copy(self):
        home = self.env["ENGINEERING_LOOP_HOME"]
        beside = self.repo + "-specs"
        self.assertFalse(os.path.exists(beside))
        code, out = self.loop("loop_paths.py", "set", "--init", "--specs", beside)
        self.addCleanup(os.rename, beside, os.path.join(home, "beside"))
        self.assertEqual(code, 0, out)
        for words in (("split", "add", "--single"), ("add", "--name", "slug-words", "--split", "single")):
            code, out = self.loop("loop_features.py", *words)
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
        code, out = self.loop("check_backlog.py", "verify-approval", self.top)
        self.assertEqual(code, 1, out)
        self.assertIn("approval.json (not written by the loop)", out)
        self.assertIn("has not been approved", out)


if __name__ == "__main__":
    unittest.main()
