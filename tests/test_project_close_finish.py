"""SEC-1e: `finish` does not close a split while a blocking close-review row is open for the head it finishes."""
import io
import contextlib
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script, write
from test_project_run_layout2 import Layout2Case

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_verify  # noqa: E402

AGENT = "close-security-reviewer-agent"
HEAD = "a" * 40
BLOCKING = "blocking: [behaviour] src/db.py:12 the query is built by string concatenation from a request value"
NON_BLOCKING = "non-blocking: src/log.py:3 a debug line prints the request"


def findings(*rows):
    """Return a findings file's text: the rows, then the count line."""
    blocking = sum(1 for row in rows if row.startswith("blocking"))
    return "\n".join([*rows, f"findings: {blocking} blocking, {len(rows) - blocking} non-blocking"]) + "\n"


class FinishCloseReview(Layout2Case):
    """A split whose finish runs against stand-ins for git, the suite and the record builder."""

    def setUp(self):
        """A split with one merged feature, and a settings file for the run log's budget."""
        super().setUp()
        self.folder = self.split("release-1", features=("alpha",), approved=("alpha",))
        self.ctx1 = self.ctx("release-1")
        self.settings = os.path.join(os.environ["ENGINEERING_LOOP_HOME"], "engineering-loop.md")
        write(os.path.dirname(self.settings), "engineering-loop.md", "Budget per run: 50 agent runs · none tokens\n")

    def review(self, text, round_=1, head=HEAD):
        """Record begin, the findings file and the return of one close review round in the split folder."""
        suffix = "" if round_ == 1 else f"-round{round_}"
        path = os.path.join(self.folder, ".run", "handoff", "close", f"findings-close-security{suffix}.md")
        common = [self.folder, "--stage", "ship", "--agent", AGENT, "--task", "close", "--head", head]
        for step, args in (("begin", common + ["--findings-file", path, "--settings", self.settings]),
                           ("save-findings", [self.folder, path]), ("end", common + ["--findings-file", path])):
            code, out, err = run_script("collect_run_summary.py", step, *args,
                                        stdin=text if step == "save-findings" else None)
            self.assertEqual(code, 0, out + err)

    def row_id(self):
        """Return the id close_review.py check prints for the open row."""
        code, out, err = run_script("close_review.py", "check", self.folder, "--head", HEAD)
        self.assertEqual(code, 1, out + err)
        return next(line.split("finding ")[1].split(":")[0] for line in out.splitlines() if "open blocking" in line)

    def accept(self):
        """A person accepts the open row."""
        env = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}
        code, out, err = run_script("close_review.py", "accept-finding", self.folder, "--head", HEAD, "--row",
                                    self.row_id(), "--reason", "a person read it", env=env)
        self.assertEqual(code, 0, out + err)

    def finish(self, status):
        """Run finish; return (exit code, what it printed)."""
        with mock.patch.multiple(project_run, check_plugin=mock.DEFAULT, note_tip=mock.DEFAULT, save=mock.DEFAULT,
                                 publish=mock.DEFAULT, record_stands=mock.DEFAULT,
                                 leave_on_project_branch=mock.DEFAULT, project_tip=mock.DEFAULT,
                                 suite_of=mock.DEFAULT) as stand, \
                mock.patch.object(project_run.verify_sweep, "run", return_value=[]), \
                mock.patch.object(project_run, "is_ancestor", return_value=True), \
                mock.patch.object(project_verify, "build", return_value="record\n"), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            stand["project_tip"].return_value = HEAD
            stand["suite_of"].return_value = ["python -m unittest"]
            stand["record_stands"].return_value = False
            self.published = stand["publish"]
            return project_run.finish(self.ctx1, status, checked=True), out.getvalue()

    def status(self):
        """Return a status of one merged feature."""
        return {"items": {"alpha": {**project_run.new_item(), "state": "merged", "commit": HEAD}},
                "branch": "project/release-1", "streak": 0, "ended": [], "stopped": None}

    def test_an_open_blocking_finding_refuses_finish_naming_the_row_and_closes_nothing(self):
        self.review(findings(BLOCKING))
        status = self.status()
        code, out = self.finish(status)
        self.assertEqual(code, 1)
        self.assertIn("open blocking close finding " + self.row_id(), status["stopped"]["reason"])
        self.assertIn("string concatenation", status["stopped"]["reason"])
        self.assertIn("finish: refused, close review: open blocking close finding", out.splitlines()[0])
        self.assertNotIn("closed", status)
        self.assertEqual(self.published.call_args.args[2], ())  # no record is published

    def test_an_accepted_row_lets_finish_close_the_split(self):
        self.review(findings(BLOCKING))
        self.finish(self.status())
        self.accept()
        status = self.status()
        code, out = self.finish(status)
        self.assertEqual(code, 0)
        self.assertEqual(status["closed"]["head"], HEAD)

    def test_a_fixed_row_lets_finish_close_the_split(self):
        self.review(findings(BLOCKING))
        self.review(findings(NON_BLOCKING), round_=2)
        status = self.status()
        self.assertEqual(self.finish(status)[0], 0)
        self.assertEqual(status["closed"]["head"], HEAD)

    def test_a_split_with_no_close_review_rows_finishes_as_before(self):
        status = self.status()
        self.assertEqual(self.finish(status)[0], 0)
        self.assertEqual(status["closed"]["head"], HEAD)

    def test_only_non_blocking_rows_do_not_refuse(self):
        self.review(findings(NON_BLOCKING))
        self.assertEqual(self.finish(self.status())[0], 0)

    def test_an_unreadable_run_log_is_could_not_check_not_a_pass(self):
        self.review(findings(NON_BLOCKING))
        write(self.folder, ".run/run-log.jsonl", "not json\n")
        with self.assertRaises(project_run.Refused):
            self.finish(self.status())


if __name__ == "__main__":
    unittest.main()
