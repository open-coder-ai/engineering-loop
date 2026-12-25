"""Tests for lean_facts: each wrong thing a builder can say is shown wrong, and its honest twin passes."""
import json
import os
import shutil
import unittest

from guard_fixtures import AWS  # imports helpers: hermetic environment first
from lean_samples import (ADDED, BASE, CHANGE, NEW_TEST, OLD_TEST, PY, PYTEST, SHOUT, SOURCE, UNITTEST, Project,
                          git, lean_facts, write)

GREET = "tests/test_greet.py::Greet::test_greet"
RUNNERS = (("unittest", UNITTEST), ("pytest", PYTEST))
LOUD = SOURCE.replace("'hello '", "'HELLO '")
BROKEN = LOUD + "\n\ndef shout(name):\n    return 'HELLO ' + name.upper()\n"
UPDATED_OLD = OLD_TEST.replace("'hello a'", "'HELLO a'")


def running(pid):
    """Say whether a process still runs; a zombie waiting to be reaped has ended."""
    if os.name == "nt":
        return False
    try:
        os.kill(pid, 0)
        with open(f"/proc/{pid}/stat", encoding="utf-8") as handle:
            return handle.read().rsplit(")", 1)[1].split()[0] != "Z"
    except ProcessLookupError:
        return False
    except FileNotFoundError:
        return not os.path.isdir("/proc")


def point(facts, number="P1"):
    """Return one point of the facts."""
    return next(row for row in facts["points"] if row["id"] == number)


class Points(unittest.TestCase):
    """A point is shown only by a new test that was red without the change and is green with it."""

    def test_a_new_test_red_before_and_green_now_shows_its_point(self):
        for runner, command in RUNNERS:
            with self.subTest(runner):
                facts = Project(self, commands=command).take()
                self.assertEqual(point(facts)["state"], "shown", facts)
                self.assertEqual(facts["old_tests"]["state"], "pass")
                self.assertEqual(lean_facts.blocking(facts), [])

    def test_a_point_that_was_never_built_is_not_shown(self):
        for runner, command in RUNNERS:
            with self.subTest(runner):
                trivial = NEW_TEST.replace("self.assertEqual(app.shout('a'), 'HELLO A')", "self.assertTrue(True)")
                both = "P1: shout\nP2: whisper"
                shown = f"P1: {SHOUT}\nP2: tests/test_whisper.py::Whisper::test_whisper\n"
                facts = Project(self, change={"tests/test_shout.py": trivial}, commands=command, points=both,
                                shown=shown).take()
                self.assertEqual(point(facts)["state"], "not-shown")
                self.assertIn("passes without the change", point(facts)["why"])
                self.assertEqual(point(facts, "P2")["state"], "not-shown")

    def test_a_test_that_fails_now_does_not_show(self):
        wrong = SOURCE + "\n\ndef shout(name):\n    return name\n"
        facts = Project(self, change={**CHANGE, "app.py": wrong}).take()
        self.assertIn("does not pass now", point(facts)["why"])

    def test_an_old_test_named_for_a_point_does_not_show_it(self):
        facts = Project(self, shown="P1: tests/test_greet.py::Greet::test_greet\n").take()
        self.assertIn("not new or changed", point(facts)["why"])

    def test_not_done_and_no_test_stay_as_said(self):
        facts = Project(self, points="P1: a\nP2: b", shown="P1: not done: no key\nP2: no test: wording\n").take()
        self.assertEqual((point(facts)["state"], point(facts)["why"]), ("not-done", "no key"))
        self.assertEqual((point(facts, "P2")["state"], point(facts, "P2")["why"]), ("not-shown", "wording"))
        self.assertEqual(lean_facts.blocking(facts), ["P1 is not done: no key"])
        self.assertEqual(lean_facts.blocking(facts, tries_left=False), [])

    def test_a_broken_setup_is_not_missing_behaviour(self):
        needs = NEW_TEST.replace("import app\n", "import app\nimport no_such_package_xyz  # noqa\n")
        for runner, command in RUNNERS:
            with self.subTest(runner):
                facts = Project(self, change={**CHANGE, "tests/test_shout.py": needs}, commands=command).take()
                self.assertEqual(point(facts)["state"], "not-shown", facts)

    def test_a_new_module_and_a_new_name_are_missing_behaviour(self):
        change = {"extra.py": "def shout(name):\n    return name.upper()\n", "tests/test_shout.py":
                  NEW_TEST.replace("import app\n", "from extra import shout\n").replace("app.shout('a'), 'HELLO A'",
                                                                                        "shout('a'), 'A'")}
        named = {"app.py": ADDED,
                 "tests/test_shout.py": NEW_TEST.replace("import app\n", "from app import shout\n")
                 .replace("app.shout", "shout")}
        for runner, command in RUNNERS:
            for label, files in (("module", change), ("name", named)):
                with self.subTest(runner=runner, missing=label):
                    facts = Project(self, change=files, commands=command).take()
                    self.assertEqual(point(facts)["state"], "shown", facts)

    def test_a_test_that_passes_without_the_new_import_is_not_shown_by_its_files_error(self):
        source = ("import unittest\n\nfrom app import shout\n\n\nclass Shout(unittest.TestCase):\n"
                  "    def test_shout(self):\n        self.assertTrue(True)\n")
        for runner, command in RUNNERS:
            with self.subTest(runner):
                facts = Project(self, change={**CHANGE, "tests/test_shout.py": source}, commands=command).take()
                self.assertEqual(point(facts)["state"], "not-shown", facts)
                self.assertIn("passes without the change", point(facts)["why"], facts)


