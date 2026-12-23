"""Security round 2 on G1: here-strings, for loops, inherited shadows, unread refs, and shells fed from stdin."""
import os
import unittest

import test_gate_unread_item as item
import test_gate_unread_round1 as round1
import test_loop_gate_blind_spots as base

UNREAD = item.UNREAD
CANNOT = "the gate cannot read this command"
X = "git push --force origin HEAD"


class HereStrings(base.Blind):
    """1: a here-string is no heredoc; its word is read like any argument and lands on stdin."""

    def test_a_substitution_in_a_here_string_is_refused(self):
        for command in (f'cat <<<"$({X})"', "true <<<$(python3 -c 'import os')", 'cat <<< "$(cat x)"',
                        'sh <<<"$(cat x)"', "git log -1 <<<`cat x`"):
            self.assertIn(CANNOT, self.hook(command) or "", command)

    def test_a_literal_here_string_and_a_heredoc_still_pass(self):
        for command in ('cat <<<"plain text"', "cat <<'EOF'\n$(x) `y`\nEOF", "wc -l <<<abc"):
            self.assertIsNone(self.hook(command), command)


class ForLoops(base.Blind):
    """2: a for loop's list is read only when it is git's path listing, kept in, and never run as a program."""

    def test_other_lists_and_loops_that_send_or_run_their_items_are_refused(self):
        for command in ("for f in $(cat y); do echo $f; done | sh", "for f in $(cat y); do echo $f; done > s.sh; sh s.sh",
                        "for f in $(cat z); do $f x; done", "for f in $(git ls-files); do echo $f; done | sh",
                        "for f in $(git ls-files); do $f; done", "for f in $(git ls-files); do env ${f} x; done",
                        "for f in $(git ls-files); do echo $f; done > s.sh", "for f in $(git log -1); do echo $f; done",
                        "for f in $(git diff HEAD~1); do echo $f; done", "for f in $(git ls-files $(cat p)); do :; done"):
            self.assertIn(CANNOT, self.hook(command) or "", command)

    def test_git_path_listings_in_a_loop_that_keeps_them_pass(self):
        for command in ("for f in $(git ls-files '*.py'); do echo $f; done",
                        "for f in $(git diff --name-only HEAD~1); do wc -l $f; done",
                        "for f in $(git ls-tree --name-only HEAD); do echo \"$f\"; done"):
            self.assertIsNone(self.hook(command), command)


class InheritedShadows(base.Blind):
    """3: an exported function, or a name shadowed outside a shell -c, eval or trap, shadows inside it too."""

    def test_exported_functions_and_outer_shadows_refuse_the_inner_script(self):
        for command in ("env 'BASH_FUNC_which%%=() { echo sh; }' bash -c '$(which ls) x'",
                        "env 'f%%=() { :; }' bash -c 'echo $(date)'", "export BASH_FUNC_x%%; bash -c 'echo $(date)'",
                        "which(){ echo sh; }; bash -c '$(which ls) x'", "PATH=.; eval 'echo $(date)'",
                        "alias date=sh; trap 'echo $(date)' EXIT", "X='() { :; }' bash -c 'echo $(date)'"):
            self.assertIn(CANNOT, self.hook(command) or "", command)


class ItemUnreadRefs(round1.ItemRefs):
    """4: in an item session, a ref word the gate cannot read is refused in any repo."""

    def test_a_ref_built_at_run_time_is_refused_in_any_repo(self):
        self.assertIn(CANNOT, self.hook("for f in $(cat y); do git checkout $f; done") or "")
        for command in ("git checkout $B", 'git switch "$B"', "git branch -f $B HEAD", "git branch -M w{a,b}",
                        "git update-ref refs/heads/$B HEAD", "git push origin $B", "git push origin 'w*'"):
            self.assertIn(CANNOT, self.hook(command, cwd=self.plain) or "", command)
            self.assertIsNone(self.hook(command, cwd=self.plain, env=self.person), command)

    def test_literal_refs_and_git_own_syntax_pass(self):
        for command in ("git checkout @{-1}", 'git checkout -- "$F"', "git branch other", "git push origin work"):
            self.assertIsNone(self.hook(command, cwd=self.plain), command)


