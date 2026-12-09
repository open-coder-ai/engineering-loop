"""Tests for diff_evidence.py: five detectors, each with a hit fixture and non-hit fixtures that look like it."""
import ast
import os
import sys
import threading
import time
import types
import unittest
from unittest import mock

from helpers import SCRIPTS, RepoCase, can_symlink, run_script, write

sys.path.insert(0, SCRIPTS)
import diff_evidence


class Evidence(RepoCase):
    """Build two commits in a temporary repository and read what the detectors list between them."""

    def pair(self, before, after, folder=""):
        """Commit the files of `before`, then those of `after` (None deletes), and return the listed items.

        A test that tries several fixtures gives each its own `folder`, so one fixture's files never touch another's.
        """
        for name, text in before.items():
            write(self.repo, os.path.join(folder, name), text)
        base = self.commit("before")
        for name, text in after.items():
            if text is None:
                os.remove(os.path.join(self.repo, folder, name))
            else:
                write(self.repo, os.path.join(folder, name), text)
        head = self.commit("after")
        return diff_evidence.analyse(self.repo, base, head)

    def listed(self, before, after, detector, folder=""):
        """Return the items of one detector."""
        items, _ = self.pair(before, after, folder)
        return [item for item in items if item[2] == detector]

    def assert_hits(self, before, after, detector, count=1, folder=""):
        """The fixture lists `count` items from the detector."""
        found = self.listed(before, after, detector, folder)
        self.assertEqual(len(found), count, found)
        return found

    def assert_no_hits(self, before, after, detector, folder=""):
        """The look-alike fixture lists nothing from the detector."""
        self.assertEqual(self.listed(before, after, detector, folder), [])


class NewKnob(Evidence):
    """Detector 1: an added option, environment read or defaulted parameter on an existing function."""

    BASE = "import argparse\n\n\ndef run(a):\n    return a\n\n\ndef main():\n    parser = argparse.ArgumentParser()\n" \
           "    parser.add_argument('--old')\n    return parser\n"

    def test_an_added_option_is_listed(self):
        after = self.BASE.replace("return parser", "parser.add_argument('--fast')\n    return parser")
        found = self.assert_hits({"tool.py": self.BASE}, {"tool.py": after}, "new-knob")
        self.assertIn("--fast", found[0][3])

    def test_an_added_environment_read_is_listed_in_each_form(self):
        for number, read in enumerate(("os.environ['MODE']", "os.getenv('MODE')", "os.environ.get('MODE')")):
            after = "import os\n" + self.BASE.replace("return a", f"return {read}")
            self.assert_hits({"tool.py": self.BASE}, {"tool.py": after}, "new-knob", folder=f"f{number}")

    def test_a_defaulted_parameter_added_to_an_existing_function_is_listed(self):
        after = self.BASE.replace("def run(a):", "def run(a, strict=False):")
        found = self.assert_hits({"tool.py": self.BASE}, {"tool.py": after}, "new-knob")
        self.assertIn("strict", found[0][3])

    def test_a_parameter_on_a_new_function_is_not_listed(self):
        after = self.BASE + "\n\ndef fresh(a, strict=False):\n    return a, strict\n"
        self.assert_no_hits({"tool.py": self.BASE}, {"tool.py": after}, "new-knob")

    def test_a_parameter_without_a_default_and_a_write_to_the_environment_are_not_listed(self):
        after = "import os\n" + self.BASE.replace("def run(a):", "def run(a, b):").replace(
            "return a", "os.environ['MODE'] = '1'\n    return a")
        self.assert_no_hits({"tool.py": self.BASE}, {"tool.py": after}, "new-knob")

    def test_an_option_or_a_read_in_a_new_file_or_a_new_function_is_not_listed(self):
        script = "import argparse\nimport os\n\n\ndef main():\n    parser = argparse.ArgumentParser()\n" \
                 "    parser.add_argument('--new')\n    return os.getenv('X')\n"
        self.assert_no_hits({"keep.py": "x = 1\n"}, {"script.py": script}, "new-knob", folder="new_file")
        after = self.BASE + "\n\n" + script.split("\n\n\n", 1)[1].replace("main", "fresh")
        self.assert_no_hits({"tool.py": self.BASE}, {"tool.py": "import os\n" + after}, "new-knob", folder="new_function")

    def test_an_environment_read_in_a_test_file_is_not_listed(self):
        before = {"tests/test_tool.py": "def test_a():\n    pass\n"}
        after = {"tests/test_tool.py": "import os\n\n\ndef test_a():\n    assert os.getenv('HOME') != 'x'\n"}
        self.assert_no_hits(before, after, "new-knob")


class DeadOnArrival(Evidence):
    """Detector 2: an added name that no tracked Python file uses."""

    BASE = "def old():\n    return 1\n"

    def test_an_unused_function_class_and_constant_are_each_listed(self):
        after = self.BASE + "\n\ndef spare():\n    return 2\n\n\nclass Spare:\n    pass\n\n\nSPARE = 3\n"
        found = self.assert_hits({"lib.py": self.BASE}, {"lib.py": after}, "dead-on-arrival", 3)
        self.assertEqual(sorted(item[3].split("`")[1] for item in found), ["SPARE", "Spare", "spare"])

    def test_a_name_used_only_by_itself_or_only_in_its_docstring_is_listed(self):
        after = self.BASE + '\n\ndef again(n):\n    return again(n - 1)\n\n\ndef doc():\n    """doc is described here."""\n'
        found = self.assert_hits({"lib.py": self.BASE}, {"lib.py": after}, "dead-on-arrival", 2)
        self.assertEqual(sorted(item[3].split("`")[1] for item in found), ["again", "doc"])

    def test_a_name_used_in_a_test_is_not_listed(self):
        before = {"lib.py": self.BASE, "tests/test_lib.py": "def test_a():\n    assert True\n"}
        after = {"lib.py": self.BASE + "\n\ndef spare():\n    return 2\n",
                 "tests/test_lib.py": "from lib import spare\n\n\ndef test_a():\n    assert spare() == 2\n"}
        self.assert_no_hits(before, after, "dead-on-arrival")

    def test_a_name_in_all_is_not_listed(self):
        before = {"lib.py": "__all__ = []\n" + self.BASE}
        after = {"lib.py": "__all__ = ['spare']\n" + self.BASE + "\n\ndef spare():\n    return 2\n"}
        self.assert_no_hits(before, after, "dead-on-arrival")

    def test_a_name_used_by_another_function_or_another_module_is_not_listed(self):
        before = {"lib.py": self.BASE, "other.py": "x = 1\n"}
        after = {"lib.py": self.BASE + "\n\ndef spare():\n    return 2\n\n\ndef caller():\n    return spare()\n",
                 "other.py": "import lib\n\nlib.caller()\n"}
        self.assert_no_hits(before, after, "dead-on-arrival")

    def test_a_name_imported_by_another_module_is_not_listed(self):
        before = {"lib.py": self.BASE, "other.py": "x = 1\n"}
        after = {"lib.py": self.BASE + "\n\ndef spare():\n    return 2\n", "other.py": "from lib import spare\n"}
        self.assert_no_hits(before, after, "dead-on-arrival")

    def test_main_dunders_test_functions_decorated_names_and_entry_points_are_not_listed(self):
        added = ("\n\ndef main():\n    pass\n\n\ndef __enter__():\n    pass\n\n\ndef test_x():\n    pass\n\n\n"
                 "@staticmethod\ndef decorated():\n    pass\n\n\ndef entry():\n    pass\n")
        before = {"lib.py": self.BASE, "pyproject.toml": "[project.scripts]\n"}
        after = {"lib.py": self.BASE + added, "pyproject.toml": "[project.scripts]\ntool = 'lib:entry'\n"}
        self.assert_no_hits(before, after, "dead-on-arrival")

    def test_a_name_that_already_existed_is_not_listed(self):
        after = self.BASE.replace("return 1", "return 2")
        self.assert_no_hits({"lib.py": self.BASE}, {"lib.py": after}, "dead-on-arrival")


