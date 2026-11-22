"""Check that test files are unchanged since the tests commit or hand-over, and keep a lock of them to the merge."""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

from loop_md import git, is_build_output, read_text, stop, untracked

LOCK = "tests-lock.json"
CODE_WRITERS = ("implementer", "builder", "orchestrator")
HISTORY = 200


def digest(repo, name):
    """Return the sha256 of a file in the repo, or None when it is absent."""
    try:
        with open(os.path.join(repo, name), "rb") as handle:
            return hashlib.sha256(handle.read()).hexdigest()
    except OSError:
        return None


def handed_over(repo):
    """Return (files changed or added in the working tree since HEAD, build-output files left out)."""
    files = set(git(repo, "diff", "--name-only", "--no-renames", "-z", "HEAD"))
    files.update(untracked(repo, build_output=True))
    kept = {name for name in files if not is_build_output(name)}
    return sorted(kept), len(files) - len(kept)


def refuse_build_output(names, where):
    """Refuse files named explicitly that are build output; return the exit code, or None when none is."""
    found = [name for name in names if is_build_output(name)]
    if not found:
        return None
    print(f"tests locked: REFUSED ({len(found)} file(s) named in {where} are build output, never test files)")
    for name in found:
        print(f"- {name}")
    return 1


def record(args):
    """Write the manifest of the handed-over test files and their hashes."""
    refused = refuse_build_output(args.files, "the command")
    if refused:
        return refused
    skipped = 0
    files = args.files
    if not files:
        files, skipped = handed_over(args.repo)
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
    left_out = f"; left out {skipped} build-output file(s)" if skipped else ""
    print(f"tests locked: recorded {len(hashes)} file(s) in {args.manifest}{left_out}")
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


def lock_path(spec_dir):
    """Return the path of the kept tests lock in a spec folder."""
    return os.path.join(spec_dir, LOCK)


def load_lock(spec_dir):
    """Return the tests lock of a spec folder, empty when it has none; stop when the file is not a lock."""
    path = lock_path(spec_dir)
    if not os.path.exists(path):
        return {"tasks": {}, "changes": []}
    try:
        data = json.loads(read_text(path))
        data["tasks"], data["changes"] = dict(data["tasks"]), list(data["changes"])
        for task in data["tasks"].values():
            dict(task["files"])
    except (ValueError, KeyError, TypeError):
        stop(f"{path} is not a tests lock written by 'lock'")
    return data


def locked_files(data):
    """Return {file: sha256} over every task in the lock."""
    files = {}
    for task in data["tasks"].values():
        files.update(task["files"])
    return files


def digest_at(repo, revision, name):
    """Return the sha256 of a file as it is at a commit, or None when that commit does not have it."""
    result = subprocess.run(["git", "-C", repo, "show", f"{revision}:{name}"], capture_output=True, check=False)
    return hashlib.sha256(result.stdout).hexdigest() if result.returncode == 0 else None


def lock_differences(repo, spec_dir, head=None):
    """Return (locked file count, locked files whose content differs in the working tree or at head)."""
    files = locked_files(load_lock(spec_dir))
    now = (lambda name: digest_at(repo, head, name)) if head else (lambda name: digest(repo, name))
    return len(files), sorted(name for name, value in files.items() if now(name) != value)


def writes_code(agent):
    """Say whether a named approver is an agent that writes or commits the code, however the name is spelled."""
    name = re.sub(r"[\s_-]", "", agent.rsplit(":", 1)[-1]).lower()
    return name in CODE_WRITERS or name in tuple(f"{writer}agent" for writer in CODE_WRITERS)


