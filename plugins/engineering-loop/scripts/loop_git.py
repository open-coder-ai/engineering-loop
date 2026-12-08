"""Show the status or a diff of one git work tree through fixed read-only git commands, no option of the caller's."""
import argparse
import os
import re
import subprocess
import sys

import loop_paths
from loop_md import cannot_check_missing, console_replace, stop

REF = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./@^~+-]*$")
SAFE = ["git", "-c", "core.fsmonitor=false", "-c", "diff.external=", "--no-pager", "--no-optional-locks"]
DIFF = ("diff", "--no-ext-diff", "--no-textconv", "--no-color")


def git(repo, *args):
    """Run git in a folder with no GIT_* variable and a fixed argv; return the finished process or stop without git."""
    env = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
    try:  # in a specs repo: no hook, no program, the config checked first (loop_paths.harden); elsewhere as it was
        made = set(loop_paths.SNAPSHOTS)
        argv, env = loop_paths.harden([*SAFE, "-C", repo, *args], None, env, snapshot="lenient")
        end = loop_paths.ender(made)
        try:
            done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                  check=False, env=env, timeout=loop_paths.GIT_LIMIT)
        except BaseException:
            end(False)
            raise
        end(True)
        return done
    except loop_paths.NotSet as error:
        stop(str(error))
    except subprocess.TimeoutExpired:
        stop("git did not finish in time (a pipe where git reads a file of the repository?)")
    except OSError:
        stop("git is not available")


def work_tree(path):
    """Return the real path of a git work tree's top when the path is exactly that top, else stop."""
    real = os.path.realpath(path)
    top = git(real, "rev-parse", "--show-toplevel") if os.path.isdir(real) else None
    ok = top is not None and top.returncode == 0 and top.stdout.strip()
    found = os.path.realpath(top.stdout.strip()) if ok else ""
    if not found or os.path.normcase(found) != os.path.normcase(real):
        stop(f"{path} is not the top folder of a git work tree")
    return real


def commit(repo, ref):
    """Return the commit a ref names as a full sha, or stop when the ref is not plain or names no commit."""
    if not REF.match(ref) or ".." in ref:
        stop(f"{ref!r} is not a plain commit, branch or tag name")
    result = git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    if result.returncode != 0 or not result.stdout.strip():
        stop(f"{ref} names no commit in {repo}")
    return result.stdout.strip()


def main():
    """Print git status --short, or a diff or its stat between two commits, of one work tree."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status").add_argument("repo")
    for name in ("diff-stat", "diff"):
        each = sub.add_parser(name)
        each.add_argument("repo")
        each.add_argument("base")
        each.add_argument("head")
    args = parser.parse_args()
    repo = work_tree(args.repo)
    if args.command == "status":
        argv = ["status", "--short"]
    else:
        stat = ["--stat"] if args.command == "diff-stat" else []
        argv = [*DIFF, *stat, commit(repo, args.base), commit(repo, args.head), "--"]
    result = git(repo, *argv)
    if result.returncode != 0:
        cannot_check_missing(repo, argv[:1], result.stderr)
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
