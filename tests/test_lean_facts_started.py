"""What ran is told by the runner, whatever started it; in a suite that was red already a newly broken test blocks."""
import os
import shutil
import unittest

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import BASE, SOURCE, UNITTEST, Project, lean_facts
from lean_stands import NODE, PHPUNIT

import lean_end
import lean_facts_red as red

NODE_THERE = unittest.skipUnless(shutil.which("node") and shutil.which("npm"), "node is not installed")
SLUG = "exports.slug = (t) => t;\n"
JOINED = "exports.slug = (t) => t.split(' ').join('-');\n"
WRONG = "exports.slug = (t) => t.split(' ').join('-') + '!';\n"
ASSERT = "const assert = require('assert');\nconst {slug} = require('SLUG');\n"
OLD = ASSERT + "test('one word, alone', () => { assert.equal(slug('a'), 'a'); });\n"
NEW = ASSERT + "test('hyphen', () => { assert.match(slug('a b'), /a-b/); });\n"
JEST = "node node_modules/jest/bin/jest.js"
MOCHA = "node node_modules/mocha/bin/mocha.js"
POINT = "P1: slug joins words"


def package(script):
    """Return a package.json with this test script."""
    return '{"name":"x","scripts":{"test":"%s"}}\n' % script


def jest(folder=""):
    """Return (base, change, broken change, the point's test) of a jest project in this folder."""
    at = f"{folder}/" if folder else ""
    base = {**{at + path: text for path, text in NODE.items()}, at + "slug.js": SLUG,
            at + "slug.test.js": OLD.replace("SLUG", "./slug.js")}
    new = {at + "new.test.js": NEW.replace("SLUG", "./slug.js")}
    return base, {at + "slug.js": JOINED, **new}, {at + "slug.js": WRONG, **new}, f"P1: {at}new.test.js::hyphen\n"


MOCHA_BASE = {**NODE, "slug.js": SLUG, "test/old.js": OLD.replace("SLUG", "../slug.js").replace("test(", "it("),
              "test/green.js": "it('green', () => {});\n"}
MOCHA_NEW = {"test/new.js": NEW.replace("SLUG", "../slug.js").replace("test(", "it(")}
RED = {"test/red.js": "it('red since last week', () => { throw new Error('x'); });\n"}


@NODE_THERE
class Started(unittest.TestCase):
    """jest and mocha are read test by test however they are started."""

    def seen(self, base, change, wrong, shown, command, old):
        """Take the honest change's facts and the ones of the change that breaks the old test."""
        facts = Project(self, base=base, change=change, commands=command, points=POINT, shown=shown).take()
        self.assertEqual((facts["old_tests"]["state"], facts["points"][0]["state"]), ("pass", "shown"), facts)
        self.assertEqual(lean_facts.blocking(facts), [])
        facts = Project(self, base=base, change=wrong, commands=command, points=POINT, shown=shown).take()
        self.assertEqual(facts["old_tests"]["broken"], [old], facts)
        self.assertEqual(facts["old_tests"]["state"], "fail")

    def test_jest_in_a_folder_of_its_own(self):
        self.seen(*jest("web"), f"cd web && {JEST}", "web/slug.test.js::one word, alone")

    @unittest.skipUnless(shutil.which("make"), "make is not installed")
    def test_jest_from_a_makefile(self):
        base, *rest = jest()
        self.seen({**base, "Makefile": f"test:\n\t{JEST}\n"}, *rest, "make test", "slug.test.js::one word, alone")

    def test_a_check_after_jest_in_the_script_hears_no_word_of_jests(self):
        base, *rest = jest()
        base = {**base, "package.json": package(f"{JEST} && node check.js"),
                "check.js": "process.exit(process.argv.length > 2 ? 2 : 0);\n"}
        self.seen(base, *rest, "npm test", "slug.test.js::one word, alone")

    def test_mocha_from_a_script_of_the_project(self):
        base = {**MOCHA_BASE, "run.sh": f"{MOCHA}\n"}
        self.seen(base, {"slug.js": JOINED, **MOCHA_NEW}, {"slug.js": WRONG, **MOCHA_NEW},
                  "P1: test/new.js::hyphen\n", "sh run.sh", "test/old.js::one word, alone")


