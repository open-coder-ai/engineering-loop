"""The records inside a project, held against the copy the loop's home keeps of them (records_witness_store).

A sweep over a whole project reaches `.engineering-loop/` too, so no record there is believed on its own word. What only
the program writes goes into the copy first and into the folder then: a difference is never the loop's, and is put back.
What a person or an agent writes may change, and comes back only when it is gone. `held` looks before a step reads;
`seen` also takes what people and agents wrote. All return the words that say what was put back, or ''. Records that lie
elsewhere have no copy and are written as they always were. `home` is the loop's home."""
import os

import loop_paths
import records_witness_gone as gone
import records_witness_past as past
from records_witness_files import (
    bytes_of, kind, on_disk, place_of, put_file, run_of, run_there, trusted, unknown,
)
from records_witness_said import NOTE, OLDER, UNKNOWN, answer, recased, respelled, set_anew, words
from records_witness_store import HINT, RECORDS, Unvouched, blob_id

LINKED = "not a plain file"
SETTINGS = "notes.config"  # beside the copy: the settings of the records' own git
SWEPT = "{name} was changed while the step was at work, and was put back; run the step again"
TWICE = "another step wrote {name} in the meantime, so nothing was written; run the step again"


def begun(home, path):
    """Say whether a copy of the records a path belongs to was ever made: it is there, or the records name it."""
    place = place_of(home, path)
    return bool(place) and place.begun()


class Turn:
    """One look at the records, with the copy held for it."""

    def __init__(self, place, step):
        self.place, self.store, self.step = place, place.store, step
        self.lay, self.away, self.open = "", [], ""  # where what lay there is kept; what records_witness_gone says
        self.disk = on_disk(place.top)
        self.git = os.path.join(place.top, ".git")
        self.hint = os.path.join(self.git, HINT)
        self.refs = self.opened()
        made = past.ready(place.top, place.ident)
        if made and (settings := bytes_of(os.path.join(self.store.folder, SETTINGS))):
            put_file(self.git, "config", settings)
            loop_paths.ANCHORS.pop(os.path.realpath(place.top), None)  # this step wrote it; git's guard reads it anew
        noted = (bytes_of(self.hint) or b"").decode("ascii", "replace").strip()
        self.held = self.store.listed() if RECORDS in self.refs else {}
        self.twins = respelled(place, self.held, self.disk)  # the program's own get their letters back
        if new := recased(place, self.held, {name: one for name, one in self.twins.items()
                                             if kind(name) in ("written", "working")}):
            self.save(new)
            self.held = self.store.listed()
        if RECORDS in self.refs and self.store.newer(noted, self.refs[RECORDS]) and self.differing():
            raise Unvouched(OLDER.format(top=place.top, path=self.store.folder, names=", ".join(trusted(self.disk)))
                            + NOTE.format(hint=self.hint))
        self.was, self.now, self.history = past.look(self.store, self.refs, place.top, made)

    def opened(self):
        """Return the copy's refs; a copy that is not there is made only where there is nothing to believe."""
        refs = self.store.refs() if self.store.there() else {}
        if RECORDS not in refs:
            if there := unknown(self.disk) or [f".git/{HINT}"] * os.path.lexists(self.hint):  # it names a lost copy
                raise Unvouched(UNKNOWN.format(top=self.place.top, names=", ".join(there)))
            if not self.store.there():
                self.store.make()
        return refs

    def save(self, changes):
        """Commit changes to the copy, after its last commit."""
        self.store.save(self.step, changes, self.refs.get(RECORDS))
        self.refs[RECORDS] = self.store.refs()[RECORDS]

    def differing(self):
        """Return {name: why} of every record that is not as the loop left it."""
        why = {}
        for name in {*self.held, *self.disk}:
            data = self.disk.get(name)
            if kind(name) == "working":
                if name in self.held and not run_there(self.place.top, name):
                    why[name] = "gone"
                continue
            if name not in self.held and kind(name) != "program":
                continue
            if name not in self.disk:
                why[name] = "gone"
            elif data is None:
                why[name] = LINKED
            elif name not in self.held:
                why[name] = "not written by the loop"
            elif kind(name) != "written" and blob_id(data) != self.held[name]:
                why[name] = "changed"
        return why

    def put_back(self):
        """Put every record back that is not as the loop left it; return {name: why}. Nothing on the first look."""
        if RECORDS not in self.refs:
            return {}
        why = self.differing()
        gone.stashed(self, why)
        if lost := [name for name, one in why.items() if one == "gone"]:
            self.away, self.open = gone.settled(self, lost)
            why = self.differing()
        if found := {name: self.disk[name] for name in why if self.disk.get(name) is not None}:
            self.lay = self.store.new_found()
            for name, data in found.items():
                put_file(self.lay, name, data)
        kept = self.store.contents(self.held[name] for name in why if name in self.held) if why else {}
        for name in sorted(why):
            data = kept[self.held[name]] if name in self.held else None
            if name in self.twins:
                put_file(self.place.top, name, None)  # or it would keep the other letters
                self.disk.pop(self.twins[name], None)
            put_file(self.place.top, name, data)
            self.disk.pop(name, None)
            if data is not None:
                self.disk[name] = data
        return why

    def taken(self):
        """Put what people and agents wrote into the copy, and on the first look all that is there."""
        first = RECORDS not in self.refs
        new = {name: data for name, data in self.disk.items() if data is not None
               and (first or kind(name) != "program") and blob_id(data) != self.held.get(name)
               and (kind(name) != "working" or run_of(name) + "spec.md" in self.disk)}  # a small run keeps its own
        new.update({name: None for name in self.held if kind(name) == "working" and name not in self.disk})
        if new or first:
            self.save(new)
        settings = bytes_of(os.path.join(self.git, "config"))
        if settings and settings != bytes_of(os.path.join(self.store.folder, SETTINGS)) \
                and not loop_paths.config_refusal(self.place.top):  # a name or a remote set for the notes alone
            put_file(self.store.folder, SETTINGS, settings)

    def noted(self):
        """Name the copy's commit in the records, so that an older copy is known for one."""
        tip = self.refs[RECORDS].encode("ascii") + b"\n"
        if bytes_of(self.hint) != tip:
            put_file(os.path.dirname(self.hint), HINT, tip)


