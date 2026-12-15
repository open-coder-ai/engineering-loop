"""Tests for loop_gate.py fix wave 2: the push, send-pack, GraphQL, gh api, quoting, comment and secret-file bypasses."""
import json
import os
import pathlib
import sys
import unittest

import test_loop_gate_blind_spots as base
from helpers import SCRIPTS, run_script, write
from test_loop_gate_blind_spots import UNREADABLE

sys.path.insert(0, SCRIPTS)
import loop_gate  # noqa: E402
import loop_paths  # noqa: E402

PERSON = "may only be changed by a person"


class Gate(base.Blind):
    """A known repo on a loop branch whose origin is o/r, and a helper for what the hook says about a command."""

    ORIGIN = True

    def setUp(self):
        """Give the repo an origin on github.com (o/<its folder's name>) and let the hook see it as the session's project."""
        super().setUp()
        self.slug = f"o/{os.path.basename(self.repo)}"
        if self.ORIGIN:
            self.git("remote", "add", "origin", f"https://github.com/{self.slug}.git")
        self.env["CLAUDE_PROJECT_DIR"] = self.repo

    def hook(self, command, cwd=None, env=None):
        """Run the hook on a command in which o/r stands for this repo's own name on GitHub."""
        return super().hook(command.replace("o/r", self.slug).replace("O/R", self.slug.upper()), cwd=cwd, env=env)

    def refused(self, commands, says, cwd=None, silent_elsewhere=True):
        """Each command is refused with this text where the loop judges, and silent where it knows no repo."""
        for command in commands:
            self.assertIn(says, self.hook(command, cwd=cwd) or "", command)
            if silent_elsewhere:
                self.assertIsNone(self.hook(command, cwd=self.plain, env=self.unknown()), command)

    def said(self, command, cwd=None, env=None):
        """Return the hook's refusal for a command, or an empty text when it is silent."""
        return self.hook(command, cwd=cwd, env=env) or ""

    def silent(self, commands, cwd=None):
        """Each command passes the hook."""
        for command in commands:
            self.assertIsNone(self.hook(command, cwd=cwd), command)

    def check(self, event, *extra):
        """Run loop_gate.py check for an event in the repo; return (exit code, output)."""
        code, out, _ = run_script("loop_gate.py", "check", event, "--repo", self.repo, *extra, env=self.env)
        return code, out


class Ascii(unittest.TestCase):
    """GROK-6: the branch pattern reads ASCII digits only, as the wrapper's shell pattern does."""

    def test_a_full_width_digit_is_not_a_loop_branch_number(self):
        # P5a, on purpose: a name under loop/ that is no valid name is judged as a loop branch (fail closed); it is
        # a loop branch, but a full-width or Arabic digit is still not a spec number
        self.assertEqual(loop_gate.BRANCH.match("loop/１-x").group(1), "１-x")
        self.assertEqual(loop_gate.BRANCH.match("loop/١-x").group(1), "١-x")
        self.assertIsNone(loop_paths.FEATURE_BRANCH.match("loop/１-x"))
        self.assertIsNone(loop_paths.FEATURE_BRANCH.match("loop/١-x"))
        self.assertEqual(loop_gate.BRANCH.match("loop/001-export").group(1), "001-export")  # P5a: the name, was "001"


