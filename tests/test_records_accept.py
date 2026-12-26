"""The person's step that takes the notes as they are as the loop's copy, when its home cannot vouch for them."""
import json
import os
import shutil
import sys
import unittest

from helpers import SCRIPTS, bashed, person_only, rmtree, run_script, write
from test_records_steps import Steps
import test_project_unpark

sys.path.insert(0, SCRIPTS)
import person_step  # noqa: E402
import records_witness  # noqa: E402

SESSION = os.environ.get("CLAUDE_CODE_SESSION_ID", "s-1")
STEP = "records_accept.py accept-notes"


class Accept(Steps):
    """A project with a locked test, whose home then loses, ages or damages its copy."""

    def setUp(self):
        super().setUp()
        write(self.top, "spec.md", "# Spec top\n")
        code, out = self.lock()
        self.assertEqual(code, 0, out)
        self.home = self.env["ENGINEERING_LOOP_HOME"]
        self.copies = os.path.join(self.home, "witness")

    def words(self, repo=None):
        return ["accept-notes", "--repo", repo or self.repo]

    def allowed(self):
        """Allow the step at the app's permission prompt, as a person does; return the prompt's words."""
        script = bashed(os.path.join(SCRIPTS, "records_accept.py"))
        command = f'python3 "{script}" accept-notes --repo "{bashed(self.repo)}"'
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.repo, "session_id": SESSION,
                   "tool_use_id": "toolu_1", "permission_mode": "default", "tool_input": {"command": command}}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        said = json.loads(out)["hookSpecificOutput"]
        self.assertEqual("ask", said["permissionDecision"], out)
        return said["permissionDecisionReason"]

    def as_agent(self):
        env = {**self.env, **test_project_unpark.AGENT, person_step.SESSION_ENV: SESSION}
        code, out, err = run_script("records_accept.py", *self.words(bashed(self.repo)), env=env, cwd=self.repo)
        return code, out + err

    def take(self):
        self.allowed()
        return self.as_agent()

    def verify(self):
        return self.loop("check_tests_locked.py", "verify-lock", self.top)

    def lose(self):
        rmtree(self.copies)

    def test_a_lost_copy_names_the_step_and_nothing_else(self):
        self.lose()
        code, out = self.verify()
        self.assertEqual(code, 2, out)
        self.assertIn(STEP, out)
        self.assertNotIn("takes them away", out)

    def test_the_step_ends_a_stop_for_a_lost_copy_when_nothing_else_is_left_to_take(self):
        self.lose()
        os.remove(os.path.join(self.top, "tests-lock.json"))
        code, out = self.verify()  # the notes still name the copy that is gone
        self.assertEqual(code, 2, out)
        self.assertIn(STEP, out)
        code, out = self.take()
        self.assertEqual(code, 0, out)
        self.assertNotIn("holds no copy", self.verify()[1])

    def test_an_approval_in_other_letters_is_asked_again_too(self):
        os.rename(self.approval(self.top, "Dev"), os.path.join(self.top, "Approval.JSON"))
        self.lose()
        self.assertIn("Approval.JSON: NOT confirmed", self.allowed())
        code, out = self.as_agent()
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(os.path.join(self.top, "Approval.JSON")))

    def test_an_agent_alone_is_refused_and_nothing_changes(self):
        self.lose()
        code, out = self.as_agent()
        self.assertEqual(code, 1, out)
        self.assertIn("for a person's own terminal", out)
        self.assertFalse(os.path.exists(os.path.join(self.copies, "0123456789abcdef" * 2, ".git")))

    def test_the_prompt_and_the_step_show_each_lock_and_take_the_notes(self):
        self.lose()
        asked = self.allowed()
        self.assertIn("tests-lock.json", asked)
        self.assertIn("T01", asked)
        code, out = self.as_agent()
        self.assertEqual(code, 0, out)
        self.assertIn("tests-lock.json: tasks T01 (tests/test_one.py)", out)
        self.assertEqual(self.verify()[0], 0)
        write(self.repo, "tests/test_one.py", "import unittest  # weaker\n")
        self.assertEqual(self.verify()[0], 1)

    def approval(self, folder, who):
        record = {"by": who, "at": "2026-01-02T03:04:05Z", "files": {"spec.md": "ab" * 32}}
        write(folder, "approval.json", json.dumps(record))
        return os.path.join(folder, "approval.json")

    def test_an_approval_nothing_in_the_home_confirms_is_shown_and_asked_again(self):
        path = self.approval(self.top, "Dev")
        self.lose()
        self.assertIn("approval.json: NOT confirmed", self.allowed())
        code, out = self.as_agent()
        self.assertEqual(code, 0, out)
        self.assertIn("approval.json: NOT confirmed by the loop's home; by Dev, 2026-01-02T03:04:05Z, for "
                      "spec.md abababab", out)
        self.assertIn("approve again", out)
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.verify()[0], 0)

    def test_an_approval_the_older_copy_holds_stays_and_the_other_comes_first(self):
        def approve(folder, who):
            path = os.path.join(folder, "approval.json")
            record = {"by": who, "at": "2026-01-02T03:04:05Z", "files": {"spec.md": "cd" * 32}}
            records_witness.write(self.home, path, json.dumps(record), "approve")
            return path

        held = approve(self.top, "Held")
        kept = os.path.join(self.home, "backup")
        shutil.copytree(self.copies, kept)
        later = approve(os.path.dirname(self.top), "Later")
        rmtree(self.copies)
        os.rename(kept, self.copies)
        code, out = self.take()
        self.assertEqual(code, 0, out)
        self.assertLess(out.index("by Later"), out.index("by Held"), out)
        self.assertIn("top/approval.json: confirmed by the loop's home; by Held", out)
        self.assertTrue(os.path.exists(held))
        self.assertFalse(os.path.exists(later))

    def test_a_good_copy_is_not_replaced(self):
        true = self.held()
        write(self.top, "tests-lock.json", "{\"changes\": [], \"tasks\": {}}\n")
        code, out = self.take()
        self.assertEqual(code, 1, out)
        self.assertIn("nothing to take", out)
        self.assertEqual(self.verify()[0], 0)
        self.assertEqual(true, self.held())

    def test_an_older_copy_is_named_taken_over_and_kept(self):
        kept = os.path.join(self.home, "backup")
        shutil.copytree(self.copies, kept)
        write(self.repo, "tests/test_two.py", "import unittest\n")
        self.assertEqual(self.lock("tests/test_two.py", "T02")[0], 0)
        rmtree(self.copies)
        os.rename(kept, self.copies)
        code, out = self.verify()
        self.assertEqual(code, 2, out)
        self.assertIn(STEP, out)
        code, out = self.take()
        self.assertEqual(code, 0, out)
        self.assertIn("The old copy is kept in", out)
        code, out = self.verify()
        self.assertEqual(code, 0, out)
        self.assertNotIn("put back", out)
        self.assertEqual({"T01", "T02"}, set(self.held()["tasks"]))

    def test_a_damaged_copy_is_named_and_taken_over(self):
        rmtree(os.path.join(self.copies, "0123456789abcdef" * 2, ".git", "objects"))
        code, out = self.verify()
        self.assertEqual(code, 2, out)
        self.assertIn(STEP, out)
        code, out = self.take()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.verify()[0], 0)

    def test_a_log_line_that_is_no_event_is_dropped_by_the_step_and_needs_no_edit(self):
        log = os.path.join(self.top, ".run", "run-log.jsonl")
        record = ("collect_run_summary.py", "record", self.top, "stage", "--stage", "ship")
        self.lose()
        write(self.top, ".run/run-log.jsonl", "not an event\n"
              + "{\"kind\": \"stage\", \"stage\": \"ship\", \"time\": \"2026-01-01T00:00:00Z\"}\n")
        self.assertEqual(self.take()[0], 0)
        with open(log, encoding="utf-8") as handle:
            self.assertNotIn("not an event", handle.read())
        code, out = self.loop(*record)
        self.assertEqual(code, 0, out)

    def test_a_log_line_in_a_good_copy_is_dropped_and_the_stop_names_the_step(self):
        log = os.path.join(self.top, ".run", "run-log.jsonl")
        records_witness.write(self.home, log, "not an event\n{\"kind\": \"stage\", \"stage\": \"ship\", "
                                 "\"time\": \"2026-01-01T00:00:00Z\"}\n", "the log")
        code, out = self.loop("collect_run_summary.py", "write", self.top)
        self.assertEqual(code, 2, out)
        self.assertIn("line 1 is not an event", out)
        self.assertIn(STEP, out)
        code, out = self.loop("collect_run_summary.py", "repair", self.top)
        self.assertEqual(code, 1, out)
        self.assertIn(STEP, out)
        self.assertNotIn("edits the file", out)
        code, out = self.take()
        self.assertEqual(code, 0, out)
        self.assertIn("1 line", out)
        code, out = self.loop("collect_run_summary.py", "repair", self.top)
        self.assertEqual(code, 0, out)
        self.assertNotIn("put back", out)

    def test_a_home_that_cannot_be_written_is_said_in_words(self):
        rmtree(self.copies)
        write(self.home, "witness", "a file stands where the folder goes\n")
        self.git("checkout", "-q", "-b", "loop/top")
        for words in (("loop_features.py", "list"), ("check_tests_locked.py", "verify-lock", self.top),
                      ("loop_gate.py", "check", "commit"),
                      ("collect_run_summary.py", "record", self.top, "stage", "--stage", "ship")):
            code, out = self.loop(*words)
            self.assertEqual(code, 2, (words, out))
            self.assertIn("can't be written", out, words)
            self.assertIn("Make that folder writable", out, words)
            self.assertNotIn("Traceback", out, words)
            self.assertNotIn(STEP, out, words)

    @person_only
    def test_a_person_at_their_own_terminal_needs_no_prompt(self):
        self.lose()
        code, out = self.loop("records_accept.py", *self.words())
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
