"""Tests for gate_project.py and gate_project_gh.py: a project branch moves only through project_step.py run."""
import os
import shlex
import subprocess
import sys
import tempfile
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_project  # noqa: E402
import gate_project_gh  # noqa: E402
from gate_project import State  # noqa: E402

FETCH = ("+refs/heads/*:refs/remotes/origin/*",)
ON_LOOP = State("loop/001-demo", None, ("project/demo",), ("loop/001-demo",), FETCH, False)
ON_PROJECT = State("project/demo", None, ("project/demo",), ("project/demo",), FETCH, False)
UNREAD = State(None, None, ("project/demo",), None, None, False)
# What every agent call may not do to a project branch, wherever it runs: on the item's loop branch.
REFUSED_ANYWHERE = (
    "push origin project/demo", "push origin HEAD:project/demo", "push origin loop/001-demo:refs/heads/project/demo",
    "push origin +loop/001-demo:project/demo", "push origin :project/demo", "push --delete origin project/demo",
    "push -d origin project/demo", "push --all origin", "push --branches origin", "push --mirror origin",
    "push --prune origin loop/001-demo", "push origin refs/heads/*:refs/heads/*", "push origin $BRANCH",
    "push origin HEAD~1:heads/project/demo", "push --repo=origin project/demo", "push origin :",
    "fetch origin main:project/demo", "fetch . loop/001-demo:refs/heads/project/demo", "fetch --stdin origin",
    "pull origin main:project/demo", "fetch origin +refs/heads/*:refs/heads/*",
    "branch -f project/demo HEAD", "branch -D project/demo", "branch -d project/demo", "branch project/new",
    "branch -m project/demo old", "branch -m old project/demo", "branch -M project/demo", "branch -c x project/new",
    "branch --force project/demo main", "branch --delete-merged main",
    "checkout -B project/demo", "checkout -b project/new main", "switch -C project/demo", "switch -c project/new",
    "checkout --orphan project/new", "worktree add -b project/new ../w", "worktree add -B project/demo ../w main",
    "update-ref refs/heads/project/demo abc", "update-ref -d refs/heads/project/demo", "update-ref --stdin",
    "symbolic-ref refs/heads/project/demo refs/heads/main", "rebase main project/demo",
    "rebase --update-refs main", "rebase --root project/demo", "filter-branch -- --all", "fast-import",
    "replay --onto main loop/001-demo", "filter-repo --force", "send-pack origin project/demo", "receive-pack .", "send-pack --stdin origin",
    "http-push origin project/demo", "http-fetch -w refs/heads/project/demo x", "quiltimport", "svn rebase",
    "branch -f Project/Demo HEAD", "push origin HEAD:refs/heads/PROJECT/demo", "branch --frobnicate project/demo",
    "checkout --bogus x",
)
REFUSED_ON_PROJECT = (
    "commit -m x", "commit --amend --no-edit", "merge loop/001-demo", "merge --ff-only origin/loop/001-demo",
    "cherry-pick abc", "revert abc", "am x.patch", "pull", "pull --rebase origin main", "rebase main",
    "rebase -i HEAD~2", "reset --hard HEAD~1", "reset abc", "reset --soft origin/project/demo", "push", "push origin",
    "push origin HEAD", "push origin @", "update-ref HEAD abc", "branch -m renamed",
)
ALLOWED_ON_LOOP = (
    "log project/demo", "diff project/demo...HEAD", "fetch origin", "fetch origin project/demo",
    "fetch origin project/demo:refs/remotes/origin/project/demo", "checkout project/demo", "switch project/demo",
    "push origin loop/001-demo", "push origin HEAD", "push", "push -u origin loop/001-demo", "commit -m x",
    "merge project/demo", "merge origin/project/demo", "rebase project/demo", "pull origin project/demo",
    "reset --hard HEAD~1", "branch -f loop/001-demo HEAD", "branch -D loop/002-other", "branch --list project/*",
    "branch -a", "branch -v", "branch loop/002-next project/demo", "checkout -B loop/001-demo project/demo",
    "worktree add ../w project/demo", "update-ref refs/heads/loop/001-demo abc", "symbolic-ref HEAD refs/heads/x",
    "push origin refs/heads/loop/*:refs/heads/loop/*", "cherry-pick abc", "rebase --onto project/demo main",
)
ALLOWED_ON_PROJECT = ("log", "diff HEAD~1", "fetch origin", "reset", "reset -- a.txt", "reset HEAD a.txt",
                      "reset -p HEAD~1", "merge --abort", "rebase --abort", "checkout loop/001-demo",
                      "push origin loop/001-demo", "branch -c project/demo loop/009-copy", "show HEAD")
