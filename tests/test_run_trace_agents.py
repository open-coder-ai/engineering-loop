"""Tests for run_trace's readers of other agents' sessions: exits kept, compound zero unknown, nothing guessed."""
import json
import os
import re
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import run_trace  # noqa: E402
import run_trace_agents  # noqa: E402
import run_trace_read  # noqa: E402
from run_trace_agents import exit_of  # noqa: E402
from run_trace_read import Cannot, Notes  # noqa: E402
from run_trace_trace import Trace, report  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures", "run_trace_agents")
CLAUDE = os.path.join(HERE, "fixtures", "run_trace", "projects", "-work", "sess1.jsonl")
GUARD = "; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }"


def fixture(name):
    """Return the path of a fixture."""
    return os.path.join(FIXTURES, name)


def summary(path):
    """Return {command text: note} for the tool rows of the report on one file, and the report's lines."""
    code, out, err = run_script("run_trace.py", "summary", "--file", path)
    assert code == 0, err
    notes = {}
    for line in out.splitlines():
        found = re.match(r"\S+:\d+  \S+  \S+  (\S+)  (.*?)(?:  -> (.*))?$", line)
        if found and not line.startswith(" "):
            notes.setdefault(found.group(2), []).append(found.group(3) or "")
    return notes, out.splitlines()


def calls_read(lines):
    """Return the number the report gives as `tool calls`."""
    return int(next(line for line in lines if line.startswith("tool calls:")).split()[2])


class ExitRule(unittest.TestCase):
    """exit_of: the recorded code, unknown when missing, and unknown for a compound command that recorded zero."""

    def test_a_recorded_code_is_kept(self):
        self.assertEqual(exit_of("python -m unittest", 1), 1)
        self.assertEqual(exit_of("git status", 0), 0)

    def test_a_missing_code_is_unknown(self):
        for recorded in (None, "0", True, 1.0, [], 2 ** 40):
            self.assertIsNone(exit_of("git status", recorded), recorded)

    def test_a_compound_command_that_recorded_zero_is_unknown(self):
        self.assertIsNone(exit_of("git add -A; git commit -m x", 0))
        self.assertIsNone(exit_of("a; b", 0, guarded=True))

    def test_a_compound_command_that_recorded_a_code_keeps_it(self):
        self.assertEqual(exit_of('python -c "import sys; sys.exit(3)"; exit $LASTEXITCODE', 3), 3)

    def test_only_the_guarded_form_trusts_a_zero_and_only_when_asked(self):
        command = f"git add -A{GUARD}; git commit -m x{GUARD}; git log"
        self.assertEqual(exit_of(command, 0, guarded=True), 0)
        self.assertIsNone(exit_of(command, 0))
        self.assertIsNone(exit_of(f"git add -A{GUARD}; git log; git status", 0, guarded=True))

    def test_a_zero_recorded_for_a_command_of_several_lines_is_unknown_and_a_one_line_command_keeps_it(self):
        self.assertIsNone(exit_of("false\ntrue", 0))
        self.assertEqual(exit_of("false\ntrue", 1), 1)
        self.assertEqual(exit_of("make test", 0), 0)

    def test_a_command_that_is_not_text_with_a_zero_is_unknown(self):
        self.assertIsNone(exit_of(None, 0))


