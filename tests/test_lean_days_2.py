"""Ordinary days of the lean loop, area 2: the kind of work and the tests. Only the days that hold are tests.

The list of 30 days and what was printed: org-plan discovery/2026-12-24-lean-days-2.md (walked at 080eaaef).
"""
# Days that show a gap, not tested here (none is skipped or marked as an expected failure):
# D07  only a test is asked for and it passes: "The one point is not shown by a test".
# D08  only a test is asked for and it shows a bug: the pull request opens with the red test. A new failing test that
#      shown.md does not name ships as "done and shown", with nothing said.
# D11  a question: the last step repeats `gh pr create` for a branch with no commit, which GitHub refuses.
# D21  assertIn('blue', COLORS) on the changed value is called "no assertion in it uses a result".
# D22  files a test run writes (no ignore rule) are committed and pushed. So is the person's own untracked file.
# D23, D24, D30  a one-line JavaScript or TypeScript test is called "no assertion in it uses a result".
# D26  Rust tests inside the source file: "not shown ... did not run without the change, and nothing says why".
# D29  an ignored .env the tests read: an old test is said to have failed before the change, though it passes.
# Unclear (works, but the words do not help): D02, D03, D13, D16, D18, D19. D27 (Gradle) held, too slow for here.
import importlib.util
import os
import shutil
import time
import unittest

from helpers import write
from lean_walk import CODE, TEST, LeanWalk, named, next_line

REQUEST = "Make slugify join the words with a hyphen."
PLAIN = "def slugify(text):\n    return text\n"
OLD = ("import unittest\n\nfrom slug import slugify\n\n\nclass Old(unittest.TestCase):\n"
       "    def test_a_word_stays(self):\n        self.assertEqual(slugify('a'), 'a')\n")
BASE = {"slug.py": PLAIN, "tests/__init__.py": "", "tests/test_old.py": OLD}
UNITTEST = "python3 -m unittest discover -s tests -t ."
SHOWN = "P1: tests/test_slug.py::Words::test_words\n"
WORK = {"slug.py": CODE, "tests/test_slug.py": TEST}
ALL_PASS = "Old tests: every one that passed before still passes."


