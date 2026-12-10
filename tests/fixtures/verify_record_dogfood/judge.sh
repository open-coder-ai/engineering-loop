#!/usr/bin/env bash
# S-B11: build one verify-record fixture in a temporary folder and judge it with the same `verify_record.py ci` line
# docs/examples/verify-record.yml runs. Usage: judge.sh <checker checkout> genuine|forged. Exits with ci's exit code.
#   genuine: the loop's own stamp and seal over two passing rows.
#   forged:  the loop's own stamp and seal over an honest failing row, then the row hand-edited to a pass (the F5 case).
set -eu
checker=$(cd "$1" && pwd)
kind=$2
here=$(cd "$(dirname "$0")" && pwd)
script=$checker/plugins/engineering-loop/scripts/verify_record.py
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git_() { git -C "$1" -c user.name=Fixture -c user.email=fixture@example.com -c commit.gpgsign=false "${@:2}"; }

mkdir -p "$work/production/tests" "$work/specs/project/001-export"
git -C "$work/production" init -q -b main
git -C "$work/specs" init -q -b main
echo "assert export() == 1" > "$work/production/tests/test_export.py"
git_ "$work/production" add -A
git_ "$work/production" commit -q -m tests
echo "github.com/acme/app" > "$work/specs/project/.production-key"
cp "$here/spec.md" "$work/specs/project/001-export/spec.md"
git_ "$work/specs" add -A
git_ "$work/specs" commit -q -m spec

spec=$work/specs/project/001-export
rows=rows-genuine.md
if [ "$kind" = forged ]; then rows=rows-failed.md; fi
{
  printf '# Verify: Export\n\n'
  python3 "$script" stamp "$spec" --repo "$work/production"
  printf '\n## Every requirement\n'
  printf '| ID | Wording (from the spec) | Tests that prove it (file, name) | Ran and passed | Code (file, lines) | Result | Reason |\n'
  printf '| --- | --- | --- | --- | --- | --- | --- |\n'
  cat "$here/$rows"
} > "$spec/verify.md"
python3 "$script" seal "$spec"
if [ "$kind" = forged ]; then
  sed -i -e 's/| 0 passed, 1 failed |/| yes: 1 passed |/' -e 's/| fail | NameError |/| pass | |/' "$spec/verify.md"
fi
git_ "$work/specs" add -A
git_ "$work/specs" commit -q -m record

HEAD_SHA=$(git -C "$work/production" rev-parse HEAD)
SPEC_FOLDER=project/001-export
# The line below is the one in docs/examples/verify-record.yml (checker, production and specs are plain checkouts).
HOME=$work/no-home ENGINEERING_LOOP_HOME=$work/none python3 "$script" ci \
  --specs "$work/specs" --production "$work/production" --head "$HEAD_SHA" --spec-folder "$SPEC_FOLDER" --merge
