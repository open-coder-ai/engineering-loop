"""The record and lock commands of check_tests_locked.py (H5 split, moved unchanged)."""
import gate_has_project
import json
import os
import re
import loop_paths
import person_step
import records_step
from loop_md import git, is_build_output, stop, tracked_at, unborn_index, write_atomic
from check_tests_locked_approved import drop_entries, unsealed_change
from check_tests_locked_files import HistoryUnreadable, handed_over, present, refuse_build_output
from check_tests_locked_git import REGULAR_MODES, digest_at, digests, git_run, mode_and_blob_at, stored_bytes
from check_tests_locked_red import names_file, red_tests, refuse_missing_red
from check_tests_locked_parse import (InvalidLock, approver, item_of, load_manifest, lock_path, locked_files, load_lock,
                                      names_a_person, parse_lock, plain_path, project_dir_of)


on_snapshot = gate_has_project.Part("check_tests_locked_snapshot")
__getattr__ = gate_has_project.reexports(__name__)

def known_files(spec_dir, data):
    """Return {file: hash} a spec folder's lock data holds, over what the project's lock holds for an item."""
    shared = locked_files(load_lock(project_dir_of(spec_dir))) if item_of(spec_dir) else {}
    return {**shared, **locked_files(data)}


def corrected(manifest, changed):
    """Return (the changed files a manifest is about, the others): for a task that is locked already, the locked files
    and those a red record of it names, so code not committed yet is no part of a correction; else every one."""
    found = re.search(r"^(.+)/\.run/handoff/([^/]+)/[^/]+$", os.path.abspath(manifest).replace(os.sep, "/"))
    data = load_lock(found.group(1)) if found else {"tasks": {}}
    if not data["tasks"].get(found.group(2) if found else ""):
        return changed, []
    known, reds = known_files(found.group(1), data), red_tests(*found.groups())
    mine = [name for name in changed if name in known or any(names_file(test, name, changed) for test in reds)]
    return mine, sorted(set(changed) - set(mine))


def record(args):
    """Write the manifest of the handed-over test files and their hashes."""
    raw = bool(args.folder)
    if raw:
        on_snapshot.folder_setup(args)
    if raw and not args.files:
        raise loop_paths.CannotCheck("name the test files: folder mode has no HEAD to say which changed")
    refused = refuse_build_output(args.files, "the command", None if raw else args.repo)
    if refused:
        return refused
    skipped, others = 0, []
    files = args.files
    if not files:
        files, skipped = handed_over(args.repo)
        files, others = corrected(args.manifest, files)
    hashes = digests(args.repo, files, raw)
    absent = [name for name, value in hashes.items() if value is None]
    if absent:
        stop(f"cannot read: {', '.join(absent)}")
    if not hashes:
        stop("no test files to record: " + (f"no locked test changed (only {', '.join(others)})" if others else
                                            "the working tree has no changes since HEAD"))
    os.makedirs(os.path.dirname(os.path.abspath(args.manifest)), exist_ok=True)
    write_atomic(args.manifest, json.dumps({"files": hashes}, indent=2, sort_keys=True) + "\n")
    left_out = f"; left out {skipped} build-output file(s)" if skipped else ""
    left_out += f"; not a locked test, so left out unless you name it: {', '.join(others)}" if others else ""
    print(f"tests locked: recorded {len(hashes)} file(s) in {args.manifest}{left_out}")
    return 0


def files_to_lock(args):
    """Return ({file: sha256}, build-output files skipped) for what lock names, or (None, exit code) to refuse."""
    files, loose, absent, skipped = {}, [], [], 0
    raw, where = bool(args.folder), None if args.folder else args.repo
    held = () if raw else tracked_at(args.repo)
    if args.commit:
        touched = git(args.repo, "diff-tree", "--no-commit-id", "--name-only", "--no-renames", "-r", "-z", "--root",
                      "--end-of-options", args.commit)
        skipped = sum(1 for name in touched if is_build_output(name, tracked=held))
        modes = {name: mode_and_blob_at(args.repo, args.commit, name)[0] for name in touched
                 if not is_build_output(name, tracked=held)}
        files.update({name: digest_at(args.repo, args.commit, name) for name, mode in modes.items()
                      if mode in REGULAR_MODES})
        loose += [name for name, mode in modes.items() if mode is not None and mode not in REGULAR_MODES]
        if not files and not loose:
            stop(f"commit {args.commit} holds no files to lock")
    if args.manifest:
        listed = load_manifest(args.manifest)
        refused = refuse_build_output(listed, args.manifest, where)
        if refused:
            return None, refused
        files.update(listed)
        now = digests(args.repo, listed, raw)
        loose += [name for name in listed if now[name] is None and present(args.repo, name)]
    refused = refuse_build_output(args.also, "--also", where)
    if refused:
        return None, refused
    extra = digests(args.repo, args.also, raw)
    absent += [name for name in extra if not present(args.repo, name)]
    loose += [name for name, value in extra.items() if value is None and present(args.repo, name)]
    if absent:
        stop(f"cannot read: {', '.join(absent)}")
    if loose:
        stop(f"not a regular file, so it cannot be locked: {', '.join(loose)}")
    files.update(extra)
    if not files and not args.drop:
        stop("nothing to lock: give --commit, --manifest, --also or --drop")
    unfit = [name for name in files if not plain_path(name)]
    if unfit:
        stop(f"not a plain relative path, so it cannot be locked: {', '.join(unfit)}")
    return files, skipped


