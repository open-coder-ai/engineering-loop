"""EXPERIMENTAL: check a spec source and publish the files the import-spec skill staged, whole or not at all."""
import argparse
import contextlib
import os
import sys
import tempfile

import check_backlog
import loop_paths
from loop_md import console_replace, stop

MAX_BYTES = 2_000_000
LOCK = ".import-spec.lock"
SPLIT_DOCS = ("split.md", *check_backlog.SPLIT_FILES)


def linked(path):
    """Return True for a symbolic link or a Windows junction."""
    return os.path.islink(path) or getattr(os.path, "isjunction", lambda _: False)(path)


def read_checked(path, root=None):
    """Return a file's text; stop on a link, a file outside root, over 2 MB, or not strictly UTF-8."""
    name = os.path.basename(path)
    if linked(path):
        stop(f"{name} is a symbolic link; import the real file")
    if root is not None:
        real, top = os.path.realpath(path), os.path.realpath(root)
        try:
            inside = os.path.normcase(os.path.commonpath([real, top])) == os.path.normcase(top)
        except ValueError:  # on Windows, a file on another drive than the source
            inside = False
        if not inside:
            stop(f"{name} is outside the source folder (a linked folder); import the real files")
    if os.path.getsize(path) > MAX_BYTES:
        stop(f"{name} is over {MAX_BYTES} bytes; it is not a spec this importer reads")
    try:
        with open(path, "rb") as handle:
            return handle.read().decode("utf-8")
    except UnicodeDecodeError:
        stop(f"{name} is not valid UTF-8; save it as UTF-8 and import again")


def source_files(source, architecture):
    """Return the .md files the skill may read: none hidden, no linked folder entered, each one checked."""
    if not os.path.exists(source):
        stop(f"{source} does not exist")
    found = []
    if os.path.isfile(source):
        found.append((source, None))
    for folder, folders, names in os.walk(source) if os.path.isdir(source) else []:
        folders[:] = [name for name in folders if not name.startswith(".") and not linked(os.path.join(folder, name))]
        found += [(os.path.join(folder, name), source) for name in sorted(names)
                  if name.endswith(".md") and not name.startswith(".")]
    if architecture:
        found.append((architecture, None))
    for path, root in found:
        read_checked(path, root)
    return sorted(path for path, _ in found)


def split_of(out):
    """Return the split's name when out is (or will be) a split of a layout-2 project folder, else None."""
    full = os.path.abspath(out)
    marked = os.path.isfile(os.path.join(os.path.dirname(full), loop_paths.LAYOUT))
    return os.path.basename(full) if marked or os.path.isfile(os.path.join(full, loop_paths.SPLIT_FILE)) else None


def refuse_unsafe(out, names=check_backlog.FILES):
    """Stop when the folder holds an approval or one of the files to write: an approved folder is never rewritten."""
    for where in (out, os.path.join(out, "project")):
        if os.path.exists(os.path.join(where, check_backlog.APPROVAL)):
            stop(f"{out} already holds {check_backlog.APPROVAL}: an approved project folder is never written over")
    held = [name for name in names if os.path.exists(os.path.join(out, name))]
    if held:
        stop(f"{out} already holds {', '.join(held)}: import into an empty folder, or review and merge by hand")


def staged(stage):
    """Return {relative name: bytes} of the staged files: no link, each under 2 MB and strictly UTF-8."""
    if linked(stage) or not os.path.isdir(stage):
        stop(f"{stage} is not a staging folder")
    found = {}
    for folder, folders, names in os.walk(stage):
        for name in folders + names:
            if linked(os.path.join(folder, name)):
                stop(f"{name} in the staging folder is a symbolic link")
        for name in names:
            path = os.path.join(folder, name)
            relative = os.path.relpath(path, stage).replace(os.sep, "/")
            read_checked(path)
            with open(path, "rb") as handle:
                found[relative] = handle.read()
            if not found[relative].strip():
                stop(f"{relative} in the staging folder is empty; write the file before publishing")
    return found


def check_split(out, split, files):
    """Stop unless the staged files are a layout-2 split's: valid names, none taken, split.md right."""
    if not loop_paths.valid_split_name(split):
        stop(f"{split} is not a split name: lowercase letters, digits and single hyphens, not one the layout keeps")
    own = os.path.join(os.path.abspath(out), loop_paths.SPLIT_FILE)
    if os.path.isfile(own) and loop_paths.split_kind(os.path.dirname(own)) != "project":
        stop(f"{out} is a single split: it takes no project documents")
    features = {name.split("/")[0] for name in files if "/" in name}
    taken = {name: os.path.join(owner, name)
             for name, owner, _ in loop_paths.feature_dirs({"folder": os.path.dirname(os.path.abspath(out))})}
    for name in sorted(features):
        if not loop_paths.FEATURE_NAME.match(name) or loop_paths.reserved_name(name):
            stop(f"{name} is not a feature name: 3 to 48 lowercase letters, digits and single hyphens, not reserved")
        if name in taken:
            stop(f"the feature name {name} is already a feature of this project, in {taken[name]}; a feature name "
                 "is unique in a project")
    expected = {*SPLIT_DOCS, *(f"{name}/{loop_paths.FEATURE_FILE}" for name in features)}
    if os.path.isfile(own):
        expected.discard(loop_paths.SPLIT_FILE)  # the split already says what it is
    wrong = loop_paths.SPLIT_FILE in files and files[loop_paths.SPLIT_FILE] != b"kind: project\n"
    if set(files) != expected or wrong:
        stop("the staged files are not a split's: " + ", ".join(sorted(set(files) ^ expected)))


