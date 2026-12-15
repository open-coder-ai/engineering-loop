"""Tests for the progress lines a running item session prints: their count, their content and what they never carry."""
import contextlib
import io
import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from helpers import MODELS, SCRIPTS

sys.path.insert(0, SCRIPTS)
import project_run  # noqa: E402
import project_run_session  # noqa: E402

SECRET = "password=abc"


def call(name, **given):
    """Return one stream-output line holding a single tool call."""
    return json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": given}]}})


# What a fake session prints: a secret in a command, in a text block and in a file's content, then a plain Read.
STREAM = [call("Bash", command=f"echo {SECRET}"),
          json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": SECRET}]}}),
          call("Write", file_path="src/notes.txt", content=SECRET),
          SECRET,
          call("Read", file_path="src/tally.py")]
AGENT = ("import sys, time\nfor line in sys.argv[2:]:\n    print(line, flush=True)\n"
         "time.sleep(float(sys.argv[1]))\n")
RUNNING = re.compile(r"^\[session\] session running \d+s, last activity \d+s ago, transcript \d+ KB(, last step: .+)?$")


class Unit(unittest.TestCase):
    """Progress on its own, with a clock the test sets."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.stem = os.path.join(self.tmp, "session-0001")
        self.clock = [100.0]
        patch = mock.patch.object(project_run_session.time, "monotonic", lambda: self.clock[0])
        patch.start()
        self.addCleanup(patch.stop)

    def lines_of(self, action):
        """Run an action with stdout caught; return the lines it printed."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            action()
        return out.getvalue().splitlines()

    def write_output(self, lines):
        """Put lines in the session's stdout file."""
        with open(self.stem + ".out", "w", encoding="utf-8") as handle:
            handle.write("".join(line + "\n" for line in lines))

    def test_a_line_comes_on_every_second_heartbeat_and_one_at_the_start_and_one_at_the_end(self):
        note = project_run_session.Progress(self.stem, "W001", "auto", 100.0, 7300.0)
        self.assertEqual(self.lines_of(note.start), ["[W001] session started, mode auto, time limit 2h00m00s"])
        printed = []
        for beat in range(1, 7):
            self.clock[0] += 30
            printed.append(self.lines_of(lambda: note.tick(100.0)))
        self.assertEqual([len(lines) for lines in printed], [0, 1, 0, 1, 0, 1])
        self.assertEqual(printed[1], ["[W001] session running 1m00s, last activity 1m00s ago, transcript 0 KB"])
        process = mock.Mock(returncode=0)
        self.assertEqual(self.lines_of(lambda: note.end(process, True)), ["[W001] session ended, exit 0, elapsed 3m00s"])
        self.assertEqual(self.lines_of(lambda: note.end(mock.Mock(returncode=-9), False)),
                         ["[W001] session ended, ended by the driver, elapsed 3m00s"])

    def test_a_closed_or_broken_stdout_does_not_end_the_session(self):
        note = project_run_session.Progress(self.stem, "W001", "auto", 100.0, 7300.0)
        closed = io.StringIO()
        closed.close()
        with contextlib.redirect_stdout(closed):
            note.start()
            note.end(mock.Mock(returncode=0), True)
        broken = mock.Mock()
        broken.write.side_effect = BrokenPipeError
        with contextlib.redirect_stdout(broken):
            note.start()

    def test_a_silent_session_shows_a_growing_last_activity_and_no_step(self):
        note = project_run_session.Progress(self.stem, "W001", "auto", 100.0, 7300.0)
        seen = []
        for beat in range(8):
            self.clock[0] += 30
            seen += self.lines_of(lambda: note.tick(100.0))
        ages = [re.search(r"last activity (\S+) ago", line).group(1) for line in seen]
        self.assertEqual(ages, ["1m00s", "2m00s", "3m00s", "4m00s"])
        self.assertTrue(all("last step" not in line for line in seen), seen)

    def test_the_size_is_what_the_watched_files_hold_and_the_last_step_is_the_last_tool_call(self):
        self.write_output([call("Edit", file_path="src/a.py"), call("Edit", file_path="src/tally.py")])
        note = project_run_session.Progress(self.stem, "W001", "auto", 100.0, 7300.0)
        note.tick(100.0)
        self.clock[0] += 275
        line = self.lines_of(lambda: note.tick(self.clock[0] - 25, (("a", 180 * 1024, 1), ("b", 2 * 1024, 1))))[0]
        self.assertEqual(line, "[W001] session running 4m35s, last activity 25s ago, transcript 182 KB, "
                               "last step: Edit src/tally.py")

    def test_a_step_is_cut_to_80_characters_and_a_path_with_odd_characters_is_left_out(self):
        self.write_output([call("Edit", file_path="src/" + "d" * 150)])
        self.assertEqual(len(project_run_session.Progress(self.stem, "W001", "auto", 0, 1).last_step()), 80)
        for path in (f"src/{SECRET}", "a,b", "a'b", "x\ny", "../" + "z" * 300, 5):
            self.write_output([call("Edit", file_path=path)])
            self.assertEqual(project_run_session.Progress(self.stem, "W001", "auto", 0, 1).last_step(), "Edit", path)

    def test_output_that_cannot_be_parsed_gives_no_step(self):
        note = project_run_session.Progress(self.stem, "W001", "auto", 0, 1)
        self.assertEqual(note.last_step(), "")  # no file
        for text in ("", "not json\n", "[1, 2]\n", '{"message": 5}\n', '{"result": "done"}\n',
                     json.dumps({"message": {"content": [{"type": "tool_use", "name": "bad name!"}]}}) + "\n"):
            with open(self.stem + ".out", "w", encoding="utf-8") as handle:
                handle.write(text)
            self.assertEqual(note.last_step(), "", text)


