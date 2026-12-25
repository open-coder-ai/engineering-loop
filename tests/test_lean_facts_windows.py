"""Git Bash found from wherever git is, and a lint nobody ran is said as not run: in the facts, the end, the steps."""
import os
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS  # noqa: F401  (hermetic environment first)
from lean_samples import Project, write
from lean_walk import next_line
from test_lean_walk import BUG, COMMIT, Walking

import lean_end
import lean_end_facts
import suite_clone

LINT = """python3 -c "import sys; sys.exit('shout' in open('app.py').read())\""""
NO_SHELL = "needs bash and none was found"
MISSING = "no-such-lint-tool"
NOT_RUN = f"The lint check was not run: `{MISSING}`: exit 127: the command was not found or could not run."


class GitBash(unittest.TestCase):
    """shell() on Windows, over made folders: git.exe is found in several places of one installation."""

    def made(self, *files):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = os.path.realpath(folder.name)
        write(root, {name: "" for name in files})
        return root

    def shell(self, root, git):
        with mock.patch.object(suite_clone.os, "name", "nt"), \
                mock.patch.object(suite_clone.shutil, "which", return_value=os.path.join(root, *git.split("/"))):
            found = suite_clone.shell({"PATH": "x"})
        return found and os.path.relpath(found, root).replace("\\", "/")

    def test_bash_is_found_from_every_folder_git_is_put_on_path_in(self):
        for git in ("Git/cmd/git.exe", "Git/bin/git.exe", "Git/mingw64/bin/git.exe",
                    "Git/mingw64/libexec/git-core/git.exe"):
            with self.subTest(git=git):
                root = self.made(git, "Git/bin/bash.exe", "Git/usr/bin/bash.exe")
                self.assertEqual(self.shell(root, git), "Git/bin/bash.exe")
        root = self.made("Git/usr/bin/git.exe", "Git/usr/bin/bash.exe", "Git/bin/bash.exe")
        self.assertEqual(self.shell(root, "Git/usr/bin/git.exe"), "Git/usr/bin/bash.exe")

    def test_no_bash_in_the_installation_is_none_and_the_search_stays_near_git(self):
        root = self.made("Git/mingw64/bin/git.exe", "bin/unrelated", "a/b/c/d/cmd/git.exe", "a/bin/bash.exe")
        self.assertIsNone(self.shell(root, "Git/mingw64/bin/git.exe"))
        self.assertIsNone(self.shell(root, "a/b/c/d/cmd/git.exe"))


class NotRunInTheFacts(unittest.TestCase):
    def test_a_lint_that_needs_a_shell_there_is_none_of_is_not_run_and_says_why(self):
        project = Project(self, lint=LINT)
        with mock.patch.object(suite_clone, "shell", return_value=None):
            facts = project.take()
        lint = facts["lint"]
        self.assertEqual((lint["state"], lint["unrun"]), ("not-run", True), lint)
        self.assertIn(NO_SHELL, lint["why"])
        self.assertEqual(lint["why"].count("sys.exit"), 1, "the command is said once, so the reason is not cut off")
        self.assertIn(f"- The lint check was not run. `{LINT}`: could not run", "\n".join(lean_end.change_lines(facts)))
        self.assertIn("The lint check was not run", lean_end.headline(facts))
        self.assertIn(NO_SHELL, lean_end_facts.unrun_words(facts))

    def test_no_lint_command_is_not_called_a_lint_that_failed_to_run(self):
        facts = Project(self).take()
        self.assertEqual(lean_end_facts.unrun_words(facts), "")
        self.assertNotIn("lint", lean_end.headline(facts))


class NotRunInTheWalk(Walking):
    def test_the_commit_step_and_the_end_say_the_lint_was_not_run(self):
        path = os.path.join(self.project, "engineering-loop.md")
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
        lint = text[text.index("- Lint"):text.index("- Merge")]
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text.replace(lint, f"- Lint / format / type check: `{MISSING}`\n"))
        out = self.to_build()
        self.build(out, code=BUG)
        out = self.read_step(self.step(next_line(out)))
        self.assertIn(f"{COMMIT}. {NOT_RUN} Run the line", out, self.record().get("facts", {}).get("lint"))
        self.assertIn("The lint check was not run", self.finish(out).split("Each point")[0])


if __name__ == "__main__":
    unittest.main()
