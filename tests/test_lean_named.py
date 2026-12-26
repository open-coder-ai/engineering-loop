"""A point is shown only by the test it names: alone by its name, by its title in the file, or by what is printed."""
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from helpers import SCRIPTS, assert_linear  # noqa: F401  (hermetic environment first)
from lean_samples import PYTEST, Project
import lean_recorded as recorded

import lean_facts_alone as alone
import lean_facts_cut as cutting
import lean_facts_red as red
import lean_facts_titles as titles
from lean_facts_run import Before

NODE_HEAD = ("const test = require('node:test'); const {describe, it} = test; const assert = require('node:assert');\n"
             "const {slug, title} = require('../slug.js');\n")
EMPTY = "  it('keeps an empty text', () => { assert.equal(%s(''), ''); });\n});\n"
NODE_OLD = NODE_HEAD + "describe('slug', () => {\n" + EMPTY % "slug"
NODE_BASE = {"slug.js": "exports.slug = (t) => t;\n", "test/slug.test.js": NODE_OLD}
NODE_CODE = "exports.slug = (t) => t.split(' ').join('-');\nexports.title = (t) => t.toUpperCase();\n"
TABLE = ("import pytest\nfrom slug import slug\n\nCASES = [\n    ('a', 'a'),\n{more}]\n\n"
         "@pytest.mark.parametrize('given,want', CASES)\ndef test_slug(given, want):\n    assert slug(given) == want\n")


class Case(unittest.TestCase):
    """What the tests share."""

    def points(self, base, change, command, *names):
        """Return the facts' points, one for each name, as [(state, tests, why, by)]."""
        points = "\n".join(f"P{at}: thing {at}" for at in range(1, len(names) + 1))
        shown = "\n".join(f"P{at}: {name}" for at, name in enumerate(names, 1))
        facts = Project(self, base=base, change=change, commands=command, points=points, shown=shown).take()
        return [(row["state"], row["tests"], row["why"], row.get("by", "")) for row in facts["points"]]