def locked_reader(args):
    """Return read(name): the bytes a lock of the name would hash (the commit's blob, git's stored form, or the file
    on disk in folder mode), or None when they cannot be read."""
    def read(name):
        try:
            if args.commit and not args.folder:
                mode, blob = mode_and_blob_at(args.repo, args.commit, name)
                result = git_run(args.repo, ["cat-file", "blob", blob]) if mode in REGULAR_MODES else None
                return result.stdout if result is not None and result.returncode == 0 else None
            if not args.folder:
                return stored_bytes(args.repo, [name]).get(name)
            with open(os.path.join(args.repo, name), "rb") as handle:
                return handle.read()
        except (OSError, ValueError, HistoryUnreadable):
            return None
    return read


def lock(args):
    """Add a task's test files to the kept lock; a changed locked file needs a reason and an independent approver."""
    import check_backlog

    if args.folder:
        on_snapshot.folder_setup(args)
        on_snapshot.folder_lock_path(args)
        on_snapshot.folder_no_project(args)
        on_snapshot.refuse_gone(args)
    signal = check_backlog.agent_signal()
    if signal and names_a_person(args.approved_by):
        print(f"tests locked: REFUSED ({args.approved_by} cannot approve from this shell: it names a person, and "
              f"the shell is an agent's ({person_step.signal_phrase(signal)}); a person runs lock in their own "
              "terminal, or name the reviewing agent)")
        return 1
    was, data = records_step.raw(lock_path(args.spec_dir)), load_lock(args.spec_dir)
    if args.drop and not args.folder and unborn_index(args.repo) == set():
        stop("--drop has nothing to check against: the repo has no commit and nothing staged")
    if args.folder and args.commit:
        raise loop_paths.CannotCheck("--commit reads a git history and this folder has no git: use --manifest "
                                     "or --also")
    files, skipped = files_to_lock(args)
    if files is None:
        return skipped
    if args.drop:
        refused = drop_entries(data, args)
        if refused:
            return refused
    known = known_files(args.spec_dir, data)
    moved = sorted(name for name, value in files.items() if name in known and known[name] != value)
    refused = refuse_missing_red(args.spec_dir, args.task, files, args.pin, known, locked_reader(args), args.repo)
    if refused:
        return refused
    if moved:
        if not (args.reason and args.approved_by):
            print(f"tests locked: REFUSED ({len(moved)} file(s) are already locked with other content)")
            for name in moved:
                print(f"- {name}")
            print("A locked test changes only with --reason and --approved-by, "
                  "from an agent that did not write the code.")
            return 1
        if not approver(args.approved_by):
            print(f"tests locked: REFUSED ({args.approved_by} cannot approve a changed test: "
                  "name reviewer-agent, security-reviewer-agent, verifier-agent or person:[name])")
            return 1
        if unsealed_change(args, {name: (known[name], files[name]) for name in moved}):
            return 1
        for name in moved:
            data["changes"].append({"task": args.task, "file": name, "from": known[name], "to": files[name],
                                    "reason": args.reason, "approved_by": args.approved_by})
            for task in data["tasks"].values():
                if name in task["files"]:
                    task["files"][name] = files[name]
    data["tasks"].setdefault(args.task, {"files": {}})["files"].update(files)
    try:
        parse_lock(json.dumps(data))
    except InvalidLock:
        stop("the lock would not be a tests lock: a file's hash is not a sha256")
    os.makedirs(args.spec_dir, exist_ok=True)
    records_step.write(lock_path(args.spec_dir), json.dumps(data, indent=2, sort_keys=True) + "\n", "lock", was)
    changed = f", {len(moved)} changed with approval" if moved else ""
    dropped = f", {len(args.drop)} dropped" if args.drop else ""
    left_out = f"; left out {skipped} build-output file(s)" if skipped else ""
    left_out += f"; pin (no red record needed): {', '.join(sorted(args.pin))}" if args.pin else ""
    where = lock_path(args.spec_dir)
    print(f"tests locked: {args.task} holds {len(files)} file(s) in {where}{changed}{dropped}{left_out}")
    if args.folder:
        on_snapshot.lock_snapshot(args)
    return 0
