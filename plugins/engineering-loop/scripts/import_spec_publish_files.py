"""Read and check the files of an import: a source folder and the staging folder (import_spec_publish)."""
import os

from loop_md import stop

MAX_BYTES = 2_000_000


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
