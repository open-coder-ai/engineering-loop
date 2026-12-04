"""Review of #151, round 4: push --repo, push.default=upstream, reset revisions, branches made from a remote tip,
gh api bodies and repository writes, GraphQL comments, and the -c rule turned round (only keys that move a ref)."""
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
ON_LOOP = State("loop/x", None, ("project/alpha",), ("loop/x",), FETCH, False, pushconf=((), False, "", ""))
ON_PROJECT = ON_LOOP._replace(current="project/alpha", bare=("project/alpha",))
TRACKING = (("loop/y", "refs/heads/project/alpha"), ("loop/x", "refs/heads/loop/x"))
UPSTREAM = ("-c", "push.default=upstream")
BODIES = {"project.json": '{"base": "project/alpha", "head": "x"}', "loop.json": '{"base": "loop/y", "head": "x"}',
          "twice.json": '{"base": "project/alpha", "base": "loop/y", "head": "x"}', "list.json": '["project/alpha"]',
          "ref.json": '{"ref": "refs/heads/project/new", "sha": "abc"}', "name.json": '{"name": "other"}',
          "about.json": '{"description": "d"}', "file.json": '{"branch": "project/alpha", "message": "m"}',
          "comment.json": '{"body": "x"}', "odd.json": '{"base": 5, "head": "x"}'}
# The 18 ordinary settings the review found refused: none changes which ref a command writes.
ORDINARY_SETTINGS = (
    ("core.autocrlf=false", "commit -m x"), ("merge.ff=false", "merge project/alpha"),
    ("push.followTags=true", "push origin loop/x"), ("core.editor=vim", "commit --amend"),
    ("core.pager=cat", "commit -m x"), ("core.whitespace=fix", "rebase main"), ("diff.renames=true", "merge project/alpha"),
    ("commit.verbose=true", "commit -m x"), ("core.fileMode=false", "checkout loop/x"),
    ("merge.renameLimit=999", "merge project/alpha"), ("core.longpaths=true", "checkout -b loop/y"),
    ("gc.autoDetach=false", "fetch origin"), ("fetch.recurseSubmodules=false", "fetch origin"),
    ("submodule.recurse=false", "pull --no-rebase"), ("core.sshCommand=ssh -o BatchMode=yes", "push origin loop/x"),
    ("pack.threads=1", "push origin loop/x"), ("diff.algorithm=histogram", "rebase -i HEAD~2"),
    ("core.editor=code --wait", "cherry-pick -e abc123"))


def git_says(command, state=ON_LOOP, options=()):
    """Return the refusals for one git command line (without git)."""
    word, *args = shlex.split(command)
    return gate_project.git_refusals(word, args, state, list(options))


def gh_says(command, state=ON_LOOP):
    """Return the refusals for one gh command line (without gh), with the request bodies it can read."""
    word, *args = shlex.split(command)
    return gate_project_gh.gh_refusals(word, args, state, BODIES.get)