class Pushes(Gate):
    """GROK-1 and GROK-2: a push that names no refspec, and git send-pack."""

    def test_a_push_with_no_refspec_is_judged_by_the_remote_push_setting_the_command_gives(self):
        commands = ("git -c remote.origin.push=refs/heads/main:refs/heads/main push",
                    "git -c remote.origin.push=HEAD:main push origin", "git -c remote.origin.push=+HEAD:refs/heads/master push",
                    "git -c remote.origin.push=main push", "git -c remote.origin.push=refs/heads/*:refs/heads/* push",
                    "git -c remote.origin.push=: push", "git -c remote.origin.mirror=true push",
                    "git -c push.default=matching push", "git -c push.default=matching push origin",
                    "git -c push.default=upstream -c branch.loop/001-export.merge=refs/heads/main push")
        for branch in ("loop/001-export", "main"):
            self.git("checkout", "-q", branch)
            self.refused(commands, "git push")

    def test_a_push_with_no_refspec_is_judged_by_the_repos_own_configuration(self):
        for key, value in (("remote.origin.push", "refs/heads/main:refs/heads/main"), ("remote.origin.push", "HEAD:main"),
                           ("remote.origin.push", ":"), ("remote.origin.mirror", "true"), ("push.default", "matching")):
            self.git("config", key, value)
            self.refused(("git push", "git push origin", "git push -u origin"), "git push")
            self.git("config", "--unset", key)

    def test_a_push_setting_from_the_environment_is_read_like_a_c_option(self):
        self.refused(("GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=remote.origin.push GIT_CONFIG_VALUE_0=HEAD:main git push",
                      "GIT_CONFIG_PARAMETERS=\"'push.default=matching'\" git push"), "git push", silent_elsewhere=False)
        self.refused(("git --config-env=remote.origin.push=PUSHSPEC push",), UNREADABLE)

    def test_the_refusal_names_what_the_push_would_move(self):
        self.assertIn("default branch", self.said("git -c remote.origin.push=HEAD:main push"))
        self.assertIn("every matching branch", self.said("git -c push.default=matching push"))
        self.assertIn("every branch", self.said("git -c remote.origin.mirror=true push"))

    def test_the_push_settings_cannot_be_written(self):
        commands = ("git config remote.origin.push refs/heads/main:refs/heads/main", "git config push.default matching",
                    "git config --add remote.origin.push HEAD:main",
                    "git config --local remote.origin.push main", "git config --unset remote.origin.push",
                    "git config --replace-all remote.origin.push x", "git -C . config remote.upstream.push main",
                    "git config remote.origin.mirror true", "git config push.default current")
        for branch in ("loop/001-export", "main"):
            self.git("checkout", "-q", branch)
            self.refused(commands, PERSON)
            # round 6 (B2): the account's own config is refused wherever the hook runs, not only where the loop judges
            for env in (None, self.unknown()):
                self.assertIn("account git config", self.said("git config --global push.default matching", env=env))

    def test_pushes_that_stay_on_the_branch_pass(self):
        self.git("config", "push.default", "simple")
        self.silent(("git push", "git push origin", "git push origin loop/001-export", "git push -u origin HEAD",
                     "git -c push.default=simple push", "git -c push.default=current push",
                     "git -c remote.origin.push=HEAD:refs/heads/loop/001-export push",
                     "git -c remote.origin.push=refs/heads/loop/001-export:refs/heads/loop/001-export push",
                     "git config push.default", "git config --get remote.origin.push", "git config --get-all remote.origin.push",
                     "git config --list", "git config user.name", "git config push.followTags true"))
        self.git("config", "--unset", "push.default")
        self.silent(("git push", "git push origin"))

    def test_send_pack_is_judged_as_a_push(self):
        commands = ("git send-pack origin HEAD:main", "git send-pack origin main", "git send-pack origin HEAD:refs/heads/master",
                    "git send-pack --all origin", "git send-pack origin 'refs/heads/*:refs/heads/*'",
                    "git send-pack --force origin HEAD:main", "git -C . send-pack origin HEAD:main",
                    "/usr/lib/git-core/git-send-pack origin HEAD:main", "git-send-pack origin HEAD:main")
        self.git("checkout", "-q", "main")
        self.refused(commands, "default")
        self.git("checkout", "-q", "loop/001-export")
        self.refused(commands, "default")
        self.assertIn("pushed only from its own", self.said("git send-pack origin main:loop/001-export"))
        self.silent(("git send-pack origin loop/001-export", "git send-pack origin HEAD:refs/heads/loop/001-export"))

    def test_send_pack_runs_the_secret_rule_over_what_is_sent(self):
        write(self.repo, ".env", "S=1\n")
        self.commit("[001] T02: env")
        self.assertIn("secret files: .env", self.said("git send-pack origin loop/001-export"))
        self.assertIn("secret files: .env", self.said("git push origin loop/001-export"))


class GraphqlMerge(Gate):
    """GROK-3: a GraphQL merge is refused whatever pull/N its text names."""

    def test_a_decoy_pull_number_does_not_pick_the_branch(self):
        self.git("checkout", "-q", "main")
        self.env.update({"FAKE_GH_HEAD": "feature/x", "FAKE_GH_BASE": "side"})
        decoy = "https://github.com/o/r/pull/7"
        for name in ("mergePullRequest", "enablePullRequestAutoMerge", "enqueuePullRequest"):
            command = f"gh api graphql -f query='mutation {{ {name}(input: {{pullRequestId: \"PR_x\"}}) {{ x }} }}' -f note={decoy}"
            self.refused((command, command.replace("graphql", "/graphql"), f"gh api graphql -f query='{name} pull/7'"),
                         UNREADABLE)
        self.env["FAKE_GH_BASE"] = "main"
        self.assertIn(UNREADABLE, self.said(f"gh api graphql -f query='mutation {{ mergePullRequest }}' -f n={decoy}"))

    def test_a_graphql_merge_from_a_folder_outside_the_repo_is_refused_when_the_loop_knows_a_repo(self):
        command = "gh api graphql -f query='mutation { mergePullRequest(input: {pullRequestId: \"PR_x\"}) { x } }'"
        self.assertIn(UNREADABLE, self.said(command, cwd=self.tools))
        self.assertIsNone(self.hook(command, cwd=self.plain, env=self.unknown()))


