"""A stack of undo actions: onboarding is all-or-nothing, so every step records how to take back what it made."""
import os

import interpreter
import loop_paths
import records_place
import records_setup


class Undo:
    """Record how to undo each step; `rollback` runs them last first and returns what could not be undone."""

    def __init__(self):
        """Start with nothing to undo."""
        self.actions = []

    def add(self, label, action):
        """Record an action (a function with no arguments) that takes back what a step made."""
        self.actions.append((label, action))

    def remove_tree(self, label, path):
        """Record the removal of a folder (or file) this run made."""
        self.add(label, lambda: loop_paths.rmtree(path, ignore_errors=False) if os.path.isdir(path)
                 else (os.path.exists(path) and os.remove(path)))

    def restore_file(self, label, path):
        """Record a file's present bytes (or its absence), so its undo puts the file back as it was."""
        try:
            with open(path, "rb") as handle:
                before = handle.read()
        except FileNotFoundError:
            before = None

        def put_back():
            """Write the old bytes back, or remove a file that was not there."""
            if before is None:
                if os.path.exists(path):
                    os.remove(path)
                return
            with open(path, "wb") as handle:
                handle.write(before)
        self.add(label, put_back)

    def restore_exclude(self, specs, root):
        """Record the project's exclude file when these records go inside the project: git's own, in no commit."""
        if records_place.own_place(specs, records_place.main_root(root)):
            self.restore_file("the project's .git/info/exclude", records_setup.exclude_file(root))

    def rollback(self):
        """Undo every recorded step, last first, trying all of them; return the labels of those that failed."""
        failed = []
        while self.actions:
            label, action = self.actions.pop()
            try:
                action()
            except OSError as error:
                failed.append(f"{label} ({error})")
        return failed


def never_replace(settings, specs):
    """Stop when a settings file is at the place already: setup writes a new one and replaces none."""
    if os.path.lexists(settings):
        script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "loop_paths.py")
        link = interpreter.script_command(script, "set --specs", interpreter.path_word(specs.replace("\\", "/")))
        raise ValueError(f"{settings} is there already and is not replaced: to use it, link it with `{link}`, or "
                         "name another place with --specs <folder>")


def first_missing_parent(path):
    """Return the highest folder of a path that does not exist yet (what removing a made folder must remove)."""
    path, found = os.path.abspath(path), None
    while path and not os.path.exists(path):
        found, parent = path, os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return found