class Unread(Case):
    """Runners read by their exit code: each named test is run alone, and one that is not there shows nothing."""

    def test_mocha_shows_a_point_by_the_one_test_it_names(self):
        base, change, command = recorded.project("mocha")
        found = self.points(base, change, command, "test/new.js::hyphen", "test/new.js::cuts at 80 signs",
                            "test/new.js::an empty text stays", "test/new.js::joins words, in lower case",
                            "test/new.js::joins g h", "test/new.js::joins x y", "test/old.js::one word stays")
        self.assertEqual([state for state, *_ in found],
                         ["shown", "not-shown", "not-shown", "shown", "shown", "not-shown", "not-shown"], found)
        self.assertEqual([(tests, by) for state, tests, _, by in found if state == "shown"],
                         [(["test/new.js::hyphen"], ""), (["test/new.js::joins words, in lower case"], ""),
                          (["test/new.js::joins g h"], "")])
        for at, why in ((1, "no such test"), (2, "passes without the change"), (5, "no such test"),
                        (6, "not new or changed")):
            self.assertIn(why, found[at][2])

    def test_what_cannot_load_is_taken_out_there_too(self):
        base, change, command = recorded.project("module-mocha")
        found = self.points(base, change, command, "test/new.mjs::hyphen", "test/new.mjs::capitals",
                            "test/new.mjs::an empty text stays")
        self.assertEqual([(state, by) for state, _, _, by in found], [("shown", ""), ("shown", ""), ("not-shown", "")],
                         found)
        self.assertIn("passes without the change", found[2][2])

    def test_rake_hands_the_name_on(self):
        base, change, command = recorded.project("rake")
        found = self.points(base, change, command, "test/new_test.rb::test_hyphen", "test/new_test.rb::test_cut_at_80",
                            "test/new_test.rb::NewTest#test_empty")
        self.assertEqual([state for state, *_ in found], ["shown", "not-shown", "not-shown"], found)
        self.assertEqual(found[0][1:], (["test/new_test.rb::test_hyphen"], "", ""))
        self.assertIn("no such test", found[1][2])
        self.assertIn("passes without the change", found[2][2])

    def test_a_task_that_drops_the_name_shows_the_file_and_says_so(self):
        base, change, command = recorded.project("own-rake")
        found = self.points(base, change, command, "test/new_test.rb::test_hyphen", "test/new_test.rb::test_cut_at_80",
                            "test/new_test.rb::test_empty")
        self.assertEqual([state for state, *_ in found], ["shown", "not-shown", "not-shown"], found)
        self.assertEqual((found[0][1], found[0][3]), (["test/new_test.rb"], "file"))
        self.assertIn("its whole file", found[0][2])
        self.assertIn("no such test", found[1][2])
        self.assertIn("names other tests of its file, not this one", found[2][2])

    def test_two_test_commands_each_judge_their_own_kind_of_file(self):
        base, change, command = recorded.project("mocha")
        base = {**base, "slug.py": "def slug(t):\n    return t\n",
                "tests/test_old.py": "def test_old():\n    assert True\n"}
        change = {**change, "slug.py": "def slug(t):\n    return t.replace(' ', '-')\n",
                  "tests/test_new.py": "import slug\n\n\ndef test_slug():\n    assert slug.slug('a b') == 'a-b'\n"}
        found = self.points(base, change, f"{command}`, `{PYTEST}", "test/new.js::hyphen",
                            "tests/test_new.py::test_slug", "tests/test_new.py::test_hyphen",
                            "test/new.js::cuts at 80 signs")
        self.assertEqual([(state, by) for state, _, _, by in found],
                         [("shown", ""), ("shown", ""), ("not-shown", ""), ("not-shown", "")], found)
        for row in found[2:]:
            self.assertIn("no such test", row[2])

    def test_a_file_run_alone_has_the_new_helpers_it_names(self):
        with tempfile.TemporaryDirectory() as tree:
            files = {"test/new_test.rb": "require_relative 'support/slugs'\n",
                     "test/support/slugs.rb": "SLUGS = %w[a]\n", "test/fixtures/a.txt": "a\n",
                     "test/other_test.rb": "require_relative '../title'\n",
                     "test/deep_test.rb": "require_relative 'support/deep'\n",
                     "test/support/deep.rb": "load 'slugs.rb'\n"}
            recorded.write(tree, files)
            copies = SimpleNamespace(commit="", tree=lambda *_: tree)
            before = Before(copies, "", sorted(files), {})
            self.assertEqual(sorted(before.needed("test/new_test.rb")),
                             ["test/fixtures/a.txt", "test/new_test.rb", "test/support/slugs.rb"])
            self.assertIn("test/support/slugs.rb", before.needed("test/deep_test.rb"))

    def test_the_commands_that_run_one_test(self):
        with tempfile.TemporaryDirectory() as tree:
            recorded.write(tree, {"package.json": '{"scripts": {"test": "mocha", "ci": "mocha && eslint ."}}',
                                  "web/package.json": '{"scripts": {"test": "nyc mocha -r ts-node/register"}}'})
            js, rb = "t/a.test.js::group::joins a, b", "spec/a_spec.rb::joins a, b"
            named = "-g '(^| )group.joins.a..b$'"
            for command, name, expected in (
                    ("npx mocha", js, f"npx mocha {named}"), ("npm test", js, f"npm test -- {named}"),
                    ("cd web && npm test", js, f"cd web && npm test -- {named}"), ("npm run ci", js, None),
                    ("mocha", "t/a.test.js::joins ${given}", None), ("make test", js, None),
                    ("bundle exec rspec", rb, "bundle exec rspec -fd -e 'joins a, b'"),
                    ("rake", "test/a_test.rb::test_b", "rake TEST=test/a_test.rb TESTOPTS=--name=test_b"),
                    ("bin/rails test", "test/a_test.rb::test_b", "bin/rails test test/a_test.rb --name=test_b"),
                    ("vendor/bin/phpunit", "tests/ATest.php::testB",
                     "vendor/bin/phpunit --filter '/::testB( .*|#.*)?$/'"),
                    ("yarn mocha", js, f"yarn mocha {named}"),
                    ("./gradlew test", "src/test/java/ATest.java::b", "./gradlew test --tests '*ATest.b'"),
                    ("mvn -q test", "src/test/java/ATest.java::ATest#b",
                     "mvn test '-Dtest=ATest#b' -DfailIfNoTests=false -Dsurefire.failIfNoSpecifiedTests=false")):
                with self.subTest(command):
                    made = alone.command(command, tree, name)
                    self.assertEqual(made and made.line, expected)

    def test_what_each_runner_counts(self):
        counts = {runner: count for runner, _, count in alone.WAYS}
        for word, out, ran in (("mocha", "  2 passing (3ms)\n  1 failing\n", 3), ("mocha", "\n  0 passing (1ms)\n", 0),
                               ("rake", "1 runs, 1 assertions, 0 failures, 0 errors, 0 skips\n", 1),
                               ("rspec", "2 examples, 1 failure\n", 2), ("phpunit", "OK (1 test, 1 assertion)\n", 1),
                               ("phpunit", "Tests: 2, Assertions: 2, Failures: 1.\n", 2), ("mocha", "done\n", None),
                               ("gradle", "BUILD SUCCESSFUL in 4s\n", 1), ("gradle", "BUILD FAILED in 3s\n", None),
                               ("gradle", "3 tests completed, 1 failed\nBUILD FAILED in 3s\n", 3),
                               ("mvn", "[INFO] Tests run: 1, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 0.03 s "
                                "-- in ATest\n[INFO] Tests run: 1, Failures: 0, Errors: 0, Skipped: 0\n", 1)):
            with self.subTest(word, out=out):
                count = next(count for runner, count in counts.items() if word in runner)
                self.assertEqual(alone.counted(out, count), ran)