SID = "6c10ec8f-4129-47da-a649-f3909c399a4a"
TRANSCRIPT = [json.dumps({"type": "user", "sessionId": SID, "message": {"content": "x" * 3000}}),
              call("Bash", command=f"curl -H 'token: {SECRET}' http://x"),
              json.dumps({"type": "assistant", "sessionId": SID, "message": {"content": [
                  {"type": "text", "text": SECRET}, {"type": "tool_use", "name": "Edit", "input": {
                      "file_path": "src/tally.py", "old_string": SECRET, "new_string": SECRET}}]}})]


class Session(unittest.TestCase):
    """Fake sessions through run_session(), with a short heartbeat."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.root = os.path.join(self.tmp, "projects")
        for target, name, value in ((project_run, "HEARTBEAT", 0.1), (project_run, "projects_root", lambda: self.root),
                                    (project_run.uuid, "uuid4", lambda: SID)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.agent = os.path.join(self.tmp, "agent.py")
        with open(self.agent, "w", encoding="utf-8") as handle:
            handle.write(AGENT)

    def session(self, seconds, lines=(), stall=5):
        """Run one fake session; return what the driver printed and the item's entry."""
        command = " ".join([shlex.quote(sys.executable), shlex.quote(self.agent), str(seconds)]
                           + [shlex.quote(line) for line in lines])
        ctx = {"agent": "claude", "commands": ["git status"], "production": self.tmp,
               "sessions_dir": os.path.join(self.tmp, "sessions"), "specs": self.tmp, "agent_command": command,
               "status": os.path.join(self.tmp, "status.json"), "status_md": os.path.join(self.tmp, "status.md"),
               "cfg": {"hours": 1.0, "limits": {"sessions": None, "tokens": None, "hours": None},
                       "session_limits": {"turns": None, "usd": None}, "stall_minutes": stall}}
        status = {"project": "d", "branch": "b", "stopped": None, "session": None, "models": MODELS, "items": {},
                  "totals": {"started_at": project_run.now(), "sessions": 0, "sessions_measured": 0, "tokens": None,
                             "agent_runs": 0}}
        entry = {"elapsed": 0.0}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            finished = project_run.run_session(ctx, status, "p", entry)
        return out.getvalue().splitlines(), finished, entry

    def test_a_session_of_about_three_heartbeats_prints_its_start_its_progress_and_its_end(self):
        lines, finished, entry = self.session(0.35)
        self.assertTrue(finished)
        self.assertRegex(lines[0], r"^\[session\] session started, mode \w+, time limit 1h00m00s$")
        self.assertRegex(lines[-1], r"^\[session\] session ended, exit 0, elapsed \d+s$")
        self.assertTrue(1 <= len(lines) - 2 <= 2, lines)  # a line on every second of the two or three heartbeats
        for line in lines[1:-1]:
            self.assertRegex(line, RUNNING)
        self.assertGreater(entry["elapsed"], 0.3)

    def test_a_session_that_writes_nothing_still_prints_lines(self):
        lines, finished, _ = self.session(1.0)
        running = [line for line in lines if " running " in line]
        self.assertTrue(finished)
        self.assertGreaterEqual(len(running), 3, lines)
        for line in running:
            self.assertRegex(line, RUNNING)
            self.assertIn("transcript 0 KB", line)
            self.assertNotIn("last step", line)

    def test_a_session_that_stalls_ends_with_a_line_that_says_the_driver_ended_it(self):
        with mock.patch.object(project_run, "MINUTE", 0.3):
            lines, finished, entry = self.session(5.0, stall=1)
        self.assertFalse(finished)
        self.assertEqual(entry["stalled"], 1)
        self.assertRegex(lines[-1], r"^\[session\] session ended, ended by the driver, elapsed \d+s$")

    def test_the_last_step_is_named_and_a_secret_in_the_output_never_appears(self):
        lines, _, _ = self.session(0.6, STREAM)
        self.assertTrue(any(line.endswith("last step: Read src/tally.py") for line in lines), lines)
        self.assertNotIn("password", "\n".join(lines))
        self.assertNotIn("abc", "\n".join(lines))
        for line in lines:
            self.assertRegex(line, r"^\[session\] session (started|ended|running)\b")

    def test_a_claude_transcript_gives_the_size_and_the_last_step_and_never_the_secret(self):
        path = os.path.join(self.root, "C--work-demo", SID + ".jsonl")
        os.makedirs(os.path.dirname(path))
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("".join(line + "\n" for line in TRANSCRIPT))
        lines, _, _ = self.session(0.6)  # the agent prints nothing: the step can only come from the transcript
        running = [line for line in lines if " running " in line]
        self.assertTrue(running and all(line.endswith("transcript 3 KB, last step: Edit src/tally.py")
                                        for line in running), lines)
        self.assertNotIn("password", "\n".join(lines))
        with open(path, "a", encoding="utf-8") as handle:  # a Bash call last: the word only, never the command
            handle.write(TRANSCRIPT[1] + "\n{broken\n")
        lines, _, _ = self.session(0.6)
        self.assertTrue(any(line.endswith("last step: Bash") for line in lines), lines)
        self.assertNotIn("curl", "\n".join(lines))
        self.assertNotIn("password", "\n".join(lines))

    def test_a_secret_in_a_command_a_file_or_a_path_is_not_printed_but_the_tool_name_is(self):
        lines, _, _ = self.session(0.6, STREAM[:4])  # the last tool call is the Write of src/notes.txt
        self.assertTrue(any(line.endswith("last step: Write src/notes.txt") for line in lines), lines)
        lines, _, _ = self.session(0.6, [call("Bash", command=f"echo {SECRET}"), call("Edit", file_path=f"{SECRET}.py")])
        self.assertTrue(any(line.endswith("last step: Edit") for line in lines), lines)
        self.assertNotIn(SECRET, "\n".join(lines))
        self.assertNotIn("echo", "\n".join(lines))


if __name__ == "__main__":
    unittest.main()
