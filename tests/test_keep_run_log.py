"""keep_run_log.py: the kept run log is a projection of fixed, strictly matched fields; free text never reaches it."""
import json
import os
import shutil
import tempfile
import unittest

from guard_fixtures import AWS, GITHUB
from helpers import run_script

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
        self.write({"kind": "red", "time": "2026-12-09 01:02 UTC", "stage": "build", "task": "T01", **FREE},
                   {"kind": "refusal", "time": "2026-12-09 01:03 UTC", "stage": "build", "agent": "implementer-agent",
                    "rounds": 2, **FREE})
        code, out, err = self.keep()
        self.assertEqual(code, 0, err)
        text = self.kept()
        for secret in (GITHUB, URL, HOME, AWS, "hunter2", "/home/"):
            self.assertNotIn(secret, text)
            self.assertNotIn(secret, out)
        rows = [json.loads(line) for line in text.splitlines()]
        self.assertEqual(rows[0], {"kind": "red", "stage": "build", "task": "T01", "time": "2026-12-09 01:02 UTC"})
        self.assertEqual(rows[1]["rounds"], 2)
        self.assertEqual(rows[1]["agent"], "implementer-agent")

    def test_counts_and_flags_are_kept_and_the_file_is_byte_stable(self):
        event = {"kind": "agent", "time": "2026-12-09 01:02 UTC", "stage": "build", "agent": "builder-agent",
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
        self.write({"kind": "stage", "stage": "ship", "time": "2026-12-09 01:02 UTC"})
        path = os.path.join(self.spec, ".run", "run-log.jsonl")
        with open(path, encoding="utf-8") as handle:
            before = handle.read()
        self.keep()
        with open(path, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), before)


class Refusals(Case):
    """A kept field that does not match its pattern stops the script with exit 2 and one line, and writes nothing."""

    def refused(self, event):
        """Assert exit 2, one stderr line that holds no value, and no kept file."""
        self.write({"kind": "stage", "stage": "ship", "time": "2026-12-09 01:02 UTC"}, event)
        code, out, err = self.keep()
        self.assertEqual(code, 2, (out, err))
        self.assertEqual(len(err.strip().splitlines()), 1, err)
        self.assertIsNone(self.kept())
        return err

    def test_a_kept_field_with_a_secret_shaped_value_is_refused_without_printing_it(self):
        for field in ("agent", "stage", "kind", "task", "time"):
            err = self.refused({"kind": "stage", "stage": "ship", "time": "2026-12-09 01:02 UTC", field: GITHUB})
            self.assertNotIn(GITHUB, err)
            self.assertIn(field, err)

    def test_a_count_that_is_not_a_plain_number_is_refused(self):
        for value in ("5", -1, 1.5, True, [1], 10 ** 12):
            self.refused({"kind": "agent", "time": "2026-12-09 01:02 UTC", "blocking": value})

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
        self.write({"kind": "stage", "stage": "ship", "time": "2026-12-09 01:02 UTC"})
        self.assertEqual(self.keep()[0], 0)
        first = self.kept()
        self.write({"kind": "stage", "stage": GITHUB})
        self.assertEqual(self.keep()[0], 2)
        self.assertEqual(self.kept(), first)


if __name__ == "__main__":
    unittest.main()
