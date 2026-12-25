"""A wish to write a new file: the file is not there before because it is new, and that shows the point."""
import shutil
import unittest

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import PYTEST, UNITTEST, Project

import lean_facts_red as red

SAVE = "def save(rows, folder, name='x'):\n    return sum(rows)\n"
TOTALS = ("import json\nimport os\n\n\ndef save(rows, folder, name='x'):\n"
          "    with open(os.path.join(folder, 'totals.json'), 'w', encoding='utf-8') as handle:\n"
          "        json.dump({'total': sum(rows)}, handle)\n    return sum(rows)\n")
NAMED = ("import os\n\n\ndef save(rows, folder, name='x'):\n"
         "    with open(os.path.join(folder, name + '.csv'), 'w', encoding='utf-8') as handle:\n"
         "        handle.write(str(sum(rows)))\n    return sum(rows)\n")
OLD = ("import unittest\n\nimport app\n\n\nclass Old(unittest.TestCase):\n    def test_sum(self):\n"
       "        self.assertEqual(app.save([1, 2], '.'), 3)\n")
NEW = ("import os\nimport tempfile\nimport unittest\n\nimport app\n\n\nclass New(unittest.TestCase):\n"
       "    def test_file(self):\n        with tempfile.TemporaryDirectory() as folder:\n"
       "            app.save([1, 2], folder, 'sales')\n"
       "            with open(os.path.join(folder, '{name}'), encoding='utf-8') as handle:\n"
       "                self.assertIn('3', handle.read())\n")
BASE = {"app.py": SAVE, "tests/__init__.py": "", "tests/test_old.py": OLD}


class Written(unittest.TestCase):
    """The point is shown when the change's code makes the file the test looks for."""

    def test_a_new_file_shows_the_point(self):
        for command in (UNITTEST, PYTEST):
            for code, name in ((TOTALS, "totals.json"), (NAMED, "sales.csv")):
                with self.subTest(command, name=name):
                    facts = Project(self, base=BASE, change={"app.py": code, "tests/test_new.py": NEW.format(name=name)},
                                    commands=command, shown="P1: tests/test_new.py::New::test_file").take()
                    self.assertEqual((facts["points"][0]["state"], facts["points"][0]["why"]), ("shown", ""), facts)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_node(self):
        test = "const test = require('node:test'); const a = require('node:assert'); const fs = require('fs');\n"
        base = {"m.js": "exports.save = (rows) => rows.length;\n",
                "t/a.test.js": test + "test('old', () => a.equal(require('../m').save([1]), 1));\n"}
        change = {"m.js": "exports.save = (rows, to) => { require('fs').writeFileSync(to + '/totals.json', '1'); return rows.length; };\n",
                  "t/b.test.js": test + "test('writes', () => {\n  const to = fs.mkdtempSync(require('os').tmpdir() + '/t-');\n"
                                 "  require('../m').save([1], to);\n  a.equal(fs.readFileSync(to + '/totals.json', 'utf8'), '1');\n});\n"}
        base["t/a.test.js"] = base["t/a.test.js"].replace("save([1])", "save([1], require('os').tmpdir())")
        facts = Project(self, base=base, change=change, commands="node --test", shown="P1: t/b.test.js::writes").take()
        self.assertEqual(facts["points"][0]["state"], "shown", facts)

    def test_a_file_the_change_does_not_make_is_still_a_broken_setup(self):
        for err, names in (("FileNotFoundError: [Errno 2] No such file or directory: 'golden.json'", {"json", "total", "import"}),
                           ("FileNotFoundError: [Errno 2] No such file or directory: 'golden.json'", {"open", "write", "csv"}),
                           ("ENOENT: no such file or directory, open '/x/rates.csv'", {"rate", "json", "write"}),
                           ("panic: open testdata/in.txt: no such file or directory", {"write", "out"}),
                           ("FileNotFoundError: [Errno 2] No such file or directory: '/etc/2024'", {"open", "write"})):
            with self.subTest(err):
                shown, why, _ = red.judge(err, names, [])
                self.assertFalse(shown)
                self.assertIn("broken setup: the file", why)

    def test_the_words_of_a_name(self):
        for name, names in (("totals.json", {"totals"}), ("sales_2024.csv", {"sales"}), ("dailyReport.txt", {"dailyReport"}),
                            ("out-file.log", {"out", "file"}), ("a.csv", {"csv", "writeFileSync"}), ("a.md", {"md", "write_text"})):
            self.assertTrue(red.written(name, names), name)
        for name, names in (("totals.json", {"json"}), ("out-file.log", {"out"}), ("a.csv", {"writeFileSync"}), ("7", {"open"})):
            self.assertFalse(red.written(name, names), name)


if __name__ == "__main__":
    unittest.main()
