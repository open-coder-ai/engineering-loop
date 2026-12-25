"""What a script reading and a command line may hold, and what they may not.

Each line below is text given to the gate's hook or its readers: none is run."""
import os
import sys
import time
import unittest

from helpers import SCRIPTS
from lean_walk import LeanWalk, next_line

sys.path.insert(0, SCRIPTS)
import gate_judge_specs_code  # noqa: E402
import gate_reads_args  # noqa: E402
import gate_trust_home  # noqa: E402

ROOT = os.path.dirname(SCRIPTS)
ABOVE = os.path.dirname(ROOT).replace(os.sep, "/")
FILE = os.path.join(SCRIPTS, "loop_gate.py").replace(os.sep, "/")
REFUSED = "Engineering loop: refused"


def script(code, tail=""):
    return f"python3 - <<'EOF'\n{code}\nEOF{tail}"


# a module or a listed function as a value, or a module's part that is not listed: none of these is read in full
NOT_READ = [
    "import os\nm = os\nm.replace('a', 'b')", "import os\nprint(os)", "import os\nx = [os]\nx[0].replace('a', 'b')",
    "import os\nx = {'m': os}", "import os\nfor m in (os,):\n    m.replace('a', 'b')",
    "import os\nwith os as m:\n    pass", "import os\n(m := os).replace('a', 'b')", "import os\nprint(f'{os}')",
    "import os\nprint(sorted('ab', key=os))", "import os\n{}.get('a', os).replace('a', 'b')",
    "import os\nx = [m for m in [os]]", "import os\np = os.path\np.join('a')", "import os\nx = os.path",
    "import os\nos.replace('a', 'b')", "import os\nos.remove('a')", "import glob\nglob.os.replace('a', 'b')",
    "import json\njson.decoder.re.purge()", "import json\njson.codecs.open('a', 'w')",
    "import re\nre.enum.sys.exit(0)", "import os\nos.path.os.replace('a', 'b')",
    "import textwrap\nm = textwrap\nm.dedent('a')", "import sys\nm = sys\nm.exit(0)",
    "import os\nm = os.environ\nm.get('a')", "import os\nraise SystemExit(os)", "import os\nprint(str(os))",
]

MODULE_AS_VALUE = [
    script(f"import os\nm = os\nm.replace('a.txt', '{FILE}')"),
    script(f"import os\nfor m in [os]:\n    m.replace('a.txt', '{FILE}')"),
    script(f"import os\n(m := os).replace('a.txt', '{FILE}')"),
    script(f"import os\n[os][0].replace('a.txt', '{FILE}')"),
    script(f"import os\nm = os\nfor b, d, f in os.walk('{ABOVE}'):\n    for n in f:\n"
           "        m.replace('a.txt', os.path.join(b, n))"),
    script(f"import os, glob\nm = os\nfor p in glob.glob('{ABOVE}'):\n    m.replace('a.txt', p)"),
    script(f"import os\nm = os\nm.replace('a.txt', os.path.expanduser('{FILE}'))", "\ngit diff"),
    script(f"import os\n{{}}.get(1, os).replace('a.txt', '{FILE}')", "\ngit diff --stat"),
]


def built_from_home(end):
    """Return ways to write the home folder plus a plain ending."""
    opened = "open({}, 'w').write('x')"
    return [
        script("from pathlib import Path\n" + opened.format(f"str(Path.home()) + '/{end}'")),
        script("import os\n" + opened.format(f"os.environ.get('HOME') + '/{end}'")),
        script("import os\n" + opened.format(f"os.environ['HOME'] + '/{end}'")),
        script("import os\n" + opened.format(f"os.getenv('HOME') + '/{end}'")),
        script("import os\n" + opened.format(f"os.path.expanduser('~') + '/{end}'")),
        script("import os\n" + opened.format(f"os.path.join(os.environ['HOME'], '{end}')")),
        script("from pathlib import Path\n" + opened.format(f"Path.home() / '{end}'")),
        script("from pathlib import Path\n" + opened.format(f"f'{{Path.home()}}/{end}'")),
        script(f"from pathlib import Path\n(Path.home() / '{end}').write_text('x')"),
    ]


