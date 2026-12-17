"""VERIFY-FIX V1 to V5: a record that reads as passed to a program but not to a person is refused, and an honest one is not.

Each case is the review's reproduction (discovery 2026-12-17 review C-V); the last test of a group is the honest form.
"""
import os
import sys

from helpers import SCRIPTS, run_script, write
import test_verify_forged_record as forged
from test_verify_forged_record import MERGED, VERIFIED
from test_verify_record import R1, R2, TABLE

sys.path.insert(0, SCRIPTS)
import verify_record  # noqa: E402
import verify_record_table  # noqa: E402

FAIL_R1 = "| R1 | - | tests/test_export.py, csv | 1 failed | e | fail | broken |"


class RecordText(forged.ForgedRecord):
    """The text of verify.md: where the stamp is, what is hidden, and what a person would read."""

    def put(self, text):
        """Write verify.md with the given text."""
        write(self.spec, "verify.md", text)

    def put_sealed(self, text):
        """Write verify.md with the text, then run the loop's own seal on it (the seal binds the rows the loop reads)."""
        self.put(text)
        return run_script("verify_record.py", "seal", self.spec)[0]

    def sealed_lines(self):
        """Return the genuine record's lines after a seal."""
        self.write_record(self.stamp(), sealed=True)
        return self.record().split("\n")

    def both_accept(self):
        """Assert check and ci accept the record, plain and under --merge."""
        for extra in ((), ("--merge",)):
            self.assertEqual(self.check(*extra)[0], 0, (extra, self.check(*extra)))
            self.assertEqual(self.ci(*extra), (0, MERGED if extra else VERIFIED), extra)

    def test_v1_a_hidden_commit_stamp_above_the_real_one_is_refused(self):
        lines = self.sealed_lines()
        now = self.git("rev-parse", "HEAD")
        old = lines[2].replace(now, self.base)
        hidden = f"<!-- Commit verified: {now} · Spec: sha256 {'0' * 64} · Tests lock: sha256 none -->"
        self.put("\n".join([lines[0], "", hidden, "", old, *lines[3:]]))
        says = f"verified commit {self.base[:12]}, but the branch is now at {now[:12]}"
        self.refused_by_both(says, says)
        self.refused_by_both(says, says, "--merge")

    def test_v1_honest_prose_before_the_stamp_line_is_accepted(self):
        lines = self.sealed_lines()
        prose = "The verifier's note: Commit verified: abc was an earlier run, Spec: sha256 x, Tests lock: sha256 y."
        self.put("\n".join([lines[0], "", prose, "", *lines[2:]]))
        self.both_accept()

    def test_v2_a_passing_table_in_a_comment_does_not_stand_for_a_failing_visible_one(self):
        self.write_record(self.stamp(), sealed=False)
        for heading in ("## Every\u200b requirement", "## Every  requirement\u200b"):
            hidden = "<!--\n## Every requirement\n| ID | w | t | r | c | Result | Reason |\n| - | - | - | - | - | - | - |\n"
            hidden += f"{R1}\n{R2}\n\n-->\n\n"
            visible = TABLE.replace("## Every requirement", heading) + f"{FAIL_R1}\n{R2}\n"
            # a seal that reads no table is a refusal of its own; one that sealed the hidden rows must still be refused
            self.put_sealed("# Verify: Export\n\n" + self.stamp() + "\n" + hidden + visible)
            self.assertEqual(self.check("--merge")[0], 1, heading)
            self.assertEqual(self.ci("--merge")[0], 1, heading)

    def test_v2_a_comment_inside_an_honest_record_is_not_read_and_the_record_is_accepted(self):
        lines = self.sealed_lines()
        self.put("\n".join([*lines, "", "<!-- a note for the next reader: | R9 | - | x | y | z | fail | no | -->"]))
        self.both_accept()
        with_code = lines + ["", "```", "<!--", "```", "", "after the fence"]
        self.put("\n".join(with_code))
        self.assertEqual(verify_record_table.rows("\n".join(with_code)), verify_record_table.rows("\n".join(lines)))

    def test_v3_a_double_pipe_row_is_not_read_as_a_pass(self):
        self.write_record(self.stamp(), rows=(R1.replace("| R1", "|| R1", 1), R2), sealed=True)
        cells = [row[0] for row in verify_record_table.rows(self.record())]
        self.assertNotIn("R1", cells)
        self.assertEqual(self.check("--merge")[0], 1)
        self.assertEqual(self.ci("--merge")[0], 1)

    def test_v3_a_row_with_outer_pipes_or_without_them_is_read_whole(self):
        for row in (R1, R1.strip("|").strip(), R1 + " "):
            self.write_record(self.stamp(), rows=(row, R2), sealed=True)
            self.assertEqual([r[0] for r in verify_record_table.rows(self.record())], ["R1", "R2"], row)

    def test_v4_a_failure_a_person_reads_is_not_a_pass(self):
        cases = ("1 fai\u200bled, 4 passed", "1 f\u034failed, 4 passed", "1 fаiled, 4 passed", "4 passed exitcode=1",
                 "4 passed exit_code=2", "4 passed exitstatus: 1", "1 test passed out of 5", "1 of 5 tests passed",
                 "1/5 passed", "2 passed out of 5")
        for cell in cases:
            self.assertIsNotNone(verify_record.ran_verdict(cell), cell)
        row = R1.replace("yes: 1 passed", "1 test passed out of 5")
        self.write_record(self.stamp(), rows=(row, R2), sealed=True)
        self.assertEqual(self.check("--merge")[0], 1)
        self.assertEqual(self.ci("--merge")[0], 1)

    def test_v4_an_honest_pass_is_still_a_pass(self):
        for cell in ("5 passed", "5 passed, 0 failed", "5 passed exitcode=0", "yes: 5 passed out of 5", "5 of 5 tests passed",
                     "Ran 5 tests in 0.1s OK", "5 passed (café fixtures)"):
            self.assertIsNone(verify_record.ran_verdict(cell), cell)

    def test_v5_a_record_or_spec_that_is_not_utf8_is_refused_not_a_crash(self):
        self.write_record(self.stamp(), sealed=True)
        for name in ("verify.md", "spec.md"):
            path = os.path.join(self.spec, name)
            with open(path, "rb") as handle:
                good = handle.read()
            with open(path, "wb") as handle:
                handle.write(good + b"\n\xff\xfe latin-1 \xe9\n")
            code, lines = self.check("--merge")
            self.assertEqual(code, 2, (name, lines))
            self.assertTrue(any(name in line and "UTF-8" in line for line in lines), (name, lines))
            self.assertNotIn("Traceback", "\n".join(lines))
            self.save("bad")
            args = ["--specs", self.specs, "--production", self.repo, "--head", self.git("rev-parse", "HEAD"),
                    "--spec-folder", self.name, "--merge"]
            code, out, err = run_script("verify_record.py", "ci", *args, env=self.env)
            self.assertNotEqual(code, 0, (name, out, err))
            self.assertNotIn("Traceback", out + err)
            self.assertIn("engineering-loop:", out)
            with open(path, "wb") as handle:
                handle.write(good)
        self.both_accept()