class ChecksAndStatuses(Gate):
    """GROK-5 (open part): no agent writes a status, a check run or a check suite, or resolves a review thread."""

    WRITES = ("gh api repos/o/r/statuses/abc123 -f state=success", "gh api -X POST repos/o/r/statuses/abc -f state=success",
              "gh api repos/o/r/check-runs -f name=ci -f head_sha=abc", "gh api -X PATCH repos/o/r/check-runs/9 -f status=completed",
              "gh api -X POST repos/o/r/check-suites -f head_sha=abc", "gh api -X PATCH repos/o/r/check-suites/preferences",
              "gh api --method POST repos/o/r/statuses/abc --input body.json",
              "gh api graphql -f query='mutation { resolveReviewThread(input: {threadId: \"T\"}) { x } }'",
              "gh api graphql -f query='mutation { resolvePullRequestReviewThread(input: {threadId: \"T\"}) { x } }'",
              "gh api graphql -f query='mutation { unresolveReviewThread(input: {threadId: \"T\"}) { x } }'",
              "gh api graphql -f query='mutation { createCheckRun(input: {name: \"x\"}) { x } }'")

    def test_the_writes_are_refused_in_a_known_repo_and_silent_elsewhere(self):
        rest = tuple(command for command in self.WRITES if "graphql" not in command)
        self.refused(rest, "no agent does that")
        for command in set(self.WRITES) - set(rest):  # EL-GATE-GH: a GraphQL mutation is refused in every folder
            self.assertIn("no agent does that", self.said(command), command)
            self.assertIn("graphql mutation", self.said(command, cwd=self.plain, env=self.unknown()), command)

    def test_reads_pass(self):
        self.silent(("gh api repos/o/r/commits/abc/status", "gh api repos/o/r/commits/abc/check-runs", "gh api repos/o/r/check-runs/9",
                     "gh api -X GET repos/o/r/statuses/abc", "gh api repos/o/r/statuses/abc --jq .state",
                     "gh api graphql -f query='query { repository(owner: \"o\", name: \"r\") { pullRequest(number: 1) { "
                     "reviewThreads(first: 5) { nodes { isResolved } } } } }'", "gh pr checks", "gh run rerun --failed"))

    def test_a_write_to_a_known_repo_named_from_a_folder_outside_it_is_refused(self):
        self.assertIn("no agent does that", self.said("gh api repos/o/r/statuses/abc -f state=success", cwd=self.tools))
        self.assertIsNone(self.hook("gh api repos/x/y/statuses/abc -f state=success", cwd=self.tools))


class OutsideTheRepo(Gate):
    """CARBON-1: gh names the repo with -R, a URL or a repos/ path, so it is judged whatever its folder."""

    def setUp(self):
        """A pull request from another branch into main, asked of the stand-in gh."""
        super().setUp()
        self.env.update({"FAKE_GH_HEAD": "feature/x", "FAKE_GH_BASE": "main"})

    MERGES = ("gh pr merge 5 -R o/r", "gh pr merge 5 --repo o/r --squash", "gh -R o/r pr merge 5", "gh pr merge 5 --repo=o/r",
              "gh pr merge https://github.com/o/r/pull/5", "gh api -X PUT repos/o/r/pulls/5/merge",
              "gh api --method PUT https://api.github.com/repos/o/r/pulls/5/merge",
              "gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=abc", "gh api -X POST repos/o/r/merges -f base=main -f head=x",
              "gh api -X PUT repos/o/r/contents/a.txt -f message=m -f content=YQ==",
              "cd / && gh pr merge 5 -R o/r", "cd /var && gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=a")

    def test_a_merge_or_default_branch_write_to_a_known_repo_is_refused_from_any_folder(self):
        for cwd in (self.tools, self.plain):
            for command in self.MERGES:
                self.assertTrue(self.hook(command, cwd=cwd), (cwd, command))
        self.assertIn("Only a person merges into it", self.said("gh pr merge 5 -R o/r", cwd=self.tools))
        self.assertIn("default-merge", self.said("gh api -X PATCH repos/o/r/git/refs/heads/main -f sha=a", cwd=self.tools))
        for command in self.MERGES:
            answer = self.hook(command, cwd=self.plain, env=self.unknown())
            if "/git/refs" in command or "/merges " in command:  # EL-GATE2: refused for any repo, known or not
                self.assertIn("no agent writes", answer or "", command)
            else:
                self.assertIsNone(answer, command)

    def test_gh_repo_from_the_environment_is_read_like_dash_r(self):
        for command in ("GH_REPO=o/r gh pr merge 5", "env GH_REPO=o/r gh pr merge 5", "export GH_REPO=o/r; gh pr merge 5",
                        "GH_REPO=o/r gh api -X PUT repos/o/r/pulls/5/merge"):
            self.assertTrue(self.hook(command, cwd=self.tools), command)
        env = dict(self.env, GH_REPO=self.slug)
        self.assertTrue(self.hook("gh pr merge 5", cwd=self.tools, env=env))
        self.silent(("GH_REPO=other/repo gh pr merge 5", "GH_REPO=o/r gh pr merge 5 -R other/repo"), cwd=self.tools)

    def test_the_repo_is_found_from_the_saved_links_too(self):
        home = self.env["ENGINEERING_LOOP_HOME"]
        env = {"ENGINEERING_LOOP_HOME": home, "PATH": self.env["PATH"], "FAKE_GH_LOG": self.env["FAKE_GH_LOG"],
               "FAKE_GH_HEAD": "feature/x", "FAKE_GH_BASE": "main"}
        code, out, err = run_script("loop_paths.py", "set", "--specs", self.specs, "--repo", self.repo, env=env)
        self.assertEqual(code, 0, out + err)
        self.assertIn("Only a person merges into it", self.hook("gh pr merge 5 -R o/r", cwd=self.tools, env=env) or "")

    def test_other_repos_other_branches_and_reads_pass(self):
        self.silent(("gh pr merge 5 -R other/repo", "gh api -X PUT repos/x/y/pulls/5/merge", "gh pr view 5 -R o/r",
                     "gh api repos/o/r/git/refs/heads/main", "gh api repos/o/r/pulls/5", "gh pr list -R o/r",
                     "gh issue view 5 -R o/r"), cwd=self.tools)
        self.assertIn("no agent writes", self.said("gh api -X PATCH repos/o/r/git/refs/heads/topic -f sha=a",
                                                   cwd=self.tools))  # EL-GATE2: any git ref write is refused
        self.git("checkout", "-q", "main")
        self.env["FAKE_GH_BASE"] = "project/demo"
        self.silent(("gh pr merge 5 -R o/r", "gh api -X PUT repos/o/r/pulls/5/merge"), cwd=self.tools)

    def test_files_a_gh_api_reads_are_read_from_the_folder_it_runs_in(self):
        write(self.tools, "body.json", json.dumps({"base": "main", "head": "x"}))
        self.assertIn("default-merge", self.said("gh api -X POST repos/o/r/merges --input body.json", cwd=self.tools))