class Titles(Case):
    """Titles in words, titles made from a row, titles used twice: matched to what the runner prints."""

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_a_comma_a_loop_and_a_title_an_old_group_has_too(self):
        new = NODE_HEAD + ("test('joins words, in lower case', () => { assert.equal(slug('a b'), 'a-b'); });\n"
                           "for (const [given, want] of [['a b', 'a-b'], ['a b c', 'a-b-c']]) {\n"
                           "  test(`joins ${given}`, () => { assert.equal(slug(given), want); });\n}\n"
                           "test(`keeps ${'a'}`, () => { assert.equal(slug('a'), 'a'); });\n")
        twice = NODE_OLD + "describe('title', () => {\n" + EMPTY % "title"
        change = {"slug.js": NODE_CODE, "test/new.test.js": new, "test/slug.test.js": twice}
        found = self.points(NODE_BASE, change, "node --test", "test/new.test.js::joins words, in lower case",
                            "test/new.test.js::joins a b c", "test/new.test.js::joins ${given}",
                            "test/slug.test.js::title::keeps an empty text", "test/new.test.js::keeps a",
                            "test/slug.test.js::slug::keeps an empty text", "test/new.test.js::joins x",
                            "test/slug.test.js::keeps an empty text")
        self.assertEqual([state for state, *_ in found], ["shown"] * 4 + ["not-shown"] * 3 + ["shown"], found)
        self.assertEqual(found[3][2:], ("a test of new code: before the change it failed only because `title` was not "
                                        "there", "new-code"))
        self.assertEqual(found[7][2], f"{found[3][2]}; 2 tests have this title, 1 of them red without the change")
        self.assertIn("passes without the change", found[4][2])
        self.assertIn("not new or changed", found[5][2])
        self.assertIn("no such test", found[6][2])

    def test_a_new_row_of_a_table_is_a_new_test_and_an_old_row_is_none(self):
        base = {"slug.py": "def slug(t):\n    return t\n", "tests/test_slug.py": TABLE.format(more="")}
        rows = TABLE.format(more="    ('a b', 'a-b'),\n    ('b', 'b'),\n")
        change = {"slug.py": "def slug(t):\n    return '-'.join(t.split())\n", "tests/test_slug.py": rows}
        file = "tests/test_slug.py::test_slug"
        found = self.points(base, change, PYTEST, f"{file}[a b-a-b]", file, f"{file}[a-a]", f"{file}[b-b]",
                            f"{file}[c-c]")
        self.assertEqual([state for state, *_ in found], ["shown", "shown"] + ["not-shown"] * 3, found)
        self.assertIn("not new or changed", found[2][2])
        self.assertIn("passes without the change", found[3][2])
        self.assertIn("no such test", found[4][2])

    def test_a_changed_page_or_helper_makes_an_old_test_a_changed_one(self):
        old = ("from page import page\n\n\ndef test_page():\n    with open('tests/fixtures/page.html') as handle:\n"
               "        assert page() == handle.read()\n\n\ndef test_type():\n    assert isinstance(page(), str)\n")
        base = {"page.py": "def page():\n    return 'OK'\n", "tests/test_page.py": old,
                "tests/fixtures/page.html": "OK"}
        change = {"page.py": "def page():\n    return 'Save'\n", "tests/fixtures/page.html": "Save"}
        found = self.points(base, change, PYTEST, "tests/test_page.py::test_page", "tests/test_page.py::test_type")
        self.assertEqual([state for state, *_ in found], ["shown", "not-shown"], found)
        self.assertIn("not new or changed", found[1][2])

    def test_names_are_split_at_the_commas_between_them(self):
        for value, names in (
                ("a.test.js::joins words, in lower case", ["a.test.js::joins words, in lower case"]),
                ("t/a.test.js::one, two, t/b.test.js::three", ["t/a.test.js::one, two", "t/b.test.js::three"]),
                ("`t/a.py::x`, `t/a.py::y[1,2]`", ["t/a.py::x", "t/a.py::y[1,2]"]),
                ("t/a.test.js::gives `null`, t/a.test.js::b", ["t/a.test.js::gives `null`", "t/a.test.js::b"]),
                ("t/a.py::x, y", ["t/a.py::x", "y"]), ("a.js::one,", ["a.js::one"]), ("", [])):
            with self.subTest(value):
                self.assertEqual(titles.split(value), names)

    def test_a_title_is_matched_whole_never_by_its_end(self):
        def result(*names, file="a.test.js"):
            return {"file": file, "path": list(names[:-1]), "name": names[-1]}

        for name, ran, same in (
                ("a.test.js::joins", result("joins"), True), ("a.test.js::joins", result("never joins"), False),
                ("a.test.js::slug joins", result("slug", "joins"), True),
                ("a.test.js::'joins'", result("joins"), True), ("a.test.js::gives `1`", result("gives `1`"), True),
                ("a.test.js::slug > joins", result("slug", "joins"), True),
                ("a.test.js::other::joins", result("slug", "joins"), False),
                ("t/a_test.rb::ATest#test_b", result("ATest", "test_b", file="t/a_test.rb"), True),
                ("t/ATest.php::testB()", result("ATest", "testB[1]", file="t/ATest.php"), True),
                ("t/ATest.php::testB", result("ATest", "testB", file="t/BTest.php"), False),
                ("p/a_test.go::TestA/two words", result("TestA", "two_words", file="p"), True),
                ("p/a_test.go::TestA", result("TestA", "two_words", file="p"), False)):
            with self.subTest(name, ran=ran):
                self.assertEqual(titles.matches(name, ran), same)

    def test_a_title_the_file_does_not_hold_must_be_printed_whole(self):
        for out, title, there in (
                ("  ✔ joins a b\n", "joins a b", True), ("    1) joins a b\n", "joins a b", True),
                ("  joins a b (FAILED - 1)\n", "joins a b", True), ("NewTest#test_a [./t.rb:5]:\n", "test_a", True),
                ("  ✔ joins a b (12ms)\n", "joins a b", True), ("  ✔ joins a b\n", "a b", False),
                ("  1 passing\n", "joins", False)):
            with self.subTest(out):
                self.assertEqual(titles.printed(out, title), there)

    def test_a_file_holds_a_title_only_where_a_test_opens(self):
        ruby = recorded.RUBY_NEW
        php = "<?php\nclass ATest {\n    // function testCut\n    public function testHyphen() {\n"
        table = "function cases() {\n  return ['a'];\n}\nfunction testRows() {\n  cases();\n}\n"
        for file, source, old, chain, why in (
                ("a_test.rb", ruby, "", ["test_hyphen"], ""), ("a_test.rb", ruby, "", ["test_cut"], "no such test"),
                ("a_test.rb", ruby, ruby.replace("''", "' '"), ["test_hyphen"], "not new or changed"),
                ("ATest.php", php, "", ["testHyphen"], ""), ("ATest.php", php, "", ["testCut"], "no such test"),
                ("ATest.php", table.replace("'a'", "'a', 'b'"), table, ["testRows"], ""),
                ("a.test.js", "// it('cuts')\nit('joins', f);\n", "", ["cuts"], "no such test"),
                ("a.test.js", "it(`joins ${one}`, f);\n", "", ["joins a b"], ""),
                ("a.test.js", "check('joins a b', 'a-b');\nit(name, f);\n", "", ["joins a b"], ""),
                ("a_test.cpp", "void help() {}\nTEST(Slug, Hyphen) {\n}\n", "", ["Slug.Hyphen"], ""),
                ("a_test.cpp", "void help() {}\nTEST(Slug, Hyphen) {\n}\n", "", ["Slug", "Cuts"], "no such test"),
                ("SlugSpec.groovy", "class SlugSpec {\n  def \"joins words\"() {\n", "", ["joins words"], ""),
                ("SlugTest.java", "class SlugTest {\n  @Test\n  void hyphen() {}\n", "", ["cuts"], "no such test"),
                ("a.test.js", "it.skip('cuts', f);\nxit('cuts', f);\nit('joins', f);\n", "", ["cuts"], "no such test"),
                ("a.test.js", "/*\nit('cuts', f);\n*/\nit('joins', f);\n", "", ["cuts"], "no such test"),
                ("t/run.sh", "test \"$(slug 'a b')\" = a-b\n", "", ["run"], ""),
                ("t/run.sh", "test \"$(slug 'a b')\" = a-b\n", "", ["cuts"], "no such test")):
            with self.subTest(file, chain=chain):
                found = titles.absent(file, source, old, chain)
                self.assertTrue(why in found if why else found == "", found)