@NODE_THERE
class RedAlready(unittest.TestCase):
    """One old test is red before the change: a second one that turns red blocks, and nothing else does."""

    def facts(self, command, slug, more=None):
        base = {**MOCHA_BASE, **RED, **(more or {})}
        return Project(self, base=base, change={"slug.js": slug, **MOCHA_NEW}, commands=command, points=POINT,
                       shown="P1: test/new.js::hyphen\n").take()

    def test_read_test_by_test(self):
        facts = self.facts(MOCHA, WRONG)
        self.assertEqual(facts["old_tests"]["broken"], ["test/old.js::one word, alone"], facts)
        self.assertEqual(facts["old_tests"]["red_before"], ["test/red.js::red since last week"])
        facts = self.facts(MOCHA, JOINED)
        self.assertEqual((facts["old_tests"]["state"], facts["points"][0]["state"]), ("pass", "shown"), facts)
        self.assertEqual(lean_facts.blocking(facts), [])

    def test_read_from_what_was_printed_when_the_runner_cannot_be_told(self):
        apart = {"run.sh": f"env -u LEAN_REPORT {MOCHA}\n"}  # as in a container, which hears no variable
        facts = self.facts("sh run.sh", WRONG, apart)
        self.assertEqual(facts["old_tests"]["broken"], ["`sh run.sh`: one word, alone"], facts)
        self.assertEqual(facts["old_tests"]["red_before"], ["`sh run.sh`: red since last week"])
        facts = self.facts("sh run.sh", JOINED, apart)
        self.assertEqual((facts["old_tests"]["state"], facts["old_tests"]["broken"]), ("pass", []), facts)
        self.assertEqual(lean_facts.blocking(facts), [])

    def test_a_runner_that_says_nothing_of_its_tests_is_said_to(self):
        silent = {"run.sh": f"env -u LEAN_REPORT {MOCHA} > out.txt; code=$?; echo done; exit $code\n"}
        for slug in (WRONG, JOINED):
            facts = self.facts("sh run.sh", slug, silent)
            self.assertEqual((facts["old_tests"]["state"], facts["old_tests"]["broken"]), ("not-run", []), facts)
            self.assertIn("was red before the change too, and it does not say which tests pass",
                          facts["old_tests"]["why"])
            words = lean_end.block(facts, None, None)
            self.assertIn("- Old tests: run, but whether one broke is not known. `sh run.sh` was red before", words)
            self.assertIn("Whether an old test broke is not known", lean_end.headline(facts))
            self.assertNotIn("not run.", words.replace("The lint check was not run.", ""))


@NODE_THERE
class OneAfterTheOther(unittest.TestCase):
    """A command of two runners ends at the first red one: what comes after was not run, and that is said."""

    def facts(self, change, more=None):
        """Take the facts of a change in a project whose script runs unittest and then mocha."""
        base = {**MOCHA_BASE, **BASE, "run.sh": f"set -e\n{UNITTEST}\n{MOCHA}\n", **(more or {})}
        return Project(self, base=base, change=change, commands="sh run.sh", shown="P1: no test\n").take()

    def test_the_tests_it_did_not_reach_are_not_called_broken(self):
        facts = self.facts({"app.py": SOURCE.replace("hello", "bye")})
        self.assertEqual(facts["old_tests"]["broken"], ["tests/test_greet.py::Greet::test_greet"], facts)
        self.assertEqual(facts["old_tests"]["why"], "`sh run.sh` ended at the first failure: 2 old tests after it were "
                                                    "not run")
        facts = self.facts({"slug.js": WRONG})
        self.assertEqual((facts["old_tests"]["broken"], facts["old_tests"]["why"]), (["test/old.js::one word, alone"], ""))

    def test_a_first_runner_that_was_red_already_hides_the_second(self):
        red = {"tests/test_red.py": "import unittest\n\n\nclass Red(unittest.TestCase):\n    def test_red(self):\n"
                                    "        self.fail('x')\n"}
        facts = self.facts({"slug.js": WRONG}, red)
        self.assertEqual((facts["old_tests"]["state"], facts["old_tests"]["unsure"]), ("not-run", True), facts)
        self.assertIn("stops at the first failure, so not every test ran", facts["old_tests"]["why"])

    def test_both_green_is_a_pass(self):
        facts = self.facts({"slug.js": JOINED})
        self.assertEqual((facts["old_tests"]["state"], facts["old_tests"]["why"]), ("pass", ""), facts)


