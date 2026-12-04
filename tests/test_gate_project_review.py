"""Review of #151, round 1: each way past gate_project the review found is refused; each false refusal passes."""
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
ON_LOOP = State("loop/x", None, ("project/alpha",), ("loop/x",), FETCH, False, pushconf=((), False, "", ""))
ON_PROJECT = State("project/alpha", None, ("project/alpha",), ("project/alpha",), FETCH, False)


def git_says(command, state=ON_LOOP, options=()):
    """Return the refusals for one git command line (without git)."""
    word, *args = shlex.split(command)
    return gate_project.git_refusals(word, args, state, list(options))


def gh_says(command, state=ON_LOOP):
    """Return the refusals for one gh command line (without gh)."""
    word, *args = shlex.split(command)
    return gate_project_gh.gh_refusals(word, args, state)


class Review(unittest.TestCase):
    """One test per finding: refused with a message naming project_step.py run."""

    def refused(self, found, command):
        """Assert one refusal naming project_step.py run."""
        self.assertEqual(len(found), 1, f"{command}: {found}")
        self.assertIn("project_step.py run", found[0], command)

    def each(self, says, commands, state=ON_LOOP):
        """Assert every command is refused."""
        for command in commands:
            with self.subTest(command=command):
                self.refused(says(command, state), command)

    def test_1_a_glob_that_may_grow_into_a_project_branch(self):
        self.each(git_says, ("push origin refs/heads/loop/x-*:refs/heads/project/alph*",
                             "fetch . refs/heads/loop/x-*:refs/heads/project/alph*", "push origin refs/*:refs/*",
                             "fetch . refs/heads/loop/*:refs/heads/p*", "push origin refs/heads/loop/*:heads/*"))
        self.assertEqual(git_says("push origin refs/heads/loop/*:refs/heads/loop/*"), [])

    def test_2_an_at_brace_or_dash_branch_name_is_unread(self):
        self.each(git_says, ("branch -f @{-1} loop/x", "checkout -B @{-1} loop/x", "switch -C @{u}",
                             "update-ref @{-1} abc", "branch -D @{-2}"))

    def test_3_a_symbolic_ref_to_a_project_branch_and_moves_through_one(self):
        self.each(git_says, ("symbolic-ref refs/heads/loop/alias refs/heads/project/alpha",
                             "symbolic-ref -m why refs/heads/loop/alias project/alpha"))
        aliased = ON_LOOP._replace(aliases=("loop/alias",))
        self.each(git_says, ("update-ref refs/heads/loop/alias abc", "branch -f loop/alias abc",
                             "branch -D loop/alias", "fetch origin main:loop/alias"), aliased)
        self.each(git_says, ("commit -m x",), aliased._replace(current="loop/alias"))
        self.each(git_says, ("branch -f loop/y abc",), ON_LOOP._replace(aliases=("*",)))
        self.assertEqual(git_says("symbolic-ref refs/heads/loop/alias refs/heads/main"), [])

    def test_4_another_worktree_head(self):
        self.each(git_says, ("update-ref main-worktree/HEAD abc", "update-ref worktrees/w1/HEAD abc"))

    def test_5_branch_options_that_still_create_one(self):
        self.each(git_says, ("branch -v project/new", "branch --sort=refname project/new",
                             "branch --column project/new", "branch --format=x project/new", "branch -q project/new",
                             "branch -vv project/new"))
        for command in ("branch -v", "branch --list project/*", "branch -a", "branch --contains HEAD"):
            self.assertEqual(git_says(command), [], command)

    def test_6_stash_branch_remote_mirror_and_remote_update(self):
        self.each(git_says, ("stash branch project/new", "stash branch project/new stash@{0}",
                             "remote add --mirror=fetch -f m https://example.com/r.git",
                             "remote add --mirror m https://example.com/r.git"))
        setting = ["-c", "remote.origin.fetch=+refs/heads/x:refs/heads/project/a"]
        self.refused(git_says("remote update", ON_LOOP, setting), "remote update -c")
        self.refused(git_says("remote update", ON_LOOP._replace(fetched=("+refs/heads/*:refs/heads/*",))), "update")
        self.assertEqual(git_says("remote update"), [])
        self.assertEqual(git_says("remote add --mirror=push m https://example.com/r.git"), [])

    def test_7_an_include_given_on_the_command_line(self):
        for options in (["-c", "include.path=/abs/cfg"], ["-c", "includeIf.onbranch:x.path=/abs/cfg"]):
            for command in ("push", "push origin loop/x", "fetch origin", "rebase main"):
                with self.subTest(options=options, command=command):
                    self.refused(git_says(command, ON_LOOP, options), command)

    def test_8_gh_short_flag_values_attached(self):
        self.each(gh_says, ("repo sync -bproject/alpha", "repo sync -b=project/alpha", "pr checkout 5 -bproject/x"))

    def test_9_gh_pr_close_delete_branch_and_issue_develop(self):
        self.each(gh_says, ("pr close 7 --delete-branch", "pr close 7 -d", "issue develop 5 --name project/new",
                            "issue develop 5 -n project/new"))
        self.each(gh_says, ("pr close 7 --delete-branch=false",))  # round 2: a bool given a value is unread
        for command in ("pr close 7", "issue develop 5 --name loop/009-x"):
            self.assertEqual(gh_says(command), [], command)

    def test_10_the_repositories_id_endpoint(self):
        self.each(gh_says, ("api -X POST repositories/123/merges -f base=project/alpha -f head=loop/x",
                            "api -X DELETE repositories/123/git/refs/heads/project/alpha"))

    def test_11_branch_placeholder_and_every_ref_writing_graphql_mutation(self):
        self.each(gh_says, ("api -X DELETE repos/{owner}/{repo}/git/refs/heads/{branch}",
                            "api repos/{owner}/{repo}/merges -f base={branch} -f head=x"), ON_PROJECT)
        self.each(gh_says, ("api -X DELETE repos/o/r/git/refs/heads/{branch}",), ON_LOOP._replace(current=None))
        self.each(gh_says, ("api graphql -f query=mutation{createLinkedBranch(input:{name:x})}",
                            "api graphql -f query=mutation{createRef(input:{name:refs/heads/loop/x})}",
                            "api graphql -f query=mutation{revertPullRequest(input:{})}"))
        self.assertEqual(gh_says("api -X DELETE repos/o/r/git/refs/heads/{branch}"), [])
        self.assertEqual(gh_says("api graphql -f query=query{viewer{login}}"), [])


