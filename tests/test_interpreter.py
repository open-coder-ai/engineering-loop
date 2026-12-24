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

from helpers import SCRIPTS, can_symlink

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
            os.chmod(path, 0o700)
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
        runs = re.compile(r"`python[3]? (\"\$\{CLAUDE_(SKILL_DIR|PLUGIN_ROOT)|\[plugin scripts path\])")
        skills = os.path.join(PLUGIN, "skills")
        for path in glob.glob(os.path.join(skills, "*", "SKILL.md")):
            if os.path.basename(os.path.dirname(path)) == "rules":
                continue
            texts = []
            for name in glob.glob(os.path.join(os.path.dirname(path), "**", "*.md"), recursive=True):
                with open(name, encoding="utf-8") as handle:
                    texts.append(handle.read())
            with open(path, encoding="utf-8") as handle:
                text = handle.read()
            if runs.search("\n".join(texts)):
                own = os.path.basename(os.path.dirname(path)) == "run" and "py -3" in text  # run loads no rules skill
                self.assertTrue(own or "${CLAUDE_SKILL_DIR}/../rules/SKILL.md" in text, path)


class Floor(unittest.TestCase):
    """The stated floor, python 3.9: syntax only (library calls added later are guarded where they are used)."""

    def test_every_script_and_tool_parses_as_python_3_9(self):
        for path in glob.glob(os.path.join(SCRIPTS, "**", "*.py"), recursive=True) + glob.glob(
                os.path.join(ROOT, "tools", "*.py")):
            with open(path, encoding="utf-8") as handle:
                ast.parse(handle.read(), path, feature_version=(3, 9))


class NpmClaude(unittest.TestCase):
    """npm on Windows puts claude.cmd on PATH, and a bare name reaches only an .exe: the package's claude.exe is started.
    The folder is a fake one; the launcher npm writes is not read."""

    def setUp(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        self.folder = os.path.realpath(folder)
        self.cmd = os.path.join(self.folder, "claude.cmd")
        self.exe = os.path.join(self.folder, *interpreter.NPM_CLAUDE)
        os.makedirs(os.path.dirname(self.exe))
        for path in (self.cmd, self.exe):
            open(path, "w", encoding="utf-8").close()

    def image(self, found, argv=("claude", "-p"), *named, windows=True):
        """Return agent_image where the search finds `found`."""
        with mock.patch.object(interpreter.shutil, "which", return_value=found):
            return interpreter.agent_image(list(argv), *named, windows=windows)

    def test_the_cmd_launcher_is_passed_by_for_the_packages_exe(self):
        self.assertEqual(self.image(self.cmd), self.exe)
        self.assertEqual(self.image(self.cmd[:-4] + ".CMD"), self.exe)

    def test_every_other_case_is_as_before(self):
        self.assertIsNone(self.image(self.cmd, windows=False))
        self.assertIsNone(self.image(None))
        self.assertIsNone(self.image(os.path.join(self.folder, "claude.exe")))  # a bare name reaches it
        self.assertIsNone(self.image(self.cmd, argv=("codex", "exec")))
        self.assertIsNone(self.image(self.cmd, argv=(self.cmd, "-p")))  # a path the person named stays
        os.remove(self.exe)
        self.assertIsNone(self.image(self.cmd))  # an older package: today's message

    def test_a_launcher_or_exe_of_the_project_is_not_started(self):
        self.assertIsNone(self.image(self.cmd, ("claude",), self.folder))
        with tempfile.TemporaryDirectory() as outside:
            launcher = os.path.join(outside, "claude.cmd")
            modules = os.path.join(outside, "node_modules")
            open(launcher, "w", encoding="utf-8").close()
            if not can_symlink():
                self.skipTest("this process cannot create symbolic links")
            os.symlink(os.path.join(self.folder, "node_modules"), modules, target_is_directory=True)
            self.assertIsNone(self.image(launcher, ("claude",), self.folder))  # the exe itself is the project's


if __name__ == "__main__":
    unittest.main()