class PassThroughWrapper(Evidence):
    """Detector 3: a function whose whole body is one call passing its own parameters unchanged."""

    BASE = "def other(a, b):\n    return a + b\n"

    def after(self, wrapper):
        """Return the module text with the wrapper added."""
        return self.BASE + "\n\n" + wrapper

    def test_a_plain_wrapper_is_listed_with_or_without_a_docstring(self):
        for number, wrapper in enumerate((
                "def thin(a, b):\n    return other(a, b)\n",
                'def thin(a, b):\n    """Thin."""\n    return other(a, b)\n',
                "def thin(a, b, *rest, flag, **more):\n    return other(a, b, *rest, flag=flag, **more)\n")):
            self.assert_hits({"lib.py": self.BASE}, {"lib.py": self.after(wrapper)}, "pass-through-wrapper",
                             folder=f"f{number}")

    def test_a_method_that_only_calls_super_is_listed(self):
        wrapper = "class A(B):\n    def run(self, a):\n        return super().run(a)\n"
        self.assert_hits({"lib.py": self.BASE}, {"lib.py": self.after(wrapper)}, "pass-through-wrapper")

    def test_a_wrapper_that_adds_an_argument_is_not_listed(self):
        self.assert_no_hits({"lib.py": self.BASE}, {"lib.py": self.after("def f(a, b):\n    return other(a, b, 1)\n")},
                            "pass-through-wrapper")

    def test_a_wrapper_with_try_except_or_validation_is_not_listed(self):
        for number, wrapper in enumerate((
                "def f(a, b):\n    try:\n        return other(a, b)\n    except ValueError:\n        return 0\n",
                "def f(a, b):\n    if a < 0:\n        raise ValueError(a)\n    return other(a, b)\n",
                "def f(a, b):\n    log(a)\n    return other(a, b)\n")):
            self.assert_no_hits({"lib.py": self.BASE}, {"lib.py": self.after(wrapper)}, "pass-through-wrapper",
                                folder=f"f{number}")

    def test_a_wrapper_that_renames_reorders_changes_or_defaults_an_argument_is_not_listed(self):
        for number, wrapper in enumerate((
                "def f(a, b):\n    return other(b, a)\n", "def f(a, b):\n    return other(a + 1, b)\n",
                "def f(a, b=2):\n    return other(a, b)\n", "def f(a, b):\n    return other(x=a, y=b)\n",
                "def f(a, b):\n    return other(a)\n", "def f(a, b):\n    return other(*a, b)\n")):
            self.assert_no_hits({"lib.py": self.BASE}, {"lib.py": self.after(wrapper)}, "pass-through-wrapper",
                                folder=f"f{number}")

    def test_a_decorated_function_and_a_function_the_diff_did_not_touch_are_not_listed(self):
        before = {"lib.py": self.BASE + "\n\ndef old(a, b):\n    return other(a, b)\n"}
        after = {"lib.py": before["lib.py"] + "\n\n@cache\ndef f(a, b):\n    return other(a, b)\n"}
        self.assert_no_hits(before, after, "pass-through-wrapper")


