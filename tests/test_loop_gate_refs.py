"""Tests for loop_gate.py's refusals of loop ref rewrites, gh approvals and aliases, and commands it runs or cannot read."""
import os
import unittest

import test_loop_gate_blind_spots as base
from helpers import skill_text, write

JUDGE = "cannot judge"
REWRITE = "rewrites"
APPROVE = "no agent approves"
BUILT = "script built at run time"


class Refs(base.Blind):
    """V1A-1: commits made where the gate cannot judge them, and rewrites of a loop branch."""

    def off_branch(self, detached=True):
        """Leave the loop branch: detach HEAD there, or go back to main; loop/001-export still exists."""
        self.git("checkout", "-q", *(["--detach"] if detached else ["main"]))

    def test_a_commit_pull_merge_or_rebase_off_a_loop_branch_passes_while_a_loop_branch_exists(self):
        """V1A-1: correct work on main, on project/x or on a detached HEAD is never refused for a loop branch's sake."""
        commands = ("git commit -m x", "git commit --allow-empty -m x", "git merge other", "git merge origin/main",
                    "git cherry-pick abc", "git revert abc", "git am p.patch", "git rebase main", "git pull",
                    "git pull --rebase", "git pull origin main", "git pull --ff-only", "git merge --ff-only origin/main")
        self.git("checkout", "-q", "-b", "project/x", "main")
        for place in (["main"], ["project/x"], ["--detach"]):
            self.git("checkout", "-q", *place)
            for command in commands:
                self.assertIsNone(self.hook(command), (place, command))
        self.git("checkout", "-q", "main")
        self.assertIsNone(self.hook("git add -A && git commit -m 'Add Chock guardrails'"))

    def test_rewriting_a_loop_ref_is_refused_from_any_branch(self):
        commands = (
            "git branch -f loop/001-export HEAD", "git branch --force loop/001-export abc", "git branch -M loop/001-export",
            "git branch -m loop/001-export other", "git branch -m other loop/001-export", "git branch -D loop/001-export",
            "git branch -d loop/001-export", "git branch -C other loop/001-export", "git branch -fu origin/x loop/001-export",
            "git checkout -B loop/001-export", "git checkout -Bloop/001-export abc", "git switch -C loop/001-export",
            "git switch --force-create loop/001-export", "git symbolic-ref HEAD refs/heads/loop/001-export",
            "git symbolic-ref refs/heads/loop/001-export refs/heads/other", "git update-ref refs/heads/loop/001-export abc",
            "git update-ref -d refs/heads/loop/001-export", "git update-ref --stdin",
            "git fetch origin +abc:refs/heads/loop/001-export", "git fetch origin abc:loop/001-export",
            "git push . other:refs/heads/loop/001-export",
            "git push origin other:loop/001-export",
            "git push origin :loop/001-export", "git push origin :refs/heads/loop/001-export",
            "git push --delete origin loop/001-export", "git push -d origin loop/001-export",
            "git push origin --delete refs/heads/loop/001-export", "git push -fd origin loop/001-export",
            "git worktree add -b loop/001-export ../wt main", "git worktree add -B loop/001-export ../wt main",
            "git worktree add -Bloop/001-export ../wt origin/main", "git worktree add ../wt -b loop/002-new",
        )
        for detached in (None, True, False):
            if detached is not None:
                self.off_branch(detached)
            for command in commands:
                self.assertTrue(self.hook(command), command)
                self.assertIsNone(self.hook(command, cwd=self.plain, env=self.unknown()), command)
        self.off_branch(False)
        self.assertIn(REWRITE, self.hook("git branch -f loop/001-export HEAD"))
        self.assertIn("pushed only from its own", self.hook("git push origin other:loop/001-export"))

    def test_the_branch_commands_that_read_or_create_loop_refs_pass(self):
        self.off_branch(False)
        for command in ("git branch", "git branch -a", "git branch --list 'loop/*'", "git branch loop/002-new",
                        "git branch -f other HEAD", "git branch -m other renamed", "git branch -D other",
                        "git checkout -b loop/002-new", "git switch -c loop/002-new", "git checkout -B other",
                        "git symbolic-ref HEAD", "git symbolic-ref --short HEAD", "git update-ref refs/heads/other abc",
                        "git push origin loop/001-export", "git push -u origin loop/001-export",
                        "git fetch origin main:main", "git fetch origin loop/001-export",
                        "git worktree add ../wt other", "git worktree add ../wt loop/001-export",
                        "git worktree add -b feature ../wt main", "git worktree list"):
            self.assertIsNone(self.hook(command), command)

    def test_a_loop_ref_rewrite_by_alias_or_script_is_read(self):
        self.git("config", "alias.bf", "branch -f")
        self.assertIn(REWRITE, self.hook("git bf loop/001-export HEAD") or "")
        self.assertIn(REWRITE, self.hook("git -c alias.zz='branch -D' zz loop/001-export") or "")
        self.assertIn(REWRITE, self.hook("sh -c 'git branch -f loop/001-export HEAD'") or "")

    def test_the_loops_own_git_commands_are_still_allowed(self):
        """Each git and gh command the run, verify and ship skills tell the agent to run passes the gate."""
        skills = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "plugins",
                              "engineering-loop", "skills")
        said = {"ship": ("git fetch", "git merge --abort", "git ls-remote origin loop/"),
                "verify": ("git fetch", "git merge-base HEAD")}
        for skill, words in said.items():
            if skill == "verify":  # its step 4 command is in a references/ file
                text = skill_text(skill)
            else:
                with open(os.path.join(skills, skill, "SKILL.md"), encoding="utf-8") as handle:
                    text = handle.read()
            for word in words:
                self.assertIn(word, text, (skill, word))
        on_loop_branch = (
            "git fetch", "git fetch origin", "git merge origin/main -m 'merge main'", "git merge main", "git merge --abort",
            "git merge-base HEAD main", "git status -sb", "git status", "git diff main", "git diff origin/main --stat",
            "git rev-parse HEAD", "git ls-remote origin loop/001-export", "git push origin loop/001-export",
            "git push -u origin loop/001-export", "git push origin HEAD", "git push origin HEAD:loop/001-export",
            "git push origin HEAD:refs/heads/loop/001-export", "git add -- src/export.py", "git add -A", "git config user.name",
            "git config user.email", "git log --oneline -3", "git show HEAD", "gh pr list --head loop/001-export --state all",
            "gh issue view 5", "gh pr view", "gh pr checks", "gh pr status",
            "gh pr edit 5 --body-file body.md", "gh pr checks --watch", "gh run rerun --failed",
            "gh repo create app --template o/t --private --clone", "gh api repos/o/r --jq .full_name",
            "gh api user --jq .login", "gh api repos/o/r/pulls/5/comments --jq '.[].body'",
            "gh api repos/o/r/pulls/5/reviews --jq '.[].state'", "gh api repos/o/r/pulls/5/reviews/9/events",
            "gh api -X GET repos/o/r/pulls/5/reviews -f per_page=5",
            "git push", "git push origin", "git status # it's clean", "# it's a note\ngit status", "git config push.default",
            "gh pr view 12", "gh pr view 12 --json state", "gh api repos/o/r/commits/abc/status",
            "gh api repos/o/r/commits/abc/check-runs", "gh api graphql -f query='{ viewer { login } }'",
            "gh api -X GET repos/o/r/pulls/5", "git commit -m $'a\\nb' --dry-run",
        )
        base.PullRequestByNumber.verify_and_push(self)  # a verified, pushed branch: the loop's own pull request opens
        self.assertIsNone(self.hook("gh pr create --title '[001] Export' --body-file body.md --base main"))
        specs, folder = f"git -C {self.specs} ", f"{os.path.basename(self.repo)}/001-export"
        for command in (specs + f"add -- {folder}/spec.md {folder}/plan.md", specs + "commit -m 'p 001: spec'", specs + "push",
                        specs + "pull --no-rebase", specs + "push origin main"):
            self.assertIsNone(self.hook(command), command)
        for command in on_loop_branch:
            self.assertIsNone(self.hook(command), command)
        self.git("checkout", "-q", "main")
        on_default_branch = (
            "git fetch", "git checkout -b loop/002-next", "git checkout -b loop/002-next origin/main",
            "git switch -c loop/002-next", "git branch loop/002-next origin/main", "git checkout loop/001-export",
            "git checkout main", "git pull --ff-only", "git merge --ff-only origin/main", "git status -sb",
            "git rev-parse HEAD", "git ls-remote origin loop/001-export", "git log --oneline -3",
        )
        for command in on_default_branch:
            self.assertIsNone(self.hook(command), command)


