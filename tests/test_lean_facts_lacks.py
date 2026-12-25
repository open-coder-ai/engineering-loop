"""Tests that need build output git ignores: built in the clean copy where the settings name a build, else said."""
import json
import os
import shutil
import unittest

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import BASE, NEW_TEST, OLD_TEST, PY, PYTEST, SHOUT, UNITTEST, Project, lean_facts, write

import check_settings
import lean_commands
import lean_end
import lean_facts_lacks as lacks
import onboard_detect
import onboard_make
from onboard_rules import settings_commands

MAKE = "import shutil\nshutil.copy('src.py', 'made.py')\n"
SOURCE = "def greet(name):\n    return 'hello ' + name\n"
MORE = SOURCE + "\n\ndef shout(name):\n    return greet(name).upper()\n"
READS = {"src.py": SOURCE, "make.py": MAKE, "app.py": "from made import *\n", ".gitignore": "made.py\n",
         "tests/__init__.py": "", "tests/test_greet.py": OLD_TEST}
CHANGE = {"src.py": MORE, "made.py": MORE, "tests/test_shout.py": NEW_TEST}
COPY = "couldn't be run on a clean copy, which lacks"


def said(facts):
    """Return the end's lines."""
    return "\n".join(lean_end.block(facts, None, None).splitlines()[1:-1])


