"""What verify_checkout.py status reads of a checkout: its recorded commit, hidden tracked files and build output."""
import os

from loop_md import is_build_output

PYC = (".pyc", ".pyo")


def trusted_commit(checkout):
    """Return (the commit prepare recorded, why the checkout's own marker cannot be believed or None).

    The commit is the one in the record in the loop's home, which an edit of the checkout cannot reach; the marker
    inside the checkout must say the same, or it was rewritten. A checkout prepared before the record kept the
    commit is read from its marker alone.
    """
    import verify_checkout  # at the call, not the top: verify_checkout imports this module
    marker, token = verify_checkout.recorded_commit(checkout)
    entry = verify_checkout.read_record().get(os.path.realpath(checkout))
    kept = entry.get("commit") if isinstance(entry, dict) else None
    if not isinstance(kept, str):
        return marker, None
    if marker != kept or entry.get("token") != token:
        return kept, "the checkout's marker and the record in the loop's home name different commits"
    return kept, None


def hidden_from_status(checkout):
    """Return the tracked files git is told not to look at (skip-worktree: S, assume-unchanged: a lowercase tag), or
    marks any other way than the plain H of a file it checked out; whatever they hold."""
    import verify_checkout
    entries = verify_checkout.run_git(checkout, "ls-files", "-v", "-z").split("\0")
    return [entry[2:] for entry in entries if entry and entry[:1] != "H"]


def build_label(path):
    """Return the shortest folder or file of a path that is build output, to name what setup produced."""
    parts = path.replace("\\", "/").split("/")
    for count in range(1, len(parts) + 1):
        name = "/".join(parts[:count])
        if is_build_output(name + "/_" if count < len(parts) else name):
            return name
    return path


def compiled_without_source(path, tracked, built=()):
    """Say whether an untracked path is a .pyc outside __pycache__, or one with no .py of its module beside it.

    The .py is a tracked file, or an untracked one in `built` (the untracked paths that are build output), as a
    verifier's scratch copy under build/scratch is.
    """
    parts = path.replace("\\", "/").split("/")
    if "__pycache__" not in parts and not path.endswith(PYC):
        return False
    if len(parts) < 2 or parts[-2] != "__pycache__" or not parts[-1].endswith(PYC):
        return True
    source = "/".join([*parts[:-2], parts[-1].split(".")[0] + ".py"])
    return source not in tracked and not (source in built and is_build_output(source))
