"""The whole suite runs once a check, the base once a run, and a red test near the change delays it."""
import os
import unittest
from unittest import mock

from helpers import SCRIPTS  # noqa: F401 - hermetic environment first
from lean_samples import ADDED, BASE, CHANGE, NEW_TEST, OLD_TEST, SHOUT, UNITTEST, Project, lean_facts, write

import lean_facts_once  # noqa: E402 - lean_samples puts the scripts on the path

GREET = "tests/test_greet.py::Greet::test_greet"
MORE = ("\n    def test_shout_too(self):\n        self.assertEqual(app.shout('b'), 'HELLO B')\n")
APPENDED = {"app.py": ADDED, "tests/test_greet.py": OLD_TEST + MORE}
SHOWN = "P1: tests/test_greet.py::Greet::test_shout_too"
WEAK = OLD_TEST.replace("self.assertEqual(app.greet('a'), 'hello a')", "self.assertTrue(True)")
HI = ADDED.replace("'hello '", "'hi '")
OTHER = ("import unittest\n\n\nclass Other(unittest.TestCase):\n    def test_other(self):\n"
         "        self.assertTrue(True)\n")
FAR = {**BASE, "tests/test_far.py": OTHER}  # an old test that nothing ties to the change


def whole(facts):
    """Return the ends of the runs of every test."""
    return [row["end"] for row in facts["commands"] if row["line"] == UNITTEST]


def again(project, first):
    """Take the facts once more, as a later check of the run does."""
    project.ctx.earlier = first
    project.ctx.base_runs = first.get("base_runs")
    return lean_facts.take(project.ctx)


class Once(unittest.TestCase):
    """One whole run of the change, and one of the base for the run."""

    def test_a_test_added_to_an_old_file_takes_one_whole_run_of_each_side(self):
        facts = Project(self, change=APPENDED, shown=SHOWN).take()
        self.assertEqual(whole(facts), ["pass", "pass"], facts["commands"])
        self.assertEqual((facts["old_tests"]["state"], facts["points"][0]["state"]), ("pass", "shown"), facts)

    def test_a_later_check_keeps_the_base_and_runs_the_change_once(self):
        project = Project(self, change=APPENDED, shown=SHOWN)
        first = project.take()
        later = again(project, first)
        self.assertEqual(whole(later), ["pass"], later["commands"])
        self.assertEqual((later["old_tests"]["state"], later["points"][0]["state"]), ("pass", "shown"), later)

    def test_a_base_with_a_red_test_is_not_kept(self):
        red = OTHER.replace("assertTrue(True)", "assertTrue(False)")
        project = Project(self, base={**BASE, "tests/test_far.py": red})
        first = project.take()
        self.assertNotIn("base_runs", first)
        self.assertGreater(len(whole(again(project, first))), 1)

    def test_another_environment_runs_the_base_again(self):
        project = Project(self)
        first = project.take()
        with mock.patch.dict(os.environ, {"SAMPLE_SETTING": "other"}):
            later = again(project, first)
        self.assertEqual(len(whole(later)), 2, later["commands"])

    def test_another_command_runs_the_base_again(self):
        project = Project(self)
        first = project.take()
        with open(project.ctx.settings, encoding="utf-8") as handle:
            text = handle.read().replace(UNITTEST, f"{UNITTEST} -b")
        write(os.path.dirname(project.ctx.settings), {"engineering-loop.md": text})
        later = again(project, first)
        self.assertEqual(sum(row["line"] == f"{UNITTEST} -b" for row in later["commands"]), 2, later["commands"])

    def test_an_old_test_no_longer_collected_is_seen_beside_a_kept_base(self):
        gated = OLD_TEST.replace("    def test_greet", "    if app.GREETS:\n\n        def test_greet").replace(
            "test_greet(self):\n        self", "test_greet(self):\n            self")
        base = {**FAR, "app.py": BASE["app.py"] + "GREETS = True\n", "tests/test_greet.py": gated}
        project = Project(self, base=base, change={**CHANGE, "app.py": ADDED + "GREETS = True\n"})
        first = project.take()
        self.assertEqual(first["old_tests"]["state"], "pass", first)
        write(project.repo, {"app.py": ADDED + "GREETS = False\n"})
        later = again(project, first)
        self.assertEqual(later["old_tests"]["broken"], [GREET], later)
        self.assertEqual(whole(later).count("pass"), len(whole(later)), later["commands"])

    def test_the_old_text_of_a_weakened_file_runs_alone(self):
        project = Project(self, base=FAR, change={**CHANGE, "app.py": HI, "tests/test_greet.py": WEAK})
        facts = project.take()
        self.assertEqual(facts["old_tests"]["broken"], [GREET], facts)

    def test_the_old_text_of_a_deleted_or_renamed_file_runs(self):
        for name, files in (("deleted", {}), ("renamed", {"tests/test_hello.py": WEAK})):
            with self.subTest(name):
                change = {**CHANGE, "app.py": HI, "tests/test_greet.py": None, **files}
                facts = Project(self, base=FAR, change=change).take()
                self.assertEqual(facts["old_tests"]["broken"], [GREET], facts)

    def test_a_changed_helper_takes_the_whole_old_copy_and_a_whole_run_of_the_change(self):
        uses = OLD_TEST.replace("import app\n", "import app\nfrom tests.helper import WORD\n")
        base = {**BASE, "tests/helper.py": "WORD = 'hello a'\n",
                "tests/test_greet.py": uses.replace("'hello a'", "WORD")}
        facts = Project(self, base=base, change={**CHANGE, "app.py": HI, "tests/helper.py": "WORD = 'hi a'\n"}).take()
        self.assertEqual(facts["old_tests"]["broken"], [GREET], facts)
        change = {**CHANGE, "tests/helper.py": "WORD = 'hello a'  # same\n"}
        facts = Project(self, base=base, change=change).take()
        self.assertEqual((facts["old_tests"]["state"], len(whole(facts))), ("pass", 3), facts["commands"])


