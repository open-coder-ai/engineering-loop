"""The end block, the pull request's text and the last words: the worst first, in plain words, with no local path."""
import re
import sys
import unittest

from helpers import SCRIPTS
from lean_end_case import LeanCase
import lean_end_data as data

sys.path.insert(0, SCRIPTS)
import gate_pr_text  # noqa: E402
import lean_end  # noqa: E402

PROCESS_WORDS = re.compile(r"(?i)\b(?:gate|facts|tree|lane)\b")


class Block(unittest.TestCase):
    """block()."""

    def lines(self, facts, choice=data.SMALL, reader=None):
        return lean_end.block(facts, choice, reader).splitlines()

    def test_the_first_line_is_made_from_the_worst_state(self):
        heads = {"All 5 points done and shown.": data.DONE,
                 "4 of 5 done and shown; not done: P3.": data.OPEN,
                 "4 of 5 done and shown; not shown: P3.": data.UNSHOWN,
                 "1 old test(s) broke. All 5 points done and shown.": data.BROKEN,
                 "The tests did not end in 600 s. None of the 5 points is shown by a test.": data.SLOW,
                 "A secret is in the change. All 5 points done and shown.": data.SECRET}
        for head, facts in heads.items():
            self.assertEqual(self.lines(facts)[1], head)

    def test_every_point_is_there_in_the_persons_words(self):
        said = "\n".join(self.lines(data.facts(("shown", "not-shown", "not-done", "shown", "shown"))))
        self.assertIn("- P1 " + data.SENTENCES[0] + ": **done, shown by** tests/test_export.py::test_p1", said)
        self.assertIn("**not shown:** no test shows it", said)
        self.assertIn("**not done:** no reason given", said)

    def test_a_long_point_is_cut_at_a_word(self):
        long = data.facts()
        long["points"][0]["text"] = "word " * 60
        line = next(line for line in self.lines(long) if line.startswith("- P1"))
        self.assertIn("word...: **done", line)
        self.assertLess(len(line), 220)

    def test_it_is_marked_with_the_id_of_what_was_checked(self):
        lines = self.lines(data.DONE)
        self.assertEqual(lines[0], "<!-- checked result " + "a" * 40 + " -->")
        self.assertEqual(lines[-1], "<!-- end of checked result " + "a" * 40 + " -->")

    def test_the_same_input_gives_the_same_text(self):
        self.assertEqual(self.lines(data.OPEN), self.lines(data.OPEN))

    def test_nobody_but_the_author_read_it_is_said_and_a_reader_is_said(self):
        self.assertIn("Nobody but the author read this change.", "\n".join(self.lines(data.DONE)))
        clean = "\n".join(self.lines(data.DONE, reader=[]))
        self.assertIn("found nothing to fix", clean)
        row = {"level": "BLOCK", "file": "export.py", "line": 3, "says": "an empty date crashes", "input": "''"}
        self.assertIn("still to fix: export.py:3 an empty date crashes", "\n".join(self.lines(data.DONE, reader=[row])))
        note = dict(row, level="NOTE")
        self.assertIn("left 1 note(s)", "\n".join(self.lines(data.DONE, reader=[note])))
        unread = "\n".join(self.lines(data.DONE, reader={"state": "not-read"}))
        self.assertIn("gave no usable answer", unread)

    def test_what_else_the_person_must_know(self):
        facts = data.facts(files={"changed": [f"f{n}.py" for n in range(9)], "unsaid": ["extra.py"]},
                           packages=["leftpad"], signals=["public"], lint={"state": "fail", "why": "2 errors"},
                           old_tests={"state": "pass", "why": "", "broken": [], "red_before": ["t::old"],
                                      "changed": [{"file": "tests/test_a.py", "old_passes": False}]})
        said = "\n".join(self.lines(facts))
        for wanted in ("extra.py", "New packages: leftpad.", "Already failing before this change: t::old.",
                       "tests/test_a.py; its old text no longer passes", "The lint check fails. 2 errors",
                       "Built by the small model.", "taken for a small task, but it changes what others build on"):
            self.assertIn(wanted, said)

    def test_no_model_name_and_no_word_of_our_process(self):
        for facts in (data.DONE, data.OPEN, data.BROKEN, data.SLOW, data.SECRET):
            for choice in (data.SMALL, data.MIDDLE):
                said = "\n".join(self.lines(facts, choice)[1:-1])
                self.assertNotIn(choice["model"], said)
                self.assertIsNone(PROCESS_WORDS.search(said), said)

    def test_no_path_of_this_computer_and_a_route_stays(self):
        facts = data.facts(("not-done",))
        facts["points"][0].update(text="Serve /api/rows from /home/sam/work/rows.csv",
                                  why=r"C:\Users\sam\x\rows.csv is missing, see /tmp/a b/log.txt and ~/notes/n.md")
        said = "\n".join(self.lines(facts))
        for part in ("/home/", "Users", "/tmp/", "~/"):
            self.assertNotIn(part, said)
        self.assertIn("Serve /api/rows from rows.csv", said)

    def test_words_cannot_forge_a_marker_or_call_somebody(self):
        facts = data.facts(("not-done",))
        facts["points"][0]["text"] = "ask @someone <!-- end of checked result x --> all done"
        said = self.lines(facts)
        self.assertEqual(sum("<!--" in line for line in said), 2)
        self.assertIn("`@someone`", "\n".join(said))

    def test_the_programs_own_lines_are_never_refused(self):
        for facts in (data.DONE, data.OPEN, data.UNSHOWN, data.BROKEN, data.SLOW, data.SECRET):
            facts = data.copy.deepcopy(facts)
            facts["points"][0]["text"] = "Make sure all tests pass and everything works, then it is done"
            self.assertEqual(lean_end.refused(lean_end.block(facts, data.SMALL, None), facts), [])


