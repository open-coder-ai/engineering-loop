"""S-B15: a verify record written or edited by hand is refused by verify_record.py check and ci (the F5 case).

A genuine record is the header `verify_record.py stamp` prints plus the verifier's table. Each forgery below is that
record with one thing wrong. A test marked expectedFailure is a forgery the product does not refuse today: it states
what must hold, fails now, and turns into an unexpected success when a check (S-B12, `ci --run`) closes the gap.
"""
import os
import re
import subprocess
import sys
import unittest

from helpers import RepoCase, run_script, write
from test_ci_verify import KEY, lock_json
from test_verify_record import R1, R2, SPEC, TABLE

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

    def write_record(self, header, rows=(R1, R2), spec=None):
        """Write verify.md with the given header line and rows."""
        write(spec or self.spec, "verify.md", "# Verify: Export\n\n" + header + "\n" + TABLE + "\n".join(rows) + "\n")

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
            self.write_record(self.stamp())
            for extra in ((), ("--merge",)):
                self.assertEqual(self.check(*extra)[0], 0, extra)
                self.assertEqual(self.ci(*extra), (0, ["engineering-loop: verified"]), (locked, extra))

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

    @unittest.expectedFailure
    def test_F5_a_record_claiming_a_pass_for_a_test_that_exits_1_is_refused(self):
        """Expected failure: a genuine stamp over a forged table is accepted (verify_record.py:638, stamp_line).

        tests/test_export.py raises NameError (exit 1), yet the record says 'yes: 1 passed' and `check --merge` exits 0
        ('this check runs no tests'). The stamp binds commit, spec and lock only, never the table; nothing re-runs.
        """
        ran = subprocess.run([sys.executable, os.path.join(self.repo, "tests", "test_export.py")], capture_output=True,
                             check=False)
        self.assertEqual(ran.returncode, 1)
        self.write_record(self.stamp())
        self.assertEqual(self.check("--merge")[0], 1)
        self.assertEqual(self.ci("--merge")[0], 1)

    @unittest.expectedFailure
    def test_a_record_whose_results_were_edited_after_the_stamp_is_refused(self):
        """Expected failure: the verifier recorded a fail; a hand edit to pass is accepted (verify_record.py:638).

        The stamp covers no digest of the 'Every requirement' table, so changing a row's result or 'Ran and passed'
        cell after the verifier wrote it leaves every hash in the header true.
        """
        failed = (R1.replace("| yes: 1 passed |", "| 0 passed, 1 failed |").replace("| pass | |", "| fail | NameError |"), R2)
        self.write_record(self.stamp(), failed)
        self.assertEqual(self.check("--merge")[0], 1)  # a fail row never merges: this part holds
        edited = self.stamp()
        self.write_record(edited, (R1, R2))  # the same stamp, the row hand-edited to a pass
        self.assertEqual(self.check("--merge")[0], 1)
        self.assertEqual(self.ci("--merge")[0], 1)


if __name__ == "__main__":
    unittest.main()
