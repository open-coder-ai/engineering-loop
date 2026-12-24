"""Tests which tool calls project_rules_act_* holds against a written rule, and which it lets pass in silence."""
import os
import sys
import tempfile
import unittest

import helpers

sys.path.insert(0, helpers.SCRIPTS)
import project_rules  # noqa: E402
import project_rules_act as act  # noqa: E402

PUSH = "Never push to main.\n"
FORCE = "Never force-push.\n"
SIGN = "Sign off your commits.\n"
PATHS = "Do not edit `docs/api.md`.\n"
DEPS = "No new dependencies.\n"


def git(repo, *args):
    """Run git in a fixture repository."""
    import subprocess
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True)


class Fixture(unittest.TestCase):
    """A repository on main with a remote-tracking ref for origin."""

    def make(self, files, branch="main"):
        folder = os.path.realpath(tempfile.mkdtemp(prefix="el-act-"))
        self.addCleanup(helpers.rmtree, folder)
        git(folder, "init", "-q", "-b", branch)
        for name, text in files.items():
            helpers.write(folder, name, text)
        git(folder, "add", "-A")
        git(folder, "commit", "-q", "--allow-empty", "-m", "fixture")
        git(folder, "remote", "add", "origin", "https://example.com/o/r.git")
        git(folder, "update-ref", "refs/remotes/origin/main", "HEAD")
        return folder

    def kinds(self, repo, command, cwd=None):
        return [(one["rule"]["kind"], one["decision"]) for one in act.bash(command, cwd or repo, project_rules.find)]

    def asks(self, repo, commands, expected):
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(self.kinds(repo, command), expected)


class Push(Fixture):
    """A push onto the default branch."""

    def test_the_same_push_written_many_ways_is_asked(self):
        repo = self.make({"README.md": PUSH})
        outside = os.path.dirname(repo)
        ask = [("push", "ask")]
        self.asks(repo, [
            "git push origin main", "git push", "git push origin HEAD", "git push origin HEAD:main",
            "git push origin HEAD:refs/heads/main", "git push -u origin main", "git add -A && git push origin main",
            "timeout 30 git push origin main", "env A=1 git push origin main", "bash -c 'git push origin main'",
            "git push origin \"$(git branch --show-current)\"", "git -c push.default=current push",
        ], ask)
        self.assertEqual(self.kinds(repo, f"git -C {helpers.bashed(repo)} push origin main", outside), ask)
        self.assertEqual(self.kinds(repo, f"cd {helpers.bashed(repo)} && git push", outside), ask)

    def test_a_bare_push_follows_the_upstream_only_where_git_would(self):
        repo = self.make({"README.md": PUSH})
        git(repo, "checkout", "-q", "-b", "work")
        git(repo, "config", "branch.work.remote", "origin")
        git(repo, "config", "branch.work.merge", "refs/heads/main")
        self.assertEqual(self.kinds(repo, "git push"), [])  # push.default simple: git refuses the two names
        git(repo, "config", "push.default", "upstream")
        self.assertEqual(self.kinds(repo, "git push"), [("push", "ask")])

    def test_what_does_not_reach_the_default_branch_is_silent(self):
        repo = self.make({"README.md": PUSH})
        git(repo, "checkout", "-q", "-b", "work")
        self.asks(repo, [
            "git push", "git push origin work", "git push -u origin work", "git push origin HEAD",
            "git push origin main:backup", "git push origin main-2", "git push --tags", "git push -n origin main",
            "git push --dry-run origin main", "git push fork main", "git push origin $BRANCH",
            "git log origin/main", "echo git push origin main", "git commit -m 'push to main'",
        ], [])

    def test_a_line_that_leaves_main_before_it_pushes_is_silent(self):
        repo = self.make({"README.md": PUSH})
        self.asks(repo, ["git checkout -b work && git push -u origin HEAD", "git switch -c work && git push",
                         "gh pr checkout 3 && git push", "git init && git push origin main",
                         "mkdir x && cd x && git push origin main"], [])


class Force(Fixture):
    """A force push."""

    def test_each_form_of_force_is_asked(self):
        repo = self.make({"README.md": FORCE})
        git(repo, "checkout", "-q", "-b", "work")
        self.asks(repo, ["git push --force", "git push -f origin work", "git push --force-with-lease origin work",
                         "git push origin +work", "git push -uf origin work", "git push --mirror origin"],
                  [("force", "ask")])

    def test_no_force_and_a_delete_are_silent(self):
        repo = self.make({"README.md": FORCE})
        self.asks(repo, ["git push", "git push origin main", "git push --force --no-force origin main",
                         "git push --delete origin old", "git push -n -f origin main", "git rebase main",
                         "git commit --amend --no-edit", "rm -f x"], [])