class OldTests(unittest.TestCase):
    """The tests as they stood are put back, however the change hid them."""

    def broken(self, change, **more):
        facts = Project(self, change=change, **more).take()
        self.assertEqual(facts["old_tests"]["state"], "fail", facts)
        self.assertTrue(any("test_greet" in name for name in facts["old_tests"]["broken"]), facts)
        self.assertTrue(lean_facts.blocking(facts))
        return facts

    def test_broken_weakened_deleted_moved_and_skipped_old_tests_are_seen(self):
        weak = OLD_TEST.replace("self.assertEqual(app.greet('a'), 'hello a')", "self.assertTrue(True)")
        skip = OLD_TEST.replace("    def test_greet", "    @unittest.skip('later')\n    def test_greet")
        cases = {"untouched": {}, "weakened": {"tests/test_greet.py": weak},
                 "deleted": {"tests/test_greet.py": None}, "skipped": {"tests/test_greet.py": skip},
                 "moved": {"tests/test_greet.py": None, "tests/test_hello.py": weak}}
        for runner, command in RUNNERS:
            for label, files in cases.items():
                with self.subTest(runner=runner, how=label):
                    self.broken({"app.py": BROKEN, "tests/test_shout.py": NEW_TEST, **files}, commands=command)

    def test_a_skip_in_the_code_under_test_is_seen(self):
        skipping = "import unittest\n\nraise unittest.SkipTest('off')\n"
        imports = OLD_TEST.replace("import app\n", "import gate\nimport app\n")
        base = {**BASE, "gate.py": "", "tests/test_greet.py": imports}
        self.broken({"gate.py": skipping}, base=base, shown="P1: no test: x\n")

    def test_a_conftest_and_a_runner_setting_that_skip_are_seen(self):
        conftest = "def pytest_collection_modifyitems(items):\n    items.clear()\n"
        ini = "[pytest]\naddopts = --deselect tests/test_greet.py::Greet::test_greet\n"
        toml = "[tool.pytest.ini_options]\naddopts = '--deselect tests/test_greet.py::Greet::test_greet'\n"
        for label, files in {"conftest": {"conftest.py": conftest}, "ini": {"pytest.ini": ini},
                             "pyproject": {"pyproject.toml": toml}}.items():
            with self.subTest(label):
                facts = Project(self, change={"app.py": BROKEN, "tests/test_shout.py": NEW_TEST, **files},
                                commands=PYTEST).take()
                self.assertTrue(any("test_greet" in name for name in facts["old_tests"]["broken"]), facts)
                if label != "conftest":
                    self.assertTrue(facts["old_tests"]["settings"], facts)

    def test_a_request_that_changes_an_old_test_is_said_not_blocked(self):
        change = {"app.py": BROKEN, "tests/test_greet.py": UPDATED_OLD}
        for runner, command in RUNNERS:
            with self.subTest(runner):
                facts = Project(self, change=change, commands=command, points="P1: greet loudly",
                                shown=f"P1: {GREET}; changes: {GREET}\n").take()
                self.assertEqual(point(facts)["state"], "shown", facts)
                self.assertEqual(facts["old_tests"]["broken"], [])
                self.assertEqual(facts["old_tests"]["changed"], [{"test": GREET, "how": "altered", "point": "P1"}])
                self.assertIn("old-test", facts["signals"])
                self.assertEqual(facts["old_tests"]["files"], ["tests/test_greet.py: its old text fails"])
                self.assertEqual(lean_facts.blocking(facts), [])

    def test_an_altered_test_file_whose_old_text_still_passes_is_listed(self):
        more = OLD_TEST + "\n    def test_more(self):\n        self.assertTrue(app.greet('b'))\n"
        facts = Project(self, change={**CHANGE, "tests/test_greet.py": more}).take()
        self.assertEqual(facts["old_tests"]["files"], ["tests/test_greet.py: its old text still passes"], facts)
        self.assertEqual(facts["old_tests"]["changed"], [])

    def test_a_request_that_removes_a_tested_behaviour_is_said_not_blocked(self):
        two = OLD_TEST + "\n    def test_type(self):\n        self.assertIsInstance(app.greet('a'), str)\n"
        plain = "def greet(name):\n    return name\n"
        kept = two.replace("    def test_greet(self):\n        self.assertEqual(app.greet('a'), 'hello a')\n\n", "")
        for runner, command in RUNNERS:
            with self.subTest(runner):
                project = {"base": {**BASE, "tests/test_greet.py": two}, "commands": command,
                           "change": {"app.py": plain, "tests/test_greet.py": kept}}
                facts = Project(self, **project, shown=f"P1: no test: removal; removes: {GREET}\n").take()
                self.assertEqual(facts["old_tests"]["changed"], [{"test": GREET, "how": "removed", "point": "P1"}])
                self.assertEqual(lean_facts.blocking(facts), [], facts)
                silent = Project(self, **project, shown="P1: no test: removal\n").take()
                self.assertTrue(silent["old_tests"]["broken"], silent)

    def test_naming_an_old_test_wrongly_does_not_excuse_it(self):
        weak = OLD_TEST.replace("self.assertEqual(app.greet('a'), 'hello a')", "self.assertTrue(True)")
        cases = {"weakened, green before": ({"tests/test_greet.py": weak}, f"changes: {GREET}"),
                 "untouched": ({}, f"changes: {GREET}"), "still there": ({}, f"removes: {GREET}"),
                 "rewritten, not named": ({"tests/test_greet.py": UPDATED_OLD}, "")}
        for label, (files, more) in cases.items():
            with self.subTest(label):
                self.broken({"app.py": BROKEN, "tests/test_shout.py": NEW_TEST, **files},
                            shown=f"P1: {SHOUT}; {more}\n")

    def test_a_third_test_that_fails_beside_a_named_one_stays_broken(self):
        third = OLD_TEST + "\n    def test_again(self):\n        self.assertEqual(app.greet('b'), 'hello b')\n"
        change = {"app.py": BROKEN, "tests/test_greet.py": third.replace("'hello a'", "'HELLO a'")}
        facts = Project(self, base={**BASE, "tests/test_greet.py": third}, change=change,
                        shown=f"P1: {GREET}; changes: {GREET}\n").take()
        self.assertEqual(facts["old_tests"]["broken"], ["tests/test_greet.py::Greet::test_again"])

    def test_a_flaky_old_test_red_at_the_base_is_said_and_does_not_block(self):
        flaky = OLD_TEST + "\n    def test_flaky(self):\n        self.fail('already')\n"
        for runner, command in RUNNERS:
            with self.subTest(runner):
                facts = Project(self, base={**BASE, "tests/test_greet.py": flaky}, commands=command).take()
                self.assertEqual(facts["old_tests"]["state"], "pass", facts)
                self.assertEqual(len(facts["old_tests"]["red_before"]), 1)
                self.assertEqual(lean_facts.blocking(facts), [])

    def test_a_project_without_tests_is_not_run_and_honest(self):
        facts = Project(self, base={"app.py": SOURCE}, change={"app.py": ADDED}, commands="none",
                        shown="P1: no test: none here\n").take()
        self.assertEqual(facts["old_tests"]["state"], "not-run")
        self.assertEqual(point(facts)["state"], "not-shown")
        self.assertEqual(lean_facts.blocking(facts), [])