class Round4(unittest.TestCase):
    """Each finding is refused, naming project_step.py run; what git does not move passes."""

    def refused(self, found, command):
        """Assert one refusal naming project_step.py run."""
        self.assertEqual(len(found), 1, f"{command}: {found}")
        self.assertIn("project_step.py run", found[0])

    def test_1_push_repo_beside_a_repository_names_no_refspec(self):
        for state, command, options in (
                (ON_LOOP, "push --repo=x origin", ("-c", "remote.origin.mirror=true")),
                (ON_LOOP, "push --repo=x origin", ("-c", "push.default=matching")),
                (ON_LOOP, "push --repo x origin", ("-c", "push.default=matching")),
                (ON_PROJECT, "push --repo=x origin", ()), (ON_PROJECT, "push --repo=origin", ()),
                (ON_LOOP._replace(bare=("--mirror",)), "push --repo=x origin", ()),
                (ON_LOOP, "push --repo=x origin project/alpha", ())):
            with self.subTest(command=command, options=options):
                self.refused(git_says(command, state, options), command)
        for command in ("push --repo=x origin", "push --repo=origin", "push --repo=x origin loop/x"):
            self.assertEqual(git_says(command), [], command)

    def test_2_push_default_upstream_sends_a_named_branch_to_its_upstream(self):
        tracking = ON_LOOP._replace(merges=TRACKING)
        stored = tracking._replace(pushconf=((), False, "upstream", "refs/heads/loop/x"))
        for state, command, options in (
                (tracking, "push origin loop/y", UPSTREAM), (stored, "push origin loop/y", ()),
                (tracking, "push origin refs/heads/loop/y", UPSTREAM), (tracking, "push origin heads/loop/y", UPSTREAM),
                (tracking, "push -u origin loop/x loop/y", UPSTREAM),
                (tracking, "push origin loop/y", ("-c", "push.default=tracking")),
                (tracking, "push origin Loop/Y", ("-c", "push.default=Upstream")),
                (ON_LOOP._replace(merges=()), "push origin loop/y",
                 UPSTREAM + ("-c", "branch.loop/y.merge=refs/heads/project/alpha")),
                (ON_LOOP, "push origin loop/y", UPSTREAM),  # the upstreams are unread: unresolved, refused
                (ON_LOOP._replace(pushconf=None, bare=None), "push origin loop/y", ())):  # push.default is unread
            with self.subTest(command=command, options=options):
                self.refused(git_says(command, state, options), command)
        for state, command, options in (
                (tracking, "push origin loop/x", UPSTREAM), (tracking, "push origin loop/y", ()),
                (tracking, "push origin loop/y", ("-c", "push.default=simple")),
                (tracking, "push origin loop/y:loop/y", UPSTREAM), (tracking, "push origin HEAD", UPSTREAM),
                (tracking, "push origin loop/new", UPSTREAM)):
            with self.subTest(command=command, options=options):
                self.assertEqual(git_says(command, state, options), [], command)

    def test_2_a_bare_push_with_no_upstream_and_every_value_of_a_repeated_setting(self):
        upstream = ON_PROJECT._replace(pushconf=((), False, "upstream", ""), bare=gate_project.bare_of(
            ((), False, "upstream", ""), "project/alpha"))
        self.refused(git_says("push", upstream, ("-c", "push.autoSetupRemote=true")), "push.autoSetupRemote")
        twice = ("-c", "remote.origin.push=refs/heads/loop/x:refs/heads/project/alpha",
                 "-c", "remote.origin.push=refs/heads/main:refs/heads/main")
        self.refused(git_says("push origin loop/x", ON_LOOP, twice), "two remote.origin.push settings")
        self.refused(git_says("push", ON_LOOP, twice), "two remote.origin.push settings, bare")

    def test_4_a_local_project_branch_made_from_the_remote_tip(self):
        for command in ("switch -- project/remoteonly", "switch project/remoteonly --",
                        "switch --no-guess --track origin/project/remoteonly",
                        "switch --no-guess -t origin/project/remoteonly",
                        "checkout --no-guess --track origin/project/remoteonly",
                        "worktree add --track ../w project/remoteonly",
                        "worktree add -b loop/z ../w project/remoteonly",  # git 2.43 makes project/remoteonly
                        "worktree add -B loop/z ../w project/remoteonly",
                        "worktree add --track -b loop/z ../w project/remoteonly"):
            with self.subTest(command=command):
                self.refused(git_says(command), command)
        for command in ("switch -- project/alpha", "switch -- loop/y", "switch --no-guess project/remoteonly",
                        "worktree add -b loop/w ../w project/alpha", "worktree add --track ../w project/alpha",
                        "worktree add --track -b loop/z ../w origin/project/remoteonly",
                        "worktree add --detach ../w project/alpha", "worktree add ../w loop/y"):
            with self.subTest(command=command):
                self.assertEqual(git_says(command), [], command)

    def test_5_a_gh_api_body_from_input_is_read_or_refused(self):
        for command in ("api repos/o/r/merges -f base=loop/y -f head=x --input project.json",
                        "api repos/o/r/merges --input project.json", "api repos/o/r/merges --input twice.json",
                        "api repos/o/r/merges -f base=loop/y -f head=x --input missing.json",
                        "api repos/o/r/merges -f base=loop/y -f head=x --input -",
                        "api repos/o/r/merges -f base=loop/y --input list.json",
                        "api repos/o/r/merges -f base=loop/y --input odd.json",
                        "api repos/o/r/merges --input loop.json --input project.json",
                        "api repos/o/r/git/refs --input ref.json", "api repos/o/r/git/refs -f ref=x --input ref.json",
                        "api -X PUT repos/o/r/contents/f --input file.json",
                        "api -X POST repos/o/r/branches/loop%2Fx/rename -f new_name=y --input missing.json"):
            with self.subTest(command=command):
                self.refused(gh_says(command), command)
        word, *args = shlex.split("api repos/o/r/merges -f base=loop/y -f head=x --input loop.json")
        self.refused(gate_project_gh.gh_refusals(word, args, ON_LOOP), "no reader for --input")
        for command in ("api repos/o/r/merges --input loop.json", "api repos/o/r/merges -f head=x --input loop.json",
                        "api repos/o/r/issues/5/comments --input comment.json",
                        "api repos/o/r/issues/5/comments --input missing.json"):
            with self.subTest(command=command):
                self.assertEqual(gh_says(command), [], command)

    def test_6_a_gh_api_write_to_the_repository_itself(self):
        for command in ("api -X DELETE repos/o/r", "api --method delete repos/o/r/", "api -XDELETE repositories/123",
                        "api -X DELETE https://api.github.com/repos/o/r", "api -X PATCH repos/o/r -f name=n",
                        "api -X PATCH repos/o/r -f default_branch=project/alpha",
                        "api -X PATCH repos/o/r -F default_branch=main", "api -X PATCH repositories/123 -f name=n",
                        "api -X PATCH repos/o/r --input name.json", "api -X PATCH repos/o/r --input missing.json",
                        "api -X PATCH repos/o/r?name=n -f description=d"):
            with self.subTest(command=command):
                self.refused(gh_says(command), command)
        for command in ("api repos/o/r", "api -X PATCH repos/o/r -f description=d",
                        "api -X PATCH repos/o/r --input about.json", "api -X DELETE repos/o/r/issues/comments/5",
                        "api -X PATCH repos/o/r/issues/5 -f title=t"):
            with self.subTest(command=command):
                self.assertEqual(gh_says(command), [], command)

    def test_7_a_graphql_comment_ends_at_a_carriage_return(self):
        hidden = "# a note\rmutation { mergePullRequest(input:{pullRequestId:\"P\"}) { clientMutationId } }"
        for query in (hidden, hidden.replace("\r", "\r\n"), "query { viewer { login } } #\r" + hidden):
            self.refused(gate_project_gh.gh_refusals("api", ["graphql", "-f", "query=" + query], ON_LOOP), query)
        noted = "# mergePullRequest\rquery { viewer { login } } # createRef"
        self.assertEqual(gate_project_gh.gh_refusals("api", ["graphql", "-f", "query=" + noted], ON_LOOP), [])

    def test_8_am_resolvemsg_takes_the_next_word(self):
        for command in ("am --resolvemsg --abort", "am --resolvemsg --quit", "am --resolvemsg --show-current-patch"):
            with self.subTest(command=command):
                self.refused(git_says(command, ON_PROJECT), command)
        self.assertEqual(git_says("am --resolvemsg --abort x.patch"), [])
        self.assertEqual(git_says("am --abort", ON_PROJECT), [])