REFUSED_GH = (
    "pr merge 5", "pr merge 5 --squash -R o/r", "pr -R o/r merge 5", "pr update-branch 5", "pr checkout 5",
    "pr checkout 5 -b project/demo", "pr checkout 5 --branch=project/demo", "repo sync --branch project/demo",
    "api -X PUT repos/o/r/pulls/5/merge", "api -X PUT repos/o/r/pulls/5/update-branch",
    "api repos/o/r/merges -f base=project/demo -f head=loop/001-demo", "api repos/o/r/merges -f head=x",
    "api repos/o/r/merges --input body.json", "api -X PATCH repos/o/r/git/refs/heads/project/demo -f sha=abc",
    "api -X DELETE repos/o/r/git/refs/heads/project%2Fdemo", "api repos/o/r/git/refs -f ref=refs/heads/project/x",
    "api repos/o/r/git/refs -F ref=@ref.txt", "api -X POST repos/o/r/branches/project%2Fdemo/rename -f new_name=x",
    "api -X PUT repos/o/r/contents/a.txt -f branch=project/demo -f message=m",
    "api -X PUT repos/o/r/contents/a.txt?branch=project/demo", "api -X DELETE repos/o/r/contents/a.txt -F x=@f",
    "api -X PUT repos/o/r/contents/a.txt -f message=m -f content=eA==",  # round 5: no branch is the default branch
    "api repos/o/r/merge-upstream -f branch=project/demo", "api -X POST repos/o/r/merge-upstream",
    "api https://api.github.com/repos/o/r/git/refs/heads/project/demo -X PATCH -f sha=x",
    "api graphql -f query=mutation{mergePullRequest(input:{})}", "api graphql -f query=mutation{deleteRef(input:{})}",
    "api graphql -f query=mutation{createCommitOnBranch(input:{branch:{id:X}})}", "api graphql -F query=@q.graphql",
    "api graphql -f query=mutation{createRef(input:{name:refs/heads/project/x})}",
    "api graphql -f query=mutation{enablePullRequestAutoMerge(input:{})}",
    "api graphql -f query=mutation{createRef(input:{name:refs/heads/loop/002-x})}",
    "api repos/o/r//merges -f base=project/demo", "api repos/o/r/./MERGES -f base=project/demo",
    "api -X PATCH REPOS/o/r/git/refs/heads/project/demo -f sha=x", "api -XPUT repos/o/r/pulls/5/merge",
    "api graphql -f query=mutation{createRef(input:{name:\"refs/heads/proj\\u0065ct/x\"})}",
)
ALLOWED_GH = (
    "pr view 5", "pr list", "pr checkout 5 -b review-5", "pr checkout 5 --detach", "pr create --base project/demo --head loop/001-demo",
    "repo sync", "repo sync --branch main", "api repos/o/r/pulls/5", "api repos/o/r/git/refs/heads/project/demo",
    "api -X PATCH repos/o/r/git/refs/heads/loop/001-demo -f sha=x", "api repos/o/r/merges -f base=loop/1 -f head=y",
    "api -X PUT repos/o/r/contents/a.txt -f branch=loop/001-demo -f message=m -f content=eA==",
    "api graphql -f query=query{viewer{login}}",
    "api -X GET repos/o/r/merges",
)


def git_says(command, state, options=()):
    """Return the refusals for one git command line (without git) in a state."""
    word, *args = shlex.split(command)
    return gate_project.git_refusals(word, args, state, list(options))


def gh_says(command, state=ON_LOOP):
    """Return the refusals for one gh command line (without gh) in a state."""
    word, *args = shlex.split(command)
    return gate_project_gh.gh_refusals(word, args, state)


