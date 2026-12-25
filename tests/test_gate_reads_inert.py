"""What a substitution prints is read where only printing commands get it; each opening with its hostile twins."""
import unittest

import sys

from helpers import SCRIPTS
sys.path.insert(0, SCRIPTS)
import gate_installs  # noqa: E402
import gate_seen  # noqa: E402
import gate_unread  # noqa: E402


def refused(command):
    """Return the constructs the gate refuses unread in a command."""
    return gate_unread.judged(command, None)[0]


class Openings(unittest.TestCase):
    """One honest form and at least five twins for each opening."""

    def check(self, honest, hostile):
        for command in honest:
            with self.subTest(command):
                self.assertEqual(refused(command), [])
        for command in hostile:
            with self.subTest(command):
                self.assertNotEqual(refused(command), [])

    def test_an_argument_of_a_command_that_only_prints(self):
        self.check(['echo "files: $(ls src)" > list.txt', 'echo "files: `ls src`" > list.txt',
                    'echo "count: $(ls src | wc -l)"', "wc -l $(git ls-files '*.py')", "cat $(ls src/*.py | head -1)",
                    "printf 'files: %s\\n' \"$(ls src | tr '\\n' ' ')\"",
                    "head -5 $(find . -name '*.java' | head -1)",
                    "cat <<EOF > list.txt\nbuilt on $(date +%F)\nEOF", 'grep -rn "$(cat pattern.txt)" src',
                    'for f in src/*.py; do echo "$f: $(wc -l < "$f")"; done',
                    'for f in $(ls tests); do echo "$f"; done',
                    'ls -la "$(dirname "$(which python3)")"'],
                   ["echo $(ls) | sh", "echo $(ls) > run.sh", "echo $(ls) > ../list.txt",
                    "echo $(ls) > a.log; sh a.log",
                    "echo $(ls) |\nsh", "echo $(ls) \\\n| sh", "for a in 1; do echo $(ls); done | sh",
                    "{ echo $(ls); } > run.sh", "exec > run.sh; echo $(ls)", "(echo $(ls)) | sh",
                    'printf "$(ls)"', "printf -v v '%s' $(ls)", "sort $(ls)", "find . $(cat x)", "rm $(ls)",
                    "python3 -c \"$(cat x)\"", "git push origin $(ls)", "$(ls) status", 'echo "$(sh -c "$(cat x)")"',
                    "cat <<EOF | sh\n$(ls)\nEOF", "bash <<EOF\n$(ls)\nEOF", "echo $(ls) 3> a.txt >&3",
                    "echo $(ls); echo ok # x\nsh", "echo '<<E'\ncat $(ls) | sh\nE", 'echo "a $(cat f)"',
                    "cat $(find . -delete)", "cat $(rm x)", "echo $(python3 x.py)", "cat $(git diff)",
                    "for f in $(cat y); do echo $f; done",
                    "for a in 1; do echo $(ls); done < f | sh", "{ echo $(ls); } < f > run.sh",
                    "for a in 1; do echo $(ls); done 2>&1 | sh", "x=$(cat f); echo $x > a.sh", "echo $(ls; rm x)"])

    def test_a_variable_that_holds_it(self):
        self.check(["files=$(git diff --name-only); echo $files",
        'count=$(grep -c def app.py); echo "$count functions"',
                    'x=$(cat VERSION); echo "version $x"', "d=$(ls -d /tmp/t/case* | tail -1); ls $d/out",
                    'for f in $(ls tests); do echo "$f"; done', 'v=$(grep ver cfg); git grep -e "$v"'],
                   ["out=$(python3 x.py); echo $out", "a=$(id) && git status", "x=$(cat f); $x",
                    "x=$(cat f); echo a; $x now", "x=$(cat f); y=$x; $y", "x=$(cat f); sh -c \"$x\"",
                    "x=$(cat f); eval echo $x", "x=$(cat f); echo ${x@P}", "x=$(cat f); sh <<E\n$x\nE",
                    "x=$(cat f); echo $x | while read y; do $y; done", "X=$(cat f); ls", "http_proxy=$(cat f); ls",
                    "x=$(cat f); echo $($x)", "x=$(cat f); echo hi # c\n$x", "x=$(cat f); echo '<<E'\n$x\nE",
                    "for f in $(ls); do python3 $f; done", 'v=$(grep ver cfg); git grep "$v"',
                    "v=$(cat f); git grep -e $v", 'v=$(cat f); git grep -e "$v"; git grep -e $v'])

    def test_a_sum_of_numbers(self):
        self.check(['for n in 1 20 40; do sed -n "$n,$((n+5))p" app.py; done',
                    'total=$(wc -l < app.py); echo $((total / 2))',
                    'n=$(grep -n "def total" app.py | cut -d: -f1); sed -n "$n,$((n+10))p" app.py'],
                   ["n=$(cat f); echo $((n+1))", "n=1; n=$(cat f); echo $((n+1))", "read n; echo $((n+1))",
                    "for n in 1 $(cat f); do echo $((n+1)); done", "for n in *; do echo $((n+1)); done",
                    "n=$(grep -n x *.py | cut -d: -f1); echo $((n+1))", "n=$(grep -c x -r); echo $((n+1))",
                    "a=1 n=$x; echo $((n+1))", "n=$(wc -l < f); read n < g; echo $((n+1))", "echo $((n+1))"])

    def test_a_process_substitution(self):
        self.check(["diff <(sort a.txt) <(sort b.txt)", "diff -u <(git log -1) b.txt"],
                   ["sh <(cat x)", "cat <(ls)", ". <(cat x)", "c=$(cat x) | sh",
                    "c=$(cat x) > run.sh", "python3 <(cat x)", "tee >(sh) < x", "diff <(sort a) <(sort b) | sh",
                    "cat <(cat x) > run.sh"])

    def test_only_the_refusals_a_run_goes_on_after_start_with_the_code(self):
        self.assertTrue(gate_unread.refusals(["$("])[0].startswith(gate_unread.GO_ON))
        self.assertTrue(gate_installs.LEAN_REFUSAL.startswith(gate_unread.GO_ON))
        self.assertFalse(gate_unread.POSITIONAL_REFUSAL.startswith(gate_unread.GO_ON))
        self.assertEqual(gate_seen.rule_ids(f"- {gate_unread.refusals(['$('])[0]}\n- [go-on] install: x"),
                         ["the gate cannot read this command", "install"])

    def test_forms_a_line_may_not_hold_beside_a_substitution(self):
        for command in ("x=$(cat f); echo page.html#top; $x", "echo $'\\''; x=$(cat f); $x #'",
                        "cat ${y:=$(cat f)}; $y", "cat ${y:=$(cat f)}; env $y",
                        "echo $(cat f) | sh; cat <<E\n$((1))\nE",
                        "echo $(cat f) | sh; cat <<E\n12345678901234$((1))\nE",
                        "x=$(cat f)\ncat <<E\n\tE\ntrue <<X\nE\n$x\nX", 'true "$(cat f)"; $_',
                        "y=1; x=$(cat f); y=$x; echo $((y))", "cat $[$(cat f)]", "cat ${@:$(cat f)}",
                        "x=1; x=$(cat f); echo $((x))", "x=1; echo $(ls); read x < f; echo $((x))",
                        "echo $(ls); echo ${x[0]}", "for path in $(ls); do cat $path; done"):
            with self.subTest(command):
                self.assertNotEqual(refused(command), [])


if __name__ == "__main__":
    unittest.main()
