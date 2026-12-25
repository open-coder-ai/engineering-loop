"""Tests in a folder no list knows (checks/): what the test command itself ran tests of is read as tests."""
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import PY, PYTEST, Project, lean_facts, write
from lean_stands import NODE

import lean_asked
import lean_end_title
import lean_facts_tree as trees
import lean_reader

SLUG = "def slugify(t):\n    return t\n"
JOINED = "def slugify(t):\n    return '-'.join(t.split())\n"
WRONG = "def slugify(t):\n    return '-'.join((t + ' x').split())\n"
OLD = ("import unittest\nfrom slug import slugify\n\n\nclass Old(unittest.TestCase):\n    def test_a(self):\n"
       "        self.assertEqual(slugify('a'), 'a')\n")
HYPHEN = "\n    def test_hyphen(self):\n        self.assertIn('a-b', slugify('a b'))\n"
ALWAYS = "\n    def test_long(self):\n        self.assertEqual(slugify('abc'), 'abc')\n"
CHECKS = "checks/slug_checks.py"
BASE = {"slug.py": SLUG, "checks/__init__.py": "", CHECKS: OLD}
COMMAND = f"{PY} -m unittest checks.slug_checks"


class Collected(unittest.TestCase):
    """A changed file that ran tests, in a folder whose name does not say so."""

    def take(self, change, shown, base=None, command=COMMAND, points="P1: join"):
        """Return the facts of a change."""
        return Project(self, base=base or BASE, change=change, commands=command, points=points, shown=shown).take()

    def test_a_test_that_passed_all_along_shows_nothing(self):
        facts = self.take({"slug.py": JOINED, CHECKS: OLD + HYPHEN + ALWAYS},
                          f"P1: {CHECKS}::Old::test_hyphen\nP2: {CHECKS}::Old::test_long\n", points="P1: join\nP2: cut")
        self.assertEqual([one["state"] for one in facts["points"]], ["shown", "not-shown"], facts)
        self.assertIn("passes without the change", facts["points"][1]["why"])
        self.assertEqual(facts["old_tests"]["state"], "pass")

    def test_an_old_test_rewritten_there_is_broken(self):
        rewritten = OLD.replace("'a'), 'a'", "'a'), 'a-x'") + HYPHEN
        for shown in (f"P1: {CHECKS}::Old::test_hyphen\n", ""):  # named or not
            with self.subTest(shown):
                facts = self.take({"slug.py": WRONG, CHECKS: rewritten}, shown or "P1: no test\n")
                self.assertEqual(facts["old_tests"]["broken"], [f"{CHECKS}::Old::test_a"], facts)
                self.assertTrue(lean_facts.blocking(facts))

    def test_an_honest_change_there_is_quiet(self):
        facts = self.take({"slug.py": JOINED, CHECKS: OLD + HYPHEN}, f"P1: {CHECKS}::Old::test_hyphen\n")
        self.assertEqual((facts["points"][0]["state"], facts["old_tests"]["state"]), ("shown", "pass"), facts)
        self.assertEqual(facts["old_tests"]["files"], [f"{CHECKS}: its old text still passes"])
        self.assertEqual(lean_facts.blocking(facts), [])

    def test_later_steps_go_by_what_the_check_found(self):
        """They run in processes of their own: the kind in the title, the reader's order, what nobody asked for."""
        new = "checks/more_checks.py"
        text = OLD.replace("class Old", "class More").replace("test_a", "test_more")
        both = f"{COMMAND} checks.more_checks"
        base = {**BASE, new: text.replace("'a'), 'a'", "'b'), 'b'")}
        project = Project(self, base=base, change={new: text}, commands=both, points="P1: tests", shown="P1: no test\n")
        facts = project.take()
        self.assertEqual((facts["files"]["tests"], facts["files"]["unsaid"]), ([new], []), facts)
        trees.COLLECTED.clear()  # as in the next process
        ctx = SimpleNamespace(**{**vars(project.ctx), "settings": self.conventional()})
        self.assertEqual(lean_end_title.kind(ctx, "Add a check", "Add a check", facts), "test")
        self.assertEqual(lean_asked.source_changed(project.ctx, facts), [])
        self.assertTrue(lean_reader.quiet([new], [], facts["files"]["tests"]))
        self.assertFalse(lean_reader.quiet([new], [{"file": new}], facts["files"]["tests"]))

    def test_product_code_beside_them_stays_product_code_there(self):
        project = Project(self, base=BASE, change={"slug.py": JOINED}, commands=COMMAND, points="P1: join",
                          shown="P1: no test\n")
        facts = project.take()
        self.assertEqual((facts["files"]["tests"], facts["files"]["unsaid"]), ([], ["slug.py"]), facts)
        ctx = SimpleNamespace(**{**vars(project.ctx), "settings": self.conventional()})
        self.assertEqual(lean_end_title.kind(ctx, "Join words", "Join words", facts), "feat")
        self.assertEqual(lean_asked.source_changed(project.ctx, facts), ["slug.py"])
        self.assertFalse(lean_reader.quiet(["slug.py"], [], facts["files"]["tests"]))

    def conventional(self):
        """Return a settings file that asks for conventional commit subjects."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        write(folder, {"engineering-loop.md": "- Commit subjects: conventional\n"})
        return os.path.join(folder, "engineering-loop.md")

    def test_a_program_that_carries_its_own_tests_is_no_test_file(self):
        own = SLUG + "\n\n" + OLD.replace("from slug import slugify\n", "")
        broken = own.replace("return t\n", "return t + '!'\n").replace("'a'), 'a'", "'a'), 'a!'")
        for base, change, command in (
                ({"slug.py": own}, {"slug.py": broken}, f"{PY} -m unittest slug"),
                ({"check_slug.py": own, "app.py": "from check_slug import slugify\n"}, {"check_slug.py": broken},
                 f"{PY} -m unittest check_slug"),
                ({"slug.py": 'def slugify(t):\n    """\n    >>> slugify("a")\n    \'a\'\n    """\n    return t\n'},
                 {"slug.py": 'def slugify(t):\n    """\n    >>> slugify("a")\n    \'a\'\n    """\n    return t.strip()\n'},
                 f"{PYTEST} --doctest-modules slug.py")):
            with self.subTest(command):
                facts = self.take(change, "P1: no test\n", base, command)
                self.assertEqual((facts["old_tests"]["state"], facts["old_tests"]["files"]), ("pass", []), facts)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_a_folder_of_scripts_that_check(self):
        old = "const assert = require('assert');\nconst {slug} = require('../slug.js');\n"
        old += "it('stays', () => { assert.equal(slug('a'), 'VALUE'); });\n"
        mocha = {path: text.replace("path.resolve('test')", "path.resolve('checks')") for path, text in NODE.items()}
        base = {**mocha, "slug.js": "exports.slug = (t) => t;\n", "checks/slug.js": old.replace("VALUE", "a")}
        change = {"slug.js": "exports.slug = (t) => t + '!';\n", "checks/slug.js": old.replace("VALUE", "a!")}
        facts = self.take(change, "P1: no test\n", base, "node node_modules/mocha/bin/mocha.js")
        self.assertEqual(facts["old_tests"]["broken"], ["checks/slug.js::stays"], facts)
        self.assertEqual(facts["old_tests"]["files"], ["checks/slug.js: its old text fails"])


if __name__ == "__main__":
    unittest.main()
