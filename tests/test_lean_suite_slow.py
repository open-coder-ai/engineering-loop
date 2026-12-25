"""A suite that cannot run within its limit: the broken old tests are named, and the limit is waited for once."""
import os
import sys
import time
import unittest
from unittest import mock

from helpers import SCRIPTS
from lean_samples import ADDED, BASE, CHANGE, NEW_TEST, PY, SHOUT, Project

sys.path.insert(0, SCRIPTS)
import lean_end  # noqa: E402
import lean_facts  # noqa: E402
import lean_tests  # noqa: E402

MINUTE = 0.3  # the made-up clock: a suite of 20 minutes and the limit of 15 take 6 s and 4 s
LIMIT = f"{int(15 * MINUTE)}"
SLOW = ("import time, unittest\n\n\nclass Slow(unittest.TestCase):\n    def test_slow(self):\n"
        f"        time.sleep({20 * MINUTE})\n")
SUITE = {**BASE, "tests/test_a_slow.py": SLOW}  # it sorts before every other file, which so never runs
BROKEN = {**CHANGE, "app.py": ADDED.replace("'hello ' + name", "'hi ' + name"),
          "tests/test_shout.py": NEW_TEST.replace("HELLO", "HI")}
GREET = "tests/test_greet.py::Greet::test_greet"


def waits(facts):
    """Return how many runs were ended at a time limit."""
    return sum(row["end"] == "time" for row in facts["commands"])


def timed(cores, take):
    """Take facts as a computer with this many cores does: (the facts, when each run that hit its limit ran)."""
    spans, real = [], lean_tests.run

    def run(*args, **more):
        began = time.monotonic()
        result = real(*args, **more)
        if result["end"] == "time":
            spans.append((began, time.monotonic()))
        return result

    with mock.patch.object(os, "cpu_count", return_value=cores), mock.patch.object(lean_tests, "run", run):
        return take(), spans