class ApiPaths(Gate):
    """CARBON-2: how gh api is read: GraphQL paths, repeated -X, createCommitOnBranch, encoded and slashed paths."""

    def setUp(self):
        """A pull request from another branch into main."""
        super().setUp()
        self.env.update({"FAKE_GH_HEAD": "feature/x", "FAKE_GH_BASE": "main"})

    def test_graphql_is_read_whatever_its_path(self):
        merge = "-f query='mutation { mergePullRequest(input: {pullRequestId: \"PR_x\"}) { x } }'"
        approve = "-f query='mutation { addPullRequestReview(input: {event: APPROVE}) { x } }'"
        review = "-f query='mutation { submitPullRequestReview(input: {event: COMMENT}) { x } }'"
        refs = "-f query='mutation { updateRef(input: {refId: \"r\"}) { x } }'"
        for path in ("graphql", "/graphql", "graphql/", "https://api.github.com/graphql", "https://ghe.example/api/graphql",
                     "graphql?x=1", "%67raphql"):
            self.assertIn(UNREADABLE, self.said(f"gh api {path} {merge}"), path)
            self.assertIn("default-merge", self.said(f"gh api {path} {refs}"), path)
            self.assertIn("no agent approves", self.said(f"gh api {path} {approve}", cwd=self.plain, env=self.unknown()), path)
            self.assertIn("posts a review", self.said(f"gh api {path} {review}", cwd=self.plain, env=self.unknown()), path)

    def test_the_last_method_is_the_one_gh_uses(self):
        for command in ("gh api -X GET -X PUT repos/o/r/pulls/5/merge", "gh api --method GET -X PUT repos/o/r/pulls/5/merge",
                        "gh api -XGET -XPUT repos/o/r/pulls/5/merge", "gh api -X GET --method=PUT repos/o/r/pulls/5/merge",
                        "gh api -X GET -X PATCH repos/o/r/git/refs/heads/main -f sha=a",
                        "gh api -X GET -X POST repos/o/r/merges -f base=main"):
            self.assertIn("default-merge" if "pulls" not in command else "Only a person merges", self.hook(command) or "", command)
        self.silent(("gh api -X PUT -X GET repos/o/r/pulls/5/merge", "gh api -X PATCH -X GET repos/o/r/git/refs/heads/main"))
        reviews = "repos/o/r/pulls/5/reviews"
        self.assertIn("posts a review", self.said(f"gh api -X GET -X POST {reviews}", cwd=self.plain, env=self.unknown()))
        self.assertIsNone(self.hook(f"gh api -X POST -X GET {reviews}", cwd=self.plain, env=self.unknown()))

    def test_create_commit_on_branch_is_a_write_to_its_branch(self):
        def mutation(branch):
            return ("gh api graphql -f query='mutation { createCommitOnBranch(input: {branch: {repositoryNameWithOwner: "
                    f"\"o/r\", branchName: \"{branch}\"}}, message: {{headline: \"m\"}}, expectedHeadOid: \"abc\"}}) {{ x }} }}'")
        for branch in ("main", "master", "refs/heads/main"):
            self.assertIn("default-merge", self.said(mutation(branch)), branch)
        # EL-GATE-GH: any other branch, and any folder, is refused too: every GraphQL mutation is
        self.assertIn("graphql mutation", self.said(mutation("topic")))
        self.assertIn("graphql mutation", self.said(mutation("main"), cwd=self.plain, env=self.unknown()))

    def test_encoded_and_slashed_paths_are_matched_like_the_plain_ones(self):
        refused = ("gh api -X PATCH repos/o/r/git/refs/heads%2Fmain -f sha=a", "gh api -X PATCH repos/o/r/git/refs/heads%2fmain -f sha=a",
                   "gh api -X PATCH repos/o/r/git/refs/heads/main/ -f sha=a", "gh api -X PATCH repos/o/r/git/refs%2Fheads%2Fmain -f sha=a",
                   "gh api -X PATCH /repos/o/r/git/refs/heads/main -f sha=a",
                   "gh api -X PATCH https://api.github.com/repos/o/r/git/refs/heads/main/ -f sha=a",
                   "gh api -X PATCH repos/o/r/git/refs/heads/%6Dain -f sha=a", "gh api -X POST repos/o/r/merges/ -f base=main -f head=x",
                   "gh api -X POST repos//o/r/merges -f base=main", "gh api -X PUT repos/o/r/contents/a.txt/ -f message=m",
                   "gh api -X POST repos/o/r/git/refs/ -f ref=refs/heads/main -f sha=a",
                   "gh api -X PUT repos/o/r/pulls/5/merge/", "gh api -X PUT repos/o/r/pulls/5%2Fmerge")
        for command in refused:
            self.assertTrue(self.hook(command), command)
        self.silent(("gh api repos/o/r/git/refs/heads%2Fmain", "gh api repos/o/r/merges/"))
        for command in ("gh api -X PATCH repos/o/r/git/refs/heads%2Ftopic -f sha=a",  # EL-GATE2: refused whatever the ref
                        "gh api -X POST repos/o/r/merges/ -f base=topic -f head=x"):
            self.assertIn("no agent writes", self.hook(command) or "", command)