class Lacks(unittest.TestCase):
    """An honest run whose tests read what a build makes is never told that its tests are red."""

    def project(self, build="", **more):
        made = Project(self, base=more.pop("base", READS), change=more.pop("change", CHANGE), **more)
        if build:
            with open(made.ctx.settings, "a", encoding="utf-8") as handle:
                handle.write(f"- Build: `{build}`\n")
        return made

    def test_the_missing_file_is_named_and_nothing_is_called_red(self):
        for command in (UNITTEST, PYTEST):
            with self.subTest(command):
                facts = self.project(commands=command).take()
                self.assertEqual(facts["lacks"]["needs"], ["made.py"], facts)
                self.assertEqual(facts["new_tests"]["red"], [], facts)
                self.assertEqual(facts["old_tests"]["red_before"], [])
                self.assertEqual(lean_facts.blocking(facts), [])
                self.assertFalse(lean_end.no_pull_request(facts))
                self.assertEqual(facts["points"][0]["state"], "not-shown")
                self.assertIn("can't run on a clean copy, which lacks made.py", facts["points"][0]["why"])
                text = said(facts)
                self.assertIn(f"{COPY} made.py because git ignores it", text)
                self.assertTrue(text.startswith("The old tests were not run."), text)
                self.assertNotIn("no such test", text)

    def test_the_settings_build_runs_in_the_copy_and_the_point_is_shown(self):
        facts = self.project(build=f"{PY} make.py").take()
        self.assertNotIn("lacks", facts)
        self.assertEqual((facts["points"][0]["state"], facts["old_tests"]["state"]), ("shown", "pass"), facts)
        self.assertTrue(said(facts).startswith("The one point is done and shown."))
        self.assertIn(f"{PY} make.py", [row["line"] for row in facts["commands"]])

    def test_a_build_nobody_needs_is_not_run(self):
        made = Project(self)
        with open(made.ctx.settings, "a", encoding="utf-8") as handle:
            handle.write("- Build: `no-such-program`\n")
        facts = made.take()
        self.assertEqual(facts["points"][0]["state"], "shown", facts)
        self.assertNotIn("no-such-program", json.dumps(facts))

    def test_a_build_that_fails_is_said(self):
        facts = self.project(base={**READS, "make.py": "raise SystemExit(3)\n"}, build=f"{PY} make.py").take()
        self.assertIn("The build was tried there and did not pass.", said(facts))
        self.assertIn("exit 3", said(facts))

    def test_a_break_the_build_brings_to_light_still_stops_the_run(self):
        wrong = MORE.replace("'hello '", "'hullo '")
        facts = self.project(build=f"{PY} make.py", change={**CHANGE, "src.py": wrong, "made.py": wrong}).take()
        self.assertTrue(facts["old_tests"]["broken"], facts)
        self.assertTrue(lean_end.no_pull_request(facts))

    def test_a_change_that_makes_an_old_test_need_an_ignored_file_is_a_break(self):
        facts = Project(self, base={**BASE, ".gitignore": "made.py\n"},
                        change={"app.py": "from made import *\n", "made.py": MORE, "tests/test_shout.py": NEW_TEST}).take()
        self.assertTrue(facts["old_tests"]["broken"], facts)
        self.assertTrue(lean_end.no_pull_request(facts))
        self.assertEqual(facts["lacks"]["tests"], ["tests/test_shout.py"])  # a broken one is said once, as broken

    def test_what_is_nowhere_and_what_is_wrong_stay_red(self):
        fails = NEW_TEST.replace("'HELLO A'", "'NO'")
        nowhere = NEW_TEST.replace("import app\n", "import app\nimport other_made\n")
        for text, base in ((nowhere, {**BASE, ".gitignore": "*_made.py\n"}), (fails, BASE)):
            facts = Project(self, base=base, change={"app.py": MORE, "tests/test_shout.py": text}).take()
            self.assertTrue(facts["new_tests"]["red"], facts)
            self.assertNotIn("lacks", facts)

    def test_an_old_test_that_needs_a_built_file_is_not_called_already_failing(self):
        reads = OLD_TEST + "\n    def test_page(self):\n        open('dist/page.css').close()\n"
        made = Project(self, base={**BASE, ".gitignore": "dist/\n", "tests/test_greet.py": reads})
        write(made.repo, {"dist/page.css": "a{}\n"})
        facts = made.take()
        self.assertEqual(facts["old_tests"]["red_before"], [], facts)
        self.assertEqual(facts["points"][0]["state"], "shown")
        self.assertNotIn("Already failing", said(facts))
        self.assertIn(f"{COPY} dist/ because git ignores it: tests/test_greet.py::Greet::test_page.", said(facts))
        self.assertEqual(lean_end.refused("P1 is done.", facts), [])
        self.assertTrue(lean_end.refused("All tests pass.", facts))

    def test_a_lint_that_needs_a_built_file_is_not_called_red_before(self):
        base = {**READS, "lint.py": "import made\n"}
        facts = self.project(base=base, lint=f"{PY} lint.py").take()
        self.assertEqual(facts["lint"]["state"], "not-run", facts["lint"])
        self.assertIn("needs made.py, which git ignores and a clean copy lacks", facts["lint"]["why"])
        facts = self.project(base=base, lint=f"{PY} lint.py", build=f"{PY} make.py").take()
        self.assertEqual(facts["lint"], {"state": "pass", "why": ""})

    @unittest.skipUnless(shutil.which("go"), "go is not installed")
    def test_go_with_an_embedded_folder(self):
        page = "package sample\n\nimport \"embed\"\n\n//go:embed dist/*\nvar Pages embed.FS\n\nfunc Name() string { return \"a\" }\n"
        test = "package sample\n\nimport \"testing\"\n\nfunc Test%s(t *testing.T) {\n\tif %s != \"%s\" {\n\t\tt.Fatal(1)\n\t}\n}\n"
        base = {"go.mod": "module sample\n\ngo 1.21\n", "m.go": page, "m_test.go": test % ("Name", "Name()", "a"),
                ".gitignore": "dist/\n", "make.sh": "mkdir -p dist\necho x > dist/a.html\n"}
        change = {"m.go": page + "\nfunc Loud() string { return \"A\" }\n", "n_test.go": test % ("Loud", "Loud()", "A"),
                  "dist/a.html": "x\n"}
        wish = {"base": base, "change": change, "commands": "go test ./...", "shown": "P1: n_test.go::TestLoud"}
        facts = self.project(**wish).take()
        self.assertEqual((facts["lacks"]["needs"], lean_facts.blocking(facts)), (["dist/"], []), facts)
        self.assertIn("can't run on a clean copy, which lacks dist/", facts["points"][0]["why"])
        self.assertIn("because git ignores it: the tests that did not build.", said(facts))
        facts = self.project(build="sh make.sh", **wish).take()
        self.assertEqual((facts["points"][0]["state"], facts["old_tests"]["state"]), ("shown", "pass"), facts)

    @unittest.skipUnless(shutil.which("npm"), "npm is not installed")
    def test_node_with_a_dist_folder(self):
        test = "const test = require('node:test'); const a = require('node:assert');\n"
        old = test + "const {slug} = require('../dist/slug.js');\ntest('stays', () => a.equal(slug('a'), 'a'));\n"
        new = test + "const {shout} = require('../dist/slug.js');\ntest('shouts', () => a.equal(shout('a'), 'A'));\n"
        was, now = "exports.slug = (t) => t;\n", "exports.slug = (t) => t;\nexports.shout = (t) => t.toUpperCase();\n"
        make = "const f = require('fs'); f.mkdirSync('dist', {recursive: true}); f.copyFileSync('src/slug.js', 'dist/slug.js');\n"
        base = {"package.json": '{"name": "x", "scripts": {"build": "node make.js", "test": "node --test"}}\n',
                "make.js": make, ".gitignore": "dist/\n", "src/slug.js": was, "test/old.test.js": old}
        change = {"src/slug.js": now, "dist/slug.js": now, "test/new.test.js": new}
        wish = {"base": base, "change": change, "commands": "npm test", "shown": "P1: test/new.test.js::shouts"}
        text = said(self.project(**wish).take())
        self.assertIn(f"{COPY} dist/ because git ignores it", text)
        self.assertIn("add the line `- Build: npm run build` to engineering-loop.md", text)
        facts = self.project(build="npm run build", **wish).take()
        self.assertEqual((facts["points"][0]["state"], facts["old_tests"]["state"]), ("shown", "pass"), facts)