GO_BASE = {"go.mod": "module x\n\ngo 1.21\n", "slug.go": "package x\n\nfunc Slug(t string) string { return t }\n",
           "slug_test.go": "package x\n\nimport \"testing\"\n\nfunc TestOld(t *testing.T) {\n"
                           "\tif Slug(\"a\") != \"a\" {\n\t\tt.Fatal()\n\t}\n}\n"}
GO_CODE = ("package x\n\nimport \"strings\"\n\n"
           "func Slug(t string) string { return strings.ReplaceAll(t, \" \", \"-\") }\n\n"
           "func Title(t string) string { return strings.ToUpper(t) }\n")
GO_NEW = """package x

import (
\t"strings"
\t"testing"
)

func upper(t string) string {
\treturn strings.TrimSpace(Title(t))
}

func TestHyphen(t *testing.T) {
\tif got := Slug("a b"); got != "a-b" {
\t\tt.Fatal(got)
\t}
}

func TestTitle(t *testing.T) {
\tif got := upper("a"); got != "A" {
\t\tt.Fatal(got)
\t}
}

func TestWord(t *testing.T) {
\tif got := Slug("a"); got != "a" {
\t\tt.Fatal(got)
\t}
}
"""
RUST_BASE = {"Cargo.toml": "[package]\nname = \"x\"\nversion = \"0.1.0\"\nedition = \"2021\"\n",
             ".gitignore": "target/\nCargo.lock\n", "src/lib.rs": "pub fn slug(t: &str) -> String { t.to_string() }\n",
             "tests/old.rs": "#[test]\nfn old() {\n    assert_eq!(x::slug(\"a\"), \"a\");\n}\n"}
