"""What loop_paths says when it refuses, and the commands those words tell a person to run."""
import os

import interpreter

CHANGED = ("specs repo: .git/config or .git/hooks of {top} changed after this step began, so no git runs in it. "
           "Something wrote a hook or a setting there (git runs them as you). To restore: look at "
           "`git -C {word} config --local --list` and `ls -la {hooks}`, remove what you did not put there, then run "
           "the step again. Nothing is restored for you.")
PLANTED = ("specs repo: {config} of {top} sets {key}, which the loop does not write and git does not write by itself "
           "(a setting can make git run a program or read another file), so no git command runs in it. To restore: "
           "remove that setting (`git config --file {word} --unset {key}`, or edit the file), look at `ls -la "
           "{hooks}`, then run the step again. If you need this setting, say so to whoever maintains the loop; "
           "nothing is restored for you.")


class Later:
    """A message made only when it is read: finding the python that starts here runs a process, and most callers of
    a path lookup never print why it failed."""

    def __init__(self, make):
        self.make = make

    def __str__(self):
        return self.make()


def script(name):
    """Return the path of a plugin script."""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), name)


def own_command(*words):
    """Return a command line of this script for a person to run."""
    return interpreter.script_command(script("loop_paths.py"), *words)


def planted(config, top, key, hooks):
    """Return PLANTED for a setting, the paths in its two commands written for this machine."""
    return PLANTED.format(config=config, word=interpreter.path_word(config), top=top, key=key,
                          hooks=interpreter.path_word(hooks))


def changed_message(top):
    """Return CHANGED for a specs repo, its two commands written for this machine."""
    return CHANGED.format(top=top, word=interpreter.path_word(top),
                          hooks=interpreter.path_word(os.path.join(top, ".git", "hooks")))


def folder_head(state):
    """Return the command that prints a folder-mode store's anchor."""
    return interpreter.script_command(script("folder_backend.py"), "--state", interpreter.path_word(state), "head")


def repair():
    """Return what a person does about unreadable saved links."""
    return ("a person repairs it: " + own_command("set --specs <folder of the specs repo>")
            + " moves the file aside and writes it afresh")