class Reading(unittest.TestCase):
    """What a failure's text names, matched with what git ignores in the person's folder."""

    def setUp(self):
        made = Project(self, base={**BASE, ".gitignore": "dist/\ngen/\n*_pb2.py\n*.db\n", "web/a.ts": "x"})
        self.repo = made.repo
        write(self.repo, {"dist/a.js": "x", "web/dist/index.html": "x", "gen/api.py": "x", "msg_pb2.py": "x",
                          "pkg/__init__.py": "", "pkg/row_pb2.py": "x", "private.db": "x"})
        self.names = lacks.named(self.repo)
        self.copy = os.path.join(made.run, "copy")
        os.makedirs(self.copy)

    def need(self, text):
        return lacks.lacking(text, self.repo, self.copy, self.names)

    def test_each_runners_words(self):
        for text, need in (("Error: Cannot find module '../dist/a.js'\nRequire stack:", "dist/"),
                           ("Cannot find module './dist/a' from 'src/x.test.js'", "dist/"),
                           ("Cannot find module '/tmp/copy-1/web/dist/index.html'", "web/dist/"),
                           ("ENOENT: no such file or directory, open 'web/dist/index.html'", "web/dist/"),
                           ("main.go:9:12: pattern dist/*: no matching files found", "dist/"),
                           ("error: couldn't read `src/../dist/a.js`: No such file or directory", "dist/"),
                           ("ModuleNotFoundError: No module named 'gen.api'", "gen/"),
                           ("ModuleNotFoundError: No module named 'msg_pb2'", "msg_pb2.py"),
                           ("ImportError: cannot import name 'row_pb2' from 'pkg' (x)", "pkg/row_pb2.py"),
                           ("FileNotFoundError: [Errno 2] No such file or directory: 'dist/a.js'", "dist/")):
            with self.subTest(text):
                self.assertEqual(self.need(text), need)

    def test_what_it_never_says(self):
        for text in ("Cannot find module '../dist/none.js'", "No module named 'requests'", "AssertionError: dist/a.js",
                     "FileNotFoundError: [Errno 2] No such file or directory: 'private.db'", ""):
            with self.subTest(text):
                self.assertEqual(self.need(text), "")
        write(self.copy, {"dist/a.js": "x"})
        self.assertEqual(self.need("Cannot find module '../dist/a.js'"), "")


class Words(unittest.TestCase):
    """The end, the limits page and the setup say the same."""

    def test_the_limits_page_says_the_ends_sentence(self):
        with open(os.path.join(os.path.dirname(SCRIPTS), "..", "..", "docs", "limits.md"), encoding="utf-8") as handle:
            page = " ".join(handle.read().split())
        first = lean_end.words()["lacks"].split("__")[0].removeprefix("- ").strip()
        self.assertIn(first, page)
        self.assertIn("- Build: COMMAND", page)

    def test_a_new_setup_writes_the_build_line_only_where_there_is_one(self):
        with open(check_settings.TEMPLATE, encoding="utf-8") as handle:
            template = handle.read()
        for files, line in (({"package.json": '{"scripts": {"build": "tsc", "test": "jest"}}\n'}, ["npm run build"]),
                            ({"package.json": '{"scripts": {"test": "jest"}}\n'}, [])):
            root = Project(self, base=files).repo
            commands = onboard_detect.commands(root, lambda *_: (True, "passed"), True)
            plan = {"name": "p", "key": "k", "branch": "main", "guardrails": "none", "chock": "no", "runs": 80, "tokens": "1",
                    "models": dict.fromkeys(check_settings.GROUPS, "m"), "root": root, "short": True,
                    "detected": {"commands": commands, "branch": "main", "ci": []}}
            settings = os.path.join(root, "settings.md")
            write(root, {"settings.md": onboard_make.settings_text(template, plan)})
            self.assertEqual(settings_commands(settings, ("Build",)), line)
            # the sample's python tests are a second suite, which setup finds and saves beside npm's
            self.assertEqual(settings_commands(settings, ("Unit tests",)),
                             ["npm test", "python3 -m unittest discover -s tests"])
            self.assertEqual("Build" in lean_commands.now(settings), bool(line))  # shown to the person with the others

    def test_the_build_command_of_a_project(self):
        script = '{"scripts": {"build": "tsc"}}\n'
        for files, command in (({"package.json": script}, "npm run build"),
                               ({"package.json": script, "pnpm-lock.yaml": ""}, "pnpm run build"),
                               ({"package.json": script, "yarn.lock": ""}, "yarn run build"),
                               ({"Makefile": "build:\n\tcc a.c\n"}, "make build"), ({"package.json": "{}\n"}, "")):
            with self.subTest(files):
                self.assertEqual(onboard_detect.build_command(Project(self, base=files).repo), command)


if __name__ == "__main__":
    unittest.main()