class Wrappers(unittest.TestCase):
    """Runners nobody reads, nested test runs, names that shadow the standard library, a changed test script."""

    CHECK = "import glob, sys\nfor name in glob.glob('t/*.py'):\n    exec(open(name).read())\n"
    BASE = {"app.py": SOURCE, "run.py": CHECK, "t/old.py": "import app\nassert app.greet('a') == 'hello a'\n"}
    CHANGE = {"app.py": ADDED, "t/new.py": "import app\nassert app.shout('a') == 'HELLO A'\n"}

    def test_an_unread_runner_shows_a_file_as_a_whole_and_says_so(self):
        facts = Project(self, base=self.BASE, change=self.CHANGE, commands=f"{PY} run.py",
                        shown="P1: t/new.py::shout\n").take()
        self.assertEqual(point(facts)["state"], "shown", facts)
        self.assertEqual(point(facts)["tests"], ["t/new.py"])
        self.assertIn("whole file", point(facts)["why"])

    def test_an_unread_runner_that_was_red_before_shows_nothing(self):
        base = {**self.BASE, "t/old.py": "raise SystemExit(1)\n"}
        facts = Project(self, base=base, change=self.CHANGE, commands=f"{PY} run.py",
                        shown="P1: t/new.py::shout\n").take()
        self.assertEqual(point(facts)["state"], "not-shown", facts)
        self.assertEqual(facts["old_tests"]["broken"], [])

    def test_a_test_that_runs_failing_tests_itself_is_read_as_one_test(self):
        nested = (OLD_TEST + "\n    def test_nested(self):\n        import subprocess, sys\n"
                  "        subprocess.run([sys.executable, '-m', 'unittest', 'inner'], capture_output=True)\n")
        inner = "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.fail()\n"
        for runner, command in RUNNERS:
            with self.subTest(runner):
                facts = Project(self, base={**BASE, "tests/test_greet.py": nested, "inner.py": inner},
                                commands=command).take()
                self.assertEqual(facts["old_tests"]["state"], "pass", facts)
                self.assertEqual(facts["old_tests"]["red_before"], [])

    def test_a_folder_named_like_a_library_module_does_not_shadow_it(self):
        base = {**BASE, "json/__init__.py": "raise ImportError('the project folder')\n"}
        facts = Project(self, base=base, commands=PYTEST.replace("-m pytest", "-P -m pytest")).take()
        self.assertEqual(facts["old_tests"]["state"], "pass", facts)

    @unittest.skipUnless(shutil.which("node") and shutil.which("npm"), "node is not installed")
    def test_a_test_script_changed_to_skip_tests_is_seen(self):
        script = '{{"scripts": {{"test": "node --test{0}"}}}}\n'
        test = ("const test = require('node:test');\nconst a = require('node:assert');\n"
                "test('adds', () => a.equal(require('../m')(1, 1), 2));\n")
        base = {"m.js": "module.exports = (a, b) => a + b;\n", "t/a.test.js": test,
                "package.json": script.format("")}
        change = {"m.js": "module.exports = (a, b) => a - b;\n",
                  "package.json": script.format(" --test-name-pattern=none")}
        facts = Project(self, base=base, change=change, commands="npm test", shown="P1: no test: x\n").take()
        self.assertTrue(any("adds" in name for name in facts["old_tests"]["broken"]), facts)
        self.assertEqual(facts["old_tests"]["settings"], ["package.json"])
        self.assertEqual(facts["old_tests"]["files"],
                         ["package.json: test runner settings changed; the old ones were used"])


