"""Review of #151, round 2: every word of a ref-writing git or gh command is read, or the command is refused.

One test per finding, the false refusals, and a table of ordinary commands that must keep passing.
"""
import shlex
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_project  # noqa: E402
import gate_project_gh  # noqa: E402
from gate_project import State  # noqa: E402

FETCH = ("+refs/heads/*:refs/remotes/origin/*",)
CONF = ((), False, "", "")
ON_LOOP = State("loop/x", None, ("project/alpha",), ("loop/x",), FETCH, False, pushconf=CONF)
ON_PROJECT = ON_LOOP._replace(current="project/alpha", bare=("project/alpha",))
ORDINARY_GIT = (
    "status", "status -s", "log --oneline -5", "log project/alpha..HEAD", "diff", "diff --stat project/alpha",
    "diff --cached", "show HEAD", "show --stat HEAD~1", "add -A", "add file.py", "add -p", "rm --cached x", "mv a b",
    "restore --staged x", "restore x", "commit -m msg", "commit -am msg", "commit -s -m x", "commit --amend --no-edit",
    "commit -F msg.txt", "commit --allow-empty -m x", "push", "push origin loop/x", "push -u origin loop/x",
    "push origin HEAD", "push --set-upstream origin loop/x", "push --force-with-lease origin loop/x", "fetch",
    "fetch origin", "fetch --prune origin", "fetch origin project/alpha", "fetch --all", "pull", "pull --rebase",
    "pull origin project/alpha", "merge project/alpha", "merge --no-ff origin/project/alpha", "merge --abort",
    "rebase project/alpha", "rebase -i HEAD~3", "rebase --continue", "rebase --abort",
    "rebase --onto project/alpha main", "cherry-pick abc123", "cherry-pick --continue", "revert --no-edit abc",
    "reset", "reset --hard HEAD~1", "reset --soft HEAD~1", "reset -- file", "checkout project/alpha",
    "checkout -b loop/y", "checkout -b loop/y project/alpha", "checkout -- file", "checkout HEAD~1 -- file",
    "switch project/alpha", "switch -c loop/z", "switch -", "checkout @{-1}", "branch", "branch -a", "branch -vv",
    "branch --list loop/*", "branch -d loop/old", "branch -D loop/old", "branch -m loop/new",
    "branch loop/y project/alpha", "branch --show-current", "stash", "stash push -m wip", "stash pop", "stash list",
    "stash apply", "stash drop", "tag v1", "tag -l", "worktree add -b loop/w ../w project/alpha", "worktree list",
    "worktree remove ../w", "remote -v", "remote add upstream https://example.com/r.git", "remote show origin",
    "config user.name x", "config --get remote.origin.url", "rev-parse HEAD", "rev-parse --abbrev-ref HEAD",
    "ls-files", "grep foo", "blame f.py", "describe --tags", "shortlog -s", "reflog", "show-ref", "for-each-ref",
    "merge-base HEAD project/alpha", "cat-file -p HEAD", "clean -fd", "notes add -m x", "bisect start",
    "bisect good", "bisect reset", "format-patch -1", "apply x.patch", "am x.patch", "update-ref refs/heads/loop/x abc",
    "symbolic-ref HEAD", "symbolic-ref --short HEAD", "remote update", "remote prune origin")
ORDINARY_GH = (
    "pr view 5", "pr list", "pr status", "pr diff 5", "pr checks 5", "pr comment 5 -b x",
    "pr create --base project/alpha --head loop/x --title t --body b", "pr create --fill", "pr edit 5 --title x",
    "pr ready 5", "pr checkout 5 -b review-5", "co 5 -b review-5", "pr checkout 5 --detach", "issue view 5",
    "issue list", "issue create -t x -b y", "issue develop 5 --name loop/009-x", "repo view", "run list",
    "run view 1", "repo sync", "api repos/o/r/pulls", "api repos/o/r/pulls/5/comments -f body=x",
    "api graphql -f query=query{viewer{login}}")


def git_says(command, state=ON_LOOP, options=()):
    """Return the refusals for one git command line (without git)."""
    word, *args = shlex.split(command)
    return gate_project.git_refusals(word, args, state, list(options))


def gh_says(command, state=ON_LOOP):
    """Return the refusals for one gh command line (without gh)."""
    word, *args = shlex.split(command)
    return gate_project_gh.gh_refusals(word, args, state)


