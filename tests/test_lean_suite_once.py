"""The whole runs of a check go side by side, the base once a run, and a red old test near the change may delay them.

No shortcut says an old test passes: a whole run of the old text and one of the final change stand behind that."""
import os
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS  # noqa: F401 - hermetic environment first
from lean_samples import (ADDED, BASE, CHANGE, NEW_TEST, OLD_TEST, PY, SHOUT, SOURCE, UNITTEST, Project, lean_facts,
                          write)

import lean_end  # noqa: E402 - lean_samples puts the scripts on the path
import lean_facts_once  # noqa: E402

GREET = "tests/test_greet.py::Greet::test_greet"
MORE = "\n    def test_shout_too(self):\n        self.assertEqual(app.shout('b'), 'HELLO B')\n"
APPENDED = {"app.py": ADDED, "tests/test_greet.py": OLD_TEST + MORE}
SHOWN = "P1: tests/test_greet.py::Greet::test_shout_too"
HI = ADDED.replace("'hello '", "'hi '")
OTHER = ("import unittest\n\n\nclass Other(unittest.TestCase):\n    def test_other(self):\n"
         "        self.assertTrue(True)\n")
FAR = {**BASE, "tests/test_far.py": OTHER}  # an old test that nothing ties to the change
ELSEWHERE = {**BASE, "other.py": "WORD = 'w'\n",
             "tests/test_zfar.py": OTHER.replace("import unittest\n", "import unittest\n\nimport other\n").replace(
                 "self.assertTrue(True)", "self.assertEqual(other.WORD, 'w')")}
FAR_TEST = "tests/test_zfar.py::Other::test_other"
SETS = OTHER.replace("import unittest\n", "import unittest\n\nimport app\n").replace(
    "self.assertTrue(True)", "app.LOUD = True")  # a file that leaves state behind, run before test_greet


def whole(facts, command=UNITTEST):
    """Return the ends of the runs of every test."""
    return [row["end"] for row in facts["commands"] if row["line"] == command]


def again(project, first):
    """Take the facts once more, as a later check of the run does."""
    project.ctx.earlier = first
    project.ctx.base_runs = first.get("base_runs")
    return lean_facts.take(project.ctx)


