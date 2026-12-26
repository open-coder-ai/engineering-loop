"""What a look at the records does besides comparing them: names of another letter case, settings that were changed, and
what the readers of the step are given."""
import os

import loop_paths
import records_looked
from loop_md import clean_text
from records_witness_store import blob_id

LISTED = 4  # lines of changed settings that are said
SET = "The loop's settings ({names}) were changed since the last step: {lines}{more}. They count from now on."


def recased(place, held, disk):
    """Return the change that gives the copy's names the letter case they have now, {} for none: where the system calls
    both one file, a name of other letters is the same file, renamed and not lost."""
    gone = [name for name in held if name not in disk]
    now = {name.casefold(): name for name in disk} if gone else {}
    new = {name: now[name.casefold()] for name in gone
           if name.casefold() in now and os.path.lexists(os.path.join(place.top, *name.split("/")))}
    kept = place.store.contents(held[name] for name in new) if new else {}
    return {**dict.fromkeys(new), **{one: kept[held[name]] for name, one in new.items()}}


def set_anew(turn):
    """Take settings that are not the ones of the last look into the copy and return the words that say which lines are
    new, or '': anyone may write them, so they are believed, and never in silence."""
    found = {name: turn.disk[name] for name, blob in turn.held.items()
             if name.casefold().endswith("/" + loop_paths.SETTINGS) and turn.disk.get(name) is not None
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
                                            if name.casefold().rpartition("/")[2] in records_looked.PROGRAM})
    if back:
        records_looked.STAMPS[place.top] = None
