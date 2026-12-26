"""The gate judges the folders the loop knows: with a real saved link, a repo it never saw keeps its own commands."""
import json
import os
import tempfile

from helpers import RepoCase, run_script

APPROVE = "gh pr review 12 --approve"
# What a repo the loop never saw runs once another repo on the machine is linked.
BATCH = [
    'gh pr comment 12 --body "done"',
    'gh issue comment 5 --body "thanks, fixed in #12"',
    'gh issue create --title "bug: slug" --body "steps"',
    "gh pr close 3",
    "gh pr edit 12 --add-label bug",
    "gh pr ready 12",
    'gh release create v1.0.0 --notes "first"',
    "gh gist create notes.txt",
    "npm publish",
    "twine upload dist/*",
    "claude mcp add foo -- npx foo",
    "gh workflow run ci.yml",
    "gh pr merge 12 --squash",
    'gh pr review 12 --comment --body "looks fine"',
    "gh api -X POST repos/acme/other/issues/5/comments -f body=hi",
    "git push origin main",
    "git push --force origin main",
    "git commit --no-verify -m wip",
    "bash deploy.sh",
]
REFUSED_WHERE_LINKED = BATCH[:12] + BATCH[13:15]


class Scope(RepoCase):
    """self.repo is linked as `loop_paths.py set` links it; self.plain is a repo the loop never saw."""

    def setUp(self):
        """Link one repo in a loop home of its own, and make a second one beside it under the same parent."""
        super().setUp()
        parent = tempfile.TemporaryDirectory()
        self.addCleanup(parent.cleanup)
        self.parent = os.path.realpath(parent.name)
        self.linked, self.plain = (os.path.join(self.parent, name) for name in ("prod", "plain"))
        for folder, name in ((self.linked, "prod"), (self.plain, "plain")):
            os.mkdir(folder)
            self.git("init", "-q", "-b", "main", repo=folder)
            self.git("remote", "add", "origin", f"https://github.com/acme/{name}.git", repo=folder)
            self.git("commit", "-q", "--allow-empty", "-m", "start", repo=folder)
        specs, _ = self.specs_repo()
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {"ENGINEERING_LOOP_HOME": home.name}
        code, _, err = run_script("loop_paths.py", "set", "--specs", specs, "--repo", self.linked, env=self.env)
        self.assertEqual(code, 0, err)

    def reason(self, command, cwd):
        """Return the hook's refusal of a shell command run in a folder, or "" when it says nothing."""
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                   "cwd": cwd}
        code, out, err = run_script("loop_gate.py", "hook", env=self.env, stdin=json.dumps(payload))
        self.assertEqual(code, 0, err)
        return json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"] if out.strip() else ""

    def refused(self, commands, cwd):
        """Assert the gate refuses each command there."""
        for command in commands:
            with self.subTest(command=command):
                self.assertIn("refused", self.reason(command, cwd))

    def test_a_repo_the_loop_never_saw_keeps_its_own_commands(self):
        for command in BATCH:
            with self.subTest(command=command):
                self.assertEqual(self.reason(command, self.plain), "")

    def test_an_approval_is_refused_there_as_before(self):
        self.refused([APPROVE], self.plain)

    def test_the_linked_repo_keeps_its_refusals(self):
        self.refused(REFUSED_WHERE_LINKED, self.linked)

    def test_a_command_that_reaches_the_linked_repo_from_the_other_keeps_its_refusal(self):
        self.refused([
            "cd ../prod && npm publish",
            f"cd {self.linked} && gh pr comment 1 --body hi",
            "pushd ../prod; gh release create v1; popd",
            "npm publish --prefix ../prod",
            "npm --prefix=../prod publish",
            "npm -C../prod publish",
            f"twine upload {self.linked}/dist/*",
            "gh pr comment 1 -R acme/prod --body hi",
            "gh pr comment 1 -Racme/prod --body hi",
            "cd$IFS../pr${EMPTY}od && npm publish",
            "gh pr comment 1 --repo=github.com/Acme/Prod --body hi",
            "GH_REPO=acme/prod gh issue create --title t --body b",
            "gh pr comment https://github.com/acme/prod/pull/1 --body hi",
            "gh api -X POST repos/acme/prod/issues/5/comments -f body=hi",
            'cd "$SOMEWHERE" && npm publish',
            "nsenter -t 1 -w git push origin HEAD:main",
            'gh pr comment 1 -R "$OTHER" --body hi',
            "cd ../pr?d && npm publish",
            'cd ../pr"o"d && npm publish',
            "D=prod; npm publish --prefix ../$D",
            "for d in ../*; do (cd $d && npm publish); done",
            "bash -c 'cd ../prod && npm publish'",
            "find ../prod -maxdepth 0 -execdir npm publish ';'",
        ], self.plain)

    def test_a_script_that_goes_to_the_linked_repo_keeps_its_refusal(self):
        with open(os.path.join(self.plain, "ship.sh"), "w", encoding="utf-8") as handle:
            handle.write("cd ../prod && npm publish\n")
        self.refused(["bash ship.sh"], self.plain)

    def test_a_session_that_started_in_the_linked_repo_keeps_its_refusals_elsewhere(self):
        self.env["CLAUDE_PROJECT_DIR"] = self.linked
        self.refused(["npm publish", "gh pr comment 1 --body hi"], self.plain)

    def test_a_loop_or_project_branch_keeps_its_refusals(self):
        for branch in ("loop/001-x", "project/x"):
            self.git("checkout", "-q", "-B", branch, repo=self.plain)
            self.refused(["npm publish", "gh pr comment 1 --body hi"], self.plain)

    def test_a_write_to_the_loops_home_is_refused_from_the_other_repo(self):
        self.refused([f"rm {self.env['ENGINEERING_LOOP_HOME']}/repos.json"], self.plain)


if __name__ == "__main__":
    import unittest
    unittest.main()
