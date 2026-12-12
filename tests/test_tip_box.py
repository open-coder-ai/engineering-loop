"""Tests for tip_box.py (W2-04b): a green tip is recorded with the verify-box state of the suite run that made it."""
import json
import os
import sys
import unittest

from helpers import SCRIPTS, write
from test_project_step import StepHarness

sys.path.insert(0, SCRIPTS)
import tip_box  # noqa: E402
import verify_box  # noqa: E402

ON = f"{verify_box.PREFIX}on (a stand-in box; Landlock ABI 7); not stopped: nothing"
GONE = "not available (no Landlock here)"
NO_START = "would not start"

PATCH = """import suite_box
real_box_argv = suite_box.box_argv
def box_argv(ctx, argv, tree):
    {state}
    return argv
suite_box.box_argv = box_argv"""


class Recorded(unittest.TestCase):
    """green() writes the box state next to the tip, and nothing when the run has none."""

    def green(self, ctx, status=None):
        """Record a green tip in status (a fresh one when none is given) and return it."""
        status = {} if status is None else status
        tip_box.green(ctx, status, "abc123", ["suite"])
        return status

    def test_each_box_state_is_written_next_to_the_tip(self):
        for state in (ON, GONE, NO_START):
            with self.subTest(state=state):
                status = self.green({"suite_box": state})
                self.assertEqual(status, {"tip_green": ["abc123", ["suite"]], "tip_box": state})

    def test_no_box_state_writes_nothing(self):
        self.assertEqual(self.green({}), {"tip_green": ["abc123", ["suite"]]})

    def test_a_run_with_no_state_drops_the_one_an_earlier_tip_left(self):
        status = self.green({"suite_box": ON})
        self.assertEqual(self.green({}, status), {"tip_green": ["abc123", ["suite"]]})


class Tip(StepHarness):
    """`project_step.py tip` and `run` record the state of the suite run in status.json, which check_state accepts."""

    def box(self, statement):
        """Run the next steps with the suite's box replaced by one that runs `statement` and runs nothing boxed."""
        with open(self.wrapper, encoding="utf-8") as handle:
            text = handle.read()
        last = "sys.exit(project_step.main())"
        self.wrapper = write(self.tmp, "boxed.py", text.replace(last, PATCH.format(state=statement) + "\n" + last))

    def test_a_boxed_suite_is_recorded(self):
        self.box(f"ctx['suite_box'] = {ON!r}")
        self.ok("start")
        self.ok("tip")
        self.assertEqual(self.status()["tip_box"], ON)

    def test_an_unavailable_box_is_recorded(self):
        self.box("suite_box.unboxed(ctx, 'no Landlock here')")
        self.ok("start")
        self.ok("tip")
        self.assertEqual(self.status()["tip_box"], GONE)

    def test_a_state_that_would_not_start_is_recorded_by_the_writer(self):
        self.box(f"ctx['suite_box'] = {NO_START!r}")
        self.ok("start")
        self.ok("tip")
        self.assertEqual(self.status()["tip_box"], NO_START)

    def test_a_run_without_a_box_state_has_no_key(self):
        self.box("pass")  # an old status.json: no box state reaches the run
        self.ok("start")
        self.ok("tip")
        self.assertNotIn("tip_box", self.status())

    def test_a_merged_item_records_its_suite_state_too(self):
        self.box(f"ctx['suite_box'] = {ON!r}")
        self.ok("start")
        self.ok("tip")
        self.ok("run", "--item", "W001")
        self.assertEqual(self.status()["tip_box"], ON)

    def test_check_state_accepts_the_key_and_still_finds_an_edit(self):
        self.box(f"ctx['suite_box'] = {ON!r}")
        self.ok("start")
        self.ok("tip")
        self.ok("run", "--item", "W001")  # check_state runs first: the driver's own tip_box is not a change
        path = os.path.join(self.project, "status.json")
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        data["tip_box"] = "edited by hand"
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        self.assertIn("status.json changed outside the driver", self.ok("run", "--item", "W003", code=1))
