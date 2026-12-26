"""`onboard.py remove [--notes]`: take the loop out of a project. It says first what goes and what stays, asks once,
and removes all of it or none. Never a person's commit, branch or code."""
import json
import os
import sys

import gate_hooks_remove
import loop_paths
import records_place
import records_setup
from onboard_undo import Undo

QUESTION = "Take these away? [y/N] "


def add(commands):
    """Add the command to onboard.py's parser. No abbreviation: the permission prompt reads the words as written."""
    sub = commands.add_parser("remove", help="take the loop's hooks, exclude line and saved link out of a project",
                              allow_abbrev=False)
    sub.add_argument("--notes", action="store_true", help="delete the notes folder inside the project too")
    sub.add_argument("--repo", default=".", help="the project folder (default: current directory)")
    sub.set_defaults(run=run)


def plan(repo, notes):
    """Return what a removal would take away and leave: {"hooks", "exclude", "links", "default", "notes", "takes",
    "leaves"}; nothing is changed."""
    found = {"hooks": [], "exclude": "", "links": [], "default": False, "notes": "", "takes": [], "leaves": []}
    root = loop_paths.production_root(repo)
    if root is None:
        return found
    main = records_place.main_root(root)
    found["hooks"], left = gate_hooks_remove.found(root)
    saved = loop_paths.read_links(loop_paths.home())
    projects = saved["projects"]
    entry = records_place.entry_of(saved, loop_paths.project_key(root), root)
    other = entry.get("root") not in (None, root, main) and os.path.isdir(entry["root"])
    if other:
        found["leaves"].append(f"the saved link this clone shares with the one at {entry['root']}")
    found["links"] = [key for key, one in projects.items()
                      if key == main or one.get("root") == main or one is entry and not other]
    specs = {projects[key].get("specs") for key in found["links"]} - {None}
    kept = {one.get("specs") for key, one in projects.items() if key not in found["links"]}
    found["default"] = saved.get("default") in specs - kept
    inside = os.path.join(main, records_place.FOLDER)
    exclude = records_setup.exclude_file(root)
    found["exclude"] = exclude if records_setup.has_line(exclude) else ""
    found["takes"] = [f"the git hook {path}" for path in found["hooks"]]
    if found["links"]:
        found["takes"].append(f"this project's link in {os.path.join(loop_paths.home(), 'repos.json')}")
    found["leaves"] += [f"the hook {path}: {why}" for path, why in left]
    if os.path.lexists(inside):
        why = ("it is a link" if os.path.islink(inside) else
               "the project's own commits hold it" if records_setup.tracked(loop_paths, main) else "")
        if notes and not why:
            found["notes"] = inside
            found["takes"].append(f"the notes folder {inside} with every record in it")
        else:
            found["leaves"].append(f"the notes folder {inside}" + (
                f": {why}" if why else " (--notes deletes it): a later setup will not take it over"))
    # the line that keeps the notes out of every commit goes only with them (or where there is no folder for it)
    if found["exclude"] and os.path.lexists(inside) and not found["notes"]:
        found["leaves"].append(f"the line {records_setup.LINE} in {exclude}: it keeps the notes out of your commits")
        found["exclude"] = ""
    elif found["exclude"]:
        found["takes"].append(f"the line {records_setup.LINE} in {exclude}")
    found["leaves"] +=[f"the notes repository {path} (outside the project)" for path in sorted(specs)
                        if os.path.realpath(path) != os.path.realpath(inside) and os.path.isdir(path)]
    found["leaves"].append("your commits, branches and code")
    found["leaves"].append(f"the loop's own folder {loop_paths.home()} and the plugin itself (claude plugin "
                           "uninstall engineering-loop@engineering-loop)")
    return found


def lines(found):
    """Return the plan as the lines a person reads."""
    return "\n".join(["takes away:", *(f"  - {one}" for one in found["takes"]),
                      "leaves:", *(f"  - {one}" for one in found["leaves"])])


def said(folder, words):
    """Return the sentences the permission prompt of a removal adds: what the words, run in folder, take and leave."""
    repo = "."
    for index, word in enumerate(words):
        if word == "--repo" and index + 1 < len(words):
            repo = words[index + 1]
        elif word.startswith("--repo="):
            repo = word[len("--repo="):]
    path = os.path.join(folder, os.path.expanduser(repo))
    try:
        if words[0] == "git-hooks":
            ours, left = gate_hooks_remove.found(path)
            found = {"takes": ours, "leaves": [f"{one}: {why}" for one, why in left]}
        else:
            found = plan(path, "--notes" in words)
    except (loop_paths.Unreadable, loop_paths.NotSet, OSError) as error:
        return f"What it takes away cannot be listed ({error}); Deny and run it in your own terminal."
    return (f"It takes away: {'; '.join(found['takes']) or 'nothing'}. "
            f"It leaves: {'; '.join(found['leaves']) or 'nothing'}.")


def yes():
    """Ask the one question; anything but yes, and no terminal to ask in, is no."""
    try:
        return input(QUESTION).strip().lower() in ("y", "yes")
    except EOFError:
        return False


def apply(found):
    """Take away what the plan names, all of it or none (the notes folder last: it cannot be written back)."""
    undo = Undo()
    try:
        held = gate_hooks_remove.remove(found["hooks"])
        undo.add("the git hooks", lambda: gate_hooks_remove.put_back(held))
        if found["exclude"]:
            undo.restore_file("the project's .git/info/exclude", found["exclude"])
            with open(found["exclude"], "rb") as handle:
                rows = handle.read().splitlines(keepends=True)
            with open(found["exclude"], "wb") as handle:
                handle.write(b"".join(row for row in rows if row.strip() != records_setup.LINE.encode()))
        if found["links"]:
            path = os.path.join(loop_paths.home(), "repos.json")
            undo.restore_file("the saved links", path)
            saved = loop_paths.read_links(loop_paths.home())
            saved["projects"] = {key: one for key, one in saved["projects"].items() if key not in found["links"]}
            if found["default"]:
                saved.pop("default", None)
            loop_paths.write_atomic(path, json.dumps(saved, indent=2, sort_keys=True) + "\n")
        if found["notes"]:
            doomed = f"{found['notes']}.removing-{os.getpid()}"
            os.rename(found["notes"], doomed)
    except (OSError, loop_paths.Unreadable) as error:
        failed = undo.rollback()
        print(f"onboard: nothing was removed: {error}" if not failed else
              f"onboard: stopped: {error}; not put back: {', '.join(failed)}", file=sys.stdout)
        return 1
    if found["notes"]:
        try:
            loop_paths.rmtree(doomed, ignore_errors=False)
        except OSError as error:
            print(f"onboard: the rest is removed, but delete {doomed} yourself: {error}")
            return 1
    print("onboard: removed")
    return 0


def run(args):
    """Say what goes and what stays, ask once (an agent's shell: the person's Allow was the question), and remove."""
    try:
        found = plan(args.repo, args.notes)
    except (loop_paths.Unreadable, loop_paths.NotSet) as error:
        print(f"onboard: stopped, nothing was removed: {error}", file=sys.stderr)
        return 2
    if not found["takes"]:
        print("onboard: nothing to remove here")
        return 0
    import check_backlog  # here: only this command asks who is running it
    if gate_hooks_remove.refused("onboard.py", "remove", args.words):
        return 1
    print(lines(found))
    if not check_backlog.agent_signal() and not yes():
        print("onboard: nothing was removed")
        return 1
    return apply(found)