class Quoting(Gate):
    """CARBON-3: $'...' and $"..." are not read, so a git or gh command with one is refused where the loop judges."""

    def test_ansi_c_and_locale_quoting_in_a_git_or_gh_command_is_refused(self):
        commands = ("git push origin HEAD:$'main'", "git push origin HEAD:$\"main\"", "git commit $'--no-verify' -m x",
                    "git commit -m x $'--no-verify'", "git $'push' origin HEAD:main",
                    "gh pr merge $'5' -R o/r", "gh $'pr' merge 5", "git commit -m $\"x\"",
                    "echo hi && git push origin HEAD:$'ma\\x69n'")
        self.refused(commands, UNREADABLE)
        self.refused(("git push $'--delete' origin x", "git -C $'.' status"), UNREADABLE, silent_elsewhere=False)

    def test_a_push_to_a_ref_in_a_known_repo_is_refused_off_a_loop_branch_too(self):
        self.git("checkout", "-q", "main")
        self.refused(("git push origin HEAD:$'main'", "git push origin $'main'"), UNREADABLE)

    def test_a_message_and_other_commands_pass(self):
        self.silent(("git commit -m $'line one\\nline two'", "git commit --message $'a\\tb'", "echo $'a\\tb'",
                     "printf $'%s\\n' x", "git log --format=%h", "git commit -m \"it costs $5\"", "echo '$'\"'\"'x'",
                     "git commit -m 'a $'", "python3 -c $'print(1)'"))
        self.assertIsNone(self.hook("git push origin HEAD:$'main'", cwd=self.tools))


class Comments(Gate):
    """V2 F1: a # comment is not a command, an apostrophe in it opens no quote, and what cannot be read is refused."""

    def test_an_apostrophe_in_a_comment_does_not_hide_the_commands_after_it(self):
        self.dirty()
        for comment in ("# don't push yet", "# it's \"fine\"", "# \"", "  # a ' b", "echo hi # don't"):
            for command in ("git commit --no-verify -am x", "git commit -m x"):
                text = f"{comment}\n{command}"
                self.refused((text,), "skips git hooks" if "verify" in command else "spec first")

    def test_a_comment_after_a_command_and_in_a_substitution_is_a_comment(self):
        self.dirty()
        self.refused(("git commit -m x # it's here", "echo $(git commit -m x # don't\n)", "echo \"$(\n# don't\ngit commit -m x\n)\"",
                      "git add -A; # nope's\ngit commit -m x", "x=`git commit -m x`"), "spec first")
        self.refused(("# it's\ngh pr merge 12 --merge",), "could not find which branch")

    def test_a_heredoc_marker_in_a_comment_hides_nothing(self):
        self.dirty()
        self.refused(("# cat <<EOF\ngit commit -m x\nEOF", "echo hi # <<EOF\ngit commit -m x\nEOF"), "spec first")

    def test_a_hash_that_is_not_a_comment_is_still_text(self):
        self.dirty()
        self.refused(("git commit -m \"# not a comment\"", "git commit -m '#x' -m y", "git commit -m a#b", "echo ${#PATH}; git commit -m x",
                      "echo $#; git commit -m x"), "spec first")
        self.silent(("echo a # git commit -m x", "# git commit -m x", "ls # it's", "git status # it's", "echo \"# git commit\"",
                     "git add -A # stage it's work\ngit status", "# it's a note\ngit status\ngit log --oneline -3"))

    def test_a_commit_message_in_a_heredoc_with_an_apostrophe_and_a_hash_passes(self):
        self.silent(("git commit -m \"$(cat <<'EOF'\n[001] T01: it's done\n# not a comment\nEOF\n)\"",
                     "git commit -F - <<'EOF'\nit's # here\nEOF", "git commit -m 'it'\"'\"'s' # note"))

    def test_quoting_that_cannot_be_read_is_refused_instead_of_split_on_spaces(self):
        for command in ("git commit -m \"unfinished", "git push origin 'HEAD:main", "echo a'b; git status",
                        "gh pr merge 5 \"'"):
            self.refused((command,), UNREADABLE)
        self.silent(("echo it's not here", "git status", "echo \"unfinished"))


