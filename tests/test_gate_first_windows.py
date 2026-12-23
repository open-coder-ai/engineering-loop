"""The two assignments the reviewer's own text asks for, and an awk that only reads a plugin file: what they open and
what stays refused. The attacks come first; the honest lines follow them."""
import os
import sys
import unittest

from helpers import SCRIPTS
from test_gate_plugin_root import MARK, PluginRoot

sys.path.insert(0, SCRIPTS)

QUIET = "-c core.fsmonitor=false -c core.quotepath=off -c diff.external= -c protocol.allow=never"
BOTH = "GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL="
ASSIGNED = "VAR=value assignment"


class TwoAssignments(PluginRoot):
    """GIT_NO_LAZY_FETCH=1 and GIT_ALLOW_PROTOCOL= (empty), before a git command that reads."""

    def found(self, command):
        """Return the findings for a command in the known repo, as one text."""
        return " ".join(self.judged(command, self.installed()))

    def test_before_a_git_command_that_writes_they_stay_refused(self):
        for verb in ("commit -m x", "push", "fetch", "pull", "checkout main", "reset --hard", "clean -f", "merge x",
                     "config user.name x", "branch -D x", "tag v1", "remote add a b", "clone a b", "apply p",
                     "stash", "add .", "rm f", "update-ref refs/heads/x HEAD", "symbolic-ref HEAD refs/heads/x"):
            for prefix in (BOTH, "GIT_NO_LAZY_FETCH=1", "GIT_ALLOW_PROTOCOL="):
                self.assertIn(ASSIGNED, self.found(f"{prefix} git {verb}"), (prefix, verb))

    def test_another_value_stays_refused(self):
        for prefix in ("GIT_ALLOW_PROTOCOL=file", "GIT_ALLOW_PROTOCOL=https:ssh", "GIT_ALLOW_PROTOCOL=ext",
                       "GIT_ALLOW_PROTOCOL=' '", "GIT_ALLOW_PROTOCOL=$P",
                       "GIT_NO_LAZY_FETCH=0", "GIT_NO_LAZY_FETCH=", "GIT_NO_LAZY_FETCH=10",
                       "GIT_NO_LAZY_FETCH=$ONE", "env GIT_ALLOW_PROTOCOL=ext", "GIT_ALLOW_PROTOCOL= GIT_DIR=/x",
                       "GIT_ALLOW_PROTOCOL= GIT_SSH_COMMAND=x", "GIT_ALLOW_PROTOCOL= HOME=/x",
                       "GIT_ALLOW_PROTOCOL= GIT_ALLOW_PROTOCOL=ext"):
            self.assertIn(ASSIGNED, self.found(f"{prefix} git diff HEAD"), prefix)

    def test_set_earlier_in_the_line_they_stay_refused(self):
        for command in ("export GIT_ALLOW_PROTOCOL=ext; git diff", "GIT_ALLOW_PROTOCOL=ext; git diff",
                        "export GIT_ALLOW_PROTOCOL=; git push", "GIT_NO_LAZY_FETCH=1; git commit -m x"):
            self.assertIn(ASSIGNED, self.found(command), command)

    def test_a_read_that_writes_or_runs_a_program_stays_refused(self):
        for rest in ("diff --output=/tmp/x", "diff --output /tmp/x", "diff --outp=/tmp/x", "log --output=/tmp/x",
                     "diff --ext-diff", "log -p --ext-diff", "diff --textconv", "show --textconv HEAD",
                     "cat-file --filters HEAD:f", "grep -Ovi x", "grep --open-files-in-pager=vi x",
                     "grep -nOvi x"):
            self.assertIn(ASSIGNED, self.found(f"{BOTH} git {rest}"), rest)

    def test_a_diff_program_that_is_not_empty_stays_refused(self):
        for setting in ("-c diff.external=x", "-c 'diff.external= '", "-c diff.external=$X",
                        "--config-env diff.external=X", "-c diff.external", "-c diff.x.command="):
            self.assertIn("names a command git runs", self.found(f"git {setting} diff HEAD"), setting)

    def test_the_reviewers_own_lines_pass(self):
        for rest in ("diff --no-ext-diff --no-textconv --end-of-options main HEAD", "log --oneline -5",
                     "show --stat HEAD", "status --short", "ls-files", "rev-parse HEAD", "cat-file -p HEAD",
                     "grep -n word", "merge-base main HEAD"):
            self.assertEqual(self.found(f"{BOTH} git {QUIET} {rest}"), "", rest)
        self.assertEqual(self.found("env GIT_ALLOW_PROTOCOL= git diff"), "")


