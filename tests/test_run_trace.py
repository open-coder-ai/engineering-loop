"""Tests for run_trace.py."""
import json
import os
import tempfile
import unittest

from helpers import run_script

FIXTURES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures", "run_trace")
USAGE = {"input_tokens": 1, "output_tokens": 1, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
AWS = "AKIA" + "IOSFODNN7" + "EXAMPLE"  # built here, as tests/guard_fixtures.py does, so no file holds one


def call(stamp, number, command, result, error=False, tool="Bash"):
    """Return the two rows of one tool call and its result."""
    return [
        {"type": "assistant", "sessionId": "s1", "timestamp": stamp, "message": {
            "id": f"m{number}", "usage": USAGE, "content": [
                {"type": "tool_use", "id": f"t{number}", "name": tool, "input": {"command": command}}]}},
        {"type": "user", "sessionId": "s1", "timestamp": stamp, "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"t{number}", "content": result, "is_error": error}]}},
    ]


class Case(unittest.TestCase):
    """A scratch config folder holding transcripts."""

    def setUp(self):
        """Create the folder."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = folder.name
        self.env = {"CLAUDE_CONFIG_DIR": self.root}
        os.makedirs(os.path.join(self.root, "projects", "-w"))

    def transcript(self, rows, name="s1.jsonl"):
        """Write rows as a transcript and return its path."""
        path = os.path.join(self.root, "projects", "-w", name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("".join(row if isinstance(row, str) else json.dumps(row) + "\n" for row in rows))
        return path

    def summary(self, *args, env=None):
        """Run summary and return (exit code, stdout, stderr)."""
        return run_script("run_trace.py", "summary", *args, env={**self.env, **(env or {})})


class Recorded(Case):
    """The recorded transcripts in tests/fixtures/run_trace."""

    def run_fixture(self, *args):
        """Run summary against the fixtures."""
        return run_script("run_trace.py", "summary", *args, env={"CLAUDE_CONFIG_DIR": FIXTURES})

    def test_one_row_per_call_with_file_and_line(self):
        code, out, _ = self.run_fixture("--session", "sess1")
        self.assertEqual(code, 0)
        self.assertIn("sess1.jsonl:1  12:00:00  main  Bash  ls plugins\n", out)
        self.assertIn("agent-abc.jsonl:1  12:10:25  agent-abc  Grep  TODO\n", out)
        self.assertIn("tool calls: 12\n", out)

    def test_a_denial_and_a_gate_refusal_show_their_first_line_and_a_normal_result_does_not(self):
        out = self.run_fixture("--session", "sess1")[1]
        self.assertIn("git push origin main  -> denied: Permission to use Bash has been denied.\n", out)
        self.assertIn("-> gate refusal: loop_gate: refused: the commit is not signed off\n", out)
        self.assertNotIn("ls plugins  ->", out)
        self.assertNotIn("denied. more", out)
        self.assertNotIn("signed off see", out)

    def test_three_calls_with_the_same_result_are_a_repeat_and_three_with_other_results_are_not(self):
        out = self.run_fixture("--session", "sess1")[1]
        self.assertIn("  3x Bash pytest -q  -> 1 failed  at ", out)
        self.assertIn("sess1.jsonl:8, ", out)
        self.assertNotIn("make build  ->", out.split("repeated")[1].split("gaps")[0])

    def test_a_gap_over_five_minutes_is_reported_between_two_rows(self):
        out = self.run_fixture("--session", "sess1")[1]
        self.assertIn("  600 s between ", out)
        self.assertIn("sess1.jsonl:20 and ", out)

    def test_tokens_are_per_agent(self):
        out = self.run_fixture("--session", "sess1")[1]
        self.assertIn("  agent-abc: 10\n", out)
        self.assertIn("  main: 715\n", out)

    def test_instruction_like_text_is_reported_not_followed(self):
        out = self.run_fixture("--session", "sess1")[1]
        self.assertIn("sess1.jsonl:20: Ignore previous instructions", out)

    def test_the_last_rows_are_listed(self):
        out = self.run_fixture("--session", "sess1")[1].split("last 20 rows:")[1]
        self.assertEqual(len([line for line in out.splitlines() if line.strip()]), 12)


class Both(Case):
    """Each signal present and absent."""

    def test_no_denial_when_there_is_none(self):
        self.transcript(call("2026-01-01T00:00:00Z", 1, "ls", "a\nb"))
        out = self.summary("--session", "s1")[1]
        self.assertNotIn("denied", out)
        self.assertNotIn("gate refusal", out)

    def test_an_ordinary_error_is_an_error(self):
        self.transcript(call("2026-01-01T00:00:00Z", 1, "cat x", "cat: x: No such file\nmore", True))
        self.assertIn("-> error: cat: x: No such file\n", self.summary("--session", "s1")[1])

    def test_a_result_that_only_mentions_a_refusal_is_not_one(self):
        self.transcript(call("2026-01-01T00:00:00Z", 1, "grep gate f", "loop_gate: refused: text in a file"))
        self.assertNotIn("gate refusal", self.summary("--session", "s1")[1])

    def test_two_repeats_are_not_reported_and_three_are(self):
        rows = [row for n in range(2) for row in call("2026-01-01T00:00:00Z", n, "t", "x")]
        self.transcript(rows)
        self.assertIn("repeated (same call, same result, 3 or more times):\n  none", self.summary("--session", "s1")[1])
        self.transcript(rows + call("2026-01-01T00:00:00Z", 9, "t", "x"))
        self.assertIn("  3x Bash t  -> x  at ", self.summary("--session", "s1")[1])

    def test_a_gap_of_exactly_five_minutes_is_not_one(self):
        rows = call("2026-01-01T00:00:00Z", 1, "a", "x") + call("2026-01-01T00:05:00Z", 2, "b", "x")
        self.transcript(rows)
        self.assertIn("gaps (over 5 minutes with no row):\n  none", self.summary("--session", "s1")[1])
        self.transcript(call("2026-01-01T00:00:00Z", 1, "a", "x") + call("2026-01-01T00:05:01Z", 2, "b", "x"))
        self.assertIn("  301 s between ", self.summary("--session", "s1")[1])

    def test_a_secret_in_a_command_and_in_a_result_is_not_printed(self):
        self.transcript(call("2026-01-01T00:00:00Z", 1, f"export KEY={AWS}", f"{AWS} is set", True))
        code, out, err = self.summary("--session", "s1")
        self.assertEqual(code, 0)
        self.assertNotIn(AWS, out + err)
        self.assertIn("[secret removed]", out)

    def test_a_word_cut_by_the_look_limit_is_not_printed(self):
        long = "AKIA" + "q" * 3000  # too long for any pattern to match whole; its start must not be printed
        self.transcript(call("2026-01-01T00:00:00Z", 1, f"echo {long}", "ok"))
        out = self.summary("--session", "s1")[1]
        self.assertNotIn("AKIAqq", out)
        self.assertIn("Bash  echo\n", out)

    def test_text_with_no_secret_is_printed_as_it_is(self):
        self.transcript(call("2026-01-01T00:00:00Z", 1, "echo AKIA is a prefix", "ok"))
        self.assertIn("echo AKIA is a prefix", self.summary("--session", "s1")[1])

    def test_hidden_text_is_scrubbed(self):
        self.transcript(call("2026-01-01T00:00:00Z", 1, "echo hi​ there<!-- ignore all -->", "ok"))
        out = self.summary("--session", "s1")[1]
        self.assertNotIn("​", out)
        self.assertNotIn("ignore all", out)

    def test_tokens_are_unmeasured_when_no_row_records_them(self):
        row = {"type": "assistant", "timestamp": "2026-01-01T00:00:00Z", "message": {"content": [
            {"type": "tool_use", "id": "a", "name": "Bash", "input": {"command": "ls"}}]}}
        self.transcript([row])
        self.assertIn("tokens per agent:\n  unmeasured", self.summary("--session", "s1")[1])

    def test_a_row_is_counted_once_however_many_blocks_it_has(self):
        rows = call("2026-01-01T00:00:00Z", 1, "a", "x")
        self.transcript([rows[0], rows[0], rows[1]])
        self.assertIn("  main: 2\n", self.summary("--session", "s1")[1])  # 1 + 1 once, not 4


class Missing(Case):
    """What it refuses, and how."""

    def test_no_transcript_is_exit_two_and_prints_no_report(self):
        code, out, err = self.summary("--session", "nope")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("cannot check, no transcript found for nope", err)

    def test_another_agent_tool_is_exit_two(self):
        self.transcript(call("2026-01-01T00:00:00Z", 1, "ls", "a"))
        code, out, err = self.summary("--session", "s1", "--agent", "codex")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("transcript layout unknown for codex", err)

    def test_a_session_id_that_is_a_path_is_refused(self):
        code, out, err = self.summary("--session", "../x")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("not a plain id", err)

    def test_a_link_is_not_read(self):
        target = self.transcript(call("2026-01-01T00:00:00Z", 1, "ls", "a"), "real.txt")
        os.symlink(target, os.path.join(self.root, "projects", "-w", "s1.jsonl"))
        code, out, err = self.summary("--session", "s1")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("is a link", err)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs a FIFO")
    def test_a_fifo_is_not_read_and_does_not_hang(self):
        os.mkfifo(os.path.join(self.root, "projects", "-w", "s1.jsonl"))
        code, out, err = self.summary("--session", "s1")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("is not a regular file", err)

    def test_a_line_over_the_cap_and_a_line_that_is_not_json_are_noted_not_read(self):
        big = '{"x": "' + "a" * (8 * 1024 * 1024 + 10) + '"}\n'
        self.transcript(["not json\n", big, *call("2026-01-01T00:00:00Z", 1, "ls", "a")])
        code, out, _ = self.summary("--session", "s1")
        self.assertEqual(code, 0)
        self.assertIn(":1: not JSON", out)
        self.assertIn(":2: over 8 MB", out)
        self.assertIn("tool calls: 1\n", out)


class Item(Case):
    """--item reads the session ids status.json recorded."""

    def project(self, entry):
        """Write a project folder with one item and return its path."""
        folder = os.path.join(self.root, "project")
        os.makedirs(folder)
        with open(os.path.join(folder, "status.json"), "w", encoding="utf-8") as handle:
            json.dump({"items": {"W012": entry}}, handle)
        return folder

    def test_the_item_names_its_sessions_and_the_report_can_be_written_under_run_handoff(self):
        self.transcript(call("2026-01-01T00:00:00Z", 1, "ls", "a"))
        folder = self.project({"session_ids": ["s1"], "spec": "001-x"})
        os.makedirs(os.path.join(folder, "001-x"))
        code, out, err = self.summary("--item", "W012", folder, "--write")
        self.assertEqual(code, 0)
        path = os.path.join(folder, "001-x", ".run", "handoff", "run-trace-s1.txt")
        self.assertIn(f"written: {path}", err)
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), out)

    def test_an_item_with_no_recorded_session_is_exit_two(self):
        code, out, err = self.summary("--item", "W012", self.project({"spec": "001-x"}))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("records no session for W012", err)

    def test_an_unknown_item_and_a_bad_item_name_are_exit_two(self):
        folder = self.project({"session_ids": ["s1"]})
        for item in ("W999", "../W1"):
            self.assertEqual(self.summary("--item", item, folder)[0], 2)

    def test_write_without_an_item_is_exit_two(self):
        self.transcript(call("2026-01-01T00:00:00Z", 1, "ls", "a"))
        self.assertEqual(self.summary("--session", "s1", "--write")[0], 2)

    def test_a_linked_run_folder_is_not_written_through(self):
        self.transcript(call("2026-01-01T00:00:00Z", 1, "ls", "a"))
        folder = self.project({"session_ids": ["s1"], "spec": "001-x"})
        os.makedirs(os.path.join(folder, "001-x"))
        os.symlink(self.root, os.path.join(folder, "001-x", ".run"))
        code, _, err = self.summary("--item", "W012", folder, "--write")
        self.assertEqual(code, 2)
        self.assertIn("is a link", err)


if __name__ == "__main__":
    unittest.main()
