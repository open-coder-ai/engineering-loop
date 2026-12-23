"""W3-30: ship keeps a finished run's log beside verify.md as a whitelisted projection, and deletes .run/ after it."""
import json
import os
import re
import shutil
import sys
import tempfile
import unittest

from guard_fixtures import GITHUB, GitCase
from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import keep_run_log  # noqa: E402

PLUGIN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins", "engineering-loop")


def read(*parts):
    """Return a skill file's text with line breaks and indentation folded to single spaces."""
    with open(os.path.join(PLUGIN, "skills", *parts), encoding="utf-8") as handle:
        return re.sub(r"\s+", " ", handle.read())


def kept_log_rule():
    """Return the run-log.md bullet that says how a finished run's log is kept."""
    return read("rules", "run-log-ship.md").split("**Kept log.**")[1]


class ShipText(unittest.TestCase):
    """Each sentence of ship step 7 that matters for safety fails a test when it is removed."""

    def setUp(self):
        """Read the ship skill and cut out its step 7."""
        self.ship = read("ship", "SKILL.md")
        self.step7 = self.ship.split("8. **End of the run**")[1].split("9. Report")[0]

    def test_step_one_no_longer_says_the_log_is_never_committed(self):
        self.assertNotIn("it is never committed", self.ship)
        self.assertIn("step 8 commits a copy of its log", self.ship.split("2. **Push**")[0])

    def test_the_script_runs_then_the_specs_repo_is_committed_then_run_is_deleted_then_push(self):
        call = self.step7.index("scripts/keep_run_log.py\" [spec-folder]")
        commit = self.step7.index("commit the specs repo with the kept log")
        delete = self.step7.index("delete `.run/` with `python")
        push = self.step7.index("and push")
        self.assertLess(call, commit)
        self.assertLess(commit, delete)
        self.assertLess(delete, push)

    def test_run_is_not_deleted_before_the_commit_in_any_wording(self):
        before_commit = self.step7.split("commit the specs repo with the kept log")[0]
        self.assertNotIn("delete `.run/`", before_commit)
        self.assertNotIn("rm -rf", self.step7)
        self.assertIn("--remove-run", self.step7)

    def test_the_push_comes_before_check_pr_and_the_push_command_is_named(self):
        ship = self.ship
        push = ship.index("2. **Push** the branch and set its upstream: `git push -u origin [branch]`")
        check = ship.index("3. **Pull request.** Only after the step 2 push has succeeded, run `python")
        self.assertLess(push, check)
        self.assertIn("check pr` refuses a branch with no upstream", ship)

    def test_ci_that_never_ran_is_reported_as_not_run_never_passing(self):
        step4 = self.ship.split("4. **Watch CI**")[1].split("**While the pull request is open**")[0]
        self.assertIn("When CI never ran (no workflow, a billing block, no check reported)", step4)
        self.assertIn("`CI: not run`, never passing or green", step4)

    def test_an_exit_2_commits_nothing_and_keeps_run(self):
        self.assertIn("if it exits 2 commit nothing, keep `.run/` and tell the person", self.step7)
        self.assertLess(self.step7.index("if it exits 2"), self.step7.index("commit the specs repo with the kept log"))

    def test_a_run_that_stopped_early_keeps_run_for_resume(self):
        self.assertIn("If the run stopped for any other reason, keep `.run/` on this machine so the run can resume here",
                      self.step7)

    def test_ship_points_at_the_rule_and_does_not_restate_the_fields_or_the_path(self):
        self.assertIn("(`run-log-ship.md`, Kept log)", self.step7)
        self.assertNotIn("run-log.jsonl", self.step7)
        for field in ("non_blocking", "tokens", "wrong_report"):
            self.assertNotIn(field, self.step7)


class Rule(unittest.TestCase):
    """The Kept log rule names the path, the exact kept fields and the stop, once."""

    def setUp(self):
        """Read the rule."""
        self.rule = kept_log_rule()

    def test_the_rule_is_stated_once_and_names_the_path_beside_verify_md(self):
        self.assertEqual(read("rules", "run-log-ship.md").count("**Kept log.**"), 1)
        self.assertEqual(read("rules", "run-log.md").count("**Kept log.**"), 0)
        self.assertIn("`[spec-folder]/run-log.jsonl` beside `verify.md`", self.rule)

    def test_it_is_a_projection_never_a_copy(self):
        self.assertIn("It is never a copy of `.run/run-log.jsonl`", self.rule)
        self.assertIn("`keep_run_log.py [spec-folder]`", self.rule)
        self.assertIn("Every other field (output, why, test, policy, where, paths, text) is dropped", self.rule)

    def test_an_unknown_agent_or_task_name_is_kept_as_other_never_written(self):
        self.assertIn("An agent or task name that is not a shipped one is kept as `other`, never written", self.rule)

    def test_a_negative_or_long_whole_number_is_dropped_not_refused(self):
        self.assertIn("is not a plain count (negative, or over 12 digits) is dropped from its record", self.rule)

    def test_the_kept_fields_listed_are_exactly_the_scripts(self):
        listed = re.findall(r"`([a-z_]+)`", self.rule.split("or `true`:")[1].split("Every other")[0])
        self.assertEqual(sorted(listed), sorted(keep_run_log.KEPT))

    def test_a_mismatch_stops_and_a_stopped_run_and_folder_mode_write_none(self):
        self.assertIn("Any other kept value that does not match exits 2 with one line and writes nothing; then keep `.run/`",
                      self.rule)
        self.assertIn("A run that stopped for any other reason keeps `.run/` and writes no projection", self.rule)
        self.assertIn("Folder mode has no ship step and keeps none", self.rule)

    def test_the_rules_skill_no_longer_says_working_files_are_never_committed(self):
        rules = read("rules", "references", "specs-repo.md")
        for text in (rules, read("rules", "SKILL.md"), read("rules", "references", "loop-rules.md")):
            self.assertNotIn("which are never committed", text)
            self.assertNotIn("Never committed: git-ignore it", text)
        self.assertIn("except the kept log", read("rules", "references", "loop-rules.md"))
        self.assertIn("and the kept log (`run-log-ship.md`)", rules)