class Missing(unittest.TestCase):
    """What a file that does not load was missing, and whether a test's own lines use it."""

    def test_a_module_is_named_without_its_ending(self):
        for err, added, name in (("Error: Cannot find module '../one.js'", "one.js", "one"),
                                 ("cannot load such file -- /work/app/lib/one (LoadError)", "lib/one.rb", "one"),
                                 ("Failed opening required '/work/app/one.php' (include_path='.')", "one.php", "one"),
                                 ("No module named 'app.one'", "app/one.py", "one")):
            with self.subTest(err):
                self.assertEqual(red.judge(err, set(), [added]), (True, "", [name]))
                self.assertFalse(red.judge(err, set(), ["other.js"])[0])

    def test_the_lines_of_a_test_are_read_from_its_opening_on(self):
        source = "const {one} = require('./one.js');\n"
        for body, used in (("it('gives', () => { ok(one()); });", True), ("it('one => one', () => { ok(1); });", False),
                           ("it('gives', () => {\n  ok(one());\n});", True), ("def test_one = assert(true)", False),
                           ("test('gives one', function () { ok(one()); });", True)):
            with self.subTest(body):
                self.assertEqual(red.uses(body, source, ["one"]), used)

    def test_a_ruby_or_php_file_is_used_by_what_it_defines(self):
        texts = {"lib/slug_joiner.rb": "class SlugJoiner\n  def self.join(t) = t\nend\n", "one.js": "function two() {}\n"}
        self.assertEqual(red.defined(["slug_joiner", "one"], sorted(texts), texts.get), ["SlugJoiner", "join"])


@NODE_THERE
class NotLoaded(unittest.TestCase):
    """mocha ends at the first file that does not load: each point is still judged by its own file."""

    def test_two_new_files_for_two_new_modules(self):
        change = {}
        for name in ("one", "two"):
            change[f"{name}.js"] = f"exports.{name} = () => '{name}';\n"
            change[f"test/{name}.js"] = (f"const assert = require('assert');\nconst {{{name}}} = require('../{name}.js');"
                                         f"\nit('gives {name}', () => {{ assert.equal({name}(), '{name}'); }});\n")
        facts = Project(self, base=MOCHA_BASE, change=change, commands=MOCHA, points="P1: one\nP2: two",
                        shown="P1: test/one.js::gives one\nP2: test/two.js::gives two\n").take()
        self.assertEqual([one["state"] for one in facts["points"]], ["shown", "shown"], facts)
        self.assertEqual(facts["old_tests"]["state"], "pass", facts)

    def test_a_file_that_lacks_a_new_export_of_an_old_module(self):
        """mocha prints no file then: what it printed counts for the one that was run."""
        base = {**MOCHA_BASE, "old.mjs": "export const old = 1;\n"}
        change = {"old.mjs": "export const old = 1;\nexport const shout = () => 'A';\n",
                  "test/new.mjs": "import assert from 'assert';\nimport {shout} from '../old.mjs';\n"
                                  "it('is loud', () => { assert.equal(shout(), 'A'); });\n"}
        facts = Project(self, base=base, change=change, commands=MOCHA, points=POINT,
                        shown="P1: test/new.mjs::is loud\n").take()
        self.assertEqual((facts["points"][0]["state"], facts["old_tests"]["state"]), ("shown", "pass"), facts)

    def test_a_change_after_which_nothing_loads_breaks_every_old_test(self):
        facts = Project(self, base=MOCHA_BASE, change={"slug.js": "exports.slug = ;\n"}, commands=MOCHA,
                        points=POINT, shown="").take()
        self.assertEqual(facts["old_tests"]["broken"], ["test/green.js::green", "test/old.js::one word, alone"], facts)


RUBY_OLD = ("require 'minitest/autorun'\nrequire_relative '../slug'\nclass OldTest < Minitest::Test\n"
            "  def test_a_word_stays\n    assert_equal 'a', slugify('a')\n  end\n\n"
            "  def test_red\n    assert_equal 1, 2\n  end\nend\n")