class Round2(unittest.TestCase):
    """Each finding is refused with a message naming project_step.py run."""

    def each(self, says, commands, state=ON_LOOP, options=()):
        """Assert every command is refused once, naming project_step.py run."""
        for command in commands:
            with self.subTest(command=command):
                found = says(command, state, options) if options else says(command, state)
                self.assertEqual(len(found), 1, f"{command}: {found}")
                self.assertIn("project_step.py run", found[0])

    def test_1_operands_after_double_dash(self):
        self.each(git_says, ("branch -- project/new", "branch -D -- project/alpha", "branch -f -- project/alpha HEAD",
                             "branch -m -- project/alpha x", "rebase loop/x -- project/alpha"))

    def test_2_an_option_beside_its_no_form(self):
        self.each(git_says, ("branch --list --no-list project/new", "branch -c --no-copy project/new loop/x"))

    def test_3_merge_message_abort_and_abort_no_abort(self):
        self.each(git_says, ("merge -m --abort loop/x", "merge --abort --no-abort"), ON_PROJECT)

    def test_4_push_tags_no_tags(self):
        self.each(git_says, ("push --tags --no-tags",), ON_PROJECT)

    def test_5_fetch_all_no_all(self):
        self.each(git_says, ("fetch --all --no-all . loop/x:project/alpha",
                             "fetch --multiple --no-multiple . loop/x:project/alpha",
                             "pull --all --no-all . loop/x:project/alpha"))

    def test_6_push_settings_on_the_command_line(self):
        self.each(git_says, ("push origin loop/x",), ON_LOOP,
                  ["-c", "remote.origin.push=refs/heads/loop/x:refs/heads/project/alpha"])
        self.each(git_says, ("push",), ON_LOOP, ["-c", "push.default=upstream", "-c",
                                                 "branch.loop/x.merge=refs/heads/project/alpha"])
        self.each(git_says, ("push origin loop/x",), ON_LOOP._replace(pushconf=(("loop/x:project/alpha",), False,
                                                                                 "", "")))
        self.each(git_says, ("push",), ON_LOOP, ["-c", "include.path=/abs/cfg"])
        self.each(git_says, ("push",), ON_LOOP, ["--config-env=push.default=X"])

    def test_7_remote_add_abbreviation_and_remote_prune(self):
        self.each(git_says, ("remote add -f --mirr=fetch y https://example.com/r.git",))
        projecting = ON_LOOP._replace(fetched=("+refs/heads/*:refs/heads/*",))
        self.each(git_says, ("remote prune x", "remote rename x y", "remote remove x", "remote update"), projecting)

    def test_8_for_each_repo_and_a_checkout_that_creates_a_branch(self):
        self.each(git_says, ("for-each-repo --config=my.repos branch -D project/alpha", "filter-branch -- --all",
                             "fast-import", "submodule foreach git push", "bundle unbundle b.bundle", "svn rebase",
                             "checkout project/new", "switch project/new", "checkout --track origin/project/new",
                             "worktree add ../w project/new"))
        self.each(git_says, ("branch --forc project/x HEAD", "checkout --orph project/x"))

    def test_9_gh_endpoint_fragment(self):
        self.each(gh_says, ("api repos/o/r/merges# -f base=project/alpha -f head=loop/x",
                            "api -X PUT repos/o/r/pulls/5/merge#",
                            "api https://api.github.com/graphql# -f query=mutation{mergePullRequest(input:{})}"))

    def test_10_gh_rename_onto_a_project_branch(self):
        self.each(gh_says, ("api -X POST repos/o/r/branches/loop%2Fx/rename -f new_name=project/new",))

    def test_11_gh_flags_aliases_and_bundles(self):
        self.each(gh_says, ("pr checkout 5 --detach --detach=false -b project/alpha -f", "co 5 -b project/x",
                            "pr co 5", "co 5", "pr close 5 -dc bye", "issue develop 5 -cn project/new",
                            "pr checkout 5 --bogus", "api -X PUT repos/o/r/contents/f --bogus -f branch=x"))


class FalseRefusals(unittest.TestCase):
    """A control that fires on correct work has failed: these pass."""

    def test_round_2(self):
        self.assertEqual(git_says("push", ON_LOOP, ["-c", "push.default=current"]), [])
        for command in ("cherry-pick --abort", "am --abort", "revert --abort", "merge --abort", "rebase --abort"):
            self.assertEqual(git_says(command, ON_PROJECT), [], command)
        comment = ("api graphql -f query='mutation{addComment(input:{subjectId:\"x\",body:\"createRef\"})"
                   "{clientMutationId}}'")
        self.assertEqual(gh_says(comment), [])
        self.assertTrue(gh_says("api graphql -f query='mutation{createRef(input:{}){clientMutationId}}'"))
        self.assertTrue(gh_says("api graphql -f query='mutation{addComment(input:{body:\"x)}'"))

    def test_ordinary_work_passes(self):
        for command in ORDINARY_GIT:
            with self.subTest(command=command):
                self.assertEqual(git_says(command), [], command)
        for command in ORDINARY_GH:
            with self.subTest(command=command):
                self.assertEqual(gh_says(command), [], command)
        for command in ("log", "status", "diff HEAD~1", "fetch origin", "reset -- f.txt", "checkout loop/x",
                        "push origin loop/x", "merge --abort", "cherry-pick --abort", "stash"):
            with self.subTest(command=command, on="project/alpha"):
                self.assertEqual(git_says(command, ON_PROJECT), [], command)


if __name__ == "__main__":
    unittest.main()