class Escapes(Gate):
    """Review round: an escaped character before a # leaves it inside the word, so the commands after it are read."""

    def test_an_escaped_separator_or_space_before_a_hash_is_not_a_comment(self):
        for head in ("echo a\\ #x", "echo \\&#x", "echo \\;#", "echo a\\|#x", "echo a\\\n#x"):
            self.refused((f"{head}; git push origin HEAD:main",), "default branch")
        self.refused(("echo a\\\\;#x\ngit push origin HEAD:main",), "default branch")
        self.silent(("echo a\\\\ #x; git status", "echo a # x", "echo a #x; git status"))
        self.refused(("echo a #x\ngit push origin HEAD:main",), "default branch")


class ConfigFiles(Gate):
    """Review round (GROK-1): a push with no refspec under config files the gate cannot read."""

    def test_a_refspec_less_push_that_moves_the_config_files_is_refused(self):
        for setting in ("GIT_CONFIG_GLOBAL=f", "GIT_CONFIG_SYSTEM=f", "HOME=d", "XDG_CONFIG_HOME=d", "GIT_CONFIG_NOSYSTEM=1"):
            self.refused((f"{setting} git push", f"{setting} git push origin", f"export {setting}; git push"), UNREADABLE,
                         silent_elsewhere=False)
            for command in (f"{setting} git push origin loop/001-export", f"{setting} git status"):
                self.assertIn("VAR=value assignment", self.said(command), command)
        for command in ("GIT_DIR=.git git push", "GIT_DIR=.git git push origin loop/001-export", "export GIT_DIR=.git; git push"):
            self.assertIn("VAR=value assignment", self.said(command), command)
        self.silent(("git push",))


class CurrentBranch(Gate):
    """Review round: a push of the branch the repo is on, named by a substitution, is judged as that push."""

    FORMS = ("git branch --show-current", "git rev-parse --abbrev-ref HEAD", "git symbolic-ref --short HEAD")

    def test_the_three_current_branch_forms_pass_on_a_loop_branch(self):
        for form in self.FORMS:
            self.silent((f'git push -u origin "$({form})"', f"git push -u origin $({form})", f"git push origin `{form}`",
                         f'git push origin "$( {form} )"'))

    def test_other_substitutions_and_a_refspec_built_from_one_are_refused(self):
        self.refused(('git push origin "$(git branch --show-current):main"',), "default branch")
        self.refused(("git push origin $(echo main)", 'git push origin "$(git branch --show-current; echo main)"',
                      "git push origin `echo main`", 'git push origin "$(git branch --list)"'), UNREADABLE)

    def test_a_current_branch_push_on_the_default_branch_is_judged_like_a_plain_push(self):
        self.git("checkout", "-q", "main")
        plain = self.said("git push origin main")
        self.assertIn("default branch", plain)
        for form in self.FORMS:
            self.assertEqual(self.said(f'git push origin "$({form})"'), plain, form)


class Unseen(Gate):
    """Review round: a GraphQL query or a push refspec that stdin or a substitution builds is refused."""

    def test_a_query_or_refspec_the_gate_cannot_see_is_refused(self):
        commands = ("gh api graphql --input - <<'EOF'\n{}\nEOF", "echo '{}' | gh api graphql --input -",
                    "gh api graphql --input=- < q.json", "gh api graphql -f query=@-  < q.graphql",
                    "gh api graphql -f query=$(cat q.graphql)", "gh api graphql -f \"query=`cat q.graphql`\"",
                    "git push origin HEAD:$(echo main)", "git push origin \"HEAD:`echo main`\"")
        self.refused(commands, UNREADABLE)

    def test_json_escapes_in_an_input_file_are_decoded_before_matching(self):
        query = "mutation { mergePullRequest(input: {pullRequestId: \"x\"}) { x } }"
        write(self.repo, "q.json", json.dumps({"query": query.replace("merge", "\\u006derge")}).replace("\\\\u", "\\u"))
        self.assertIn("\\u006d", pathlib.Path(os.path.join(self.repo, "q.json")).read_text(encoding="utf-8"))
        self.refused(("gh api graphql --input q.json",), UNREADABLE)
        write(self.repo, "ok.json", json.dumps({"query": "{ viewer { login } }"}))
        self.silent(("gh api graphql --input ok.json", "gh api graphql -f query='{ viewer { login } }'"))

    def test_the_loops_own_commands_pass(self):
        self.silent(("git push origin HEAD", "git push -u origin loop/001-export", "git push", "git status", "git fetch origin",
                     "gh pr view 12", "gh pr checks", "gh api user --jq .login", "gh api graphql -f query='{ viewer { login } }'",
                     "gh api repos/o/r/pulls/5/comments --jq '.[].body'", "git log --oneline -3"))
        self.assertIn("VAR=value assignment", self.said("HOME=/x git status"))


