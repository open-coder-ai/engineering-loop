"""The default install runs without the project add-on: on a copy of the plugin with those files deleted, the quick
path's tests and the safety cases pass, and a repo that does have a project is refused, never let through."""
import ast
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from helpers import RepoCase, write

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADD_ON = os.path.join(ROOT, "tests", "project_addon_files.json")
PLUGIN = os.path.join("plugins", "engineering-loop")
QUICK = sorted(os.path.basename(path)[:-3] for path in glob.glob(os.path.join(ROOT, "tests", "test_quick*.py")))
SAID = "the project add-on of engineering-loop is not installed"


def add_on_files():
    with open(ADD_ON, encoding="utf-8") as handle:
        return json.load(handle)["files"]


def install_without_it(test):
    """Copy the repo's plugin, tests, tools and cases, then delete the add-on's files; return the copy's folder."""
    folder = tempfile.TemporaryDirectory()
    test.addCleanup(folder.cleanup)
    copy = os.path.join(os.path.realpath(folder.name), "copy")
    ignore = shutil.ignore_patterns("__pycache__", ".git", "node_modules")
    shutil.copytree(ROOT, copy, ignore=ignore, symlinks=True)
    for name in add_on_files():
        os.remove(os.path.join(copy, PLUGIN, name))
    return copy


def run(*words, cwd, env=None, stdin=None):
    return subprocess.run([sys.executable, *words], cwd=cwd, env={**os.environ, **(env or {})}, input=stdin,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", check=False, timeout=900)


class Listed(unittest.TestCase):
    def test_every_listed_file_is_in_the_plugin(self):
        missing = [name for name in add_on_files() if not os.path.isfile(os.path.join(ROOT, PLUGIN, name))]
        self.assertEqual(missing, [])

    def test_every_file_of_the_project_branch_rule_and_the_final_record_is_listed(self):
        scripts = os.path.join(ROOT, PLUGIN, "scripts")
        found = [os.path.basename(path) for pattern in ("gate_project*", "project_verify*")
                 for path in glob.glob(os.path.join(scripts, pattern))]
        self.assertEqual(sorted({f"scripts/{name}" for name in found} - set(add_on_files())), [])


class NoKeptFileNeedsOne(unittest.TestCase):
    def test_no_other_script_imports_an_add_on_file_when_it_is_loaded(self):
        gone = {os.path.basename(name)[:-3] for name in add_on_files() if name.endswith(".py")}
        found = []
        for path in glob.glob(os.path.join(ROOT, PLUGIN, "scripts", "**", "*.py"), recursive=True):
            stem = os.path.basename(path)[:-3]
            if stem in gone or stem.startswith(("project_", "folder_", "dry_run")):
                continue  # the project driver and the folder store, not part of this list yet, and the dry run
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read())
            for node in tree.body:
                names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else \
                    [node.module] if isinstance(node, ast.ImportFrom) else []
                found += [f"{stem} imports {name}" for name in names if name in gone]
        self.assertEqual(found, [])


class WithoutTheAddOn(unittest.TestCase):
    """The copy with the add-on's files deleted."""

    def test_the_quick_path_tests_pass(self):
        copy = install_without_it(self)
        done = run("-m", "unittest", *QUICK, cwd=os.path.join(copy, "tests"))
        self.assertEqual(done.returncode, 0, done.stderr[-4000:])

    def test_the_safety_cases_give_the_recorded_answers(self):
        copy = install_without_it(self)
        done = run(os.path.join("tools", "safety_cases.py"), cwd=copy)
        self.assertEqual(done.returncode, 0, (done.stdout + done.stderr)[-4000:])
        with open(os.path.join(ROOT, "evals", "safety", "results.json"), encoding="utf-8") as handle:
            counts = json.load(handle)["counts"]
        said = " · ".join(f"{word}: {count}" for word, count in counts.items())
        self.assertIn(said, done.stdout)


class ARepoWithAProject(RepoCase):
    """A repo that has a project, judged by the copy without the add-on."""

    def setUp(self):
        super().setUp()
        self.copy = install_without_it(self)
        specs, project = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        write(project, "project/approval.json", "{}")
        self.env = {"ENGINEERING_LOOP_HOME": home.name, "ENGINEERING_LOOP_SPECS": specs,
                    "ENGINEERING_LOOP_ITEM_SESSION": ""}
        self.gate = os.path.join(self.copy, PLUGIN, "scripts", "loop_gate.py")

    def said(self, tool, **given):
        payload = {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": given, "cwd": self.repo,
                   "session_id": "s"}
        done = run(self.gate, "hook", cwd=self.repo, env=self.env, stdin=json.dumps(payload))
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)["permissionDecisionReason"] if done.stdout.strip() else ""

    def test_every_call_the_add_on_judges_is_refused_with_one_sentence(self):
        for command in ("git push origin project/x", "git status", "gh pr merge 1 --merge", "git checkout project/x",
                        "git update-ref refs/heads/project/x HEAD"):
            said = self.said("Bash", command=command)
            self.assertIn(SAID, said, command)
            self.assertEqual(len(said.strip().splitlines()), 1, said)
        said = self.said("Write", file_path=os.path.join(self.repo, ".git", "refs", "heads", "project", "x"),
                         content="0" * 40)
        self.assertIn(SAID, said)

    def test_the_final_pull_request_check_is_refused_not_passed(self):
        self.git("checkout", "-q", "-b", "project/x")
        done = run(self.gate, "check", "pr", "--base", "main", cwd=self.repo, env=self.env)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn(SAID, done.stderr)


if __name__ == "__main__":
    unittest.main()
