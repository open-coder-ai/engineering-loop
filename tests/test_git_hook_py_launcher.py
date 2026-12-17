"""The installed git hook runs the gate through the Windows `py -3` launcher when python3 and python are not there,
as the plugin's hook configs do (C-G2 G2-1). PATH holds only sh, git and a stand-in; the hook is run by sh."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, SH

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402

POSIX_ONLY = unittest.skipIf(os.name == "nt", "the git hook is a POSIX shell script")
RECORDER = ('#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$HOOK_CALLS"\ncase "$1" in -c) exit 0;; esac\n'
            'exit {code}\n')
PY_RECORDER = ('#!/bin/sh\n[ "$1" = -3 ] || exit 9\nprintf \'%s\\n\' "$*" >> "$HOOK_CALLS"\nshift\n'
               'case "$1" in -c) exit 0;; esac\nexit {code}\n')


def hook_text(gate):
    """Return the git hook the plugin writes, naming this gate path."""
    return loop_gate.HOOK_SCRIPT.replace("__MARK__", "# test").replace("__VERSION__", str(loop_gate.HOOK_VERSION)) \
        .replace("__GATE__", f'"{gate}"').replace("__ARGS__", "check")


@POSIX_ONLY
class PyLauncher(unittest.TestCase):
    """With only the py launcher on PATH the hook runs the gate as `py -3 gate`, and a loop branch still refuses
    where no interpreter works."""

    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.calls = os.path.join(self.folder, "calls")
        self.gate = os.path.join(self.folder, "gate.py")
        with open(self.gate, "w", encoding="utf-8") as handle:
            handle.write("")

    def run_hook(self, branch, interpreters):
        """Run the hook in a new repo on this branch with PATH of sh, git and these stand-ins; return (exit, err)."""
        repo = tempfile.mkdtemp(dir=self.folder)
        subprocess.run(["git", "init", "-q", repo], check=True)
        subprocess.run(["git", "-C", repo, "symbolic-ref", "HEAD", f"refs/heads/{branch}"], check=True)
        bin_folder = tempfile.mkdtemp(dir=self.folder)
        os.symlink(shutil.which("git"), os.path.join(bin_folder, "git"))
        os.symlink(SH, os.path.join(bin_folder, "sh"))
        for name, text in interpreters.items():
            path = os.path.join(bin_folder, name)
            with open(path, "w", encoding="utf-8", newline="") as handle:
                handle.write(text)
            os.chmod(path, 0o700)
        script = os.path.join(self.folder, "hook.sh")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write(hook_text(self.gate))
        env = {"PATH": bin_folder, "HOME": self.folder, "HOOK_CALLS": self.calls}
        done = subprocess.run([SH, script], cwd=repo, env=env, capture_output=True, text=True, check=False)
        return done.returncode, done.stderr

    def recorded(self):
        """Return the lines the stand-ins recorded."""
        if not os.path.exists(self.calls):
            return []
        with open(self.calls, encoding="utf-8") as handle:
            return handle.read().splitlines()

    def test_only_py_on_path_runs_the_gate_with_minus_3_on_a_loop_branch(self):
        for branch in ("loop/001-x", "project/big", "main"):
            with self.subTest(branch=branch):
                code, err = self.run_hook(branch, {"py": PY_RECORDER.format(code=0)})
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.recorded()[-1], f"-3 {self.gate} check")

    def test_the_gate_stopping_through_py_is_the_hooks_exit(self):
        code, _ = self.run_hook("loop/001-x", {"py": PY_RECORDER.format(code=1)})
        self.assertEqual(code, 1)

    def test_python3_and_python_come_first_and_get_no_minus_3(self):
        for name in ("python3", "python"):
            with self.subTest(name=name):
                code, err = self.run_hook("loop/001-x", {name: RECORDER.format(code=0), "py": PY_RECORDER.format(code=7)})
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.recorded()[-1], f"{self.gate} check")

    def test_a_py_that_cannot_run_python_3_is_not_used_and_a_loop_branch_refuses(self):
        broken = '#!/bin/sh\nexit 9\n'
        code, err = self.run_hook("loop/001-x", {"py": broken})
        self.assertEqual(code, 1)
        self.assertIn("no python on PATH", err)
        self.assertEqual(self.run_hook("main", {"py": broken}), (0, "engineering-loop: no python on PATH; "
                                                                  "the loop's git hook did not run\n"))


if __name__ == "__main__":
    unittest.main()
