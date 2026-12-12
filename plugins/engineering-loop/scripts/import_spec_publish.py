"""EXPERIMENTAL: check a spec source and publish the files the import-spec skill staged, whole or not at all."""
import argparse
import os
import subprocess
import sys
import tempfile

import check_backlog
import loop_md
import loop_paths
from import_spec_publish_files import (  # noqa: F401
    linked,
    read_checked,
    source_files,
    staged,
)
from import_spec_publish_text import check_text
from import_spec_publish_write import (  # noqa: F401
    LOCK,
    refuse_unsafe,
    stale_lock,
    write_whole,
)
from loop_md import console_replace, stop

HERE = os.path.dirname(os.path.abspath(__file__))
SPLIT_DOCS = ("split.md", *check_backlog.SPLIT_FILES)


def split_of(out):
    """Return the split's name when out is (or will be) a split of a layout-2 project folder, else None."""
    full = os.path.abspath(out)
    marked = os.path.isfile(os.path.join(os.path.dirname(full), loop_paths.LAYOUT))
    return os.path.basename(full) if marked or os.path.isfile(os.path.join(full, loop_paths.SPLIT_FILE)) else None


def repo_top(out):
    """Return the top folder of the git work tree out lies in (the specs repo); stop when there is none."""
    probe = os.path.abspath(out)
    while not os.path.isdir(probe):
        probe = os.path.dirname(probe)
    try:
        found = loop_paths.run_in(probe, ["rev-parse", "--show-toplevel"], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=30, check=False)
    except (loop_paths.NotSet, loop_md.GitMissing, OSError, subprocess.SubprocessError):
        found = None
    top = os.path.realpath(found.stdout.strip()) if found and found.returncode == 0 and found.stdout.strip() else ""
    if not top:
        stop(f"{out} is not inside a git work tree: import into a folder of the specs repo")
    if top == os.path.dirname(top):
        stop(f"{top} is the top of the specs repo, which is the filesystem root; refused")
    return top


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


def check_destination(out):
    """Stop when out is a file, is or lies under a link, or is not strictly inside the specs repo's work tree."""
    if os.path.lexists(out) and not os.path.isdir(out):
        stop(f"{out} exists and is not a folder")
    full = os.path.abspath(out)
    while True:
        if linked(full):
            stop(f"{out} is or lies under a symbolic link")
        if os.path.dirname(full) == full:
            break
        full = os.path.dirname(full)
    top, real = repo_top(out), os.path.realpath(out)
    if real == top or os.path.normcase(os.path.commonpath([top, real])) != os.path.normcase(top):
        stop(f"{out} is not inside the specs repo ({top}): give a folder of it")
    check_not_product(top)
    if loop_paths.specs_top(out) is None:
        stop(f"{out} is not in a specs repo the loop knows (set one with loop_paths.py set): refused")
    for part in os.path.relpath(real, top).split(os.sep):
        if part in (".claude", ".agents"):
            stop(f"{out} is under {part}, an agent configuration folder: refused")


def check_not_product(top):
    """Stop when the specs repo is the repo this was started from or one the loop records as a production repo."""
    try:
        roots = {os.path.realpath(entry["root"]) for entry in loop_paths.load()["projects"].values()
                 if entry.get("root")}
        here = loop_paths.production_root(os.getcwd())
    except (loop_paths.NotSet, OSError, ValueError, KeyError):
        stop("the loop's saved links cannot be read; refused: nothing is written until they are")
    if top in roots or top == here:
        stop(f"{top} is a production repo, not a specs repo: spec files are never written into it")


def judge(files, split):
    """Stop on any finding of check_backlog on the staged files: it keeps only the safety checks now."""
    with tempfile.TemporaryDirectory() as top:
        folder = os.path.join(top, split or "project")
        files = dict(files)
        if split:
            files[loop_paths.LAYOUT] = (loop_paths.LAYOUT_LINE + "\n").encode("utf-8")
            files.setdefault(loop_paths.SPLIT_FILE, b"kind: project\n")
        for name, data in files.items():
            path = os.path.join(top if name == loop_paths.LAYOUT else folder, name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as handle:
                handle.write(data)
        found = subprocess.run([sys.executable, os.path.join(HERE, "check_backlog.py"), "check", folder],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
                               timeout=120)
    findings = [line[2:] for line in found.stdout.splitlines() if line.startswith("- ")]
    other = findings
    if found.returncode not in (0, 1) or (found.returncode == 1 and not findings) or other:
        stop("check_backlog refuses the staged files: "
             + "; ".join(other or [found.stderr.strip()]))


def publish(stage, out):
    """Check the staged files and write them into out; return the exit code."""
    check_destination(out)
    files = staged(stage)
    split = split_of(out)
    if split:
        try:
            marked = loop_paths.layout_of(os.path.dirname(os.path.abspath(out)))
        except loop_paths.NotSet as error:
            stop(str(error))
        if marked != 2:
            stop(f"{os.path.dirname(out)} has no layout 2 marker ({loop_paths.LAYOUT}): a split goes in a project "
                 "folder")
        check_split(out, split, files)
    elif set(files) != set(check_backlog.FILES):
        odd = sorted(set(files) ^ set(check_backlog.FILES))
        stop("the staged files are not the six project files: " + ", ".join(odd))
    check_text(files)
    judge(files, split)
    refuse_unsafe(out, tuple(files))
    write_whole(out, files)
    print(f"import_spec_publish: pass ({len(files)} file(s)) written to {out}")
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
    args = parser.parse_args()
    if args.command == "source":
        print("\n".join(source_files(args.source, args.architecture)))
        return 0
    return publish(args.stage, args.out)


if __name__ == "__main__":
    sys.exit(main())
