"""What a look at the records says, and what it does besides comparing them: names of other letters, settings that were
changed, and what the readers of the step are given."""
import os

import loop_paths
import records_looked
import records_witness_gone as gone
import records_witness_past as past
from interpreter import path_word
from loop_md import clean_text
from records_looked import fold
from records_witness_files import TRUSTED, kind
from records_witness_store import blob_id

MOST = 5  # names a line lists
BACK = "The loop's notes in {top} were not as the loop left them, and were put back: {names}."
KEPT = " What lay there is kept as files in {folder}."
LISTED = 4  # lines of changed settings that are said
SET = "The loop's settings ({names}) were changed since the last step: {lines}{more}. They count from now on."

UNKNOWN = ("the loop's home holds no copy of the notes in {top}, so it cannot say that these are the loop's: {names}. "
           "Nothing was changed. A person looks at them and takes them away; what they approved is then asked again")
OLDER = ("the loop's home holds an older state of the notes in {top} than the notes themselves (a home that came back "
         "from a backup?). Nothing was changed. A person puts the newer home back, or takes {path} away and these "
         "with it, so that they are made again: {names}")
NOTE = ". If no home was ever put back, a person deletes {hint} and runs the step again: the home's copy then counts"


def words(place, back, history, lay, more=""):
    """Return the line that says what was put back; `lay`: the folder that holds what lay there, or ''; `more`: what
    is to say of folders that came back though their removal was committed."""
    rows = sorted(back.items(), key=lambda row: (row[0].split("/")[-1] not in TRUSTED, row[0]))  # what counts, first
    names = [f"{clean_text(name.partition('/')[2] or name)} ({why})" for name, why in rows]
    rest = [f"and {len(names) - MOST} more"] if len(names) > MOST else []
    listed = [*(["their git history"] if history else []), *names[:MOST], *rest]
    said = BACK.format(top=place.top, names=", ".join(listed)) if listed else ""
    texts = any(why == "gone" and kind(name) == "written" for name, why in back.items())
    said += more or (gone.AWAY.format(top=path_word(place.top)) if texts else "")
    said += KEPT.format(folder=lay) if lay else ""
    return said + (history if history != past.LOST else "")


def respelled(place, held, disk):
    """Return {the name the copy holds: the one that lies there} of files that were only given other letters: where the
    system calls both one file, it was renamed and not lost."""
    gone_now = [name for name in held if name not in disk]
    now = {fold(name): name for name in disk if name not in held} if gone_now else {}
    return {name: now[fold(name)] for name in gone_now
            if fold(name) in now and os.path.lexists(os.path.join(place.top, *name.split("/")))}


def recased(place, held, new):
    """Return the change that gives the copy's names the letters they have now, {} for none."""
    kept = place.store.contents(held[name] for name in new) if new else {}
    return {**dict.fromkeys(new), **{one: kept[held[name]] for name, one in new.items()}}


def set_anew(turn):
    """Take settings that are not the ones of the last look into the copy and return the words that say which lines are
    new, or '': anyone may write them, so they are believed, and never in silence."""
    found = {name: turn.disk[name] for name, blob in turn.held.items()
             if fold(name).endswith("/" + loop_paths.SETTINGS) and turn.disk.get(name) is not None
             and blob_id(turn.disk[name]) != blob}
    if not found:
        return ""
    was, lines = turn.store.contents(turn.held[name] for name in found), []
    for name, data in sorted(found.items()):
        before = was[turn.held[name]].decode("utf-8", "replace").splitlines()
        lines += [clean_text(line)[:100] for line in data.decode("utf-8", "replace").splitlines()
                  if line.strip() and line not in before]
    turn.save(found)
    turn.held.update({name: blob_id(data) for name, data in found.items()})
    more = f" and {len(lines) - LISTED} more" if len(lines) > LISTED else ""
    return SET.format(names=", ".join(sorted(found)), lines="; ".join(lines[:LISTED]) or "lines were taken away",
                      more=more)


def answer(place, path, disk, back):
    """Have the readers of this step judge what the look found (records_looked). `back`: what was put back just now, so
    that the folder did not lie still."""
    records_looked.keep(place.names(path), {name: data for name, data in disk.items()
                                            if fold(name).rpartition("/")[2] in records_looked.PROGRAM})
    if back:
        records_looked.STAMPS[place.top] = None
