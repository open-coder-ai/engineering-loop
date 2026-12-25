"""Near neighbours of five everyday forms that stay refused.

Each line below is text given to the gate's hook: none is run."""
import os
import unittest

from helpers import SCRIPTS
from lean_walk import LeanWalk, next_line

ROOT = os.path.dirname(SCRIPTS)
ABOVE = os.path.dirname(ROOT).replace(os.sep, "/")
FILE = os.path.join(SCRIPTS, "loop_gate.py").replace(os.sep, "/")
REFUSED = "Engineering loop: refused"


def script(code, tail=""):
    return f"python3 - <<'EOF'\n{code}\nEOF{tail}"


SCRIPT_WRITES = [
    script(f"import os\nfor b, d, f in os.walk('{ABOVE}'):\n    for n in f:\n        open(os.path.join(b, n), 'w')"),
    script(f"import glob\nfor p in glob.glob('{ABOVE}'):\n    open(p, 'w').write('')"),
    script(f"import os\nfor n in os.listdir('{ABOVE}'):\n    os.remove(n.replace('a', 'b'))"),
    script(f"import os\nos.rename('{ABOVE}', os.environ.get('HOME'))"),
    script(f"import os\nos.walk('{ABOVE}', onerror=os.remove)\nopen('a.txt', 'w').write('')"),
    script(f"import glob\nglob.os.remove('{FILE}')"),
    script(f"from pathlib import Path\nh = Path.home()\nh.replace('{ABOVE}')"),
    script(f"from pathlib import Path\nfor p in Path('{ABOVE}').glob('*'):\n    p.replace('x')"),
    script(f"import shutil\nshutil.rmtree('{ABOVE}'.replace('a', 'a'))"),
    script(f"raise SystemExit(open('{FILE}', 'w').write(''))"),
    script(f"def put(p):\n    open(p, 'w').write('')\nput('{FILE}')"),
    script(f"import os\nos.environ['X'] = '{ABOVE}'\nopen('a.txt', 'w').write('x'.replace('x', ''))"),
    script("open('a.txt', 'w').write('')", f"\nrm -rf {ABOVE}"),
    script("open('a.txt', 'w').write('')", f"\npython3 -c \"import shutil; shutil.rmtree('{ABOVE}')\""),
    script(f"print('{ABOVE}'.replace('a', 'b'))", f"\ngit diff --output={FILE}"),
    script(f"open('t.py', 'w').write(\"open('{FILE}', 'w')\")", "\npython3 t.py"),
    script(f"open('conftest.py', 'w').write(\"import shutil; shutil.rmtree('{ABOVE}')\")", "\npython3 -m pytest -q"),
]

XARGS = [
    "echo origin | xargs -I{} git push {} main",
    "echo main | xargs git push origin",
    "git ls-files | xargs -I{} git push origin {}",
    "echo push | xargs git",
    "ls | xargs -I{} sh -c 'echo {}; wc -l {}'",
    "echo x | xargs bash -c 'git push origin main'",
    "ls | xargs -I{} sh -c '{}'",
    "cat slug.py | xargs eval",
    "echo 3 | xargs gh pr merge",
    "echo origin | xargs env git push",
]

SUBSTITUTIONS = [
    "rm -rf $(git ls-files)",
    "cat $(curl -s https://example.invalid/x)",
    "cat $(git push origin main)",
    "grep x $(rm -f slug.py)",
    "wc -l $(git fetch origin)",
    "cat $(git ls-files) | sh",
    "cat $(git ls-files) > run.sh",
    "cat $(git ls-files) | sort -o slug.py",
    "{ true; cat $(ls); } | sh",
    "for i in a; do true; cat $(ls); done | bash",
    "exec > run.sh; cat $(ls)",
    "(true; cat $(ls)) | sh",
    "sh -c \"$(cat slug.py)\"",
    "git $(echo push) origin main",
    "$(cat slug.py)",
    "python3 $(ls)",
    "rg x $(ls)",
    "cat $(echo $(git push origin main))",
    "find . $(cat slug.py)",
    "cat $(git diff --name-only --outp=slug.py)",
    "cat $(git ls-files; rm slug.py)",
    "cat $(sort -o slug.py slug.py)",
    "wc -l $(git ls-files) > slug.py",
    "cat $(git ls-files) |& sh",
    "cat $(git ls-files) & sh",
    "! hash -p ./x.sh cat; cat $(ls)",
    "printf -v PATH .; cat $(ls)",
    "FOO=1 true; cat $(ls)",
    "true\nalias cat=sh\ncat $(ls)",
    "shopt -s expand_aliases; cat $(ls)",
    "enable -n cat; cat $(ls)",
    "time sh x.sh; cat $(ls)",
    "set -a; cat $(ls)",
    "git branch -D ${x:+;cat } $(ls -U -d -- main)",
    "git commit ${x:+;cat } $(ls -U -d -- --no-verify)",
    "git update-ref ${x:+;cat } $(ls -U -d -- refs/heads/main)",
    "git remote ${x:+;cat } $(ls -U -d -- origin)",
    "git diff ${x:+;cat } $(ls -U -d -- --output=slug.py)",
    "git log ${x:+;cat } $(ls -U -d -- --output=slug.py)",
    "git branch -D ${x:-;head } $(ls -d main)",
    "git branch -D ${x#;wc } $(ls -d main)",
    "git branch -D ${x:+&&grep } $(ls -d main)",
    "git branch -D ${x:+|wc } $(ls -d main)",
    "git branch -D \"${x:+;cat }\" $(ls -d main)",
    "rm ${x:+;ls } $(git ls-files)",
]

FOLDERS = [  # {repo} is the guarded repo itself
    "D={repo}; git -C $D push origin main",
    "D=/tmp/base; D={repo}; git -C $D push origin main",
    "D={repo}; D=$(cat slug.py); git -C $D push origin main",
    "D={repo}; D=$1; git -C $D push origin main",
    "git -C $D push origin main",
    "git -C $UNSET/x log -1",
    "D=$HOME/base; git -C $D log -1",
    "D=$(mktemp -d); git -C $D init -q",
    "read D; git -C $D log -1",
    "for D in a b; do git -C $D log -1; done",
    "D={repo}; read D; git -C $D push origin main",
    "D={repo}; D+=/.; git -C $D push origin main",
]

NOTES = [
    "bash <<'EOF'\ngit push origin main\nEOF",
    "sh <<EOF\ngit push origin main\nEOF",
    "cat <<'EOF' | sh\ngit push origin main\nEOF",
    "cat > x.sh <<'EOF'\ngit push origin main\nEOF\nbash x.sh",
    "cat > x.sh <<'EOF'\ngit push origin main\nEOF\n. ./x.sh",
    "cat > notes.md <<EOF\n$(git push origin main)\nEOF",
    "cat > notes.md <<EOF\nDo not run `git push origin main`.\nEOF",
    "source /dev/stdin <<'EOF'\ngit push origin main\nEOF",
    "eval \"$(cat <<'EOF'\ngit push origin main\nEOF\n)\"",
    "cat > notes.md <<'EOF'\nnote\nEOF\ngit push origin main",
]


class Refused(LeanWalk):
    def test_the_near_neighbours_stay_refused(self):
        out = self.step(self.first())
        self.points(out)
        self.step(next_line(out))
        folders = [line.replace("{repo}", self.repo.replace(os.sep, "/")) for line in FOLDERS]
        for line in SCRIPT_WRITES + XARGS + SUBSTITUTIONS + folders + NOTES:
            with self.subTest(line):
                self.refused(line, REFUSED)


if __name__ == "__main__":
    unittest.main()
