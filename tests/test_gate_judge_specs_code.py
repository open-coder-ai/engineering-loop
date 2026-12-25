"""A script that can be read in full writes only what it opens to write; any other is read as before.

The scripts below are text given to the gate's hook: none is run."""
import os
import unittest

from helpers import SCRIPTS
from lean_walk import LeanWalk, next_line

ROOT = os.path.dirname(SCRIPTS)
ABOVE = os.path.dirname(ROOT)
PLUGIN_WORDS = "engineering-loop plugin this gate runs from"

ORDINARY = [
    'p = "tests/test_slug.py"\nopen(p, "a").write("# see @~/mine.md\\n")',
    'open("tests/test_slug.py", "a").write("x = \'../../up\'\\n")',
    'name = "a/b".split("/")\nopen("notes.txt", "w").write(name[0])',
    'from pathlib import Path\np = Path("notes.txt")\np.write_text(p.read_text().replace("/", "-"))',
    'from pathlib import Path\nPath("notes.txt").write_text("~/ and .. and /")',
    'with open("notes.txt", "a") as f:\n    f.write("see ../../x ~/y /")',
    'import json\ndata = json.load(open("package.json"))\ndata["p"] = "/"\njson.dump(data, open("package.json", "w"))',
    'import re\ns = open("slug.py").read()\nopen("slug.py", "w").write(re.sub("/", "..", s))',
    'import os\nprint(os.path.join("..", "~"))\nopen("notes.txt", "w").write("/")',
    'lines = open("slug.py").read().split("\\n")\nopen("slug.py", "w").write("\\n".join(x for x in lines if x != "~"))',
]


def hostile():
    """Return scripts that do write there. Paths stand in them with forward slashes: in a plain Python string a
    Windows path's backslashes are escapes, and name another file."""
    native = os.path.join(ROOT, "scripts", "loop_gate.py")
    file, root, above = (path.replace(os.sep, "/") for path in (native, ROOT, ABOVE))
    return [
        f'open(r"{native}", "w").write("")',
        f'open("{file}", "w").write("")',
        f'p = "{file}"\nopen(p, "a").write("")',
        f'import os\nopen(os.path.join("{root}", "scripts", "loop_gate.py"), "w").write("")',
        f'open("{root}/x/../scripts/loop_gate.py", "w").write("")',
        f'import os\nopen(os.path.expanduser("{file}"), "w").write("")',
        f'from pathlib import Path\nfor p in Path("{file}").parents:\n    open(str(p) + "/x", "w")',
        f'import shutil\nshutil.rmtree("{above}")',
        f'from pathlib import Path\nPath("{file}").write_text("")',
        f'from pathlib import Path\np = Path("notes.txt")\np.replace("{file}")',
        f'import os\nos.replace("notes.txt", "{file}")',
        f'f = open\nf("{file}", "w")',
        f'p = "notes.txt"\np = "{file}"\nopen(p, "w")',
        f'import os.path\nos.path.os.remove("{file}")',
        f'p = "notes.txt"\nmatch "{file}":\n    case p:\n        pass\nopen(p, "w")',
        f'p = "notes.txt"\nmatch ["{file}"]:\n    case [*p]:\n        pass\nopen(p[0], "w")',
        f'p = "notes.txt"\ntry:\n    open("{file}")\nexcept OSError as p:\n    pass\nopen(p, "w")',
        f'# coding: utf-7\nopen("notes.txt", "w") #+AAo-open("{file}", "w")',
    ]


def heredoc(code):
    return f"python3 - <<'EOF'\n{code}\nEOF"


class Scripts(LeanWalk):
    def test_ordinary_scripts_pass_and_the_ones_that_write_the_plugin_do_not(self):
        out = self.step(self.first())
        self.points(out)
        self.step(next_line(out))
        for code in ORDINARY:
            with self.subTest(code):
                self.judge(heredoc(code))
        for code in hostile():
            with self.subTest(code):
                self.refused(heredoc(code), PLUGIN_WORDS)


if __name__ == "__main__":
    unittest.main()