RUST_CODE = ("pub fn slug(t: &str) -> String { t.replace(' ', \"-\") }\n"
             "pub fn title(t: &str) -> String { t.to_uppercase() }\n")
RUST_NEW = """use x::{slug, title};

#[test]
fn hyphen() {
    assert_eq!(slug("a b"), "a-b");
}

#[test]
fn capitals() {
    assert_eq!(title("a"), "A");
}

#[test]
fn word() {
    assert_eq!(slug("a"), "a");
}
"""
MODULE_HEAD = "import test from 'node:test';\nimport assert from 'node:assert';\n"
MODULE_BASE = {"slug.mjs": "export const slug = (t) => t;\n", "test/old.test.mjs": MODULE_HEAD + (
    "import {slug} from '../slug.mjs';\ntest('stays', () => { assert.equal(slug('a'), 'a'); });\n")}
MODULE_CODE = ("export const slug = (t) => t.replaceAll(' ', '-');\nexport const title = (t) => t.toUpperCase();\n"
               "export const cut = (t) => t.slice(0, 80);\n")


class OneFile(Case):
    """What another point adds to a test file must not hide this point's proof: what cannot load is taken out."""

    def judged(self, base, change, command, names):
        """Three names: red without the change, new by itself, true before; the last is not shown."""
        found = self.points(base, change, command, *names)
        self.assertEqual([state for state, *_ in found], ["shown", "shown", "not-shown"], found)
        self.assertIn("passes without the change", found[2][2])

    @unittest.skipUnless(shutil.which("go"), "go is not installed")
    def test_go(self):
        self.judged(GO_BASE, {"slug.go": GO_CODE, "new_test.go": GO_NEW}, "go test ./...",
                    ["new_test.go::TestHyphen", "new_test.go::TestTitle", "new_test.go::TestWord"])

    @unittest.skipUnless(shutil.which("cargo"), "cargo is not installed")
    def test_rust(self):
        self.judged(RUST_BASE, {"src/lib.rs": RUST_CODE, "tests/new.rs": RUST_NEW}, "cargo test",
                    ["tests/new.rs::hyphen", "tests/new.rs::capitals", "tests/new.rs::word"])

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_script_modules(self):
        tests = ("test('hyphen', () => { assert.equal(slug('a b'), 'a-b'); });\n"
                 "test('capitals', () => { assert.equal(title('a'), 'A'); });\n"
                 "test('a word', () => { assert.equal(slug('a'), 'a'); });\n")
        names = [f"test/new.test.mjs::{name}" for name in ("hyphen", "capitals", "a word")]
        one = MODULE_HEAD + "import {\n  slug,\n  title,\n  cut as shorter,\n} from '../slug.mjs';\n" + tests
        two = MODULE_HEAD + "import {slug} from '../slug.mjs';\nimport {title} from '../title.mjs';\n" + tests
        self.judged(MODULE_BASE, {"slug.mjs": MODULE_CODE, "test/new.test.mjs": one}, "node --test", names)
        own = {"slug.mjs": MODULE_CODE.partition("export const title")[0], "title.mjs": "export const title = (t) => "
               "t.toUpperCase();\n", "test/new.test.mjs": two}
        self.judged(MODULE_BASE, own, "node --test", names)

    def test_windows_spellings_of_a_path_are_read(self):
        """Node names a missing file by its whole path, Go points with a backslash: both must be read on any system."""
        import lean_facts_cut
        import lean_facts_red
        gone = "Cannot find module 'C:\\Temp\\RUNNER~1\\tree\\title.mjs' imported from C:\\Temp\\new.test.mjs"
        missing, why, wanted = lean_facts_red.judge(gone, set(), ["title.mjs"])
        self.assertEqual((missing, why, wanted), (True, "", ["title"]))
        self.assertEqual(lean_facts_red.judge(gone, set(), ["other.mjs"])[0], False)
        source = "package x\n\nfunc TestTitle(t *T) {\n\tTitle()\n}\n\nfunc TestWord(t *T) {\n}\n"
        files, own = lean_facts_cut.by_place({"new_test.go": source}, ".\\new_test.go:4:2: undefined: Title\n", ".go",
                                             "TestWord")
        self.assertNotIn("Title", files["new_test.go"])
        self.assertIn("TestWord", files["new_test.go"])
        self.assertFalse(own)

    def test_an_empty_line_or_one_that_opens_as_a_comment_is_left_out(self):
        import lean_facts_titles as titles
        left = ("", "   ", "// x", "  /* x", " * x", "*/", "-- x", "--flag", "<!-- x -->", "# x", "#!/bin/sh", "#")
        for line in left:
            self.assertTrue(titles.nothing(line), line)
        for line in ("#[test]", "  #[cfg(test)]", "x // y", "a = b * c", "- item", "<!x", "/x", "it('#a')"):
            self.assertFalse(titles.nothing(line), line)

    def test_a_strangers_test_file_is_read_in_time(self):
        """An unclosed title full of backslashes, blank lines, comment openings with no end: none may hold the check."""
        import lean_facts_titles as titles
        for label, make in (("backslashes", lambda n: "it('" + "\\" * n + "\n"),
                            ("a shell's", lambda n: "@test '" + "\\" * n + "\n"),
                            ("blank lines", lambda n: "\n" * n),
                            ("comment openings", lambda n: "/* x\n" * n)):
            assert_linear(self, lambda n, make=make: (titles.OPENING.search(make(n)), titles.SHELL.search(make(n)),
                                                      titles.lines_of(make(n))), 4000, label)
        source = "a\n\n  /* b\nc */\nd /* kept */\n/*)\n"
        self.assertEqual(titles.lines_of(source), ["a", "d /* kept */"])

    def test_windows_spellings_are_read_for_ruby_and_php(self):
        """A whole path with a drive letter, short or long, either case and either slash: the file's name decides."""
        import lean_facts_cut
        import lean_facts_red
        tree = "C:/Users/RUNNER~1/AppData/Local/Temp/copy/tree"
        for place in (tree, tree.replace("/", "\\"), "d:/a/repo/tree", "D:\\a\\long name\\tree".replace(" ", "")):
            ruby = f"cannot load such file -- {place}/first_word (LoadError)"
            php = f"Fatal error: require_once(): Failed opening required '{place}\\first_word.php' (include_path='.')"
            for err, ending, line in ((ruby, "rb", "require_relative '../first_word'\n"),
                                      (php, "php", "require_once 'first_word.php';\n")):
                with self.subTest(err):
                    self.assertTrue(lean_facts_red.module_added(f"{place}/first_word", [f"first_word.{ending}"]))
                    self.assertFalse(lean_facts_red.module_added(f"{place}/first_word", [f"last_word.{ending}"]))
                    self.assertEqual(lean_facts_cut.loaded(line + "kept\n", err), "kept\n")
                    if ending == "rb":
                        self.assertEqual(lean_facts_red.judge(err, set(), ["first_word.rb"]), (True, "", ["first_word"]))

    def test_what_a_script_cannot_import_is_undefined_and_the_rest_stays(self):
        gone = "Cannot find module '../title' from 'test/new.test.js'"
        lost = "SyntaxError: The requested module '../slug.mjs' does not provide an export named 'title'"
        for file, source, err, left in (
                ("a.test.mjs", "import {\n  slug,\n  title as t,\n} from '../slug.mjs';\nt();\n", lost,
                 "import {slug} from '../slug.mjs'; const t = undefined; \nt();\n"),
                ("a.test.mjs", "import {title} from './mine.mjs';\n", lost, None),
                ("a.test.ts", "import {title} from '../slug';\n", "error TS2305: Module '\"../slug\"' has no exported "
                 "member 'title'.", "const title: any = undefined; \n"),
                ("a.test.js", "import d, * as all from '../title';\nimport '../title';\nimport b from './b';\n", gone,
                 "const d = undefined; const all = undefined; \n\nimport b from './b';\n"),
                ("a.test.js", "const {title} = require('../title');\nconst b = require('./b');\n", gone,
                 "const {title} = ({});\nconst b = require('./b');\n"),
                ("a.test.js", "import {title} from '../title';\n", "TypeError: x is not a function", None)):
            with self.subTest(source):
                self.assertEqual(cutting.script(file, source, err), left)

    def test_only_an_errors_place_is_cut_never_a_warnings(self):
        source = ("use x::{slug, title};\n\n#[test]\nfn one() {\n    let unused = 1;\n}\n\n#[test]\nfn two() {\n"
                  "    title(1);\n}\n")
        err = ("error[E0432]: unresolved import `x::title`\n --> tests/new.rs:1:15\n  |\n\nwarning: unused variable: "
               "`unused`\n --> tests/new.rs:5:9\n\nerror[E0425]: cannot find function `title` in this scope\n"
               "  --> tests/new.rs:10:5\n")
        files, own = cutting.without("tests/new.rs", {"tests/new.rs": source}, err, ["title"], ["one"])
        self.assertFalse(own)
        self.assertEqual("".join(files["tests/new.rs"].split()), "usex::{slug,};#[test]fnone(){letunused=1;}")
        self.assertEqual(cutting.without("tests/new.rs", {"tests/new.rs": source}, err, ["title"], ["two"])[1], True)

    def test_a_file_that_is_not_there_is_not_loaded(self):
        ruby = "require 'minitest/autorun'\nrequire_relative '../slug'\nrequire_relative '../title'\ntitle('a')\n"
        php = "<?php\nrequire_once __DIR__ . '/../slug.php';\nrequire_once __DIR__ . '/../title.php';\n"
        for source, err in ((ruby, "cannot load such file -- /tmp/x/title (LoadError)"),
                            (php, "PHP Fatal error: Failed opening required '/tmp/x/tests/../title.php'")):
            with self.subTest(err):
                left = cutting.loaded(source, err)
                self.assertEqual(left, "".join(line for line in source.splitlines(True) if "../title" not in line))
        self.assertIsNone(cutting.loaded(ruby, "NoMethodError"))

    def test_a_name_beside_the_missing_one_is_not_missing(self):
        source = "from slug import cut, slug, title\nfrom extra import shout\n"
        self.assertEqual(red.imported_from(source, ["title"]), {"title"})
        self.assertEqual(red.imported_from(source, ["extra"]), {"extra", "shout"})
        source = "const {title} = require('../title.js');\nconst {slug} = require('../slug.js');\n"
        self.assertEqual(red.imported_from(source, ["title"]), {"title", "js"})

    def test_two_new_names_in_a_python_import(self):
        base = {"slug.py": "def slug(t):\n    return t\n", "tests/test_old.py": "def test_old():\n    assert True\n"}
        code = ("def slug(t):\n    return '-'.join(t.split())\n\n\ndef title(t):\n    return t.upper()\n\n\n"
                "def cut(t):\n    return t[:80]\n")
        new = ("from slug import cut, slug, title\n\n\ndef test_hyphen():\n    assert slug('a b') == 'a-b'\n\n\n"
               "def test_title():\n    assert title('a') == 'A'\n\n\ndef test_word():\n    assert slug('a') == 'a'\n")
        self.judged(base, {"slug.py": code, "tests/test_new.py": new}, PYTEST,
                    [f"tests/test_new.py::test_{name}" for name in ("hyphen", "title", "word")])


if __name__ == "__main__":
    unittest.main()