def committed_locks(spec_dir, count):
    """Return the lock as it was in each of its last commits in the specs repo, newest first; empty when never committed."""
    path = os.path.abspath(lock_path(spec_dir))
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        return []

    def run(where, *args):
        """Run git in a folder of the specs repo."""
        return subprocess.run(["git", "-C", where, *args], capture_output=True, text=True, check=False)

    top = run(folder, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        return []
    root = os.path.realpath(top.stdout.strip())
    relative = os.path.relpath(os.path.realpath(path), root).replace(os.sep, "/")
    commits = run(root, "log", f"-n{count}", "--format=%H", "--", relative)
    locks = []
    for commit in commits.stdout.split() if commits.returncode == 0 else []:
        shown = run(root, "show", f"{commit}:{relative}")
        if shown.returncode != 0:
            continue
        try:
            data = json.loads(shown.stdout)
            {name for held in data["tasks"].values() for name in held["files"]}
        except (ValueError, KeyError, TypeError, AttributeError):
            continue
        locks.append(data)
    return locks


def committed_entries(spec_dir):
    """Return every (task, file) a committed version of the lock has held; empty when it was never committed."""
    return {
        (task, name)
        for data in committed_locks(spec_dir, HISTORY)
        for task, held in data["tasks"].items()
        for name in held["files"]
    }


def edited_in_lock(spec_dir):
    """Return the locked files that have had a hash, now or in a committed lock, that no approved change accounts for."""
    history = committed_locks(spec_dir, HISTORY)
    if not history or not os.path.exists(lock_path(spec_dir)):
        return []
    data = load_lock(spec_dir)
    approved = {
        (change.get("file"), change.get("to"))
        for change in data["changes"]
        if isinstance(change, dict) and change.get("reason") and change.get("approved_by")
        and not writes_code(str(change["approved_by"]))
    }
    first, held = {}, {}
    for lock_was in [*reversed(history), data]:
        for name, value in locked_files(lock_was).items():
            first.setdefault(name, value)
            held.setdefault(name, set()).add(value)
    return [
        f"{name} has had another hash in the lock than the one first committed, with no approved change recorded"
        for name in sorted(held)
        if any(value != first[name] and (name, value) not in approved for value in held[name])
    ]


def approved_drops(data, repo):
    """Return the (task, file) entries the lock records as dropped with a reason and an approver, and that qualify."""
    return {
        (change.get("task"), change["file"])
        for change in data["changes"]
        if isinstance(change, dict) and change.get("dropped") and change.get("reason") and change.get("approved_by")
        and not writes_code(str(change["approved_by"])) and isinstance(change.get("file"), str)
        and (is_build_output(change["file"]) or repo is not None and not tracked_in_history(repo, change["file"]))
    }


def dropped_from_lock(spec_dir, repo=None):
    """Return what the lock no longer holds that a committed version of it did, bar recorded and qualifying drops."""
    was = committed_entries(spec_dir)
    if not was:
        return []
    if not os.path.exists(lock_path(spec_dir)):
        return [f"{lock_path(spec_dir)} was committed in the specs repo and is gone"]
    data = load_lock(spec_dir)
    allowed = approved_drops(data, repo)
    gone = [
        f"{task} no longer locks {name}"
        for task, name in sorted(was)
        if name not in data["tasks"].get(task, {}).get("files", {}) and (task, name) not in allowed
    ]
    return gone + edited_in_lock(spec_dir)


def files_to_lock(args):
    """Return ({file: sha256}, build-output files skipped) for what lock names, or (None, exit code) to refuse."""
    files, skipped = {}, 0
    if args.commit:
        touched = git(args.repo, "diff-tree", "--no-commit-id", "--name-only", "--no-renames", "-r", "-z", "--root",
                      args.commit)
        skipped = sum(1 for name in touched if is_build_output(name))
        files.update({name: digest_at(args.repo, args.commit, name) for name in touched if not is_build_output(name)})
        files = {name: value for name, value in files.items() if value is not None}
        if not files:
            stop(f"commit {args.commit} holds no files to lock")
    if args.manifest:
        try:
            listed = json.loads(read_text(args.manifest))["files"]
        except (ValueError, KeyError, TypeError):
            stop(f"{args.manifest} is not a manifest written by 'record'")
        refused = refuse_build_output(listed, args.manifest)
        if refused:
            return None, refused
        files.update(listed)
    refused = refuse_build_output(args.also, "--also")
    if refused:
        return None, refused
    extra = {name: digest(args.repo, name) for name in args.also}
    absent = [name for name, value in extra.items() if value is None]
    if absent:
        stop(f"cannot read: {', '.join(absent)}")
    files.update(extra)
    if not files and not args.drop:
        stop("nothing to lock: give --commit, --manifest, --also or --drop")
    return files, skipped


def tracked_in_history(repo, name):
    """Say whether git tracks a file now or has it in any commit of the checked-out branch."""
    return bool(git(repo, "ls-files", "-z", "--", name) or git(repo, "log", "-1", "--format=%H", "HEAD", "--", name))


def qualifies_for_drop(repo, name):
    """Say whether a lock entry may be dropped: the file is build output, or was never committed on this branch."""
    return is_build_output(name) or not tracked_in_history(repo, name)


def drop_entries(data, args):
    """Drop the named entries from the task's files when each qualifies; return an exit code on refusal, else None."""
    if not (args.reason and args.approved_by):
        print("tests locked: REFUSED (--drop needs --reason and --approved-by)")
        return 1
    if writes_code(args.approved_by):
        print(f"tests locked: REFUSED ({args.approved_by} writes or commits the code and cannot approve a drop)")
        return 1
    held = data["tasks"].get(args.task, {}).get("files", {})
    problems = [f"{name} is not locked by {args.task}" for name in args.drop if name not in held]
    problems += [f"{name} is a committed file that is not build output: a real test is never dropped"
                 for name in args.drop if name in held and not qualifies_for_drop(args.repo, name)]
    if problems:
        print(f"tests locked: REFUSED ({len(problems)} drop(s) not allowed)")
        for problem in problems:
            print(f"- {problem}")
        return 1
    for name in args.drop:
        data["changes"].append({"task": args.task, "file": name, "from": held.pop(name), "dropped": True,
                                "reason": args.reason, "approved_by": args.approved_by})
    return None


def lock(args):
    """Add a task's test files to the kept lock; a changed locked file needs a reason and an independent approver."""
    data = load_lock(args.spec_dir)
    files, skipped = files_to_lock(args)
    if files is None:
        return skipped
    if args.drop:
        refused = drop_entries(data, args)
        if refused:
            return refused
    known = locked_files(data)
    moved = sorted(name for name, value in files.items() if name in known and known[name] != value)
    if moved:
        if not (args.reason and args.approved_by):
            print(f"tests locked: REFUSED ({len(moved)} file(s) are already locked with other content)")
            for name in moved:
                print(f"- {name}")
            print("A locked test changes only with --reason and --approved-by, from an agent that did not write the code.")
            return 1
        if writes_code(args.approved_by):
            print(f"tests locked: REFUSED ({args.approved_by} writes or commits the code and cannot approve a changed test)")
            return 1
        for name in moved:
            data["changes"].append({"task": args.task, "file": name, "from": known[name], "to": files[name],
                                    "reason": args.reason, "approved_by": args.approved_by})
            for task in data["tasks"].values():
                if name in task["files"]:
                    task["files"][name] = files[name]
    data["tasks"].setdefault(args.task, {"files": {}})["files"].update(files)
    os.makedirs(args.spec_dir, exist_ok=True)
    with open(lock_path(args.spec_dir), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(data, handle, indent=2, sort_keys=True)
        handle.write("\n")
    changed = f", {len(moved)} changed with approval" if moved else ""
    dropped = f", {len(args.drop)} dropped" if args.drop else ""
    left_out = f"; left out {skipped} build-output file(s)" if skipped else ""
    where = lock_path(args.spec_dir)
    print(f"tests locked: {args.task} holds {len(files)} file(s) in {where}{changed}{dropped}{left_out}")
    return 0


def verify_lock(args):
    """Compare every locked file with the working tree or a commit; exit 1 when any differs."""
    dropped = dropped_from_lock(args.spec_dir, args.repo)
    if dropped:
        print(f"tests locked: THE LOCK WAS CHANGED BY HAND ({len(dropped)} entr{'y' if len(dropped) == 1 else 'ies'})")
        for entry in dropped:
            print(f"- {entry}")
        return 1
    if not os.path.exists(lock_path(args.spec_dir)):
        stop(f"{lock_path(args.spec_dir)} does not exist: nothing was locked with 'lock'")
    count, changed = lock_differences(args.repo, args.spec_dir, args.head)
    where = args.head or "the working tree"
    if changed:
        print(f"tests locked: CHANGED ({len(changed)} of {count} locked file(s) differ in {where})")
        for name in changed:
            print(f"- {name}")
        return 1
    print(f"tests locked: ok ({count} locked file(s) unchanged in {where})")
    return 0


def main(argv=None):
    """Run record, check, lock or verify-lock; exit 0 when unchanged, 1 when changed, 2 when it could not check."""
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
    lck = commands.add_parser("lock", help="add a task's tests to the lock kept in the spec folder until the merge")
    lck.add_argument("spec_dir", help="the spec folder in the specs repo")
    lck.add_argument("--task", required=True, help="task ID, for example T01")
    lck.add_argument("--commit", help="small path: the tests commit whose files are locked")
    lck.add_argument("--manifest", help="full path: the hand-over manifest 'record' wrote")
    lck.add_argument("--also", nargs="+", default=[], metavar="PATH",
                     help="more files to lock: fixtures the tests read, the test runner's configuration")
    lck.add_argument("--drop", nargs="+", default=[], metavar="PATH",
                     help="remove a wrong entry of --task: build output, or a file never committed on this branch")
    lck.add_argument("--reason", help="why an already locked file has new content, or why an entry is dropped")
    lck.add_argument("--approved-by", help="the agent that approved it; not one that writes the code")
    lck.set_defaults(run=lock)
    ver = commands.add_parser("verify-lock", help="compare every locked file with the working tree or a commit")
    ver.add_argument("spec_dir", help="the spec folder in the specs repo")
    ver.add_argument("--head", help="compare this commit instead of the working tree")
    ver.set_defaults(run=verify_lock)
    for sub in (rec, chk, lck, ver):
        sub.add_argument("--repo", default=".", help="the repository (default: current directory)")
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
