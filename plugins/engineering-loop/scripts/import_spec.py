"""EXPERIMENTAL: import a Spec Kit, OpenSpec or BMAD spec as a draft project folder for a person to review."""
import argparse
import contextlib
import os
import sys
import tempfile

import check_backlog
import loop_paths
from import_spec_bmad import import_bmad
from import_spec_common import slug  # noqa: F401  (the project branch name; the tests read it here)
from import_spec_openspec import import_openspec
from import_spec_speckit import import_speckit
from import_spec_write import closing_questions, feature_names, name_questions, render, render_features, \
    render_split, trace
from loop_md import console_replace, stop

FORMATS = ("speckit", "openspec", "bmad")
EXPERIMENTAL = ("import_spec is EXPERIMENTAL: its output is a draft a person must review and approve, and its parsers "
                "follow each tool's documented layout as read on 2026-11-26 and may lag those tools.")


def detect(source):
    """Return the format a source looks like: a Spec Kit folder, an OpenSpec change folder, else BMAD."""
    if os.path.isdir(source):
        if os.path.isfile(os.path.join(source, "spec.md")):
            return "speckit"
        if os.path.isfile(os.path.join(source, "proposal.md")):
            return "openspec"
    return "bmad"


def refuse_unsafe(out, names=check_backlog.FILES):
    """Stop when the folder holds an approval or one of the files to write: an approved folder is never rewritten."""
    for where in (out, os.path.join(out, "project")):
        if os.path.exists(os.path.join(where, check_backlog.APPROVAL)):
            stop(f"{out} already holds {check_backlog.APPROVAL}: an approved project folder is never written over")
    held = [name for name in names if os.path.exists(os.path.join(out, name))]
    if held:
        stop(f"{out} already holds {', '.join(held)}: import into an empty folder, or review and merge by hand")


LOCK = ".import-spec.lock"


def write_whole(out, files):
    """Write the files (the six, or a split's documents and feature folders): a new folder is published by one rename,
    an existing one under a lock, no file replaced."""
    data = {name: text.encode("utf-8") for name, text in files.items()}
    if os.path.isdir(out):
        return write_into(out, data)
    parent = os.path.dirname(os.path.abspath(out))
    os.makedirs(parent, exist_ok=True)
    stage = tempfile.mkdtemp(dir=parent, prefix=".import-spec-")
    try:
        for name in data:
            os.makedirs(os.path.dirname(os.path.join(stage, name)), exist_ok=True)
            with open(os.path.join(stage, name), "wb") as handle:
                handle.write(data[name])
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
    """Write the six files into an existing folder: serialised by a lock, each created only if absent, all or none.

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


def split_of(out):
    """Return the split's name when out is (or will be) a split of a layout-2 project folder, else None."""
    full = os.path.abspath(out)
    marked = os.path.isfile(os.path.join(os.path.dirname(full), loop_paths.LAYOUT))
    return os.path.basename(full) if marked or os.path.isfile(os.path.join(full, loop_paths.SPLIT_FILE)) else None


def split_files(out, split, draft, taken):
    """Return {file name: text} for a layout-2 split: its documents, split.md unless it has one, a folder per item."""
    if not loop_paths.valid_split_name(split):
        stop(f"{split} is not a split name: lowercase letters, digits and single hyphens, not one the layout keeps")
    own = os.path.join(os.path.abspath(out), loop_paths.SPLIT_FILE)
    if os.path.isfile(own) and loop_paths.split_kind(os.path.dirname(own)) != "project":
        stop(f"{out} is a single split: it takes no project documents")
    names = feature_names(draft, taken)
    trace(draft)
    closing_questions(draft)
    name_questions(draft, names)
    files = render_split(draft, split)
    if os.path.isfile(own):
        del files[loop_paths.SPLIT_FILE]  # the split already says what it is
    return {**files, **render_features(draft, names)}


def run(source, out, kind, architecture):
    """Import the source into the folder; return the exit code."""
    if not os.path.exists(source):
        stop(f"{source} does not exist")
    kind = kind or detect(source)
    needed = {"speckit": "spec.md", "openspec": "proposal.md"}.get(kind)
    if needed and not os.path.isfile(os.path.join(source, needed)):
        stop(f"{source} is not a {kind} folder: {needed} is missing")
    split = split_of(out)
    refuse_unsafe(out, check_backlog.SPLIT_FILES if split else check_backlog.FILES)
    draft = {"speckit": lambda: import_speckit(source), "openspec": lambda: import_openspec(source),
             "bmad": lambda: import_bmad(source, architecture)}[kind]()
    if split:
        project = os.path.dirname(os.path.abspath(out))
        taken = {name: os.path.join(owner, name) for name, owner, _ in loop_paths.feature_dirs({"folder": project})}
        files = split_files(out, split, draft, taken)
        refuse_unsafe(out, tuple(files))
    else:
        trace(draft)
        closing_questions(draft)
        files = render(draft)
    write_whole(out, files)
    print(f"import_spec: ok ({kind}: {len(draft.items)} item(s), {len(draft.goals)} goal(s), "
          f"{len(draft.questions)} open question(s)) written to {out}")
    print("Nothing is approved: read the folder, answer the open questions at the end of brief.md, fill in "
          "preflight.md, then run check_backlog.py check and approve it yourself.")
    return 0


def main():
    """Parse the command line and run the import."""
    console_replace()
    parser = argparse.ArgumentParser(description=EXPERIMENTAL)
    parser.add_argument("source", help="a Spec Kit feature folder, an OpenSpec change folder, or a BMAD PRD")
    parser.add_argument("--out", required=True,
                        help="the empty folder to write the project files into (in a layout-2 project: the split "
                             "folder: five documents and a feature folder per item)")
    parser.add_argument("--format", choices=FORMATS, help="the source's tool, when it cannot be told from the files")
    parser.add_argument("--architecture", help="a BMAD architecture file, when it is not beside the PRD")
    args = parser.parse_args()
    print(EXPERIMENTAL)
    return run(args.source, args.out, args.format, args.architecture)


if __name__ == "__main__":
    sys.exit(main())
