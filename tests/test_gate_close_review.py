"""SEC-1d: `check pr` refuses while a blocking close-review row is open for the head of a standalone run."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, fake_gh, run_script, write

sys.path.insert(0, SCRIPTS)
import close_witness
import test_loop_gate as base

AGENT = "close-security-reviewer-agent"
BLOCKING = "blocking: [behaviour] src/db.py:12 the query is built by string concatenation from a request value"
NON_BLOCKING = "non-blocking: src/log.py:3 a debug line prints the request"
OTHER_HEAD = "c" * 40


def findings(*rows):
    """Return a findings file's text: the rows, then the count line."""
    blocking = sum(1 for row in rows if row.startswith("blocking"))
    return "\n".join([*rows, f"findings: {blocking} blocking, {len(rows) - blocking} non-blocking"]) + "\n"


class CloseReviewGate(RepoCase):
    """A finished standalone run (verified, pushed) whose `.run` folder holds the close review under test."""

    def setUp(self):
        """Branch from main for spec 001, with a specs repo and a loop home of their own."""
        super().setUp()
        self.git("checkout", "-q", "-b", "loop/001-export")
        self.specs, self.project = self.specs_repo()
        self.spec = os.path.join(self.project, "001-export")
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.home = home.name
        self.env = {"ENGINEERING_LOOP_SPECS": self.specs, "ENGINEERING_LOOP_HOME": self.home}
        fake_gh(self, self.env)


    def gate(self, event):
        """Run `loop_gate.py check` for an event as it is: this class never gives a run a log it lacks."""
        base_args = ["--base", "project/demo"] if event == "merge" else []
        return run_script("loop_gate.py", "check", event, "--repo", self.repo, *base_args, env=self.env)

    record = base.LoopGate.record
    spec_and_plan = base.LoopGate.spec_and_plan
    small_task = base.LoopGate.small_task
    verify = base.LoopGate.verify
    push = base.LoopGate.push

    def ready(self):
        """Finish the run as ship does, but keep .run/ (a pull request check does not need it gone)."""
        self.small_task()
        self.verify()
        self.push()
        self.head = self.git("rev-parse", "HEAD")
        with open(os.path.join(self.home, "engineering-loop.md"), "w", encoding="utf-8") as handle:
            handle.write("Budget per run: 50 agent runs · none tokens\n")

    def review(self, text, head=None, round_=1, end=True):
        """Record begin, the findings file and (with end) the return of one close review round."""
        suffix = "" if round_ == 1 else f"-round{round_}"
        path = os.path.join(self.spec, ".run", "handoff", "close", f"findings-close-security{suffix}.md")
        common = [self.spec, "--stage", "ship", "--agent", AGENT, "--task", "close", "--head", head or self.head]
        settings = os.path.join(self.home, "engineering-loop.md")
        steps = [("begin", common + ["--findings-file", path, "--settings", settings]),
                 ("save-findings", [self.spec, path])]
        if end:
            steps.append(("end", common + ["--findings-file", path]))
        for step, args in steps:
            code, out, err = run_script("collect_run_summary.py", step, *args, env=self.env,
                                        stdin=text if step == "save-findings" else None)
            self.assertEqual(code, 0, out + err)
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}):  # what the close agent's begin notes
            close_witness.note_begun(self.spec, head or self.head)
        return path

    def other_event(self):
        """Record the begin of another agent: the run log of a run with no close review exists."""
        code, out, err = run_script("collect_run_summary.py", "begin", self.spec, "--stage", "build", "--agent",
                                    "implementer-agent", "--task", "T01", "--head", self.head, "--settings",
                                    os.path.join(self.home, "engineering-loop.md"), env=self.env)
        self.assertEqual(code, 0, out + err)

    def refused(self):
        """Return the output of `check pr`, asserting it exits 1."""
        code, out, err = self.gate("pr")
        self.assertEqual(code, 1, out + err)
        return out + err

    def row_id(self):
        """Return the id close_review.py check prints for the open row."""
        code, out, err = run_script("close_review.py", "check", self.spec, "--head", self.head, env=self.env)
        self.assertEqual(code, 1, out + err)
        return next(line.split("finding ")[1].split(":")[0] for line in out.splitlines() if "open blocking" in line)

    def test_an_open_blocking_close_finding_refuses_check_pr_naming_the_row(self):
        self.ready()
        self.review(findings(BLOCKING))
        text = self.refused()
        self.assertIn("open blocking close finding " + self.row_id(), text)
        self.assertIn("string concatenation", text)

    def test_a_fixed_row_passes(self):
        self.ready()
        self.review(findings(BLOCKING))
        self.refused()
        self.review(findings(NON_BLOCKING), round_=2)
        code, out, err = self.gate("pr")
        self.assertEqual(code, 0, out + err)

    def test_an_accepted_row_passes(self):
        self.ready()
        self.review(findings(BLOCKING))
        env = {**self.env, "CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}
        code, out, err = run_script("close_review.py", "accept-finding", self.spec, "--head", self.head, "--row",
                                    self.row_id(), "--reason", "a person read it", env=env)
        self.assertEqual(code, 0, out + err)
        code, out, err = self.gate("pr")
        self.assertEqual(code, 0, out + err)

    def test_a_non_blocking_open_row_does_not_refuse(self):
        self.ready()
        self.review(findings(NON_BLOCKING))
        code, out, err = self.gate("pr")
        self.assertEqual(code, 0, out + err)

    def test_a_row_for_a_different_head_does_not_refuse(self):
        self.ready()
        self.review(findings(BLOCKING), head=OTHER_HEAD)  # an older head's review
        self.review(findings(NON_BLOCKING), round_=2)  # a clean review of this head
        code, out, err = self.gate("pr")
        self.assertEqual(code, 0, out + err)

    def test_a_review_begun_but_none_for_this_head_refuses(self):
        self.ready()
        self.review(findings(BLOCKING), head=OTHER_HEAD)
        self.assertIn("none is recorded for head", self.refused())

    def test_a_review_begun_and_never_returned_refuses(self):
        self.ready()
        self.review(findings(NON_BLOCKING), end=False)
        self.assertIn("none is recorded for head", self.refused())

    def test_a_findings_file_that_no_longer_matches_its_count_refuses(self):
        self.ready()
        path = self.review(findings(NON_BLOCKING))
        write(os.path.dirname(path), os.path.basename(path), findings(BLOCKING, NON_BLOCKING))
        self.assertIn("no longer matches", self.refused())

    def test_a_missing_findings_file_cannot_be_checked(self):
        self.ready()
        os.remove(self.review(findings(NON_BLOCKING)))
        code, out, err = self.gate("pr")
        self.assertNotEqual(code, 0, out + err)

    def test_a_malformed_run_log_cannot_be_checked(self):
        self.ready()
        self.review(findings(NON_BLOCKING))
        with open(os.path.join(self.spec, ".run", "run-log.jsonl"), "a", encoding="utf-8") as handle:
            handle.write("not an event\n")
        code, out, err = self.gate("pr")
        self.assertEqual(code, 2, out + err)

    def test_a_malformed_accept_record_cannot_be_checked(self):
        self.ready()
        self.review(findings(BLOCKING))
        write(self.home, "close-review-accepted.json", "[1]")
        code, out, err = self.gate("pr")
        self.assertEqual(code, 2, out + err)

    def test_a_run_that_never_began_a_close_review_is_not_asked(self):
        self.ready()
        self.other_event()
        code, out, err = self.gate("pr")
        self.assertEqual(code, 0, out + err)

    def test_a_merge_check_is_not_refused_by_it(self):
        self.ready()
        self.review(findings(BLOCKING))
        self.assertNotIn("close review", json.dumps(self.gate("merge")))

    def log_path(self):
        """Return the run log's path."""
        return os.path.join(self.spec, ".run", "run-log.jsonl")

    def edit_log(self, change):
        """Rewrite the run log's lines with a function of the list of lines."""
        with open(self.log_path(), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        with open(self.log_path(), "w", encoding="utf-8") as handle:
            handle.write("".join(line + "\n" for line in change(lines)))

    def forced(self):
        """Make an open blocking row, confirm the gate refuses it, and return the helper's state."""
        self.ready()
        self.review(findings(BLOCKING))
        self.assertIn("open blocking close finding", self.refused())

    def hook(self, command=None, tool="Bash", path=None):
        """Return the pre-tool hook's refusal text for a shell command or a file-tool call, "" when it is silent."""
        tool_input = {"command": command} if command else {"file_path": path, "content": "x", "new_string": "x"}
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input, "cwd": self.repo}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"] if out.strip() else ""

    def test_a_deleted_run_log_cannot_be_checked_and_does_not_pass(self):
        self.forced()
        os.remove(self.log_path())
        code, out, err = self.gate("pr")
        self.assertEqual(code, 2, out + err)

    def test_a_truncated_run_log_cannot_be_checked_and_does_not_pass(self):
        self.forced()
        open(self.log_path(), "w", encoding="utf-8").close()
        code, out, err = self.gate("pr")
        self.assertEqual(code, 2, out + err)

    def test_dropping_the_start_lines_does_not_pass(self):
        self.forced()
        self.edit_log(lambda lines: [line for line in lines if '"kind": "start"' not in line])
        self.assertIn("no begin of a close review is recorded", self.refused())

    def test_renaming_the_close_agent_in_the_log_does_not_pass(self):
        self.forced()
        self.edit_log(lambda lines: [line.replace(AGENT, "other-agent") for line in lines])
        self.assertIn("no begin of a close review is recorded", self.refused())

    def test_moving_the_run_folder_does_not_pass(self):
        self.forced()
        os.rename(os.path.join(self.spec, ".run"), os.path.join(self.spec, "run-moved"))
        code, out, err = self.gate("pr")
        self.assertEqual(code, 2, out + err)

    def test_the_witness_is_in_the_loop_home_and_an_agent_cannot_delete_move_or_edit_it(self):
        self.forced()
        record = os.path.join(self.home, "close-review-accepted.json")
        with open(record, encoding="utf-8") as handle:
            self.assertIn(os.path.realpath(self.spec), json.load(handle)["begun"])
        for command in (f"rm {record}", f"mv {record} {record}.old", f"echo '{{}}' > {record}", f"rm -f {record}"):
            self.assertIn("close-review-accepted.json", self.hook(command), command)
        for tool in ("Write", "Edit"):
            self.assertIn("close-review-accepted.json", self.hook(tool=tool, path=record), tool)

    def test_a_run_with_no_witness_and_no_run_log_is_not_asked(self):
        self.ready()
        code, out, err = self.gate("pr")
        self.assertEqual(code, 0, out + err)

    def test_a_witness_and_a_log_with_no_begin_is_refused(self):
        self.ready()
        self.other_event()
        with mock.patch.dict(os.environ, {"ENGINEERING_LOOP_HOME": self.home}):
            close_witness.note_begun(self.spec, self.head)
        self.assertIn("loop's home notes a begin", self.refused())


if __name__ == "__main__":
    unittest.main()