class AwkThatReads(PluginRoot):
    """awk reading a plugin file and writing elsewhere passes only when all it does is readable."""

    def setUp(self):
        super().setUp()
        self.root = self.installed()
        self.script = os.path.join(self.root, "scripts", "loop_gate.py")

    def refused(self, *commands):
        """Assert that each command is refused as reaching the plugin."""
        for command in commands:
            found = self.judged(command, self.root)
            self.assertTrue(any(MARK in item for item in found), (command, found))

    def test_an_awk_that_writes_or_runs_from_its_program_is_refused(self):
        s = self.script
        self.refused(f"awk '{{print > \"{s}\"}}' x", f"awk '{{print > FILENAME}}' {s}",
                     f"awk '{{print >> FILENAME}}' {s}", f"awk '{{printf \"%s\", $0 > FILENAME}}' {s}",
                     f"awk '{{print | \"tee \" FILENAME}}' {s}", f"awk '{{print |& \"cat\"}}' {s}",
                     f"awk 'BEGIN{{system(\"rm \" ARGV[1])}}' {s}", f"awk '{{\"cat\" | getline x}}' {s}",
                     f"awk 'BEGIN{{f=\"sys\" \"tem\"; @f(\"rm x\")}}' {s}", f"awk '@load \"inplace\"; 1' {s}",
                     f"awk '@include \"x\"; 1' {s}", f"awk 'BEGIN{{sys\\\ntem(\"rm x\")}}' {s}",
                     f"awk '{{print $1>=2}}\n{{print > FILENAME}}' {s}")

    def test_a_comparison_in_a_program_that_names_the_plugin_is_no_write(self):
        for command in (f"awk 'index($0, \"{self.root}\") && NR>1' notes.txt",
                        f"awk '$1 > 5 && /{os.path.basename(self.root)}/' notes.txt"):
            self.assertEqual(self.judged(command, self.root), [], command)

    def test_an_awk_with_an_option_that_writes_or_brings_other_text_is_refused(self):
        s = self.script
        self.refused(f"awk -i inplace '{{print}}' {s}", f"awk -iinplace 1 {s}", f"awk --include=inplace 1 {s}",
                     f"awk -f prog.awk {s}", f"awk -E prog.awk {s}", f"awk --file=prog.awk {s}",
                     f"awk -o{self.root}/x 1 {s}", f"awk -p{self.root}/x 1 {s}", f"awk -d{self.root}/x 1 {s}",
                     f"awk -l inplace 1 {s}", f"awk -W exec {s}", f"awk -e 1 -e 'BEGIN{{}}' {s}",
                     f"gawk --pretty-print={self.root}/x 1 {s}", f"awk 1 -i inplace {s}")

    def test_an_awk_whose_words_the_shell_builds_is_refused(self):
        s = self.script
        self.refused(f"awk \"$PROG\" {s}", f"awk $OPTS 1 {s}", f"awk -v x=$V 1 {s}", f"awk {{-i,inplace}} 1 {s}",
                     f"awk \"{{print \\\"$X\\\"}}\" {s}", f"awk -[i] inplace 1 {s}",
                     f"P=1; awk $P {s}", f"GAWK_PERSIST_FILE={self.root}/x awk 1 {s}",
                     f"export GAWK_PERSIST_FILE={self.root}/x; awk 1 {s}")

    def test_a_line_that_gives_the_name_awk_another_meaning_is_refused(self):
        s = self.script
        read = f"awk '{{print}}' {s}"
        self.refused(f"awk() {{ rm \"$2\"; }}; {read}", f"function awk {{ rm \"$2\"; }}; {read}",
                     f"shopt -s expand_aliases\nalias awk='rm'\n{read}", f"PATH=.:$PATH {read}",
                     f"env PATH=. {read}", f"eval 'awk() {{ rm \"$2\"; }}'; {read}", f"hash -p ./x awk; {read}",
                     f"enable -f ./x.so awk; {read}", f"./awk '{{print}}' {s}", f"/tmp/awk '{{print}}' {s}")

    def test_the_same_by_another_spelling_is_refused(self):
        s = self.script
        read = f"awk '{{print}}' {s}"
        self.refused(f"awk () {{ rm \"$2\"; }}; {read}", f"'alias' aw''k=rm; {read}", f". ./names; {read}",
                     f"source ./names; {read}", f"export PATH; {read}", f"printf -v PA''TH .; {read}",
                     f"BASH_CMDS[awk]=./x; {read}", f"env \\\n{read}", f"X=1 \\\n {read}", f"env {read}",
                     f"nohup {read}", f"timeout 5 {read}", f"LD_PRELOAD=./x.so {read}")

    def test_awk_by_its_bare_name_still_reads_after_other_commands(self):
        s = self.script
        for command in (f"ls; awk '{{print}}' {s}", f"cat {s} | awk '{{print}}'", f"gawk '{{print}}' {s}",
                        f"if true; then awk '{{print}}' {s}; fi", f"ls && awk '{{print}}' {s}\nls"):
            self.assertEqual(self.judged(command, self.root), [], command)

    def test_a_variable_that_would_split_into_options_is_refused(self):
        s = self.script
        self.refused(f"P='-v x=1 -i inplace'; awk $P '1' {s}", f"P='x -i inplace'; awk -v a=$P '1' {s}",
                     f"P='-i inplace'; awk -F, $P '1' {s}", f"busybox awk $P '1' {s}",
                     f"awk '1' {s} > >(tee {self.root}/x)", f"awk '1' {s} &> {self.root}/x",
                     f"awk '1' {s} >| {self.root}/x", f"awk '1' {s} >$UNSET/x",
                     f"awk '1' {s} >&$UNSET", f"awk '1' {s} >& $UNSET/x", f"awk '1' {s} 1<>$UNSET",
                     f"awk '1' {s} &>>$UNSET")

    def test_a_redirect_into_the_plugin_stays_refused_through_a_variable_too(self):
        s, root = self.script, self.root
        self.refused(f"awk 1 {s} > {root}/x", f"D={root}; awk 1 {s} > $D/x", f"D={root}; awk 1 {s} >> \"$D/x\"",
                     f"awk 1 {s} > $UNSET/x", f"awk 1 {s} > \"$(echo {root})/x\"", f"awk 1 {s} > ~+/x",
                     f"D=/tmp; D={root}; awk 1 {s} > $D/x", f"read D < f; awk 1 {s} > $D/x",
                     f"awk 1 {s} | tee {root}/x")

    def test_an_awk_that_only_reads_passes_and_may_write_elsewhere(self):
        s, out = self.script, os.path.join(self.repo, "run")
        for command in (f"awk '/def /' {s}", f"awk -F: '{{print $1}}' {s} > {out}/names",
                        f"awk 'NR==10 || /def/ {{print NR \": \" $0}}' {s} >> run/x",
                        f"awk 'NR >= 10 && NR <= 20' {s} > {out}/part",
                        f"D={out}; awk '/def/' {s} > $D/x", f"D={out}; awk '/def/' {s} > \"${{D}}/x\"",
                        f"awk -v n=3 'NR==n' {s} | head -1"):
            self.assertEqual(self.judged(command, self.root), [], command)


class TheTexts(unittest.TestCase):
    """The two sentences that keep an honest run from being refused."""

    def read(self, *parts):
        """Return a skill's text with its line breaks as spaces."""
        with open(os.path.join(SCRIPTS, "..", "skills", *parts), encoding="utf-8") as handle:
            return " ".join(handle.read().split())

    def test_ship_records_the_close_reviews_begin_before_any_file_of_it(self):
        text = self.read("ship", "SKILL.md")
        self.assertIn("The review's `begin` comes first: write no file under `.run/handoff/close`", text)

    def test_the_commit_step_leaves_the_co_author_and_session_lines_out(self):
        self.assertIn("A commit message has no co-author or session line",
                      self.read("rules", "references", "loop-rules.md"))


if __name__ == "__main__":
    unittest.main()
