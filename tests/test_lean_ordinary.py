"""A day's ordinary commands go through the gate's hook in a lean run: what is refused is named, one by one."""
import os

import lean_ordinary
from helpers import write
from lean_walk import LeanWalk, next_line

FILES = (("src/app.py", "x = 1\n"), ("app.py", "def total():\n    pass\n"), ("cfg", "ver 1\n"), ("VERSION", "1\n"),
         ("names.txt", "a\n"), ("go.mod", "module x\ngo 1.22\n"),
         ("package.json", '{"name": "x", "devDependencies": {"jest": "1", "vitest": "1", "typescript": "1", '
                          '"eslint": "1"}}\n'))
# Refused today; a new one here is a new stop for a run.
REFUSED = [
    'echo "files: `ls src`" > list.txt',
    'v=$(grep ver cfg); git grep "$v"',
    'names=$( (ls a*.py) | sort ); run-tests $names',
    'echo "x $(ls | paste -s)" >> notes; python3 step.py next',
    'for n in 1 20 40; do sed -n "$n,$((n+5))p" app.py; done',
    'n=$(grep -n "def total" app.py | cut -d: -f1); sed -n "$n,$((n+10))p" app.py',
    'ls t/* | xargs -P 4 -I F sh -c \'python3 "$1"\' _ F',
    'git remote add origin /tmp/bare && git fetch',
    "wc -l $(git ls-files '*.py')",
    "head -5 $(find . -name '*.java' | head -1)",
    'python3 -m pytest $(git diff --name-only | grep test_) -q',
    'files=$(git diff --name-only); echo $files',
    'out=$(python3 -m unittest tests.test_app 2>&1); echo "$out" | tail -3',
    'result=$(go test ./cart 2>&1 | tail -1); echo "$result"',
    'cat <<EOF > list.txt\nbuilt on $(date +%F)\nEOF',
    'for f in src/*.py; do echo "$f: $(wc -l < "$f")"; done',
    'for f in $(ls tests); do echo "$f"; done',
    'if [ -f go.mod ]; then echo "go $(grep "^go " go.mod)"; fi',
    'diff <(sort a.txt) <(sort b.txt)',
    'total=$(wc -l < app.py); echo $((total / 2))',
    'python3 -c "$(cat snippet.py)"',
    "find . -name '*.py' -newer $(ls -t src/*.py | tail -1)",
    'printf \'files: %s\\n\' "$(ls src | tr \'\\n\' \' \')"',
    'version=$(node -p \'require("./package.json").version\'); echo $version',
    'echo "py $(python3 --version 2>&1)"',
    'ls -la "$(dirname "$(which python3)")"',
]
# refused on Windows as well, seen on a hosted runner; why it differs there is open
if os.name == "nt":
    REFUSED.append('tmp=$(mktemp -d); cp -r src "$tmp"/; ls "$tmp"')


class Day(LeanWalk):
    def test_only_the_named_commands_are_refused(self):
        out = self.step(self.first())
        self.points(out)
        self.step(next_line(out))
        for path, text in FILES:
            write(self.repo, path, text)
        refused = [command for command in lean_ordinary.commands() if '"deny"' in self.gate(command)]
        self.assertEqual(refused, REFUSED, {command: self.gate(command) for command in set(refused) ^ set(REFUSED)})