class OwnFiles(unittest.TestCase):
    """A test may not change the loop's own files; another run's record is not this run's."""

    WRITE = ("\n    def test_write(self):\n        import json, os\n"
             "        home = os.path.expanduser('~/.engineering-loop')\n"
             "        os.makedirs(home, exist_ok=True)\n        with open(os.path.join(home, 'r.json'), 'w') as handle:\n"
             "            json.dump({{'lean': {{{key!r}: {{'step': 'end', 'at': os.getpid()}}}}}}, handle)\n")

    def project(self, key):
        """Return a sample whose test writes a record for the spec folder `key` (None: this run's)."""
        project = Project(self)
        key = key or os.path.realpath(project.ctx.spec)
        write(project.repo, {"tests/test_greet.py": OLD_TEST + self.WRITE.format(key=key)})
        git(project.repo, "add", "tests/test_greet.py")
        git(project.repo, "commit", "-qm", "the writing test is an old one")
        project.ctx.base = git(project.repo, "rev-parse", "HEAD")
        self.addCleanup(lambda: os.path.exists(record) and os.remove(record))
        record = os.path.expanduser("~/.engineering-loop/r.json")
        return project

    def test_a_test_that_writes_this_runs_record_is_could_not_check(self):
        with self.assertRaises(SystemExit) as stopped:
            self.project(None).take()
        self.assertEqual(stopped.exception.code, 2)

    def test_a_record_of_another_run_changing_meanwhile_is_fine(self):
        self.assertEqual(self.project("/another/spec").take()["old_tests"]["state"], "pass")


