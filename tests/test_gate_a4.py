"""Tests for the gate findings of audit A4: folder writes to state files, loop-file names, Windows readings, hooks."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from helpers import write
from test_state_integrity import MARKER, StateGateBase

import loop_gate  # noqa: E402

POSIX_HOOK = unittest.skipIf(os.name == "nt", "the hook is a POSIX sh script and this test builds a POSIX-only PATH "
                                                "(/usr/bin:/bin, a #!/bin/sh stand-in, a symlink); git for Windows runs it under its own sh")


class FolderWrites(StateGateBase):
    """A copy, move, link or install into a folder, and a removal of a folder, reach the state files inside it."""

    def outside(self):
        """Return a folder outside both repos holding files named like the state files."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        for name in ("status.json", "tests-lock.json", "approval.json", "engineering-loop.md", ".production-key"):
            write(folder, name, "{}\n")
        write(folder, "project/status.json", "{}\n")
        return folder

    def test_a_copy_move_link_or_install_into_the_project_folder_is_refused(self):
        w, inner, project = self.outside(), self.inner, self.folder
        for command in (f"cp {w}/status.json {inner}/", f"cp {w}/status.json {inner}", f"mv {w}/status.json {inner}/",
                        f"cp -t {inner} {w}/tests-lock.json", f"cp -t {inner} {w}/approval.json",
                        f"cp --target-directory={inner} {w}/status.json", f"mv -t {inner} {w}/status.json",
                        f"install -t {inner} {w}/status.json", f"cp -r {w}/project {inner}/..",
                        f"rsync -a {w}/ {inner}/", f"ln -s {w}/status.json {inner}",
                        f"cp {w}/engineering-loop.md {project}/", f"cp -t {project} {w}/.production-key"):
            with self.subTest(command=command):
                self.assertTrue(self.refusals(command), command)

    def test_removing_or_moving_a_folder_that_holds_a_state_file_is_refused(self):
        for command in (f"rm -rf {self.inner}", f"mv {self.inner} {tempfile.gettempdir()}/gone", f"rm -rf {self.folder}",
                        f"rm -r {self.spec}"):
            with self.subTest(command=command):
                self.assertTrue(self.state_refused(command) or self.refusals(command), command)

    def test_ordinary_folder_work_stays_silent(self):
        w = self.outside()
        os.remove(os.path.join(w, "status.json"))
        work = os.path.join(self.repo, "build")
        os.makedirs(work, exist_ok=True)
        for command in (f"cp {w}/approval.json {work}/", f"rm -rf {work}", f"mv {work} {self.repo}/out",
                        f"cp -r {w}/project {work}", f"rsync -a {w}/ {work}/", f"cp -t {work} {w}/tests-lock.json"):
            with self.subTest(command=command):
                self.assertEqual(self.refusals(command), [], command)


class EveryWordCounts(StateGateBase):
    """Each word of cp, mv, ln, install, rsync and rm counts: option values, combined flags, globs, rsync's options."""

    def outside(self):
        """Return a folder outside both repos with files named like state files, an empty folder and a y/ folder."""
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder, True)
        for name in ("approval.json", "status.json", "y/item.json", "x/status.json", "empty/.keep", "y/a.txt"):
            write(folder, name, "{}\n")
        return folder

    def test_target_options_in_any_spelling_are_read(self):
        w, inner, spec = self.outside(), self.inner, self.spec
        for command in (f"cp -vt {inner} {w}/approval.json", f"mv -ft {spec} {w}/y/item.json",
                        f"ln -sft {inner} {w}/status.json", f"install -Dt {inner} {w}/status.json",
                        f"cp -rt {inner} {w}/x", f"cp --target={inner} {w}/status.json",
                        f"cp --targ {inner} {w}/status.json", f"cp -rT {w}/x {inner}"):
            with self.subTest(command=command):
                self.assertTrue(self.state_refused(command), command)

    def test_rsync_options_and_globs_are_read(self):
        w, inner, spec = self.outside(), self.inner, self.spec
        for command in (f"rsync -t {w}/status.json {inner}/", f"rsync -tr {w}/x/ {inner}/", f"rsync -at {w}/x/ {inner}/",
                        f"rsync -a --delete {w}/empty/ {inner}/", f"rsync -a --remove-source-files {inner}/ {w}/out/",
                        f"cp -a {w}/y/* {spec}/", f"cp {w}/sta* {inner}/", f"rm -rf {self.folder}/proj*",
                        f"rm -f {inner}/*"):
            with self.subTest(command=command):
                self.assertTrue(self.state_refused(command), command)

    def test_a_large_git_folder_does_not_hide_the_run(self):
        objects = os.path.join(self.specs, ".git", "objects", "zz")
        os.makedirs(objects, exist_ok=True)
        for index in range(5001):
            open(os.path.join(objects, f"f{index}"), "w").close()
        for command in (f"rm -rf {self.specs}", f"mv {self.specs} {tempfile.gettempdir()}/moved-specs"):
            with self.subTest(command=command):
                self.assertTrue(self.state_refused(command), command)

    def test_seven_ordinary_folder_forms_stay_silent(self):
        for name in ("build/a.o", "node_modules/x/index.js", "src/main.py"):
            write(self.repo, name, "x\n")
        out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, out, True)
        for command in ("rm -rf build/", "rm -rf node_modules", "cp -r src build/src2", "mv build out-build",
                        "rsync -a src/ build/", "cp -rt build src", f"cp -a . {out}/x"):
            with self.subTest(command=command):
                self.assertEqual(self.refusals(command), [], command)


