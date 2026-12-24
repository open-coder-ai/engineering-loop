"""The patterns and state-file helpers of the specs-repo rules of the loop gate's judge."""
import loop_paths
import os
import re
from gate_base import (
    STATE_FILES,
)
from gate_base_clock import check_clock


SLUG = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*/(?!\.+$)[A-Za-z0-9_.-]+$")


EXCLUDING = re.compile(r"^:(?:[!^]|\(exclude\))")


PYTHON_WRITE = re.compile(r"""open\s*\([^)]*,\s*(?:mode\s*=\s*)?['"][rbt]*[wax+][^'"]*['"]"""
                          r"""|\bwrite_(?:text|bytes)\s*\("""
                          r"""|\.write\s*\(|\bjson\.dump\s*\(|\b(?:unlink|remove|rename|replace|truncate|rmtree|"""
                          r"""copyfile|copy|move)\s*\(""")


PYTHON_STRING = re.compile(r"""['"]([^'"\n]*[/\\][^'"\n]*)['"]""")


def state_parent(path):
    """Say whether a path is in a project/ folder or in a numbered spec folder, where the loop keeps its state files."""
    folder = os.path.basename(os.path.dirname(path)).casefold()
    return folder == "project" or bool(loop_paths.SPEC_FOLDER.match(folder))


def spec_run_log(path):
    """Say whether a path is a spec folder's .run/run-log.jsonl: its parent is .run and the folder above it holds a
    spec.md or an item.json. Only the run-log hook writes it, in any repo; a lookalike elsewhere is no one's state."""
    run = os.path.dirname(path)
    spec = os.path.dirname(run)
    return os.path.basename(run).casefold() == ".run" and any(
        os.path.isfile(os.path.join(spec, name)) for name in ("spec.md", "item.json"))


def held_state_files(top):
    """Return the real paths of the state files in project/ and numbered spec folders at or below a folder, looked for
    three folders down at most."""
    found = []
    for place, folders, names in os.walk(top):
        check_clock()  # a tree too big for the hook's time is a failed judging, never one with no state files
        if place[len(top):].count(os.sep) >= 3:
            folders[:] = []
        found += [os.path.normcase(os.path.realpath(os.path.join(place, name))) for name in names
                  if name in (*STATE_FILES, "item.json") and state_parent(os.path.join(place, name))]
        if len(found) > 200:
            break
    return found
