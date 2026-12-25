"""A substitution the other rules do not read passes only in one plain shape of the whole line.

The lines below are text given to the gate's reader: none is run."""
import sys
import unittest

from helpers import SCRIPTS

sys.path.insert(0, SCRIPTS)
import gate_installs  # noqa: E402
import gate_reads_inert  # noqa: E402
import gate_seen  # noqa: E402
import gate_unread  # noqa: E402

PLAIN = [
    'echo "files: $(ls src)" > list.txt', 'echo "count: $(ls src | wc -l)"', "cat $(ls src/*.py | head -1)",
    "printf 'files: %s' \"$(ls src)\"", 'grep -rn "$(cat pattern.txt)" src', 'ls -la "$(dirname "$(ls src)")"',
    'count=$(grep -c def app.py); echo "$count functions"', 'x=$(cat VERSION); echo "version $x"',
    "d=$(ls -d /tmp/t/case* | tail -1); ls $d/out", 'x=$(cat VERSION) && [ -n "$x" ] && echo "$x" >> out/notes.log',
    'x=$(cat a); test "$x" = "1" && echo same', "names=$(ls src | sort)\necho $names",
]

# Each of these is one step away from the shape, or a way a value could be run.
NOT_PLAIN = [
    'echo $(ls) | uniq - e.sh',
    'x=$(cat f); echo page.html#top; $x', "x=$(cat f); echo $'\\''; $x #'", 'cat ${y:=$(cat f)}; $y',
    'cat ${y:=$(cat f)}; env $y', 'cat ${y:=$(cat f)}; sed -n "$y" f',
    'echo $(cat f) | sh; cat <<E\n12345678901234$((1))\nE', 'x=$(cat f)\ncat <<E\n\tE\ntrue <<X\nE\n$x\nX',
    'true "$(cat f)"; $_', 'true "$(cat f)"; env ${_}', 'y=1; x=$(cat f); y=$x; echo $((y))', 'cat $[$(cat f)]',
    'cat ${@:$(cat f)}', 'for path in $(ls); do cat $path; done', 'for argv in $(ls); do env $1; done',
    'x=$(cat f)\ncat <<E+\nE\ntrue <<X\nE+\nenv $x\nX', 'x=$(cat f)\ncat <<E\\F\nE\ntrue <<X\nEF\nenv $x\nX',
    'x=$(cat f)\ncat <<"E"F\nE\ntrue <<X\nEF\nenv $x\nX', 'x=$(cat f); y=$x; if declare -n z=y; then env $z; fi',
    'x=$(cat f); y=$x; ! typeset -n z=y; env $z', 'x=$(cat f); n[0]=x; echo $((n))',
    "x=$(cat f); if export x; then sh <<'E'\n$x\nE\nfi", 'echo $(ls) > a.txt; sh *.txt',
    'echo $(ls); git grep -Osh x', "a='-delete'; cat $(find . $a)", "a='-o x'; cat $(sort $a f)", 'cat $(sort *)',
    'cat $(uniq a b)', '! hash -p ./push.sh cat; cat $(ls)', 'x=1; echo $(ls); read x; echo $((x))',
    'echo $(ls) > run.sh', 'echo $(ls) > .git/a.txt', 'echo $(ls) > hooks/a.txt', 'echo $(ls) > ../a.txt',
    'echo $(ls) > /tmp/a.txt', "echo $(ls) > 'a.txt'", 'echo $(ls) 2> a.txt', "printf -v PATH '%s' $(ls)",
    'PATH=$(cat f); ls', 'IFS=$(cat f)', 'GIT_DIR=$(cat f)', 'http_proxy=$(cat f)', 'x=$(cat f) ls', 'x=$(cat f); $x',
    'x=$(cat f); echo | $x', 'echo $(cat f) | sh', 'echo $(cat f) |& cat', 'echo $(python3 x.py)', 'echo `ls`',
    'diff <(sort a) <(sort b)', 'cat <(ls)', '(echo $(ls))', '{ echo $(ls); }', 'if true; then echo $(ls); fi',
    'echo $(ls) || sh', 'echo $(ls)\\\n| sh', 'echo $(ls) # c\nsh', 'command echo $(ls)', '\\echo $(ls)',
    "'echo' $(ls)", '/bin/echo $(ls)', 'env echo $(ls)', 'wc -l < $(ls)', 'cat <<E\n$(ls)\nE',
    'f() { sh; }; echo $(ls)', 'x=$(cat f); echo "$x[1]"', 'x=1; x=$(cat f); echo $((x))',
]

# The older rules decide these, as before; the shape takes none of them.
NOT_TAKEN = [
    'x=$(cat f); env $_',
    'x=$(cat f); a[x]=1',
    'x=$(cat f); if let x; then echo; fi',
    "x=$(cat f); test -v 'a[x]'",
    "x=$(cat f); [ -v 'a[x]' ]",
    'x=$(cat f); test "$a" "$x"',
    'x=$(cat f); [ $x = 1 ]',
    'printf "%d" "$(cat f)"',
    'printf "$(cat f)"',
    'path=$(cat f); ls',
    'echo $(cat f) & ',
    'echo $(git log -1)',
]


class Shape(unittest.TestCase):
    def test_the_plain_shape_passes(self):
        for command in PLAIN:
            with self.subTest(command):
                self.assertEqual(gate_unread.judged(command, None)[0], [])

    def test_anything_else_stays_refused(self):
        for command in NOT_PLAIN:
            with self.subTest(command):
                self.assertNotEqual(gate_unread.judged(command, None)[0], [])

    def test_the_shape_takes_none_of_the_lines_left_to_the_older_rules(self):
        for command in NOT_TAKEN:
            with self.subTest(command):
                self.assertIsNone(gate_reads_inert.plain_line(command))

    def test_only_the_refusals_a_run_goes_on_after_start_with_the_code(self):
        self.assertTrue(gate_unread.refusals(["$("])[0].startswith(gate_unread.GO_ON))
        self.assertTrue(gate_installs.LEAN_REFUSAL.startswith(gate_unread.GO_ON))
        self.assertFalse(gate_unread.POSITIONAL_REFUSAL.startswith(gate_unread.GO_ON))
        self.assertEqual(gate_seen.rule_ids(f"- {gate_unread.refusals(['$('])[0]}\n- [go-on] install: x"),
                         ["the gate cannot read this command", "install"])


if __name__ == "__main__":
    unittest.main()
