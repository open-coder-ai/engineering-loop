"""Which files a test run wrote in a checkout are excused by the commit's own tracked .gitignore files."""
import fnmatch
import json
import os
import re
import subprocess
import tempfile

import loop_paths
import suite_clone
from loop_md import is_build_output, stop
from verify_checkout_status import PYC, build_label, compiled_without_source

TABLE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "checkout_ignored.json")


def table():
    """Return the names and folders the data file lists."""
    with open(TABLE, encoding="utf-8") as handle:
        return json.load(handle)


def git_bytes(folder, args, data=None, env=None):
    """Run git in a folder and return the finished process with raw bytes, or stop when it cannot run."""
    try:
        return loop_paths.run_in(folder, args, capture_output=True, check=False, timeout=600, input=data,
                                 env={**suite_clone.git_environment(args), **(env or {})})
    except loop_paths.NotSet as error:
        stop(str(error))
    except (OSError, subprocess.TimeoutExpired) as error:
        stop(f"git could not run: {error}")


def ignore_files(checkout, sha, prefix=""):
    """Return {path: bytes} of the regular .gitignore files a commit records, each path under prefix."""
    listed = git_bytes(checkout, ["ls-tree", "-r", "-z", sha])
    if listed.returncode != 0:
        stop(f"the files of {sha} cannot be listed")
    found = {}
    for entry in listed.stdout.split(b"\0"):
        head, _, path = entry.partition(b"\t")
        if head[:6] not in (b"100644", b"100755") or path.rsplit(b"/", 1)[-1] != b".gitignore":
            continue
        blob = git_bytes(checkout, ["cat-file", "blob", head.split()[2].decode("ascii")])
        if blob.returncode != 0:
            stop(f"{os.fsdecode(path)} of {sha} cannot be read")
        found[prefix + os.fsdecode(path)] = blob.stdout
    return found


def covered(ignores, paths):
    """Return the paths that the committed .gitignore files ignore.

    They are judged in an empty repository that holds only those files, so nothing the run wrote (a new .gitignore,
    .git/info/exclude, a changed config) and no account setting takes part.
    """
    if not ignores or not paths:
        return set()
    alone = {"GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
    with tempfile.TemporaryDirectory(prefix="engineering-loop-ignore-") as folder:
        if git_bytes(folder, ["init", "-q", "--template=", folder], env=alone).returncode != 0:
            stop("a scratch repository for the .gitignore check cannot be made")
        for path, data in ignores.items():
            target = os.path.join(folder, path)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "wb") as handle:
                handle.write(data)
        asked = b"".join(os.fsencode(path) + b"\0" for path in paths)
        done = git_bytes(folder, ["-c", f"core.excludesFile={os.devnull}", "check-ignore", "--no-index", "-v", "-z",
                                  "--stdin"], data=asked, env=alone)
    if done.returncode not in (0, 1):
        stop(f"git check-ignore failed: {done.stderr.decode('utf-8', 'replace').strip()}")
    fields = done.stdout.split(b"\0")
    return {os.fsdecode(path) for pattern, path in zip(fields[2::4], fields[3::4]) if not pattern.startswith(b"!")}


def installed(path, names):
    """Say whether a path lies in a folder that holds what was installed, not what the commit wrote."""
    return any(part in names["installed_folders"] for part in path.split("/")[:-1])


def changes_the_tests(path, names):
    """Say whether a tool loads a file by its name, so that an ignored one still changes what the tests do."""
    name = path.rsplit("/", 1)[-1].lower()
    return not installed(path, names) and any(fnmatch.fnmatchcase(name, item) for item in names["loaded_by_name"])


def interpreter_link(checkout, path, names):
    """Say whether a path is the link a virtual environment makes to its interpreter: python beside pyvenv.cfg."""
    link = os.path.join(checkout, path)
    folder = os.path.dirname(link)
    interpreter = re.compile(names["interpreter"])
    return (os.path.basename(folder) in ("bin", "Scripts")
            and os.path.isfile(os.path.join(os.path.dirname(folder), "pyvenv.cfg"))
            and interpreter.match(os.path.basename(link)) is not None
            and interpreter.match(os.path.basename(os.path.realpath(link))) is not None)


def changes(checkout, sha):
    """Return (what differs from the commit, what the run added that is allowed): build output, and files the
    commit's own .gitignore files cover, but for those that would change what the tests do."""
    import verify_checkout  # at the call: verify_checkout imports this module
    tracked = set(verify_checkout.run_git(checkout, "ls-files", "-z").split("\0"))
    found, built, position, rows = [], set(), 0, []
    entries = verify_checkout.run_git(checkout, "status", "--porcelain", "-z", "--untracked-files=all",
                                      "--ignored").split("\0")
    while position < len(entries) and entries[position]:
        rows.append((entries[position][:2], entries[position][3:]))
        position += 2 if "R" in entries[position][:2] or "C" in entries[position][:2] else 1
    untracked = {path for code, path in rows if code in ("??", "!!")}
    ignored = covered(ignore_files(checkout, sha), untracked)
    names = table()
    root = os.path.realpath(checkout)
    for code, path in rows:
        if code not in ("??", "!!"):
            found.append(f"changed tracked file: {path}")
            continue
        added = os.path.join(checkout, path)
        if (os.path.islink(added) and not verify_checkout.inside(os.path.realpath(added), root)
                and not interpreter_link(checkout, path, names)):
            found.append(f"unexpected untracked file: {path} (a link that leaves the checkout)")
        elif is_build_output(path):
            if compiled_without_source(path, tracked, untracked, ignored):
                found.append(f"unexpected untracked file: {path} (not a .pyc beside its tracked .py in __pycache__)")
            else:
                built.add(build_label(path))
        elif path not in ignored:
            found.append(f"unexpected untracked file: {path}")
        elif changes_the_tests(path, names):
            found.append(f"unexpected untracked file: {path} (ignored by git, but it changes what the tests do)")
        elif (path.endswith(PYC) and not installed(path, names)
              and compiled_without_source(path, tracked, untracked, ignored)):
            found.append(f"unexpected untracked file: {path} (compiled code with no source in the checkout)")
        else:
            built.add(path.split("/")[0] + "/" if "/" in path else path)
    return found, sorted(built)
