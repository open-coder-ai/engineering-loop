"""SEC-1c: close_review.py check names each open blocking close finding; accept-finding is a person's step."""
import json
import os
import sys
from unittest import mock
import tempfile
import unittest

from helpers import SCRIPTS, bashed, run_script

sys.path.insert(0, SCRIPTS)
import collect_run_summary
import gate_step_env
import person_step
from helpers import person_only  # noqa: E402

AGENT_NAME = "close-security-reviewer-agent"
HEAD, NEW_HEAD = "a" * 40, "b" * 40
ROW = "blocking: [behaviour] src/db.py:12 the query is built by string concatenation from a request value"
OTHER = "non-blocking: src/log.py:3 a debug line prints the request"
PERSON = {"CLAUDECODE": "", "AI_AGENT": "", "CHOCK_AGENT_COMMIT": ""}
AGENT = {**PERSON, "CLAUDECODE": "1"}


def findings(*rows):
    """Return a findings file's text: the rows, then the count line."""
    blocking = sum(1 for row in rows if row.startswith("blocking"))
    return "\n".join([*rows, f"findings: {blocking} blocking, {len(rows) - blocking} non-blocking"]) + "\n"


class CloseCase(unittest.TestCase):
    """A spec folder with a run log, and a loop home of its own."""

    def setUp(self):
        """Make the spec folder and the loop home."""
        folder, home = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(home.cleanup)
        self.spec, self.home = os.path.realpath(folder.name), os.path.realpath(home.name)
        self.settings = os.path.join(self.home, "engineering-loop.md")
        with open(self.settings, "w", encoding="utf-8") as handle:
            handle.write("Budget per run: 50 agent runs · none tokens\n")
        self.env = {"ENGINEERING_LOOP_HOME": self.home, **PERSON}

    def file(self, round_=1):
        """Return the path of a round's findings file."""
        suffix = "" if round_ == 1 else f"-round{round_}"
        return os.path.join(self.spec, ".run", "handoff", "close", f"findings-close-security{suffix}.md")

    def review(self, text, head=HEAD, round_=1):
        """Run begin and save-findings (the save records the end) for a close review of a head; return the path."""
        path = self.file(round_)
        common = [self.spec, "--stage", "ship", "--agent", AGENT_NAME, "--task", "close", "--head", head]
        for step, extra, stdin in (("begin", ["--findings-file", path, "--settings", self.settings], None),
                                   ("save-findings", None, text)):  # the save records the end
            args = [self.spec, path] if step == "save-findings" else common + extra
            code, out, err = run_script("collect_run_summary.py", step, *args, env=self.env, stdin=stdin)
            self.assertEqual(code, 0, out + err)
        return path

    def check(self, head=HEAD):
        """Run check for a head; return (exit code, output)."""
        code, out, err = run_script("close_review.py", "check", self.spec, "--head", head, env=self.env)
        return code, out + err

    def accept(self, row_text=ROW, head=HEAD, reason="a person read it", env=None, digest=None, cwd=None):
        """Run accept-finding for a row; return (exit code, output)."""
        words = ["accept-finding", self.spec, "--head", head, "--row", digest or person_step_digest(row_text)]
        if reason is not None:
            words += ["--reason", reason]
        code, out, err = run_script("close_review.py", *words, env=env or self.env, cwd=cwd)
        return code, out + err

    def accepted_file(self):
        """Return the accept record's path in the loop home."""
        return os.path.join(self.home, "close-review-accepted.json")

    def accepted_bytes(self):
        """Return the accept record's bytes, None when there is no file."""
        if not os.path.exists(self.accepted_file()):
            return None
        with open(self.accepted_file(), "rb") as handle:
            return handle.read()

    def accepted_rows(self):
        """Return the accepted rows in the record: everything in it but the begin notes of "begun", {} when none."""
        raw = self.accepted_bytes()
        return {} if raw is None else {key: rows for key, rows in json.loads(raw).items() if key != "begun"}

    def assert_nothing_accepted(self, written):
        """The record is byte-identical to what begin alone wrote (written), and holds no accepted row."""
        self.assertEqual(self.accepted_bytes(), written)
        self.assertEqual(self.accepted_rows(), {})


def person_step_digest(row):
    """Return the digest check prints for a row."""
    return collect_run_summary.digest(row)


