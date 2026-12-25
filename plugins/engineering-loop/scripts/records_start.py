"""What every start looks at where the records lie in the project: a project that was moved takes its records along, and
git must still leave them out."""
import json
import os

import close_witness
import gate_records
import interpreter
import lean_kept
import lean_runs
import loop_paths
import person_step
import records_place
import records_setup
from loop_md import clean_text

CAME = "This project lay elsewhere before: its notes in `.engineering-loop/` came with it."
ASK = ("`.engineering-loop/` here holds the notes of {old}, which is not there now, so I can't tell whether this "
       "project was moved or copied. Nothing was started.\n"
       "DO: ask the person which, and run nothing before they say it. They say moved: {moved}\n"
       "They say it is a copy, and the other may come back (this one gets notes of its own): {copied}\n"
       "NEXT: {again}")
SHOWN = ("git does not leave `.engineering-loop/`, the loop's own notes, out of this project{where}. Add "
         "the line `/.engineering-loop/` at the end of the project's .gitignore, or name another folder for the notes, "
         "then start again; nothing was started")
TRACKED = ("this project's own commits hold a `.engineering-loop`, the name of the loop's notes, so the two would mix: "
           "a person takes it out of the commits or names another folder for the notes; nothing was started")


def moved_paths(value, old, new):
    """Return a record with every path in the old records folder, as key or as text, put in the new one."""
    if isinstance(value, dict):
        return {moved_paths(key, old, new): moved_paths(one, old, new) for key, one in value.items()}
    if isinstance(value, list):
        return [moved_paths(one, old, new) for one in value]
    if isinstance(value, str) and (value == old or value.startswith(old + os.sep)):
        return new + value[len(old):]
    return value


def settle(root):
    """Save the new place of a project that was moved, and what the loop's home holds of its runs; return the words that
    say so, or ''."""
    main = records_place.main_root(root)
    if records_place.standing(loop_paths.load()["projects"], main)[0] != records_place.MOVED:
        return ""
    with loop_paths.exclusive(loop_paths.home(), "the accept record"):
        saved = loop_paths.read_links(loop_paths.home())
        state, entry = records_place.standing(saved["projects"], main)
        if state != records_place.MOVED:
            return ""  # another start has just done it
        old, new = os.path.join(entry["was"][-1], records_place.FOLDER), entry["specs"]
        held = close_witness.held()
        runs = {folder for name in ("lean", lean_kept.BEFORE, lean_runs.FROM) for folder in held.get(name, {})
                if folder.startswith(old + os.sep)}
        for folder in runs:
            for file_of in (lean_kept.store, lean_runs.from_file):
                if os.path.isfile(file_of(folder)):
                    os.replace(file_of(folder), file_of(moved_paths(folder, old, new)))
        commands = held.get("lean_commands", {})
        if entry["was"][-1] in commands:  # a project with no origin is known by its path
            commands[main] = commands.pop(entry["was"][-1])
        if held:
            person_step.write_file(close_witness.path(), moved_paths(held, old, new), gate_records.ACCEPT_RECORD)
        saved["projects"].pop(entry["was"][-1], None)
        saved["projects"][main] = entry
        loop_paths.write_atomic(os.path.join(loop_paths.home(), "repos.json"),
                                json.dumps(saved, indent=2, sort_keys=True) + "\n")
    return CAME


def marked(root):
    """Keep what tells the project's own folder from a copy, when it is another file than the one kept."""
    main = records_place.main_root(root)
    mark = records_place.mark_of(os.path.join(main, records_place.FOLDER))
    if mark is None or mark == loop_paths.load()["projects"].get(main, {}).get("mark"):
        return
    with loop_paths.exclusive(loop_paths.home(), "the accept record"):
        saved = loop_paths.read_links(loop_paths.home())
        state, own = records_place.standing(saved["projects"], main)
        if state == records_place.OURS and own.get("id") and own.get("mark") != mark:
            own["mark"] = mark
            loop_paths.write_atomic(os.path.join(loop_paths.home(), "repos.json"),
                                    json.dumps(saved, indent=2, sort_keys=True) + "\n")


def doubt(root, next_line):
    """Return the step that asks whether this project was moved or copied, where that can't be told, or ''.
    `next_line`: gives the run's own line, with more words."""
    main, projects = records_place.main_root(root), loop_paths.load()["projects"]
    if records_place.standing(projects, main)[0] != records_place.DOUBT or loop_paths.configured(root):
        return ""
    beside = interpreter.path_word(main.replace("\\", "/") + "-specs")
    return ASK.format(old=clean_text(records_place.twin(projects, main)), copied=next_line("--notes", beside),
                      moved=next_line("--moved"), again=next_line())


def moved_here(root):
    """Take the person's word that this project was moved here: the start that follows takes its notes over."""
    main = records_place.main_root(root)
    with loop_paths.exclusive(loop_paths.home(), "the accept record"):
        saved = loop_paths.read_links(loop_paths.home())
        old = records_place.twin(saved["projects"], main)
        if records_place.standing(saved["projects"], main)[0] == records_place.DOUBT:
            saved["projects"][old]["mark"] = records_place.mark_of(os.path.join(main, records_place.FOLDER))
            loop_paths.write_atomic(os.path.join(loop_paths.home(), "repos.json"),
                                    json.dumps(saved, indent=2, sort_keys=True) + "\n")


def unfit(root):
    """Return why no run may start with the records in this project, or ''. A lost exclude line is written again."""
    main = records_place.main_root(root)
    if not records_place.held_here(loop_paths, root):
        return ""
    if records_setup.tracked(loop_paths, main):
        return TRACKED
    records_setup.keep_out(root)
    if records_setup.left_out(loop_paths, main):
        return ""
    return SHOWN.format(where=shown_by(main))


def shown_by(main):
    """Return which line has git see the folder, as ` (file:line: pattern)`, or ''."""
    out = loop_paths.run_git(main, "check-ignore", "-v", "--no-index", "--", records_place.FOLDER)[1]
    where, _, _ = out.partition("\t")
    return f" ({clean_text(where)})" if where.strip() else ""


def begin(root):
    """Do both at a start: return (the words on a move or '', why nothing may start or '')."""
    if loop_paths.production_root(root) is None:
        return "", ""
    came = settle(root)
    marked(root)
    return came, unfit(root)
