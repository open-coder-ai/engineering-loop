"""The default install runs without the project add-on: on a copy of the plugin with those files deleted, the quick
path's main walks and the safety cases pass, and a repo that does have a project is refused, never let through."""
import ast
import concurrent.futures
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
# The walks run on the copy, side by side with the safety cases: a whole run from brief to pull request, its close,
# the locked red run and the approval. Every test_quick*.py takes over four minutes; the rest run on the full tree.
WALKS = ("test_quick_lead", "test_quick_lead_close", "test_quick_run", "test_quick_path")
SAID = "the project add-on of engineering-loop is not installed"


def add_on_files():
    with open(ADD_ON, encoding="utf-8") as handle:
        return json.load(handle)["files"]


COPY = {}


def setUpModule():
    """Copy the repo once and delete the add-on's files; every test reads that one copy."""
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    COPY["root"] = os.path.join(os.path.realpath(folder.name), "copy")
    ignore = shutil.ignore_patterns("__pycache__", ".git", "node_modules")
    shutil.copytree(ROOT, COPY["root"], ignore=ignore, symlinks=True)
    for name in add_on_files():
        os.remove(os.path.join(COPY["root"], PLUGIN, name))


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
            if stem in gone or stem.startswith("dry_run"):
                continue  # the dry run plays a whole project, so it is the add-on's to take later
            with open(path, encoding="utf-8") as handle:
                tree = ast.parse(handle.read())
            for node in tree.body:
                names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else \
                    [node.module] if isinstance(node, ast.ImportFrom) else []
                found += [f"{stem} imports {name}" for name in names if name in gone]
        self.assertEqual(found, [])


class WithoutTheAddOn(unittest.TestCase):
    """The copy with the add-on's files deleted."""

    def test_the_main_quick_walks_and_the_safety_cases_pass(self):
        tests = os.path.join(COPY["root"], "tests")
        jobs = [(("-m", "unittest", name), tests) for name in WALKS]
        jobs.append(((os.path.join("tools", "safety_cases.py"),), COPY["root"]))
        with concurrent.futures.ThreadPoolExecutor(len(jobs)) as pool:
            done = list(pool.map(lambda job: run(*job[0], cwd=job[1], stdin=""), jobs))
        for (words, _), result in zip(jobs, done):
            self.assertEqual(result.returncode, 0, f"{words}: {(result.stdout + result.stderr)[-4000:]}")
        with open(os.path.join(ROOT, "evals", "safety", "results.json"), encoding="utf-8") as handle:
            counts = json.load(handle)["counts"]
        self.assertIn(" · ".join(f"{word}: {count}" for word, count in counts.items()), done[-1].stdout)


class ARepoWithAProject(RepoCase):
    """A repo that has a project, judged by the copy without the add-on."""

    def setUp(self):
        super().setUp()
        specs, project = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        write(project, "project/approval.json", "{}")
        self.env = {"ENGINEERING_LOOP_HOME": home.name, "ENGINEERING_LOOP_SPECS": specs,
                    "ENGINEERING_LOOP_ITEM_SESSION": ""}
        self.scripts = os.path.join(COPY["root"], PLUGIN, "scripts")
        self.gate = os.path.join(self.scripts, "loop_gate.py")
        self.project = project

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


    def test_a_command_line_script_says_the_sentence_and_exits_2(self):
        for words in (("check_tests_locked.py", "project-add", os.path.join(self.project, "001-x")),
                      ("check_tests_locked.py", "project-sync", os.path.join(self.project, "project")),
                      ("check_backlog.py", "check", os.path.join(self.project, "project"))):
            done = run(os.path.join(self.scripts, words[0]), *words[1:], cwd=self.repo, env=self.env)
            self.assertEqual(done.returncode, 2, f"{words}: {done.stdout}{done.stderr}")
            self.assertIn(SAID, done.stderr, words)
            self.assertNotIn("Traceback", done.stderr, words)


if __name__ == "__main__":
    unittest.main()
