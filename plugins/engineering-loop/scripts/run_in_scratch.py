"""The scratch copy in a verify checkout (`build/scratch`): the commit's own files beside the one the verifier broke.

A command of run_in_checkout.py that names the copy runs in it, as the project's own command runs in the project."""
import os
import posixpath
import re
import shlex
import shutil

import loop_paths
import suite_clone
from loop_md import is_build_output, stop
from onboard_rules import settings_commands

COPY = "build/scratch"
LABELS = ("Install", "Unit tests", "Integration tests", "End-to-end tests", "Lint / format / type check", "Rule tests")
TOP, START = ("-t", "--top-level-directory"), ("-s", "--start-directory")


def slashed(word):
    """Return a word with forward slashes where the system writes a path with others."""
    return word.replace(os.sep, "/")


def told(word):
    """Return a word as the copy's folder sees it when it names the copy (`build/scratch/tests` is `tests`, the copy
    itself `.`; an option's value after `=` too), else None."""
    option, sign, value = word.partition("=") if word.startswith("-") else ("", "", word)
    plain = posixpath.normpath(slashed(value))
    if plain == COPY:
        return f"{option}{sign}."
    return f"{option}{sign}{plain[len(COPY) + 1:]}" if plain.startswith(COPY + "/") else None


def command_in_copy(words, checkout):
    """Return the command as the copy's folder runs it, or None when no word names the copy.

    unittest's `-t .` goes where the tests folder is no package: with it Python refuses to import the folder, and the
    project's own command has none."""
    seen = [told(word) for word in words]
    if all(name is None for name in seen):
        return None
    if any(".." in re.split(r"[/=]", slashed(word)) for word in words):
        stop(f"{shlex.join(words)!r} leaves the scratch copy: name only paths under {COPY}")
    out = [word if name is None else name for word, name in zip(words, seen)]
    if seen[0] is not None:
        out[0] = "./" + out[0]  # a program of the copy, as ./gradlew is one of the project
    for at in range(len(out) - 2, 0, -1):
        start = next((out[n + 1] for n in range(len(out) - 1) if out[n] in START), "")
        if out[at] in TOP and out[at + 1] == "." and not os.path.isfile(os.path.join(checkout, start, "__init__.py")):
            del out[at:at + 2]
    return out


def fill(checkout, names):
    """Put every file of the commit that the copy lacks into it, and return the copy's folder; stop where a link would
    take a write out of it. What the verifier wrote there stays."""
    real, copy = os.path.realpath(checkout), os.path.join(os.path.realpath(checkout), *COPY.split("/"))
    for name in names:
        source, target = os.path.join(real, name), os.path.join(copy, name)
        if not name or slashed(name).startswith(COPY + "/") or os.path.lexists(target) or not os.path.lexists(source):
            continue
        refuse_a_way_out(copy, os.path.dirname(target))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(source, target, follow_symlinks=False)
    refuse_a_way_out(copy, copy)
    for folder, folders, files in os.walk(copy):
        for name in folders + files:
            if os.path.islink(os.path.join(folder, name)):
                refuse_a_way_out(copy, os.path.join(folder, name))
    return copy


def refuse_a_way_out(copy, path):
    """Stop when a path of the copy leads somewhere else through a link."""
    real = os.path.realpath(path)
    if real != copy and not real.startswith(copy + os.sep):
        stop(f"{path} is a link that leaves the scratch copy: nothing was run")


def files_of(checkout, tracked):
    """Return the checkout's own files: the tracked ones, or in a folder-mode copy all but build output."""
    if tracked is not None:
        return tracked
    found = [slashed(os.path.relpath(os.path.join(folder, name), checkout))
             for folder, _, names in os.walk(checkout) for name in names]
    return [name for name in found if not is_build_output(name)]


def settings_path(entry):
    """Return the settings file of the production repo a checkout's record entry names, or "". A dry run's sandbox is
    linked for this one read."""
    links, loop_paths.SANDBOX_LINKS = loop_paths.SANDBOX_LINKS, True
    try:
        return loop_paths.resolve(entry["repo"])["settings"]
    except (loop_paths.NotSet, KeyError, TypeError):
        return ""
    finally:
        loop_paths.SANDBOX_LINKS = links


def keys_kept(entry):
    """Return the keys the settings file of a checkout's production repo gives the tests."""
    return suite_clone.kept(settings_path(entry))


def project_commands(entry):
    """Return the commands, each as its words, that the settings file of the production repo a checkout's record entry
    names holds; [] when it has none."""
    settings = settings_path(entry)
    found = []
    for command in settings_commands(settings, LABELS) if settings else []:
        try:
            found.append(shlex.split(command))
        except ValueError:
            continue
    return found


def bare(words):
    """Return a command without unittest's `-t .`, which says nothing where the command starts in the top folder."""
    return [word for at, word in enumerate(words) if not (
        word in TOP and words[at + 1:at + 2] == ["."] or word == "." and words[at - 1] in TOP)]


def is_projects(words, commands, checkout=None):
    """Say whether the words are one of the project's commands. In the copy (its checkout given) a folder the command
    names may be a path below it, and the command may be given more paths of the copy, but no `@file` and no
    `NAME=value`. `python` and `python3` are the same."""
    def there(word):
        return not word.startswith(("-", "/", "@")) and "=" not in word and any(
            os.path.lexists(os.path.join(checkout, *place, word)) for place in ((), COPY.split("/")))

    words, *commands = [["python3", *one[1:]] if one[:1] == ["python"] else one for one in [words, *commands]]
    if words in commands or not checkout:
        return words in commands
    words = bare(words)
    return any(words[:1] == command[:1] and len(words) >= len(command) and all(
        word == own or word.startswith(own.rstrip("/") + "/") and there(word) for word, own in zip(words, command))
        and all(there(word) for word in words[len(command):]) for command in map(bare, commands))
