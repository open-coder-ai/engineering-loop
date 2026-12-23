"""EL-LIVE-4: a script's $1, $@ and a function's $1 read as the words written for them, and only then.

The live case: a verifier's own script made scratch copies with `mk() { mkdir -p "build/$1"; }; mk scratch`, and the
gate refused `build/$1` as a path it cannot tell. Each new reading has its twins here: the same script handed a
protected file, and every way of handing a word on that the reading does not follow.
"""
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from helpers import SCRIPTS, bashed, write
from test_gate_layout2 import Layout2Base
from test_gate_plugin_script_run import PluginBase

sys.path.insert(0, SCRIPTS)
import person_step
from gate_script_words import filled, readings

SCRATCH = """set -u
cd "$1" || exit 9
mk() { mkdir -p "build/$1" && cp -r a tests "build/$1/"; }
run() { echo "== $1"; python3 -m unittest discover -s "build/$1/tests" 2>&1 | grep -E '^(FAIL|OK)'; }
mk scratch
run scratch
mk scratch-count
for m in count check; do run "scratch-$m"; done
"""


class Filled(unittest.TestCase):
    """The text the gate judges."""

    def test_the_words_of_each_call_are_read_into_the_function(self):
        text = filled(SCRATCH, ["/tmp/x"])
        self.assertIn('cd "/tmp/x" || exit 9', text)
        self.assertIn('mkdir -p "build/scratch" && cp -r a tests "build/scratch/"', text)
        self.assertIn('mkdir -p "build/scratch-count"', text)
        self.assertNotIn('mkdir -p "build/$1"', text)
        self.assertIn('echo "== $1"', text, "run is called with a built word: it stays as it is")

    def test_the_words_after_the_script_are_read(self):
        self.assertEqual(filled('rm "$1/a" ${2}\necho "$@"', ["x", "y"]), 'rm "x/a" y\necho x y')

    def test_a_word_that_is_not_plain_is_not_read(self):
        for word in ("a b", "$X", "*.py", "~", "{a,b}", "$(pwd)", "a;b", ""):
            self.assertEqual(filled('rm "$1"', [word]), 'rm "$1"', word)
        self.assertEqual(filled('rm "$2"', ["x"]), 'rm "$2"', "no such word")
        self.assertEqual(filled('rm "$1"', None), 'rm "$1"', "the line does not say the words")

    def test_nothing_is_read_where_the_words_can_move_or_be_handed_on_unseen(self):
        body = 'mk() { rm -r "build/$1"; }\nmk a\n'
        for extra in ('shift', 'set -- /etc', 'set x', 'IFS=/', 'eval "$x"', 'c=mk; $c /etc', '"$c" /etc', 'm"k" /etc',
                      'm\\k /etc', 'x=$(mk /etc)', 'echo /etc | xargs mk',
                      'mk "$X"', 'mk /etc/*', 'if mk /etc; then :; fi',
                      'mk() { :; }', "trap 'mk /etc' EXIT", '. other.sh', "cat <<X\nX", 'echo "`mk /etc`"',
                      'true | mk /etc', 'time $c /etc', 'V=1 $c /etc',
                      'function f { rm "$1"; }\nf /etc', 'f()\n{ rm "$1"; }\nf /etc', 'f() ( rm "$1" )\nf /etc',
                      'case x in x) $c /etc;; esac', 'diff <($c /etc) b', 'echo "$($c /etc)"', 'set -e -- /etc',
                      'set -o nounset /etc', 'builtin set -- /etc', 'coproc $c /etc', 'V="a b" $c /etc',
                      '>log $c /etc', 'export -f mk', 'command_not_found_handle() { mk "$@"; }'):
            self.assertEqual(filled(body + extra, ["x"]), body + extra, extra)

    def test_set_with_flags_only_leaves_the_words(self):
        for flags in ("set -u", "set -euo pipefail", "set +x"):
            self.assertIn("rm x", filled(flags + "\nrm $1", ["x"]), flags)

    def test_a_function_that_moves_folder_is_read_as_written(self):
        body = 'mk() { cd "$1" && rm -r build; }\nmk a\n'
        self.assertEqual(filled(body, []), body)

    def test_a_positional_in_single_quotes_is_left_to_the_gate(self):
        body = "f() { bash -c 'rm \"$1\"' _ \"$1\"; }\nf x\n"
        self.assertEqual(filled(body, []), body)