class TreeAndReviews(base.Blind):
    """Routes onto a loop branch the review found open: a foreign tree by reset, restore or checkout, and reviews by API."""

    def setUp(self):
        """Put a commit on main that the loop branch does not have, and leave HEAD on the loop branch."""
        super().setUp()
        self.git("checkout", "-q", "main")
        write(self.repo, "side.txt", "side\n")
        self.commit("side commit on main")
        self.git("checkout", "-q", "loop/001-export")

    def test_reset_restore_and_checkout_from_a_commit_that_is_not_behind_HEAD_are_refused_on_a_loop_branch(self):
        for command in ("git reset main", "git reset --hard main", "git reset --soft main", "git reset --mixed main",
                        "git reset --keep main", "git reset --merge main", "git reset --hard nosuchrev",
                        "git reset -p main", "git restore --source=main src/export.py", "git restore -s main .",
                        "git restore --source main --staged --worktree .", "git restore --source=nosuchrev x",
                        "git checkout main -- side.txt", "git checkout -p main", "git checkout main side.txt",
                        "git checkout nosuchrev -- src/export.py"):
            self.assertIn("takes the tree of", self.hook(command) or "", command)
            self.assertIsNone(self.hook(command, cwd=self.plain, env=self.unknown()), command)

    def test_reset_restore_and_checkout_to_HEAD_or_behind_it_pass_and_off_a_loop_branch_nothing_is_judged(self):
        for command in ("git reset", "git reset --hard", "git reset HEAD", "git reset --hard HEAD", "git reset --hard HEAD~1",
                        "git reset --soft HEAD^", "git reset -- src/export.py", "git reset HEAD -- src/export.py",
                        "git restore src/export.py", "git restore --staged src/export.py", "git restore --source=HEAD .",
                        "git restore -s HEAD~1 src/export.py", "git checkout -- src/export.py",
                        "git checkout HEAD -- src/export.py", "git checkout HEAD~1 -- src/export.py", "git checkout main",
                        "git checkout -b feature main", "git checkout --detach main", "git switch main"):
            self.assertIsNone(self.hook(command), command)
        self.git("checkout", "-q", "main")
        for command in ("git reset --hard loop/001-export", "git restore --source=loop/001-export x",
                        "git checkout loop/001-export -- src/export.py"):
            self.assertIsNone(self.hook(command), command)

    def test_a_gh_api_review_write_is_refused_whatever_its_body_and_comment_replies_too(self):
        base = "repos/o/r/pulls/5"
        for command in (f"gh api {base}/reviews -f body=hi -f event=COMMENT", f"gh api -X POST {base}/reviews",
                        f"gh api --method POST {base}/reviews", f"gh api -XPOST {base}/reviews",
                        f"gh api {base}/reviews --input body.json", f"gh api {base}/reviews -F body=@b.md",
                        f"gh api {base}/reviews --field event=REQUEST_CHANGES", f"gh api {base}/reviews --raw-field body=x",
                        f"gh api -X PUT {base}/reviews/9", f"gh api -X PATCH {base}/reviews/9 -f body=x",
                        f"gh api -X POST {base}/reviews/9/events -f event=COMMENT", f"gh api {base}/reviews/9/events -f event=DISMISS",
                        "gh api graphql -f query='mutation { addPullRequestReview(input: {pullRequestId: \"x\"}) { clientMutationId } }'",
                        "gh api graphql -f query='mutation { submitPullRequestReview(input: {event: COMMENT}) { clientMutationId } }'"):
            self.assertIn("posts a review", self.hook(command) or "", command)
            self.assertIn("posts a review", self.hook(command, cwd=self.plain, env=self.unknown()) or "", command)
        self.assertTrue(self.hook(f"gh api {base}/reviews/9/events --input -"))
        for command in (f"gh api {base}/reviews", f"gh api {base}/reviews --jq '.[].state'", f"gh api -X GET {base}/reviews",
                        f"gh api {base}/reviews/9/events", f"gh api {base}/comments",
                        "gh api graphql -f query='query { viewer { login } }'"):
            self.assertIsNone(self.hook(command), command)
        # EL-GATE2: a reply to a review comment and an issue comment are writes no agent makes either
        for command in (f"gh api -X POST {base}/comments/77/replies -f body=fixed",
                        f"gh api {base}/comments/77/replies -f body=fixed", "gh api repos/o/r/issues/5/comments -f body=done",
                        "gh api repos/o/r/pulls/comments/77/replies -f body=fixed"):
            self.assertIn("no agent writes", self.hook(command) or "", command)