class Once(unittest.TestCase):
    """Whole runs side by side, and one of the base for the run."""

    def test_a_test_added_to_an_old_file_takes_the_three_whole_runs(self):
        facts = Project(self, change=APPENDED, shown=SHOWN).take()
        self.assertEqual(whole(facts), ["pass"] * 3, facts["commands"])
        self.assertEqual((facts["old_tests"]["state"], facts["points"][0]["state"]), ("pass", "shown"), facts)

    def test_a_later_check_keeps_the_base(self):
        project = Project(self, change=APPENDED, shown=SHOWN)
        first = project.take()
        later = again(project, first)
        self.assertEqual(whole(later), ["pass"] * 2, later["commands"])
        self.assertEqual(later["old_tests"]["state"], "pass", later)

    def test_a_new_test_file_alone_takes_two_whole_runs_and_one_with_a_kept_base(self):
        project = Project(self)
        first = project.take()
        self.assertEqual((whole(first), first["old_tests"]["state"]), (["pass"] * 2, "pass"), first["commands"])
        self.assertEqual(whole(again(project, first)), ["pass"], first)

    def test_a_base_with_a_red_test_is_not_kept(self):
        red = OTHER.replace("assertTrue(True)", "assertTrue(False)")
        self.assertNotIn("base_runs", Project(self, base={**BASE, "tests/test_far.py": red}).take())

    def test_another_environment_or_command_runs_the_base_again(self):
        project = Project(self)
        first = project.take()
        with mock.patch.dict(os.environ, {"SAMPLE_SETTING": "other"}):
            later = again(project, first)
        self.assertEqual(len(whole(later)), 2, later["commands"])
        with open(project.ctx.settings, encoding="utf-8") as handle:
            text = handle.read().replace(UNITTEST, f"{UNITTEST} -b")
        write(os.path.dirname(project.ctx.settings), {"engineering-loop.md": text})
        self.assertEqual(len(whole(again(project, first), f"{UNITTEST} -b")), 2)

    def test_a_break_that_shows_only_beside_another_file_is_seen_in_an_altered_one(self):
        base = {**BASE, "app.py": SOURCE + "LOUD = False\n", "tests/test_a_sets.py": SETS}
        app = ADDED.replace("return 'hello ' + name", "return ('hi ' if LOUD else 'hello ') + name")
        facts = Project(self, base=base, change={**APPENDED, "app.py": app + "LOUD = False\n"}, shown=SHOWN).take()
        self.assertEqual(facts["old_tests"]["broken"], [GREET], facts)

    def test_a_break_that_shows_only_with_the_commands_options_is_seen(self):
        app = "import warnings\n\n\n" + ADDED.replace("    return 'hello '",
                                                      "    warnings.warn('old')\n    return 'hello '", 1)
        facts = Project(self, change={**APPENDED, "app.py": app}, shown=SHOWN,
                        commands=f"{PY} -m pytest -q -W error").take()
        self.assertIn(GREET, facts["old_tests"]["broken"], facts)

    def test_a_kept_base_that_no_longer_agrees_runs_again(self):
        with tempfile.TemporaryDirectory() as outside:
            flag = os.path.join(outside, "flag").replace("\\", "/")
            gated = OLD_TEST.replace("import app\n", "import os\n\nimport app\n").replace(
                "    def test_greet", f"    @unittest.skipUnless(os.path.exists('{flag}'), 'off')\n    def test_greet")
            fails = OLD_TEST.replace("import app\n", "import os\n\nimport app\n").replace(
                "self.assertEqual(app", f"self.assertFalse(os.path.exists('{flag}'))\n        self.assertEqual(app")
            for name, text, change, broken in (("a skip that now runs", gated, HI, [GREET]),
                                               ("red on both sides", fails, ADDED, [])):
                with self.subTest(name):
                    project = Project(self, base={**FAR, "tests/test_greet.py": text})
                    first = project.take()
                    self.assertIn("base_runs", first, first)
                    write(outside, {"flag": "on\n"})
                    write(project.repo, {"app.py": change})
                    later = again(project, first)
                    self.assertEqual(later["old_tests"]["broken"], broken, later)
                    self.assertEqual(len(whole(later)) >= 2, True, later["commands"])
                    os.remove(flag)

    def test_an_old_test_no_longer_collected_is_seen_beside_a_kept_base(self):
        gated = OLD_TEST.replace("    def test_greet", "    if app.GREETS:\n\n        def test_greet").replace(
            "test_greet(self):\n        self", "test_greet(self):\n            self")
        base = {**FAR, "app.py": SOURCE + "GREETS = True\n", "tests/test_greet.py": gated}
        project = Project(self, base=base, change={**CHANGE, "app.py": ADDED + "GREETS = True\n"})
        first = project.take()
        write(project.repo, {"app.py": ADDED + "GREETS = False\n"})
        self.assertIn(GREET, again(project, first)["old_tests"]["broken"])

    def test_a_changed_helper_takes_the_old_copy_and_the_change_whole(self):
        uses = OLD_TEST.replace("import app\n", "import app\nfrom tests.helper import WORD\n")
        base = {**BASE, "tests/helper.py": "WORD = 'hello a'\n",
                "tests/test_greet.py": uses.replace("'hello a'", "WORD")}
        facts = Project(self, base=base, change={**CHANGE, "app.py": HI, "tests/helper.py": "WORD = 'hi a'\n"}).take()
        self.assertEqual(facts["old_tests"]["broken"], [GREET], facts)

    def test_a_hanging_new_test_does_not_hide_a_broken_far_one(self):
        hangs = NEW_TEST.replace("        self.assertEqual", "        import time\n        time.sleep(30)\n"
                                                             "        self.assertEqual")
        change = {"app.py": ADDED, "other.py": "WORD = 'x'\n", "tests/test_shout.py": hangs}
        facts = Project(self, base=ELSEWHERE, change=change, limit=4).take()
        self.assertEqual(facts["old_tests"]["broken"], [FAR_TEST], facts)