class Near(unittest.TestCase):
    """With tries left, a red test near the change sends the work back before any whole run."""

    def early(self, **more):
        project = Project(self, **more)
        project.ctx.early = True
        return project.take()

    def test_a_broken_old_test_near_the_change_delays_the_whole_suite(self):
        facts = self.early(change={**CHANGE, "app.py": HI})
        self.assertEqual((facts["old_tests"]["broken"], whole(facts)), ([GREET], []), facts)
        self.assertEqual(facts["old_tests"]["state"], "not-run", facts)
        self.assertIn(f"an old test is broken: {GREET}", lean_facts.blocking(facts))

    def test_a_red_new_test_delays_the_whole_suite(self):
        red = {**CHANGE, "tests/test_shout.py": NEW_TEST.replace("HELLO", "NO")}
        facts = self.early(change=red)
        self.assertEqual(([row["test"] for row in facts["new_tests"]["red"]], whole(facts)), ([SHOUT], []), facts)

    def test_a_slow_near_file_is_cut_short_and_left_to_the_whole_run(self):
        slow = ("import time\nimport unittest\n\nimport app\n\n\nclass Far(unittest.TestCase):\n"
                "    def test_far(self):\n        time.sleep(3)\n")
        with mock.patch.object(lean_facts_once, "NEAR", 1):
            facts = self.early(base={**BASE, "tests/test_far.py": slow})
        self.assertEqual([row for row in facts["commands"] if row["end"] == "time"], [], facts["commands"])
        self.assertEqual((whole(facts), facts["old_tests"]["state"]), (["pass", "pass"], "pass"), facts["commands"])
        self.assertEqual(lean_facts.blocking(facts), [])

    def test_a_green_change_runs_the_whole_suite_all_the_same(self):
        facts = self.early()
        self.assertEqual((whole(facts), facts["old_tests"]["state"]), (["pass", "pass"], "pass"), facts["commands"])


class Hang(unittest.TestCase):
    """A change that does not end where the base did is not a suite that is too long."""

    def test_it_is_sent_back_and_run_whole_once_again_after_the_repair(self):
        waits = ("import time, unittest\n\nimport app\n\n\nclass Far(unittest.TestCase):\n    def test_far(self):\n"
                 "        time.sleep(getattr(app, 'WAIT', 0))\n")
        base = {**BASE, "tests/test_far.py": waits}
        project = Project(self, base=base, change={**APPENDED, "app.py": ADDED + "WAIT = 30\n"}, shown=SHOWN, limit=4)
        first = project.take()
        self.assertEqual(whole(first).count("time"), 1, first["commands"])
        self.assertNotIn("slow_suite", first)
        self.assertTrue(any("did not end" in row for row in lean_facts.blocking(first)), lean_facts.blocking(first))
        write(project.repo, {"app.py": ADDED})
        later = again(project, first)
        self.assertEqual((whole(later), later["old_tests"]["state"]), (["pass"], "pass"), later["commands"])


if __name__ == "__main__":
    unittest.main()