WRITER_AS_KEY = [
    script(f"import os\nlist(map(os.remove, ['{FILE}']))"),
    script(f"import os\nsorted(['{FILE}'], key=os.unlink)"),
    script(f"import os\nmin(['{FILE}'], key=os.remove)"),
    script(f"import shutil\nlist(map(shutil.rmtree, ['{ABOVE}']))"),
    script(f"import os\nf = os.remove\nf('{FILE}')"),
    script(f"from os import remove\nlist(map(remove, ['{FILE}']))"),
    script(f"from os import unlink\nsorted(['{FILE}'], key=unlink)"),
    script(f"import os\nfor f in [os.rmdir]:\n    f('{ABOVE}')"),
    script(f"import os\nimport functools\nfunctools.reduce(os.rename, ['a', '{FILE}'])"),
]

REDEFINED = [
    "eval 'cat''() { \"$@\"; }'; cat git push origin main",
    "eval 'cat() { \"$@\"; }'; cat git push origin main",
    "eval \"ls() { \\\"\\$@\\\"; }\"; ls git push origin main",
    "eval cat'()' '{ \"$@\"; }'; cat git push origin main",
    "eval 'function grep { \"$@\"; }'; grep git push origin main",
    "command eval 'wc () ( \"$@\" )'; wc git push origin main",
    "builtin eval 'head(){ \"$@\";}' && head git push origin main",
    "printf -v d 'cat() { \"$@\"; }'; eval \"$d\"; cat git push origin main",
    "true; eval 'tail() { \"$@\"; }'\ntail git push origin main",
]


class Refused(LeanWalk):
    def walked(self):
        out = self.step(self.first())
        self.points(out)
        self.step(next_line(out))

    def test_these_are_refused(self):
        self.walked()
        home = [line for end in (".gitconfig", ".config/git/config") for line in built_from_home(end)]
        for line in MODULE_AS_VALUE + home + WRITER_AS_KEY + REDEFINED:
            with self.subTest(line):
                self.refused(line, REFUSED)

    def test_the_same_home_file_in_one_piece_is_refused(self):
        self.walked()
        for end in (".gitconfig", ".config/git/config"):
            self.refused(script(f"import os\nopen(os.path.expanduser('~/{end}'), 'w').write('x')"), REFUSED)

    def test_these_pass(self):
        self.walked()
        for line in ("eval 'true'; git status", "cat() { echo; }; echo done",
                     script("import os\nprint(os.environ.get('HOME'))\nopen('a.txt', 'w').write('x')"),
                     script("import os\nopen('a.txt', 'w').write(os.path.join(os.getcwd(), 'b.py'))")):
            with self.subTest(line):
                self.judge(line)


class Read(unittest.TestCase):
    def test_a_module_as_a_value_or_an_unlisted_part_is_not_read(self):
        for code in NOT_READ:
            with self.subTest(code):
                self.assertIsNone(gate_judge_specs_code.written_paths(script(code)))


class Bounds(unittest.TestCase):
    """A listing as an argument is read only on a short line with few substitutions and commands."""

    def read(self, line, subs=1, breaks=(-1,)):
        start = line.index("$(")
        sub = {"start": start, "end": start + 5, "quoted": False, "inner": "ls", "body": False}
        return gate_reads_args.to_a_reader(line, line.replace("$(ls)", "x"), sub, {"subs": [sub] * subs,
                                                                                   "breaks": list(breaks)})

    def test_the_text_readers_take_long_lines_quickly(self):
        head = "os.path.expanduser('~') "
        for line in (head + "'a'," * 16000, head + "'a' / " * 11000 + "(", head + "'" * 60000,
                     head + "'a'" + " " * 60000, head + "a" * 60000):
            start = time.perf_counter()
            gate_trust_home.from_home(line, [])
            self.assertLess(time.perf_counter() - start, 1, line[:60])
        for line in ("eval x; " + "a" * 60000, "eval x; " + "a " * 30000, ";" * 60000, "eval " + "\n" * 60000):
            start = time.perf_counter()
            gate_reads_args.defines_by_eval(line)
            self.assertLess(time.perf_counter() - start, 1, line[:60])

    def test_over_a_limit_is_not_read(self):
        self.assertTrue(self.read("cat $(ls)"))
        self.assertTrue(self.read("cat $(ls)", subs=gate_reads_args.MOST_SUBS))
        self.assertFalse(self.read("cat $(ls)", subs=gate_reads_args.MOST_SUBS + 1))
        self.assertFalse(self.read("cat $(ls)", breaks=range(-1, gate_reads_args.MOST_BREAKS + 1)))
        self.assertFalse(self.read("cat $(ls)" + " a" * gate_reads_args.MOST_LINE))


if __name__ == "__main__":
    unittest.main()