class SecretNames(Gate):
    """Review round: key-like names are secrets, source files that start with a key name are not."""

    def test_key_names_are_secrets_and_source_files_are_not(self):
        self.assertEqual(loop_gate.secret_paths(["id_rsa", "id_rsa_prod", "id_ed25519", "id_ed25519_sk", "id_rsa_backup",
                                                 "ID_DSA", "id_rsa.pub", "id_ed25519_sk.pub", "id_ecdsa_sk.pub"]),
                         ["id_rsa", "id_rsa_prod", "id_ed25519", "id_ed25519_sk", "id_rsa_backup", "ID_DSA"])
        self.assertEqual(loop_gate.secret_paths(["id_rsa_utils.py", "id_rsa.md", "id_ed25519_tool.js", "src/id_rsa_test.py",
                                                 "id_card.txt"]), [])
        write(self.repo, "id_rsa_utils.py", "x = 1\n")
        self.silent(("git add -A && git commit -m x",))
        write(self.repo, "id_rsa", "k\n")
        self.assertIn("secret files: id_rsa", self.said("git add -A && git commit -m x"))


class SecretFiles(Gate):
    """CARBON-4: untracked secret files that git add would stage, and secret files in what is pushed or merged."""

    def test_git_add_that_stages_an_untracked_secret_is_refused_with_the_commit_in_the_same_command(self):
        write(self.repo, ".env", "S=1\n")
        write(self.repo, "src/id_rsa", "k\n")
        write(self.repo, "src/app.py", "x = 1\n")
        for command in ("git add -A && git commit -m x", "git add . && git commit -m x", "git add --all && git commit -m x",
                        "git add src && git commit -m x", "git add -f .env && git commit -m x", "git add -A; git commit -am x",
                        "git add -A && git commit -m x && git push origin HEAD", "git -C . add -A && git -C . commit -m x",
                        "git add 'src/*' && git commit -m x", "git add :/ && git commit -m x", "git add .env"
                        " && git commit -m x"):
            self.assertIn("secret files:", self.hook(command) or "", command)
            self.assertIsNone(self.hook(command, cwd=self.plain, env=self.unknown()), command)
        self.assertIn(".env", self.said("git add -A && git commit -m x"))
        self.assertIn("src/id_rsa", self.said("git add -A && git commit -m x"))

    def test_other_adds_and_commits_pass(self):
        write(self.repo, ".env", "S=1\n")
        write(self.repo, ".env.example", "S=\n")
        write(self.repo, "src/app.py", "x = 1\n")
        self.silent(("git add -A", "git add .", "git add src/app.py && git commit -m x", "git add .env.example && git commit -m x",
                     "git add -u && git commit -m x", "git add -A && git status", "git add src/app.py .env.example && git commit -m x"))
        write(self.repo, ".gitignore", ".env\n")
        os.remove(os.path.join(self.repo, ".env.example"))
        self.silent(("git add -A && git commit -m x", "git add . && git commit -m x"))
        self.git("checkout", "-q", "main")
        write(self.repo, ".env", "S=1\n")
        self.silent(("git add -A && git commit -m x",))

    def secret_commit(self, name=".env"):
        """Commit a secret-named file on the branch, as an agent would that skipped the hook."""
        write(self.repo, name, "S=1\n")
        return self.commit(f"[001] T02: add {name}")

    def test_a_secret_file_in_what_is_pushed_or_opened_is_refused(self):
        self.assertEqual(self.check("push")[0], 0)
        self.secret_commit()
        for event in ("push", "pr"):
            code, out = self.check(event)
            self.assertEqual(code, 1, (event, out))
            self.assertIn("secret files: .env", out)
        self.assertIn("secret files: .env", self.check("merge", "--base", "project/demo")[1])
        self.assertIn("secret files: .env", self.said("git push origin loop/001-export"))
        self.assertIn("secret files: .env", self.said("git push -u origin HEAD"))

    def test_a_secret_added_and_removed_again_is_still_in_what_is_pushed(self):
        self.secret_commit("server.pem")
        self.git("rm", "-q", "server.pem")
        self.commit("[001] T02: remove it")
        self.assertIn("secret files: server.pem", self.check("push")[1])

    def test_example_files_and_a_secret_that_was_already_on_the_default_branch_pass(self):
        self.secret_commit(".env.example")
        self.assertEqual(self.check("push")[0], 0)
        self.git("checkout", "-q", "main")
        write(self.repo, "credentials.json", "{}\n")
        self.commit("a person committed it")
        self.git("checkout", "-q", "loop/001-export")
        self.git("merge", "-q", "--no-edit", "main")
        self.assertEqual(self.check("push")[0], 0, self.check("push")[1])

    def test_the_key_names_with_a_suffix_are_secrets(self):
        self.assertEqual(loop_gate.secret_paths(["id_rsa.pub", "a/id_ed25519_sk", "id_ecdsa_sk.pub", "id_dsa", "id_ed25519",
                                                 "ID_RSA.PUB", "id_rsa_backup"]),
                         ["a/id_ed25519_sk", "id_dsa", "id_ed25519", "id_rsa_backup"])
        self.assertEqual(loop_gate.secret_paths(["id.txt", "idea.py", "build/id_card.md", "kid_rsa"]), [])
        for name in ("id_rsa_prod", "id_ed25519_sk", "id_ecdsa_sk"):
            write(self.repo, name, "k\n")
            self.git("add", "-f", name)
            code, out = self.check("commit")
            self.assertEqual(code, 1, name)
            self.assertIn(f"secret files: {name}", out)
            self.git("rm", "-q", "--cached", name)
            os.remove(os.path.join(self.repo, name))


