"""Tests for the stub check of collect_run_summary.py record red (a first task on a package that does not exist)."""
import os
import tempfile
import unittest

from helpers import run_script, write
import test_collect_run_summary

TEST = "tests/test_calc.py::test_adds"
MISSING = "ERROR tests/test_calc.py::test_adds - ModuleNotFoundError: No module named 'calc'"
STUBBED = "FAILED tests/test_calc.py::test_adds - NotImplementedError"
GOOD_STUB = "import math\n\n\nclass Calc:\n    x: int\n\n    def add(self, a, b):\n        raise NotImplementedError\n"
GOOD_STUB += "\n\ndef total(items, start=0):\n    raise NotImplementedError\n"


class FirstTaskOnANewPackage(unittest.TestCase):
    """An empty repo's first task locks its tests with skeleton stubs and no person step."""

    def setUp(self):
        """Create the spec folder and an empty project repo whose tests import a module that does not exist."""
        test_collect_run_summary.CollectRunSummary.setUp(self)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.repo = folder.name
        write(self.repo, "tests/test_calc.py",
              "from calc import Calc\n\n\ndef test_adds():\n    assert Calc().add(1, 2) == 3\n")

    def red(self, output, *stubs):
        """Run record red with the stub files named; return the exit code and stderr."""
        args = ["--repo", self.repo]
        for stub in stubs:
            args += ["--stub", stub]
        code, _, err = run_script("collect_run_summary.py", "record", self.spec_dir, "red", "--task", "T01",
                                  "--test", TEST, "--output", output, *args)
        return code, err

    def test_a_missing_module_is_still_a_setup_failure(self):
        for output in (MISSING, "FAILED tests/test_calc.py::test_adds - ImportError: cannot import name 'Calc'",
                       "FAILED tests/test_calc.py::test_adds - SyntaxError: invalid syntax"):
            code, err = self.red(output)
            self.assertNotEqual(code, 0, output)
            self.assertIn("setup failure", err)

    def test_signature_only_stubs_let_the_tests_lock_with_no_person_step(self):
        write(self.repo, "calc.py", GOOD_STUB)
        code, err = self.red(STUBBED, "calc.py")
        self.assertEqual((code, err), (0, ""))
        _, out, _ = run_script("collect_run_summary.py", "red-runs", self.spec_dir)
        self.assertIn("NotImplementedError", out)

    def test_a_stub_with_any_logic_in_its_body_is_refused(self):
        for body in ("        return 3\n", "        pass\n", "        raise NotImplementedError('later')\n",
                     "        raise ValueError\n", "        x = 1\n        raise NotImplementedError\n",
                     "        '''doc'''\n        raise NotImplementedError\n", "        return a + b\n"):
            write(self.repo, "calc.py", "class Calc:\n    def add(self, a, b):\n" + body)
            code, err = self.red(STUBBED, "calc.py")
            self.assertNotEqual(code, 0, body)
            self.assertIn("not a signature-only stub", err)

    def test_module_logic_next_to_the_stubs_is_refused(self):
        write(self.repo, "calc.py", "LIMIT = 3\n\n\ndef add(a, b):\n    raise NotImplementedError\n")
        code, err = self.red(STUBBED, "calc.py")
        self.assertNotEqual(code, 0)
        self.assertIn("is logic", err)

    def test_a_not_implemented_failure_needs_the_stub_files_named(self):
        write(self.repo, "calc.py", GOOD_STUB)
        code, err = self.red(STUBBED)
        self.assertNotEqual(code, 0)
        self.assertIn("--stub", err)

    def test_an_unreadable_or_missing_stub_is_refused(self):
        write(self.repo, "broken.py", "def add(:\n")
        for name in ("absent.py", "broken.py", "calc.js"):
            code, err = self.red(STUBBED, name)
            self.assertNotEqual(code, 0, name)
            self.assertIn(f"--stub {name!r}", err)

    def test_an_ordinary_failure_needs_no_stub(self):
        code, err = self.red("FAILED tests/test_calc.py::test_adds - assert 0 == 3")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(os.path.isdir(self.spec_dir))


if __name__ == "__main__":
    unittest.main()