class GhRefusals(base.Blind):
    """V1A-2 and V1A-3: gh aliases and settings in a known repo, and any approval, everywhere."""

    def test_gh_alias_set_import_delete_and_config_set_are_refused_in_a_known_repo_only(self):
        for command in ("gh alias set m 'pr merge'", "gh alias set --shell m 'gh pr merge $1'", "gh alias import a.yml",
                        "gh alias delete m", "gh config set editor vim",
                        "gh -R o/r alias set m 'pr merge'"):
            self.refused_in_known_silent_elsewhere(command, says="Only a person")
        for command in ("gh alias list", "gh config get editor", "gh config list", "gh pr view"):
            self.assertIsNone(self.hook(command), command)

    def test_approving_a_pull_request_is_refused_everywhere(self):
        commands = (
            "gh pr review 1 --approve", "gh pr review 1 -a", "gh pr review --approve -b ok", "gh pr review 1 -ab ok",
            "gh pr review 1 -b ok -a", "gh pr review 1 -R o/r --approve", "gh -R o/r pr review 1 --approve",
            "gh pr review 1 --approve=true",
            "gh api repos/o/r/pulls/1/reviews -f event=APPROVE", "gh api repos/o/r/pulls/1/reviews -F event=APPROVE",
            "gh api repos/o/r/pulls/1/reviews --field event=APPROVE", "gh api repos/o/r/pulls/1/reviews --raw-field event=approve",
            "gh api repos/o/r/pulls/1/reviews -fevent=APPROVE", "gh api -X POST repos/o/r/pulls/1/reviews -f event=APPROVE -f body=x",
            "gh api repos/o/r/pulls/1/reviews/9/events -f event=APPROVE", "gh api repos/o/r/pulls/1/reviews --input -",
            "gh api graphql -f query='mutation { addPullRequestReview(input: {event: APPROVE}) { clientMutationId } }'",
        )
        for command in commands:
            for cwd, env in ((self.repo, None), (self.plain, self.unknown()), (self.tools, self.unknown())):
                self.assertIn(APPROVE, self.hook(command, cwd=cwd, env=env) or "", command)
        write = self.tools
        body = os.path.join(write, "review.json")
        with open(body, "w", encoding="utf-8") as handle:
            handle.write('{"event": "APPROVE", "body": "ok"}')
        self.assertIn(APPROVE, self.hook(f"gh api repos/o/r/pulls/1/reviews --input {body}", cwd=self.plain,
                                         env=self.unknown()) or "")

    def test_reviews_that_do_not_approve_pass(self):
        for command in ("gh pr review 1 --comment -b ok", "gh pr review 1 -c -b ok", "gh pr review 1 -r -b 'fix it'",
                        "gh pr review 1 --request-changes -b ok", "gh pr review 1 -b -a", "gh pr review 1 --body --approve",
                        "gh pr review 1 --approve=false",
                        "gh api repos/o/r/pulls/1/reviews", "gh api repos/o/r/pulls/1/reviews -f event=COMMENT -f body=x",
                        "gh api repos/o/r/pulls/1/reviews -f event=REQUEST_CHANGES -f body=x",
                        "gh api repos/o/r/pulls/1/comments -f body=APPROVE", "gh pr view 1 --comments"):
            self.assertNotIn(APPROVE, self.hook(command, cwd=self.plain, env=self.unknown()) or "", command)