class Near(unittest.TestCase):
    """With tries left, an old test near the change that passes alone before it and fails alone on it goes back."""

    def early(self, **more):
        project = Project(self, **more)
        project.ctx.early = True
        return project.take()

    def test_a_broken_old_test_near_the_change_delays_the_whole_suite(self):
        for command in (UNITTEST, f"{PY} -m pytest -q"):
            with self.subTest(command):
                facts = self.early(change={**CHANGE, "app.py": HI}, commands=command)
                self.assertEqual((facts["old_tests"]["broken"], whole(facts, command)), ([GREET], []), facts)
                self.assertEqual(facts["old_tests"]["state"], "not-run", facts)
                self.assertIn(f"an old test is broken: {GREET}", lean_facts.blocking(facts))

    def test_a_command_that_cannot_keep_its_options_has_no_early_way(self):
        command = f"{PY} -m unittest discover -s tests -t . -p test_*.py"
        facts = self.early(change={**CHANGE, "app.py": HI}, commands=command)
        self.assertTrue(whole(facts, command), facts["commands"])

    def test_a_deselected_old_test_is_not_called_broken_early(self):
        command = f"{PY} -m pytest -q --deselect={GREET}"
        facts = self.early(change={**CHANGE, "app.py": HI}, commands=command, base=FAR)
        self.assertEqual(facts["old_tests"]["broken"], [], facts)
        self.assertTrue(whole(facts, command), facts["commands"])

    def test_an_old_test_that_needs_another_files_state_is_left_to_the_whole_run(self):
        needs = OLD_TEST.replace("self.assertEqual(app", "self.assertTrue(app.LOUD)\n        self.assertEqual(app")
        base = {**BASE, "app.py": SOURCE + "LOUD = False\n", "tests/test_a_sets.py": SETS, "tests/test_greet.py": needs}
        facts = self.early(base=base, change={**CHANGE, "app.py": ADDED + "LOUD = False\n"})
        self.assertEqual((facts["old_tests"]["state"], facts["old_tests"]["broken"]), ("pass", []), facts)

    def test_a_new_test_red_alone_delays_nothing(self):
        path = ("import os\nimport sys\nimport unittest\n\n"
                "sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'extra'))\n\n\n"
                "class Path(unittest.TestCase):\n    def test_path(self):\n        self.assertTrue(sys.path)\n")
        needs = NEW_TEST.replace("self.assertEqual", "import found  # noqa\n        self.assertEqual")
        change = {**CHANGE, "tests/test_a_path.py": path, "tests/extra/found.py": "", "tests/test_shout.py": needs}
        facts = self.early(change=change)
        self.assertEqual(len(whole(facts)), 2, facts)  # not sent back on the run alone: the suite is run whole

    def test_only_a_test_asked_and_red_still_takes_the_whole_suite(self):
        change = {"other.py": "WORD = 'x'\n", "tests/test_shout.py": NEW_TEST}
        facts = self.early(base=ELSEWHERE, change=change, points="P1: Add a test for shout")
        self.assertEqual(facts["old_tests"]["broken"], [FAR_TEST], facts)

    def test_a_slow_near_file_is_cut_short_and_left_to_the_whole_run(self):
        slow = ("import time\nimport unittest\n\nimport app\n\n\nclass Far(unittest.TestCase):\n"
                "    def test_far(self):\n        time.sleep(3)\n")
        with mock.patch.object(lean_facts_once, "NEAR", 1):
            facts = self.early(base={**BASE, "tests/test_far.py": slow})
        self.assertEqual([row for row in facts["commands"] if row["end"] == "time"], [], facts["commands"])
        self.assertEqual((facts["old_tests"]["state"], lean_facts.blocking(facts)), ("pass", []), facts)


class Hang(unittest.TestCase):
    """A change that does not end where the base did is not a suite that is too long."""

    def test_it_forbids_the_pull_request_says_no_pass_and_runs_again_after_the_repair(self):
        waits = ("import time, unittest\n\nimport app\n\n\nclass Far(unittest.TestCase):\n    def test_far(self):\n"
                 "        time.sleep(getattr(app, 'WAIT', 0))\n")
        base = {**BASE, "tests/test_far.py": waits}
        project = Project(self, base=base, change={**APPENDED, "app.py": ADDED + "WAIT = 30\n"}, shown=SHOWN, limit=4)
        first = project.take()
        self.assertNotIn("slow_suite", first)
        self.assertEqual(first["old_tests"]["state"], "not-run", first)
        self.assertNotIn("still passes.", "\n".join(lean_end.old_lines(first)))
        self.assertTrue(any("does not end" in row for row in lean_facts.blocking(first, False)), first)
        self.assertTrue(lean_end.no_pull_request(first))
        write(project.repo, {"app.py": ADDED})
        later = again(project, first)
        self.assertEqual((later["old_tests"]["state"], lean_end.no_pull_request(later)), ("pass", False), later)


class Slow(unittest.TestCase):
    """A change's run that hit the limit, where the base needed over half of it, is run once more alone."""

    def take(self, wait):
        """Take the facts of a suite that needs most of its limit; `wait`: what the change's test does more."""
        far = ("import os, time, unittest\n\nimport app\n\n\nclass Far(unittest.TestCase):\n    def test_far(self):\n"
               f"        time.sleep(5)\n        {wait}\n")
        base = {**BASE, "tests/test_far.py": far}
        return Project(self, base=base, change={**CHANGE, "app.py": ADDED + "WAIT = 30\n"}, limit=8).take()

    def test_one_that_ends_alone_is_no_hang(self):
        with tempfile.TemporaryDirectory() as outside:
            mark = os.path.join(outside, "ran").replace("\\", "/")
            facts = self.take(f"if getattr(app, 'WAIT', 0) and not os.path.exists('{mark}'):\n"
                              f"            open('{mark}', 'w').close()\n            time.sleep(30)")
        self.assertEqual(whole(facts), ["pass", "time", "pass"], facts["commands"])
        self.assertEqual((facts["old_tests"]["state"], facts["old_tests"]["hangs"], facts["old_tests"]["unknown"]),
                         ("pass", [], []), facts)

    def test_one_that_does_not_end_alone_is_said_as_not_known(self):
        facts = self.take("time.sleep(getattr(app, 'WAIT', 0))")
        self.assertEqual(facts["old_tests"]["hangs"], [], facts)
        self.assertEqual(facts["old_tests"]["unknown"], [UNITTEST], facts)
        self.assertFalse(lean_end.no_pull_request(facts), facts)
        self.assertIn("not known whether", "\n".join(lean_end.change_lines(facts)))


if __name__ == "__main__":
    unittest.main()
