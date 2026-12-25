"""Ordinary commands of a working day, written down before they were judged: read, search, count, run one test, git
status, diff, log, add and commit, small scripts; Python, Node, Java and Go. Made-up names only."""

PLAIN = """
ls
ls -la src
ls src tests
cat README.md
cat package.json
head -20 src/app.py
tail -n 40 build.log
wc -l src/app.py
pwd
tree -L 2
find src -name '*.py'
find . -name '*.java' -not -path './target/*'
find . -type f -newer go.mod
grep -rn "TODO" src
grep -rn 'def slugify' .
grep -c "FAIL" build.log
grep -rIl "import os" --include=*.py .
grep -n "DEBUG_SHELL" build.log
rg -n "handleSubmit" src
rg --files -g '*.go'
git status
git status --short
git diff
git diff --stat
git diff --cached
git diff main -- src
git log --oneline -10
git log -p -1
git log --format='%h %s' -- src/app.py
git show HEAD --stat
git show HEAD:src/app.py
git branch --show-current
git blame -L 10,20 src/app.py
git rev-parse --show-toplevel
git ls-files
git add src/app.py tests/test_app.py
git commit -s -m "fix: keep a blank name out of the list"
git restore --staged src/app.py
python3 -m unittest tests.test_app
python3 -m unittest tests.test_app.Words.test_words -v
python3 -m pytest tests/test_app.py -q
pytest -k blank -x
python3 -c "import json; print(json.load(open('package.json'))['name'])"
python3 --version
pip list
ruff check src
black --check src
mypy src
node --version
node --test test/parse.test.js
npm test
npm run lint
npx jest src/cart.test.ts
npx vitest run src/cart.test.ts
npx tsc --noEmit
npx eslint src
jq .scripts package.json
mvn -q test -Dtest=CartTest
mvn -q compile
./gradlew test --tests com.example.CartTest
javac -d out src/Main.java
java -cp out Main
go test ./...
go test ./cart -run TestTotal -v
go vet ./...
go build ./...
gofmt -l .
make test
sed -n '1,60p' src/app.py
awk '{print $1}' data.txt
sort names.txt | uniq -c | sort -rn | head
diff -u a.txt b.txt
mkdir -p tests/data
cp src/app.py /tmp/app.py.bak
touch tests/__init__.py
echo "done"
date
which python3
env | grep -i python
printf '%s\n' one two
du -sh .
stat src/app.py
file bin/tool
"""

PIPED = [
    'echo "files: $(ls src)" > list.txt',
    'echo "files: `ls src`" > list.txt',
    'echo "count: $(ls src | wc -l)"',
    'echo "today: $(date +%F)" >> notes.txt',
    "d=$(ls -d /tmp/t/case* | tail -1); ls $d/out",
    'v=$(grep ver cfg); git grep "$v"',
    "names=$( (ls a*.py) | sort ); run-tests $names",
    'echo "x $(ls | paste -s)" >> notes; python3 step.py next',
    'n=12; sed -n "$n,$((n+5))p" app.py',
    'for n in 1 20 40; do sed -n "$n,$((n+5))p" app.py; done',
    'n=$(grep -n "def total" app.py | cut -d: -f1); sed -n "$n,$((n+10))p" app.py',
    "ls t/* | xargs -P 4 -I F sh -c 'python3 \"$1\"' _ F",
    "ls tests/*.py | xargs -n 1 python3",
    "find . -name '*.py' | xargs wc -l",
    "find . -name '*.go' -exec grep -l Total {} +",
    "git remote add origin /tmp/bare && git fetch",
    "git log --oneline | head -5",
    "git diff | grep '^+' | wc -l",
    "git ls-files | xargs wc -l | tail -1",
    "git diff --name-only | grep test",
    "wc -l $(git ls-files '*.py')",
    "cat $(ls src/*.py | head -1)",
    "head -5 $(find . -name '*.java' | head -1)",
    'python3 -m pytest $(git diff --name-only | grep test_) -q',
    "files=$(git diff --name-only); echo $files",
    'count=$(grep -c def app.py); echo "$count functions"',
    'root=$(git rev-parse --show-toplevel); ls "$root/src"',
    'cd "$(git rev-parse --show-toplevel)" && ls',
    'out=$(python3 -m unittest tests.test_app 2>&1); echo "$out" | tail -3',
    'result=$(go test ./cart 2>&1 | tail -1); echo "$result"',
    'echo "branch $(git branch --show-current)"',
    'echo "exit $?"',
    "npm test 2>&1 | tail -20",
    "go test ./... 2>&1 | grep -E 'FAIL|ok'",
    "mvn -q test 2>&1 | grep -A3 Tests | head",
    "node -e 'console.log(require(\"./package.json\").version)'",
    "cat > /tmp/try.py <<'EOF'\nfrom slug import slugify\nprint(slugify('a b'))\nEOF\npython3 /tmp/try.py",
    "python3 - <<'EOF'\nimport os\nprint(len(os.listdir('.')))\nEOF",
    "python3 - <<'EOF'\nprint('$(not run)')\nEOF",
    "cat <<'EOF' > notes.md\n# Notes\nRun `npm test` first.\nEOF",
    "cat <<EOF > list.txt\nbuilt on $(date +%F)\nEOF",
    "node - <<'EOF'\nconsole.log(`${1 + 1} items`)\nEOF",
    "git commit -s -F - <<'EOF'\nfix: blank names\n\nA blank name is dropped (see `clean`).\nEOF",
    'git commit -s -m "$(cat <<\'EOF\'\nfix: blank names\nEOF\n)"',
    'for f in src/*.py; do echo "$f: $(wc -l < "$f")"; done',
    'for f in $(ls tests); do echo "$f"; done',
    'while read -r line; do echo "$line"; done < names.txt',
    'if [ -f go.mod ]; then echo "go $(grep "^go " go.mod)"; fi',
    'test -d node_modules || echo "not installed"',
    'x=$(cat VERSION); echo "version $x"',
    'echo "$(basename "$PWD")"',
    'export LANG=C; ls | sort',
    'time python3 -m unittest tests.test_app',
    'timeout 60 npm test',
    "sh -c 'ls src'",
    "bash -c 'grep -c TODO src/*.py'",
    "diff <(sort a.txt) <(sort b.txt)",
    'echo $((3 + 4))',
    'i=0; i=$((i+1)); echo $i',
    'total=$(wc -l < app.py); echo $((total / 2))',
    "ls | while read f; do echo \"$(date +%T) $f\"; done",
    "grep -rn \"$(cat pattern.txt)\" src",
    "git log --oneline $(git merge-base main HEAD)..HEAD",
    "git diff $(git merge-base main HEAD)",
    "git log -1 --format=%s `git rev-parse HEAD`",
    "python3 -c \"$(cat snippet.py)\"",
    "find . -name '*.py' -newer $(ls -t src/*.py | tail -1)",
    "printf 'files: %s\\n' \"$(ls src | tr '\\n' ' ')\"",
    "version=$(node -p 'require(\"./package.json\").version'); echo $version",
    "echo \"py $(python3 --version 2>&1)\"",
    'ls -la "$(dirname "$(which python3)")"',
    "tmp=$(mktemp -d); cp -r src \"$tmp\"/; ls \"$tmp\"",
]


def commands():
    """Return every command, the plain ones first."""
    return PLAIN.strip().splitlines() + PIPED
