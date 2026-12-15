"""save-findings tidies a reply it saves: a 'none:' line beside finding rows is dropped, and a missing count line is
computed and appended. A malformed row is still refused, and a valid reply is saved byte-identical."""
import json
import os
import tempfile
import unittest

from helpers import run_script, write

NO_LIMIT = "- Budget per run: [none] agent runs · [none] tokens\n"
ROWS = ("blocking: src/a.py:3 the loop never ends\n"
        "non-blocking: src/a.py:9 a name is misleading\n")


class SaveFindingsTidy(unittest.TestCase):
    """begin names one findings file; save-findings saves a reply to it, tidied or refused."""

    def setUp(self):
        """Create an empty spec folder and begin a build-stage reviewer that may save findings-review.md."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec_dir = os.path.join(folder.name, "001-export")
        os.makedirs(self.spec_dir)
        write(folder.name, "engineering-loop.md", NO_LIMIT)
        self.handoff = os.path.join(self.spec_dir, ".run", "handoff", "T01")
        self.target = os.path.join(self.handoff, "findings-review.md")
        code, out = self.script("begin", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                                "--findings-file", self.target)
        self.assertEqual(code, 0, out)

    def script(self, *args, stdin=None):
        """Run collect_run_summary.py on the spec folder; return (exit code, output)."""
        code, out, err = run_script("collect_run_summary.py", args[0], self.spec_dir, *args[1:], stdin=stdin)
        return code, out + err

    def save(self, reply):
        """Run save-findings on the file begin named with the reply on stdin; return (exit code, output)."""
        return self.script("save-findings", self.target, stdin=reply)

    def saved_text(self):
        """Return the text of the saved findings file."""
        with open(self.target, encoding="utf-8", newline="") as handle:
            return handle.read()

    def saved_end_record(self):
        """Return the last line of the run log, parsed."""
        with open(os.path.join(self.spec_dir, ".run", "run-log.jsonl"), encoding="utf-8") as handle:
            return json.loads([line for line in handle if line.strip()][-1])

    def test_rows_with_a_none_line_save_without_the_none_line(self):
        reply = ROWS + "none: the tests all assert.\nfindings: 1 blocking, 1 non-blocking\n"
        code, out = self.save(reply)
        self.assertEqual(code, 0, out)
        self.assertIn("save-findings: dropped 1 'none:' line(s) beside the finding rows", out)
        self.assertEqual(self.saved_text(), ROWS + "findings: 1 blocking, 1 non-blocking\n")
        self.assertIn("findings: 1 blocking, 1 non-blocking", out.strip().splitlines()[-1])

    def test_rows_with_no_count_line_save_with_the_count_computed_and_appended(self):
        code, out = self.save(ROWS + "non-blocking: src/b.py:1 no docstring\n")
        self.assertEqual(code, 0, out)
        self.assertIn("save-findings: no count line; appended findings: 1 blocking, 2 non-blocking", out)
        self.assertEqual(self.saved_text(), ROWS + "non-blocking: src/b.py:1 no docstring\n"
                         "findings: 1 blocking, 2 non-blocking\n")

    def test_rows_with_a_none_line_and_no_count_line_are_both_tidied(self):
        code, out = self.save("none: the style pack holds.\n" + ROWS)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.saved_text(), ROWS + "findings: 1 blocking, 1 non-blocking\n")

    def test_a_none_only_reply_with_no_count_line_is_saved_with_zero_counts(self):
        code, out = self.save("none: src/a.py does what task T01 says.\n")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.saved_text(), "none: src/a.py does what task T01 says.\n"
                         "findings: 0 blocking, 0 non-blocking\n")

    def test_a_malformed_row_is_refused_with_the_row_named_and_nothing_written(self):
        for reply in (ROWS + "non-blocking:\n",
                      ROWS + "none: fine.\nblocking: \n",
                      "blocking: src/a.py:3 the loop never ends\nSee the notes below.\n",
                      ROWS.replace("misleading", "misleading\n## Notes"),
                      "none: fine.\nblocking: src/a.py:3 x\nSee below.\nfindings: 1 blocking, 0 non-blocking\n"):
            with self.subTest(reply=reply):
                code, out = self.save(reply)
                self.assertEqual(code, 1, out)
                self.assertIn("is not a finding row", out)
                self.assertIn("nothing written", out)
                self.assertFalse(os.path.exists(self.target))

    def test_the_refused_row_is_named_by_its_text(self):
        code, out = self.save(ROWS + "non-blocking:\n")
        self.assertEqual(code, 1, out)
        self.assertIn("'non-blocking:'", out)
        code, out = self.save("blocking: src/a.py:3 x\nSee the notes below.\n")
        self.assertEqual(code, 1, out)
        self.assertIn("'See the notes below.'", out)

    def test_a_missing_count_line_does_not_hide_a_malformed_row_after_a_dropped_none_line(self):
        code, out = self.save("none: fine.\n" + ROWS + "Thanks.\n")
        self.assertEqual(code, 1, out)
        self.assertIn("line 3 is not a finding row", out)
        self.assertIn("'Thanks.'", out)
        self.assertIn("the line number above is in the reply after these changes", out)
        self.assertFalse(os.path.exists(self.target))

    def test_an_empty_reply_is_still_refused_and_no_count_is_invented(self):
        for reply in ("", "\n", "Thanks.\n", "planner: yes\n"):
            with self.subTest(reply=reply):
                code, out = self.save(reply)
                self.assertEqual(code, 1, out)
                self.assertIn("does not end with the line", out)
                self.assertFalse(os.path.exists(self.target))

    def test_a_none_line_that_names_a_blocking_finding_beside_rows_is_refused_not_dropped(self):
        code, out = self.save(ROWS + "none: no blocking issue here\nfindings: 1 blocking, 1 non-blocking\n")
        self.assertEqual(code, 1, out)
        self.assertIn("'none:' or 'counted:' line with the word 'blocking'", out)
        self.assertFalse(os.path.exists(self.target))

    def test_a_count_line_that_disagrees_with_the_rows_is_still_refused_not_recomputed(self):
        code, out = self.save(ROWS + "findings: 3 blocking, 1 non-blocking\n")
        self.assertEqual(code, 1, out)
        self.assertIn("has 1 blocking and 1 non-blocking row(s); its last line says 3 and 1", out)
        self.assertFalse(os.path.exists(self.target))

    def test_a_valid_reply_is_saved_byte_identical(self):
        cases = (
            (ROWS + "findings: 1 blocking, 1 non-blocking\n", "1 blocking, 1 non-blocking"),
            (ROWS + "planner: yes\nfindings: 1 blocking, 1 non-blocking\n", "1 blocking, 1 non-blocking"),
            (("none: what the diff gets right.\n\nnone: the tests all assert.\n\n"
              "findings: 0 blocking, 0 non-blocking\n"), "0 blocking, 0 non-blocking"),
            ("counted: 2 of 5 forms held\nfindings: 0 blocking, 0 non-blocking\n", "0 blocking, 0 non-blocking"),
            ("blocking: src/a.py:3 the loop spins on an empty queue\nfindings: 1 blocking, 0 non-blocking\n",
             "1 blocking, 0 non-blocking"),
            ("blocking: src/a.py:3 loop\r\nfindings: 1 blocking, 0 non-blocking\r\n", "1 blocking, 0 non-blocking"),
        )
        for reply, summary in cases:
            with self.subTest(reply=reply):
                code, out = self.save(reply)
                self.assertEqual(code, 0, out)
                self.assertEqual(out.strip().splitlines(), [f"save-findings: saved {self.target}: findings: {summary}"])
                with open(self.target, "rb") as handle:
                    self.assertEqual(handle.read(), (reply.rstrip() + "\n").encode("utf-8"))
                os.remove(self.target)

    def test_a_tidied_reply_still_passes_the_end_check_and_records_its_counts(self):
        self.assertEqual(self.save(ROWS + "non-blocking: src/b.py:1 no docstring\n")[0], 0)
        code, out = self.script("end", "--stage", "build", "--agent", "reviewer-agent", "--task", "T01",
                                "--findings-file", self.target)
        self.assertEqual(code, 0, out)
        end = self.saved_end_record()
        self.assertEqual((end["blocking"], end["non_blocking"]), (1, 2))


if __name__ == "__main__":
    unittest.main()
