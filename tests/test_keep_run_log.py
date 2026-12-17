"""keep_run_log.py: the kept run log is a projection of fixed, strictly matched fields; free text never reaches it."""
import glob
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

from guard_fixtures import AWS, GITHUB
from helpers import SCRIPTS, run_script

sys.path.insert(0, SCRIPTS)
import keep_run_log  # noqa: E402

PLUGIN = os.path.dirname(SCRIPTS)

URL = "post" + "gres://admin:" + "hunter2" + "@db.internal/prod"
HOME = "/home/someone/work/secret-project"
FREE = {"output": GITHUB, "why": URL, "test": HOME + "/tests/test_x.py::T", "policy": AWS, "where": HOME,
        "path": HOME + "/a.py", "fix": "leak " + GITHUB, "findings_file": HOME + "/f.md", "reply": URL,
        "commit": HOME, "behaviour_text": GITHUB + " " + URL, "line": AWS, "read": HOME, "model": GITHUB}


class Case(unittest.TestCase):
    """A spec folder whose run log the test writes line by line."""

    def setUp(self):
        """Make a spec folder."""
        self.spec = tempfile.mkdtemp()
        self.addCleanup(lambda: shutil.rmtree(self.spec, ignore_errors=True))
        os.makedirs(os.path.join(self.spec, ".run"))

    def write(self, *events):
        """Write the events as the run log."""
        with open(os.path.join(self.spec, ".run", "run-log.jsonl"), "w", encoding="utf-8") as handle:
            for event in events:
                handle.write((event if isinstance(event, str) else json.dumps(event, sort_keys=True)) + "\n")

    def keep(self):
        """Run the script and return (exit code, stdout, stderr)."""
        return run_script("keep_run_log.py", self.spec)

    def kept(self):
        """Return the kept file's text, or None when it was not written."""
        path = os.path.join(self.spec, "run-log.jsonl")
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as handle:
            return handle.read()


class Projection(Case):
    """Only the whitelisted fields survive."""

    def test_free_text_in_every_field_never_reaches_the_kept_file(self):
        self.write({"kind": "red", "time": "2026-12-09T01:02:00Z", "stage": "build", "task": "T01", **FREE},
                   {"kind": "refusal", "time": "2026-12-09T01:03:00Z", "stage": "build", "agent": "implementer-agent",
                    "rounds": 2, **FREE})
        code, out, err = self.keep()
        self.assertEqual(code, 0, err)
        text = self.kept()
        for secret in (GITHUB, URL, HOME, AWS, "hunter2", "/home/"):
            self.assertNotIn(secret, text)
            self.assertNotIn(secret, out)
        rows = [json.loads(line) for line in text.splitlines()]
        self.assertEqual(rows[0], {"kind": "red", "stage": "build", "task": "T01", "time": "2026-12-09T01:02:00Z"})
        self.assertEqual(rows[1]["rounds"], 2)
        self.assertEqual(rows[1]["agent"], "implementer-agent")

    def test_counts_and_flags_are_kept_and_the_file_is_byte_stable(self):
        event = {"kind": "agent", "time": "2026-12-09T01:02:00Z", "stage": "build", "agent": "builder-agent",
                 "task": "T02", "blocking": 1, "non_blocking": 3, "tokens": 1200, "wrong_report": True}
        self.write(event, event)
        self.assertEqual(self.keep()[0], 0)
        first = self.kept()
        os.remove(os.path.join(self.spec, "run-log.jsonl"))
        self.assertEqual(self.keep()[0], 0)
        self.assertEqual(self.kept(), first)
        self.assertEqual(json.loads(first.splitlines()[0]), event)
        self.assertEqual(len(first.splitlines()), 2)

    def test_a_log_written_by_the_recorder_is_kept(self):
        for args in (("stage", "--stage", "ship"), ("fix-round", "--stage", "ship")):
            self.assertEqual(run_script("collect_run_summary.py", "record", self.spec, *args)[0], 0)
        code, out, err = self.keep()
        self.assertEqual(code, 0, err)
        self.assertEqual([json.loads(line)["kind"] for line in self.kept().splitlines()], ["stage", "fix-round"])

    def test_the_run_log_is_left_where_it_was(self):
        self.write({"kind": "stage", "stage": "ship", "time": "2026-12-09T01:02:00Z"})
        path = os.path.join(self.spec, ".run", "run-log.jsonl")
        with open(path, encoding="utf-8") as handle:
            before = handle.read()
        self.keep()
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before)


