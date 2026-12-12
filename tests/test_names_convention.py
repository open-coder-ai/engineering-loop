"""S10b: the names the loop writes follow one convention: outcome words, RFC 3339 UTC times, Conventional Commit subjects."""
import glob
import json
import os
import re
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import check_backlog  # noqa: E402
import keep_run_log  # noqa: E402
import loop_paths  # noqa: E402

RFC_3339_UTC = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")
CONVENTIONAL = re.compile(r"^(feat|fix|build|chore|ci|docs|style|refactor|perf|test|revert)(\([a-z]+\))?: \S")
OLD_WORDS = re.compile(r"\b(PASS|FAIL|SKIP)\b")
SAMPLE = {"what": "started", "name": "n", "feature": "csv-export", "project": "demo", "label": "specs",
          "was": "001", "source": "a", "target": "b"}


class Times(unittest.TestCase):
    """Every time a script writes is RFC 3339 UTC, and a reader takes that form back."""

    def test_the_helpers_write_the_utc_form(self):
        self.assertRegex(loop_paths.utc_now(), RFC_3339_UTC)
        self.assertRegex(loop_paths.utc_now(fraction=True), r"^[0-9T:-]{19}\.[0-9]{6}Z\Z")
        self.assertRegex(check_backlog.stamp(), RFC_3339_UTC)

    def test_a_written_time_is_read_back_with_its_zone(self):
        read = loop_paths.parse_utc(loop_paths.utc_now())
        self.assertEqual(read.utcoffset().total_seconds(), 0)
        self.assertEqual(loop_paths.parse_utc("2026-12-11T02:20:00Z").isoformat(), "2026-12-11T02:20:00+00:00")

    def test_the_fraction_form_sorts_as_text_in_time_order(self):
        first, second = loop_paths.utc_now(fraction=True), loop_paths.utc_now(fraction=True)
        self.assertLessEqual(first, second)

    def test_the_kept_run_log_takes_the_new_form_and_refuses_the_old(self):
        self.assertTrue(keep_run_log.TIME.match("2026-12-11T02:20:00Z"))
        self.assertIsNone(keep_run_log.TIME.match("2026-12-11 02:20 UTC"))
        self.assertIsNone(keep_run_log.TIME.match("2026-12-11T02:20:00+00:00"))

    def test_no_script_writes_a_local_offset_time(self):
        for path in glob.glob(os.path.join(SCRIPTS, "*.py")):
            if os.path.basename(path).startswith("run_trace"):
                continue  # reads other tools' timestamps; writes none
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            self.assertNotIn(".astimezone().isoformat", text, path)
            self.assertNotIn('"%Y-%m-%d %H:%M UTC"', text, path)


class Subjects(unittest.TestCase):
    """Every commit subject a script writes is a Conventional Commit, from the data file."""

    def test_every_key_makes_a_conventional_subject(self):
        with open(loop_paths.SUBJECTS, encoding="utf-8") as handle:
            table = json.load(handle)
        self.assertTrue(table["text"])
        for key in table["text"]:
            self.assertRegex(loop_paths.subject(key, **SAMPLE), CONVENTIONAL, key)

    def test_no_script_hard_codes_a_commit_message(self):
        hard_coded = re.compile(r'"-m",\s*f?"')
        for path in glob.glob(os.path.join(SCRIPTS, "*.py")):
            name = os.path.basename(path)
            if name.startswith("gate_") or name in ("check_tests_locked.py", "check_tests_locked_history.py", "check_tests_locked_reach.py", "loop_gate.py"):
                continue  # these read commit messages, they write none
            with open(path, encoding="utf-8") as handle:
                self.assertIsNone(hard_coded.search(handle.read()), name)


class Outcomes(unittest.TestCase):
    """The scripts that print a check's outcome print pass, fail, skipped or error, never the old words."""

    def test_no_check_script_prints_an_old_outcome_word(self):
        for name in ("preflight.py", "dry_run.py", "check_backlog.py", "check_coverage.py", "check_task.py"):
            with open(os.path.join(SCRIPTS, name), encoding="utf-8") as handle:
                self.assertIsNone(OLD_WORDS.search(handle.read()), name)


if __name__ == "__main__":
    unittest.main()
