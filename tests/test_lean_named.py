"""A point is shown only by the test it names: alone by its name, by its title in the file, or by what is printed."""
import shutil
import tempfile
import unittest

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import PYTEST, Project
import lean_recorded as recorded

import lean_facts_alone as alone
import lean_facts_titles as titles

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
                    ("bundle exec rspec", rb, "bundle exec rspec -e 'joins a, b'"),
                    ("rake", "test/a_test.rb::test_b", "rake TEST=test/a_test.rb TESTOPTS=--name=test_b"),
                    ("bin/rails test", "test/a_test.rb::test_b", "bin/rails test test/a_test.rb --name=test_b"),
                    ("vendor/bin/phpunit", "tests/ATest.php::testB",
                     "vendor/bin/phpunit --filter '/::testB( .*|#.*)?$/'"),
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
                            "test/slug.test.js::slug::keeps an empty text", "test/new.test.js::joins x")
        self.assertEqual([state for state, *_ in found], ["shown"] * 4 + ["not-shown"] * 3, found)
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

    def test_names_are_split_at_the_commas_between_them(self):
        for value, names in (
                ("a.test.js::joins words, in lower case", ["a.test.js::joins words, in lower case"]),
                ("t/a.test.js::one, two, t/b.test.js::three", ["t/a.test.js::one, two", "t/b.test.js::three"]),
                ("`t/a.py::x`, `t/a.py::y[1,2]`", ["t/a.py::x", "t/a.py::y[1,2]"]),
                ("t/a.py::x, y", ["t/a.py::x", "y"]), ("a.js::one,", ["a.js::one"]), ("", [])):
            with self.subTest(value):
                self.assertEqual(titles.split(value), names)

    def test_a_title_is_matched_whole_never_by_its_end(self):
        def result(*names, file="a.test.js"):
            return {"file": file, "path": list(names[:-1]), "name": names[-1]}

        for name, ran, same in (
                ("a.test.js::joins", result("joins"), True), ("a.test.js::joins", result("never joins"), False),
                ("a.test.js::slug joins", result("slug", "joins"), True),
                ("a.test.js::slug > joins", result("slug", "joins"), True),
                ("a.test.js::other::joins", result("slug", "joins"), False),
                ("p/a_test.go::TestA/two words", result("TestA", "two_words", file="p"), True),
                ("p/a_test.go::TestA", result("TestA", "two_words", file="p"), False)):
            with self.subTest(name, ran=ran):
                self.assertEqual(titles.matches(name, ran), same)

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