class CallPlaces(unittest.TestCase):
    """The second reading, with each body at its calls, stays small."""

    def test_functions_that_call_each_other_are_judged_as_written(self):
        names = [f"f{number}" for number in range(4)]
        script = "".join(f'{name}() {{ rm "$1"; ' + "".join(f"{other} a; " for other in names if other != name) + "}\n"
                         for name in names) + "f0 a\n"
        began = time.process_time()
        self.assertEqual(readings(script, []), [script])
        self.assertLess(time.process_time() - began, 5)


class Judged(PluginBase):
    """The same through the gate: the honest script passes, its twins do not."""

    def script(self, body):
        """Write a script in the checkout and return the command words that start it."""
        write(self.repo, "s.sh", body)
        return "bash " + bashed(os.path.join(self.repo, "s.sh"))

    def test_the_live_scratch_script_passes(self):
        os.makedirs(os.path.join(self.repo, "copy", "tests"))
        run = self.script(SCRATCH)
        self.assertEqual(self.refusals(f"{run} {bashed(os.path.join(self.repo, 'copy'))}", self.repo), [])

    def test_a_filled_body_is_judged_where_it_is_called_too(self):
        made = bashed(self.specs)
        for body in ('f() { echo x > "$1"; }\ncd ' + made + '\nf .git/config\n',
                     'f() { echo x > "$1"; }\npushd ' + made + '\nf .git/config\n',
                     'g() { cd ' + made + '; }\nf() { echo x > "$1"; }\ng\nf .git/config\n',
                     'f() { echo x > "$1"; }\ng() { f .git/config; }\ncd ' + made + '\ng\n'):
            self.assertTrue(self.refusals(f"echo y; {self.script(body)}", self.repo), body)
        self.assertEqual(self.refusals(self.script('f() { echo x > "$1"; }\nf notes.md\n'), self.repo), [])

    def test_words_added_by_the_runner_are_not_read(self):
        run = self.script('rm "$@"\n')
        self.assertNotEqual(self.refusals(f"echo {{scripts}}/gate_trust.py | xargs {run} a".format(
            scripts=bashed(self.scripts)), self.repo), [])

    def test_the_plugin_as_a_word_is_still_refused(self):
        target = os.path.join(self.scripts, "gate_trust.py")
        for body in ('rm "$1"\n', 'cp a "$1"\n', 'f() { rm "$1"; }\nf ' + bashed(target) + "\n"):
            self.assertTrue(self.refused(self.script(body) + " {scripts}/gate_trust.py"), body)

    def test_the_specs_repos_git_lock_as_a_word_is_still_refused(self):
        targets = (os.path.join(self.specs, ".git", "config"), os.path.join(self.specs, ".git", "index.lock"))
        for target in map(bashed, targets):
            self.assertTrue(self.refusals(f"rm {target}", self.repo), target)
            bodies = ('rm "$1"\n', target), ('rm "$@"\n', target), (f'f() {{ rm "$1"; }}\nf {target}\n', "")
            for body, words in bodies:
                self.assertTrue(self.refusals(f"{self.script(body)} {words}", self.repo), (target, body))

    def test_a_fetch_of_an_address_handed_as_a_word_is_refused(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        other = os.path.join(os.path.realpath(holder.name), "other")
        subprocess.run(["git", "init", "-q", other], check=True)
        subprocess.run(["git", "-C", other, "remote", "add", "seed", "../nowhere.git"], check=True)
        run = self.script('git -C "$1" fetch -q "$2"\n')
        self.assertEqual(self.refusals(f"{run} {bashed(other)} seed", self.repo), [])
        for address in ("https://e.example/x.git", "../nowhere.git", "unknown"):
            found = self.refusals(f"{run} {bashed(other)} {address}", self.repo)
            self.assertTrue(any("of a URL or a path" in item for item in found), (address, found))

class Approval(Layout2Base):
    """The person's approval (a one-use grant file) handed to a script as a word."""

    def test_a_script_given_the_grant_file_is_refused(self):
        with mock.patch.dict(os.environ, self.env):
            record = person_step.write_grant("project_run.py", ["unpark", "--item", "W001", "--repo", "."], self.repo,
                                             "x", "toolu_1", "s-1")
        grant = bashed(os.path.join(self.home, person_step.GRANT_DIR, record["line_sha256"][:32] + ".json"))
        script = bashed(os.path.join(self.repo, "s.sh"))
        for body, words in (('rm "$1"\n', grant), ('cp other "$1"\n', grant), (f'f() {{ rm "$1"; }}\nf {grant}\n', "")):
            write(self.repo, "s.sh", body)
            found = self.refusals(f"bash {script} {words}", self.repo)
            self.assertTrue(any("person-step-grants" in item for item in found), (body, found))


if __name__ == "__main__":
    unittest.main()