def looked(home, path, step="", edit=None, later=False):
    """Hold the copy for one turn: put back what must be, take what may change when only a step is named, and make the
    change edit(turn, name, what was put back) returns, {name: bytes or None}, in the copy before the folder. Return the
    words, or None for records that have no copy. `later`: they wait for the next look, as nobody hears them now."""
    place = place_of(home, path)
    if place is None:
        return None
    if not step and not place.begun() and not unknown(on_disk(place.top)):
        return ""  # nothing there to believe yet: a look leaves no trace
    with place.store.turn():
        turn = Turn(place, step or "a look")
        first, back, anew = RECORDS not in turn.refs, turn.put_back(), set_anew(turn)
        if first or step and not edit:
            turn.taken()
        turn.noted()
        changes = edit(turn, place.rel(path), back) if edit else {}
        if changes:
            turn.save(changes)
            for name, data in sorted(changes.items()):
                put_file(place.top, name, data)
            turn.noted()
        answer(place, path, {**turn.disk, **changes}, back)
        said = [*turn.away, words(place, back, turn.history, turn.lay, turn.open), anew]
        return place.store.told("\n".join(filter(None, said)), later)


def held(home, path, later=False):
    """Look at the records a path belongs to, before a step believes one."""
    return looked(home, path, later=later) or ""


def seen(home, path, step):
    """Look at them after a step, and take what people and agents wrote."""
    return looked(home, path, step) or ""


def write(home, path, text, step, was=None):
    """Write one program record; `was`: the text the step read, when it built on one."""
    def edit(turn, name, back):
        """Refuse a text that was built on a record that is not the one there now."""
        if name in back:
            raise Unvouched(SWEPT.format(name=name))
        if was is not None and (turn.disk.get(name) or b"") != was.encode("utf-8", "surrogateescape"):
            raise Unvouched(TWICE.format(name=name))
        data = text.encode("utf-8")
        return {} if turn.disk.get(name) == data else {name: data}
    said = looked(home, path, step, edit)
    if said is None:
        loop_paths.write_atomic(path, text)
    return said or ""


def append(home, path, line, step):
    """Add a line to a program record."""
    said = looked(home, path, step, lambda turn, name, _: {name: (turn.disk.get(name) or b"") + line.encode("utf-8")})
    if said is None:
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(line)
    return said or ""


def rename(home, path, new, step, act):
    """Have a folder of records moved by act(), which the copy knows of first."""
    def edit(turn, name, _):
        """Give what lies in the folder its new names."""
        there = {one: data for one, data in turn.disk.items() if one.startswith(name + "/") and data is not None}
        aim, old = turn.place.rel(new), (one for one in turn.held if one.startswith(name + "/"))
        turn.save({**dict.fromkeys(old), **{aim + one[len(name):]: data for one, data in there.items()}})
        act()
        turn.disk = on_disk(turn.place.top)
        return {}
    said = looked(home, path, step, edit)
    if said is None:
        act()
    return said or ""


def remove(home, path, step):
    """Take a record, or a folder of them, away for good."""
    said = looked(home, path, step, lambda turn, name, _: {
        one: None for one in {*turn.held, *turn.disk} if one == name or one.startswith(name + "/")})
    if os.path.isdir(path) and not os.path.islink(path):
        loop_paths.rmtree(path)
    elif os.path.lexists(path):
        os.remove(path)
    return said or ""
