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

    def test_a_decorator_default_or_annotation_that_runs_code_on_import_is_refused(self):
        bad = {
            "a decorator call": "import functools\n\n\n@functools.lru_cache(maxsize=sum(range(10)))\n"
                                "def add(a, b):\n    raise NotImplementedError\n",
            "a default call": "def add(a, c=open('x', 'w').write('y')):\n    raise NotImplementedError\n",
            "a keyword default call": "def add(a, *, c=print('x')):\n    raise NotImplementedError\n",
            "an annotation call": "def add(a: print('x')) -> int:\n    raise NotImplementedError\n",
            "a return annotation call": "def add(a) -> print('x'):\n    raise NotImplementedError\n",
            "a base call": "class Calc(make_base()):\n    def add(self):\n        raise NotImplementedError\n",
            "a field annotation call": "class Calc:\n    x: print('x')\n\n    def add(self):\n        raise NotImplementedError\n",
            "an unknown decorator": "def mark(f):\n    return f\n\n\n@mark\ndef add(a, b):\n    raise NotImplementedError\n",
            "a standard name from another module": "from os import abort as property\n\n\n@property\n"
                                                   "def add(a, b):\n    raise NotImplementedError\n",
            "an allowed decorator given a call": "from functools import lru_cache\n\n\n@lru_cache(maxsize=sum(range(3)))\n"
                                                 "def add(a, b):\n    raise NotImplementedError\n",
            "a bare decorator": "import os\n\n\n@os.abort\ndef add(a, b):\n    raise NotImplementedError\n",
            "a bare class decorator": "import os\n\n\n@os.abort\nclass Calc:\n    def add(self):\n"
                                      "        raise NotImplementedError\n",
            "a class decorator call": "import os\n\n\n@os.system('x')\nclass Calc:\n    def add(self):\n"
                                      "        raise NotImplementedError\n",
        }
        for name, source in bad.items():
            with self.subTest(name):
                write(self.repo, "calc.py", source)
                code, err = self.red(STUBBED, "calc.py")
                self.assertNotEqual(code, 0)
                self.assertIn("not a signature-only stub", err)

    def test_plain_defaults_and_annotations_still_pass(self):
        write(self.repo, "calc.py", "import abc\n\n\nclass Calc(abc.ABC):\n    x: int\n    names: list[str]\n\n"
              "    def add(self, a: int = -1, b: 'int' = 2, *rest: str, mode=None, items=(1, 2), **kw) -> 'Calc':\n"
              "        raise NotImplementedError\n\n    def make(text='a'):\n        raise NotImplementedError\n")
        self.assertEqual(self.red(STUBBED, "calc.py"), (0, ""))

    def test_the_standard_decorators_of_a_skeleton_pass(self):
        write(self.repo, "calc.py", "import abc\nimport dataclasses\nimport functools\nfrom typing import final, overload\n\n\n"
              "@dataclasses.dataclass(frozen=True)\nclass Calc(abc.ABC):\n    x: int\n\n    @property\n"
              "    def size(self):\n        raise NotImplementedError\n\n    @size.setter\n"
              "    def size(self, value):\n        raise NotImplementedError\n\n    @staticmethod\n    @abc.abstractmethod\n"
              "    def make(text='a'):\n        raise NotImplementedError\n\n    @classmethod\n    @functools.lru_cache(maxsize=8)\n"
              "    def build(cls):\n        raise NotImplementedError\n\n    @final\n    @functools.cache\n"
              "    def run(self):\n        raise NotImplementedError\n\n    @overload\n    def pick(self, a: int) -> int:\n        raise NotImplementedError\n")
        self.assertEqual(self.red(STUBBED, "calc.py"), (0, ""))

    def test_a_stub_file_with_no_function_in_it_is_refused(self):
        for source in ("", "import math\n", "class Calc:\n    x: int\n"):
            write(self.repo, "calc.py", source)
            code, err = self.red(STUBBED, "calc.py")
            self.assertNotEqual(code, 0, source)
            self.assertIn("defines no function or method", err)

    def test_a_stub_of_a_module_the_test_does_not_import_is_refused(self):
        write(self.repo, "other.py", GOOD_STUB)
        code, err = self.red(STUBBED, "other.py")
        self.assertNotEqual(code, 0)
        self.assertIn("is not a module tests/test_calc.py imports", err)

    def test_a_stub_the_test_imports_passes_in_each_import_form(self):
        forms = {
            "import calc": "calc.py", "from calc import Calc": "calc.py", "from pkg import calc": "pkg/calc.py",
            "from pkg.calc import Calc": "pkg/calc.py", "import pkg.calc": "pkg/calc.py",
            "from pkg import Calc": "pkg/__init__.py", "from pkg.calc import Calc as C": "src/pkg/calc.py",
        }
        for line, stub in forms.items():
            with self.subTest(line):
                write(self.repo, "tests/test_calc.py", f"{line}\n\n\ndef test_adds():\n    assert 1\n")
                write(self.repo, stub, GOOD_STUB)
                self.assertEqual(self.red(STUBBED, stub), (0, ""))

    def test_a_relative_import_and_a_dotted_test_name_find_the_stub(self):
        write(self.repo, "tests/test_calc.py", "from ..calc import Calc\n\n\ndef test_adds():\n    assert 1\n")
        write(self.repo, "calc.py", GOOD_STUB)
        self.assertEqual(self.red(STUBBED, "calc.py"), (0, ""))
        write(self.repo, "tests/test_calc.py", "from . import calc\n\n\ndef test_adds():\n    assert 1\n")
        write(self.repo, "tests/calc.py", GOOD_STUB)
        self.assertEqual(self.red(STUBBED, "tests/calc.py"), (0, ""))
        code, _, err = run_script("collect_run_summary.py", "record", self.spec_dir, "red", "--task", "T01", "--test",
                                  "tests.test_calc.test_adds", "--output", "FAILED tests.test_calc.test_adds - "
                                  "NotImplementedError", "--repo", self.repo, "--stub", "tests/calc.py")
        self.assertEqual((code, err), (0, ""))

    def test_a_test_that_names_no_file_of_the_repo_is_refused_when_a_stub_is_named(self):
        write(self.repo, "calc.py", GOOD_STUB)
        code, _, err = run_script("collect_run_summary.py", "record", self.spec_dir, "red", "--task", "T01", "--test",
                                  "gone/test_calc.py::test_adds", "--output",
                                  "FAILED gone/test_calc.py::test_adds - NotImplementedError", "--repo", self.repo,
                                  "--stub", "calc.py")
        self.assertNotEqual(code, 0)
        self.assertIn("names no Python file of the repo", err)

    def test_an_ordinary_failure_needs_no_stub(self):
        code, err = self.red("FAILED tests/test_calc.py::test_adds - assert 0 == 3")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(os.path.isdir(self.spec_dir))


if __name__ == "__main__":
    unittest.main()
