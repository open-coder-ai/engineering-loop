"""EXPERIMENTAL: check a spec source and publish the files the import-spec skill staged, whole or not at all."""
import argparse
import contextlib
import os
import re
import subprocess
import sys
import tempfile

import check_backlog
import loop_md
import loop_paths
from loop_md import console_replace, stop

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATES = os.path.join(HERE, "import_spec_templates")
MAX_BYTES = 2_000_000
LOCK = ".import-spec.lock"
SPLIT_DOCS = ("split.md", *check_backlog.SPLIT_FILES)
CREATE_FLAGS = os.O_BINARY if sys.platform == "win32" else os.O_NOFOLLOW  # a file is never created through a link
DIR_FD = os.open in os.supports_dir_fd  # decided at import: a test may swap os.open later
DIR_FLAGS = os.O_RDONLY | (0 if sys.platform == "win32" else os.O_DIRECTORY | os.O_NOFOLLOW)
CONTROL = re.compile(  # controls, bidi and zero-width marks, soft hyphen, variation and tag characters, byte order mark
    "[\x00-\x08\x0b-\x1f\x7f\x85\u2028\u2029\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\u061c\u00ad"
    "\u180e\ufe00-\ufe0f\ufeff\u3164\U000e0000-\U000e007f]")
TOKEN = re.compile(r"__[A-Z][A-Z_]*__")
FEATURE_COMMENT = re.compile(
    r"<!-- Imported item: [^<>\n]{1,200}\. Confirm the name: the loop runs by it\. -->")
TEMPLATES_OF = {"brief.md": ("brief.md", "reference.md"), "backlog.md": ("backlog.md", "item.md"),
                "rules.md": ("rules.md",), "decisions.md": ("decisions.md",), "preflight.md": ("preflight.md",),
                "human-checks.md": ("human-checks.md",)}
OWN_LINES = {"decisions.md": ("none   <!-- to fill in -->",)}
EXPECTED_FINDINGS = re.compile(
    r"preflight\.md: Budget has no positive (?:number of sessions|number of tokens or none|number of hours or none"
    r"|whole number of agent runs per item)"
    r"|preflight\.md: Per session has no positive (?:whole number of turns or none|number of usd or none)"
    r"|preflight\.md: Time limit per item has no positive number of hours"
    r"|(?:backlog\.md: )?the repo has no working test command, so (?:the first item must be a 'skeleton' item"
    r"|one feature must be a 'skeleton') with 'After: none'"
    r"|rules\.md: P\d+ names 'to fill in', which is not an enforcement "
    r"\(test, guardrail, sensitive path, check pack, gate\)")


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
    top, real = repo_top(out), os.path.realpath(out)
    if real == top or os.path.normcase(os.path.commonpath([top, real])) != os.path.normcase(top):
        stop(f"{out} is not inside the specs repo ({top}): give a folder of it")
    check_not_product(top)
    if loop_paths.specs_top(out) is None:
        stop(f"{out} is not in a specs repo the loop knows (set one with loop_paths.py set): refused")
    for part in os.path.relpath(real, top).split(os.sep):
        if part in (".claude", ".agents"):
            stop(f"{out} is under {part}, an agent configuration folder: refused")


def template_lines(name):
    """Return the lines (trailing space removed) of the templates the staged file of this name is written from."""
    found = set(OWN_LINES.get(name, ()))
    for each in TEMPLATES_OF.get(name, ()):
        with open(os.path.join(TEMPLATES, each), encoding="utf-8") as handle:
            found.update(line.rstrip() for line in handle.read().splitlines())
    return found


def check_comments(name, text):
    """Stop on a line in or opening a comment that is not, whole, a line of the file's own templates (or, in a
    feature file, the one item comment): text from the source cannot open a comment, nor hide in one."""
    allowed, feature, inside = template_lines(name), name.endswith("feature.md"), False
    for line in text.splitlines():
        row, opens = line.rstrip(), line.count("<!--")
        if opens > 1 or (not opens and not inside and "-->" in row):
            stop(f"{name} holds a comment the templates do not hold: {row[:60]}")
        if (opens or inside) and row not in allowed and not (feature and FEATURE_COMMENT.fullmatch(row)):
            stop(f"{name} holds a comment the templates do not hold: {row[:60]}")
        inside = "-->" not in row.split("<!--", 1)[-1] if opens else inside and "-->" not in row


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