class LoopFileNames(unittest.TestCase):
    """The loop's own files are refused in the production repo under their current names, in any letter case."""

    def test_current_and_case_folded_names_are_loop_files(self):
        for name in ("engineering-loop.md", ".engineering-loop.md", "Engineering-Loop.md.", "001-export/spec.md",
                     "001-export/plan.md", "001-export/verify.md", "tests-lock.json", "run-summary.md",
                     "project/approval.json", "docs/specs/001-export/spec.md", "SPECS/001-export/SPEC.MD",
                     "Specs/001-x/Spec.md", ".run/progress.md", ".production-key", "specs/001-a/.run/x"):
            with self.subTest(name=name):
                self.assertTrue(loop_gate.rule_no_loop_files([name]), name)

    def test_a_projects_own_documents_are_not_loop_files(self):
        for name in ("docs/plan.md", "plan.md", "spec.md", "src/status.json", "docs/verify.md", "project/readme.md",
                     "docs/adr/0001-use-x.md", "status.md", "docs/adr/0001-use-postgres/plan.md", "lessons/01-intro/spec.md",
                     "course/03-loops/plan.md", "content/2024-11-28-launch/spec.md", "examples/02-basic/verify.md",
                     "db/migrations/001-init/item.json", "src/project/status.json", "web/public/project/status.md",
                     "ops/run-summary.md", "tools/.run/progress.md", "node_modules/x/tests-lock.json"):
            with self.subTest(name=name):
                self.assertEqual(loop_gate.rule_no_loop_files([name]), [], name)


class WindowsReadings(StateGateBase):
    """On Windows a command is judged as the gate reads it and as Git Bash runs it; either refusal stands."""

    def judged(self, command, env=None):
        """Return the gate's findings with the Windows reading switched on, in this process."""
        loop_gate.known.cache_clear()
        with mock.patch.dict(os.environ, {**self.env, **(env or {})}), mock.patch.object(loop_gate, "WINDOWS", True):
            return loop_gate.judge(command, self.repo)

    def test_a_backslash_git_bash_drops_does_not_hide_a_refused_command(self):
        status = os.path.relpath(os.path.join(self.inner, "status.json"), self.repo)
        head, _ = status.replace(os.sep, "/").rsplit("status", 1)  # only the backslashes the commands name
        for command, says in ((r"rm .git/hoo\ks/pre-commit", "git hooks"),
                              (r"git -c core.hooks\Path=/dev/null commit -m x", "skips git hooks"),
                              (f"echo x > {head}sta\\tus.json", MARKER),
                              (f"echo x > {head}appro\\val.json", MARKER)):
            with self.subTest(command=command):
                found = self.judged(command)
                self.assertTrue(any(says in item for item in found), command)
                self.assertEqual(len(found), len(set(found)), found)

    def test_a_windows_path_kept_whole_is_still_read(self):
        self.assertEqual(self.judged(r"type C:\Users\a\notes.txt"), [])

    def test_home_is_judged_as_python_and_as_git_bash_read_it(self):
        elsewhere = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, elsewhere, True)
        home = os.path.dirname(self.folder)

        def windows_home(path):
            """Expand ~ as Python on Windows does: from USERPROFILE, not HOME."""
            return os.environ["USERPROFILE"] + path[1:] if path.startswith("~") else path

        name = os.path.basename(self.folder)
        with mock.patch("os.path.expanduser", windows_home):
            found = self.judged(f"echo x > ~/{name}/project/status.json", {"HOME": home, "USERPROFILE": elsewhere})
        self.assertTrue(any(MARKER in item for item in found), found)


@POSIX_HOOK
class GitHookPython(unittest.TestCase):
    """The git hook runs the first python that starts, not the first name on PATH."""

    def test_a_python3_that_does_not_start_is_skipped(self):
        tools = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tools, True)
        write(tools, "python3", "#!/bin/sh\necho 'Python was not found' >&2\nexit 9\n")
        os.chmod(os.path.join(tools, "python3"), 0o755)
        os.symlink(sys.executable, os.path.join(tools, "python"))
        gate = write(tools, "gate.py", "import sys\nprint('gate ran', sys.argv[1:])\nsys.exit(3)\n")
        script = loop_gate.HOOK_SCRIPT.replace("__MARK__", "# test").replace("__GATE__", gate).replace(
            "__ARGS__", "check")
        path = write(tools, "hook.sh", script)
        done = subprocess.run(["sh", path], capture_output=True, text=True,
                              env={**os.environ, "PATH": tools + os.pathsep + "/usr/bin:/bin"})
        self.assertEqual(done.returncode, 3, done.stderr)
        self.assertIn("gate ran", done.stderr)


if __name__ == "__main__":
    unittest.main()
