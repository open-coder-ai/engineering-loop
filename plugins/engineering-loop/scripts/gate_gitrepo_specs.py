"""Judge a write in a specs repo: the loop's state files and the spec folders a name or a number is taken by."""
import gate_layout2
import gate_trust
import loop_paths
import os
from gate_base import SPECS_FILES, SPEC_STATE_FILES, STATE_FILES


def outside_run(path, specs, project, run):
    """Return why staging or committing a path in the specs repo is refused during a run: not the run's own folder."""
    relative = gate_trust.relative(path, specs).replace(os.sep, "/")
    if os.path.basename(path) in SPECS_FILES and os.path.dirname(path) == project:
        return [f"specs repo: {relative} is not changed during a run; a project's settings and claim stay as they are."]
    if ".run" in relative.split("/"):
        return [f"specs repo: {relative} is a working file; .run/ is never committed to the specs repo."]
    if path != run and not path.startswith(run + os.sep):
        folder = gate_trust.relative(run, specs).replace(os.sep, "/")
        if "$" in relative or "`" in relative:
            return [f"specs repo: cannot tell whether {relative} is inside this run's folder {folder}/: the command "
                    "does not settle that variable or substitution. Write the path out."]
        return [f"specs repo: {relative} is outside this run's folder {folder}/; stage and commit only that folder."]
    return []


def state_file(path, project, name=None):
    """Say whether a path is one of the loop's own state files of a project: the status, approval and tests lock files
    of its project/ folder, or the item.json, tests-lock.json and .run/run-log.jsonl of one of its spec folders (names
    compare casefolded)."""
    name = (name or os.path.basename(path)).casefold()
    folder = os.path.dirname(path)
    if gate_layout2.state_file(path, project, name):
        return True
    if name in STATE_FILES and folder.casefold() == os.path.join(project, "project").casefold():
        return True
    if name in SPEC_STATE_FILES:
        return os.path.dirname(folder) == project and os.path.basename(folder).casefold() != "project"
    spec = os.path.dirname(folder)
    return (name == "run-log.jsonl" and os.path.basename(folder).casefold() == ".run"
            and os.path.dirname(spec) == project)


def specs_projects(path):
    """Return the project folder a path is in when it lies inside a specs repo the person's settings name."""
    try:
        saved = loop_paths.load()
        named = [entry.get("specs") for entry in saved["projects"].values()] + [saved.get("default")]
    except loop_paths.NotSet:
        named = []
    found = []
    for top in sorted({os.path.realpath(os.path.expanduser(str(value)))
                       for value in (os.environ.get(loop_paths.ENV_SPECS), *named) if value}):
        relative = gate_trust.relative(path, top)
        if not relative.startswith("..") and os.sep in relative:
            found.append(os.path.join(top, relative.split(os.sep)[0]))
    return found


def number_in_use(path, projects):
    """Return the refusal for a write that makes a second spec folder with a number another folder of a project has."""
    for project in projects:
        relative = gate_trust.relative(path, project)
        first = relative.split(os.sep)[0]
        number = loop_paths.SPEC_FOLDER.match(first)
        if relative.startswith("..") or not number or os.path.isdir(os.path.join(project, first)):
            continue
        held = [name for found, name in loop_paths.numbered(project) if found == int(number.group(1))]
        if held:
            return [f"specs repo: {first} is a new spec folder, but {int(number.group(1)):03d} is already the number "
                    f"of {held[0]}: one number, one folder. Use the next spec number."]
    return []


def name_in_use(path, projects):
    """Return the refusal for a write that makes a second folder with a name another folder of a project has: a
    layout-1 spec number (number_in_use) or a layout-2 feature or split name, one folder for each, over every split."""
    found = number_in_use(path, projects)
    for project in dict.fromkeys(projects):
        found += gate_layout2.name_in_use(path, project)
    return found