class RunsCommands(base.Blind):
    """V1A-4: wrappers, and git options that run a command, are read."""

    def test_flock_script_and_watch_are_wrappers(self):
        self.dirty()
        for command in ("flock /tmp/l git commit -m x", "flock -n /tmp/l git commit -m x", "flock -w 5 /tmp/l git commit -m x",
                        "flock /tmp/l -c 'git commit -m x'", "flock --command='git commit -m x' /tmp/l",
                        "script -q -c 'git commit -m x' /dev/null", "script -qc 'git commit -m x' /dev/null",
                        "script --command 'git commit -m x' /dev/null", "watch -n 5 git commit -m x",
                        "watch git commit -m x", "watch -n1 -d git commit -m x"):
            self.refused_in_known_silent_elsewhere(command, says="spec first")
        for command in ("flock /tmp/l ls", "watch -n 5 ls", "script -q -c 'ls' /dev/null", "watch git status"):
            self.assertIsNone(self.hook(command), command)

    def test_pull_filter_branch_and_replay_are_judged_as_commits(self):
        self.dirty()
        for command in ("git pull", "git pull origin main", "git filter-branch --tree-filter true", "git replay --onto main a..b"):
            self.refused_in_known_silent_elsewhere(command, says="spec first")

    def test_commands_run_by_git_are_read(self):
        self.dirty()
        for command in ("git bisect run git commit -m x", "git bisect run sh -c 'git commit -m x'",
                        "git submodule foreach 'git commit -m x'", "git submodule foreach --recursive git commit -m x",
                        "git difftool -x 'git commit -m x'", "git difftool --extcmd='git commit -m x'",
                        "git difftool --extcmd 'git commit -m x'", "git -c core.fsmonitor='git commit -m x' status",
                        "git -c alias.zz='!git commit -m x' zz"):
            self.refused_in_known_silent_elsewhere(command, says="spec first")

    def test_commands_git_runs_that_cannot_be_read_are_refused_on_a_loop_branch_only(self):
        for command in ("git bisect run $SCRIPT", "git submodule foreach \"$CMD\"", "git difftool -x \"$(which x)\"",
                        "git -c core.fsmonitor=\"$HOOK\" status"):
            self.refused_in_known_silent_elsewhere(command)

    def test_a_hooks_path_option_is_refused_on_any_git_command_in_a_known_repo(self):
        self.refused_in_known_silent_elsewhere("git -c core.hooksPath=/dev/null status", says="hooks may only be changed")

    def test_ordinary_uses_of_those_commands_pass(self):
        for command in ("git bisect start", "git bisect run ./test.sh", "git submodule foreach 'git status'",
                        "git submodule update --init", "git difftool", "git difftool -t vimdiff",
                        "git -c core.fsmonitor=true status", "git -c core.fsmonitor=false status", "git bisect good"):
            self.assertIsNone(self.hook(command), command)


