"""Shipping a lean run: one printed step at a time, over a real repository and origin and a stand-in gh."""
import os
import shlex
import subprocess
import sys
import unittest

from helpers import SCRIPTS
from lean_end_case import LeanCase
import lean_end_data as data

sys.path.insert(0, SCRIPTS)
import lean_end  # noqa: E402
import lean_ship  # noqa: E402


class Ship(LeanCase):
    """step()."""

    def step(self):
        text, following = lean_ship.ship(self.ctx)
        self.following = following
        return text

    def do(self, out):
        return [line[4:] for line in out.splitlines() if line.startswith("DO: ")]

    def committed(self):
        self.origin()
        self.change()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "work")

    def pushed(self):
        self.committed()
        self.git("push", "-q", "origin", "loop/since-date")

    def opened(self):
        self.pushed()
        self.pull = {"number": 7, "url": "https://example.com/pull/7", "body": lean_end.body(self.ctx)}
        os.makedirs(os.path.join(self.repo, ".github"))

    def test_the_commit_line_names_the_files_of_the_change_and_runs(self):
        self.origin()
        self.change()
        line = self.do(self.step())[0]
        self.assertRegex(line, r"^git -C \S+ add -- export\.py tests/test_export\.py && git -C \S+ commit -s -m ")
        self.assertTrue(line.endswith(" -- export.py tests/test_export.py"), line)
        self.assertIn('next since-date', self.following.replace("'", ""))
        env = dict(os.environ, GIT_AUTHOR_NAME="T", GIT_AUTHOR_EMAIL="t@example.com", GIT_COMMITTER_NAME="T",
                   GIT_COMMITTER_EMAIL="t@example.com")
        for part in line.split(" && "):
            subprocess.run(shlex.split(part), cwd=self.repo, env=env, check=True, capture_output=True)
        self.assertIn("git push -u origin loop/since-date", self.step())

    def test_the_same_call_twice_prints_the_same(self):
        self.committed()
        self.assertEqual(self.step(), self.step())

    def test_a_moved_default_branch_is_merged_first(self):
        self.committed()
        other = self.git("commit-tree", "-p", self.ctx.base, "-m", "theirs", self.ctx.base + "^{tree}")
        self.git("push", "-q", "origin", f"{other}:refs/heads/main")
        self.assertEqual(self.do(self.step())[0], "git merge origin/main")

    def test_the_printed_line_hands_over_exactly_the_written_file(self):
        self.pushed()
        out = self.step()
        line = self.do(out)[0]
        words = shlex.split(line)
        self.assertEqual(words[:3], ["gh", "pr", "create"])
        path = words[words.index("--body-file") + 1]
        self.assertIn("on its own", out)
        self.assertNotIn("&&", line)
        with open(path, encoding="utf-8") as handle:
            written = handle.read()
        self.assertEqual(written, lean_end.body(self.ctx))
        with open(path, "a", encoding="utf-8") as handle:
            handle.write("## Checklist\n")
        self.step()
        with open(path, encoding="utf-8") as handle:
            self.assertIn("## Checklist", handle.read())

    def test_a_pull_request_that_exists_is_edited(self):
        self.pushed()
        self.pull = {"number": 9, "url": "u", "body": "older text"}
        self.assertTrue(self.do(self.step())[0].startswith("gh pr edit 9 --title "))

    def test_an_open_finding_of_the_reader_opens_no_pull_request(self):
        row = {"level": "BLOCK", "file": "export.py", "line": 3, "says": "an empty date crashes"}
        self.record["reader"] = {"state": "read", "rows": [row], "looks": 2, "why": "security", "tree": ""}
        self.pushed()
        out = self.step()
        self.assertEqual(self.following, "")
        self.assertIn("a second reader's finding is still open", out)
        self.assertNotIn("gh pr create", out)

    def test_an_issue_run_closes_its_issue(self):
        self.pushed()
        self.ctx.flags = {"issue": 12}
        self.points(request="")
        with open(os.path.join(self.run, "request.md"), "w", encoding="utf-8") as handle:
            handle.write("Issue #12\n\n# Filter the export by date\n\nbody\n")
        self.assertIn("Closes #12", lean_end.body(self.ctx))
        self.assertEqual(lean_end.title(self.ctx), "Filter the export by date")

    def test_a_secret_or_a_broken_old_test_opens_no_pull_request(self):
        for facts in (data.SECRET, data.BROKEN):
            self.record["facts"] = facts
            self.committed() if facts is data.SECRET else None
            out = self.step()
            self.assertEqual(self.following, "")
            self.assertIn("No pull request was opened", out)
            self.assertNotIn("gh pr create", out)
            self.assertNotIn("git push", out)

    def test_no_remote_ends_with_the_words_and_the_summary(self):
        self.change()
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "work")
        out = self.step()
        self.assertIn("the project has no remote", out)
        with open(os.path.join(self.spec, "run-summary.md"), encoding="utf-8") as handle:
            summary = handle.read()
        self.assertIn(lean_end.last_words(self.ctx, "not-run"), summary)
        self.assertIn("run summary", self.git("log", "-1", "--format=%s", repo=self.specs))
        self.assertEqual(self.step(), out)

    def test_checks_that_pass_end_the_run_with_the_words(self):
        self.opened()
        self.check_rows = ["pass", "skipping"]
        out = self.step()
        self.assertIn("The checks on the pull request pass.", out)
        self.assertEqual(self.following, "")
        self.assertEqual(self.record["pr"]["ci"], "passed")

    def test_running_checks_are_waited_for(self):
        self.opened()
        self.check_rows = ["pending", "pass"]
        self.assertIn("gh pr checks 7 --watch", self.step())

    def test_three_repairs_and_no_fourth(self):
        self.opened()
        self.check_rows = ["fail"]
        for number in (1, 2, 3):
            self.assertIn(f"repair {number} of 3", self.step())
            self.assertIn(f"repair {number} of 3", self.step())
            self.git("commit", "-q", "--allow-empty", "-m", f"fix {number}")
            self.git("push", "-q", "origin", "loop/since-date")
        self.assertIn("still fail", self.step())

    def test_no_check_reported_is_waited_for_then_said(self):
        self.opened()
        self.assertIn("No check has reported yet", self.step())
        self.record["pr"]["none"]["at"] -= 120
        self.assertIn("did not report", self.step())

    def test_no_ci_in_the_project_is_not_run(self):
        self.pushed()
        self.pull = {"number": 7, "url": "u", "body": lean_end.body(self.ctx)}
        self.assertIn("No checks ran", self.step())

    def test_gh_that_does_not_answer_ends_with_the_checked_result(self):
        self.pushed()
        self.gh_error = "HTTP 502"
        out = self.step()
        self.assertEqual(self.following, "")
        self.assertIn("Each point of the request:", out)
        self.assertIn("No pull request was opened, because gh answered with an error (HTTP 502)", out)
        self.assertNotIn("Could not check", out)

    def test_nothing_checked_cannot_ship(self):
        self.record.pop("facts")
        with self.assertRaises(lean_ship.CannotShip):
            lean_ship.ship(self.ctx)

    def test_it_prints_nothing_and_marks_the_run_over_only_at_the_end(self):
        self.opened()
        self.check_rows = ["pending"]
        self.assertEqual(self.printed(lean_ship.ship, self.ctx)[1], "")
        self.assertNotIn("over", self.record["pr"])
        self.check_rows = ["pass"]
        self.assertEqual(self.printed(lean_ship.ship, self.ctx)[1], "")
        self.assertEqual(self.record["pr"]["over"], self.record["facts"]["tree"])

    def test_a_step_is_short(self):
        self.pushed()
        out = self.step()
        self.assertLess(len(out) / 4, 220, out)


if __name__ == "__main__":
    unittest.main()