class RemovedGuard(Evidence):
    """Detector 4: a deleted raise, assert, except or if-raise/return line that is not added back in the file."""

    BASE = ("def check(x, table):\n    # raise if x is bad\n    if x is None:\n        raise ValueError('x')\n"
            "    assert x > 0, 'positive'\n    try:\n        return table[x]\n    except KeyError:\n        return 0\n"
            "\n\ndef early(x):\n    if not x:\n        return None\n    return x\n")

    def test_each_deleted_guard_shape_is_listed(self):
        for number, (old, new) in enumerate((
                ("    if x is None:\n        raise ValueError('x')\n", ""),
                ("    assert x > 0, 'positive'\n", ""),
                ("    except KeyError:\n        return 0\n", "    except OSError:\n        return 0\n"),
                ("    if not x:\n        return None\n", ""),
                ("        raise ValueError('x')\n", "        pass\n"))):
            found = self.listed({"lib.py": self.BASE}, {"lib.py": self.BASE.replace(old, new)}, "removed-guard",
                                f"f{number}")
            self.assertEqual(len(found), 1, (old, found))

    def test_a_guard_moved_inside_the_same_file_is_not_listed(self):
        moved = self.BASE.replace("    if x is None:\n        raise ValueError('x')\n", "")
        moved += "\n\ndef other(x):\n    if x is None:\n        raise ValueError('x')\n    return x\n"
        moved = moved.replace("def check(x, table):\n", "def check(x, table):\n    other(x)\n")
        self.assert_no_hits({"lib.py": self.BASE}, {"lib.py": moved}, "removed-guard")

    def test_a_guard_moved_into_a_nested_function_nothing_calls_is_listed_and_a_called_one_is_not(self):
        base = "def f(x):\n    if x is None:\n        raise ValueError('x')\n    return x\n"
        inner = "def f(x):\n    def inner(x):\n        if x is None:\n            raise ValueError('x')\n"
        for number, (call, count) in enumerate((("", 1), ("    inner(x)\n", 0))):
            after = inner + call + "    return x\n"
            self.assertEqual(len(self.listed({"lib.py": base}, {"lib.py": after}, "removed-guard", f"n{number}")),
                             count, call)

    def test_a_guard_weakened_by_an_added_and_part_is_listed_and_widened_by_or_is_not(self):
        base = "def f(x):\n    if x < 0:\n        raise ValueError('neg')\n    return x\n"
        for number, tail in enumerate(("x < 0 and DEBUG", "x < 0 and False", "x < 0 and x > -5")):
            after = base.replace("x < 0", tail)
            self.assert_hits({"lib.py": base}, {"lib.py": after}, "removed-guard", folder=f"weak{number}")
        self.assert_no_hits({"lib.py": base}, {"lib.py": base.replace("x < 0", "x < 0 or x > 100")}, "removed-guard",
                            folder="wide")

    def test_a_guard_dropped_while_its_function_is_renamed_is_named_not_counted_away(self):
        base = "def check(x):\n    if x is None:\n        raise ValueError('x')\n    return x\n"
        _, notes = self.pair({"lib.py": base}, {"lib.py": "def verify(x):\n    return x\n"})
        self.assertTrue(any("line 2 of lib.py was in `check`, which is gone from the file" in note
                            for note in notes), notes)

    def test_a_deleted_comment_about_a_guard_is_not_listed(self):
        self.assert_no_hits({"lib.py": self.BASE}, {"lib.py": self.BASE.replace("    # raise if x is bad\n", "")},
                            "removed-guard")

    def test_a_guard_with_only_its_message_changed_is_not_listed(self):
        self.assert_no_hits({"lib.py": self.BASE}, {"lib.py": self.BASE.replace("ValueError('x')", "ValueError('y')")},
                            "removed-guard")

    def test_a_guard_deleted_with_its_function_is_not_listed_and_is_counted(self):
        after = self.BASE.split("\n\ndef early")[0] + "\n"
        items, notes = self.pair({"lib.py": self.BASE}, {"lib.py": after})
        self.assertEqual([item for item in items if item[2] == "removed-guard"], [])
        self.assertTrue(any("which is gone from the file" in note for note in notes), notes)

    def test_a_guard_that_is_still_there_widened_reworded_or_moved_is_not_listed(self):
        """Review of this PR: six guards on ordinary merged work were listed though the guard remained."""
        cases = {
            "widened except": ("def f(x):\n    try:\n        g(x)\n    except ValueError:\n        return 0\n",
                               "def f(x):\n    try:\n        g(x)\n    except (ValueError, OSError):\n        return 0\n"),
            "widened except tuple": (
                "def f(x):\n    try:\n        g(x)\n    except (ValueError, KeyError):\n        return 0\n",
                "def f(x):\n    try:\n        g(x)\n    except (ValueError, KeyError, OSError):\n        return 0\n"),
            "equality became membership": ("def f(x):\n    if x == 'a':\n        return None\n    return x\n",
                                           "def f(x):\n    if x in ('a', 'b'):\n        return None\n    return x\n"),
            "condition moved to a variable": (
                "def f(x):\n    if x > 3:\n        raise ValueError('big')\n    return x\n",
                "def f(x):\n    big = x > 3\n    if big:\n        raise ValueError('big')\n    return x\n"),
            "message made conditional": (
                "def f(x):\n    if x:\n        raise ValueError('a')\n    return x\n",
                "def f(x, k):\n    if x:\n        raise ValueError('a' if k else 'b')\n    return x\n"),
            "raise kept, moved inside the function": (
                "def f(x):\n    if x:\n        raise ValueError('a')\n    return x\n",
                "def f(x):\n    if not x:\n        return x\n    else:\n        raise ValueError('a')\n"),
            "two handlers merged": (
                ("def f():\n    try:\n        g()\n    except OSError:\n        pass\n    except ValueError:\n"
                 "        pass\n"),
                "def f():\n    try:\n        g()\n    except (OSError, ValueError):\n        pass\n"),
        }
        for number, (name, (before, after)) in enumerate(cases.items()):
            self.assertEqual(self.listed({"lib.py": before}, {"lib.py": after}, "removed-guard", f"f{number}"), [],
                             name)

    def test_a_removed_guard_is_listed_when_another_function_gains_one_or_the_condition_changes(self):
        """Review round 2: net counts hid real removals; a guard is matched inside its own function."""
        before = ("def f(x):\n    if x is None:\n        raise ValueError('a')\n    return x\n\n\ndef g(x):\n"
                  "    return x\n\n\ndef h(x):\n    if x < 0:\n        raise ValueError('neg')\n    return x\n")
        after = ("def f(x):\n    return x\n\n\ndef g(x):\n    if x is None:\n        raise ValueError('a')\n"
                 "    return x\n\n\ndef h(x):\n    if x > 100:\n        raise ValueError('neg')\n    return x\n")
        found = self.assert_hits({"lib.py": before}, {"lib.py": after}, "removed-guard", 2)
        self.assertEqual([item[1] for item in found], [2, 12])

    def test_one_of_two_guards_with_the_same_exception_deleted_is_listed(self):
        before = "def f(x, y):\n    if x:\n        raise ValueError('x')\n    if y:\n        raise ValueError('y')\n"
        after = "def f(x, y):\n    if x:\n        raise ValueError('x')\n"
        self.assert_hits({"lib.py": before}, {"lib.py": after}, "removed-guard")

    def test_a_guard_deleted_in_another_file_is_listed_even_when_this_file_has_one_like_it(self):
        before = {"a.py": self.BASE, "b.py": self.BASE}
        found = self.listed(before, {"a.py": self.BASE.replace("    assert x > 0, 'positive'\n", "")},
                            "removed-guard")
        self.assertEqual(len(found), 1)


