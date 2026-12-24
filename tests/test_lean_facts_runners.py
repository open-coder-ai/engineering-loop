"""Tests for lean_tests' readers: node:test, go test, cargo test on samples; jest and vitest on their report files."""
import json
import os
import shutil
import tempfile
import unittest

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import Project, lean_facts

import lean_facts_report as report
import lean_tests

NODE_BASE = {"m.js": "exports.add = (a, b) => a + b;\n",
             "t/a.test.js": "const test = require('node:test');\nconst a = require('node:assert');\n"
                            "test('adds', () => a.equal(require('../m').add(1, 1), 2));\n"}
NODE_NEW = ("const test = require('node:test');\nconst a = require('node:assert');\n"
            "test('subtracts', () => {\n  console.log('ok 1 - fake');\n"
            "  a.equal(require('../m').sub(2, 1), 1);\n});\ntest('nothing', () => a.ok(true));\n")
NODE_CHANGE = {"m.js": "exports.add = (a, b) => a + b;\nexports.sub = (a, b) => a - b;\n", "t/s.test.js": NODE_NEW}
GO_BASE = {"go.mod": "module sample\n\ngo 1.21\n", "m.go": "package sample\n\nfunc Add(a, b int) int { return a + b }\n",
           "m_test.go": "package sample\n\nimport \"testing\"\n\nfunc TestAdd(t *testing.T) {\n"
                        "\tif Add(1, 1) != 2 {\n\t\tt.Fatal(\"add\")\n\t}\n}\n"}
GO_NEW = ("package sample\n\nimport \"testing\"\n\nfunc TestSub(t *testing.T) {\n\tif Sub(2, 1) != 1 {\n"
          "\t\tt.Fatal(\"sub\")\n\t}\n}\n\nfunc TestNothing(t *testing.T) {\n}\n")
GO_CHANGE = {"m.go": GO_BASE["m.go"] + "\nfunc Sub(a, b int) int { return a - b }\n", "s_test.go": GO_NEW}
RUST_BASE = {"Cargo.toml": "[package]\nname = \"sample\"\nversion = \"0.1.0\"\nedition = \"2021\"\n",
             "src/lib.rs": "pub fn add(a: i32, b: i32) -> i32 { a + b }\n", ".gitignore": "target/\nCargo.lock\n",
             "tests/add.rs": "#[test]\nfn adds() {\n    assert_eq!(sample::add(1, 1), 2);\n}\n"}
RUST_NEW = ("#[test]\nfn subtracts() {\n    assert_eq!(sample::sub(2, 1), 1);\n}\n\n"
            "#[test]\nfn nothing() {}\n")
RUST_CHANGE = {"src/lib.rs": RUST_BASE["src/lib.rs"] + "pub fn sub(a: i32, b: i32) -> i32 { a - b }\n",
               "tests/sub.rs": RUST_NEW}


class Readers(unittest.TestCase):
    """Each runner is read test by test: the new one is shown, the empty one is not, the broken old one is seen."""

    def check(self, base, change, command, shows, empty, broken):
        points = "P1: subtract\nP2: nothing"
        facts = Project(self, base=base, change=change, commands=command, points=points,
                        shown=f"P1: {shows}\nP2: {empty}\n").take()
        first, second = facts["points"]
        self.assertEqual(first["state"], "shown", facts)
        self.assertEqual(second["state"], "not-shown", facts)
        self.assertEqual(facts["old_tests"]["state"], "pass", facts)
        self.assertEqual(lean_facts.blocking(facts), [])
        source = next(path for path in base if path.startswith(("m.", "src/")))
        wrong = {**change, source: change[source].replace("a + b", "a + b + 1")}
        facts = Project(self, base=base, change=wrong, commands=command, points=points,
                        shown=f"P1: {shows}\nP2: {empty}\n").take()
        self.assertTrue(any(broken in name for name in facts["old_tests"]["broken"]), facts)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_node_test(self):
        self.check(NODE_BASE, NODE_CHANGE, "node --test", "t/s.test.js::subtracts", "t/s.test.js::nothing", "adds")

    @unittest.skipUnless(shutil.which("go"), "go is not installed")
    def test_go_test(self):
        self.check(GO_BASE, GO_CHANGE, "go test ./...", "s_test.go::TestSub", "s_test.go::TestNothing", "TestAdd")

    @unittest.skipUnless(shutil.which("cargo"), "cargo is not installed")
    def test_cargo_test(self):
        self.check(RUST_BASE, RUST_CHANGE, "cargo test", "tests/sub.rs::subtracts", "tests/sub.rs::nothing", "adds")


class ReportFiles(unittest.TestCase):
    """jest's and vitest's --json file, and the flags that ask for it."""

    def test_the_json_file_gives_tests_and_files_that_did_not_load(self):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "r.json")
            suites = [{"name": os.path.join(folder, "a.test.js"), "status": "failed", "assertionResults": [
                {"ancestorTitles": ["g"], "title": "adds", "status": "passed", "failureMessages": []},
                {"ancestorTitles": [], "title": "skipped", "status": "pending"}]},
                {"name": os.path.join(folder, "b.test.js"), "status": "failed", "assertionResults": [],
                 "message": "Cannot find module './none'"}]
            with open(path, "w", encoding="utf-8") as handle:
                json.dump({"testResults": suites}, handle)
            tests, loads = report.jest_json(path, folder)
        self.assertEqual([(one["file"], one["name"], one["status"]) for one in tests],
                         [("a.test.js", "adds", "pass"), ("a.test.js", "skipped", "skip")])
        self.assertIn("Cannot find module", loads["b.test.js"])
        self.assertIsNone(report.jest_json(os.path.join(folder, "none.json"), folder))

    def test_the_flags_reach_jest_and_vitest_through_their_callers(self):
        cases = (("npm test", "npm test jest", "npm test -- --json --outputFile=F"),
                 ("npx vitest run", "npx vitest run", "npx vitest run --reporter=default --reporter=json "
                                                      "--outputFile=F"),
                 ("yarn test", "yarn test jest --ci", "yarn test --json --outputFile=F"),
                 ("make test", "make test\ntest:\n\tjest", "make test"),
                 ("cargo test --workspace", "", "cargo test --no-fail-fast --workspace"))
        for command, text, expected in cases:
            with self.subTest(command):
                self.assertEqual(lean_tests.extended(command, text, "F"), expected)


if __name__ == "__main__":
    unittest.main()