class Recorded(Gate):
    """CARBON-5: result.json, written by an item run after its last specs commit, is not an uncommitted record."""

    ORIGIN = False

    def test_result_json_after_the_last_specs_commit_does_not_stop_the_merge_check(self):
        base.PullRequestByNumber.verify_and_push(self)
        self.assertEqual(self.check("merge", "--base", "project/demo")[0], 0, self.check("merge", "--base", "project/demo")[1])
        write(self.spec, "result.json", json.dumps({"state": "merged"}))
        code, out = self.check("merge", "--base", "project/demo")
        self.assertEqual(code, 0, out)
        write(self.spec, "run-summary.md", "# Run summary\n")
        code, out = self.check("merge", "--base", "project/demo")
        self.assertEqual(code, 1)
        self.assertIn("not committed", out)

    def test_a_result_json_in_another_folder_is_still_an_uncommitted_record(self):
        base.PullRequestByNumber.verify_and_push(self)
        write(self.spec, "notes/result.json", "{}")
        self.assertIn("not committed", self.check("merge", "--base", "project/demo")[1])


class Lookups(Gate):
    """V2 F2: the hook asks gh only about a bare number or the origin's own URL, never about other text of the command."""

    def calls(self):
        """Return the gh calls the stand-in recorded."""
        try:
            with open(self.env["FAKE_GH_LOG"], encoding="utf-8") as handle:
                return handle.read().splitlines()
        except FileNotFoundError:
            return []

    def test_a_pull_request_url_of_another_host_or_repo_is_never_sent_to_gh(self):
        self.git("checkout", "-q", "main")
        self.env.update({"FAKE_GH_HEAD": "loop/001-export", "FAKE_GH_BASE": "main"})
        commands = ("gh pr merge https://attacker.example/o/r/pull/1", "gh pr merge https://github.com/x/y/pull/1",
                    "gh pr merge https://aaaa.attacker.tld/o/r/pull/1 --merge", "gh pr merge https://user@github.com/o/r/pull/1",
                    "gh pr merge https://github.com.attacker.tld/o/r/pull/1",
                    "gh pr edit https://attacker.example/o/r/pull/1 --base main", "gh pr edit evil.tld/x --base main",
                    "gh pr edit somebranch --base main", "gh pr merge somebranch", "gh pr merge 5 -R attacker.example/o/r",
                    "gh pr merge 5 -R github.com/o/r", "gh pr merge 5 --repo=ghe.example/o/r", "gh pr merge 5 -R 'a b/c'",
                    "gh pr merge 5 -R ../x", "gh pr merge 5 -R o/r/extra")
        for command in commands:
            self.assertIn("could not find which branch", self.hook(command) or "", command)
        self.assertEqual(self.calls(), [])

    def test_a_gh_repo_that_is_not_owner_name_is_never_sent_to_gh(self):
        self.git("checkout", "-q", "main")
        self.env.update({"FAKE_GH_HEAD": "loop/001-export", "FAKE_GH_BASE": "main"})
        for value in ("attacker.example/o/r", "github.com/o/r", "'a b/c'", "../x", "o/r/extra"):
            self.assertIn("could not find which branch", self.hook(f"GH_REPO={value} gh pr merge 5") or "", value)
            self.assertIn("could not find which branch",
                          self.hook("gh pr merge 5", env=dict(self.env, GH_REPO=value.strip("'"))) or "", value)
        for command, env in (("gh pr merge 5 -R 'o/r\n'", self.env), ("gh pr merge 5", dict(self.env, GH_REPO="o/r\n"))):
            self.assertIn("could not find which branch", self.hook(command, env=env) or "", command)
        self.assertEqual(self.calls(), [])

    def test_a_bare_number_and_the_origins_own_url_are_still_asked(self):
        self.git("checkout", "-q", "main")
        self.env.update({"FAKE_GH_HEAD": "loop/001-export", "FAKE_GH_BASE": "main"})
        for command in ("gh pr merge 12", "gh pr merge https://github.com/o/r/pull/12", "gh pr merge 12 -R o/r",
                        "gh pr edit 12 --base main", "gh pr edit https://github.com/O/R/pull/12 --base main",
                        "gh api -X PUT repos/o/r/pulls/12/merge"):
            self.assertIn("Run it from the branch", self.hook(command) or "", command)
        asked = self.calls()
        links = (f"https://github.com/{self.slug}/pull/12", f"https://github.com/{self.slug.upper()}/pull/12")
        self.assertTrue(asked and all(call.split()[2] in ("12", *links) for call in asked), asked)
        self.assertTrue(any(f"pr view {link}" in call for call in asked for link in links), asked)

    def test_a_loop_branch_named_in_an_edit_is_read_without_asking_gh(self):
        self.env.update({"FAKE_GH_HEAD": "loop/001-export", "FAKE_GH_BASE": "main"})
        self.hook("gh pr edit loop/001-export --base main")
        self.assertEqual([call for call in self.calls() if "loop/001-export" in call], [])

    def test_numbers_are_ascii_digits(self):
        self.git("checkout", "-q", "main")
        self.env.update({"FAKE_GH_HEAD": "loop/001-export"})
        self.assertIn("could not find which branch", self.hook("gh pr merge １２") or "")
        self.assertEqual(self.calls(), [])


if __name__ == "__main__":
    unittest.main()
