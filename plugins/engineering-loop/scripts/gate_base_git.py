"""The git readers and the specs-folder lookups of the loop gate."""
import os
import subprocess

import interpreter
import loop_paths
from gate_base_clock import CannotCheck


def git(repo, *args, check=True):
    """Return a git command's output, or None when it fails and check is off."""
    result = loop_paths.asked_git(repo, *args)
    if result.returncode != 0:
        if check:
            raise CannotCheck(f"git {' '.join(args)}: {result.stderr.strip()}")
        return None
    return result.stdout


def head_branch(repo):
    """Return the branch HEAD names ("" when detached): the full ref, so a tag of the same name cannot rename it.

    git symbolic-ref --short prints heads/loop/x when a tag loop/x exists, which no loop/ test would match.
    """
    ref = (git(repo, "symbolic-ref", "--quiet", "HEAD", check=False) or "").strip()
    return ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref



def names(output):
    """Return the paths in NUL-separated git output."""
    return [name for name in (output or "").split("\0") if name]



def item_number(name):
    """Return the spec number of a legacy loop/[nnn]-[slug] item run; a named feature has none, so is not judged."""
    found = loop_paths.SPEC_FOLDER.match(name)
    if not found:
        raise CannotCheck(f"loop/{name} is an item run on a named branch: its project tests lock is not judged yet")
    return int(found.group(1))


def spec_folder(paths, name):
    """Return the spec folder of the run on loop/[name]: a layout-2 feature by name, a layout-1 spec by number."""
    try:
        layout = loop_paths.layout_of(paths["folder"])
        if layout == 2:
            return loop_paths.feature_dir(paths, name)
    except loop_paths.NotSet as error:
        raise CannotCheck(str(error)) from error
    number = loop_paths.SPEC_FOLDER.match(name)
    return loop_paths.spec_dir(paths, number.group(1)) if number else None


def specs_paths(repo):
    """Return where this production repo's specs live, or stop the check when nobody has said."""
    try:
        return loop_paths.resolve(repo)
    except loop_paths.NoSpecs as error:
        script = os.path.abspath(loop_paths.__file__)
        root = interpreter.path_word(loop_paths.production_root(repo) or repo)
        raise CannotCheck(f"{str(error).partition(';')[0]}; stop and ask the person to run this in their own "
                          "terminal (not the agent): "
                          + interpreter.script_command(script, "set --repo", root,
                                                       "--specs <folder of their specs repo>")) from error
    except loop_paths.NotSet as error:
        raise CannotCheck(str(error)) from error


def committed_file(folder, name):
    """Return the bytes of a file of the specs repo as committed at HEAD (name is relative to folder), else None."""
    try:
        done = loop_paths.run_in(folder, ["show", f"HEAD:./{name}"], capture_output=True, check=False, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def subprocess_ok(repo, *args):
    """Say whether a git command in the repo exits 0."""
    return git(repo, *args, check=False) is not None
