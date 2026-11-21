"""Check that test files are unchanged since the tests commit or since they were handed over."""
import argparse
import hashlib
import json
import os
import sys

from loop_md import git, read_text, stop

LOOP_FILES = ("specs/", ".engineering-loop.md")


def digest(repo, name):
    """Return the sha256 of a file in the repo, or None when it is absent."""
    try:
        with open(os.path.join(repo, name), "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def handed_over(repo):
    """Return the files changed or added in the working tree since HEAD, leaving out the loop's own files."""
    files = set(git(repo, "diff", "--name-only", "--no-renames", "-z", "HEAD"))
    files.update(git(repo, "ls-files", "--others", "--exclude-standard", "-z"))
    return sorted(name for name in files if not name.startswith(LOOP_FILES))


def record(args):
    """Write the manifest of the handed-over test files and their hashes."""
    files = args.files or handed_over(args.repo)
    hashes = {name: digest(args.repo, name) for name in files}
    absent = [name for name, value in hashes.items() if value is None]
    if absent:
        stop(f"cannot read: {', '.join(absent)}")
    if not hashes:
        stop("no test files to record: the working tree has no changes since HEAD")
    os.makedirs(os.path.dirname(os.path.abspath(args.manifest)), exist_ok=True)
    with open(args.manifest, "w", encoding="utf-8") as handle:
        json.dump({"files": hashes}, handle, indent=2, sort_keys=True)
        handle.write("\n")
    print(f"tests locked: recorded {len(hashes)} file(s) in {args.manifest}")
    return 0


def changed_since_manifest(repo, manifest):
    """Return (locked file count, files whose content differs from the manifest)."""
    try:
        hashes = json.loads(read_text(manifest))["files"]
    except (ValueError, KeyError, TypeError):
        stop(f"{manifest} is not a manifest written by 'record'")
    return len(hashes), sorted(name for name, value in hashes.items() if digest(repo, name) != value)


def changed_since_commit(repo, commit, head):
    """Return (locked file count, files the tests commit touched that differ at head or in the working tree)."""
    locked = git(repo, "diff-tree", "--no-commit-id", "--name-only", "--no-renames", "-r", "-z", "--root", commit)
    locked = [name for name in locked if not name.startswith(LOOP_FILES)]
    if not locked:
        stop(f"commit {commit} changed no files")
    revisions = [commit, head] if head else [commit]
    return len(locked), sorted(git(repo, "diff", "--name-only", "--no-renames", "-z", *revisions, "--", *locked))


def check(args):
    """Compare the locked files with now; exit 1 when any changed."""
    if args.manifest:
        count, changed = changed_since_manifest(args.repo, args.manifest)
        since = f"hand-over ({args.manifest})"
    else:
        count, changed = changed_since_commit(args.repo, args.commit, args.head)
        since = f"tests commit {args.commit}"
    if changed:
        print(f"tests locked: CHANGED ({len(changed)} of {count} file(s) since {since})")
        for name in changed:
            print(f"- {name}")
        return 1
    print(f"tests locked: ok ({count} file(s) unchanged since {since})")
    return 0


def main(argv=None):
    """Run record or check; exit 0 when unchanged, 1 when changed, 2 when it could not be checked."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    rec = commands.add_parser("record", help="full path: record the handed-over test files before the code is written")
    rec.add_argument("--manifest", required=True, help="where to write the manifest, under .run/handoff/T[nn]/")
    rec.add_argument("files", nargs="*", help="the test files (default: everything changed since HEAD)")
    rec.set_defaults(run=record)
    chk = commands.add_parser("check", help="compare the test files with the manifest or the tests commit")
    source = chk.add_mutually_exclusive_group(required=True)
    source.add_argument("--manifest", help="full path: the manifest 'record' wrote")
    source.add_argument("--commit", help="small path: the '[nnn] T[nn] tests: ...' commit")
    chk.add_argument("--head", help="with --commit: compare this commit instead of the working tree")
    chk.set_defaults(run=check)
    for sub in (rec, chk):
        sub.add_argument("--repo", default=".", help="the repository (default: current directory)")
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