class SampleLog(GitCase):
    """A log full of free text, kept and committed: the guard scan and a grep find nothing."""

    def test_a_kept_log_holds_no_secret_url_or_path_and_a_scan_of_its_commit_is_clean(self):
        spec = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(spec, ignore_errors=True))
        os.makedirs(os.path.join(spec, ".run"))
        free = {"output": GITHUB, "why": "post" + "gres://admin:pw@db.example/prod", "where": "/home/someone/x",
                "test": "/Users/me/p/tests/t.py::T", "path": "C:\\Users\\me\\a.py"}
        with open(os.path.join(spec, ".run", "run-log.jsonl"), "w", encoding="utf-8") as handle:
            for kind in ("red", "skip", "recheck"):
                handle.write(json.dumps({"kind": kind, "time": "2026-12-09T01:02:00Z", "stage": "build", **free}) + "\n")
        code, _, err = run_script("keep_run_log.py", spec)
        self.assertEqual(code, 0, err)
        with open(os.path.join(spec, "run-log.jsonl"), encoding="utf-8") as handle:
            kept = handle.read()
        self.assertIsNone(re.search(r"gh[pousr]_|://|/home/|/Users/|[A-Za-z]:\\\\|admin", kept), kept)
        base = self.git("rev-parse", "HEAD")
        head = self.commit({"specs/001-x/verify.md": "v\n", "specs/001-x/run-log.jsonl": kept}, "keep the log")
        code, out, _ = self.scan(base, head)
        self.assertEqual(code, 0, out)
        self.assertNotIn("credential-pattern", out)


if __name__ == "__main__":
    unittest.main()


class RemoveRun(GitCase):
    """keep_run_log.py --remove-run is how ship deletes .run/: the gate refuses a shell delete, a script is allowed."""

    def setUp(self):
        """Make a spec folder inside the repository with a run log to keep."""
        super().setUp()
        self.spec = os.path.join(self.repo, "001-x")
        os.makedirs(os.path.join(self.spec, ".run", "handoff"))
        with open(os.path.join(self.spec, ".run", "run-log.jsonl"), "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"kind": "stage", "time": "2026-12-09T01:02:00Z", "stage": "ship"}) + "\n")
        self.run_dir = os.path.join(self.spec, ".run")

    def test_the_run_folder_is_removed_once_the_kept_log_is_committed(self):
        self.assertEqual(run_script("keep_run_log.py", self.spec)[0], 0)
        self.git("add", "--", "001-x/run-log.jsonl")
        self.git("commit", "-q", "-m", "keep the log")
        code, out, err = run_script("keep_run_log.py", self.spec, "--remove-run")
        self.assertEqual(code, 0, err)
        self.assertIn("removed:", out)
        self.assertFalse(os.path.exists(self.run_dir))
        self.assertTrue(os.path.isfile(os.path.join(self.spec, "run-log.jsonl")))

    def test_it_refuses_while_the_kept_log_is_not_committed_and_removes_nothing(self):
        self.assertEqual(run_script("keep_run_log.py", self.spec)[0], 0)
        code, _, err = run_script("keep_run_log.py", self.spec, "--remove-run")
        self.assertEqual(code, 2, err)
        self.assertIn("not committed", err)
        self.assertTrue(os.path.isdir(self.run_dir))

    def test_it_refuses_when_no_log_was_kept(self):
        code, _, err = run_script("keep_run_log.py", self.spec, "--remove-run")
        self.assertEqual(code, 2, err)
        self.assertTrue(os.path.isdir(self.run_dir))

    def test_it_refuses_a_changed_kept_log(self):
        self.assertEqual(run_script("keep_run_log.py", self.spec)[0], 0)
        self.git("add", "--", "001-x/run-log.jsonl")
        self.git("commit", "-q", "-m", "keep the log")
        with open(os.path.join(self.spec, "run-log.jsonl"), "a", encoding="utf-8") as handle:
            handle.write("\n")
        self.assertEqual(run_script("keep_run_log.py", self.spec, "--remove-run")[0], 2)
        self.assertTrue(os.path.isdir(self.run_dir))

    def test_it_stands_alone(self):
        self.assertEqual(run_script("keep_run_log.py", self.spec, "--remove-run", "--folder", self.repo)[0], 2)
        self.assertTrue(os.path.isdir(self.run_dir))
