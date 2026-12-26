"""What is gone from a project's records because a person took it away in their own git: a file whose removal was
committed, a whole feature folder that was removed or renamed when no run of it is open, or notes in a stash."""
import json
import os

import loop_paths
from interpreter import path_word
from loop_md import clean_text
from records_looked import fold, plain
from records_witness_files import RUN, kind
from records_witness_past import commit_of
from records_witness_store import Unvouched, blob_id

STASHED = ("the loop's notes in {top} lie in a stash of their own git: {names}. Nothing was changed. A person brings "
           "them back first: git -C {word} stash pop")
AWAY = (" To take a text or a whole feature away for good, a person commits its removal there (what was never "
        "committed, first itself): git -C {top} rm -r [its path], then git -C {top} commit.")
REMOVED = "The removal of {old} was committed in the loop's notes and no run of it is open: its lock and log went too."
RENAMED = "{old} was renamed to {new} in the loop's notes: its lock and its log went along."
OPEN = " The removal of {old} was committed, but {end}, then commits the removal again."
KEPT_LOG = ("its run is not over, so the folder came back. A person first ends the run "
            "(keep_run_log.py {folder}, a commit of the notes, keep_run_log.py {folder} --remove-run)")
BRANCH = ("its branch loop/{name} is still in the project, so the folder came back. Once the work is merged (a squash "
          "merge can't be seen from here) or given up, a person runs: git -C {main} branch -D loop/{name}")
STOP = "its run is at work, so the folder came back. A person first stops the run"


def feature_of(name):
    """Return the feature folder ([project]/[split]/[feature]) a path in the records lies in, or ''."""
    parts = name.split("/")
    return "/".join(parts[:3]) if len(parts) > 3 else ""


def under(names, folder):
    """Return the names that lie in a folder."""
    return [name for name in names if name.startswith(folder + "/")]


def deleted(store, *words):
    """Return {path: the blobs it had when a commit took it away} of a git diff or log."""
    out = store.git(*words, "--no-renames", "--diff-filter=D", "--raw", "--no-abbrev", "-z").split(b"\0")
    found, rows = {}, iter(out)
    for row in rows:
        about = row.split()
        if len(about) == 5 and about[0].startswith(b":"):
            found.setdefault(plain(os.fsdecode(next(rows, b""))), set()).add(about[2].decode("ascii"))
    return found


class Past:
    """What the commits of the records' own git say of files that are gone."""

    def __init__(self, turn):
        store, self.turn = turn.store, turn
        rows = store.git("ls-tree", "-r", "-z", "--name-only", "--full-tree", turn.now).split(b"\0")
        self.tree = {plain(os.fsdecode(row)) for row in rows if row}  # the files of the last commit
        self.new = deleted(store, "diff", turn.was, turn.now) if turn.was and turn.was != turn.now else {}
        self.old = deleted(store, "log", "--format=", turn.now)
        lie = {feature_of(plain(name)) for name in turn.disk if RUN not in fold(name).split("/")}
        self.there = {feature_of(name) for name in self.tree} | self.tree | lie  # the features that are still there
        self.taken = {feature_of(name) for name in (*self.new, *self.old)}

    def file_away(self, name):
        """Say whether a commit took this one text away: since the last look, or with the very words the copy holds,
        which the history then keeps."""
        ident, name = self.turn.held[name], plain(name)
        return kind(name) not in ("program", "fixed") and name not in self.tree \
            and (name in self.new or ident in self.old.get(name, ()))

    def folder_away(self, folder):
        """Say whether a commit took a feature's whole folder away: nothing of it is in the last commit, and nothing
        but a run's working files is in the folder."""
        return plain(folder) in self.taken and plain(folder) not in self.there \
            and not os.path.islink(os.path.join(self.turn.place.top, *folder.split("/")))


def merged(main, ref):
    """Say whether all commits of a branch are in the default branch: the remote's, where the project has one."""
    if not (remote := loop_paths.run_git(main, "remote"))[1]:
        names = ["refs/heads/main", "refs/heads/master"] if remote[0] == 0 else []
    else:
        names = [f"refs/remotes/origin/{name}" for name in ("HEAD", "main", "master")]
    there = (name for name in names if loop_paths.run_git(main, "rev-parse", "-q", "--verify", name)[0] == 0)
    default = next(there, "")
    return bool(default) and loop_paths.run_git(main, "merge-base", "--is-ancestor", ref, default)[0] == 0