class FalseRefusals(unittest.TestCase):
    """A control that fires on correct work has failed: each of these moves no project branch and passes."""

    def test_a_tags_push_on_a_project_branch(self):
        self.assertEqual(git_says("push --tags origin", ON_PROJECT), [])

    def test_a_path_reset_on_a_project_branch(self):
        paths = ON_PROJECT._replace(commit=lambda word: word in ("abc", "HEAD~1"))
        self.assertEqual(git_says("reset f.txt", paths), [])
        self.assertTrue(git_says("reset HEAD~1", paths))
        self.assertTrue(git_says("reset f.txt", ON_PROJECT))  # nothing says f.txt is no commit: refused

    def test_update_refs_off_on_the_command_line(self):
        self.assertEqual(git_says("rebase main", ON_LOOP, ["-c", "rebase.updateRefs=false"]), [])
        self.assertTrue(git_says("rebase main", ON_LOOP, ["-c", "rebase.updateRefs=true"]))

    def test_a_push_setting_beside_a_named_refspec(self):
        self.assertEqual(git_says("push origin loop/x", ON_LOOP, ["-c", "push.default=current"]), [])
        self.assertEqual(git_says("push", ON_LOOP, ["-c", "push.default=current"]), [])  # round 2: bare loop push
        self.assertTrue(git_says("push", ON_LOOP, ["-c", "push.default=upstream", "-c",
                                                   "branch.loop/x.merge=refs/heads/project/alpha"]))


class RealRepo(unittest.TestCase):
    """state_of reads symbolic-ref aliases and tells a path from a commit for git reset."""

    def test_aliases_and_reset_paths(self):
        with tempfile.TemporaryDirectory() as repo:
            def git(*args):
                subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True)
            git("init", "-q", "-b", "main")
            git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "a")
            git("branch", "project/alpha")
            git("symbolic-ref", "refs/heads/loop/alias", "refs/heads/project/alpha")
            git("checkout", "-q", "project/alpha")
            state = gate_project.state_of(repo)
            self.assertEqual(state.aliases, ("loop/alias",))
            self.assertTrue(git_says("branch -f loop/alias HEAD", state))
            self.assertEqual(git_says("reset f.txt", state), [])
            self.assertTrue(git_says("reset main", state))


if __name__ == "__main__":
    unittest.main()