class Settings(unittest.TestCase):
    """A -c setting is refused only when it can change which ref a command writes; every other key passes."""

    def test_9_the_18_ordinary_settings_pass(self):
        self.assertEqual(len(ORDINARY_SETTINGS), 18)
        for setting, command in ORDINARY_SETTINGS:
            with self.subTest(setting=setting, command=command):
                self.assertEqual(git_says(command, ON_LOOP, ("-c", setting)), [], setting)
                self.assertEqual(git_says(command, ON_LOOP, ("-c" + setting,)), [], setting)

    def test_9_a_setting_that_can_move_a_ref_is_refused(self):
        for setting in ("remote.origin.url=https://example.com/other.git", "remote.pushDefault=other",
                        "remote.origin.pushurl=x", "branch.loop/x.remote=other", "branch.loop/x.pushRemote=other",
                        "branch.autoSetupMerge=always", "url.https://example.com/.insteadOf=https://github.com/",
                        "url.x.pushInsteadOf=y", "include.path=/abs/cfg", "includeIf.gitdir:/x/.path=/abs/cfg",
                        "alias.st=push origin project/alpha", "core.hooksPath=hooks",
                        "rebase.instructionFormat=%s%nupdate-ref refs/heads/project/alpha",
                        "REMOTE.origin.URL=x", " push.default=matching", "push.default =matching", "nodot=1"):
            for command in ("push origin loop/x", "fetch origin", "rebase -i main", "commit -m x"):
                with self.subTest(setting=setting, command=command):
                    found = git_says(command, ON_LOOP, ("-c", setting))
                    self.assertEqual(len(found), 1, f"{setting}: {found}")
                    self.assertIn("project_step.py run", found[0])
        self.assertTrue(git_says("push origin loop/x", ON_LOOP, ("--config-env=core.autocrlf=X",)))

    def test_9_an_editor_is_refused_only_where_a_rebase_reads_its_todo_list(self):
        for setting in ("core.editor=vim", "sequence.editor=./edit.sh", "CORE.EDITOR=vim", "core.editor=true x"):
            for command in ("rebase -i main", "rebase main", "rebase --continue", "rebase --edit-todo", "pull",
                            "pull --rebase=interactive", "pull --rebase=i origin main",
                            "pull --rebase=false --rebase=interactive"):
                with self.subTest(setting=setting, command=command):
                    self.assertTrue(git_says(command, ON_LOOP, ("-c", setting)), command)
            for command in ("commit --amend", "merge project/alpha", "cherry-pick -e abc123", "pull --no-rebase", "pull -r",
                            "pull --rebase=false", "pull --rebase=interactive --rebase=merges", "revert abc123",
                            "push origin loop/x"):
                with self.subTest(setting=setting, command=command):
                    self.assertEqual(git_says(command, ON_LOOP, ("-c", setting)), [], command)
        for setting in ("core.editor=true", "sequence.editor=:"):
            self.assertEqual(git_says("rebase -i main", ON_LOOP, ("-c", setting)), [], setting)


