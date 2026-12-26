"""The history of a project's records, held against the copy in the loop's home: it goes forward, or it is fetched back
from there."""
import os

import loop_paths
import records_place
import records_setup
from interpreter import path_word
from loop_paths_files import regular_bytes
from records_witness_store import COMMIT, PAST, Unvouched

BRANCH = ("the loop's notes in {top} stand on {now}, and the loop left them on the branch {was}. Nothing was changed. "
          "A person switches back: git -C {word} {way}")
UNSAID = ("the loop can't tell whether the history of its notes in {top} still leads on from what it last saw there "
          "(git: {said}). Nothing was changed. A person {mend}, then runs the step again")
MENDS = ((".lock'", "removes that lock file, which a step that was cut off has left, once no other step is at work"),
         ("ownership", "gives the folder to the user the loop runs as"), ("", "puts that right"))
STRANGE = ("{top} holds a git folder that is not the one the loop made there. Nothing was changed. A person looks at "
           "it and moves {top} away; the next step then puts the loop's own back")
FAILED = "the history of the loop's notes in {top} could not be put back from the loop's home (git: {said})"
HEADS = "refs/heads/"
LOOKED, ASIDE = "refs/look/last", "refs/heads/aside-past"  # in the copy: a commit in question, one that was left off
LEFT = (" The commit {short} is not on the branch any more. To have it back as a branch: git -C {top} branch "
        "left-{short} {commit}.")
READ = " The history that lay there can be read with: git --git-dir={path} log aside-past"
LOST = "lost"  # nothing of a past that was not the loop's could be kept


def head(top):
    """Return (the branch the records stand on or '', its commit or ''), read as files: no git is started."""
    git = os.path.join(top, ".git")
    text = (regular_bytes(os.path.join(git, "HEAD"), top) or b"").decode("utf-8", "replace").strip()
    ref = text[len("ref:"):].strip() if text.startswith("ref:") else ""
    if not ref.startswith(HEADS) or ".." in ref:
        return "", text
    return ref[len(HEADS):], commit_of(top, ref)


def commit_of(top, ref):
    """Return the commit a ref of the records' git names, or '', read as files."""
    git = os.path.join(top, ".git")
    loose = regular_bytes(os.path.join(git, *ref.split("/")), top)
    if loose is None:
        rows = (regular_bytes(os.path.join(git, "packed-refs"), top) or b"").decode("utf-8", "replace").splitlines()
        loose = next((row.split(" ")[0] for row in rows if row.endswith(" " + ref)), "").encode()
    commit = loose.decode("ascii", "replace").strip()
    return commit if COMMIT.match(commit) else ""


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
    """Fetch the records' branch into the copy; git itself refuses what does not go forward. Return '' or git's word."""
    source = loop_paths.trust_local(os.path.join(top, ".git"))
    done = store.run("fetch", "-q", "--no-tags", source, f"{'+' if force else ''}{HEADS}{branch}:{ref}")
    return "" if done.returncode == 0 else \
        next(iter(done.stderr.decode("utf-8", "replace").strip().splitlines()), "no word")


def unsaid(top, said):
    """Return the refusal for a history git can't judge, with what a person does about it."""
    mend = next(way for sign, way in MENDS if sign in said)
    return Unvouched(UNSAID.format(top=top, said=said, mend=mend))


def leads_on(store, top, last, commit):
    """Say whether a commit, now in the copy, descends from the last one known; Unvouched when git can't say."""
    done = store.run("merge-base", "--is-ancestor", last, commit)
    if done.returncode not in (0, 1):
        raise unsaid(top, next(iter(done.stderr.decode("utf-8", "replace").strip().splitlines()), "no word"))
    return done.returncode == 0


def fetched_back(store, top, branch, ref):
    """Set the records' branch to the copy's commit, and their index with it; no file is touched."""
    loop_paths.trust_local(store.path)
    for args in (("fetch", "-q", "--no-tags", "--update-head-ok", store.path, f"+{ref}:{HEADS}{branch}"),
                 ("symbolic-ref", "HEAD", HEADS + branch), ("reset", "-q")):
        code, _, error = loop_paths.run_git(top, *args)
        if code != 0:
            raise Unvouched(FAILED.format(top=top, said=(error.splitlines() or ["no word"])[0]))


def way_back(top, branch, was):
    """Return the git command that puts the records on the branch the loop left them on."""
    git = os.path.join(top, ".git")
    if os.path.isdir(os.path.join(git, "rebase-merge")) or os.path.isdir(os.path.join(git, "rebase-apply")):
        return "rebase --abort"
    if os.path.lexists(os.path.join(git, "BISECT_LOG")):
        return "bisect reset"
    if commit_of(top, HEADS + was):
        return f"switch {was}"
    return f"branch -m {branch} {was}" if branch else f"switch -c {was}"


def renamed(store, top, known, now):
    """Take a branch that a person gave another name: the known one is gone, and this one leads on from it."""
    (was, last), (branch, commit) = known, now
    if not branch or not commit or commit_of(top, HEADS + was) or fetch(store, top, branch, LOOKED, force=True) \
            or not leads_on(store, top, last, commit):
        return False
    store.git("update-ref", PAST + branch, commit)
    store.git("update-ref", "-d", PAST + was)
    return True


def left_off(store, top, last, commit):
    """Keep a past that does not lead on where a person can read it; return the words that say where."""
    store.git("update-ref", ASIDE, commit)
    back = leads_on(store, top, commit, last)  # only a step back: the branch still holds that commit
    said = "" if back else LEFT.format(short=commit[:7], commit=commit, top=path_word(top))
    return said + READ.format(path=path_word(store.path))


def look(store, refs, top, made):
    """Take new commits of the records into the copy, or put its last one back; return (the commit before, the commit
    now, '' or, when it was put back, the words that say where the other past lies, or LOST). `made`: the git folder
    was made just now. A commit leaves the branch only when git says that it does not descend from the last one."""
    known = next(((ref[len(PAST):], ident) for ref, ident in refs.items() if ref.startswith(PAST)), None)
    branch, commit = head(top)
    if not known:
        if commit and branch and (said := fetch(store, top, branch, PAST + branch)):
            raise unsaid(top, said)
        return "", commit, ""
    was, last = known
    if branch != was and not made:
        if renamed(store, top, known, (branch, commit)):
            return last, commit, ""
        raise Unvouched(BRANCH.format(top=top, word=path_word(top), was=was, way=way_back(top, branch, was),
                                      now=f"the branch {branch}" if branch else "no branch"))
    if commit == last:
        return last, commit, ""
    kept = ""
    if commit and not made:
        if not (said := fetch(store, top, was, PAST + was)):
            return last, commit, ""
        if other := fetch(store, top, was, LOOKED, force=True):
            raise unsaid(top, other)
        if leads_on(store, top, last, commit):
            raise unsaid(top, said)
        kept = left_off(store, top, last, commit)
    fetched_back(store, top, was, PAST + was)
    return last, last, kept or LOST
