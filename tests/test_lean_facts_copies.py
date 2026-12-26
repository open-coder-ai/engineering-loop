"""Tests for lean_facts' copies: they run their own code, the named tests run first, two runs may not clash."""
import os
import shutil
import socket
import subprocess
import sys
import sysconfig
import unittest

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import ADDED, BASE, CHANGE, NEW_TEST, OLD_TEST, PY, PYTEST, SHOUT, SOURCE, Project, git, lean_facts

import lean_facts_named as named

BROKEN = "def greet(name):\n    return 'hi ' + name\n\n\ndef shout(name):\n    return 'HELLO ' + name.upper()\n"
PACKAGE = "packages/x/src"
LAID = {f"{PACKAGE}/lib.py": SOURCE, ".gitignore": ".venv/\n",
        "tests/test_greet.py": "import lib\n\n\ndef test_greet():\n    assert lib.greet('a') == 'hello a'\n"}
LAID_TEST = "import lib\n\n\ndef test_shout():\n    assert lib.shout('a') == 'HELLO A'\n"


def site_packages(project, source):
    """Give the sample a .venv whose .pth names its own source, as an editable install does."""
    place = os.path.join(project.repo, ".venv")
    subprocess.run([sys.executable, "-m", "venv", "--system-site-packages", "--without-pip", place], check=True)
    python = os.path.join(place, "Scripts" if os.name == "nt" else "bin", "python")
    paths = subprocess.run([python, "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                           capture_output=True, text=True, check=True).stdout.strip()
    with open(os.path.join(paths, "__editable__.lib.pth"), "w", encoding="utf-8") as handle:
        handle.write(source + "\n")
    with open(os.path.join(paths, "sample_outer.pth"), "w", encoding="utf-8") as handle:
        handle.write(sysconfig.get_paths()["purelib"] + "\n")
    with open(project.ctx.settings, encoding="utf-8") as handle:
        text = handle.read().replace(PYTEST, f"{python} -m pytest -q".replace("\\", "/"))
    with open(project.ctx.settings, "w", encoding="utf-8") as handle:
        handle.write(text)


class OwnCode(unittest.TestCase):
    """Base and change each test their own code, not the folder the repository lies in."""

    def laid(self, source):
        """Return the facts of a change to a package installed from packages/x/src."""
        project = Project(self, base=LAID, change={f"{PACKAGE}/lib.py": source, "tests/test_shout.py": LAID_TEST},
                          commands=PYTEST, shown="P1: tests/test_shout.py::test_shout\n")
        site_packages(project, os.path.join(project.repo, PACKAGE))
        return project.take()

    @unittest.skipIf(os.name == "nt", "the sample's venv is laid out for POSIX")
    def test_an_editable_install_runs_the_copys_code(self):
        facts = self.laid(BROKEN)
        self.assertEqual(facts["old_tests"]["broken"], ["tests/test_greet.py::test_greet"], facts)
        facts = self.laid(ADDED)
        self.assertEqual((facts["old_tests"]["state"], facts["points"][0]["state"]), ("pass", "shown"), facts)

    def test_code_loaded_from_the_original_folder_says_nothing(self):
        loader = ("import importlib.util, unittest\n\n\nclass Greet(unittest.TestCase):\n    def test_greet(self):\n"
                  "        spec = importlib.util.spec_from_file_location('there', {path!r})\n"
                  "        there = importlib.util.module_from_spec(spec)\n        spec.loader.exec_module(there)\n"
                  "        import sys\n        sys.modules['there'] = there\n")
        project = Project(self, shown="P1: no test: x\n")
        with open(os.path.join(project.repo, "tests", "test_greet.py"), "w", encoding="utf-8") as handle:
            handle.write(loader.format(path=os.path.join(project.repo, "app.py")))
        git(project.repo, "add", "tests/test_greet.py")
        git(project.repo, "commit", "-qm", "loads by path")
        project.ctx.base = git(project.repo, "rev-parse", "HEAD")
        facts = project.take()
        self.assertEqual(facts["old_tests"]["state"], "not-run", facts)
        self.assertIn("not this copy", facts["old_tests"]["why"])
        self.assertEqual(facts["old_tests"]["broken"], [])

    @unittest.skipUnless(shutil.which("node") and os.name != "nt", "node is not installed, or no symbolic links")
    def test_a_workspace_link_in_node_modules_leads_into_the_copy(self):
        test = ("const test = require('node:test');\nconst a = require('node:assert');\n"
                "test('adds', () => a.equal(require('x')(1, 1), 2));\n")
        base = {".gitignore": "node_modules\n", "t/a.test.js": test,
                "packages/x/index.js": "module.exports = (a, b) => a + b;\n"}
        project = Project(self, base=base, change={"packages/x/index.js": "module.exports = (a, b) => a - b;\n"},
                          commands="node --test", shown="P1: no test: x\n")
        os.makedirs(os.path.join(project.repo, "node_modules"))
        os.symlink("../packages/x", os.path.join(project.repo, "node_modules", "x"))
        facts = project.take()
        self.assertEqual(facts["old_tests"]["broken"], ["t/a.test.js::adds"], facts)
        self.assertTrue(os.path.isfile(os.path.join(project.repo, "node_modules", "x", "index.js")))

    @unittest.skipUnless(shutil.which("go"), "go is not installed")
    def test_an_absolute_replace_into_the_repository_is_pointed_at_the_copy(self):
        lib = "package lib\n\nfunc Add(a, b int) int { return a + b }\n"
        test = ("package sample\n\nimport (\n\t\"testing\"\n\n\t\"lib\"\n)\n\nfunc TestAdd(t *testing.T) {\n"
                "\tif lib.Add(1, 1) != 2 {\n\t\tt.Fatal(\"add\")\n\t}\n}\n")
        base = {"lib/go.mod": "module lib\n\ngo 1.21\n", "lib/lib.go": lib, "m_test.go": test}
        project = Project(self, base=base, change={}, commands="go test ./...", shown="P1: no test: x\n")
        mod = f"module sample\n\ngo 1.21\n\nrequire lib v0.0.0\n\nreplace lib => {project.repo}/lib\n"
        with open(os.path.join(project.repo, "go.mod"), "w", encoding="utf-8") as handle:
            handle.write(mod)
        git(project.repo, "add", "go.mod")
        git(project.repo, "commit", "-qm", "replace")
        project.ctx.base = git(project.repo, "rev-parse", "HEAD")
        with open(os.path.join(project.repo, "lib", "lib.go"), "w", encoding="utf-8") as handle:
            handle.write(lib.replace("a + b", "a - b"))
        with open(os.path.join(project.run, "shown.md"), "a", encoding="utf-8") as handle:
            handle.write("Also: lib/lib.go\n")
        facts = project.take()
        self.assertTrue(any("TestAdd" in name for name in facts["old_tests"]["broken"]), facts)


class NamedFirst(unittest.TestCase):
    """The points' tests run alone, so a slow or endless suite still lets a point be shown."""

    ENDLESS = OLD_TEST + "\n    def test_forever(self):\n        import time\n        time.sleep(600)\n"

    def test_a_point_is_shown_although_the_suite_never_ends(self):
        said = []
        for command in (PYTEST, f"{PY} -m unittest discover -s tests -t ."):
            with self.subTest(command):
                project = Project(self, base={**BASE, "tests/test_greet.py": self.ENDLESS}, commands=command,
                                  limit="3 s")
                facts = lean_facts.take(project.ctx, said.append)
                self.assertEqual(facts["points"][0]["state"], "shown", facts)
                self.assertEqual(facts["old_tests"]["state"], "not-run")
                self.assertTrue(any("did not end" in line for line in lean_facts.blocking(facts)))
                self.assertEqual(lean_facts.blocking(facts, tries_left=False), [])
        self.assertTrue(any("named tests" in line for line in said) and any("old tests" in line for line in said))

    def test_a_named_test_that_never_ends_is_said_and_the_old_tests_still_run(self):
        forever = NEW_TEST.replace("self.assert", "import time\n        time.sleep(600)\n        self.assert")
        quick = NEW_TEST.replace("Shout", "Again").replace("test_shout", "test_again")
        change = {"app.py": ADDED, "tests/test_shout.py": forever, "tests/test_again.py": quick}
        shown = f"P1: {SHOUT}\nP2: tests/test_again.py::Again::test_again\n"
        for command in (PYTEST, f"{PY} -m unittest discover -s tests -t ."):
            with self.subTest(command):
                said = []
                project = Project(self, change=change, commands=command, limit="4 s", points="P1: a\nP2: b",
                                  shown=shown)
                facts = lean_facts.take(project.ctx, said.append)
                first, second = facts["points"]
                self.assertIn("did not end in 4 s", first["why"], facts)
                self.assertEqual((first["state"], second["state"]), ("not-shown", "shown"), facts)
                self.assertEqual(facts["old_tests"]["state"], "pass", facts)
                self.assertFalse(any("test_shout.py without" in line for line in said), said)
                alone = Project(self, change={**CHANGE, "tests/test_shout.py": forever}, commands=command,
                                limit="4 s").take()
                self.assertIn("did not end in 4 s", alone["points"][0]["why"], alone)
                self.assertEqual(alone["old_tests"]["state"], "pass", alone)

    def test_two_runs_that_clash_are_run_again_alone(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        port_test = (OLD_TEST + "\n    def test_port(self):\n        import socket, time\n"
                     f"        with socket.socket() as one:\n            one.bind(('127.0.0.1', {port}))\n"
                     "            one.listen()\n            time.sleep(1)\n")
        base = {**BASE, "tests/test_greet.py": port_test}
        facts = Project(self, base=base).take()
        self.assertEqual((facts["old_tests"]["state"], facts["old_tests"]["red_before"]), ("pass", []), facts)
        facts = Project(self, base=base, change={"app.py": BROKEN, "tests/test_shout.py": NEW_TEST}).take()
        self.assertEqual(len(facts["old_tests"]["broken"]), 1, facts)
        self.assertIn("test_greet", facts["old_tests"]["broken"][0])

    def test_the_command_for_named_files(self):
        files = ["tests/test_a.py", "tests/sub/test_b.py", "src/a.test.js", "pkg/a_test.go", "tests/add.rs"]
        cases = {"python -m pytest -q": ["python -m pytest tests/test_a.py tests/sub/test_b.py"],
                 "python -m unittest discover -s tests -t .": [
                     "python -m unittest discover -s tests -t . -p test_a.py",
                     "python -m unittest discover -s tests -t . -p test_b.py"],
                 "npm test": ["npm test -- src/a.test.js"], "node --test": ["node --test src/a.test.js"],
                 "go test ./...": ["go test ./pkg"], "cargo test": ["cargo test --test add"], "make test": []}
        for command, expected in cases.items():
            with self.subTest(command):
                self.assertEqual(named.commands(command, command + " jest", files), expected)


class ChecksLittle(unittest.TestCase):
    """A test that only names the new thing is said to check little; a test with a real assertion is not."""

    def why(self, body):
        """Return the why of the point whose new test has this body."""
        test = NEW_TEST.replace("self.assertEqual(app.shout('a'), 'HELLO A')", body)
        facts = Project(self, change={**CHANGE, "tests/test_shout.py": test}).take()
        self.assertEqual(facts["points"][0]["state"], "shown", facts)
        return facts["points"][0]["why"]

    def test_only_naming_it_is_said_and_checking_it_is_not(self):
        cases = {"app.shout\n        self.assertTrue(True)": "checks little",
                 "app.shout\n        self.assertEqual(1, 1)": "checks little",
                 "app.shout('a')": "calls the new code and looks at no result",
                 "self.assertIsNotNone(app.shout)": "only checks that it exists"}
        for body, said in cases.items():
            with self.subTest(body):
                self.assertIn(said, self.why(body))
        for body, said in (("self.assertTrue(app.LOUD)", "only checks a value the change itself writes"),
                           ("assert hasattr(app, 'LOUD')", "only checks that it exists")):
            with self.subTest(body):
                test = NEW_TEST.replace("self.assertEqual(app.shout('a'), 'HELLO A')", body)
                facts = Project(self, change={"app.py": SOURCE + "LOUD = True\n", "tests/test_shout.py": test}).take()
                self.assertEqual(facts["points"][0]["state"], "shown", facts)
                self.assertIn(said, facts["points"][0]["why"], "behaviour is unchanged, and the point says so")
        for body in ("self.assertEqual(app.shout('a'), 'HELLO A')", "got = app.shout('a')\n        assert got == 'A' * 0 "
                     "+ 'HELLO A'", "self.assertRaises(TypeError, app.shout)",
                     "with self.assertRaises(TypeError):\n            app.shout()"):
            with self.subTest(body):
                self.assertEqual(self.why(body), "a test of new code: before the change it failed only because `shout` "
                                                 "was not there")


if __name__ == "__main__":
    unittest.main()