class Check(CloseCase):
    """check: exit 1 naming each open blocking row, 0 when none is open, 2 when it cannot read the findings."""

    def test_an_open_blocking_row_gives_1_and_names_it(self):
        self.review(findings(ROW, OTHER))
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn(person_step_digest(ROW), out)
        self.assertIn("src/db.py:12", out)

    def test_each_open_row_is_named(self):
        second = "blocking: [other] src/api.py:40 the key is logged"
        self.review(findings(ROW, second))
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("src/db.py:12", out)
        self.assertIn("src/api.py:40", out)

    def test_a_row_the_next_round_no_longer_carries_is_fixed(self):
        self.review(findings(ROW))
        self.assertEqual(self.check()[0], 1)
        self.review("findings: 0 blocking, 0 non-blocking\n", round_=2)
        code, out = self.check()
        self.assertEqual(code, 0, out)

    def test_a_non_blocking_row_stops_nothing(self):
        self.review(findings(OTHER))
        code, out = self.check()
        self.assertEqual(code, 0, out)

    @person_only
    def test_a_row_accepted_for_this_head_gives_0(self):
        self.review(findings(ROW))
        self.assertEqual(self.accept()[0], 0)
        code, out = self.check()
        self.assertEqual(code, 0, out)

    @person_only
    def test_a_row_accepted_for_an_older_head_gives_1(self):
        self.review(findings(ROW))
        self.assertEqual(self.accept()[0], 0)
        self.review(findings(ROW), head=NEW_HEAD, round_=2)
        code, out = self.check(NEW_HEAD)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.check(HEAD)[0], 0)

    @person_only
    def test_accepting_one_row_leaves_the_other_open(self):
        second = "blocking: [other] src/api.py:40 the key is logged"
        self.review(findings(ROW, second))
        self.assertEqual(self.accept(ROW)[0], 0)
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("src/api.py:40", out)
        self.assertNotIn("src/db.py:12", out)

    @person_only
    def test_two_identical_rows_are_two_findings_and_one_accept_covers_one(self):
        self.review(findings(ROW, ROW))
        code, out = self.check()
        self.assertEqual((code, out.count("open blocking close finding")), (1, 2), out)
        self.assertEqual(self.accept(ROW)[0], 0)
        code, out = self.check()
        self.assertEqual((code, out.count("open blocking close finding")), (1, 1), out)
        self.assertEqual(self.accept(digest=person_step_digest(f"2:{ROW}"))[0], 0)
        self.assertEqual(self.check()[0], 0)

    def test_a_same_head_return_of_another_agent_or_task_or_one_that_read_nothing_is_not_the_review(self):
        self.review(findings(ROW))
        clean = self.file(3)
        with open(clean, "w", encoding="utf-8") as handle:
            handle.write("findings: 0 blocking, 0 non-blocking\n")
        rel = os.path.relpath(clean, self.spec).replace(os.sep, "/")
        base = {"kind": "agent", "stage": "ship", "agent": AGENT_NAME, "task": "close", "head": HEAD,
                "time": "2026-12-09T01:02:00Z", "blocking": 0, "non_blocking": 0}
        for other in ({"agent": "reviewer-agent", "read": rel}, {"task": "T01", "read": rel}, {}):
            with open(os.path.join(self.spec, ".run", "run-log.jsonl"), "a", encoding="utf-8") as handle:
                handle.write(json.dumps({**base, **other}, sort_keys=True) + "\n")
            code, out = self.check()
            self.assertEqual(code, 1, out)
            self.assertIn(person_step_digest(ROW), out)

    def test_an_unreadable_findings_file_gives_2(self):
        os.remove(self.review(findings(ROW)))
        self.assertEqual(self.check()[0], 2)

    def test_a_findings_file_that_is_not_findings_gives_2(self):
        path = self.review(findings(ROW))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("looks fine\n")
        self.assertEqual(self.check()[0], 2)

    def test_a_file_edited_after_end_so_its_count_differs_gives_1(self):
        path = self.review(findings(ROW))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("findings: 0 blocking, 0 non-blocking\n")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("no longer matches", out)

    def test_no_review_recorded_for_the_head_gives_1(self):
        self.review(findings(OTHER))
        code, out = self.check(NEW_HEAD)
        self.assertEqual(code, 1, out)
        self.assertIn("no close security review", out)

    def test_the_run_summary_counts_the_agent_as_a_reviewer(self):
        self.assertIn(AGENT_NAME, collect_run_summary.REVIEWERS)

    def test_begin_and_end_record_the_head_they_are_given(self):
        path = os.path.join(self.spec, ".run", "handoff", "findings-review.md")
        common = [self.spec, "--stage", "build", "--agent", "reviewer-agent", "--task", "T01", "--head", HEAD]
        for step, extra, stdin in (("begin", ["--findings-file", path, "--settings", self.settings], None),
                                   ("save-findings", None, findings(OTHER))):
            args = [self.spec, path] if step == "save-findings" else common + extra
            code, out, err = run_script("collect_run_summary.py", step, *args, env=self.env, stdin=stdin)
            self.assertEqual(code, 0, out + err)
        with open(os.path.join(self.spec, ".run", "run-log.jsonl"), encoding="utf-8") as handle:
            self.assertEqual({json.loads(line)["head"] for line in handle}, {HEAD})
        code, out, err = run_script("collect_run_summary.py", "begin", self.spec, "--stage", "build", "--agent",
                                    "reviewer-agent", "--head", "not-a-sha", "--settings", self.settings, env=self.env)
        self.assertEqual(code, 2, out + err)