def check_text(files):
    """Stop on a staged file holding a control character, a comment the templates do not hold, a template token or a
    table row whose cells do not match its header."""
    for name, data in files.items():
        text = data.decode("utf-8")
        if CONTROL.search(text):
            stop(f"{name} holds a control character; the importer wrote one line of plain text")
        if TOKEN.search(text):
            stop(f"{name} holds a template token ({TOKEN.search(text).group()}): fill it in")
        check_comments(name, text)
        check_tables(name, text)


def cell_count(row):
    """Return the number of cells of a table row: a pipe counts unless a backslash before it is itself unescaped."""
    pipes, escaped = [], False
    for index, char in enumerate(row):
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "|":
            pipes.append(index)
    return len(pipes) - 1 if pipes[-1] == len(row) - 1 and len(pipes) > 1 else len(pipes)


def check_tables(name, text):
    """Stop when a row of a markdown table (outside a code fence) has another number of cells than its header."""
    header, fence = None, None
    for line in text.splitlines():
        marker = loop_md.fence_marker(line, fence)
        if marker:
            fence = None if fence else marker
        row = line.strip()
        if fence or marker or not row.startswith("|"):
            header = None
            continue
        header = header or cell_count(row)
        if cell_count(row) != header:
            stop(f"{name}: a table row has {cell_count(row)} cells, its header {header}: {row[:80]}")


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


def folder_fd(out, folder, made=None):
    """Return a descriptor of out/folder, opened one component at a time without following a link; a folder that is
    missing is made when `made` is a list (its path is added to it), else the missing one raises."""
    fd, path = os.open(out, DIR_FLAGS), ""
    try:
        for part in [part for part in folder.split("/") if part]:
            path = f"{path}/{part}" if path else part
            try:
                step = os.open(part, DIR_FLAGS, dir_fd=fd)
            except FileNotFoundError:
                if made is None:
                    raise
                os.mkdir(part, 0o755, dir_fd=fd)
                made.append(path)
                step = os.open(part, DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = step
    except BaseException:
        os.close(fd)
        raise
    return fd


def create_file(out, name, content, created, made):
    """Create out/name that did not exist and write it; the name goes in `created` once its creation succeeded."""
    folder, base = os.path.split(name)
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | CREATE_FLAGS
    if DIR_FD:  # every folder and the file are opened relative to the one before: a swap for a link is refused
        parent = folder_fd(out, folder, made)
        try:
            target = os.open(base, flags, 0o644, dir_fd=parent)
        finally:
            os.close(parent)
    else:  # no descriptors on this system: the path checks stand in
        if folder and not os.path.isdir(os.path.join(out, folder)):
            os.makedirs(os.path.join(out, folder))
            made.append(folder)
        check_components(out, name)
        target = os.open(os.path.join(out, name), flags, 0o644)
    created.append(name)
    with os.fdopen(target, "wb") as handle:
        handle.write(content)


def take_back(out, created, made):
    """Remove the files this import created and the folders it made, never following a link."""
    for name in [*created, *sorted(made, reverse=True)]:
        folder, base = os.path.split(name)
        with contextlib.suppress(OSError):
            if DIR_FD:
                parent = folder_fd(out, folder)
                try:
                    (os.rmdir if name in made else os.remove)(base, dir_fd=parent)
                finally:
                    os.close(parent)
            elif not linked(os.path.join(out, folder)):
                (os.rmdir if name in made else os.remove)(os.path.join(out, name))


def write_into(out, data):
    """Write the files into an existing folder: serialised by a lock, each created only if absent, all or none.

    The lock names each file before it is created, so after an import is killed the next one refuses and names the
    files that import may have written; a person checks them, removes them and the lock.
    """
    lock = os.path.join(out, LOCK)
    try:
        handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY | CREATE_FLAGS, 0o644)
    except FileExistsError:
        stop(stale_lock(out, lock))
    created, made = [], []
    try:
        refuse_unsafe(out, tuple(data))  # again, under the lock: a file written since is not written over
        for name in data:
            os.write(handle, (name + "\n").encode("utf-8"))
            create_file(out, name, data[name], created, made)
    except BaseException as error:
        take_back(out, created, made)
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
