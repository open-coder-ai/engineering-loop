"""EXPERIMENTAL: check a spec source and publish the files the import-spec skill staged, whole or not at all."""
import argparse
import contextlib
import os
import re
import subprocess
import sys
import tempfile

import check_backlog
import loop_paths
from loop_md import console_replace, stop

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATES = os.path.join(HERE, "import_spec_templates")
MAX_BYTES = 2_000_000
LOCK = ".import-spec.lock"
SPLIT_DOCS = ("split.md", *check_backlog.SPLIT_FILES)
CONTROL = re.compile("[\x00-\x08\x0b-\x1f\x7f\x85\u2028\u2029]")
TOKEN = re.compile(r"__[A-Z][A-Z_]*__")
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
OWN_COMMENT = re.compile(
    r"<!-- Imported item: [^\n]*?\. Confirm the name: the loop runs by it\. -->|<!-- to fill in -->")
EXPECTED_FINDINGS = re.compile(
    r"preflight\.md: (Budget|Per session|Time limit per item) has no positive"
    r"|(backlog\.md: )?the repo has no working test command"
    r"|rules\.md: P\d+ names 'to fill in', which is not an enforcement")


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
    for name in names:
        check_components(out, name)
    held = [name for name in names if os.path.lexists(os.path.join(out, name))]
    if held:
        stop(f"{out} already holds {', '.join(held)}: import into an empty folder, or review and merge by hand")


def check_components(out, name):
    """Stop when a folder on the way from out to the file (out itself excepted) is a link or leaves out."""
    path, real = out, os.path.realpath(out)
    for part in name.split("/")[:-1]:
        path, real = os.path.join(path, part), os.path.join(real, part)
        if linked(path) or (os.path.lexists(path) and os.path.realpath(path) != real):
            stop(f"{name}: {part} is a symbolic link or leaves {out}; import into a real folder")


def specs_top(out):
    """Return the top folder of the git work tree out lies in (the specs repo); stop when there is none."""
    probe = os.path.abspath(out)
    while not os.path.isdir(probe):
        probe = os.path.dirname(probe)
    env = {key: value for key, value in os.environ.items()
           if key not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY")}
    try:
        found = subprocess.run(["git", "-c", "core.fsmonitor=false", "rev-parse", "--show-toplevel"], cwd=probe,
                               capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=30,
                               check=False)
    except (OSError, subprocess.SubprocessError):
        found = None
    top = os.path.realpath(found.stdout.strip()) if found and found.returncode == 0 and found.stdout.strip() else ""
    if not top:
        stop(f"{out} is not inside a git work tree: import into a folder of the specs repo")
    if top == os.path.dirname(top):
        stop(f"{top} is the top of the specs repo, which is the filesystem root; refused")
    return top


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
    top, real = specs_top(out), os.path.realpath(out)
    if real == top or os.path.normcase(os.path.commonpath([top, real])) != os.path.normcase(top):
        stop(f"{out} is not inside the specs repo ({top}): give a folder of it")


def check_text(files):
    """Stop on a staged file holding a control character, a comment the templates do not hold, a template token or a
    table row whose cells do not match its header."""
    own = set()
    for name in os.listdir(TEMPLATES):
        with open(os.path.join(TEMPLATES, name), encoding="utf-8") as handle:
            own.update(COMMENT.findall(handle.read()))
    for name, data in files.items():
        text = data.decode("utf-8")
        if CONTROL.search(text):
            stop(f"{name} holds a control character; the importer wrote one line of plain text")
        if TOKEN.search(text):
            stop(f"{name} holds a template token ({TOKEN.search(text).group()}): fill it in")
        rest = OWN_COMMENT.sub("", COMMENT.sub(lambda found: "" if found.group() in own else found.group(), text))
        if "<!--" in rest:
            stop(f"{name} holds a comment the templates do not hold: text from the source cannot open one")
        check_tables(name, text)


def check_tables(name, text):
    """Stop when a row of a markdown table (outside a code fence) has another number of cells than its header."""
    header, fence = None, False
    for line in text.splitlines():
        row = line.strip()
        fence = not fence if row.startswith("```") else fence
        if fence or not row.startswith("|"):
            header = None
            continue
        body = row[1:-1] if row.endswith("|") and not row.endswith("\\|") else row[1:]
        cells = len(re.split(r"(?<!\\)\|", body))
        header = header or cells
        if cells != header:
            stop(f"{name}: a table row has {cells} cells, its header {header}: {row[:80]}")


def judge(files, split):
    """Stop on any finding of check_backlog on the staged files but the [to fill in] ones a draft is full of."""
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
    other = [line for line in findings if not EXPECTED_FINDINGS.match(line)]
    if found.returncode not in (0, 1) or (found.returncode == 1 and not findings) or other:
        stop("check_backlog refuses the staged files beyond the [to fill in] markers: "
             + "; ".join(other or [found.stderr.strip()]))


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
            folder = os.path.dirname(name)
            if folder and not os.path.isdir(os.path.join(out, folder)):
                os.makedirs(os.path.join(out, folder))
                made.append(folder)
            check_components(out, name)  # after each folder is made: none is a link, none leaves out
            flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
            created.append(name)
            with os.fdopen(os.open(os.path.join(out, name), flags, 0o644), "wb") as target:
                target.write(data[name])
    except BaseException as error:
        for name in created:  # each was created by this import (O_EXCL), so removing it restores the folder
            with contextlib.suppress(OSError):
                os.remove(os.path.join(out, name))
        for name in made:  # a feature folder this import made, now empty
            with contextlib.suppress(OSError):
                os.rmdir(os.path.join(out, name))
        if isinstance(error, OSError):
            stop(f"{error.filename or out}: {error.strerror}; nothing was written")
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


def publish(stage, out):
    """Check the staged files and write them into out; return the exit code."""
    check_destination(out)
    files = staged(stage)
    split = split_of(out)
    if split:
        check_split(out, split, files)
    elif set(files) != set(check_backlog.FILES):
        odd = sorted(set(files) ^ set(check_backlog.FILES))
        stop("the staged files are not the six project files: " + ", ".join(odd))
    check_text(files)
    judge(files, split)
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
    args = parser.parse_args()
    if args.command == "source":
        print("\n".join(source_files(args.source, args.architecture)))
        return 0
    return publish(args.stage, args.out)


if __name__ == "__main__":
    sys.exit(main())