class RealRepo(unittest.TestCase):
    """state_of reads what the rule needs from a real repo: every branch's upstream, and which words are revisions."""

    def setUp(self):
        """Make a repo with two commits on main, a project branch checked out, and a file."""
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.repo = self.folder.name
        self.git("init", "-q", "-b", "main")
        for message in ("c0", "c1"):
            self.git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m",
                     message)
        self.git("checkout", "-q", "-b", "project/demo")
        with open(os.path.join(self.repo, "f.txt"), "w", encoding="utf-8") as handle:
            handle.write("x\n")

    def git(self, *args):
        """Run git in the repo."""
        subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True)

    def test_3_a_reset_word_that_can_be_a_revision_moves_the_branch(self):
        state = gate_project.state_of(self.repo)
        for command in ("reset --hard :/c0", "reset --soft :/c0", "reset :/c0", "reset --mixed :/c0", "reset :/c0 --",
                        "reset --hard HEAD~1", "reset --hard 'HEAD^{}'", "reset --hard @~1", "reset --keep main~1",
                        "reset --hard :/not-yet-there", "reset --hard later^", "reset 'HEAD@{1}'"):
            with self.subTest(command=command):
                found = git_says(command, state)
                self.assertEqual(len(found), 1, f"{command}: {found}")
                self.assertIn("project_step.py run", found[0])
        for command in ("reset f.txt", "reset -- f.txt", "reset", "reset --hard", "reset --hard HEAD", "reset @",
                        "reset HEAD f.txt", "reset -p", "reset ../f.txt"):
            with self.subTest(command=command):
                self.assertEqual(git_says(command, state), [], command)

    def test_2_every_local_branch_carries_its_upstream(self):
        self.git("branch", "loop/y", "main")
        self.git("config", "branch.loop/y.remote", "origin")
        self.git("config", "branch.loop/y.merge", "refs/heads/project/demo")
        self.git("checkout", "-q", "-b", "loop/x", "main")
        state = gate_project.state_of(self.repo)
        self.assertEqual(state.merges, (("loop/y", "refs/heads/project/demo"),))
        self.assertTrue(git_says("push origin loop/y", state, UPSTREAM))
        self.assertEqual(git_says("push origin loop/y", state), [])
        self.git("config", "push.default", "upstream")
        self.assertTrue(git_says("push origin loop/y", gate_project.state_of(self.repo)))
        self.assertEqual(git_says("push origin loop/x", gate_project.state_of(self.repo)), [])


if __name__ == "__main__":
    unittest.main()