class BuiltScripts(base.Blind):
    """V1A-5: eval and shell -c made only of substitutions are refused on a loop branch of a known repo."""

    def test_a_script_built_only_from_substitutions_is_refused_in_a_known_repo_on_any_branch(self):
        for command in ('eval "$(cat x.sh)"', "eval `cat x.sh`", 'bash -c "$CMD"', "sh -c $CMD", 'zsh -c "${CMD}"',
                        'bash -c "$(cat x.sh)"', 'eval $A $B', 'eval "$CMD" "$ARG"',
                        'sudo bash -c "$CMD"', 'env X=1 sh -c "$CMD"'):
            self.assertIn(UNREADABLE_PHRASE, self.hook(command) or "", command)
            self.assertIsNone(self.hook(command, cwd=self.tools), command)
            self.assertIsNone(self.hook(command, env=self.unknown()), command)
        self.git("checkout", "-q", "main")
        self.assertIn(UNREADABLE_PHRASE, self.hook('eval "$(cat x.sh)"') or "")
        self.assertIn(UNREADABLE_PHRASE, self.hook('bash -c "$CMD"') or "")

    def test_eval_and_shell_c_with_text_in_them_are_not_refused_as_built(self):
        for command in ("eval ls", "eval 'echo hi'", "bash -c 'echo hi'", 'bash -c "echo $HOME"', 'sh -c "ls $DIR"',
                        'eval "echo $(date)"', "sh -c 'make test'", 'bash -c "cd $DIR && make"'):
            self.assertNotIn(BUILT, self.hook(command) or "", command)
            self.assertIsNone(self.hook(command), command)

    def test_a_variable_the_command_sets_is_read_not_refused(self):
        self.assertIsNone(self.hook('CMD="echo hi"; bash -c "$CMD"'))
        self.dirty()
        self.assertIn("spec first", self.hook('CMD="git commit -m x"; eval "$CMD"') or "")


UNREADABLE_PHRASE = base.UNREADABLE


if __name__ == "__main__":
    unittest.main()