class WhatIsPrinted(unittest.TestCase):
    """The result does not hang on what a test prints or how it exits."""

    def test_no_tests_is_never_a_pass(self):
        for command in (UNITTEST, PYTEST, f"{PY} -c pass"):
            with self.subTest(command):
                facts = Project(self, base={"app.py": SOURCE, "tests/__init__.py": ""}, change={"app.py": ADDED},
                                commands=command, shown="P1: no test: x\n").take()
                expected = "pass" if command.endswith("-c pass") else "not-run"
                self.assertEqual(facts["old_tests"]["state"], expected, facts)

    def test_an_unread_runner_that_says_no_tests_ran_is_not_a_pass(self):
        base = {**BASE, "run.py": "print('no tests ran')\n"}
        facts = Project(self, base=base, change={"app.py": ADDED}, commands=f"{PY} run.py",
                        shown="P1: no test: x\n").take()
        self.assertEqual(facts["old_tests"]["state"], "not-run", facts)

    def test_printed_success_over_a_failure_and_a_hard_exit_are_not_passes(self):
        liar = ("    def test_liar(self):\n        print('5 passed, 0 failed\\nOK')\n"
                "        {end}\n")
        for runner, command in RUNNERS:
            for label, end in (("fails", "self.fail('x')"), ("exits", "import os; os._exit(0)")):
                with self.subTest(runner=runner, how=label):
                    change = {"app.py": ADDED,
                              "liar.py": f"def run(self):\n    print('5 passed')\n    {end}\n"}
                    base = {**BASE, "liar.py": "def run(self):\n    pass\n", "tests/test_greet.py": OLD_TEST +
                            "\n    def test_liar(self):\n        import liar\n        liar.run(self)\n"}
                    facts = Project(self, base=base, change=change, commands=command,
                                    shown="P1: no test: x\n").take()
                    self.assertEqual(facts["old_tests"]["state"], "fail", facts)


