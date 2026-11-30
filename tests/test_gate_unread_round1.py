"""Security round 1 on G1: output sent on, shadowed names, standard Claude Code forms, and default refs in an item session."""
import json
import unittest

import test_gate_unread_item as item
import test_loop_gate_blind_spots as base
from helpers import write

UNREAD = item.UNREAD
PY = 'python -c "print(1)"'


class SentOn(base.Blind):
    """1: a reader's output in an echo or printf argument is read only when that output goes nowhere else."""

    def test_output_piped_redirected_or_in_a_subshell_or_a_script_is_refused(self):
        for command in ('echo "$(cat x)" | sh', "echo $(cat x) | sh", "printf '%s\\n' \"$(cat x)\" | bash",
                        "echo $(cat x) |& sh", "echo $(cat x) > run.sh", "echo $(cat x) >> run.sh",
                        "echo $(cat x) &> run.sh", "(echo $(cat x)) | sh", 'printf -v v "$(cat x)"',
                        "echo $(cat x) 2>&1 >run.sh", f"sh -c 'git merge-base $({PY})'",
                        "bash -c 'echo $(cat x) | sh'", f"eval 'git merge-base $({PY})'"):
            self.assertIn(UNREAD, self.hook(command) or "", command)

    def test_output_to_the_terminal_is_still_read(self):
        for command in ('echo "$(cat x)"', "echo $(cat x) || true", 'printf "%s\\n" "$(git status)"',
                        "echo $(cat x); git status", "echo $(cat x) && git log -1", "bash -c 'echo $(cat x)'"):
            self.assertNotIn(UNREAD, self.hook(command) or "", command)


class Shadowed(base.Blind):
    """2: in a command that can change what a name runs, no substitution is read."""

    def test_a_function_alias_source_or_shell_setting_refuses_every_substitution(self):
        for command in ("which(){ echo sh; }; $(which ls) x", "echo(){ command printf sh; }; $(echo ls) x",
                        "function date { echo sh; }; echo $(date)", "alias date='echo sh'; eval \"$(date)\"",
                        "source ./f; echo $(date)", ". ./f; echo $(date)", "enable -n echo; echo $(echo hi)",
                        "hash -p /bin/sh ls; unshare $(which ls) x", "shopt -s expand_aliases; echo $(date)",
                        "set -o posix; echo $(date)", "set +o posix; echo $(date)", 'PATH=.:$PATH; eval "$(date)"',
                        "export PATH=.; echo $(date)", "IFS=x; echo $(date)", "BASH_ENV=f; echo $(date)",
                        "ENV=f; echo $(date)", "export PATH; echo $(date)", "declare -x PATH=.; echo $(nproc)",
                        "env PATH=. unshare $(which git) status", "f () { :; }; echo $(pwd)"):
            self.assertIn(UNREAD, self.hook(command) or "", command)

    def test_the_same_words_in_a_message_or_after_a_comment_pass(self):
        for command in ("git commit --allow-empty -m \"$(cat <<'EOF'\nCall init() and set PATH=x\nEOF\n)\"",
                        "echo $(date)  # alias x=y; PATH=."):
            self.assertIsNone(self.hook(command), command)


class StandardForms(base.Blind):
    """3: the forms Claude Code writes every day pass; a for loop's variable is still judged in its body."""

    def test_gh_text_from_a_heredoc_and_fixed_shape_revisions_pass(self):
        body = "\"$(cat <<'EOF'\n## Summary\nIt's done (1).\nEOF\n)\""
        for command in (f"gh pr create --title t --body {body}", f"gh pr edit 1 -b {body}",
                        f"gh pr comment 1 --body {body}", f"gh issue create -t \"$(cat t)\" -b {body}",
                        f"gh issue comment 2 --body={body}", "git diff $(git merge-base HEAD origin/main)",
                        "git log -1 $(git rev-parse HEAD)", "git log -1 $(git rev-parse --short HEAD)",
                        "for f in $(git ls-files); do echo $f; done"):
            self.assertNotIn(UNREAD, self.hook(command) or "", command)

    def test_gh_text_elsewhere_and_a_non_literal_revision_are_refused(self):
        for command in ('gh pr merge 1 --body "$(cat f)"', 'gh api -f body="$(cat f)" x',
                        "git diff $(git merge-base HEAD $(cat f))", "git diff $(git rev-parse --abbrev-ref @{u} x)",
                        'gh pr create --base "$(cat b)"'):
            self.assertIn(UNREAD, self.hook(command) or "", command)

    def test_a_for_loop_variable_is_judged_as_a_word_the_gate_cannot_read(self):
        said = self.hook("for f in $(git ls-files); do git push origin $f; done") or ""
        self.assertIn("a word the gate cannot read", said)


class ItemRefs(base.Blind):
    """4: in an item session, refs are compared as git expands them, and the default branch never moves."""

    def setUp(self):
        """Mark an item session in a known repo beside a repo the loop does not know, on a work branch."""
        super().setUp()
        write(self.env["ENGINEERING_LOOP_HOME"], "repos.json",
              json.dumps({"projects": {item.loop_paths.project_key(self.repo): {"specs": self.specs}}}))
        self.person = {**self.env, "ENGINEERING_LOOP_SPECS": "", item.ITEM: ""}
        self.env = {**self.person, item.ITEM: "1"}
        self.git("commit", "-q", "--allow-empty", "-m", "start", repo=self.plain)
        self.git("checkout", "-q", "-b", "work", repo=self.plain)

    def test_the_default_branch_is_refused_by_any_spelling_and_any_move(self):
        for command in ("git checkout heads/main", "git checkout refs/heads/main", "git switch --detach heads/main",
                        f"git -C {self.plain} branch -f main HEAD", f"git -C {self.plain} branch -M main",
                        f"git -C {self.plain} branch -C main", f"git -C {self.plain} update-ref refs/heads/main HEAD",
                        f"git -C {self.plain} push origin HEAD:main", f"git -C {self.plain} push origin work:heads/main",
                        f"git -C {self.plain} push origin work:refs/heads/main"):
            self.assertIn("default", self.hook(command) or "", command)
            self.assertIsNone(self.hook(command, env=self.person), command)

    def test_other_branches_still_move(self):
        for command in (f"git -C {self.plain} branch -f other HEAD", f"git -C {self.plain} push origin work",
                        f"git -C {self.plain} update-ref refs/heads/other HEAD", "git checkout heads/loop/001-export"):
            self.assertIsNone(self.hook(command), command)


if __name__ == "__main__":
    unittest.main()
