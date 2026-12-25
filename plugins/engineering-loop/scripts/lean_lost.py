"""A run whose notes went away while it was open: what the records' own git and the loop's home hold is put back, the
rest is asked for or built again. Nothing here touches the project's own files."""
import os

import lean_open
import loop_features_reserve
import loop_paths
from lean_lost_place import UNTOUCHED, in_home, lost_place, place_back
from loop_features_git import in_git, lock_folder, prepare, settle
from loop_md import write_atomic

POINTS, SHOWN = ("points.md", "points.kept.md"), "shown.md"
JUDGED = ("reader", "answer", "end")  # the steps after the builder's words were read
SETUP = ("The loop's notes of run {name} are gone: {specs} {why}. " + UNTOUCHED + ", and the loop's home still holds "
         "the run: after this setup, NEXT goes on with it.")
BACK = ("Notes of run {name} were gone from {specs}. " + UNTOUCHED + ".\nPut back: {back}. What could not be is asked "
        "for below.\nDO: tell the person these lines, once.")
AGAIN = ("The loop's notes of run {name} are gone from {specs}, or a part of them. " + UNTOUCHED + ".\nDO: run NEXT: "
         "it puts back what the loop's home holds and says what else is needed.")
OLDER = ("the points of run {name} are gone, and the version that began it kept no copy. " + UNTOUCHED +
         "; end this run with `lean_step.py drop {name}`, then start a new one")


def held(repo, name):
    """Return (the project's paths, the run's folder) of an open run the loop's home holds, else None."""
    try:
        paths = loop_paths.locate(repo)
    except loop_paths.NotSet:
        return None
    folder = in_home(paths["folder"], name)
    return (paths, folder) if folder else None


def missing(folder):
    """Return the files of the run's folder that its step reads and that are not there: the recorded points, and what
    the builder showed once that was judged."""
    import lean_record
    wanted = list(POINTS) if lean_record.get(folder, "points") else []
    wanted += [SHOWN] if lean_record.get(folder, "step") in JUDGED else []
    return [one for one in wanted if not os.path.isfile(os.path.join(folder, ".run", one))]


def lacks(paths, folder):
    """Say whether a note the run needs is not there."""
    return not (os.path.isfile(paths["settings"]) and loop_paths.feature_dir(paths, os.path.basename(folder))
                and os.path.isdir(os.path.join(folder, ".run"))) or bool(missing(folder))


def gone(repo, name, folder=False):
    """Return the step that says a run's notes are gone (`folder`: its whole folder), or ''. Nothing is written."""
    place, found = lost_place(repo), held(repo, name)
    place = place if place and in_home(place[0], name) else None
    if not place and (not found or not (loop_paths.feature_dir(found[0], name) is None if folder else lacks(*found))):
        return ""
    said = AGAIN.format(name=name, specs=lean_open.shown(place[0] if place else found[0]["specs"]))
    return f"{said}\nNEXT: {lean_open.q('next', name)}"


def keep_settings(spec, text):
    """Keep the settings' text that was seen at this step's start with the run, which goes by it."""
    import lean_record
    if lean_record.get(spec, "settings") != text:
        lean_record.put(spec, "settings", text)


def committed(paths):
    """Write the committed notes of this project that are no longer there; return whether any was."""
    if not os.path.isdir(paths["specs"]) or not in_git(paths):
        return False
    rel = os.path.relpath(paths["folder"], paths["specs"]).replace(os.sep, "/")
    out = loop_paths.run_git(paths["specs"], "ls-files", "-d", "-z", "--", rel)[1]
    names = sorted({one for one in out.split("\0") if one})
    for start in range(0, len(names), 100):
        loop_paths.must(paths, "put the notes back", "checkout-index", "-q", "--", *names[start:start + 100])
    return bool(names)


def settings_back(paths, folder):
    """Write the settings file the run was last seen with; return whether there was one."""
    import lean_record
    text = lean_record.get(folder, "settings")
    if not text:
        return False
    os.makedirs(paths["folder"], exist_ok=True)
    write_atomic(paths["settings"], text)
    settle(paths, [paths["settings"]], loop_paths.subject("onboard_settings", name=paths["project"]))
    return True


def folder_back(paths, folder):
    """Make the run's folder again, as its reservation made it."""
    split, name = os.path.dirname(folder), os.path.basename(folder)
    kind = "single" if os.path.basename(split) == "single" else "project"
    files = {os.path.join(split, loop_paths.SPLIT_FILE): f"kind: {kind}\n",
             os.path.join(folder, loop_paths.FEATURE_FILE): loop_features_reserve.TEMPLATE.format(name=name)}
    lock = lock_folder(paths)
    try:
        prepare(paths)
        os.makedirs(folder, exist_ok=True)
        lost = [path for path in files if not os.path.isfile(path)]
        for path in lost:
            write_atomic(path, files[path])
        settle(paths, lost, loop_paths.subject("reserved", project=paths["project"],
                                               name=f"{os.path.basename(split)}/{name}"))
    finally:
        loop_paths.unlock(lock)


def points_back(folder):
    """Write the recorded points where they are gone; return whether any was. Without what the builder showed, the
    run goes back to the building, whose step asks for it."""
    import lean_record
    lost = missing(folder)
    text = (lean_record.get(folder, "points") or {}).get("text")
    points = [one for one in lost if one in POINTS]
    if points and text is None:
        raise lean_open.Refused(OLDER.format(name=os.path.basename(folder)))
    for one in points:
        write_atomic(os.path.join(folder, ".run", one), text)
    if SHOWN in lost:
        lean_record.put(folder, "step", "build")
    return bool(points)


def back(repo, name):
    """Put a run's notes back; return (the words to print or '', why only a new setup goes on or '')."""
    git_back = place_back(repo, name)
    found = held(repo, name)
    if not found or not lacks(*found):
        return git_back, ""
    paths, folder = found
    specs, done = lean_open.shown(paths["specs"]), []
    if committed(paths):
        done.append("the notes that were committed")
    if not os.path.isfile(paths["settings"]):
        if not os.path.isdir(paths["specs"]) or not settings_back(paths, folder):
            why = "holds no settings" if os.path.isdir(paths["specs"]) else "is not there"
            return "", SETUP.format(name=name, specs=specs, why=why)
        done.append("the settings")
    if not loop_paths.feature_dir(paths, name):
        folder_back(paths, folder)
        done.append("the run's folder")
    os.makedirs(os.path.join(folder, ".run"), exist_ok=True)
    if points_back(folder):
        done.append("the points")
    said = BACK.format(name=name, specs=specs, back=", ".join(done) or "nothing")
    return f"{git_back}\n{said}" if git_back else said, ""
