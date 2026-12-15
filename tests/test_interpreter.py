"""F-EL-PY: the loop runs where only python3, only python or only `py -3` exists; the floor is one check."""
import ast
import glob
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS

PLUGIN = os.path.dirname(SCRIPTS)
ROOT = os.path.dirname(os.path.dirname(PLUGIN))

sys.path.insert(0, SCRIPTS)
import interpreter

STUB = "#!/bin/sh\n" + 'if [ "$1" = "-3" ]; then shift; fi\nexec "{real}" "$@"\n'


def rules_check():
    """Return the shell check the rules file tells an agent to run at step 0, as a format string for the name."""
    with open(os.path.join(PLUGIN, "skills", "rules", "SKILL.md"), encoding="utf-8") as handle:
        found = re.search(r"`<name> (-c \"[^`]*\")`", handle.read())
    return found.group(1)


@unittest.skipIf(os.name == "nt", "the stubs are POSIX shell scripts")
class Resolution(unittest.TestCase):
    """The interpreter helper and the rules' own check find the one name that starts, whichever it is."""

    def path_with(self, *names):
        """Return a PATH folder holding only stubs for these names (`py` takes -3)."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        for name in names:
            path = os.path.join(folder, name)
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(STUB.format(real=sys.executable))
            os.chmod(path, 0o755)
        return folder

    def test_each_single_name_is_found_and_python3_wins_when_all_exist(self):
        for names, want in ((("python3",), ["python3"]), (("python",), ["python"]), (("py",), ["py", "-3"]),
                            (("py", "python", "python3"), ["python3"]), (("py", "python"), ["python"])):
            with mock.patch.dict(os.environ, {"PATH": self.path_with(*names)}):
                self.assertEqual(interpreter.words(), want, names)

    def test_the_rules_check_exits_zero_for_a_working_python_and_nonzero_below_the_floor(self):
        check = rules_check()
        ok = subprocess.run(f'{sys.executable} {check}', shell=True, check=False).returncode
        self.assertEqual(ok, 0)
        low = check.replace("(3, 9)", "(99, 0)")
        self.assertEqual(subprocess.run(f'{sys.executable} {low}', shell=True, check=False).returncode, 1)

    def test_the_rules_name_all_three_spellings_and_the_floor_once(self):
        with open(os.path.join(PLUGIN, "skills", "rules", "SKILL.md"), encoding="utf-8") as handle:
            text = handle.read()
        section = text.split("## The interpreter", 1)[1].split("\n## ", 1)[0].split("<!-- never")[0]
        for word in ("python3", "`python`", "py -3", "3.9", "step 0"):
            self.assertIn(word, section)

    def test_every_skill_that_runs_python_loads_the_rules_that_name_the_interpreter(self):
        for path in glob.glob(os.path.join(PLUGIN, "skills", "*", "SKILL.md")):
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            if re.search(r"`python[3]? \"\$\{CLAUDE_(SKILL_DIR|PLUGIN_ROOT)", text) and "/rules/" not in path:
                self.assertTrue("engineering-loop:rules" in text or "`py -3`" in text, path)


class Floor(unittest.TestCase):
    """The stated floor, python 3.9: syntax only (library calls added later are guarded where they are used)."""

    def test_every_script_and_tool_parses_as_python_3_9(self):
        for path in glob.glob(os.path.join(SCRIPTS, "**", "*.py"), recursive=True) + glob.glob(
                os.path.join(ROOT, "tools", "*.py")):
            with open(path, encoding="utf-8") as handle:
                ast.parse(handle.read(), path, feature_version=(3, 9))


if __name__ == "__main__":
    unittest.main()
