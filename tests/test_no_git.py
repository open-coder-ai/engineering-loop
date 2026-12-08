"""A script that needs git, run where no git binary is on PATH, ends with one line naming git and exit 2, no traceback."""
import json
import os
import shutil
import tempfile
import unittest

from helpers import run_script, write

NO_GIT = "git is not installed or not on PATH"
CASES = (
    ("loop_paths.py", ("show",)),
    ("collect_run_summary.py", ("progress", "feat", "--stage", "spec")),
    ("check_coverage.py", ("feat",)),
    ("merge_policy.py", ("--repo", ".")),
    ("loop_features.py", ("list",)),
    ("loop_git.py", ("status", ".")),
)


@unittest.skipUnless(os.name == "posix", "the PATH without git is a folder of symlinks")
class NoGitOnPath(unittest.TestCase):
    """A plain folder, and a PATH holding every program of the system's bin folders except git and gh."""

    @classmethod
    def setUpClass(cls):
        """Build the PATH once: symlinks to every executable of the bin folders but git* and gh."""
        cls.outer = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.outer.cleanup)
        cls.bin = os.path.join(cls.outer.name, "nogit-bin")
        os.mkdir(cls.bin)
        for folder in ("/usr/local/bin", "/usr/bin", "/bin"):
            for name in os.listdir(folder) if os.path.isdir(folder) else ():
                link = os.path.join(cls.bin, name)
                if name != "gh" and not name.startswith("git") and not os.path.lexists(link):
                    os.symlink(os.path.join(folder, name), link)
        cls.proj = os.path.join(cls.outer.name, "proj")
        write(cls.proj, "app.py", "x = 1\n")
        write(cls.proj, "feat/spec.md", "# spec\n")
        write(cls.proj, "feat/plan.md", "# plan\n")

    def test_the_path_really_has_no_git(self):
        """The fixture itself: git and gh are not found on the PATH the cases run with."""
        self.assertIsNone(shutil.which("git", path=self.bin))
        self.assertIsNone(shutil.which("gh", path=self.bin))

    def test_each_script_refuses_with_one_line_and_exit_2(self):
        """A missing git is a refusal (exit 2, one line naming git), never a FileNotFoundError traceback."""
        for script, args in CASES:
            with self.subTest(script=script):
                code, out, err = run_script(script, *args, cwd=self.proj, env={"PATH": self.bin}, stdin="")
                self.assertEqual(code, 2, (out, err))
                self.assertNotIn("Traceback", err)
                lines = [line for line in err.splitlines() if line.strip()]
                self.assertEqual(len(lines), 1, err)
                self.assertIn(NO_GIT, lines[0])

    def test_the_gate_hook_in_a_plain_folder_answers_as_it_did_with_git_gone(self):
        """A missing git must not turn the hook's answer into exit 2: Bash is allowed, an Edit is denied in JSON."""
        for tool, given in (("Bash", {"command": "ls"}),
                            ("Edit", {"file_path": os.path.join(self.proj, "app.py"), "old_string": "x", "new_string": "y"})):
            with self.subTest(tool=tool):
                event = json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": given,
                                    "cwd": self.proj, "session_id": "s"})
                code, out, err = run_script("loop_gate.py", "hook", cwd=self.proj, env={"PATH": self.bin}, stdin=event)
                self.assertEqual(code, 0, (out, err))
                self.assertNotIn("Traceback", err)
                self.assertEqual("deny" in out, tool == "Edit", out)


if __name__ == "__main__":
    unittest.main()
