"""The gate's quick rules: the brief and the scope say what the loop-file and spec-first rules say."""
import os
import sys
import unittest
from unittest import mock

from helpers import SCRIPTS, write
from quick_walk import Walk, read

sys.path.insert(0, SCRIPTS)
import gate_readings  # noqa: E402
import gate_wrappers  # noqa: E402
import loop_gate  # noqa: E402,F401  (loads the judge the hook module reads)
import loop_gate_hook  # noqa: E402
from gate_shell import program_name  # noqa: E402


class WindowsScriptPath(unittest.TestCase):
    """A script named by its Windows path, quoted, with `push` after it, is read as one named by a POSIX path is."""

    def test_a_drive_path_is_literal_on_windows_and_nothing_else_is(self):
        def found(word, windows=True):
            with mock.patch.object(gate_readings, "WINDOWS", windows):
                return gate_wrappers.hidden(["python3", word, "check", "push"], program_name)

        for word in ("D:\\a\\plugin\\scripts\\loop_gate.py", "\\\\host\\share\\loop_gate.py"):
            self.assertIsNone(found(word), word)
            self.assertEqual(found(word, windows=False), ("unread", 1), word)
        for word in ("D:\\a\\$x\\loop_gate.py", "D:\\a\\`x`", "D:\\a b\\x.py", "a\\b.py", "gi\\t"):
            self.assertEqual(found(word), ("unread", 1), word)


class Gate(Walk):
    """The gate's quick rules: the brief and the scope say what the loop-file and spec-first rules say."""

    declared = "slug.py"

    def brief_files(self, spec):
        super().brief_files(spec)
        plan = read(spec, "plan.md")
        write(spec, "plan.md", plan.replace("slug.py", self.declared))

    def check(self, event="commit"):
        """Run the gate's check as the lead does; return (exit code, output)."""
        return self.shell(f"{self.gate_script()} check {event}")

    def test_a_declared_file_in_a_spec_kit_folder_is_accepted(self):
        self.declared = "slug.py, specs/001-login/spec.md"
        spec = self.approved()
        self.build(spec)
        write(self.repo, "specs/001-login/spec.md", "# Login\n")
        code, out = self.check()
        self.assertNotIn("loop files", out)
        self.assertEqual(code, 0, out)

    def test_an_undeclared_loop_file_is_still_refused_by_the_scope_rule(self):
        spec = self.approved()
        self.build(spec)
        write(self.repo, "specs/001-login/spec.md", "# Login\n")
        code, out = self.check()
        self.assertNotIn("specs/001-login/spec.md", out)  # untracked: the person's own
        self.assertEqual(code, 0, out)
        self.git("add", "specs/001-login/spec.md")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("specs/001-login/spec.md", out)
        self.assertNotIn("loop files", out)
        self.commit("[001] T01: beyond the brief")
        code, out = self.check("push")
        self.assertEqual(code, 1, out)
        self.assertIn("specs/001-login/spec.md", out)

    def test_a_push_to_main_through_a_quoted_windows_path_stays_refused(self):
        """Reading a quoted drive path as literal text must not let the program it names push."""
        self.build(self.approved())
        with mock.patch.dict(os.environ, self.env), mock.patch.object(gate_readings, "WINDOWS", True), \
                mock.patch.object(loop_gate_hook, "WINDOWS", True):
            self.assertEqual(loop_gate_hook.judge("git status", self.repo), [])  # the reading itself refuses nothing
            for command in ("'C:\\Program Files\\Git\\cmd\\git.exe' push origin main", '"C:\\x\\git" push --force',
                            "'C:\\x\\sh.exe' -c 'git push origin main'"):
                self.assertTrue(loop_gate_hook.judge(command, self.repo), command)

    def test_a_commit_before_the_approved_brief_is_still_refused(self):
        self.q("open", "slug", "--model-explore", "sonnet", "--model-write", "sonnet", "--model-review", "sonnet",
               "--model-lead", "sonnet")
        write(self.repo, "slug.py", "def slugify(text):\n    return '-'.join(text.split())\n")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("has not approved this brief", out)


if __name__ == "__main__":
    unittest.main()