class HomeRedirect(CloseCase):
    """check reads the accept record from the loop's home; the gate refuses a command that moves it with HOME=."""

    def test_check_with_the_real_home_and_no_loop_home_variable_still_exits_1_on_an_open_row(self):
        self.review(findings(ROW))
        forged = os.path.join(self.home, ".engineering-loop")
        os.makedirs(forged)
        with open(os.path.join(forged, "close-review-accepted.json"), "w", encoding="utf-8") as handle:
            json.dump({self.spec: [{"head": HEAD, "digest": person_step_digest(ROW), "reason": "forged"}]}, handle)
        base = {**PERSON, "ENGINEERING_LOOP_HOME": ""}
        real = os.path.join(self.home, "real-home")
        os.makedirs(real)
        code, out, err = run_script("close_review.py", "check", self.spec, "--head", HEAD, env={**base, "HOME": real})
        self.assertEqual(code, 1, out + err)
        code, out, err = run_script("close_review.py", "check", self.spec, "--head", HEAD,
                                    env={**base, "HOME": self.home, "USERPROFILE": self.home})
        self.assertEqual(code, 0, "the forged record is what a redirected HOME would read: " + out + err)

    def test_the_gate_refuses_a_step_command_that_sets_home_and_passes_one_that_does_not(self):
        tokens = ["python3", "close_review.py", "check", "S", "--head", HEAD]
        with mock.patch.dict(os.environ, {"HOME": self.home}):
            os.environ.pop("ENGINEERING_LOOP_HOME", None)
            found = gate_step_env.changed(tokens, tokens, {"HOME": "/tmp/y"}, {})
            self.assertEqual(found, ("close_review.py", "HOME"))
            self.assertIsNone(gate_step_env.changed(tokens, tokens, {}, {}))
            self.assertIsNone(gate_step_env.changed(tokens, tokens, {"HOME": self.home}, {}))