class Day(LeanWalk):
    """A project of one day, walked from the first line to the last words."""

    def project_is(self, files=None, tests=UNITTEST, extra=""):
        """Make the project these files, with this test command and no lint command."""
        for path in ("slug.py", "tests/__init__.py", "tests/test_old.py"):
            os.remove(os.path.join(self.repo, path))
        for path, text in (BASE if files is None else files).items():
            write(self.repo, path, text)
        self.commit("the project")
        self.git("push", "-q", "origin", "main")
        settings = os.path.join(self.project, "engineering-loop.md")
        with open(settings, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        said = {"- Unit tests:": f"`{tests}`" if tests else "none", "- Lint / format / type check:": "none"}
        for number, line in enumerate(lines):
            for label, value in said.items():
                if line.startswith(label):
                    lines[number] = f"{label} {value}"
        write(self.project, "engineering-loop.md", "\n".join(lines) + "\n" + extra)

    def build_step(self, request, files, touches="none"):
        """Open the run and give the points; return the build step."""
        out = self.step(self.first())
        body = f"Request:\n{request}\nP1: {request}\nFiles: {files}\nTouches: {touches}\nAssumed: none\n"
        self.put(named(out, "points.md"), body)
        return self.step(next_line(out))

    def worked(self, out, files, shown, remove=()):
        """Do the builder's work and return the next step."""
        for path, text in files.items():
            write(self.repo, path, text)
        for path in remove:
            os.remove(os.path.join(self.repo, path))
        self.put(named(out, "shown.md"), shown)
        return self.step(next_line(out))

    def day(self, files, shown, request=REQUEST, expected="slug.py, tests/test_slug.py", touches="none"):
        """Walk a run whose work is right at the first try; return the last step."""
        out = self.worked(self.build_step(request, expected, touches), files, shown)
        self.assertNotIn("to fix", out)
        return self.finish(out)

    def pushed(self):
        """Return the files the pushed branch changes."""
        return self.git("diff", "--name-only", "main", "origin/loop/slug").split()

    def over(self, out, *words):
        """Assert the run ended with a pull request and these words."""
        for one in ("The run is over.", "/pull/7", *words):
            self.assertIn(one, out)
        self.assertEqual(self.git("status", "--porcelain"), "")


class Days(Day):
    """The days that hold."""

    def test_d01_no_tests_and_no_test_command(self):
        self.project_is({"slug.py": PLAIN}, tests="")
        out = self.day({"slug.py": CODE}, "P1: no test: the project has no tests\n", expected="slug.py")
        self.over(out, "The old tests were not run.", "the project has no test command")

    def test_d04_d05_d06_text_settings_and_a_lock_file_only(self):
        """One run of three points, as the three walks take the same way: no test is asked, the old ones run."""
        was = {"README.md": "Teh slugs\n", "config.json": '{"retries": 3}\n', "requirements.lock": "six==1.16.0\n"}
        now = {"README.md": "The slugs\n", "config.json": '{"retries": 5}\n', "requirements.lock": "six==1.17.0\n"}
        asked = ["Fix the spelling of Teh in the README.", "Set retries to 5 in config.json.",
                 "Raise six to 1.17.0 in requirements.lock."]
        self.project_is({**BASE, **was})
        out = self.step(self.first())
        points = "".join(f"P{number}: {one}\n" for number, one in enumerate(asked, 1))
        self.put(named(out, "points.md"), f"Request:\n{' '.join(asked)}\n{points}Files: {', '.join(now)}\n"
                                          "Touches: package\nAssumed: none\n")
        out = self.worked(self.step(next_line(out)), now,
                          "".join(f"P{number}: no test: text only\n" for number in (1, 2, 3)))
        self.assertNotIn("to fix", out)
        self.over(self.finish(out), "None of the 3 points is shown by a test.", ALL_PASS)
        self.assertEqual(self.pushed(), sorted(now))

    def test_d09_only_a_deletion_of_a_function(self):
        self.project_is({**BASE, "slug.py": PLAIN + "\n\ndef unused():\n    return 1\n"})
        out = self.day({"slug.py": PLAIN}, "P1: no test: a deletion\n",
                       "Delete the unused function unused from slug.py.", "slug.py")
        self.over(out, ALL_PASS)

    def test_d10_a_module_deleted_with_its_test_as_asked(self):
        test = ("import unittest\n\nfrom extra import twice\n\n\nclass Twice(unittest.TestCase):\n"
                "    def test_twice(self):\n        self.assertEqual(twice(2), 4)\n")
        self.project_is({**BASE, "extra.py": "def twice(x):\n    return x * 2\n", "tests/test_extra.py": test})
        name = "tests/test_extra.py::Twice::test_twice"
        out = self.build_step("Delete the module extra.py together with its tests.", "extra.py, tests/test_extra.py")
        out = self.worked(out, {}, f"P1: no test: deleted as asked; removes: {name}\n",
                          remove=("extra.py", "tests/test_extra.py"))
        self.assertIn("Reader: an existing test was changed", out)
        self.reply(out, f"ASKED | {name} | the request asks for it\nEND\n")
        out = self.finish(self.step(next_line(out)))
        self.over(out, "1 old test was changed to fit", "(removed, for P1)")
        self.assertEqual(self.pushed(), ["extra.py", "tests/test_extra.py"])

    def test_d12_tests_slower_than_one_call_waits(self):
        slow = ("import time, unittest\n\n\nclass Slow(unittest.TestCase):\n    def test_slow(self):\n"
                "        time.sleep(1.5)\n")
        self.project_is({**BASE, "tests/test_slow.py": slow})
        self.env["ENGINEERING_LOOP_CHECK_WAIT"] = "0.5"
        out = self.worked(self.build_step(REQUEST, "slug.py, tests/test_slug.py"), WORK, SHOWN)
        self.assertIn("Still checking", out)
        for _ in range(30):
            if "Still checking" not in out:
                break
            time.sleep(0.5)
            out = self.step(next_line(out))
        self.assertNotIn("started once more", out)
        self.over(self.finish(out), "The one point is done and shown.", ALL_PASS)

    def test_d14_an_old_test_that_fails_once(self):
        mark = os.path.join(self.env["ENGINEERING_LOOP_HOME"], "ran-once")
        flaky = ("import os, unittest\n\n\nclass Net(unittest.TestCase):\n    def test_flaky(self):\n"
                 f"        first = not os.path.exists({mark!r})\n        open({mark!r}, 'w').close()\n"
                 "        self.assertFalse(first)\n")
        self.project_is({**BASE, "tests/test_net.py": flaky})
        self.over(self.day(WORK, SHOWN), "The one point is done and shown.", ALL_PASS)

    def test_d15_a_test_red_before_the_change(self):
        red = ("import unittest\n\n\nclass Red(unittest.TestCase):\n    def test_red(self):\n"
               "        self.assertEqual(1, 2)\n")
        self.project_is({**BASE, "tests/test_red.py": red})
        self.over(self.day(WORK, SHOWN), "Already failing before this change: tests/test_red.py::Red::test_red.")

    def test_d17_two_test_commands(self):
        other = ("import unittest\n\nfrom slug import slugify\n\n\nclass It(unittest.TestCase):\n"
                 "    def test_it(self):\n        self.assertTrue(slugify('x'))\n")
        self.project_is({**BASE, "it/__init__.py": "", "it/test_it.py": other},
                        extra="- Integration tests: `python3 -m unittest discover -s it -t .`\n")
        self.over(self.day(WORK, SHOWN), "The one point is done and shown.", ALL_PASS)
        ran = [row["line"] for row in self.record()["facts"]["commands"] if row["end"] == "pass"]
        self.assertIn("python3 -m unittest discover -s it -t .", ran)

    @unittest.skipUnless(importlib.util.find_spec("six"), "six is not installed here")
    def test_d20_a_package_that_is_installed_and_asked_for(self):
        code = "import six\n\n\ndef slugify(text):\n    return '-'.join(six.text_type(text).lower().split())\n"
        out = self.day({"slug.py": code, "tests/test_slug.py": TEST, "requirements.txt": "six==1.17.0\n"}, SHOWN,
                       "Make slugify join the words with a hyphen using the six package.",
                       "slug.py, tests/test_slug.py, requirements.txt", "package")
        self.over(out, "The one point is done and shown.", "using the six package", ALL_PASS)

    @unittest.skipUnless(shutil.which("go"), "no go here")
    def test_d25_a_go_module(self):
        body = 'package slug\n\nimport "testing"\n\nfunc %s(t *testing.T) {\n\tif Slugify("%s") != "%s" {\n'
        body += '\t\tt.Fatal("bad")\n\t}\n}\n'
        self.project_is({"go.mod": "module example.com/slug\n\ngo 1.22\n",
                         "slug.go": "package slug\n\nfunc Slugify(s string) string { return s }\n",
                         "old_test.go": body % ("TestWord", "a", "a")}, tests="go test ./...")
        code = ('package slug\n\nimport "strings"\n\nfunc Slugify(s string) string {\n'
                '\treturn strings.Join(strings.Fields(strings.ToLower(s)), "-")\n}\n')
        out = self.day({"slug.go": code, "slug_test.go": body % ("TestWords", "a b", "a-b")},
                       "P1: slug_test.go::TestWords\n", expected="slug.go, slug_test.go")
        self.over(out, "done, shown by slug_test.go::TestWords", ALL_PASS)

    @unittest.skipUnless(importlib.util.find_spec("pytest"), "pytest is not installed here")
    def test_d28_pytest_with_parameters(self):
        old = "from slug import slugify\n\n\ndef test_word():\n    assert slugify('a') == 'a'\n"
        new = ("import pytest\n\nfrom slug import slugify\n\n\n@pytest.mark.parametrize('a,b', [('a b', 'a-b'), "
               "('c d', 'c-d')])\ndef test_words(a, b):\n    assert slugify(a) == b\n")
        self.project_is({**BASE, "tests/test_old.py": old}, tests="python3 -m pytest")
        out = self.day({"slug.py": CODE, "tests/test_slug.py": new}, "P1: tests/test_slug.py::test_words\n")
        self.over(out, "done, shown by tests/test_slug.py::test_words", ALL_PASS)


def load_tests(loader, tests, pattern):
    """Run this module's days, not the fixtures they stand on."""
    return loader.loadTestsFromTestCase(Days)


if __name__ == "__main__":
    unittest.main()