def check_destination(out, within):
    """Stop when out is, or lies under, a link, or leaves the folder given as the specs repo."""
    full = os.path.abspath(out)
    while True:
        if linked(full):
            stop(f"{out} is or lies under a symbolic link")
        if os.path.dirname(full) == full:
            break
        full = os.path.dirname(full)
    if within:
        top, real = os.path.realpath(within), os.path.realpath(out)
        if os.path.normcase(os.path.commonpath([top, real])) != os.path.normcase(top):
            stop(f"{out} is outside {within}")


def write_whole(out, files):
    """Write the files: a new folder is published by one rename, an existing one under a lock, no file replaced."""
    if os.path.isdir(out):
        return write_into(out, files)
    parent = os.path.dirname(os.path.abspath(out))
    os.makedirs(parent, exist_ok=True)
    stage = tempfile.mkdtemp(dir=parent, prefix=".import-spec-")
    try:
        for name in files:
            os.makedirs(os.path.dirname(os.path.join(stage, name)), exist_ok=True)
            with open(os.path.join(stage, name), "wb") as handle:
                handle.write(files[name])
        for root, folders, _ in os.walk(stage):
            for folder in folders:
                os.chmod(os.path.join(root, folder), 0o755)
        os.chmod(stage, 0o755)
        try:
            os.rename(stage, out)
        except OSError as error:
            if not os.path.isdir(out):
                raise
            stop(f"{out} was created while the import ran ({error.strerror}); nothing was written: run it again")
    finally:
        loop_paths.rmtree(stage, ignore_errors=True)


def write_into(out, data):
    """Write the files into an existing folder: serialised by a lock, each created only if absent, all or none.

    The lock names each file before it is created, so after an import is killed the next one refuses and names the
    files that import may have written; a person checks them, removes them and the lock.
    """
    lock = os.path.join(out, LOCK)
    try:
        handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        stop(stale_lock(out, lock))
    created, made = [], []
    try:
        refuse_unsafe(out, tuple(data))  # again, under the lock: a file written since is not written over
        for name in data:
            os.write(handle, (name + "\n").encode("utf-8"))
            if os.path.dirname(name) and not os.path.isdir(os.path.join(out, os.path.dirname(name))):
                os.makedirs(os.path.join(out, os.path.dirname(name)))
                made.append(os.path.dirname(name))
            with open(os.path.join(out, name), "xb") as target:
                created.append(name)
                target.write(data[name])
    except BaseException:
        for name in created:  # each was created by this import (mode x), so removing it restores the folder
            with contextlib.suppress(OSError):
                os.remove(os.path.join(out, name))
        for name in made:  # a feature folder this import made, now empty
            with contextlib.suppress(OSError):
                os.rmdir(os.path.join(out, name))
        raise
    finally:
        os.close(handle)
        with contextlib.suppress(OSError):
            os.remove(lock)


def stale_lock(out, lock):
    """Return the refusal for a lock left in out: the files the import that holds it may have written."""
    try:
        with open(lock, encoding="utf-8", errors="replace") as handle:
            listed = [name for name in handle.read().split() if not os.path.isabs(name) and ".." not in name.split("/")]
    except OSError:
        listed = []
    wrote = [name for name in dict.fromkeys(listed) if os.path.exists(os.path.join(out, name))]
    which = (f"check {', '.join(wrote)}, which it may have written, delete them, then delete the lock" if wrote
             else "delete the lock: it wrote none of the six files")
    return (f"{lock} exists: another import is writing to {out}, or one was stopped part way. "
            f"If none is running, {which}")


def publish(stage, out, within):
    """Check the staged files and write them into out; return the exit code."""
    check_destination(out, within)
    files = staged(stage)
    split = split_of(out)
    if split:
        check_split(out, split, files)
    elif set(files) != set(check_backlog.FILES):
        odd = sorted(set(files) ^ set(check_backlog.FILES))
        stop("the staged files are not the six project files: " + ", ".join(odd))
    refuse_unsafe(out, tuple(files))
    write_whole(out, files)
    print(f"import_spec_publish: ok ({len(files)} file(s)) written to {out}")
    return 0


def main():
    """Parse the command line and run one of the two checks."""
    console_replace()
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    read = commands.add_parser("source", help="list the .md files of a source the skill may read, each one checked")
    read.add_argument("source")
    read.add_argument("--architecture", help="a BMAD architecture file that is not in the source folder")
    write = commands.add_parser("publish", help="write the files staged in STAGE into OUT, all or none")
    write.add_argument("stage")
    write.add_argument("--out", required=True)
    write.add_argument("--within", help="the specs repo: OUT must be inside it")
    args = parser.parse_args()
    if args.command == "source":
        print("\n".join(source_files(args.source, args.architecture)))
        return 0
    return publish(args.stage, args.out, args.within)


if __name__ == "__main__":
    sys.exit(main())