def still_open(turn, folder):
    """Return why a feature's run is open and what a person does to end it, or '' when none is: its working folder is
    there, or its branch in the project."""
    from loop_features_state import live_claim
    split, _, name = folder.rpartition("/")
    names = under(turn.held, folder)
    full = any(name == f"{folder}/spec.md" or kind(name) == "program" and RUN not in name.split("/") for name in names)
    if full and under(names, f"{folder}/{RUN}"):  # a small run has only its log there, and goes by the loop's home
        return KEPT_LOG.format(folder=path_word(os.path.join(turn.place.top, *folder.split("/"))))
    main = os.path.dirname(turn.place.top)
    if loop_paths.run_git(main, "show-ref", "--verify", "--quiet", f"refs/heads/loop/{name}")[0] != 1 \
            and not merged(main, f"refs/heads/loop/{name}"):
        return BRANCH.format(main=path_word(main), name=clean_text(name))
    ident = turn.held.get(f"{split}/status.json")
    status = json.loads(turn.store.contents([ident])[ident]) if ident else {}
    return STOP if live_claim(status, name) else ""


def renamed(turn, folder):
    """Return the feature folder that holds what lay in the one that was taken away, or ''. One with a program record
    of its own is another feature's."""
    count = {}
    for name, data in turn.disk.items():
        new = feature_of(name)
        if data and new and new != folder and blob_id(data) == turn.held.get(folder + name[len(new):]):
            count[new] = count.get(new, 0) + 1
    fit = [new for new in count if not any(kind(name) == "program" for name in under(turn.held, new))]
    return max(sorted(fit), key=count.get, default="")


def followed(turn, folder, new):
    """Return the changes that have the copy hold a renamed folder's records under its new name: the program's own as
    the copy has them, the rest as it lies there. An approval is given anew: it was for the other name."""
    names = [name for name in under(turn.held, folder) if name not in turn.disk]
    program = {name: turn.held[name] for name in names
               if kind(name) == "program" and not name.endswith("/approval.json")}
    kept = turn.store.contents(program.values()) if program else {}
    changes = {new + name[len(folder):]: kept[ident] for name, ident in program.items()}
    changes.update({name: turn.disk[name] for name in under(turn.disk, new)
                    if kind(name) != "program" and turn.disk[name] is not None})
    return {**dict.fromkeys(names), **changes}


def settled(turn, gone):
    """Have the copy go by what a person's commits took away or renamed; return (the lines that say so, what is said of
    folders that come back because their run is open)."""
    if not gone or not turn.now:
        return [], ""
    past, said, more, changes = Past(turn), [], "", {}
    whole = {folder for folder in map(feature_of, gone) if folder and past.folder_away(folder)}
    for folder in sorted(whole):
        old = clean_text(folder.partition("/")[2])
        if end := still_open(turn, folder):
            more += OPEN.format(old=old, end=end)
        elif new := renamed(turn, folder):
            changes.update(followed(turn, folder, new))
            said.append(RENAMED.format(old=old, new=clean_text(new.partition("/")[2])))
        else:
            changes.update(dict.fromkeys(name for name in gone if feature_of(name) == folder))
            said.append(REMOVED.format(old=old))
    changes.update({name: None for name in gone if feature_of(name) not in whole and past.file_away(name)})
    if changes:
        turn.save(changes)
        turn.held = turn.store.listed()
    return said, more


def stashed(turn, why):
    """Refuse to put back what lies in a stash that was made at the commit the records stand on: it could not be
    popped any more, and it may hold a person's newest words."""
    top = turn.place.top
    if not why or not commit_of(top, "refs/stash"):
        return

    def names(verb, *words):
        """Return the paths git lists; none where it can't."""
        code, out, _ = loop_paths.run_git(top, verb, "-z", "--name-only", *words)
        return set(out.split("\0")) if code == 0 else set()
    if loop_paths.run_git(top, "rev-parse", "--verify", "refs/stash^1")[1] != turn.now:
        return
    held = names("diff", "--no-renames", "refs/stash^1", "refs/stash") | names("ls-tree", "-r", "refs/stash^3")
    if found := sorted(held & set(why)):
        raise Unvouched(STASHED.format(top=top, word=path_word(top), names=clean_text(", ".join(found[:5]))))
