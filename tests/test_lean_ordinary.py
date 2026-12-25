"""A day's ordinary commands go through the gate's hook in a lean run: what is refused is named, one by one."""
import lean_ordinary
from helpers import write
from lean_walk import LeanWalk, next_line

FILES = (("src/app.py", "x = 1\n"), ("app.py", "def total():\n    pass\n"), ("cfg", "ver 1\n"), ("VERSION", "1\n"),
         ("names.txt", "a\n"), ("go.mod", "module x\ngo 1.22\n"),
         ("package.json", '{"name": "x", "devDependencies": {"jest": "1", "vitest": "1", "typescript": "1", '
                          '"eslint": "1"}}\n'))
# Refused today, each for a reason the refusal names a way round; a new one here is a new stop for a run.
REFUSED = [
    'v=$(grep ver cfg); git grep "$v"',
    "names=$( (ls a*.py) | sort ); run-tests $names",
    'echo "x $(ls | paste -s)" >> notes; python3 step.py next',
    "ls t/* | xargs -P 4 -I F sh -c 'python3 \"$1\"' _ F",
    "git remote add origin /tmp/bare && git fetch",
    "python3 -m pytest $(git diff --name-only | grep test_) -q",
    'if [ -f go.mod ]; then echo "go $(grep "^go " go.mod)"; fi',
    "total=$(wc -l < app.py); echo $((total / 2))",
    'python3 -c "$(cat snippet.py)"',
    "find . -name '*.py' -newer $(ls -t src/*.py | tail -1)",
    "version=$(node -p 'require(\"./package.json\").version'); echo $version",
]


class Day(LeanWalk):
    def test_only_the_named_commands_are_refused(self):
        out = self.step(self.first())
        self.points(out)
        self.step(next_line(out))
        for path, text in FILES:
            write(self.repo, path, text)
        refused = [command for command in lean_ordinary.commands() if '"deny"' in self.gate(command)]
        self.assertEqual(refused, REFUSED)
