"""Tests project_rules.find on real repositories: what it reads, what it drops and what it never runs."""
import json
import os
import subprocess
import sys
import tempfile
import unittest

import helpers  # noqa: F401  (sets the suite's own HOME and git config)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(ROOT, "plugins", "engineering-loop", "scripts")
sys.path.insert(0, SCRIPTS)
import project_rules  # noqa: E402


def git(repo, *args):
    """Run git in a fixture repository."""
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True)


def write(repo, name, text):
    """Write one file of a fixture."""
    path = os.path.join(repo, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


class Repo(unittest.TestCase):
    """A fixture repository on main."""

    def make(self, files, branch="main"):
        folder = tempfile.mkdtemp(prefix="el-rules-")
        self.addCleanup(helpers.shutil.rmtree, folder, True)
        git(folder, "init", "-q", "-b", branch)
        for name, text in files.items():
            write(folder, name, text)
        git(folder, "add", "-A")
        git(folder, "commit", "-q", "--allow-empty", "-m", "fixture")
        return folder

    def found(self, files):
        return [(item["kind"], item["file"], item["line"], item["names"]) for item in project_rules.find(self.make(files))]


class Finding(Repo):
    """What find returns."""

    def test_the_five_kinds_and_the_note_with_what_each_names(self):
        rules = ("# Rules\n\nNever push to main.\nDo not edit `docs/api.md`.\nNo new dependencies.\n"
                 "Sign off your commits.\nNever force-push.\nTests must not read `src/a.py`.\n")
        files = {"AGENTS.md": rules, "docs/api.md": "x", "src/a.py": "x", "pyproject.toml": "[project]\n"}
        self.assertEqual(self.found(files), [
            ("push", "AGENTS.md", 3, ["main"]), ("path", "AGENTS.md", 4, ["docs/api.md"]),
            ("deps", "AGENTS.md", 5, ["pyproject.toml"]), ("signoff", "AGENTS.md", 6, []),
            ("force", "AGENTS.md", 7, []), ("note", "AGENTS.md", 8, ["src/a.py"])])

    def test_the_github_contributing_file_is_read_and_others_are_not(self):
        files = {".github/CONTRIBUTING.md": "Never force-push.\n", "docs/RULES.md": "Never push to main.\n"}
        self.assertEqual(self.found(files), [("force", ".github/CONTRIBUTING.md", 1, [])])

    def test_no_rule_file_and_no_rule_of_a_kind_say_nothing(self):
        self.assertEqual(self.found({"main.py": "x"}), [])
        self.assertEqual(self.found({"README.md": "# Tool\n\nRun it with `python3 main.py`.\n"}), [])

    def test_a_path_must_exist_and_is_named_exactly(self):
        files = {"README.md": "Do not edit `docs/api.md`.\nDo not edit `gone.md`.\n", "docs/api.md": "x",
                 "docs/api-notes.md": "x"}
        self.assertEqual(self.found(files), [("path", "README.md", 1, ["docs/api.md"])])

    def test_a_generated_file_keeps_its_sentence_for_the_reader(self):
        files = {"README.md": "Do not edit `out.json` by hand; run `make out`.\n", "out.json": "{}"}
        self.assertEqual(self.found(files), [("path", "README.md", 1, ["out.json"])])

    def test_two_files_that_say_the_opposite_say_nothing(self):
        for rule, other in (("Never push to main.", "You may push directly to main."),
                            ("Never force-push.", "Use `git push --force-with-lease` on your branch."),
                            ("Sign off your commits.", "A sign-off is not required."),
                            ("No new dependencies.", "New dependencies are welcome."),
                            ("Do not edit `a.txt`.", "Edit `a.txt` to add a name.")):
            with self.subTest(rule=rule):
                self.assertEqual(self.found({"README.md": rule, "CONTRIBUTING.md": other, "a.txt": "x"}), [])

    def test_the_default_branch_is_read_not_the_work_in_progress(self):
        folder = self.make({"README.md": "Never force-push.\n"})
        git(folder, "checkout", "-q", "-b", "work")
        write(folder, "README.md", "Force-push all you like.\n")
        git(folder, "commit", "-q", "-a", "-m", "drop the rule")
        write(folder, "AGENTS.md", "Never push to main.\n")
        self.assertEqual([item["kind"] for item in project_rules.find(folder)], ["force"])

    def test_a_folder_that_is_no_repository_or_has_no_commit_says_nothing(self):
        folder = tempfile.mkdtemp(prefix="el-rules-")
        self.addCleanup(helpers.shutil.rmtree, folder, True)
        write(folder, "README.md", "Never force-push.\n")
        self.assertEqual(project_rules.find(folder), [])
        git(folder, "init", "-q")
        self.assertEqual(project_rules.find(folder), [])

    def test_the_command_line_prints_json(self):
        folder = self.make({"README.md": "Never force-push.\n"})
        done = subprocess.run([sys.executable, os.path.join(SCRIPTS, "project_rules.py"), "show", "--repo", folder,
                               "--json"], capture_output=True, check=True, text=True, encoding="utf-8")
        self.assertEqual(json.loads(done.stdout)[0]["sentence"], "Do not force-push.")


class AStrangersRepository(Repo):
    """Rule files are data: bounded, never followed out of the repository, nothing of the repository run."""

    def test_an_oversized_file_is_not_read(self):
        self.assertEqual(self.found({"README.md": "Never force-push.\n" + "x\n" * 200000}), [])

    def test_a_symlinked_rule_file_is_not_read(self):
        folder = self.make({"main.py": "x"})
        outside = os.path.join(os.path.dirname(folder), os.path.basename(folder) + "-outside.md")
        with open(outside, "w", encoding="utf-8") as handle:
            handle.write("Never force-push.\n")
        self.addCleanup(os.remove, outside)
        try:
            os.symlink(outside, os.path.join(folder, "README.md"))
        except OSError:
            self.skipTest("this system makes no symlinks")
        git(folder, "add", "-A")
        git(folder, "commit", "-q", "-m", "link")
        self.assertEqual(project_rules.find(folder), [])

    def test_a_sentence_with_control_characters_is_dropped(self):
        for text in ("Tests must never read `a.txt` \x1b[2J.\n", "Never force-push\u202e.\n"):
            with self.subTest(text=text):
                self.assertEqual(self.found({"README.md": text, "a.txt": "x"}), [])

    def test_no_program_the_repository_names_is_started(self):
        folder = self.make({"README.md": "Never force-push.\n", ".gitattributes": "*.md diff=x filter=x\n"})
        mark = os.path.join(folder, "ran")
        command = f"{sys.executable} -c \"open({mark!r}, 'w')\"".replace("\\", "/")
        for key in ("core.fsmonitor", "core.pager", "diff.x.textconv", "filter.x.smudge", "filter.x.process"):
            git(folder, "config", key, command)
        self.assertEqual(len(project_rules.find(folder)), 1)
        self.assertFalse(os.path.exists(mark))


if __name__ == "__main__":
    unittest.main()