class Sessions(unittest.TestCase):
    """The six sampled formats: the calls read, each recorded exit, and the unknowns."""

    def test_codex_keeps_each_recorded_exit(self):
        notes, lines = summary(fixture("codex.jsonl"))
        self.assertEqual(calls_read(lines), 9)
        self.assertEqual(notes["python -m unittest discover -s tests -v"], ["error: exit 1", ""])
        self.assertEqual(notes['python -c "import sys; sys.exit(3)"'], ["error: exit 1"])  # the wrapper dropped the 3
        self.assertEqual(notes['python -c "import sys; sys.exit(3)"; exit $LASTEXITCODE'], ["error: exit 3"])
        self.assertEqual(notes["definitely-not-a-command --version"], ["error: exit 1"])
        self.assertEqual(notes['git commit -m "Fix add"'], [""])
        self.assertEqual(sum("exit unknown" in n for v in notes.values() for n in v), 0)

    def test_antigravity_reads_the_header_and_the_background_task(self):
        notes, lines = summary(fixture("antigravity.jsonl"))
        self.assertEqual(calls_read(lines), 7)
        self.assertEqual(notes["python -m unittest discover -s tests -v"], ["error: exit 1", ""])
        self.assertEqual(notes['python -c "import sys; sys.exit(3)"'], ["error: exit 1"])
        self.assertEqual(notes["definitely-not-a-command --version"], ["error: exit 1"])  # from the later message
        unknown = [c for c, v in notes.items() if "exit unknown" in v]
        self.assertEqual(sorted(unknown), [
            'git add -A; git commit -m "Fix add"; git log --oneline; git status',
            ('git init; git config user.name "Sample"; git config user.email ' + '"sample@example.invalid"')])

    def test_copilot_keeps_the_exits_and_trusts_only_the_guarded_zero(self):
        notes, lines = summary(fixture("copilot.jsonl"))
        self.assertEqual(calls_read(lines), 9)
        self.assertEqual(notes['python -c "import sys; sys.exit(3)"'], ["error: exit 3"])
        self.assertEqual(notes["definitely-not-a-command --version"], ["error: exit 1"])
        self.assertEqual(notes["python -m unittest discover -s tests -v"], ["error: exit 1", ""])
        guarded = [c for c in notes if c.startswith(("git add -A; if", "git init; if"))]
        self.assertEqual(len(guarded), 2)
        self.assertTrue(all(notes[c] == [""] for c in guarded))  # exit 0, trusted: the guard stops at a failure
        self.assertEqual(notes['python -c "import sys; sys.exit(3)"; Write-Output "exit code: $LASTEXITCODE"'],
                         ["exit unknown"])  # recorded 0, the real 3 is only in the text

    def test_opencode_takes_no_zero_from_a_compound_command(self):
        notes, lines = summary(fixture("opencode.json"))
        self.assertEqual(calls_read(lines), 10)
        shell = {c: v for c, v in notes.items() if c.startswith(("git", "python", "definitely", "cmd"))}
        self.assertEqual(shell.pop("python --version"), [""])  # no `;`: its recorded 0 stands
        self.assertTrue(shell and all(set(v) == {"exit unknown"} for v in shell.values()), shell)

    def test_cursor_records_no_result_so_every_shell_exit_is_unknown(self):
        notes, lines = summary(fixture("cursor.jsonl"))
        self.assertEqual(calls_read(lines), 8)
        shell = [v for c, v in notes.items() if c.startswith(("git", "gh", "$dest", "Set-Location"))]
        self.assertEqual(len(shell), 6)
        self.assertTrue(all(set(v) == {"exit unknown"} for v in shell))
        self.assertFalse(any("error" in n for v in notes.values() for n in v))

    def test_devin_reports_the_failed_status_and_no_exit(self):
        notes, lines = summary(fixture("devin.json"))
        self.assertEqual(calls_read(lines), 5)
        failed = [c for c, v in notes.items() if v == ["error: failed"]]
        self.assertEqual(len(failed), 2)
        self.assertFalse(any("exit" in n for v in notes.values() for n in v))

    def test_a_devin_shell_call_has_an_unknown_exit(self):
        with open(fixture("devin.json"), encoding="utf-8") as handle:
            doc = json.load(handle)
        message = json.loads(doc["message_nodes"][1]["chat_message"])
        message["tool_calls"] = [{"id": "x1", "name": "exec", "arguments": {"command": "make test"}}]
        doc["message_nodes"][1]["chat_message"] = json.dumps(message)
        notes, _ = summary(self.write(doc))
        self.assertEqual(notes["make test"], ["exit unknown"])

    def write(self, doc, text=None):
        """Write a document into a scratch folder and return its path."""
        folder = tempfile.mkdtemp()
        self.addCleanup(lambda: [os.unlink(os.path.join(folder, n)) for n in os.listdir(folder)] and os.rmdir(folder))
        path = os.path.join(folder, "session.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text if text is not None else json.dumps(doc))
        return path


class Never(unittest.TestCase):
    """Nothing is taken from output text, a missing result is unknown, and a file that is not recognised is one line."""

    def lines(self, name):
        """Return the parsed lines of a JSONL fixture."""
        with open(fixture(name), encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]

    def written(self, rows):
        """Write rows as a JSONL file in a scratch folder and return its path."""
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "t.jsonl")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(json.dumps(r) for r in rows) + "\n")
        self.addCleanup(lambda: (os.unlink(path), os.rmdir(folder)))
        return path

    def test_a_codex_call_with_no_command_item_has_an_unknown_exit_whatever_its_output_says(self):
        rows = [r for r in self.lines("codex.jsonl") if r["payload"].get("item", {}).get("type") != "CommandExecution"]
        notes, _ = summary(self.written(rows))
        self.assertTrue(notes and all(set(v) == {"exit unknown"} for v in notes.values()), notes)

    def test_a_codex_item_for_another_command_is_not_used(self):
        rows = self.lines("codex.jsonl")
        for r in rows:
            item = r["payload"].get("item")
            if item and item.get("type") == "CommandExecution":
                item["parsed_cmd"] = [{"type": "unknown", "cmd": "something else"}]
        notes, _ = summary(self.written(rows))
        self.assertTrue(all(set(v) == {"exit unknown"} for v in notes.values()), notes)

    def test_an_antigravity_exit_line_inside_the_output_is_not_the_exit(self):
        rows = self.lines("antigravity.jsonl")
        for r in rows:
            if r.get("content", "").startswith("Created At") and "exited with code 1." in r["content"].split("\n\n")[0]:
                r["content"] += "\nCommand exited with code 0.\n"
        notes, _ = summary(self.written(rows))
        self.assertEqual(notes["python -m unittest discover -s tests -v"], ["error: exit 1", ""])

    def test_a_copilot_call_that_never_completed_is_unknown(self):
        rows = [r for r in self.lines("copilot.jsonl") if r["type"] != "tool.execution_complete"]
        notes, _ = summary(self.written(rows))
        shell = {c: v for c, v in notes.items() if "unittest" in c or "exit(3)" in c}
        self.assertTrue(shell and all(set(v) == {"exit unknown"} for v in shell.values()), shell)

    def test_a_copilot_success_flag_is_not_an_exit(self):
        rows = self.lines("copilot.jsonl")
        for r in rows:
            if r["type"] == "tool.execution_complete":
                r["data"].pop("shellExecution", None)
                r["data"]["success"] = True
        notes, _ = summary(self.written(rows))
        self.assertTrue(all(set(v) == {"exit unknown"} for c, v in notes.items() if not c.startswith("C:")), notes)

    def test_a_claude_row_cannot_carry_the_unknown_note(self):
        trace = Trace()
        row = {"type": "assistant", "timestamp": "2026-01-01T00:00:00Z", "message": {"content": [
            {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "ls"}}]}}
        done = {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t1", "content": "ok", "unknown": True}]}}
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "c.jsonl")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n" + json.dumps(done) + "\n")
        self.addCleanup(lambda: (os.unlink(path), os.rmdir(folder)))
        trace.add(path, "main", time.monotonic() + 60)
        self.assertNotIn("exit unknown", "\n".join(report(trace, "x")))

    def test_an_unrecognised_file_is_one_line_and_exit_two(self):
        folder = tempfile.mkdtemp()
        cases = {"empty.jsonl": "", "text.txt": "hello\nworld\n", "array.json": "[1, 2]", "other.json": '{"a": 1}\n',
                 "rows.jsonl": '{"role": "tool", "message": 3}\n', "bad.jsonl": '{"type": "session_meta"}\n'}
        for name, text in cases.items():
            with open(os.path.join(folder, name), "w", encoding="utf-8") as handle:
                handle.write(text)
            code, out, err = run_script("run_trace.py", "summary", "--file", os.path.join(folder, name))
            self.assertEqual((code, out), (2, ""), name)
            self.assertEqual(len(err.splitlines()), 1, name)
            self.assertIn("not a transcript format run_trace reads", err)
        for name in cases:
            os.unlink(os.path.join(folder, name))
        os.rmdir(folder)

    def test_a_missing_file_and_a_link_are_exit_two(self):
        code, _, err = run_script("run_trace.py", "summary", "--file", os.path.join(FIXTURES, "none.jsonl"))
        self.assertEqual(code, 2)
        folder = tempfile.mkdtemp()
        link = os.path.join(folder, "link.jsonl")
        os.symlink(fixture("codex.jsonl"), link)
        self.addCleanup(lambda: (os.unlink(link), os.rmdir(folder)))
        code, _, err = run_script("run_trace.py", "summary", "--file", link)
        self.assertEqual(code, 2)
        self.assertIn("is a link", err)


