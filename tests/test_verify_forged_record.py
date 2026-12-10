"""S-B15: a verify record written or edited by hand is refused by verify_record.py check and ci (the F5 case).

A genuine record is the header `verify_record.py stamp` prints plus the verifier's table, sealed by `verify_record.py
seal`, which binds the table's rows into the stamp line. Each forgery below is that record with one thing wrong. A table
typed and sealed by someone who runs `seal` themselves is not caught here: only re-running the tests (S-B12) does that.
"""
import os
import re
import subprocess
import sys

from helpers import RepoCase, run_script, write
from test_ci_verify import KEY, SAME_NOTE, lock_json
import verify_record
from test_verify_record import R1, R2, SPEC, TABLE

VERIFIED = ["engineering-loop: verified"]
# Under --merge the specs checkout is the default branch itself, which ci says it did not compare.
MERGED = [SAME_NOTE, "engineering-loop: verified (default branch comparison: not compared)"]
OTHER = SPEC.replace("returns a CSV", "returns a PDF").replace("# Spec 001: Export", "# Spec 002: Import")


class ForgedRecord(RepoCase):
    """A genuine record stands in `check` and `ci`; a hand-written or hand-edited one does not."""

    def setUp(self):
        """A specs repo with spec 001, a production repo with a test file, and the default no-lock state."""
        super().setUp()
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-export")
        self.name = f"{os.path.basename(self.project)}/001-export"
        write(self.project, ".production-key", KEY + "\n")
        write(self.spec, "spec.md", SPEC)
        write(self.repo, "tests/test_export.py", "assert export() == 1\n")
        self.commit("tests")
        self.save("spec")
        self.env = {"HOME": os.path.join(self.repo, "no-home"), "ENGINEERING_LOOP_HOME": os.path.join(self.repo, "none")}

    def save(self, message):
        """Commit everything in the specs repo."""
        self.git("add", "-A", repo=self.specs)
        if self.git("status", "--porcelain", repo=self.specs):
            self.git("commit", "-q", "-m", message, repo=self.specs)

    def stamp(self, spec=None):
        """Return the header line the loop's own `stamp` writes for the current candidate."""
        code, out, err = run_script("verify_record.py", "stamp", spec or self.spec, "--repo", self.repo)
        self.assertEqual(code, 0, err)
        return out.strip()

    def write_record(self, header, rows=(R1, R2), spec=None, sealed=False):
        """Write verify.md with the given header line and rows; sealed: then run the loop's own `seal` on it."""
        write(spec or self.spec, "verify.md", "# Verify: Export\n\n" + header + "\n" + TABLE + "\n".join(rows) + "\n")
        if sealed:
            code, out, err = run_script("verify_record.py", "seal", spec or self.spec)
            self.assertEqual(code, 0, out + err)

    def record(self):
        """Return the text of the written verify.md."""
        with open(os.path.join(self.spec, "verify.md"), encoding="utf-8") as handle:
            return handle.read()

    def edit_row(self, old, new):
        """Replace text in the written verify.md, as a hand edit after the seal."""
        text = self.record()
        self.assertIn(old, text)
        write(self.spec, "verify.md", text.replace(old, new, 1))

    def lock(self):
        """Lock the test file with the real script."""
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--task", "T01", "--also",
                                    "tests/test_export.py", "--repo", self.repo)
        self.assertEqual(code, 0, out + err)

    def check(self, *extra):
        """Run `verify_record.py check` and return (exit code, output lines)."""
        code, out, err = run_script("verify_record.py", "check", self.spec, "--repo", self.repo, *extra)
        return code, (out + err).splitlines()

    def ci(self, *extra, spec_name=None):
        """Run `verify_record.py ci` for the production head and return (exit code, output lines)."""
        self.save("record")
        args = ["--specs", self.specs, "--production", self.repo, "--head", self.git("rev-parse", "HEAD"),
                "--spec-folder", spec_name or self.name]
        code, out, err = run_script("verify_record.py", "ci", *args, *extra, env=self.env)
        return code, out.splitlines()

    def refused_by_both(self, says_check, says_ci, *extra):
        """Assert check and ci both exit 1 and name the finding: check under its REFUSED line, ci before its summary."""
        code, lines = self.check(*extra)
        self.assertEqual(code, 1, lines)
        self.assertRegex(lines[0], r"^verify record: REFUSED \([0-9]+ finding\(s\)\)$")
        self.assertTrue(any(says_check in line for line in lines[1:]), lines)
        code, lines = self.ci(*extra)
        self.assertEqual(code, 1, lines)
        self.assertTrue(any(line.startswith("verified: ") and says_ci in line for line in lines[:-1]), lines)
        self.assertRegex(lines[-1], r"^engineering-loop: not verified: [0-9]+ finding\(s\)")

    def test_a_genuine_record_from_the_loops_own_stamp_is_accepted_with_and_without_a_lock(self):
        for locked in (False, True):
            if locked:
                self.lock()
            self.write_record(self.stamp(), sealed=True)
            for extra in ((), ("--merge",)):
                self.assertEqual(self.check(*extra)[0], 0, extra)
                self.assertEqual(self.ci(*extra), (0, MERGED if extra else VERIFIED), (locked, extra))

    def test_a_record_naming_a_commit_it_was_not_run_on_is_refused(self):
        genuine = self.stamp()
        now = self.git("rev-parse", "HEAD")
        for fake in ("a" * 40, self.base):
            self.write_record(genuine.replace(now, fake))
            self.refused_by_both(f"verify.md verified commit {fake[:12]}, but the branch is now at {now[:12]}.",
                                 f"verify.md verified commit {fake[:12]}, but the branch is now at {now[:12]}.")

    def test_a_record_with_a_header_typed_by_hand_is_refused(self):
        now = self.git("rev-parse", "HEAD")
        cases = (
            (f"- Commit verified: {now} · Spec: sha256 abc · Tests lock: sha256 none",
             "'Spec: sha256' must be followed by the 64-character hash of spec.md."),
            ("- Commit verified: 1234 · Spec: sha256 abc · Tests lock: sha256 none",
             "'Commit verified:' must be followed by the full 40-character commit hash."),
            ("", "'Commit verified:' must be followed by the full 40-character commit hash."),
        )
        for header, says in cases:
            self.write_record(header)
            self.refused_by_both(says, says)

    def test_a_record_with_the_wrong_spec_hash_is_refused(self):
        genuine = self.stamp()
        spec_hash = re.search(r"Spec: sha256 ([0-9a-f]{64})", genuine).group(1)
        self.write_record(genuine.replace(spec_hash, "0" * 64))
        says = "spec.md has changed since it was verified."
        self.refused_by_both(says, says)

    def test_a_record_copied_from_another_item_is_refused(self):
        other = os.path.join(self.project, "002-import")
        write(other, "spec.md", OTHER)
        self.save("second item")
        self.write_record(self.stamp(other), spec=other)
        self.assertEqual(self.check()[0], 1)  # 001 has no record of its own
        with open(os.path.join(other, "verify.md"), encoding="utf-8") as handle:
            write(self.spec, "verify.md", handle.read())
        says = "spec.md has changed since it was verified."
        self.refused_by_both(says, says)

    def test_a_stamp_naming_a_lock_that_does_not_exist_is_refused(self):
        genuine = self.stamp()
        self.write_record(genuine.replace("Tests lock: sha256 none", "Tests lock: sha256 " + "b" * 64))
        says = "tests-lock.json is not the one that was verified."
        self.refused_by_both(says, says)

    def test_a_stamp_saying_no_lock_when_a_lock_exists_is_refused(self):
        self.write_record(self.stamp())
        self.lock()
        says = "tests-lock.json is not the one that was verified."
        self.refused_by_both(says, says)

    def test_a_stamp_naming_another_lock_than_the_one_held_is_refused(self):
        self.lock()
        self.write_record(self.stamp())
        write(self.spec, "tests-lock.json", lock_json({"tests/test_export.py": "c" * 64}))
        says = "tests-lock.json is not the one that was verified."
        self.refused_by_both(says, says)

    FAIL_R1 = R1.replace("| yes: 1 passed |", "| 0 passed, 1 failed |").replace("| pass | |", "| fail | NameError |")

    def sealed_failure(self):
        """The verifier's honest record: tests/test_export.py exits 1, so R1 is a fail, sealed by the loop."""
        self.write_record(self.stamp(), (self.FAIL_R1, R2), sealed=True)

    def test_setup_the_stamp_works_the_test_script_exits_1_and_the_honest_fail_row_is_refused_to_merge(self):
        ran = subprocess.run([sys.executable, os.path.join(self.repo, "tests", "test_export.py")], capture_output=True,
                             check=False)
        self.assertEqual(ran.returncode, 1)
        self.sealed_failure()
        self.assertRegex(self.stamp(), r"^- Commit verified: [0-9a-f]{40} · Spec: sha256 [0-9a-f]{64} · ")
        self.assertIn(" · Results: sha256 ", self.record())
        code, lines = self.check("--merge")
        self.assertEqual(code, 1, lines)
        self.assertTrue(any("R1" in line and "'fail'" in line for line in lines), lines)

    def test_F5_a_record_edited_to_claim_a_pass_for_a_test_that_exits_1_is_refused(self):
        self.sealed_failure()
        self.write_record(self.stamp(), (R1, R2))  # a genuine stamp over the forged table; the seal is not there
        says = "verify.md carries no results seal"
        self.refused_by_both(says, says, "--merge")

    def test_a_record_whose_results_were_edited_after_the_seal_is_refused_naming_the_row(self):
        self.sealed_failure()
        self.edit_row("| 0 passed, 1 failed |", "| yes: 1 passed |")
        self.edit_row("| fail | NameError |", "| pass | |")
        says = "verify.md row 1 (R1) is not the row that was sealed"
        self.refused_by_both(says, says, "--merge")

    def test_a_row_whose_outcome_word_changed_is_refused_without_merge_too(self):
        self.write_record(self.stamp(), sealed=True)
        self.edit_row("| pass | |\n", "| cannot tell | no time |\n")
        says = "is not the row that was sealed"
        self.refused_by_both(says, says)

    def test_rows_reordered_after_the_seal_are_refused(self):
        self.write_record(self.stamp(), sealed=True)
        self.write_record(self.record().split("\n")[2], (R2, R1))
        says = "is not the row that was sealed"
        self.refused_by_both(says, says)

    def test_a_row_added_or_deleted_after_the_seal_is_named(self):
        self.write_record(self.stamp(), sealed=True)
        text = self.record()
        extra = R1.replace("R1", "R3")
        self.assertEqual(len(verify_record.results_findings(text)), 0)
        added = verify_record.results_findings(text.rstrip("\n") + "\n" + extra + "\n")
        self.assertEqual(len(added), 1)
        self.assertIn("verify.md row 3 (R3) was added after the table was sealed", added[0])
        deleted = verify_record.results_findings(text.replace(R2 + "\n", ""))
        self.assertEqual(len(deleted), 1)
        self.assertIn("verify.md row 2 was deleted after the table was sealed", deleted[0])
        self.write_record(text.split("\n")[2], (R1,))
        self.assertEqual(self.check()[0], 1)

    def test_a_second_stamp_line_after_the_genuine_one_is_refused(self):
        self.write_record(self.stamp(), sealed=True)
        genuine = self.record().split("\n")[2]
        now = self.git("rev-parse", "HEAD")
        self.edit_row(genuine, genuine + "\n" + genuine.replace(now, "a" * 40))
        says = "verify.md has 2 stamp lines (lines 3, 4)"
        self.refused_by_both(says, says)

    def test_prose_that_mentions_a_stamp_phrase_is_not_a_second_stamp_line(self):
        self.write_record(self.stamp(), sealed=True)
        sentences = ("The record says Commit verified: abc earlier.", "Snapshot verified: n/a", "- Commit verified: n/a")
        for sentence in sentences:
            with open(os.path.join(self.spec, "verify.md"), "a", encoding="utf-8") as handle:
                handle.write("\n" + sentence + "\n")
            for extra in ((), ("--merge",)):
                self.assertEqual(self.check(*extra)[0], 0, (sentence, extra))
                self.assertEqual(self.ci(*extra), (0, MERGED if extra else VERIFIED), (sentence, extra))

    def test_a_stamp_line_with_its_fields_reordered_is_refused(self):
        self.write_record(self.stamp(), sealed=True)
        genuine = self.record().split("\n")[2]
        fields = genuine.split(" · ")
        spec_first = fields[:1] + [fields[2], fields[1]] + fields[3:]  # no longer the form the loop prints
        self.edit_row(genuine, " · ".join(spec_first))
        says = "carries no results seal"
        self.refused_by_both(says, says)
        results_early = fields[:2] + [fields[-1]] + fields[2:-1]  # the loop's form, its Results field moved up
        self.edit_row(self.record().split("\n")[2], " · ".join(results_early))
        says = "stamp line has its fields out of order"
        self.refused_by_both(says, says)

    def test_duplicate_rows_a_removed_row_and_an_edited_result_with_a_lock_stay_refused(self):
        self.lock()
        self.write_record(self.stamp(), (R1, R1, R2), sealed=True)
        says = "R1 has more than one row."
        self.refused_by_both(says, says)
        self.write_record(self.stamp(), (R1,), sealed=True)
        says = "R2 has no row."
        self.refused_by_both(says, says)
        self.write_record(self.stamp(), (self.FAIL_R1, R2), sealed=True)
        self.edit_row("| fail | NameError |", "| pass | |")
        self.edit_row("| 0 passed, 1 failed |", "| yes: 1 passed |")
        says = "verify.md row 1 (R1) is not the row that was sealed"
        self.refused_by_both(says, says, "--merge")

    def test_an_old_stamp_without_the_seal_says_to_re_verify(self):
        self.write_record(self.stamp())
        for command in (self.check, self.ci):
            code, lines = command("--merge")
            self.assertEqual(code, 1, lines)
            self.assertTrue(any("carries no results seal" in line and "Re-verify with a fresh verifier" in line for line in lines), lines)

    def test_seal_refuses_a_record_with_no_stamp_line_or_no_rows(self):
        write(self.spec, "verify.md", "# Verify: Export\n\n" + TABLE)
        code, _, err = run_script("verify_record.py", "seal", self.spec)
        self.assertEqual(code, 2, err)

if __name__ == "__main__":
    unittest.main()