class TestRecomputesExpected(Evidence):
    """Detector 5: a test whose expected value comes from the same call or from a copy of the code under test."""

    PROD = "def f(x):\n    return x * 2\n\n\ndef g(a, b):\n    return a + b\n"
    TEST_HEAD = "import unittest\n\nfrom lib import f, g\n\n\nclass T(unittest.TestCase):\n"

    def module_text(self, body):
        """Return the test module text with one test method holding the body."""
        return self.TEST_HEAD + "".join(f"    {line}\n" if line else "\n" for line in body.split("\n"))

    def run_one(self, body, name="test_a"):
        """Return the detector's items for a test method with this body, each in a folder of its own."""
        self.count = getattr(self, "count", 0) + 1
        text = self.module_text(f"def {name}(self):\n    " + body.replace("\n", "\n    "))
        return self.listed({"lib.py": self.PROD, "tests/test_lib.py": self.TEST_HEAD + "    def test_old(self):\n"
                            "        pass\n"}, {"tests/test_lib.py": text}, "test-recomputes-expected",
                           f"f{self.count}")

    def test_the_hit_shapes_are_listed(self):
        for body in ("assert f(3) == f(3)", "expected = f(3)\nassert f(3) == expected",
                     "self.assertEqual(g(1, 2), g(1, 2))", "expected = g(1, 2)\nself.assertEqual(expected, g(1, 2))"):
            found = self.run_one(body)
            self.assertEqual(len(found), 1, (body, found))

    def test_a_helper_in_the_test_file_that_copies_the_changed_function_is_listed(self):
        before = {"lib.py": "def f(x):\n    return x\n", "tests/test_lib.py": self.TEST_HEAD + "    pass\n"}
        text = ("import unittest\n\nfrom lib import f\n\n\ndef reference(y):\n    return y * 2\n\n\n"
                "class T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(f(3), reference(3))\n")
        after = {"lib.py": self.PROD, "tests/test_lib.py": text}
        found = self.assert_hits(before, after, "test-recomputes-expected")
        self.assertIn("copies", found[0][3])

    def test_a_comparison_with_a_literal_or_a_different_function_is_not_listed(self):
        for body in ("assert f(3) == 6", "self.assertEqual(g(1, 2), 3)", "assert f(3) == g(3, 3)",
                     "assert f(3) == reference(3)"):
            self.assertEqual(self.run_one(body), [], body)

    def test_a_reference_implementation_that_is_not_a_copy_is_not_listed(self):
        before = {"lib.py": "def f(x):\n    return x\n", "tests/test_lib.py": self.TEST_HEAD + "    pass\n"}
        text = ("import unittest\n\nfrom lib import f\n\n\ndef slow_reference(y):\n    return sum([y, y])\n\n\n"
                "class T(unittest.TestCase):\n    def test_a(self):\n        self.assertEqual(f(3), slow_reference(3))\n")
        self.assert_no_hits(before, {"lib.py": self.PROD, "tests/test_lib.py": text}, "test-recomputes-expected")

    def test_idempotence_and_round_trip_tests_are_not_listed(self):
        for body in ("assert f(f(3)) == f(3)", "assert decode(encode(3)) == 3", "assert decode(encode(x)) == x"):
            self.assertEqual(self.run_one(body), [], body)

    def test_a_test_that_says_it_checks_determinism_is_not_listed(self):
        for name in ("test_f_is_deterministic", "test_output_stable", "test_same_result_twice"):
            self.assertEqual(self.run_one("assert f(3) == f(3)", name), [], name)

    def test_a_property_test_through_a_library_is_not_listed(self):
        text = self.TEST_HEAD.replace("import unittest\n", "import unittest\n\nfrom hypothesis import given\n")
        text += "    @given(ints())\n    def test_a(self, x):\n        assert f(x) == f(x)\n"
        before = {"lib.py": self.PROD, "tests/test_lib.py": "x = 1\n"}
        self.assert_no_hits(before, {"tests/test_lib.py": text}, "test-recomputes-expected")

    def test_a_value_read_before_a_change_and_compared_after_it_is_not_listed(self):
        """A snapshot (read, change something, read again, compare) is not a recomputed expectation."""
        for number, body in enumerate((
                "before = f(3)\nself.run_it()\nassert f(3) == before",
                ("with open('a') as handle:\n    before = handle.read()\nself.run_it()\n"
                 "with open('a') as handle:\n    self.assertEqual(handle.read(), before)"))):
            self.count = 100 + number
            self.assertEqual(self.run_one(body), [], body)

    def test_a_test_the_diff_did_not_touch_is_not_listed(self):
        before = {"lib.py": self.PROD, "tests/test_lib.py": self.module_text("def test_old(self):\n    assert f(3) == f(3)")}
        after = {"tests/test_lib.py": before["tests/test_lib.py"] + "\n    def test_new(self):\n        assert f(3) == 6\n"}
        self.assert_no_hits(before, after, "test-recomputes-expected")


