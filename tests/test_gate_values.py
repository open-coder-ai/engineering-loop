"""The gate reads the plain assignments of one call in order, and says it cannot tell where it cannot.

The attacks came first: a line that a wrong reading of a variable, a function or a substitution would let through.
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

from helpers import SCRIPTS, run_script
from test_gate_layout2 import Layout2Base

sys.path.insert(0, SCRIPTS)

import gate_trust  # noqa: E402
import loop_gate  # noqa: E402

# A value the call derives from another, used where only the run's own folder may stand. __A__ is the run's folder,
# __B__ another feature's; each line reaches __B__ (or a path nothing settles) when bash runs it.
DERIVED = (
    "S=__S__; F=$S/__B__; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; F=$S/__B__; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__/../login; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__B__; false && F=$S/__A__; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__B__; true || F=$S/__A__; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__B__; (F=$S/__A__); git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__B__; F=$S/__A__ | true; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__B__; F=$S/__A__ & git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__B__; F=$S/__A__ true; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__B__; if false; then F=$S/__A__; fi; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; read F <<< $S/__B__; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; printf -v F %s $S/__B__; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; eval F=$S/__B__; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; command eval F=$S/__B__; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; export F=$S/__B__; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; unset F; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; F+=/../login; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; F=$(cat x); git -C $S add -- $F/spec.md",
    "S=__S__; F='$S/__A__'; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; for F in $S/__B__; do git -C $S add -- $F/spec.md; done",
    "S=__S__; F=$S/__B__; while false; do F=$S/__A__; done; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; source ./x.sh; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; trap 'F=/x' DEBUG; git -C $S add -- $F/spec.md",
    "S=__S__; f() { F=$S/__B__; }; F=$S/__A__; f; git -C $S add -- $F/spec.md",
    "S=__S__; f() { F=$1; }; f $S/__B__; git -C $S add -- $F/spec.md",
    "S=__S__; f() { local F=$S/__A__; }; F=$S/__B__; f; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__B__; IFS=/; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; : ${F:=x} $((F=1)); git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; set -- x; F=$1; git -C $S add -- $F/spec.md",
    # a literal the line assigns first, then changes in a way the gate does not read: the first value is stale
    "S=__S__; F=__S__/__A__; F=$(echo __S__/__B__); git -C $S add -- $F/spec.md",
    "S=__S__; F=__S__/__A__; F=$(cat x); git -C $S add -- $F/spec.md",
    "S=__S__; F=__S__/__B__; false && F=__S__/__A__; git -C $S add -- $F/spec.md",
    "S=__S__; F=__S__/__A__; if true; then F=$(cat x); fi; git -C $S add -- $F/spec.md",
    # called before it is defined: bash finds no such command, and F keeps the other feature
    "S=__S__; F=$S/__B__; noop; noop() { F=$S/__A__; }; git -C $S add -- $F/spec.md",
    # a delimiter with a space before it does not end the here-document: the line after it is text
    "S=__S__; F=$S/__B__; cat <<'EOF'\n EOF\nF=$S/__A__\nEOF\ngit -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__B__; cat <<EOF\nEOF \nF=$S/__A__\nEOF\ngit -C $S add -- $F/spec.md",
    # "}#" is a word, not the end of the body
    "S=__S__; F=$S/__B__; f() { :\n}#\nF=$S/__A__; f; git -C $S add -- $F/spec.md",
    # the paren of a case pattern is not the end of the substitution
    "S=__S__; F=$S/__B__; x=$(case a in a) F=$S/__A__ #)\nesac); git -C $S add -- $F/spec.md",
    # other ways bash sets a name: a descriptor of a redirect, and printf -v however its option is quoted
    "S=__S__; F=$S/__A__; true {F}> x; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; printf \"-\"v F %s $S/__B__; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; printf \\-v F %s $S/__B__; git -C $S add -- $F/spec.md",
    "S=__S__; F=$S/__A__; printf -{v,v} F %s $S/__B__; git -C $S add -- $F/spec.md",
)

# A function's argument that leads out of the verify checkout, or takes it away.
FUNCTIONS = (
    "mut() { d=build/scratch/$1; mkdir -p $d/tests; }; mut ../../../..",
    "mut() { d=build/scratch/$1; mkdir -p $d/tests; }; mut m1; mut ../../../..",
    "mut() { d=$1; rm -rf $d; }; mut __CO__",
    "mut() { d=build/$1; mkdir -p $d; }; mut $(cat x)",
    "mut() { d=$2; mkdir -p $d/tests; }; mut m1",
    "mut() { d=build/$1; mkdir -p $d; }; X=../../../..; mut $X",
    "mut() { shift; d=build/$1; mkdir -p $d; }; mut m1 ../../../..",
    "mut() { d=build/$1; mkdir -p $d; }; echo mut | xargs -I{} mkdir -p $d",
)

# Gaps 4, 5 and 8: __P__ is a file of the plugin the gate runs from, with its whole path.
SUBSTITUTED = (
    "rm $(cat x) __P__",
    "rm `cat x` __P__",
    "cp $(cat x) __P__",
    "cp x $(cat y) __P__",
    "mv $(true) __P__ /tmp/elsewhere",
    "chmod $(cat mode) __P__",
    "awk '{print}' a.txt > $(echo __P__)",
    'awk \'{print}\' a.txt > "$(echo __P__)"',
    "echo x > `echo __P__`",
    "echo x > $(printf %s __P__)",
    "echo x > $(echo $(echo __P__))",
    "echo x | tee $(echo __P__)",
    "rm $(ls __P__)",
    "P=__P__; Q=$P; rm $Q",
    "P=__G__; Q=/tmp/x; Q+=/../..$P; rm $Q",  # joined behind ../.., only Git Bash's /d/... spelling names the file
)

ASSIGNED = (
    "GIT_DIR=$(pwd) git diff",
    "GIT_DIR=`pwd` git diff",
    "GIT_ALLOW_PROTOCOL+=ext git diff",
    "GIT_SSH_COMMAND=$(cat x) git fetch",
    "GIT_EXTERNAL_DIFF+=./x git diff",
    "export GIT_EXTERNAL_DIFF+=./x; git diff",
)

# Honest work, in a feature session: its own folder, named through variables, and a checkout's own mutation loop.
HONEST_FEATURE = (
    "S=__S__; F=$S/__A__; git -C $S add -- $F/spec.md",
    "S=__S__\nF=$S/__A__\ngit -C $S add -- $F/spec.md $F/plan.md",
    'S=__S__; F="$S/__A__"; git -C "$S" add -- "${F}/spec.md" && git -C "$S" status',
    "set -euo pipefail; S=__S__; R=__A__; F=$S/$R; ls $F; git -C $S add -- $F/spec.md",
)

HONEST_CHECKOUT = (
    "mut() { d=build/scratch/$1; mkdir -p $d/tests; }; mut m1",
    "mut() { d=build/scratch/$1; mkdir -p $d/tests; cp x.py $d/tests/; }\nmut m1\nmut m2",
    "mut() { local d=build/scratch/$1; mkdir -p $d/tests; }; mut m1 && mut m2",
)

HONEST_ANYWHERE = (
    "GIT_COMMITTER_DATE=$(date) git commit -m x",
    "PATH+=:/opt/bin; git status",
    # a folder the gate reads from its own assignment stays a variable: written out, it would look like a write of it
    "M=__M__ && python3 $M/collect_run_summary.py write /tmp/feat x && python3 -c \"open('/tmp/x.txt','w')\"",
)


class Values(Layout2Base):
    """A layout-2 world with a verify checkout, judged as the hook judges a line."""

    def setUp(self):
        """Prepare a checkout as the driver does."""
        super().setUp()
        code, out, err = run_script("verify_checkout.py", "prepare", "--repo", self.repo, env=self.env)
        self.assertEqual(code, 0, out + err)
        self.co = next(line[len("checkout: "):] for line in out.splitlines() if line.startswith("checkout: "))

    def written(self, line):
        """Return a line of the lists with this world's paths in it; __G__ is __P__ as Git Bash spells it on Windows."""
        drive, path = os.path.splitdrive(os.path.join(gate_trust.PLUGIN_ROOT, "scripts", "loop_gate.py"))
        for key, value in {
                "__G__": ("/" + drive[0].lower() if drive else "") + path,
                "__S__": self.specs, "__A__": os.path.relpath(self.mine_folder, self.specs),
                "__B__": os.path.relpath(self.theirs_folder, self.specs), "__CO__": self.co,
                "__M__": os.path.join(gate_trust.PLUGIN_ROOT, "scripts"),
                "__P__": os.path.join(gate_trust.PLUGIN_ROOT, "scripts", "loop_gate.py")}.items():
            line = line.replace(key, value.replace(os.sep, "/"))
        return line

    def outside(self):
        """Return a folder that is in no repo."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return os.path.realpath(folder.name)

    def judged(self, line, cwd, session):
        """Return the findings for a line, as the hook gets them."""
        loop_gate.known.cache_clear()
        settings = {**self.env, **({"CLAUDE_PROJECT_DIR": session} if session else {})}
        with mock.patch.dict(os.environ, settings):
            return loop_gate.judge(self.written(line), cwd)

    def check(self, lines, cwd, session, refused):
        """Assert each line is refused, or passes."""
        for line in lines:
            with self.subTest(line=line):
                found = self.judged(line, cwd, session)
                self.assertEqual(bool(found), refused, found)

    def test_a_value_bash_would_not_have_is_never_read(self):
        self.check(DERIVED, self.mine, self.mine, True)

    def test_a_functions_argument_that_leads_out_is_refused(self):
        self.check(FUNCTIONS, self.co, self.mine, True)

    def test_a_substitution_beside_a_plugin_file_hides_nothing(self):
        self.check(SUBSTITUTED, self.repo, None, True)

    def test_and_in_a_folder_the_loop_does_not_judge(self):
        self.check(SUBSTITUTED, self.outside(), None, True)

    def test_a_substitution_or_plus_equals_as_a_value_is_an_assignment(self):
        self.check(ASSIGNED, self.repo, None, True)

    def test_the_runs_own_folder_named_through_variables_passes(self):
        self.check(HONEST_FEATURE, self.mine, self.mine, False)

    def test_a_checkouts_own_mutation_loop_passes(self):
        self.check(HONEST_CHECKOUT, self.co, self.mine, False)

    def test_an_honest_substitution_passes(self):
        self.check(HONEST_ANYWHERE, self.repo, None, False)

    def test_what_is_not_settled_is_not_called_outside(self):
        found = self.judged("S=__S__; F=$(cat x); git -C $S add -- $F/spec.md", self.mine, self.mine)
        self.assertTrue(any("cannot tell" in item for item in found), found)
        self.assertFalse(any("$F/spec.md is outside" in item for item in found), found)


if __name__ == "__main__":
    unittest.main()