class Rules(unittest.TestCase):
    """Each way to move a project branch is refused, naming project_step.py run; reads and loop branch moves pass."""

    def refused(self, says, command, state):
        """Assert one command is refused with the message naming project_step.py run."""
        found = says(command, state)
        self.assertEqual(len(found), 1, f"{command}: {found}")
        self.assertIn("project_step.py run", found[0], command)

    def test_every_move_is_refused_on_any_branch(self):
        for state in (ON_LOOP, ON_PROJECT):
            for command in REFUSED_ANYWHERE:
                with self.subTest(command=command, on=state.current):
                    self.refused(git_says, command, state)

    def test_every_move_of_the_branch_checked_out_is_refused_on_a_project_branch(self):
        for command in REFUSED_ON_PROJECT:
            with self.subTest(command=command):
                self.refused(git_says, command, ON_PROJECT)

    def test_reads_and_loop_branch_moves_pass(self):
        for state, commands in ((ON_LOOP, ALLOWED_ON_LOOP), (ON_PROJECT, ALLOWED_ON_PROJECT)):
            for command in commands:
                with self.subTest(command=command, on=state.current):
                    self.assertEqual(git_says(command, state), [])

    def test_what_the_gate_cannot_read_is_refused_never_passed(self):
        for command in ("commit -m x", "push origin HEAD", "push", "fetch origin", "update-ref HEAD x",
                        "branch -m renamed", "reset HEAD~1", "rebase main"):
            with self.subTest(command=command):
                self.refused(git_says, command, UNREAD)
        self.assertIn("cannot read", git_says("push", UNREAD)[0])

    def test_a_push_or_fetch_setting_given_on_the_command_line_is_refused(self):
        for options in (["-c", "push.default=upstream"], ["-cremote.origin.push=HEAD:project/demo"],
                        ["--config-env=remote.origin.fetch=X"], ["-c", "rebase.updateRefs=true"]):
            for command in ("push origin", "fetch origin", "pull", "rebase main"):
                with self.subTest(options=options, command=command):
                    self.refused(lambda text, state: git_says(text, state, options), command, ON_LOOP)
        self.assertEqual(git_says("push origin loop/001-demo", ON_LOOP, ["-c", "user.name=x"]), [])

    def test_configured_refspecs_and_settings_are_judged(self):
        mirror = ON_LOOP._replace(bare=("--mirror",))
        onto = ON_LOOP._replace(bare=("refs/heads/loop/001-demo:refs/heads/project/demo",))
        upstream = ON_LOOP._replace(bare=("refs/heads/project/demo",))
        for state in (mirror, onto, upstream):
            with self.subTest(bare=state.bare):
                self.refused(git_says, "push", state)
                self.assertEqual(git_says("push origin loop/001-demo", state), [])
        self.refused(git_says, "fetch origin", ON_LOOP._replace(fetched=("+refs/heads/*:refs/heads/*",)))
        self.refused(git_says, "rebase main", ON_LOOP._replace(update_refs=True))
        self.refused(git_says, "pull --rebase", ON_LOOP._replace(update_refs=True))
        self.assertEqual(git_says("rebase --no-update-refs main", ON_LOOP._replace(update_refs=True)), [])

    def test_a_rebase_in_progress_is_judged_by_the_branch_it_will_move(self):
        moving = State("", "project/demo", ("project/demo",), (), FETCH, False)
        self.refused(git_says, "rebase --continue", moving)
        self.refused(git_says, "rebase --skip", moving)
        self.assertEqual(git_says("rebase --abort", moving), [])
        self.assertEqual(git_says("rebase --continue", moving._replace(rebasing="loop/001-demo")), [])

    def test_gh_merges_syncs_and_api_writes_are_refused(self):
        for command in REFUSED_GH:
            with self.subTest(command=command):
                self.refused(gh_says, command, ON_LOOP)
        self.refused(gh_says, "pr create --base main --title t", ON_PROJECT)
        self.refused(gh_says, "pr create --base main", UNREAD)

    def test_gh_reads_and_writes_elsewhere_pass(self):
        for command in ALLOWED_GH:
            with self.subTest(command=command):
                self.assertEqual(gh_says(command), [])
        self.assertEqual(gh_says("pr create --base main --head project/demo -b body", ON_PROJECT), [])


class StateOf(unittest.TestCase):
    """state_of reads a real repo: the branch checked out, its project branches and the push settings."""

    def setUp(self):
        """Make a repo with one commit on main and a project branch checked out."""
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.repo = self.folder.name
        self.git("init", "-q", "-b", "main")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "a")
        self.git("checkout", "-q", "-b", "project/demo")

    def git(self, *args):
        """Run git in the repo."""
        subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True)

    def test_the_branch_checked_out_and_the_push_it_makes(self):
        state = gate_project.state_of(self.repo)
        self.assertEqual((state.current, state.projects, state.bare, state.fetched, state.update_refs),
                         ("project/demo", ("project/demo",), ("project/demo",), (), False))
        self.assertTrue(git_says("commit -m x", state))
        self.assertTrue(git_says("push", state))

    def test_settings_detached_head_and_a_rebase_in_progress(self):
        self.git("checkout", "-q", "main")
        self.git("config", "push.default", "upstream")
        self.git("config", "branch.main.merge", "refs/heads/project/demo")
        self.git("config", "remote.origin.push", "refs/heads/main:refs/heads/loop/1")
        self.git("config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
        self.git("config", "rebase.updateRefs", "true")
        state = gate_project.state_of(self.repo)
        self.assertEqual(state.bare, ("refs/heads/main:refs/heads/loop/1", "refs/heads/project/demo"))
        self.assertEqual((state.fetched, state.update_refs), (FETCH, True))
        self.assertTrue(git_says("push", state))
        self.git("checkout", "-q", "--detach")
        os.makedirs(os.path.join(self.repo, ".git", "rebase-merge"))
        with open(os.path.join(self.repo, ".git", "rebase-merge", "head-name"), "w", encoding="utf-8") as handle:
            handle.write("refs/heads/project/demo\n")
        state = gate_project.state_of(self.repo)
        self.assertEqual((state.current, state.rebasing), ("", "project/demo"))
        self.assertTrue(git_says("rebase --continue", state))

    def test_a_folder_that_is_no_repo_reads_as_unread(self):
        with tempfile.TemporaryDirectory() as plain:
            state = gate_project.state_of(plain)
        self.assertEqual((state.current, state.bare), (None, None))
        self.assertTrue(git_says("commit -m x", state))


if __name__ == "__main__":
    unittest.main()
