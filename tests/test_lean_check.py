"""The check of a lean run goes on in its own process, once for a tree; and setup on this path asks for no model."""
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import sys
import unittest

from helpers import SCRIPTS, SH, run_script, write
from lean_walk import CODE, LeanWalk, named, next_line

sys.path.insert(0, SCRIPTS)
import lean_check  # noqa: E402


SLOW = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "lean_slow_facts", "lean_facts.py")


class Check(LeanWalk):
    """A small run taken to its build, and a check that is slow, dies or meets a changed tree."""

    def setUp(self):
        super().setUp()
        copy = tempfile.TemporaryDirectory()
        self.addCleanup(copy.cleanup)
        plugin = shutil.copytree(os.path.dirname(SCRIPTS), os.path.join(copy.name, "engineering-loop"),
                                 ignore=shutil.ignore_patterns("__pycache__", "skills"))
        self.scripts = os.path.join(plugin, "scripts")
        facts = os.path.join(self.scripts, "lean_facts.py")
        os.rename(facts, os.path.join(self.scripts, "lean_facts_real.py"))
        shutil.copy(SLOW, facts)

    def setting(self, name, value):
        """Keep a number the slowed facts read."""
        write(self.env["ENGINEERING_LOOP_HOME"], name, str(value))

    def taken(self):
        """Return how many times the facts were taken."""
        path = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "taken")
        if not os.path.exists(path):
            return 0
        with open(path, encoding="utf-8") as handle:
            return len(handle.read())

    def built(self):
        """Return the NEXT line that asks for the check, and the run folder."""
        out = self.step(self.first())
        self.points(out)
        out = self.step(next_line(out))
        self.build(out)
        run = os.path.dirname(named(out, "shown.md"))
        self.addCleanup(self.end_check, run)  # before the folders go: Windows holds the files of a live check
        return next_line(out), run

    def short(self, wait="0.3"):
        """Let a call wait only so long for the check."""
        self.env["ENGINEERING_LOOP_CHECK_WAIT"] = wait

    def pid(self, run):
        """Return the process of the check."""
        with open(os.path.join(run, "check.json"), encoding="utf-8") as handle:
            return json.load(handle)["pid"]

    def until_over(self, line, calls=100, run=None, heard=None):
        """Type the line until it no longer says still checking; return that step. With the run folder, a check that
        is not over after so many calls fails with what it wrote and for how long it has run. heard takes every reply."""
        for _ in range(calls):
            out = self.step(line)
            if heard is not None:
                heard.append(out)
            if "Still checking" not in out:
                return out
        self.fail(f"{out} || {self.check_said(run)}" if run else out)

    def reported(self, run):
        """Wait until the check has said what it did: it does so in its own time, not within a call's wait."""
        until = time.monotonic() + 60
        while not os.path.exists(os.path.join(run, "check.said")):
            self.assertLess(time.monotonic(), until, "the check never said anything")
            time.sleep(0.05)

    def kill(self, run, nth):
        """Kill the nth check once it has counted itself, and wait until it has let go of its lock."""
        until = time.monotonic() + 60
        while self.taken() < nth:
            self.assertLess(time.monotonic(), until, f"check {nth} never began")
            time.sleep(0.05)
        os.kill(self.pid(run), signal.SIGTERM)
        lock = lean_check.try_lock(os.path.join(run, "check.alive"))
        while not lock:
            self.assertLess(time.monotonic(), until, f"check {nth} did not end")
            time.sleep(0.05)
            lock = lean_check.try_lock(os.path.join(run, "check.alive"))
        lock.close()

    def end_check(self, run):
        """End a check still at work, its children with it, so that its folder can be removed."""
        alive, until = os.path.join(run, "check.alive"), time.monotonic() + 60
        lock = lean_check.try_lock(alive)
        if not lock and self.pid(run):
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.pid(run))], capture_output=True, check=False)
            else:
                os.kill(self.pid(run), signal.SIGTERM)
        while not lock and time.monotonic() < until:
            time.sleep(0.05)
            lock = lean_check.try_lock(alive)
        if lock:
            lock.close()

    def check_said(self, run):
        """Return how long the last check has run and what it wrote, to tell a slow one from a stuck one."""
        with open(os.path.join(run, "check.json"), encoding="utf-8") as handle:
            job = json.load(handle)
        lock = lean_check.try_lock(os.path.join(run, "check.alive"))
        if lock:
            lock.close()
        state = "ended" if lock else "still at work"
        said = [f"{state}, started {time.time() - job['at']:.0f} s ago, {job}"]
        for name in ("said", "log"):
            path = os.path.join(run, "check." + name)
            text = ""
            if os.path.exists(path):
                with open(path, encoding="utf-8", errors="replace") as handle:
                    text = handle.read()[-4000:]
            said.append(f"check.{name}: {text}")
        return " || ".join(said)

    def test_a_slow_suite_is_waited_for_and_never_checked_twice(self):
        line, run = self.built()
        self.short()
        self.setting("facts-sleep", 6)
        self.setting("facts-quiet", 1)
        began = time.monotonic()
        out = self.step(line)
        self.assertLess(time.monotonic() - began, 5, "the call must not stay with the check")
        self.assertIn("Still checking", out)
        self.assertNotIn("the named tests ran", out)  # a call that returns before the check has said anything
        self.assertIn("The work is safe in ", out)
        self.assertIn(" on branch loop/", out)
        self.assertEqual(next_line(out), line)
        self.setting("facts-quiet", 0)
        self.reported(run)
        out = self.step(line)
        self.assertIn("Still checking", out)
        self.assertIn("the named tests ran", out)
        self.assertIn("not committed yet", self.read_step(self.until_over(line)))
        self.assertEqual(self.taken(), 1)

    def test_a_dropped_run_stops_its_check(self):
        line, run = self.built()
        self.short()
        self.setting("facts-sleep", 60)
        self.assertIn("Still checking", self.step(line))
        self.assertIn("is dropped.", self.step(line.replace(" next ", " drop ")))
        lock = lean_check.try_lock(os.path.join(run, "check.alive"))
        self.assertTrue(lock, "the check is still at work")
        lock.close()

    def test_a_killed_check_is_started_once_more_then_could_not_check(self):
        line, run = self.built()
        self.short()
        self.setting("facts-sleep", 60)
        self.setting("facts-late", 2)
        self.step(line)
        self.kill(run, 1)
        out = self.step(line)
        self.assertIn("ended without a result; started once more", out)
        self.kill(run, 2)
        for _ in range(2):
            self.assertIn("Could not check", self.step(line, code=2))
        self.assertEqual(self.taken(), 2)
        self.setting("facts-sleep", 0)
        self.setting("facts-late", 0)
        write(run, "shown.md", "P1: tests/test_slug.py::test_words\n")
        self.env["ENGINEERING_LOOP_CHECK_WAIT"] = "60"
        out = self.read_step(self.until_over(line, 8, run))  # one call need not see it through; 8 of 60 s end a stuck one
        self.assertIn("not committed yet", out, self.check_said(run))

    def test_a_check_that_dies_by_itself_is_not_waited_for_for_ever(self):
        line, _ = self.built()
        self.setting("facts-die", 1)
        out = self.step(line, code=2)
        self.assertIn("ended without a result", out)
        self.assertEqual(self.taken(), 2)

    def test_a_tree_changed_while_it_was_checked_is_said_and_checked_anew(self):
        line, run = self.built()
        self.short()
        self.setting("facts-sleep", 3)
        self.assertIn("Still checking", self.step(line))
        write(self.repo, "slug.py", CODE + "# one more line\n")
        self.setting("facts-sleep", 3)
        self.env["ENGINEERING_LOOP_CHECK_WAIT"] = "60"
        out = self.step(line)
        heard = [out]
        if "Still checking" in out:  # two checks need not end within one call, and any reply may be the one that says it
            out = self.until_over(line, 8, run, heard)
        self.assertIn("The tree changed while it was checked", "".join(heard))
        out = self.read_step(out)
        self.assertIn("not committed yet", out, self.check_said(run))
        self.assertEqual(self.taken(), 2)

    @unittest.skipIf(os.name == "nt", "kills a process group")
    def test_the_check_lives_on_when_the_shell_that_started_it_is_killed(self):
        line, run = self.built()
        self.setting("facts-sleep", 3)
        shell = subprocess.Popen([SH, "-c", line], cwd=self.repo, env={**os.environ, **self.env},
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        until = time.monotonic() + 30
        while not os.path.exists(os.path.join(run, "check.ready")) and time.monotonic() < until:
            time.sleep(0.05)
        os.killpg(shell.pid, signal.SIGKILL)
        shell.communicate(timeout=30)
        self.assertIn("not committed yet", self.read_step(self.step(line)))
        self.assertEqual(self.taken(), 1)


class Setup(LeanWalk):
    """A project with no setup."""

    def settings(self):
        """Return the settings file's path."""
        return os.path.join(self.project, "engineering-loop.md")

    def test_setup_asks_for_no_model_and_writes_none(self):
        os.remove(self.settings())
        write(self.repo, "tests/test_start.py", "import unittest\n\n\nclass T(unittest.TestCase):\n"
                                                "    def test_start(self):\n        pass\n")
        self.commit("a test")
        for role in ("AUTHOR", "COMMITTER"):
            self.env.update({f"GIT_{role}_NAME": "Pat", f"GIT_{role}_EMAIL": "test@example.com"})
        out = self.step(self.first(), code=1)
        self.assertNotIn("[model]", out)
        self.assertNotIn("--model-", out)
        out = self.shell(next_line(out))
        with open(self.settings(), encoding="utf-8") as handle:
            models = next(line for line in handle if line.startswith("- Models:"))
        self.assertEqual(models.count("[unset]"), 4, models)
        self.assertIn("DO: write ", out)

    def test_the_full_paths_setup_still_asks_for_every_model(self):
        os.remove(self.settings())
        for words in ((), ("--no-models",)):
            code, out, err = run_script(os.path.join(self.scripts, "onboard.py"), "run", *words, env=self.env,
                                        cwd=self.repo)
            self.assertNotEqual(code, 0, words)
            self.assertIn("no model chosen", out + err, words)
            self.assertFalse(os.path.exists(self.settings()))


def load_tests(loader, tests, pattern):
    """Run this module's cases only, not the fixture they stand on."""
    return unittest.TestSuite([loader.loadTestsFromTestCase(case) for case in (Check, Setup)])


if __name__ == "__main__":
    unittest.main()