class SlowSuite(unittest.TestCase):
    """One slow file, one old test of the changed module behind it."""

    def take(self, change=CHANGE, shown="", base=SUITE, limit=LIMIT):
        """Return the facts of one sample."""
        project = Project(self, base=base, change=change, shown=shown, limit=limit)
        return project.take()

    def test_a_broken_old_test_behind_the_slow_one_is_named(self):
        facts = self.take(BROKEN)
        self.assertEqual(facts["old_tests"]["broken"], [GREET], facts)
        self.assertEqual(facts["points"][0]["state"], "shown", facts)
        self.assertIn(GREET, "\n".join(lean_end.old_lines(facts)))

    def test_what_did_run_is_said_and_no_pass_is_claimed(self):
        facts = self.take()
        self.assertEqual(facts["old_tests"]["state"], "not-run", facts)
        said = "\n".join(lean_end.old_lines(facts))
        self.assertNotIn("still passes.", said)
        self.assertEqual(len(said.splitlines()), 1, said)
        for words in ("The whole suite did not end in", "tests/test_greet.py", "tests/test_shout.py"):
            self.assertIn(words, said)
        self.assertNotIn("tests/test_a_slow.py", said)

    def test_a_break_that_was_asked_for_is_no_pass_of_the_rest(self):
        change = {**BROKEN, "tests/test_greet.py": SUITE["tests/test_greet.py"].replace("hello a", "hi a")}
        facts = self.take(change, f"P1: {SHOUT}; changes: {GREET}")
        self.assertEqual(facts["old_tests"]["broken"], [], facts)
        self.assertEqual(facts["old_tests"]["state"], "not-run", facts)
        said = "\n".join(lean_end.old_lines(facts))
        self.assertIn("not known that every old test still passes", said)
        self.assertNotIn("every other one", said)

    def waited_once(self, facts, spans, cores):
        """One limit is waited: what hit it ran side by side, three of them only where three run at once."""
        self.assertLessEqual(waits(facts), 3 if cores >= 4 else 2, facts["commands"])
        self.assertEqual(len(spans), waits(facts), spans)
        first, last = min(began for began, _ in spans), max(ended for _, ended in spans)
        self.assertLess(max(began for began, _ in spans), min(ended for _, ended in spans), spans)  # all overlapped
        self.assertLess(last - first, 1.5 * int(LIMIT), spans)  # well under two limits

    def test_the_limit_is_waited_for_once(self):
        unknown = "P1: tests/test_shout.py::Shout::test_nothing"  # no such test: every test runs for it
        altered = {**CHANGE, "tests/test_greet.py": SUITE["tests/test_greet.py"] + "\n# seen\n"}
        for change, shown in ((CHANGE, ""), (altered, ""), (CHANGE, unknown), (altered, unknown)):
            for cores in (2, 4):
                with self.subTest(change=sorted(change), shown=shown, cores=cores):
                    facts, spans = timed(cores, lambda: self.take(change, shown))
                    self.waited_once(facts, spans, cores)

    def test_a_new_red_test_is_seen_without_the_whole_suite(self):
        red = {**CHANGE, "tests/test_more.py": NEW_TEST.replace("HELLO", "NO")}
        facts = self.take(red)
        self.assertEqual([row["test"] for row in facts["new_tests"]["red"]],
                         [SHOUT.replace("test_shout.py", "test_more.py")], facts)

    def test_a_later_check_of_the_run_does_not_wait_again(self):
        project = Project(self, base=SUITE, limit=LIMIT)
        first = project.take()
        project.ctx.earlier = first
        later = lean_facts.take(project.ctx)
        self.assertEqual((waits(later), later["old_tests"]["state"]), (0, "not-run"), later["commands"])
        self.assertEqual(lean_end.old_lines(later), lean_end.old_lines(first))
        self.assertEqual(lean_end.headline(later), lean_end.headline(first))
        self.assertEqual(later["slow_suite"], first["slow_suite"])

    def test_a_changed_time_limit_has_the_suite_run_anew(self):
        project = Project(self, base=SUITE, limit=LIMIT)
        first = project.take()
        with open(project.ctx.settings, encoding="utf-8") as handle:
            text = handle.read().replace(f"limit: {LIMIT}", "limit: 60")
        with open(project.ctx.settings, "w", encoding="utf-8") as handle:
            handle.write(text)
        project.ctx.earlier = first
        later = lean_facts.take(project.ctx)
        self.assertEqual((waits(later), later["old_tests"]["state"]), (0, "pass"), later["commands"])
        self.assertNotIn("slow_suite", later)

    def test_a_new_file_that_ends_red_with_no_test_to_name_is_not_lost(self):
        hard = NEW_TEST + "\n\nclass Exit(unittest.TestCase):\n    def test_exit(self):\n        import os\n"
        facts = self.take({**CHANGE, "tests/test_exit.py": hard + "        os._exit(3)\n"})
        self.assertTrue(facts["new_tests"]["errors"] or facts["new_tests"]["red"], facts)

    def test_a_second_suite_still_runs_whole_beside_a_slow_one(self):
        base = {**SUITE, "flow.py": "from app import greet\n", "other/__init__.py": "",
                "other/test_flow.py": "import unittest\n\nimport flow\n\n\nclass Flow(unittest.TestCase):\n"
                                      "    def test_flow(self):\n        self.assertEqual(flow.greet('a'), 'hello a')\n"}
        for cores in (2, 4):
            with self.subTest(cores=cores):
                project = Project(self, base=base, change=BROKEN, limit=LIMIT)
                with open(project.ctx.settings, "a", encoding="utf-8") as handle:
                    handle.write(f"- Integration tests: `{PY} -m unittest discover -s other -t .`\n")
                first, spans = timed(cores, project.take)
                self.assertIn("other/test_flow.py::Flow::test_flow", first["old_tests"]["broken"], first)
                self.waited_once(first, spans, cores)
                self.assertIn("-s other", "\n".join(lean_end.old_lines(first)))
                project.ctx.earlier = first
                later = lean_facts.take(project.ctx)
                self.assertEqual((waits(later), later["old_tests"]["broken"]),
                                 (0, first["old_tests"]["broken"]), later)

    def test_a_suite_within_its_limit_is_as_before(self):
        facts = self.take(base=BASE, limit=None)
        self.assertEqual((facts["old_tests"]["state"], waits(facts)), ("pass", 0), facts)
        self.assertEqual(lean_end.old_lines(facts), ["- Old tests: every one that passed before still passes."])
        broken = self.take(BROKEN, base=BASE, limit=None)
        self.assertEqual(broken["old_tests"]["broken"], [GREET], broken)
        self.assertNotIn("whole suite", "\n".join(lean_end.old_lines(broken)))


if __name__ == "__main__":
    unittest.main()
