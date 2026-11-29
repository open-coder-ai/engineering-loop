"""Static scan of the scripts, guard checks, tools and guardrails for the kinds of Windows failure live run 3 found."""
import ast
import glob
import os
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS, run_script

REPO = os.path.dirname(os.path.dirname(os.path.dirname(SCRIPTS)))
SCANNED = (os.path.join(SCRIPTS, "*.py"), os.path.join(SCRIPTS, "guard_checks", "*.py"),
           os.path.join(REPO, "tools", "*.py"), os.path.join(REPO, "guardrails", "*.py"))
OWN_HANDLER = "rmtree with its own error handler"

TEXT_MODES = ("r", "w", "a", "x")
SUBPROCESS = {"run", "Popen", "check_output", "check_call", "call"}


def has_handler(node):
    """Say whether an rmtree call always passes onerror= or onexc=, also as a **{...} literal's key (a conditional
    key counts only when both of its arms are one of them)."""
    handlers = {"onerror", "onexc"}
    if any(word.arg in handlers for word in node.keywords):
        return True
    for word in node.keywords:
        if word.arg is None and isinstance(word.value, ast.Dict):
            for key in word.value.keys:
                arms = [key.body, key.orelse] if isinstance(key, ast.IfExp) else [key]
                if all(isinstance(arm, ast.Constant) and arm.value in handlers for arm in arms):
                    return True
    return False