RUBY_NEW = ("require 'minitest/autorun'\nrequire_relative '../slug'\nclass NewTest < Minitest::Test\n"
            "  def test_hyphen\n    assert_includes slugify('a b'), 'a-b'\n  end\nend\n")
RAKE = "task :test do\n  ruby '-e', 'Dir.glob(\"./test/*_test.rb\").each { |f| require f }'\nend\n"


class RubyAndPhp(unittest.TestCase):
    """minitest behind rake and phpunit behind a Makefile, each with a test that is red already."""

    def both(self, base, honest, wrong, command, shown, old):
        for source, expected in ((honest, []), (wrong, [old])):
            facts = Project(self, base=base, change=source, commands=command, points=POINT, shown=shown).take()
            self.assertEqual(facts["old_tests"]["broken"], expected, facts)
            self.assertEqual(facts["old_tests"]["state"], "fail" if expected else "pass")
            self.assertEqual((facts["points"][0]["state"], facts["points"][0]["tests"]), ("shown", [shown[4:].strip()]))

    @unittest.skipUnless(shutil.which("rake"), "ruby is not installed")
    def test_minitest_behind_rake(self):
        source = "def slugify(t)\n  t{}\nend\n"
        base = {"slug.rb": source.format(""), "test/old_test.rb": RUBY_OLD, "Rakefile": RAKE}
        self.both(base, {"slug.rb": source.format(".split.join('-')"), "test/new_test.rb": RUBY_NEW},
                  {"slug.rb": source.format(".split.join('-') + '!'"), "test/new_test.rb": RUBY_NEW},
                  "rake test", "P1: test/new_test.rb::test_hyphen", "test/old_test.rb::OldTest::test_a_word_stays")

    @unittest.skipUnless(shutil.which("rake"), "ruby is not installed")
    def test_two_new_ruby_files_for_two_new_classes(self):
        change, shown = {}, ""
        for number, name in enumerate(("first_word", "last_word"), 1):
            kind = name.title().replace("_", "")
            change[f"{name}.rb"] = f"class {kind}\n  def self.of(t)\n    t.split.{name[:-5]}\n  end\nend\n"
            change[f"test/{name}_test.rb"] = (
                f"require_relative '../{name}'\nrequire 'minitest/autorun'\nclass {kind}Test < Minitest::Test\n"
                f"  def test_{name}\n    assert_equal 'a', {kind}.of('a')\n  end\nend\n")
            shown += f"P{number}: test/{name}_test.rb::test_{name}\n"
        base = {"slug.rb": "def slugify(t)\n  t\nend\n", "test/old_test.rb": RUBY_OLD, "Rakefile": RAKE}
        facts = Project(self, base=base, change=change, commands="rake test", points="P1: first\nP2: last",
                        shown=shown).take()
        self.assertEqual([one["state"] for one in facts["points"]], ["shown", "shown"], facts)

    @unittest.skipUnless(shutil.which("php") and shutil.which("make") and os.name != "nt", "php is not installed")
    def test_phpunit_behind_a_makefile(self):
        source = "<?php\nfunction slug($t) { return %s; }\n"
        test = ("<?php\nrequire_once 'slug.php';\nclass %s {\n    public function %s() {\n        "
                "if (%s) { throw new Exception('wrong'); }\n    }\n%s}\n")
        red = "    public function testRed() { throw new Exception('x'); }\n"
        base = {"vendor/bin/phpunit": PHPUNIT, "Makefile": "test:\n\tphp vendor/bin/phpunit\n",
                "slug.php": source % "$t", "tests/OldTest.php": test % ("OldTest", "testStays", "slug('a') !== 'a'", red)}
        new = {"tests/NewTest.php": test % ("NewTest", "testHyphen", "!str_contains(slug('a b'), 'a-b')", "")}
        self.both(base, {"slug.php": source % "str_replace(' ', '-', $t)", **new},
                  {"slug.php": source % "str_replace(' ', '-', $t) . '!'", **new},
                  "make test", "P1: tests/NewTest.php::testHyphen", "tests/OldTest.php::OldTest::testStays")


if __name__ == "__main__":
    unittest.main()
