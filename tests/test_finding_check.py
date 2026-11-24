"""Tests for testing a blocking finding before routing it: collect_run_summary.py recheck and finding-check."""
import json
import os
import tempfile
import unittest

from helpers import run_script, write
from test_check_coverage import PLAN, SPEC

ORIGINAL = ("blocking: src/a.py:3 loop never ends, breaks plan T01 row 2\n"
            "blocking: src/b.py:9 off by one, breaks plan T01 row 3\n"
            "findings: 2 blocking, 0 non-blocking\n")


class FindingCheck(unittest.TestCase):
    """A reviewer's withdrawal is the only way a blocking finding leaves; the orchestrator drops none."""

    def setUp(self):
        """Create a spec folder with an original findings file."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.spec_dir = os.path.join(folder.name, "001-export")
        write(self.spec_dir, "spec.md", SPEC)
        write(self.spec_dir, "plan.md", PLAN)
        self.handoff = os.path.join(self.spec_dir, ".run", "handoff", "T01")
        write(self.handoff, "findings-review.md", ORIGINAL)
        write(self.handoff, "findings-security.md",
              "blocking: src/c.py:1 token leaks\nfindings: 1 blocking, 0 non-blocking\n")

    def reply(self, text, name="findings-review-recheck.md"):
        """Write a reply file and return its path."""
        write(self.handoff, name, text)
        return os.path.join(self.handoff, name)

    def recheck(self, reply, findings="findings-review.md"):
        """Run recheck and return its code and output."""
        code, out, err = run_script("collect_run_summary.py", "recheck", self.spec_dir, "--task", "T01", "--findings",
                                    os.path.join(self.handoff, findings), "--reply", reply)
        return code, out + err

    def events(self):
        """Return the run log's events."""
        with open(os.path.join(self.spec_dir, ".run", "run-log.jsonl"), encoding="utf-8") as handle:
            return [json.loads(line) for line in handle]

    def test_withdrawn_and_stood_are_recorded(self):
        reply = self.reply("withdrawn: blocking: src/a.py:3 loop never ends, breaks plan T01 row 2\n"
                           "blocking: src/b.py:9 off by one, breaks plan T01 row 3 [observed: test_b fails]\n"
                           "findings: 1 blocking, 0 non-blocking\n")
        code, out = self.recheck(reply)
        self.assertEqual(code, 0, out)
        event = self.events()[-1]
        self.assertEqual((event["withdrawn"], event["stood"], event["sent_back"]), (1, 1, 2))

    def test_orchestrator_cannot_drop_a_finding_with_a_made_up_reply(self):
        reply = self.reply("withdrawn: blocking: src/zzz.py:1 never raised\nfindings: 0 blocking, 0 non-blocking\n")
        code, out = self.recheck(reply)
        self.assertEqual(code, 1, out)
        self.assertIn("REFUSED", out)
        self.assertFalse(os.path.exists(os.path.join(self.spec_dir, ".run", "run-log.jsonl")))

    def test_second_send_back_of_the_same_finding_is_refused(self):
        reply = self.reply("withdrawn: blocking: src/a.py:3 loop never ends, breaks plan T01 row 2\n"
                           "findings: 0 blocking, 0 non-blocking\n")
        self.assertEqual(self.recheck(reply)[0], 0)
        code, out = self.recheck(reply)
        self.assertEqual(code, 1, out)
        self.assertIn("already sent back", out)

    def test_security_finding_is_never_withdrawn(self):
        reply = self.reply("withdrawn: blocking: src/c.py:1 token leaks\nfindings: 0 blocking, 0 non-blocking\n")
        code, out = self.recheck(reply, "findings-security.md")
        self.assertEqual(code, 1, out)
        self.assertIn("security", out)

    def test_save_findings_refuses_a_security_withdrawal(self):
        code, out, err = run_script("collect_run_summary.py", "findings", os.path.join(
            self.handoff, self.reply("withdrawn: blocking: src/c.py:1 token leaks\n"
                                     "findings: 0 blocking, 0 non-blocking\n", "findings-security-recheck.md")))
        self.assertEqual(code, 1, out + err)

    def test_summary_counts_withdrawals(self):
        run_script("collect_run_summary.py", "record", self.spec_dir, "finding-check", "--task", "T01",
                   "--reproduced", "3", "--security-routed", "1")
        reply = self.reply("withdrawn: blocking: src/a.py:3 loop never ends, breaks plan T01 row 2\n"
                           "findings: 0 blocking, 0 non-blocking\n")
        self.assertEqual(self.recheck(reply)[0], 0)
        run_script("collect_run_summary.py", "record", self.spec_dir, "stage", "--stage", "build")
        code, out, err = run_script("collect_run_summary.py", "write", self.spec_dir)
        self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.spec_dir, "run-summary.md"), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("3 reproduced, 1 security routed without reproduction, 1 sent back to their reviewer once, "
                      "1 withdrawn by their reviewer, 0 stood with evidence", text)

    def test_finding_check_needs_its_counts(self):
        code, out, err = run_script("collect_run_summary.py", "record", self.spec_dir, "finding-check", "--task", "T01")
        self.assertNotEqual(code, 0, out + err)


if __name__ == "__main__":
    unittest.main()