def scan(source):
    """Return (line, kind) for each Windows hazard in a script's source."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        name, keywords = ast.unparse(node.func), {word.arg for word in node.keywords}
        if name in ("open", "io.open"):
            mode = next((word.value.value for word in node.keywords if word.arg == "mode"), None)
            if mode is None and len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                mode = node.args[1].value
            if "b" not in str(mode or "r") and "encoding" not in keywords:
                found.append((node.lineno, "open() of text without encoding="))
        if name.startswith("subprocess.") and name.split(".")[1] in SUBPROCESS:
            if keywords & {"text", "universal_newlines"} and not {"encoding", "errors"} <= keywords:
                found.append((node.lineno, "subprocess text mode without encoding= and errors="))
        if name in ("shutil.rmtree", "rmtree") or name.endswith(".rmtree") and name != "loop_paths.rmtree":
            handled = has_handler(node)
            found.append((node.lineno, OWN_HANDLER if handled else "rmtree not through loop_paths.rmtree"))
        if name in ("sys.stdin.read", "sys.stdin.readline", "sys.stdin.readlines") or (
                name in ("json.load", "json.loads") and node.args and ast.unparse(node.args[0]) == "sys.stdin"):
            found.append((node.lineno, "stdin read in the console's code page, not through loop_md.stdin_text"))
        if name in ("os.path.join", "ntpath.join"):
            for arg in node.args:
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and ("/" in arg.value or "\\" in arg.value):
                    found.append((node.lineno, "a path built with a hard-coded separator inside os.path.join"))
    return found


def scripts():
    """Return (name, path) for each Python file scanned, the name relative to the repo with / separators."""
    paths = sorted(path for pattern in SCANNED for path in glob.glob(pattern))
    return [(os.path.relpath(path, REPO).replace(os.sep, "/"), path) for path in paths]


def allowed(name, kind):
    """Say whether a hazard is allowed where it is: loop_paths.py is the rmtree, loop_md.py reads stdin, and a tool
    outside the plugin cannot import loop_paths, so its own rmtree error handler is enough."""
    base, plugin = os.path.basename(name), name.startswith("plugins/")
    return (base == "loop_paths.py" and "rmtree" in kind) or (base == "loop_md.py" and "stdin" in kind) \
        or (not plugin and kind == OWN_HANDLER)


def hazards():
    """Return 'file:line kind' for every hazard not allowed where it is."""
    found = []
    for name, path in scripts():
        with open(path, encoding="utf-8") as handle:
            found += [f"{name}:{line} {kind}" for line, kind in scan(handle.read()) if not allowed(name, kind)]
    return found


class Scan(unittest.TestCase):
    """The scanner sees each hazard, and the scripts hold none."""

    def test_the_scanner_finds_each_kind(self):
        bad = ("open('x')\nopen('x', 'w')\nopen(p, mode='a')\nsubprocess.run(a, text=True, encoding='utf-8')\n"
               "subprocess.Popen(a, universal_newlines=True)\nshutil.rmtree(p)\nrmtree(p)\nsys.stdin.read()\n"
               "json.load(sys.stdin)\nos.path.join(a, 'b/c')\n")
        self.assertEqual(len(scan(bad)), 10)
        self.assertEqual(scan("shutil.rmtree(p, onexc=retry)\nshutil.rmtree(p, onerror=retry)\n"
                              "shutil.rmtree(p, **{'onexc' if new else 'onerror': retry})\n"),
                         [(1, OWN_HANDLER), (2, OWN_HANDLER), (3, OWN_HANDLER)])
        self.assertEqual(scan("shutil.rmtree(p, **{'x' if new else 'onerror': retry})\nshutil.rmtree(p, **extra)\n"),
                         [(1, "rmtree not through loop_paths.rmtree"), (2, "rmtree not through loop_paths.rmtree")])
        good = ("open('x', encoding='utf-8')\nopen('x', 'rb')\nopen(p, mode='wb')\nsubprocess.run(a, text=True, "
                "encoding='utf-8', errors='replace')\nsubprocess.run(a)\nloop_paths.rmtree(p)\nstdin_text()\n"
                "os.path.join(a, 'b')\n")
        self.assertEqual(scan(good), [])

    def test_the_scripts_hold_no_hazard(self):
        self.assertEqual(hazards(), [])

    def test_the_scan_covers_every_script(self):
        self.assertGreater(len(scripts()), 15)

    def test_the_scan_covers_the_guard_checks_the_tools_and_the_guardrails(self):
        names = {name for name, _ in scripts()}
        for name in ("plugins/engineering-loop/scripts/guard_checks/secrets.py", "tools/build_packaging.py",
                     "guardrails/setup_guardrails.py"):
            self.assertIn(name, names)

    def test_an_own_rmtree_handler_is_enough_only_outside_the_plugin(self):
        self.assertTrue(allowed("tools/x.py", OWN_HANDLER))
        self.assertFalse(allowed("plugins/engineering-loop/scripts/x.py", OWN_HANDLER))
        self.assertFalse(allowed("tools/x.py", "rmtree not through loop_paths.rmtree"))


class StdinText(unittest.TestCase):
    """A script reads stdin as UTF-8 even where the console's code page is not."""

    ENV = {"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}

    def test_a_cp1252_stdin_reads_utf8_text_intact(self):
        code = "import loop_md\nprint(ascii(loop_md.stdin_text()))"
        done = subprocess.run([sys.executable, "-c", code], cwd=SCRIPTS, input="Ё → ok".encode("utf-8"),
                              capture_output=True, env={**os.environ, **self.ENV}, check=False)
        self.assertEqual(done.returncode, 0, done.stderr.decode("utf-8", "replace"))
        self.assertEqual(done.stdout.decode("ascii").strip(), "'\\u0401 \\u2192 ok'")

    def test_a_byte_order_mark_from_a_windows_pipe_is_dropped(self):
        code = "import loop_md\nprint(ascii(loop_md.stdin_text()))"
        done = subprocess.run([sys.executable, "-c", code], cwd=SCRIPTS, input=b"\xef\xbb\xbf{\"a\": 1}", capture_output=True,
                              env={**os.environ, **self.ENV}, check=False)
        self.assertEqual(done.stdout.decode("ascii").strip(), "'{\"a\": 1}'")

    def test_a_bad_byte_becomes_a_replacement_character(self):
        code = "import loop_md\nprint(ascii(loop_md.stdin_text()))"
        done = subprocess.run([sys.executable, "-c", code], cwd=SCRIPTS, input=b"a\xffb", capture_output=True,
                              env={**os.environ, **self.ENV}, check=False)
        self.assertEqual(done.stdout.decode("ascii").strip(), "'a\\ufffdb'")

    def test_a_script_that_reads_stdin_does_not_crash_on_a_character_cp1252_lacks(self):
        with tempfile.TemporaryDirectory() as folder:
            spec = os.path.join(folder, "001-export")
            code, out, err = run_script("collect_run_summary.py", "fingerprint", spec, "--task", "T01",
                                        stdin="FAIL Ё not ok\n", env=self.ENV)
            self.assertEqual((code, "recorded" in out), (0, True), out + err)
            code, out, _ = run_script("collect_run_summary.py", "fingerprint", spec, "--task", "T01",
                                      stdin="FAIL Ё not ok\n", env=self.ENV)
            self.assertEqual((code, "REPEATED" in out), (1, True), out)


if __name__ == "__main__":
    unittest.main()