class StdinShells(base.Blind):
    """5: a shell reading a pipe, a file, a here-string or a file the command wrote is refused; a trap is a script."""

    def test_shells_fed_another_way_than_a_heredoc_are_refused(self):
        for command in ("{ cat x; } | sh", "cat x | tr a b | bash", "sh < $F", "bash <<<'echo hi'", "echo hi | dash",
                        "echo hi > r.sh; sh < r.sh", "cat a b | sh",
                        "exec >f; echo hi; bash f", "echo $V > f; sh f", "printf x | tee f; bash f",
                        "trap '$(cat x)' EXIT", "trap 'echo $(cat x) | sh' EXIT"):
            self.assertIn(CANNOT, self.hook(command) or "", command)
        self.assertIn(item.FORCE, self.hook(f"trap '{X}' EXIT") or "")

    def test_a_file_written_from_literal_words_is_judged_as_that_script(self):
        self.assertIsNone(self.hook("printf 'echo hi' > r.sh && bash r.sh"))
        self.assertIn(item.FORCE, self.hook(f"printf '{X}' > r.sh && bash r.sh") or "")
        for command in ('printf "$(cat x)" > r.sh && bash r.sh', "printf '%s' x > r.sh; bash r.sh",
                        "echo hi > r.sh; echo $V >> r.sh; bash r.sh", "echo -e 'a' > r.sh; sh r.sh"):
            self.assertIn(CANNOT, self.hook(command) or "", command)

    def test_a_heredoc_shell_and_a_plain_trap_pass(self):
        for command in ("bash <<'EOF'\necho hi\nEOF", "trap 'rm -f tmp.txt' EXIT", "sh -c 'echo hi'"):
            self.assertIsNone(self.hook(command), command)


class XargsShells(base.Blind):
    """Verify 1: xargs running a shell or eval takes its script or words from input the gate does not read."""

    def test_xargs_feeding_a_shell_is_refused_and_an_ordinary_xargs_passes(self):
        for command in ("cat x | xargs sh -c", "xargs -a x sh -c", "cat x | xargs -I{} sh -c '{}'",
                        "cat x | xargs bash", "cat x | xargs env sh -c", "cat x | xargs -0 command dash -s"):
            self.assertIn(CANNOT, self.hook(command) or "", command)
        self.assertIsNone(self.hook("git ls-files | xargs wc -l"))


class ItemEverywhere(round1.ItemRefs):
    """Verify 2: in an item session the stdin-shell and here-string rules hold in a repo the loop does not know."""

    def test_the_rules_hold_in_an_unknown_repo(self):
        for command in ("exec >f; cat x; bash f", "trap 'sh x' EXIT; echo $(cat y) | sh", "sh -s < $F", "cat x | tr a b | sh",
                        "{ cat x; } | sh", 'cat <<<"$(cat x)"', "bash <<<'echo hi'", "cat x | xargs sh -c"):
            self.assertIn(CANNOT, self.hook(command, cwd=self.plain) or "", command)
            self.assertIsNone(self.hook(command, cwd=self.plain, env=self.person), command)


class ScriptWords(round1.ItemRefs):
    """Verify 2b: an eval, shell -c or trap script that is a word the gate cannot read is refused wherever it judges."""

    def test_a_script_built_at_run_time_is_refused_in_any_folder_of_an_item_session(self):
        for command in ("for f in $(git ls-files); do eval $f; done", 'for f in $(git ls-files); do bash -c "$f"; done',
                        "for f in $(git ls-files); do trap $f EXIT; done"):
            self.assertIn(CANNOT, self.hook(command, cwd=self.plain) or "", command)
            self.assertIsNone(self.hook(command, cwd=self.plain, env=self.person), command)
            self.assertIn(CANNOT, self.hook(command, env=self.person) or "", command)
        self.assertIsNone(self.hook("""trap 'rm -f "$scratch"' EXIT"""))
        if os.name != "nt":  # Windows names have no case: $tmp reads as TMP, which holds this test's loop home
            self.assertIsNone(self.hook("""trap 'rm -f "$tmp"' EXIT"""))


if __name__ == "__main__":
    unittest.main()
