"""A locked test that changes on a quick run: the printed lines take it to a commit the gate passes, with approval."""
import json
import os
import unittest

from helpers import write
from quick_walk import TEST_FILE, Walk, read

MORE = ("\n    def test_spaces(self):\n        self.assertEqual(slugify('A  b'), 'a-b')\n")


class ChangedLockedTest(Walk):
    """The builder gives a locked file one more test, after the code was written."""

    def changed(self):
        spec = self.approved()
        self.build(spec)
        write(self.repo, "tests/test_slug.py", TEST_FILE + MORE)
        return spec

    def lines(self, out):
        """Return the printed lines of the correction, in order: lock, specs commit, test commit."""
        found = [line.strip() for line in out.splitlines()]
        return [next(line for line in found if "check_tests_locked.py" in line and " record " in line),
                next(line for line in found if line.startswith("git -C ") and " commit " in line),
                next(line for line in found if line.startswith("git add -- tests/test_slug.py"))]

    def test_check_task_says_who_approves_and_prints_lines_that_record_and_commit_it(self):
        spec = self.changed()
        out = self.q("check-task", code=1)
        self.assertIn("LOCKED TEST CHANGED: tests/test_slug.py", out)
        self.assertNotIn("Send the same builder agent (SendMessage): Read", out)
        lock, specs, commit = self.lines(out)
        self.assertIn("--approved-by reviewer-agent", lock)
        self.agent(out, "reviewer-agent", "APPROVE\nThe new case is the same requirement.\n")
        for line in (lock.replace("[why]", "a second case of the same requirement"), specs, commit):
            self.run_line(line, line.split()[0])
        changes = json.loads(read(spec, "tests-lock.json"))["changes"]
        self.assertEqual([(one["file"], one["approved_by"]) for one in changes],
                         [("tests/test_slug.py", "reviewer-agent")])
        self.assertEqual(self.git("status", "--porcelain", "--", "tests-lock.json", repo=self.specs).strip(), "")
        self.assertEqual(self.git("diff", "HEAD", "--name-only", "--", "tests").strip(), "")
        self.code_files()
        self.assertIn("quick_build check: pass", self.q("check-task"))

    def rounds(self, spec):
        events = [json.loads(line) for line in read(spec, ".run", "run-log.jsonl").splitlines()]
        return sum(event["kind"] == "fix-round" for event in events)

    def test_with_no_finding_on_file_the_undoing_comes_first_and_counts_as_a_round(self):
        spec = self.changed()
        out = self.q("check-task", code=1)
        undo = out.index("Nobody asked for this change (no [behaviour] finding, no TEST DISPUTE)? Then it is not approved")
        self.assertIn("put tests/test_slug.py back as at HEAD", out)
        self.assertLess(undo, out.index("Only if it answers a [behaviour] finding or a TEST DISPUTE"))
        self.assertLess(undo, out.index("--approved-by"))
        self.assertNotIn("On file:", out)
        self.assertEqual(self.rounds(spec), 1)

    def test_a_behaviour_finding_on_file_is_named_and_its_change_is_no_round(self):
        spec = self.approved()
        self.build(spec)
        finding = "blocking: [behaviour] slug.py:2 two spaces give two hyphens (proven)\nfindings: 1 blocking, 0 non-blocking\n"
        self.agent(self.q("check-task"), "reviewer-agent", finding)
        self.q("review", code=1)
        self.q("review", "--fix", code=1)
        before = self.rounds(spec)
        write(self.repo, "tests/test_slug.py", TEST_FILE + MORE)
        out = self.q("check-task", code=1)
        self.assertIn("On file: findings-review.md: blocking: [behaviour] slug.py:2", out)
        self.assertLess(out.index("Nobody asked for this change"), out.index("--approved-by"))
        self.assertIn("[why] names the finding's file and row, or the dispute", out)
        self.assertEqual(self.rounds(spec), before)

    def test_red_prints_the_same_lines_for_a_new_test_in_a_locked_file(self):
        self.changed()
        write(self.repo, "slug.py", "def slugify(text):\n    return text.lower().replace(' ', '-')\n")
        out = self.q("red", "--test", "tests/test_slug.py::test_spaces")
        self.assertIn("red run recorded", out)
        self.assertIn("LOCKED TEST CHANGED", out)
        self.assertNotIn("Commit the tests alone", out)

    def test_a_removed_locked_test_is_the_persons(self):
        self.changed()
        os.remove(os.path.join(self.repo, "tests", "test_slug.py"))
        out = self.q("check-task", code=1)
        self.assertIn("stop and ask the person", out)
        self.assertNotIn("--approved-by", out)


class NamedFromTheDiff(Walk):
    """`red` with no --test finds the new tests, so the lead reads no diff for their names."""

    def test_red_finds_runs_and_records_the_new_tests(self):
        self.approved()
        out = self.q("build")
        self.assertIn("quick_step.py red   (or --test", out.replace('"', "").replace("'", ""))
        self.agent(out, "builder-agent", work=lambda _: write(self.repo, "tests/test_slug.py", TEST_FILE))
        out = self.q("red")
        self.assertIn("New tests in the diff: tests/test_slug.py::test_words", out)
        self.assertIn("red run recorded for tests/test_slug.py::test_words", out)

    def test_red_with_no_new_test_asks_for_names(self):
        self.approved()
        self.q("build")
        self.assertIn("no new test was found", self.q("red", code=2))


class Printed(Walk):
    """What a run prints and hands on, so that nobody types a look behind it."""

    def test_each_agent_hears_the_test_line_and_the_stages_print_what_was_read_behind_them(self):
        spec = self.approved()
        out = self.q("brief")
        self.assertIn("## Decisions", out)
        self.assertEqual(out.strip().splitlines()[-1], "brief: exit 0")
        self.build(spec)
        self.commit_reviewed()
        out = self.verified(spec)
        self.assertIn("verify.md as sealed:\n# Verify slug", out)
        self.assertEqual(out.strip().splitlines()[-1], "sealed: exit 0")
        for name in ("tests", "code", "review", "verify"):
            with self.subTest(name):
                said = read(spec, ".run", "prompts", f"{name}.md")
                self.assertIn("Run the tests with exactly this line: python3 -m unittest discover -s tests -t .", said)
                self.assertIn("Look with Read, Glob and Grep, not with ls, cat or git status.", said)


if __name__ == "__main__":
    unittest.main()