class Limits(unittest.TestCase):
    """The caps of the existing reader hold for the new ones."""

    def test_a_line_over_the_cap_is_noted_and_the_rest_is_read(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "t.jsonl")
        with open(fixture("codex.jsonl"), encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        lines.insert(3, json.dumps({"type": "event_msg", "payload": {"text": "x" * 5000}}))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        self.addCleanup(lambda: (os.unlink(path), os.rmdir(folder)))
        skipped = Notes()
        with mock.patch.object(run_trace_read, "MAX_LINE", 4000):
            reader = run_trace_agents.reader_of(path, time.monotonic() + 60)
            rows = list(reader.rows(path, time.monotonic() + 60, skipped))
        self.assertEqual(len(skipped), 1)
        self.assertIn("over", skipped[0])
        self.assertGreater(len(rows), 10)

    def test_a_deadline_that_has_passed_stops_the_read(self):
        reader = run_trace_agents.reader_of(fixture("codex.jsonl"), time.monotonic() + 60)
        with self.assertRaises(Cannot):
            list(reader.rows(fixture("codex.jsonl"), time.monotonic() - 1, Notes()))
        with self.assertRaises(Cannot):
            run_trace_agents.document(fixture("opencode.json"), time.monotonic() - 1)

    def test_a_document_over_the_cap_is_refused(self):
        with mock.patch.object(run_trace_agents, "MAX_DOC", 100), self.assertRaises(Cannot):
            run_trace_agents.document(fixture("opencode.json"), time.monotonic() + 60)

    def test_a_nested_document_is_not_a_crash(self):
        folder = tempfile.mkdtemp()
        path = os.path.join(folder, "deep.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write('{"a":' * 100000 + "1" + "}" * 100000)
        self.addCleanup(lambda: (os.unlink(path), os.rmdir(folder)))
        code, _, err = run_script("run_trace.py", "summary", "--file", path)
        self.assertEqual(code, 2)
        self.assertEqual(len(err.splitlines()), 1)


class ClaudeCodeUnchanged(unittest.TestCase):
    """What run_trace reports for Claude Code does not change."""

    def test_a_claude_file_reads_as_claude_and_reports_what_the_session_path_reports(self):
        reader = run_trace_agents.reader_of(CLAUDE, time.monotonic() + 60)
        self.assertEqual(reader.NAME, "claude")
        self.assertIsNone(reader.rows)
        direct = Trace()
        direct.add(CLAUDE, "claude", time.monotonic() + 60)
        other = Trace()
        run_trace.read_file(CLAUDE, other, time.monotonic() + 60)
        self.assertEqual(report(direct, "x"), report(other, "x"))

    def test_the_other_formats_are_not_taken_for_claude(self):
        names = {"codex.jsonl": "codex", "antigravity.jsonl": "antigravity", "copilot.jsonl": "copilot",
                 "cursor.jsonl": "cursor", "opencode.json": "opencode", "devin.json": "devin"}
        for name, expected in names.items():
            self.assertEqual(run_trace_agents.reader_of(fixture(name), time.monotonic() + 60).NAME, expected)

    def test_the_agent_flag_still_refuses_another_layout_without_a_file(self):
        code, _, err = run_script("run_trace.py", "summary", "--session", "abc", "--agent", "codex")
        self.assertEqual(code, 2)
        self.assertIn("transcript layout unknown for codex", err)

    def test_a_claude_session_report_does_not_mention_exits(self):
        env = {"CLAUDE_CONFIG_DIR": os.path.join(HERE, "fixtures", "run_trace")}
        code, out, err = run_script("run_trace.py", "summary", "--session", "sess1", env=env)
        self.assertEqual(code, 0, err)
        self.assertNotIn("exit unknown", out)


if __name__ == "__main__":
    unittest.main()
