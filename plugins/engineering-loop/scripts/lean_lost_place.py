"""The folder of notes inside a project when it, or its git folder, is gone: made again with the id the loop's home
knows, as long as the home can vouch for every file there. And the runs whose notes another folder would leave
behind."""
import hashlib
import os

import lean_kept
import lean_open
import lean_runs
import loop_paths
import records_place
import records_setup
import records_start
from gate_base import git
from loop_features_git import settle
from loop_md import clean_text

UNTOUCHED = "The work on the branch loop/{name} is untouched"
OTHERS = ("the loop's notes of run {name} are gone, and {specs} now holds files the loop can't vouch for ({file}), so "
          "nothing in it is read. " + UNTOUCHED + ". A person moves that folder away, then NEXT goes on")
GIT = ("The loop's notes in {specs} had lost their git folder, and their history with it. The files are as the loop "
       "left them; the git folder is made again.\nDO: tell the person this, once.")
OPEN = ("a small run is open and its notes lie in {specs}: {names}. Another folder now would leave them behind, so "
        "nothing was changed. Finish it first (`{go}`) or end it (`{drop}`)")
NOTED = "lean_notes"  # the record's key: how the notes inside a project stood after the last step


def in_home(under, name):
    """Return the folder of an open run the loop's home holds below a folder, else None."""
    import lean_record  # here: the record loads the gate's own modules
    for folder in lean_record.runs() if name else ():
        if folder.startswith(os.path.realpath(under) + os.sep) and os.path.basename(folder) == name \
                and not lean_runs.dropped(folder) and "over" not in (lean_record.get(folder, "pr") or {}):
            return folder
    return None


def lost_place(repo):
    """Return (the folder inside the project, its id) when the loop's home knows a folder there and what stands there
    now is not that folder; else None."""
    main, projects = records_place.main_root(repo), loop_paths.load()["projects"]
    place, own = os.path.join(main, records_place.FOLDER), projects.get(main) or {}
    if not own.get("id") or not records_place.same(own.get("specs", ""), place) \
            or records_place.standing(projects, main)[0] not in (records_place.FREE, records_place.TAKEN):
        return None
    return place, own["id"]


def listed(place):
    """Return {path in the notes: hash} of every file there but git's own and the runs' working files; a link has the
    hash ''."""
    found = {}
    for top, folders, files in os.walk(place):
        links = [name for name in folders if os.path.islink(os.path.join(top, name))]
        folders[:] = [name for name in folders if name not in (".git", ".run") and name not in links]
        for path in (os.path.join(top, name) for name in [*files, *links]):
            data = None if os.path.islink(path) else loop_paths.regular_bytes(path, place)
            found[os.path.relpath(path, place).replace(os.sep, "/")] = \
                "" if data is None else hashlib.sha256(data).hexdigest()
    return found


def noted(repo):
    """Keep in the loop's home how the notes inside the project stand after a step."""
    if records_place.held_here(loop_paths, repo):
        place = os.path.join(records_place.main_root(repo), records_place.FOLDER)
        now = listed(place)
        if lean_kept.held(NOTED, place) != now:
            lean_kept.keep(NOTED, place, now)


def others(place):
    """Return a file at the lost place that the loop's home cannot vouch for, or ''. Its settings may have changed:
    that is shown line by line; a run's working files are believed by nobody."""
    if os.path.lexists(place) and (os.path.islink(place) or not os.path.isdir(place)):
        return records_place.FOLDER
    if os.path.lexists(os.path.join(place, ".git")):
        return ".git"
    was, settings = lean_kept.held(NOTED, place) or {}, loop_paths.SETTINGS
    return next((name for name, now in sorted(listed(place).items())
                 if not now or was.get(name) != now and not (name in was and name.split("/")[1:] == [settings])), "")


def place_back(repo, name):
    """Make the folder inside, or only its git folder, again with the id it had, when it is gone; return the words
    that say so, or ''. Files nobody can vouch for stop an open run."""
    import lean_record
    lost = lost_place(repo)
    if not lost:
        return ""
    (place, ident), folder = lost, in_home(lost[0], name)
    known = folder and lean_record.get(folder, "settings")
    there = os.path.isdir(place) and bool(listed(place))
    if file := others(place):
        if not known:
            return ""  # the card says that nothing in it is read
        raise lean_open.Refused(OTHERS.format(name=name, specs=lean_open.shown(place), file=clean_text(file)))
    if not known and not there:
        return ""
    records_setup.keep_out(repo)
    if why := records_setup.new_repository(loop_paths, place, True, ident):
        raise lean_open.Refused(why)
    if not there:
        return ""
    paths = loop_paths.locate(repo)
    settle(paths, [os.path.join(place, one) for one in listed(place)],
           loop_paths.subject("onboard_settings", name=paths["project"]))
    return GIT.format(specs=lean_open.shown(place))


def left_behind(repo, path):
    """Return why another folder cannot be taken for the notes now: a small run is open that would not find its own;
    else ''."""
    try:
        records_start.settle(repo)
        paths = loop_paths.locate(repo)
    except loop_paths.NotSet:
        return ""
    if records_place.same(os.path.realpath(paths["specs"]), os.path.realpath(path)):
        return ""
    import lean_record
    branches = set(git(repo, "for-each-ref", "--format=%(refname:short)", "refs/heads/loop").split())
    back = os.path.isdir(paths["specs"])  # a folder that is gone comes back only from the loop's home
    found = sorted({os.path.basename(one) for one in lean_record.runs() if f"loop/{os.path.basename(one)}" in branches
                    and in_home(paths["folder"], os.path.basename(one)) == one
                    and (back or lean_record.get(one, "settings"))})
    return OPEN.format(names=", ".join(found), specs=lean_open.shown(paths["specs"]),
                       go=lean_open.q("next", found[0]), drop=lean_open.q("drop", found[0])) if found else ""
