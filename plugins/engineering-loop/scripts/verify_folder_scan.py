"""What verify_folder.py status makes of the entries a copy gained since prepare: build output, or something to name."""
import os

from loop_md import is_build_output


def added_lines(added, want, root):
    """Return (the lines naming what was added that is not build output, the build output's top names) for a copy.

    A .pyc with no source of its module is not build output (as in git mode), and a link, a pipe or any entry that is
    not a plain file or folder is named: a snapshot holds none, so each was added after prepare.
    """
    from verify_checkout_status import compiled_without_source
    output = {name for name in added if is_build_output(name)}
    lines = [f"added: {name}" for name in added if name not in output]
    lines += [f"added: {name} (not a .pyc beside its snapshot .py in __pycache__)" for name in sorted(output)
              if compiled_without_source(name, set(want), output)]
    built = {name.split("/")[0] for name in output if not compiled_without_source(name, set(want), output)}
    return lines + [f"added: {name} (a link or a special file: the snapshot holds none)" for name in linked(root)], \
        sorted(built)


def linked(root):
    """Return the paths below root that are a link or neither a file nor a folder (a pipe, a socket, a device), sorted.

    A snapshot holds only plain files, so any such entry in the copy was added after prepare.
    """
    found, stack = [], [("", root)]
    while stack:
        rel, folder = stack.pop()
        try:
            entries = list(os.scandir(folder))
        except OSError as error:
            from verify_folder import Cannot  # at the call: verify_folder imports this module
            raise Cannot(f"cannot check: {folder} could not be listed: {error.strerror}") from error
        for entry in entries:
            if entry.is_symlink() or not (entry.is_dir(follow_symlinks=False) or entry.is_file(follow_symlinks=False)):
                found.append(f"{rel}{entry.name}")
            elif entry.is_dir(follow_symlinks=False):
                stack.append((f"{rel}{entry.name}/", entry.path))
    return sorted(found)
