"""CHECKS-FIX-2: a hidden test needs a red record, the size report keeps the challenger open at the spec stage, an
Install denied outside the clone has a plain cause, the widened test names stay, a non-UTF-8 backlog exits 2."""
import os
import sys
import unittest

from helpers import SCRIPTS
from test_check_backlog import PERSON, Folder

sys.path.insert(0, SCRIPTS)
import check_size  # noqa: E402
import check_sizing  # noqa: E402
import check_tests_locked_red  # noqa: E402
import preflight_commands_why  # noqa: E402

CLASS = b"import unittest\n\n\nclass Checks(unittest.TestCase):\n    pass\n\n\n"


def plan(tasks):
    """Return a plan with this many small tasks, each with a full sizing block."""
    return "## Tasks\n" + "".join(
        f"### T{n:02d}: part {n}\n- Requirements: R1 \u00b7 Approach sections: none \u00b7 After: none\n"
        f"- Test files: tests/test_{n}.py \u00b7 Interfaces: none\n"
        f"- Sizing: files [2: src/a{n}.py, tests/test_{n}.py] \u00b7 module [src] \u00b7 public interface [no] \u00b7 "
        "data or migration [no] \u00b7 config or CI [no] \u2192 [small]\n- Risk: normal \u00b7 Checks: none\n"
        for n in range(1, tasks + 1))


class HiddenTest(unittest.TestCase):
    """L3-n4: a test added to a class from outside it is a test, so the file needs a red record."""

    def test_a_test_assigned_to_an_attribute_is_not_a_helper(self):
        for line in (b"Checks.test_works = lambda self: None\n", b"Checks.Test_works: object = None\n",
                     b"x, Checks.test_works = 1, None\n", b"*_, Checks.test_works = 1, None\n"):
            self.assertFalse(check_tests_locked_red.is_helper_file(CLASS + line), line)

    def test_a_helper_that_sets_a_test_named_attribute_inside_a_function_is_still_a_helper(self):
        helper = b"def make(self):\n    self.test_dir = '/x'\n    return self\n\n\nHOME = 1\nHOME_test = 2\n"
        self.assertTrue(check_tests_locked_red.is_helper_file(helper))
        self.assertTrue(check_tests_locked_red.is_helper_file(CLASS + b"Checks.data = 1\n"))

    def test_data_on_a_plain_class_is_not_a_test_but_a_function_or_lambda_on_it_is(self):
        plain = b"class Cfg:\n    pass\n\n\ndef run(self):\n    pass\n\n\n"
        self.assertTrue(check_tests_locked_red.is_helper_file(plain + b"Cfg.test_mode = True\n"))
        self.assertFalse(check_tests_locked_red.is_helper_file(plain + b"Cfg.test_mode = lambda self: None\n"))
        self.assertFalse(check_tests_locked_red.is_helper_file(plain + b"Cfg.test_mode = run\n"))
        self.assertFalse(check_tests_locked_red.is_helper_file(CLASS + b"Checks.test_mode = True\n"))

    def test_the_old_forms_still_count(self):
        self.assertFalse(check_tests_locked_red.is_helper_file(b"test_a = 1\n"))
        self.assertFalse(check_tests_locked_red.is_helper_file(b"def test_a():\n    pass\n"))


class SizeReport(unittest.TestCase):
    """C-S-n16: with no plan the report cannot say the challenger is skipped."""

    def test_the_spec_stage_does_not_say_skipped_for_a_small_class(self):
        line = check_size.report("small")[1]
        self.assertNotIn("skipped (small class", line)
        self.assertIn("the plan stage decides", line)

    def test_the_plan_stage_still_says_skipped_for_one_small_task_and_not_for_another(self):
        self.assertIn("skipped (small class, one small task)", check_size.report("small", plan(1))[1])
        self.assertIn("up to 1 fix round(s); a round", check_size.report("small", plan(2))[1])
        self.assertIn("up to 2 fix round(s); a round", check_size.report("normal")[1])


class InstallCause(unittest.TestCase):
    """H-C62-10.1: an Install denied outside the clone says why."""

    def cause(self, command, output, tree=""):
        return preflight_commands_why.cause(command, output, {}, tree)

    def test_a_denied_global_install_gets_a_cause_that_names_the_folder(self):
        text = self.cause("npm install", "npm ERR! Error: EACCES: permission denied, mkdir '/usr/lib/node_modules/x'")
        self.assertIn("/usr/lib/node_modules/x", text)
        self.assertIn("outside the clone", text)

    def test_a_clone_that_lives_under_a_system_folder_is_still_inside_it(self):
        for tree in ("/usr/src/app", "/opt/work/clone"):
            text = f"npm ERR! Error: EACCES: permission denied, mkdir '{tree}/node_modules/x'"
            self.assertEqual(self.cause("npm install", text, tree), "", tree)
        other = "npm ERR! Error: EACCES: permission denied, mkdir '/usr/src/application/node_modules/x'"
        self.assertIn("outside the clone", self.cause("npm install", other, "/usr/src/app"))

    def test_a_denial_inside_the_clone_or_another_command_gets_none(self):
        inside = "npm ERR! Error: EACCES: permission denied, mkdir '/work/clone/node_modules/x'"
        self.assertEqual(self.cause("npm install", inside), "")
        outside = "EACCES: permission denied, mkdir '/usr/lib/node_modules/x'"
        self.assertEqual(self.cause("make build", outside), "")


class TestNames(unittest.TestCase):
    """H-CHECKS-FIX-4.3 (decided: the widened names stay): each form is a test, and look-alikes are not."""

    def test_each_widened_form_is_a_test(self):
        for path in ("src/api-test.js", "src/api-tests.js", "src/tests.py", "src/test.py", "lib/a-test.rb"):
            self.assertTrue(check_sizing.is_test(path), path)

    def test_look_alikes_are_not(self):
        for path in ("src/latest.py", "src/contest.js", "src/attests.py", "src/api-testing.js", "src/tests"):
            self.assertFalse(check_sizing.is_test(path), path)


class NotUtf8Backlog(Folder):
    """A file of the folder that is not UTF-8 stops the check with exit 2, the file named and no traceback."""

    def test_each_file_that_is_not_utf8_exits_2_and_names_itself(self):
        for name in ("backlog_md", "brief_md"):
            code, out = self.check(self.build(**{name: None}))
            self.assertEqual(code, 1, out)  # a missing file is a finding, as before
            folder = self.build()
            with open(os.path.join(folder, name.replace("_md", ".md")), "wb") as handle:
                handle.write(b"Goal \xff\xfe\n")
            code, out = self.check(folder)
            self.assertEqual(code, 2, out)
            self.assertIn(name.replace("_md", ".md"), out)
            self.assertIn("not UTF-8", out)
            self.assertNotIn("Traceback", out)

    def test_a_folder_of_utf8_files_still_passes(self):
        self.assertEqual(self.check(self.build())[0], 0)


if __name__ == "__main__":
    unittest.main()