class EveryShippedAgent(Case):
    """Every agent a real run records is kept: the shipped agent files are the source."""

    def test_a_log_with_each_shipped_agent_name_is_kept_whole(self):
        names = sorted(re.sub(r"\.md$", "", os.path.basename(path)) for path in glob.glob(
            os.path.join(PLUGIN, "skills", "*", "agents", "*.md")))
        self.assertGreaterEqual(len(names), 11)
        self.write(*[{"kind": "agent", "time": "2026-12-09T01:02:00Z", "stage": "build", "agent": name}
                     for name in names])
        code, out, err = self.keep()
        self.assertEqual(code, 0, err)
        self.assertEqual([json.loads(line)["agent"] for line in self.kept().splitlines()], names)

    def test_the_allowed_names_are_exactly_the_shipped_agent_files(self):
        names = {re.sub(r"\.md$", "", os.path.basename(path)) for path in glob.glob(
            os.path.join(PLUGIN, "skills", "*", "agents", "*.md"))}
        self.assertEqual(set(keep_run_log.AGENTS), names)


class Refusals(Case):
    """A kept field that does not match its pattern stops the script with exit 2 and one line, and writes nothing."""

    def refused(self, event):
        """Assert exit 2, one stderr line that holds no value, and no kept file."""
        self.write({"kind": "stage", "stage": "ship", "time": "2026-12-09T01:02:00Z"}, event)
        code, out, err = self.keep()
        self.assertEqual(code, 2, (out, err))
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIsNone(self.kept())
        return err

    def test_a_kept_field_with_a_secret_shaped_value_is_refused_without_printing_it(self):
        for field in ("stage", "kind", "time"):
            err = self.refused({"kind": "stage", "stage": "ship", "time": "2026-12-09T01:02:00Z", field: GITHUB})
            self.assertNotIn(GITHUB, err)
            self.assertIn(field, err)

    def test_a_time_in_the_form_from_before_rfc_3339_is_refused_with_a_message_that_says_so(self):
        err = self.refused({"kind": "stage", "stage": "ship", "time": "2026-12-09 01:02 UTC"})
        self.assertIn("before run-log times became RFC 3339", err)
        self.assertIn("start a new run", err)
        self.assertIn("line 2", err)

    def test_a_log_mixing_old_and_new_times_is_refused_whole_at_the_old_line(self):
        self.write({"kind": "stage", "stage": "ship", "time": "2026-12-09T01:02:00Z"},
                   {"kind": "stage", "stage": "ship", "time": "2026-12-09 01:03 UTC"})
        code, out, err = self.keep()
        self.assertEqual(code, 2, (out, err))
        self.assertIn("line 2", err)
        self.assertIn("before run-log times became RFC 3339", err)
        self.assertIsNone(self.kept())

    def test_an_agent_or_task_that_is_not_a_known_name_is_kept_as_other_and_never_written_or_printed(self):
        phrases = ("my-password-is-hunter", "password-is-correct-horsebattery", "orchestrator", "explorer", "zzq-agent",
                   GITHUB, "Builder-Agent")
        self.write(*[{"kind": "agent", "time": "2026-12-09T01:02:00Z", "stage": "build", "agent": phrase,
                      "task": "T01-" + phrase} for phrase in phrases])
        code, out, err = self.keep()
        self.assertEqual(code, 0, err)
        text = self.kept()
        for phrase in phrases:
            self.assertNotIn(phrase, text + out + err)
        rows = [json.loads(line) for line in text.splitlines()]
        self.assertEqual([(row["agent"], row["task"]) for row in rows], [("other", "other")] * len(phrases))

    def test_a_log_built_by_the_recorder_with_an_orchestrator_refusal_and_an_explorer_skip_is_kept(self):
        for args in (("refusal", "--stage", "build", "--policy", "p", "--agent", "orchestrator", "--where", "commit"),
                     ("skip", "--stage", "plan", "--agent", "explorer", "--why", "my-password-is-hunter"),
                     ("start", "--stage", "build", "--agent", "my-password-is-hunter", "--model", "inherit"),
                     ("start", "--stage", "build", "--agent", "builder-agent", "--model", "inherit")):
            code, _, err = run_script("collect_run_summary.py", "record", self.spec, *args)
            self.assertEqual(code, 0, err)
        code, out, err = self.keep()
        self.assertEqual(code, 0, err)
        text = self.kept()
        for phrase in ("orchestrator", "explorer", "hunter", "commit", "my-password"):
            self.assertNotIn(phrase, text)
        self.assertEqual([json.loads(line).get("agent") for line in text.splitlines()],
                         ["other", "other", "other", "builder-agent"])

    def test_a_stage_or_kind_outside_the_closed_sets_is_refused(self):
        self.refused({"kind": "agent", "stage": "my-secret-phrase", "agent": "builder-agent"})
        self.refused({"kind": "my-secret-phrase", "stage": "build"})

    def test_wrong_report_must_be_exactly_true(self):
        for value in ("yes", 1, "true", False, None, [True]):
            self.refused({"kind": "agent", "time": "2026-12-09T01:02:00Z", "wrong_report": value})

    def test_unicode_digits_are_not_digits_in_a_task_a_time_or_a_count(self):
        for field, value in (("time", "\u0662026-12-09T01:02:00Z"), ("tokens", "\u0661")):
            self.refused({"kind": "stage", "stage": "ship", field: value})
        self.write({"kind": "stage", "stage": "ship", "task": "T\u0967\u0968"})
        self.assertEqual(self.keep()[0], 0)
        self.assertEqual(json.loads(self.kept())["task"], "other")

    def test_a_spec_folder_that_cannot_be_written_stops_with_one_line_not_a_traceback(self):
        self.write({"kind": "stage", "stage": "ship", "time": "2026-12-09T01:02:00Z"})
        with mock.patch("tempfile.mkstemp", side_effect=PermissionError("denied")):
            with self.assertRaises(SystemExit) as stopped:
                keep_run_log.keep(self.spec)
        self.assertEqual(stopped.exception.code, 2)
        self.assertIsNone(self.kept())
        missing = os.path.join(self.spec, "nowhere")
        self.assertEqual(run_script("keep_run_log.py", missing)[0], 2)
        self.assertEqual(run_script("keep_run_log.py", os.path.join(self.spec, ".run", "run-log.jsonl"))[0], 2)

    def test_a_negative_or_long_integer_the_recorder_accepted_is_dropped_from_its_record_and_the_log_is_kept(self):
        ok = ("question", "--count", "2")
        log = os.path.join(self.spec, ".run", "run-log.jsonl")
        os.makedirs(os.path.dirname(log), exist_ok=True)
        with open(log, "a", encoding="utf-8") as handle:  # the recorder now refuses a count below 1: a log from before has one
            handle.write('{"count": -1, "kind": "question", "time": "2026-12-17T00:00:00Z"}\n')
        for args in (("question", "--count", "1234567890123"),
                     ("task", "--task", "T01", "--path", "a.py", "--declared", "-1", "--actual", "-5"),
                     ("refusal", "--stage", "build", "--policy", "p", "--agent", "builder-agent", "--where", "commit",
                      "--rounds", "-2"),
                     ("agent", "--stage", "build", "--agent", "builder-agent", "--tokens", "99999999999999"), ok):
            code, _, err = run_script("collect_run_summary.py", "record", self.spec, *args)
            self.assertEqual(code, 0, (args, err))
        code, out, err = self.keep()
        self.assertEqual(code, 0, (out, err))
        rows = [json.loads(line) for line in self.kept().splitlines()]
        self.assertEqual(len(rows), 6)
        for row in rows:
            for field in ("count", "declared", "actual", "rounds", "tokens"):
                if row["kind"] != "question" or row.get("count") != 2:
                    self.assertNotIn(field, row)
        self.assertEqual(rows[-1]["count"], 2)
        for number in ("1234567890123", "99999999999999"):
            self.assertNotIn(number, self.kept() + out)
        self.assertFalse([value for row in rows for value in row.values() if isinstance(value, int) and value < 0])
        self.assertEqual(rows[2]["task"], "T01")

    def test_a_count_that_is_not_a_plain_number_is_refused(self):
        for value in ("5", 1.5, True, False, None, [1], {"a": 1}):
            self.refused({"kind": "agent", "time": "2026-12-09T01:02:00Z", "blocking": value})

    def test_a_line_that_is_not_a_json_object_is_refused(self):
        for line in ("not json", "[1]", '"x"'):
            self.write(line)
            code, _, err = self.keep()
            self.assertEqual(code, 2)
            self.assertIsNone(self.kept())

    def test_a_missing_run_log_or_a_record_with_no_kind_is_refused(self):
        self.assertEqual(self.keep()[0], 2)
        self.write({"stage": "ship"})
        self.assertEqual(self.keep()[0], 2)

    def test_a_refusal_leaves_an_earlier_kept_file_alone(self):
        self.write({"kind": "stage", "stage": "ship", "time": "2026-12-09T01:02:00Z"})
        self.assertEqual(self.keep()[0], 0)
        first = self.kept()
        self.write({"kind": "stage", "stage": GITHUB})
        self.assertEqual(self.keep()[0], 2)
        self.assertEqual(self.kept(), first)


if __name__ == "__main__":
    unittest.main()
