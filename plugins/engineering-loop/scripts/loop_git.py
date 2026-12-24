"""Show the status or a diff of one git work tree through fixed read-only git commands, no option of the caller's."""
import argparse
import os
import re
import subprocess
import sys

import interpreter
import loop_paths
from loop_git_text import DIFF, extra, one_line_names, options
from loop_md import (
    NO_GIT,
    cannot_check_missing,
    console_replace,
    git_failed,
    missing_object,
    no_programs,
    stop,
)

REF = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./@^~+-]*$")
SAFE = ["git", "-c", "core.fsmonitor=false", "-c", f"core.hooksPath={os.devnull}", "-c", "diff.external=", "--no-pager",
        "--no-optional-locks"]


TRANSPORT_VERBS = ("clone", "fetch", "pull", "push")  # what keeps its transport: they exist to reach a remote


def stripped_env(args=(), env=None):
    """Return env (default os.environ) with no GIT_* name, lazy fetch off, and transports off but for transport verbs.

    In a partial clone a missing object makes git fetch it from the promisor remote, and the repo's own config names
    the command that fetch runs (remote.<name>.uploadpack, an ext:: URL, core.sshCommand), so a read would run it. The
    names are added after the stripping, or a caller's GIT_* strip would drop them. GIT_NO_LAZY_FETCH=1 stops the fetch
    on a git that knows it (upstream 2.45.0 on); an empty GIT_ALLOW_PROTOCOL allows no transport, which older gits
    honour too. A verb that talks to a remote on purpose (the first word of args that is not a leading `-c key=value`
    pair is in TRANSPORT_VERBS) keeps its transport; any other leading option, as `-C` or `--git-dir`, does not.
    """
    env = {name: value for name, value in (os.environ if env is None else env).items() if not name.startswith("GIT_")}
    env["GIT_NO_LAZY_FETCH"] = "1"
    place = 0
    while place + 1 < len(args) and args[place] == "-c":
        place += 2
    if place >= len(args) or args[place] not in TRANSPORT_VERBS:
        env["GIT_ALLOW_PROTOCOL"] = ""
    return env


def git(repo, *args):
    """Run git in a folder with no caller GIT_* variable and a fixed argv; return the finished process or stop.

    Hardened as loop_paths.harden says (in a specs repo, hooks, programs and config kept out and the config checked;
    git pinned to the repo itself), and run without any program the repository's config names (loop_md.filters_off).
    """
    env, args = stripped_env(args), no_programs(args)
    try:
        made = set(loop_paths.SNAPSHOTS)
        argv, env = loop_paths.harden([*SAFE, "-C", repo, *args], None, env, snapshot="lenient", programs=(repo, args))
        end = loop_paths.ender(made)
        try:
            done = subprocess.run(argv, executable=interpreter.started(argv), capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", check=False, env=env,
                                  timeout=loop_paths.GIT_LIMIT)
        except BaseException:
            end(False)
            raise
        end(True)
        return done
    except loop_paths.NotSet as error:
        stop(str(error))
    except subprocess.TimeoutExpired:
        stop("git did not finish in time (a pipe where git reads a file of the repository?)")
    except FileNotFoundError:
        stop(NO_GIT)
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
        each.add_argument("head", nargs="?", help="omit to compare the work tree")
    args = parser.parse_args()
    repo = work_tree(args.repo)
    if args.command == "status":
        argv = ["status", "--short", "--ignore-submodules=dirty"]
    else:
        short = ["--stat=200,150"] if args.command == "diff-stat" else []
        revisions = [commit(repo, ref) for ref in (args.base, args.head) if ref is not None]
        argv = [*options(), *DIFF, *short, *revisions, "--"]
    result = git(repo, *argv)
    if result.returncode != 0:
        if missing_object(result.stderr):
            git_failed(f"git {args.command}", result.stderr)  # cannot check, exit 2: one line naming the way out
        cannot_check_missing(repo, [args.command], result.stderr)
    out = result.stdout
    if args.command == "diff" and result.returncode == 0:
        out = one_line_names(out) + extra(repo, revisions)
    sys.stdout.write(out)
    sys.stderr.write(result.stderr)
    return result.returncode


if __name__ == "__main__":
    sys.exit(main())
