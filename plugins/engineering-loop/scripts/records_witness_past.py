"""The history of a project's records, held against the copy in the loop's home: it goes forward, or it is fetched back
from there."""
import os

import loop_paths
import records_place
import records_setup
from loop_paths_files import regular_bytes
from records_witness_store import COMMIT, PAST, Unvouched

BRANCH = ("the loop's notes in {top} stand on {now}, and the loop left them on the branch {was}. Nothing was changed. "
          "A person switches back: git -C {top} switch {was}")
STRANGE = ("{top} holds a git folder that is not the one the loop made there. Nothing was changed. A person looks at "
           "it and moves {top} away; the next step then puts the loop's own back")
FAILED = "the history of the loop's notes in {top} could not be put back from the loop's home (git: {said})"
HEADS = "refs/heads/"
KEPT, LOST = "kept", "lost"  # what became of a past that was not the loop's


def head(top):
    """Return (the branch the records stand on or '', its commit or ''), read as files: no git is started."""
    git = os.path.join(top, ".git")
    text = (regular_bytes(os.path.join(git, "HEAD"), top) or b"").decode("utf-8", "replace").strip()
    ref = text[len("ref:"):].strip() if text.startswith("ref:") else ""
    if not ref.startswith(HEADS) or ".." in ref:
        return "", text
    loose = regular_bytes(os.path.join(git, *ref.split("/")), top)
    if loose is None:
        rows = (regular_bytes(os.path.join(git, "packed-refs"), top) or b"").decode("utf-8", "replace").splitlines()
        loose = next((row.split(" ")[0] for row in rows if row.endswith(" " + ref)), "").encode()
    commit = loose.decode("ascii", "replace").strip()
    return ref[len(HEADS):], commit if COMMIT.match(commit) else ""


def ready(top, ident):
    """Make the records' git folder again when it is gone, and say whether that was done; one of another's making is
    refused."""
    if os.path.lexists(os.path.join(top, ".git")):
        if records_place.id_of(top) != ident:
            raise Unvouched(STRANGE.format(top=top))
        return False
    records_setup.keep_out(os.path.dirname(top))
    if why := records_setup.new_repository(loop_paths, top, True, ident):
        raise Unvouched(why)
    return True


def fetch(store, top, branch, ref, force=False):
    """Fetch the records' branch into the copy; git itself refuses what does not go forward."""
    source = loop_paths.trust_local(os.path.join(top, ".git"))
    return store.run("fetch", "-q", "--no-tags", source,
                     f"{'+' if force else ''}{HEADS}{branch}:{ref}").returncode == 0


def fetched_back(store, top, branch, ref):
    """Set the records' branch to the copy's commit, and their index with it; no file is touched."""
    loop_paths.trust_local(store.path)
    for args in (("fetch", "-q", "--no-tags", "--update-head-ok", store.path, f"+{ref}:{HEADS}{branch}"),
                 ("symbolic-ref", "HEAD", HEADS + branch), ("reset", "-q")):
        code, _, error = loop_paths.run_git(top, *args)
        if code != 0:
            raise Unvouched(FAILED.format(top=top, said=(error.splitlines() or ["no word"])[0]))


def look(store, refs, top, made):
    """Take new commits of the records into the copy, or put its last one back; return (the commit before, the commit
    now, '' or, when it was put back, whether the other past is KEPT aside or LOST). `made`: the git folder was made
    just now."""
    known = next(((ref[len(PAST):], ident) for ref, ident in refs.items() if ref.startswith(PAST)), None)
    branch, commit = head(top)
    if not known:
        if commit and branch and not fetch(store, top, branch, PAST + branch):
            raise store.lost("the notes' own history cannot be read")
        return "", commit, ""
    was, last = known
    if branch != was and not made:
        raise Unvouched(BRANCH.format(top=top, was=was, now=f"the branch {branch}" if branch else "no branch"))
    if commit == last or commit and not made and fetch(store, top, was, PAST + was):
        return last, commit, ""
    kept = commit and not made and fetch(store, top, was, "refs/heads/aside-past", force=True)
    fetched_back(store, top, was, PAST + was)
    return last, last, KEPT if kept else LOST