class SignOff(Fixture):
    """A commit with no sign-off."""

    def test_a_commit_that_will_certainly_lack_it_is_refused(self):
        repo = self.make({"README.md": SIGN})
        self.asks(repo, ["git commit -m x", "git commit -am 'x y'", "git commit -a --message=x",
                         "git commit -msg", "git add a && git commit -m x",
                         "git commit -m \"$(cat <<'EOF'\nFix the thing\nEOF\n)\""], [("signoff", "deny")])

    def test_a_signed_or_doubtful_commit_is_silent(self):
        repo = self.make({"README.md": SIGN})
        self.asks(repo, [
            "git commit -s -m x", "git commit -sm x", "git commit -asm x", "git commit --signoff -m x",
            "git commit -m x -m 'Signed-off-by: A <a@example.com>'", "git commit -F msg.txt",
            "git commit --amend --no-edit", "git commit -C HEAD", "git commit --fixup HEAD", "git commit --dry-run",
            "git commit -m \"$(cat msg.txt)\"", "git commit -m x && git commit --amend -s --no-edit",
            "git commit --help", "git log --grep commit",
        ], [])

    def test_a_hook_that_adds_the_sign_off_silences_the_rule(self):
        repo = self.make({"README.md": SIGN})
        helpers.write(repo, ".git/hooks/prepare-commit-msg", "#!/bin/sh\ngit interpret-trailers --in-place \"$1\"\n")
        self.assertEqual(self.kinds(repo, "git commit -m x"), [])


class Deps(Fixture):
    """A new runtime dependency, by command or by edit."""

    FILES = {"README.md": DEPS, "package.json": '{"dependencies": {"a": "1"}, "devDependencies": {"d": "1"}}',
             "pyproject.toml": '[project]\nname = "p"\ndependencies = ["requests>=2"]\n',
             "Cargo.toml": '[package]\nname = "p"\n[dependencies]\nserde = "1"\n'}

    def test_a_command_that_adds_one_is_asked(self):
        repo = self.make(self.FILES)
        self.asks(repo, ["npm install left-pad", "npm i left-pad@1", "npm add @scope/pkg", "pnpm add left-pad",
                         "yarn add left-pad", "uv add httpx", "poetry add 'httpx>=1'", "cargo add rand"],
                  [("deps", "ask")])

    def test_what_adds_no_runtime_dependency_is_silent(self):
        repo = self.make(self.FILES)
        self.asks(repo, [
            "npm ci", "npm install", "pip install -e .", "pip install httpx", "npm install -D left-pad",
            "npm install --save-dev left-pad", "npm install -g left-pad", "npm install a", "npm install d",
            "npm install ./local", "uv add --dev pytest", "uv add requests", "poetry add --group dev pytest",
            "cargo add serde", "cargo add --dev rand", "uv sync", "npm run add", "cd docs && npm install left-pad",
        ], [])

    def edit(self, repo, tool, name, **data):
        data["file_path"] = os.path.join(repo, name)
        return [one["subject"] for one in act.edit(tool, data, repo, project_rules.find(repo))[0]]

    def test_an_edit_of_a_manifest_that_adds_one_is_asked(self):
        repo = self.make(self.FILES)
        self.assertEqual(self.edit(repo, "Edit", "package.json", old_string='"a": "1"',
                                   new_string='"a": "1", "b": "1"'), ["b"])
        self.assertEqual(self.edit(repo, "Write", "requirements.txt", content="httpx==1\n"), ["httpx"])
        self.assertEqual(self.edit(repo, "Edit", "pyproject.toml", old_string='"requests>=2"',
                                   new_string='"requests>=2", "httpx"'), ["httpx"])

    def test_a_version_a_development_one_and_a_move_are_silent(self):
        repo = self.make(self.FILES)
        self.assertEqual(self.edit(repo, "Edit", "package.json", old_string='"a": "1"', new_string='"a": "2"'), [])
        self.assertEqual(self.edit(repo, "Edit", "package.json", old_string='"d": "1"',
                                   new_string='"d": "1", "e": "1"'), [])
        self.assertEqual(self.edit(repo, "Write", "requirements.txt", content="requests\n"), [])
        self.assertEqual(self.edit(repo, "Write", "requirements-dev.txt", content="pytest\n"), [])
        self.assertEqual(self.edit(repo, "Write", "package.json", content="{not json"), [])

    def test_a_rule_about_pythons_library_is_about_python(self):
        repo = self.make({"README.md": "Use the Python standard library only.\n", "package.json": "{}"})
        self.assertEqual(self.kinds(repo, "npm install left-pad"), [])
        self.assertEqual(self.kinds(repo, "uv add httpx"), [("deps", "ask")])


class Paths(Fixture):
    """An edit of a path a rule names."""

    def hit(self, repo, name):
        data = {"file_path": os.path.join(repo, name)}
        return [one["subject"] for one in act.edit("Edit", data, repo, project_rules.find(repo))[0]]

    def test_the_named_file_and_what_is_in_a_named_folder(self):
        repo = self.make({"README.md": PATHS + "Do not edit `gen/`.\n", "docs/api.md": "x", "gen/a.py": "x"})
        self.assertEqual(self.hit(repo, "docs/api.md"), ["docs/api.md"])
        self.assertEqual(self.hit(repo, "gen/new.py"), ["gen/new.py"])
        self.assertEqual(self.hit(repo, "docs/api-notes.md"), [])
        self.assertEqual(self.hit(repo, "generated.py"), [])

    def test_windows_paths(self):
        self.assertEqual(act.relative("C:\\Work\\proj\\docs\\api.md", "c:\\work\\Proj"), "docs/api.md")
        self.assertEqual(act.relative("C:\\Work\\proj\\docs\\api.md", "C:/Work/proj/"), "docs/api.md")
        self.assertIsNone(act.relative("C:\\Work\\project2\\a", "C:\\Work\\proj"))
        self.assertIsNone(act.relative("D:\\Work\\proj\\a", "C:\\Work\\proj"))
        self.assertIsNone(act.relative("/work/Proj/a", "/work/proj"))


if __name__ == "__main__":
    unittest.main()
