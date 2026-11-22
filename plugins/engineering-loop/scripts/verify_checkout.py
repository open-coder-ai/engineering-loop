"""Give the verifier a fresh checkout of exactly the stamped commit, and prove the run left its files alone."""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile

from loop_md import is_build_output, stop

MARKER = "engineering-loop-verify-checkout"
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")


def run_git(folder, *args):
    """Run git in a folder and return its stdout, or stop with one line when git is missing or fails."""
    try:
        result = subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True, check=False)
    except OSError:
        stop("git is not available")
    if result.returncode != 0:
        stop(f"git {' '.join(args)}: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout


def marker_path(checkout):
    """Return where a checkout records its commit: inside .git, never in the tree."""
    return os.path.join(checkout, ".git", MARKER)


def recorded_commit(checkout):
    """Return the commit a checkout was prepared for, or stop when the folder is not one of ours."""
    try:
        with open(marker_path(checkout), encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        stop(f"{checkout} is not a verify checkout (no marker): left alone")


def empty_or_missing(folder):
    """Say whether a folder does not exist or has nothing in it."""
    return not os.path.exists(folder) or (os.path.isdir(folder) and not os.listdir(folder))


def inside(folder, parent):
    """Say whether a folder is the parent or below it."""
    return os.path.commonpath([os.path.realpath(folder), os.path.realpath(parent)]) == os.path.realpath(parent)


def prepare(repo, commit, into):
    """Clone the repo without sharing files or index, check out the commit detached, and record it."""
    sha = run_git(repo, "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}").strip()
    if not FULL_SHA.match(sha):
        stop(f"{commit} is not a commit")
    top = run_git(repo, "rev-parse", "--show-toplevel").strip()
    if into is not None and not empty_or_missing(into):
        stop(f"{into} exists and is not empty")
    target = os.path.abspath(into) if into else tempfile.mkdtemp(prefix="verify-checkout-")
    if inside(target, top):
        stop(f"{target} is inside the repository's working tree")
    try:
        clone = subprocess.run(
            ["git", "clone", "--quiet", "--no-local", "--no-checkout", top, target], capture_output=True, text=True,
            check=False,
        )
        if clone.returncode != 0:
            stop(f"git clone: {clone.stderr.strip()}")
        if subprocess.run(["git", "-C", target, "cat-file", "-e", f"{sha}^{{commit}}"], check=False).returncode != 0:
            run_git(target, "fetch", "--quiet", top, sha)
        run_git(target, "checkout", "--quiet", "--detach", sha)
    except SystemExit:
        shutil.rmtree(target, ignore_errors=True)
        raise
    with open(marker_path(target), "w", encoding="utf-8") as handle:
        handle.write(sha + "\n")
    print(f"checkout: {target}")
    print(f"commit: {sha}")
    return 0


def changes(checkout):
    """Return what differs from the commit: tracked changes and untracked or ignored files that are not build output."""
    entries = run_git(checkout, "status", "--porcelain", "-z", "--untracked-files=all", "--ignored").split("\0")
    found, position = [], 0
    while position < len(entries) and entries[position]:
        code, path = entries[position][:2], entries[position][3:]
        position += 1
        if "R" in code or "C" in code:
            position += 1
        if code in ("??", "!!"):
            if not is_build_output(path):
                found.append(f"unexpected untracked file: {path}")
        else:
            found.append(f"changed tracked file: {path}")
    return found


def status(checkout):
    """Exit 0 when the checkout still holds the recorded commit and nothing but build output was added."""
    recorded = recorded_commit(checkout)
    head = run_git(checkout, "rev-parse", "HEAD").strip()
    found = [f"HEAD moved: {head} is not {recorded}"] if head != recorded else []
    found += changes(checkout)
    for line in found:
        print(line)
    return 1 if found else 0


def clean(checkout):
    """Remove a checkout only when it carries our marker."""
    recorded_commit(checkout)
    shutil.rmtree(checkout)
    print(f"removed: {checkout}")
    return 0


def main(argv=None):
    """Run prepare, status or clean; exit 0 when done, 1 when the checkout changed, 2 when it could not run."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare", help="create a fresh checkout of one commit outside the working tree")
    prep.add_argument("--repo", default=".", help="the repository to take the commit from")
    prep.add_argument("--commit", default="HEAD", help="the commit to check out (default HEAD)")
    prep.add_argument("--into", help="a folder that does not exist or is empty (default: a new temporary folder)")
    stat = commands.add_parser("status", help="exit 1 when the checkout's candidate files changed since prepare")
    stat.add_argument("folder", help="the checkout printed by prepare")
    cln = commands.add_parser("clean", help="remove a checkout prepare made, and only that")
    cln.add_argument("folder", help="the checkout printed by prepare")
    args = parser.parse_args(argv)
    if args.command == "prepare":
        return prepare(args.repo, args.commit, args.into)
    return status(args.folder) if args.command == "status" else clean(args.folder)


if __name__ == "__main__":
    sys.exit(main())
