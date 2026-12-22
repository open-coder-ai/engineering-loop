"""Tests for the lock: a file that can hold no test, or holds none, is locked by its hash with no red record."""
import os
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
from check_tests_locked_red import names_file, why_red  # noqa: E402
from helpers import run_script, write  # noqa: E402
from test_check_tests_locked_helper import HelperFilesNeedNoRedRecord as Run  # noqa: E402

NO_TEST = {
    "tests/cases.json": '{"A b": "a-b"}\n', "pytest.ini": "[pytest]\n", "tests/__snapshots__/a.snap": "exports[`a`]\n",
    "tests/data.csv": "a,b\n", "tests/helpers.js": "export const x = 'test this';\n",
    "tests/helpers.ts": "export const row = (id: number) => ({ id });\n", "test/helpers.js": "export const x = 1;\n",
    "tests/fixtures.go": "package m\n", "src/test/java/Fixtures.java": "class Fixtures {}\n",
    "tests/Fixtures.cs": "static class Fixtures {}\n", "spec/spec_helper.rb": "require 'slug'\n",
    "tests/common/mod.rs": "pub fn row() -> u8 { 1 }\n", "tests/Fixtures.swift": "let row = 1\n",
    "tests/conftest.py": "X = 1\n", "tests/test_support.py": "def make():\n    return 1\n",
}
HAS_TEST = {
    "tests/a.test.js": "export const x = 1;\n", "tests/b.spec.ts": "x\n", "tests/c.cy.js": "x\n",
    "src/__tests__/helpers.js": "export const x = 1;\n", "cypress/e2e/login.js": "x\n", "test-slug.mjs": "x\n",
    "test/sum.js": "describe('sum', () => {});\n", "a_test.go": "package m\n", "spec/a_spec.rb": "x = 1\n",
    "test/test_a.rb": "x = 1\n", "SlugTest.java": "class SlugTest extends Base {}\n", "SlugIT.kt": "class SlugIT\n",
    "Checks.java": "class Checks {\n  @ParameterizedTest\n  void words() {}\n}\n", "SlugTests.cs": "class SlugTests {}\n",
    "Checks.cs": "class Checks\n{\n    [Trait(\"a\", \"b\"), Fact]\n    public void Words() {}\n}\n",
    "tests/words.rs": "#[test]\nfn words() {}\n", "tests/t.rs": "#[tokio::test]\nasync fn words() {}\n",
    "tests/C.swift": "func testWords() {}\n", "tests/a.tavern.yaml": "test_name: a\n",
    "tests/doc.txt": ">>> slug('A b')\n'a-b'\n", "tests/a.feature": "Feature: x\n", "tests/run.sh": "true\n",
    "tests/test_export.py": "def test_export():\n    assert 0\n",
}


class WhichFilesHoldATest(unittest.TestCase):
    """why_red is None only for a file that is known to hold no test."""

    def test_a_data_config_or_testless_helper_file_needs_no_red_record(self):
        for name, text in NO_TEST.items():
            with self.subTest(name):
                self.assertIsNone(why_red(name, text.encode()))

    def test_a_file_with_a_test_or_one_that_cannot_be_told_needs_it(self):
        for name, text in HAS_TEST.items():
            with self.subTest(name):
                self.assertIsNotNone(why_red(name, text.encode()))


class ConfiguredNames(Run):
    """A runner configured to collect other names: a file not named as a test cannot be told."""

    def test_a_configured_pattern_asks_for_the_record(self):
        write(self.repo, "web/jest.config.js", "module.exports = { testMatch: ['**/*.check.js'] };\n")
        self.assertIn("cannot tell", why_red("web/tests/a.check.js", b"x\n", self.repo))
        self.assertIsNone(why_red("api/tests/a.check.js", b"x\n", self.repo))
        write(self.repo, "package.json", '{"scripts": {"test": "mocha checks/*.js"}}\n')
        self.assertIn("cannot tell", why_red("checks/a.js", b"x\n", self.repo))


class LockByHash(Run):
    """The lock command with --also, and the dotted id `red` accepted."""

    def also(self, name, text):
        """Commit the file and lock it with --also; return (code, output)."""
        write(self.repo, name, text)
        self.commit("[001] T01 tests")
        code, out, err = run_script("check_tests_locked.py", "lock", self.spec, "--repo", self.repo, "--task", "T01",
                                    "--also", name)
        return code, out + err

    def red(self, test):
        """Record one red run of T01."""
        code, out, err = run_script("collect_run_summary.py", "record", self.spec, "red", "--task", "T01", "--test",
                                    test, "--output", f"FAIL: {test.split('.')[-1]} ({test})")
        self.assertEqual(code, 0, out + err)

    def test_a_data_file_is_locked_with_also_and_no_red_record(self):
        for name in ("tests/cases.json", "pytest.ini", "tests/helpers.js"):
            with self.subTest(name):
                code, out = self.also(name, NO_TEST[name])
                self.assertEqual(code, 0, out)

    def test_a_changed_locked_fixture_is_still_refused(self):
        self.assertEqual(self.also("tests/cases.json", "{}\n")[0], 0)
        write(self.repo, "tests/cases.json", '{"changed": 1}\n')
        code, out, err = run_script("check_tests_locked.py", "verify-lock", self.spec, "--repo", self.repo)
        self.assertEqual(code, 1, out + err)

    def test_the_refusal_says_why_when_it_cannot_tell(self):
        code, out = self.also("tests/a.feature", "Feature: x\n")
        self.assertEqual(code, 1)
        self.assertIn("- tests/a.feature (cannot tell", out)

    def test_a_unittest_dotted_id_matches_its_file(self):
        for test in ("tests.test_export.T.test_words", "test_export.T.test_words"):
            with self.subTest(test):
                self.red(test)
                code, out = self.also("tests/test_export.py", f"def test_words():\n    assert 0, {test!r}\n")
                self.assertEqual(code, 0, out)
                os.remove(os.path.join(self.spec, "tests-lock.json"))

    def test_a_dotted_id_of_another_file_is_still_refused(self):
        self.red("tests.test_other.T.test_words")
        code, out = self.also("tests/test_export.py", "def test_words():\n    assert 0\n")
        self.assertEqual(code, 1, out)

    def test_a_short_dotted_id_that_two_files_could_mean_is_refused(self):
        write(self.repo, "more/test_export.py", "def test_words():\n    pass\n")
        self.red("test_export.T.test_words")
        code, out = self.also("tests/test_export.py", "def test_words():\n    assert 0\n")
        self.assertEqual(code, 1, out)

    def test_a_dotted_class_name_matches_its_java_file(self):
        self.assertTrue(names_file("com.acme.SlugTest.words", "src/test/java/com/acme/SlugTest.java"))
        self.assertFalse(names_file("com.acme.OtherTest.words", "src/test/java/com/acme/SlugTest.java"))


del Run

if __name__ == "__main__":
    unittest.main()
