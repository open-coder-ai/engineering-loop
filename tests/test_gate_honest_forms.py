"""Five everyday forms: the ones that pass, the plain form a refusal names, and the time long lines take.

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

ROOT = os.path.dirname(SCRIPTS)
ABOVE = os.path.dirname(ROOT).replace(os.sep, "/")


def script(code, tail=""):
    return f"python3 - <<'EOF'\n{code}\nEOF{tail}"


EDIT = f"p = 'slug.py'\ns = open(p).read().replace('{ABOVE}', '~')\nopen(p, 'w').write(s)"
SCRIPTS_PASS = [
    script(f"import os\nfor b, d, f in os.walk('{ABOVE}'):\n    for n in f:\n"
           f"        print(os.path.join(b, n).replace('{ABOVE}', '~'))"),
    script(f"import glob\nfor p in glob.glob('{ABOVE}'):\n    print(p.replace('{ABOVE}', '~'))"),
    script(f"import os\nprint(os.listdir('{ABOVE}'), os.path.expanduser('~'), 'a'.replace('a', 'b'))"),
    script(f"import os\np = 'slug.py'\ns = open(p).read().replace('{ABOVE}', os.environ.get('HOME', ''))\n"
           "open(p, 'w').write(s)"),
    script(f"p = 'slug.py'\ns = open(p).read()\nif not s.startswith('{ABOVE}'):\n    raise SystemExit('no')\n"
           "open(p, 'w').write(s)"),
    script(f"from pathlib import Path\np = Path('slug.py')\ns = p.read_text()\nprint(Path.home(), '{ABOVE}' in s)\n"
           "p.write_text(s.replace('a', 'b'))"),
    script(EDIT, "\ngit log --oneline -3 2>&1 | head -2"),
    script(EDIT, "\ngit diff --stat"),
    script(EDIT, "\ngit status --short && git diff --name-only"),
    f"cd . && python3 - <<'EOF' && git diff\n{EDIT}\nEOF",
]

ARGUMENTS_PASS = [
    "wc -l $(git ls-files '*.py')",
    "cat $(git ls-files)",
    "grep -n slug $(git diff --name-only HEAD)",
    "ls -l $(which python3)",
    "head -n 5 $(git ls-files) | tail -3",
    "wc -l $(git ls-files) 2>&1 | tail -1",
    "tail -n 2 \"$(git rev-parse --show-toplevel)/slug.py\" && echo ok",
    "grep -c def `git ls-files`",
]

# These passed before as well; they are held here beside the ones above.
STILL_PASS = [
    "git ls-files | xargs grep -n slug",
    "find . -name '*.py' -print0 | xargs -0 wc -l",
    "git diff --name-only | xargs head -n 5",
    "ls *.py | xargs -I{} cat {}",
    "D=/tmp/base; git -C $D log --oneline -3",
    "D=/tmp/base && git -C \"$D\" status --short",
    "cat > notes.md <<'EOF'\nDo not run `git push origin main`; open a pull request.\nEOF",
    "cat >> NOTES.md <<'EOF'\nThe gate refused: gh pr merge 3\nEOF",
]

NAMED = [
    (script(EDIT, "\npython3 -m pytest -q"), "as their own call"),
    ("ls | xargs -I{} sh -c 'wc -l {}'", "xargs grep, xargs wc"),
    ("W=$PWD; git -C $W status", "D=/path/to/folder"),
    ("cat > notes.md <<EOF\nDo not run `git push origin main`.\nEOF", "<<'EOF'"),
]


class Passing(LeanWalk):
    def walked(self):
        out = self.step(self.first())
        self.points(out)
        self.step(next_line(out))

    def test_everyday_forms_pass(self):
        self.walked()
        for line in SCRIPTS_PASS + ARGUMENTS_PASS + STILL_PASS:
            with self.subTest(line):
                self.judge(line)

    def test_a_refusal_names_the_plain_form(self):
        self.walked()
        for line, words in NAMED:
            with self.subTest(line):
                self.refused(line, words.replace('"', '\\"'))


class Long(unittest.TestCase):
    """Each changed reader, on lines of 60,000 signs and more."""

    def quick(self, work):
        start = time.perf_counter()
        work()
        self.assertLess(time.perf_counter() - start, 1)

    def test_the_script_reader(self):
        head = "python3 - <<'EOF'\nprint(1)\nEOF"
        for line in (head + "\ngit diff" * 8000, head + " && git status" * 5000, head + "\n" * 60000 + "x",
                     head + " " * 60000 + "x", head + "\npython3 -m pytest" + " a" * 30000 + " ;",
                     head + "\ngit diff" + " --stat" * 10000 + " >x", "cd a && " * 8000 + head,
                     "python3 - <<'EOF'\n" + "EOF \n" * 12000 + "EOF"):
            with self.subTest(line[:60]):
                self.assertGreater(len(line), 60000 - 1)
                self.quick(lambda: gate_judge_specs_code.written_paths(line))

    def test_the_argument_reader(self):
        for line in ("cat $(ls)" + " a" * 30000, "cat $(ls)" + " | tail" * 9000, "cat $(ls) " * 6000,
                     "cat $(ls) | tail " + "-n 1 " * 12000 + ">", "cat $(ls) " + "2>&1 " * 12000):
            start = line.index("$(")
            sub = {"start": start, "end": start + 5, "quoted": False, "inner": "ls", "body": False}
            with self.subTest(line[:60]):
                self.assertGreater(len(line), 59999)
                self.quick(lambda: gate_reads_args.to_a_reader(line, line.replace("$(ls)", ""), sub, {"subs": [sub], "breaks": [-1]}))


if __name__ == "__main__":
    unittest.main()