class NotChecked(Evidence):
    """What the script cannot read is named, never reported as none found."""

    def test_an_unparseable_file_is_named_and_not_skipped_silently(self):
        items, notes = self.pair({"lib.py": "x = 1\n"}, {"lib.py": "def broken(:\n"})
        self.assertEqual(items, [])
        self.assertIn("lib.py: unparseable", notes)

    def test_non_python_files_are_counted_as_not_read(self):
        _, notes = self.pair({"a.js": "1\n"}, {"a.js": "2\n", "b.go": "package b\n"})
        self.assertIn("2 changed file(s) that are not Python were not read", notes)

    def test_a_deleted_python_file_is_counted_as_not_read(self):
        _, notes = self.pair({"lib.py": "def f():\n    raise ValueError\n"}, {"lib.py": None})
        self.assertIn("1 deleted Python file(s) were not read", notes)

    def test_a_symlink_as_a_changed_file_is_not_followed(self):
        if not can_symlink():
            self.skipTest("no symlinks here")
        target = os.path.join(self.repo, "real.py")
        write(self.repo, "real.py", "x = 1\n")
        base = self.commit("real")
        os.remove(target)
        os.symlink(os.path.join(os.path.dirname(self.repo), "outside.py"), target)
        head = self.commit("link")
        items, notes = diff_evidence.analyse(self.repo, base, head)
        self.assertEqual(items, [])
        self.assertIn("real.py: not a regular file", notes)

    def test_a_fifo_in_the_working_tree_does_not_hang_the_run(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("no fifo here")
        write(self.repo, "lib.py", "x = 1\n")
        base = self.commit("one")
        write(self.repo, "lib.py", "x = 1\n\n\ndef spare():\n    return 2\n")
        head = self.commit("two")
        os.mkfifo(os.path.join(self.repo, "pipe.py"))
        done = []
        worker = threading.Thread(target=lambda: done.append(diff_evidence.analyse(self.repo, base, head)),
                                  daemon=True)
        worker.start()
        worker.join(60)
        self.assertFalse(worker.is_alive(), "the run hung on a fifo")
        self.assertEqual(len(done[0][0]), 1)

    def test_a_revision_that_names_no_commit_is_reported_not_raised(self):
        items, notes = diff_evidence.analyse(self.repo, "no-such", "HEAD")
        self.assertEqual(items, [])
        self.assertTrue(notes[0].startswith("nothing:"), notes)


class Hostile(Evidence):
    """A repository's own config and attributes run no program."""

    def test_a_hostile_git_config_runs_nothing(self):
        marker = os.path.join(self.repo, "ran-marker")
        command = f"touch {marker}"
        write(self.repo, ".gitattributes", "*.py diff=evil filter=evil\n")
        before = {"lib.py": "def old():\n    return 1\n"}
        for name, text in before.items():
            write(self.repo, name, text)
        base = self.commit("one")
        write(self.repo, "lib.py", before["lib.py"] + "\n\ndef spare():\n    return 2\n")
        head = self.commit("two")
        config = os.path.join(self.repo, ".git", "config")
        with open(config, "a", encoding="utf-8") as handle:
            handle.write(f'[core]\n\tfsmonitor = {command}\n[filter "evil"]\n\tclean = {command}\n\tsmudge = {command}\n'
                         f'[credential]\n\thelper = !{command}\n[diff "evil"]\n\ttextconv = {command}\n'
                         f'[diff]\n\texternal = {command}\n')
        self.git("status", "--short")  # proves the config would run a program on an ordinary read
        self.assertTrue(os.path.exists(marker), "the hostile config does not fire here, so the test proves nothing")
        os.remove(marker)
        items, _ = diff_evidence.analyse(self.repo, base, head)
        self.assertFalse(os.path.exists(marker), "a program named in .git/config ran")
        self.assertEqual([item[2] for item in items], ["dead-on-arrival"])


class Hardening(Evidence):
    """Every git call carries the safe settings, so a caller of analyse() is as safe as the command line is."""

    def pair_of_commits(self):
        """Return (base, head) of a change that lists one item."""
        write(self.repo, "lib.py", "x = 1\n")
        base = self.commit("one")
        write(self.repo, "lib.py", "x = 1\n\n\ndef spare():\n    return 2\n")
        return base, self.commit("two")

    def test_every_git_call_gets_the_read_flags_and_no_fetch_no_transport_and_the_environment_is_put_back(self):
        base, head = self.pair_of_commits()
        seen = []
        real = diff_evidence.loop_paths.asked_git

        def spy(repo, *args):
            """Record the arguments and the settings in force, then run the call."""
            seen.append((args, os.environ.get("GIT_NO_LAZY_FETCH"), os.environ.get("GIT_ALLOW_PROTOCOL")))
            return real(repo, *args)

        with mock.patch.dict(os.environ, {}, clear=False), \
                mock.patch.object(diff_evidence.loop_paths, "asked_git", spy):
            os.environ.pop("GIT_ALLOW_PROTOCOL", None)
            os.environ.pop("GIT_NO_LAZY_FETCH", None)
            diff_evidence.analyse(self.repo, base, head)
            self.assertNotIn("GIT_ALLOW_PROTOCOL", os.environ)
            self.assertNotIn("GIT_NO_LAZY_FETCH", os.environ)
        self.assertGreater(len(seen), 5)
        for args, lazy, protocols in seen:
            self.assertEqual(args[:len(diff_evidence.READ_FLAGS)], diff_evidence.READ_FLAGS)
            self.assertEqual((lazy, protocols), ("1", ""), args)
        for setting in ("core.fsmonitor=false", "diff.external=", "protocol.allow=never"):
            self.assertIn(setting, diff_evidence.READ_FLAGS)

    def test_a_partial_clone_with_a_hostile_promisor_config_runs_nothing_when_analyse_is_called_directly(self):
        source = os.path.join(self.repo, "source")
        os.makedirs(source)
        self.git("init", "-q", "-b", "main", repo=source)
        self.git("config", "uploadpack.allowFilter", "true", repo=source)
        self.git("config", "uploadpack.allowAnySHA1InWant", "true", repo=source)
        write(source, "m.py", "def f(x):\n    return x\n")
        self.commit_in(source, "one")
        write(source, "m.py", "def f(x, k=1):\n    return x\n")
        self.commit_in(source, "two")
        clone = os.path.join(self.repo, "clone")
        self.git("clone", "-q", "--no-checkout", "--filter=blob:none", "file://" + source, clone)
        marker = os.path.join(self.repo, "ran-uploadpack")
        self.git("config", "remote.origin.uploadpack", f"touch {marker}; git-upload-pack", repo=clone)
        blob = self.git("rev-parse", "HEAD:m.py", repo=clone)
        self.git("cat-file", "blob", blob, repo=clone)  # an ordinary read fetches, and the config runs a program
        self.assertTrue(os.path.exists(marker), "the hostile config does not fire here, so the test proves nothing")
        os.remove(marker)
        diff_evidence.analyse(clone, "HEAD~1", "HEAD")
        self.assertFalse(os.path.exists(marker), "analyse() ran a program named in the repository's config")

    def commit_in(self, folder, message):
        """Commit everything in another repository."""
        self.git("add", "-A", repo=folder)
        self.git("commit", "-q", "-m", message, repo=folder)

    def test_the_report_file_is_opened_without_following_a_link_and_private(self):
        flags = []
        real = os.open

        def spy(path, mode, *rest):
            """Record the flags and permission bits, then open."""
            flags.append((mode, rest))
            return real(path, mode, *rest)

        target = os.path.join(self.repo, "report.md")
        with mock.patch.object(diff_evidence.os, "open", spy):
            diff_evidence.write_report("text\n", target)
        self.assertEqual(len(flags), 1)
        if hasattr(os, "O_NOFOLLOW"):
            self.assertTrue(flags[0][0] & os.O_NOFOLLOW)
        self.assertEqual(flags[0][1], (0o600,))

    def test_a_new_file_lists_no_option_or_environment_read_even_at_module_level(self):
        script = "import argparse\nimport os\n\nparser = argparse.ArgumentParser()\nparser.add_argument('--new')\n" \
                 "mode = os.getenv('MODE')\n"
        self.assert_no_hits({"keep.py": "x = 1\n"}, {"script.py": script}, "new-knob")

    def test_the_report_header_escapes_a_revision_name_and_names_what_is_not_read(self):
        text = diff_evidence.render("a\x1b[31mb", "HEAD", [], ["x.py: unparseable"])
        self.assertNotIn("\x1b", text)
        self.assertIn("does not parse", text)
        self.assertIn("`continue` and `sys.exit()`", text)


class Ticks:
    """A fake clock: each read moves it one second on, so the time box ends after a fixed number of checks."""

    def __init__(self):
        """Start at zero with no reads."""
        self.reads = 0

    def __call__(self):
        """Return the next second and count the read."""
        self.reads += 1
        return float(self.reads)


class Bounds(Evidence):
    """The size cap and the time box; both are judged by the work done, never by the wall clock."""

    def functions_text(self, count, start=0):
        """Return module text of `count` unused functions of five lines each."""
        return "".join(f"def spare_{start + n}(a):\n    if a:\n        return a\n    return {n}\n\n\n"
                       for n in range(count))

    def many(self, files, per_file):
        """Add `files` modules of `per_file` functions each (6 lines apiece); return (base, head)."""
        self.git("commit", "-q", "--allow-empty", "-m", "empty")
        base = self.git("rev-parse", "HEAD")
        for number in range(files):
            write(self.repo, f"pkg/m{number}.py", self.functions_text(per_file, number * per_file))
        return base, self.commit("many")

    def test_a_file_over_the_parse_cap_is_named_not_read(self):
        write(self.repo, "big.py", "x = 1\n")
        base = self.commit("small")
        write(self.repo, "big.py", "# " + "x" * diff_evidence.MAX_FILE_BYTES + "\n\n\ndef spare():\n    return 1\n")
        head = self.commit("big")
        items, notes = diff_evidence.analyse(self.repo, base, head)
        self.assertEqual(items, [])
        self.assertIn("big.py: over 256 KiB, not parsed", notes)

    def test_a_file_just_under_the_parse_cap_is_read(self):
        write(self.repo, "big.py", "x = 1\n")
        base = self.commit("small")
        tail = "\n\ndef spare():\n    return 1\n"
        write(self.repo, "big.py", "#" + "x" * (diff_evidence.MAX_FILE_BYTES - len(tail) - 2) + "\n" + tail)
        head = self.commit("big")
        items, notes = diff_evidence.analyse(self.repo, base, head)
        self.assertEqual([item[2] for item in items], ["dead-on-arrival"], notes)

    def test_a_diff_of_ten_thousand_lines_finishes_inside_its_time_box_and_lists_every_name(self):
        base, head = self.many(files=20, per_file=84)  # 20 x 84 x 6 lines = 10,080 added lines
        # The box is wall-clock in production; here it counts the CPU of this process and of the git children it has
        # waited for, so a busy runner cannot trip it and a slow git still can. Every other `time` name is the real one.
        def cpu_seconds():
            """Return the CPU seconds spent so far by this process and by the children it has waited for."""
            spent = os.times()
            return spent.user + spent.system + spent.children_user + spent.children_system

        cpu_clock = mock.Mock(wraps=time, monotonic=cpu_seconds)
        with mock.patch.object(diff_evidence, "time", cpu_clock):
            items, notes = diff_evidence.analyse(self.repo, base, head)
        self.assertFalse([note for note in notes if "time limit" in note], notes)
        self.assertEqual(len(items), 20 * 84)

    def test_work_grows_with_the_diff_not_faster_than_the_diff(self):
        """4x the lines costs under 8x the time-box checks (a count of work done, never a clock)."""
        small = self.checks(5)
        large = self.checks(20)
        self.assertGreater(small, 0)
        self.assertGreater(large, small)
        self.assertLess(large, 8 * small, (small, large))

    def test_deeply_nested_functions_with_a_changed_test_grow_linearly(self):
        """The shape that was 4.8x for 4x: 60 nested defs, a long innermost body, one changed test file."""
        def build(statements):
            """Return (base, head) of the nested module and a test that gains `assert f0(1) == f0(1)`."""
            heads = [" " * depth + f"def f{depth}(a):" for depth in range(60)] + [" " * 60 + "x = 1"] * statements
            write(self.repo, "m.py", "\n".join(heads) + "\n")
            write(self.repo, "test_m.py", "def test_a():\n    assert 1 == 1\n")
            first = self.commit("before")
            write(self.repo, "m.py", "\n".join(heads) + "\n" + " " * 60 + "y = 2\n")
            write(self.repo, "test_m.py", "def test_a():\n    assert 1 == 1\n    assert f0(1) == f0(1)\n")
            return first, self.commit("after")

        def nodes(statements):
            """Return the syntax nodes read and the items listed; a counted read stands in for a CPU second."""
            first, last = build(statements)
            read = [0]

            def walk(node):
                """Yield what `ast.walk` yields and count it."""
                for part in ast.walk(node):
                    read[0] += 1
                    yield part

            def children(node):
                """Yield what `ast.iter_child_nodes` yields and count it."""
                for part in ast.iter_child_nodes(node):
                    read[0] += 1
                    yield part

            def dump(node, *args, **kwargs):
                """Return `ast.dump` and count its characters."""
                text = ast.dump(node, *args, **kwargs)
                read[0] += len(text)
                return text

            counting = types.SimpleNamespace(**{**vars(ast), "walk": walk, "iter_child_nodes": children, "dump": dump})
            with mock.patch.object(diff_evidence, "ast", counting):
                items, _ = diff_evidence.analyse(self.repo, first, last)
            return read[0], items

        small, items = nodes(900)  # 3,600 statements is 4x and still under the 256 KiB parse cap (4,000 is over it)
        large, more = nodes(3600)
        self.assertEqual([item[2] for item in items], ["test-recomputes-expected"])
        self.assertEqual([item[2] for item in more], ["test-recomputes-expected"])
        self.assertLess(large, 8 * small, (small, large))

    def test_the_parsed_trees_kept_stay_under_the_source_cap(self):
        names = {}
        for number in range(12):
            names[f"m{number}.py"] = "x = 1\n" + "#" + "y" * 200_000 + "\n"
        for name, text in names.items():
            write(self.repo, name, text)
        head = self.commit("many")
        run = diff_evidence.Run(self.repo, head, head)
        for name in names:
            self.assertIsNotNone(run.parsed("head", name))
        self.assertLessEqual(run.cached_bytes, diff_evidence.MAX_CACHED_BYTES)
        self.assertLess(len(run.cache), len(names))

    def test_added_names_with_a_large_packaging_file_finish_in_seconds_not_a_minute(self):
        """The packaging file is read into a set of words once: 3,000 names beside 450 KB of words, an absolute bound."""
        write(self.repo, "pyproject.toml", "# " + "word " * 90_000 + "\n")
        write(self.repo, "m.py", "x = 1\n")
        first = self.commit("before")
        write(self.repo, "m.py", "x = 1\n" + "".join(f"\ndef spare_{n}():\n    return {n}\n" for n in range(3000)))
        last = self.commit("after")
        start = time.process_time()
        items, _ = diff_evidence.analyse(self.repo, first, last)
        self.assertEqual(len(items), 3000)
        self.assertLess(time.process_time() - start, 6.0)  # the version that searched the text per name took minutes

    def helper_case(self, count):
        """Commit a 290-line helper copy and a test with `count` assertions on it; return (base, head)."""
        body = "".join(f"    x{n} = {n}\n" for n in range(290))
        write(self.repo, "p.py", "def ref(a):\n    return a\n")
        write(self.repo, "test_p.py", "def test_a():\n    pass\n")
        first = self.commit("before")
        write(self.repo, "p.py", "def ref(a):\n" + body + "    return a\n")
        write(self.repo, "test_p.py", "def helper(a):\n" + body + "    return a\n\n\ndef test_a():\n"
              + "    assert ref(1) == helper(1)\n" * count)
        return first, self.commit("after")

    def test_a_helper_copy_is_dumped_once_however_many_assertions_use_it(self):
        first, last = self.helper_case(1000)
        calls = []
        real = diff_evidence.normal_body
        with mock.patch.object(diff_evidence, "normal_body", lambda function: calls.append(function) or real(function)):
            items, _ = diff_evidence.analyse(self.repo, first, last)
        self.assertEqual(len(items), 1000)
        self.assertLessEqual(len(calls), 4)

    def test_assertions_stop_being_read_when_the_time_is_up(self):
        first, last = self.helper_case(1000)
        ticks = []

        def over(_):
            """Say the time is up after the 300th question."""
            ticks.append(1)
            return len(ticks) > 300

        with mock.patch.object(diff_evidence.Budget, "over", over):
            items, _ = diff_evidence.analyse(self.repo, first, last)
        self.assertLess(len(items), 1000)

    def guard_module(self, count, names):
        """Return module text with one function of `count` guards `if <name>N: raise E`."""
        return "def f(x):\n" + "".join(f"    if {names}{n}:\n        raise E{n % 3}('m')\n" for n in range(count))

    def test_thousands_of_replaced_guards_in_one_function_are_matched_in_linear_work(self):
        """6,000 guards all replaced by different ones: the matching is hashed, not a scan of every pair."""
        write(self.repo, "m.py", self.guard_module(6000, "b"))
        first = self.commit("before")
        write(self.repo, "m.py", self.guard_module(6000, "c"))
        last = self.commit("after")
        calls = []
        real = diff_evidence.like
        with mock.patch.object(diff_evidence, "like", lambda *args: calls.append(1) or real(*args)):
            start = time.process_time()
            items, notes = diff_evidence.analyse(self.repo, first, last)
            seconds = time.process_time() - start
        self.assertLessEqual(len(calls), 6000 * 4)
        self.assertLess(seconds, 6.0)  # the pairwise version took 12 s for 5,000 and 40 s for 11,000
        self.assertTrue(len([item for item in items if item[2] == "removed-guard"]) == 6000 or any(
            "time limit" in note or "too many guards" in note for note in notes), notes)

    def test_guards_that_all_share_a_name_stop_at_the_work_limit_with_a_note(self):
        """6,000 guards on `x`, all replaced by others on `x`: every pair would be tried, so the limit stops it."""
        def module(offset):
            """Return a function of 6,000 guards `if x > N: raise E`."""
            return "def f(x):\n" + "".join(f"    if x > {n + offset}:\n        raise E('m')\n" for n in range(6000))

        write(self.repo, "m.py", module(0))
        first = self.commit("before")
        write(self.repo, "m.py", module(100000))
        last = self.commit("after")
        start = time.process_time()
        _, notes = diff_evidence.analyse(self.repo, first, last)
        self.assertLess(time.process_time() - start, 8.0)
        self.assertTrue(any("too many guards to match" in note for note in notes), notes)

    def test_too_many_changed_files_or_bytes_stop_before_git_reads_their_content(self):
        for number in range(8):
            write(self.repo, f"d/m{number}.py", "x = 1\n")
        first = self.commit("many")
        for number in range(8):
            write(self.repo, f"d/m{number}.py", "x = 1\ny = 2\n")
        last = self.commit("more")
        with mock.patch.object(diff_evidence, "MAX_CHANGED_FILES", 5):
            items, notes = diff_evidence.analyse(self.repo, first, last)
        self.assertEqual(items, [])
        self.assertTrue(notes[0].startswith("nothing: not checked, 8 changed Python files"), notes)
        with mock.patch.object(diff_evidence, "MAX_CHANGED_BYTES", 20):
            items, notes = diff_evidence.analyse(self.repo, first, last)
        self.assertEqual(items, [])
        self.assertTrue(notes[0].startswith("nothing: not checked, the changed Python files hold"), notes)

    def test_a_packaging_file_over_the_parse_cap_is_named_as_not_read(self):
        write(self.repo, "pyproject.toml", "# " + "w" * diff_evidence.MAX_FILE_BYTES + "\n")
        write(self.repo, "m.py", "x = 1\n")
        first = self.commit("before")
        write(self.repo, "m.py", "x = 1\n\n\ndef spare():\n    return 1\n")
        last = self.commit("after")
        _, notes = diff_evidence.analyse(self.repo, first, last)
        self.assertTrue(any(note.startswith("pyproject.toml: over 256 KiB") for note in notes), notes)

    def test_the_time_box_is_checked_per_file_so_many_changed_files_stop_early(self):
        base = self.git("rev-parse", "HEAD")
        for number in range(300):
            write(self.repo, f"d/m{number}.py", "x = 1\n")
        first = self.commit("many")
        for number in range(300):
            write(self.repo, f"d/m{number}.py", "x = 1\n\n\ndef spare():\n    return 1\n")
        last = self.commit("more")
        with mock.patch.object(diff_evidence, "SECONDS_PER_10K_LINES", 1e9):
            every, notes = diff_evidence.analyse(self.repo, first, last, Ticks())
        self.assertEqual(len(every), 300)
        self.assertFalse([note for note in notes if "time limit" in note], notes)
        listed = [f"time limit: {detector.__name__.replace('_', '-')} was not run"
                  for detector in diff_evidence.DETECTORS]
        stopped = {}
        for limit in (50.0, 1500.0, 2500.0):  # in checks: the fake clock moves one second per check
            ticks = Ticks()
            with mock.patch.object(diff_evidence, "SECONDS_PER_10K_LINES", limit):
                items, notes = diff_evidence.analyse(self.repo, first, last, ticks)
            self.assertLess(len(items), 300)
            self.assertLessEqual(ticks.reads, limit + 20, "the run went on past its limit")
            self.assertTrue(any(note.startswith("time limit") for note in notes), notes)
            missed = [text for text in listed if text in notes]
            # every detector after the stop is named, and only those
            self.assertEqual(missed, listed[len(listed) - len(missed):], notes)
            stopped[limit] = (len(items), len(missed))
        self.assertEqual(stopped[50.0], (0, 4))  # the stop came inside the first detector: the other four are named
        self.assertEqual(stopped[1500.0][1], 3)
        self.assertGreater(stopped[1500.0][0], 0)
        self.assertGreater(stopped[2500.0][0], stopped[1500.0][0])  # more work allowed, more of the diff read
        self.assertEqual(base, self.git("rev-parse", "HEAD~2"))

    def checks(self, files):
        """Return how many times the time box was asked in an analysis of `files` modules, 84 functions each."""
        base, head = self.many(files, 84)
        ticks = Ticks()
        with mock.patch.object(diff_evidence, "SECONDS_PER_10K_LINES", 1e9):  # out of reach: count, never stop
            diff_evidence.analyse(self.repo, base, head, ticks)
        self.git("reset", "-q", "--hard", base)
        return ticks.reads

    def test_when_the_time_is_up_the_rest_is_named_as_not_checked(self):
        write(self.repo, "lib.py", "x = 1\n")
        base = self.commit("one")
        write(self.repo, "lib.py", "x = 1\n\n\ndef spare():\n    return 2\n")
        head = self.commit("two")
        with mock.patch.object(diff_evidence, "SECONDS_PER_10K_LINES", 0.0):  # the first check after the start is late
            items, notes = diff_evidence.analyse(self.repo, base, head, Ticks())
        self.assertEqual(items, [])
        self.assertTrue(any("time limit" in note for note in notes), notes)


class Command(Evidence):
    """The command line: it writes the report and exits 0 whatever it finds."""

    def two_commits(self):
        """Return (base, head) of a change that lists one item."""
        write(self.repo, "lib.py", "x = 1\n")
        base = self.commit("one")
        write(self.repo, "lib.py", "x = 1\n\n\ndef spare():\n    return 2\n")
        return base, self.commit("two")

    def test_a_listed_item_prints_numbered_with_file_line_detector_and_tier_and_exits_0(self):
        base, head = self.two_commits()
        code, out, _ = run_script("diff_evidence.py", base, head, "--repo", self.repo)
        self.assertEqual(code, 0)
        self.assertIn("1. lib.py:4 [dead-on-arrival, tier B]", out)
        self.assertIn("## Not checked", out)

    def test_out_names_a_file_or_a_folder(self):
        base, head = self.two_commits()
        folder = os.path.join(self.repo, "out")
        os.makedirs(folder)
        for target, result in ((os.path.join(folder, "r.md"), "r.md"), (folder, "yagni-evidence.md")):
            code, out, _ = run_script("diff_evidence.py", base, head, "--repo", self.repo, "--out", target)
            self.assertEqual((code, out), (0, ""))
            with open(os.path.join(folder, result), encoding="utf-8") as handle:
                self.assertIn("dead-on-arrival", handle.read())

    @unittest.skipIf(os.name == "nt", "no POSIX permission bits")
    def test_a_new_report_file_is_private_to_its_owner(self):
        base, head = self.two_commits()
        target = os.path.join(self.repo, "private.md")
        run_script("diff_evidence.py", base, head, "--repo", self.repo, "--out", target)
        self.assertEqual(os.stat(target).st_mode & 0o077, 0)

    def test_a_report_path_that_is_a_symlink_is_not_written_through(self):
        if not can_symlink():
            self.skipTest("no symlinks here")
        base, head = self.two_commits()
        victim = write(self.repo, "victim.txt", "keep\n")
        link = os.path.join(self.repo, "report.md")
        os.symlink(victim, link)
        code, out, err = run_script("diff_evidence.py", base, head, "--repo", self.repo, "--out", link)
        self.assertEqual(code, 0)
        self.assertIn("not written", err)
        self.assertIn("dead-on-arrival", out)
        with open(victim, encoding="utf-8") as handle:
            self.assertEqual(handle.read(), "keep\n")

    def test_a_missing_revision_exits_0_and_says_nothing_was_checked(self):
        code, out, _ = run_script("diff_evidence.py", "no-such", "HEAD", "--repo", self.repo)
        self.assertEqual(code, 0)
        self.assertIn("nothing:", out)

    def test_a_clean_diff_says_how_many_it_listed_not_that_none_were_found(self):
        write(self.repo, "lib.py", "x = 1\n")
        base = self.commit("one")
        write(self.repo, "lib.py", "x = 2\n")
        head = self.commit("two")
        code, out, _ = run_script("diff_evidence.py", base, head, "--repo", self.repo)
        self.assertEqual(code, 0)
        self.assertIn("0 items listed by the shapes below.", out)
        self.assertNotIn("none found", out)


if __name__ == "__main__":
    unittest.main()