class Accept(CloseCase):
    """accept-finding: a person's step, one row at a time, with a reason."""

    def test_it_is_refused_in_an_agent_shell_without_a_grant(self):
        self.review(findings(ROW))
        written = self.accepted_bytes()
        code, out = self.accept(env={**self.env, **AGENT})
        self.assertEqual(code, 1, out)
        self.assertIn("permission prompt", out)
        self.assert_nothing_accepted(written)
        self.assertEqual(self.check()[0], 1)

    def test_it_runs_in_an_agent_shell_on_the_prompts_grant_once(self):
        self.review(findings(ROW))
        env = {**self.env, **AGENT, person_step.SESSION_ENV: "s-1"}
        words = ["accept-finding", self.spec, "--head", HEAD, "--row", person_step_digest(ROW), "--reason", "ok"]
        old = os.environ.get("ENGINEERING_LOOP_HOME")
        os.environ["ENGINEERING_LOOP_HOME"] = self.home
        self.addCleanup(lambda: os.environ.pop("ENGINEERING_LOOP_HOME") if old is None
                        else os.environ.__setitem__("ENGINEERING_LOOP_HOME", old))
        person_step.write_grant("close_review.py", words, self.spec, "x", "toolu_1", "s-1")
        self.assertEqual(self.accept(env=env, reason="ok", cwd=self.spec)[0], 0)
        written = self.accepted_bytes()
        code, out = self.accept(env=env, reason="ok", cwd=self.spec)  # the row is accepted now, so it is not open
        self.assertEqual(code, 2, out)
        self.assertEqual(self.accepted_bytes(), written)

    def test_a_mistyped_row_or_empty_reason_does_not_spend_the_grant(self):
        self.review(findings(ROW))
        env = {**self.env, **AGENT, person_step.SESSION_ENV: "s-1"}
        old = os.environ.get("ENGINEERING_LOOP_HOME")
        os.environ["ENGINEERING_LOOP_HOME"] = self.home
        self.addCleanup(lambda: os.environ.pop("ENGINEERING_LOOP_HOME") if old is None
                        else os.environ.__setitem__("ENGINEERING_LOOP_HOME", old))
        for digest, reason in (("0" * 40, "ok"), (person_step_digest(ROW), "  ")):
            words = ["accept-finding", self.spec, "--head", HEAD, "--row", digest, "--reason", reason]
            person_step.write_grant("close_review.py", words, self.spec, "x", "toolu_1", "s-1")
            self.assertEqual(self.accept(env=env, digest=digest, reason=reason, cwd=self.spec)[0], 2)
            self.assertEqual(self.accept(env=env, digest=digest, reason=reason, cwd=self.spec)[0], 2,
                             "the grant is still there for the next try")
        words = ["accept-finding", self.spec, "--head", HEAD, "--row", person_step_digest(ROW), "--reason", "ok"]
        person_step.write_grant("close_review.py", words, self.spec, "x", "toolu_2", "s-1")
        self.assertEqual(self.accept(env=env, reason="ok", cwd=self.spec)[0], 0)

    @person_only
    def test_it_is_refused_without_a_reason(self):
        self.review(findings(ROW))
        written = self.accepted_bytes()
        for reason in (None, "", "   "):
            code, out = self.accept(reason=reason)
            self.assertEqual(code, 2, out)
        self.assert_nothing_accepted(written)
        self.assertEqual(self.check()[0], 1)

    @person_only
    def test_it_is_refused_for_a_row_that_is_not_open(self):
        self.review(findings(ROW, OTHER))
        written = self.accepted_bytes()
        for digest in ("0" * 40, person_step_digest(OTHER)):  # an unknown row; a non-blocking row
            code, out = self.accept(digest=digest)
            self.assertEqual(code, 2, out)
        self.assert_nothing_accepted(written)

    @person_only
    def test_it_is_refused_for_a_head_with_no_review(self):
        self.review(findings(ROW))
        self.assertEqual(self.accept(head=NEW_HEAD)[0], 2)

    @person_only
    def test_the_record_holds_the_digest_the_head_and_the_reason_in_the_loop_home_only(self):
        self.review(findings(ROW))
        self.assertEqual(self.accept(reason="the key is a test fixture")[0], 0)
        with open(self.accepted_file(), encoding="utf-8") as handle:
            held = json.load(handle)
        self.assertEqual(held[self.spec], [{"head": HEAD, "digest": person_step_digest(ROW),
                                            "reason": "the key is a test fixture"}])
        self.assertFalse(os.path.exists(os.path.join(self.spec, ".run", "close-review-accepted.json")))

    def test_the_hook_sends_it_to_the_prompt_and_names_the_row_and_reason(self):
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.spec, "session_id": "s-1",
                   "tool_use_id": "toolu_1", "permission_mode": "default", "tool_input": {
                       "command": f"python3 {bashed(SCRIPTS)}/close_review.py accept-finding {self.spec} --head {HEAD} "
                                  f"--row {'c' * 40} --reason because"}}
        code, out, err = run_script("loop_gate.py", "hook", env={**self.env, "ENGINEERING_LOOP_SPECS": ""},
                                    stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        answer = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(answer["permissionDecision"], "ask")
        self.assertIn("c" * 40, answer["permissionDecisionReason"])
        self.assertIn("because", answer["permissionDecisionReason"])


if __name__ == "__main__":
    unittest.main()