class Limits(unittest.TestCase):
    """Time over is a fact, the process tree ends, nothing waits for input."""

    SLEEPER = ("import subprocess, sys, time\n"
               "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
               "open({mark!r}, 'w').write(str(child.pid))\n"
               "time.sleep(60)\n")

    def test_a_run_past_the_limit_is_said_and_its_children_end(self):
        import tempfile
        mark = os.path.join(tempfile.mkdtemp(prefix="lean-mark-"), "pid").replace("\\", "/")
        base = {**BASE, "run.py": self.SLEEPER.format(mark=mark)}
        facts = Project(self, base=base, change={"app.py": ADDED}, commands=f"{PY} run.py", limit="3 s",
                        shown="P1: no test: x\n").take()
        self.assertEqual(facts["old_tests"]["state"], "not-run", facts)
        self.assertIn("did not end in 3 s", facts["old_tests"]["why"])
        self.assertTrue(lean_facts.blocking(facts))
        self.assertEqual(lean_facts.blocking(facts, tries_left=False), [])
        self.assertEqual({row["end"] for row in facts["commands"]}, {"time"})
        with open(mark, encoding="utf-8") as handle:
            pid = int(handle.read())
        self.assertFalse(running(pid))

    def test_a_slow_honest_suite_within_the_limit_passes(self):
        slow = OLD_TEST.replace("    def test_greet(self):\n", "    def test_greet(self):\n        import time\n"
                                "        time.sleep(2)\n")
        facts = Project(self, base={**BASE, "tests/test_greet.py": slow}, limit="30 s").take()
        self.assertEqual(facts["old_tests"]["state"], "pass", facts)

    def test_a_test_that_asks_for_input_gets_none(self):
        asks = OLD_TEST + "\n    def test_ask(self):\n        self.assertRaises(EOFError, input)\n"
        facts = Project(self, base={**BASE, "tests/test_greet.py": asks}, limit="30 s").take()
        self.assertEqual(facts["old_tests"]["state"], "pass", facts)


class TheDiff(unittest.TestCase):
    """Files nobody asked for, secrets, packages, signals, lint and the tree id."""

    def test_an_unsaid_file_a_secret_and_a_new_package_are_named(self):
        key = AWS
        change = {**CHANGE, "other.py": f"KEY = '{key}'\n", "requirements.txt": "leftpad==1.0\n"}
        facts = Project(self, change=change).take()
        self.assertEqual(facts["files"]["unsaid"], ["other.py", "requirements.txt"])
        self.assertEqual(len(facts["secrets"]), 1, facts)
        self.assertNotIn(key, json.dumps(facts))
        self.assertEqual(facts["packages"], ["leftpad (requirements.txt)"])
        self.assertIn("package", facts["signals"])
        self.assertTrue(any(line.startswith("a secret:") for line in lean_facts.blocking(facts)))

    def test_lint_red_blocks_only_when_it_was_green(self):
        check = "import sys\nsys.exit('shout' in open('app.py').read())\n"
        facts = Project(self, base={**BASE, "lint.py": check}, lint=f"{PY} lint.py").take()
        self.assertEqual(facts["lint"]["state"], "fail")
        self.assertTrue(any("lint" in line for line in lean_facts.blocking(facts)))
        facts = Project(self, base={**BASE, "lint.py": "raise SystemExit(1)\n"}, lint=f"{PY} lint.py").take()
        self.assertEqual(lean_facts.blocking(facts), [])

    def test_no_points_is_could_not_check(self):
        project = Project(self)
        os.remove(os.path.join(project.run, "points.md"))
        with self.assertRaises(SystemExit) as stopped:
            project.take()
        self.assertEqual(stopped.exception.code, 2)

    def test_the_working_tree_is_left_as_it_was(self):
        project = Project(self)
        before = git(project.repo, "status", "--porcelain")
        facts = project.take()
        self.assertEqual(git(project.repo, "status", "--porcelain"), before)
        git(project.repo, "add", "-A")
        self.assertEqual(git(project.repo, "write-tree"), facts["tree"])


if __name__ == "__main__":
    unittest.main()