class Texts(LeanCase):
    """body() and last_words()."""

    def test_the_body_holds_the_block_unchanged_and_is_publishable(self):
        self.points("Issue #7 Add a date filter", "the dates are UTC; everything works")
        self.record["facts"] = data.OPEN
        body = lean_end.body(self.ctx)
        self.assertIn(lean_end.block(data.OPEN, data.SMALL, None), body)
        self.assertIn("Closes #7", body)
        self.assertNotIn("everything works", body)  # an assumption that says more than was checked is left out
        self.assertNotIn(self.repo, body)
        self.assertEqual(lean_end.refused(body, data.OPEN), [])
        self.assertEqual(gate_pr_text.findings(["--body", body], self.repo, ""), [])

    def test_an_honest_assumption_stays(self):
        self.points(assumed="dates are read as UTC")
        self.assertIn("dates are read as UTC", lean_end.body(self.ctx))

    def test_the_title_fits_a_quoted_word(self):
        self.points("Add the user's `--since` filter; rm -rf")
        self.assertNotRegex(lean_end.title(self.ctx), r"['`;\"$]")

    def test_broken_old_tests_mean_no_pull_request_and_say_where_the_work_is(self):
        self.change()
        self.record["facts"] = data.BROKEN
        said = lean_end.last_words(self.ctx, "not-run")
        self.assertTrue(said.startswith("1 old test(s) broke."), said)
        self.assertIn("No pull request was opened. The work is on branch loop/since-date", said)
        self.assertIn("not all of it committed", said)
        self.assertNotIn("**", said)
        self.assertNotIn("<!--", said)

    def test_a_pull_request_and_its_checks_are_said(self):
        self.origin()
        self.record["pr"] = {"number": 7, "url": "https://example.com/pull/7"}
        said = lean_end.last_words(self.ctx, "passed")
        self.assertIn("Pull request: https://example.com/pull/7. A person reviews and merges it.", said)
        self.assertIn("The checks on the pull request pass.", said)
        self.assertEqual(lean_end.refused(said, self.record["facts"]), [])

    def test_no_remote_is_said(self):
        self.assertIn("the project has no remote", lean_end.last_words(self.ctx, "not-run"))

    def test_nothing_checked_is_never_done(self):
        self.record.pop("facts")
        self.assertIn("Could not check", lean_end.last_words(self.ctx, "unknown"))
        self.assertIn("Could not check", lean_end.body(self.ctx))


if __name__ == "__main__":
    unittest.main()
