"""The read-only git calls verify_record.py makes: the commit, the tracked files, the default branch."""
import os

import loop_paths
from verify_record_base import BRANCH_NOTE, DEFAULT_REFS, NET_TIMEOUT, STAMP_LINE, CannotCheck, read


def head(repo, rev="HEAD"):
    """Return the production repo's current commit, or the commit a revision names."""
    result = loop_paths.run_in(repo, ["rev-parse", "--verify", f"{rev}^{{commit}}"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", check=False, timeout=NET_TIMEOUT)
    if result.returncode != 0:
        raise CannotCheck(f"git rev-parse {rev} in {repo}: {result.stderr.strip()}")
    return result.stdout.strip()


def in_repo(repo):
    """Say whether the folder is inside a git repository that has a commit."""
    return loop_paths.run_in(repo, ["rev-parse", "HEAD"], capture_output=True, check=False,
                             timeout=NET_TIMEOUT).returncode == 0


def tracked(repo, rev="HEAD"):
    """Return the paths the production repo has at HEAD, or at the given commit."""
    result = loop_paths.run_in(repo, ["ls-tree", "-r", "--name-only", "-z", rev], capture_output=True,
                               check=False, timeout=NET_TIMEOUT)
    names = result.stdout.decode("utf-8", "surrogateescape").split("\0")
    return [name for name in names if name] if result.returncode == 0 else []


def tracked_index(repo, rev="HEAD"):
    """Return (paths, base names, stems) of the files the production repo has at a commit; listed once."""
    paths = tracked(repo, rev)
    return set(paths), {os.path.basename(path) for path in paths}, {
        os.path.splitext(os.path.basename(path))[0] for path in paths}


def git_out(repo, *args):
    """Return the stdout bytes of a read-only git command in repo, or None when it fails."""
    result = loop_paths.run_in(repo, list(args), capture_output=True, check=False, timeout=NET_TIMEOUT)
    return result.stdout if result.returncode == 0 else None


def default_ref(specs):
    """Return the full name of the default branch ref already in the specs checkout (no fetch), or None."""
    named = git_out(specs, "symbolic-ref", "-q", "refs/remotes/origin/HEAD")
    current = git_out(specs, "symbolic-ref", "-q", "HEAD")
    named = named.decode("utf-8", "replace").strip() if named else ""
    if current and named == "refs/remotes/origin/" + current.decode("utf-8", "replace").strip()[len("refs/heads/"):]:
        named = ""  # a clone of one branch points origin/HEAD at that branch, so it does not name the default
    for ref in ([named] if named else []) + list(DEFAULT_REFS):
        if git_out(specs, "rev-parse", "--verify", "-q", f"{ref}^{{commit}}") is not None:
            return ref
    return None


def default_differs(folder, ref, prefix):
    """Return (findings, notes): the lock or record stamp that differs from the default branch's, and a note for each
    file the default branch lacks (not compared)."""
    found, notes = [], []
    for name, label in (("tests-lock.json", "tests locked: "), ("verify.md", "verified: ")):
        there = git_out(folder, "show", f"{ref}:{prefix}{name}")
        if there is None:
            notes.append(f"{BRANCH_NOTE}{name} not compared (the default branch has no {name} for this spec)")
            continue
        here = (read(os.path.join(folder, name)) or "").replace("\r\n", "\n")
        there = there.decode("utf-8", "replace").replace("\r\n", "\n")
        if name == "verify.md":
            here, there = (found_.group(0) if found_ else None for found_ in
                           (STAMP_LINE.search(here), STAMP_LINE.search(there)))
        if here is None or here != there:
            what = "stamp line" if name == "verify.md" else "content"
            found.append(f"{label}{name} {what} differs from the specs default branch ({ref.split('/', 2)[-1]}); "
                         "a person must look")
    return found, notes


def missing_here(folder, ref, prefix):
    """Return the sibling spec folders the default branch has under the spec's parent that this checkout lacks."""
    parent = prefix.rstrip("/").rpartition("/")[0]
    tree = f"{ref}:{parent}" if parent else f"{ref}^{{tree}}"
    there = git_out(folder, "ls-tree", "--full-tree", "-d", "--name-only", tree)
    here = os.path.dirname(os.path.abspath(folder))
    return sorted(name for name in (there or b"").decode("utf-8", "replace").split("\n")
                  if name and not name.startswith(".") and not os.path.isdir(os.path.join(here, name)))


def default_branch(folder):
    """Compare the lock and the record stamp with the specs default branch; return (findings, notes).

    No network: only refs the checkout already holds. A new spec is 'not compared'; no ref is 'unmeasured'.
    """
    top = git_out(folder, "rev-parse", "--show-toplevel")
    prefix = git_out(folder, "rev-parse", "--show-prefix")
    ref = default_ref(folder) if top is not None and prefix is not None else None
    if ref is None:
        shallow = (git_out(folder, "rev-parse", "--is-shallow-repository") or b"").strip() == b"true"
        why = "shallow checkout without the default branch" if shallow else "no default branch in this checkout"
        return [], [f"{BRANCH_NOTE}unmeasured ({why}; fetch it)"]
    if git_out(folder, "rev-parse", f"{ref}^{{commit}}") == git_out(folder, "rev-parse", "HEAD"):
        return [], [f"{BRANCH_NOTE}not compared (the checkout is the default branch; "
                    "set SPECS_REF to compare a specs PR)"]
    prefix = prefix.decode("utf-8", "replace").strip()
    if git_out(folder, "cat-file", "-e", f"{ref}:{prefix.rstrip('/')}") is None:
        gone = missing_here(folder, ref, prefix)
        name = prefix.rstrip("/").rpartition("/")[2]
        names = ", ".join(gone[:5]) + (", ..." if len(gone) > 5 else "")
        moved = f", and {names} exist there but not here" if gone else ""
        tail = "; a move cannot be told from a new spec" if gone else ""
        return [], [f"{BRANCH_NOTE}not compared ({name} has no entry on the default branch{moved}{tail})"]
    return default_differs(folder, ref, prefix)
