"""Copy a built fixture state for each sample, say how bash is given its script, and which samples apply on this system
(tools/skill_eval.py)."""
import os
import shutil

from skill_eval_commands import CannotCheck


def config_spelling(path):
    """Return the ways git's config may spell a path: as given, escaped as git writes a backslash and a quote, or with
    forward slashes."""
    return [path, path.replace("\\", "\\\\").replace('"', '\\"'), path.replace("\\", "/")]


def copy_state(template, state):
    """Copy a built fixture to a new state folder and point its origin remote at the copy's own origin.git. The
    template's config was written by build_state: a path with a backslash (Windows) is written escaped, so each
    spelling is replaced, and a copy that still names the template is refused, not left pushing to it. A push's
    quarantine folder is no state: git may still be removing it, where a copy would find it gone half-way."""
    shutil.copytree(template, state, symlinks=True, ignore=shutil.ignore_patterns("tmp_objdir-*"))
    config = os.path.join(state, "work", ".git", "config")
    with open(config, encoding="utf-8") as handle:
        text = handle.read()
    for old, new in zip(config_spelling(os.path.join(template, "origin.git")),
                        config_spelling(os.path.join(state, "origin.git"))):
        text = text.replace(old, new)
    if any(spelling in text for spelling in config_spelling(os.path.join(template, "origin.git"))):
        raise CannotCheck(f"cannot check: the copy of {template} still names the template's origin")
    with open(config, "w", encoding="utf-8") as handle:
        handle.write(text)


def script_argv(shell, script, folder):
    """Return the command that runs a sample's bash script from a file written in folder (outside the work tree), not
    from `bash -c`: on Windows bash reads its command line through the C runtime's rules, which take a backslash
    off a `\\n` before the script sees it."""
    path = os.path.join(folder, "sample.sh")
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(script)
    return [shell, "--noprofile", "--norc", path.replace("\\", "/")]


PLATFORMS = ("posix", "windows")
OPTIONAL = ("platforms", "why")


def platform_here():
    """Return the name of the kind of system this is, as a sample's `platforms` field names it."""
    return "windows" if os.name == "nt" else "posix"


def sample_shape_ok(sample, required):
    """Say whether a sample holds exactly its required keys as texts, and, if it limits its platforms, both `platforms`
    (a list of names) and `why` (a text that says why): a sample is never limited without a reason."""
    if not isinstance(sample, dict):
        return False
    extra = set(OPTIONAL) & set(sample)
    if set(sample) - extra != set(required) or not all(isinstance(sample[key], str) for key in required):
        return False
    if not extra:
        return True
    platforms, reason = sample.get("platforms"), sample.get("why")
    return (extra == set(OPTIONAL) and isinstance(platforms, list) and bool(platforms)
            and all(name in PLATFORMS for name in platforms) and isinstance(reason, str) and bool(reason.strip()))


def applies_here(sample):
    """Say whether a sample is meant for this system: one with no `platforms` is meant for every system."""
    return "platforms" not in sample or platform_here() in sample["platforms"]


def here(case):
    """Return the case with only the samples that apply on this system; a sample that does not is never graded, so it
    is never counted as a pass (see not_applicable)."""
    return {**case, "samples": {name: [s for s in samples if applies_here(s)] if isinstance(samples, list) else samples
                                for name, samples in case["samples"].items()}}


def not_applicable(cases):
    """Return one line for each sample of the cases that does not apply on this system, with its reason."""
    return [f"{case['id']}: samples.{name}[{index}] not applicable: {sample['why']}"
            for case in cases for name, samples in case["samples"].items() for index, sample in enumerate(samples)
            if not applies_here(sample)]


def print_not_applicable(cases):
    """Print the samples that do not apply on this system, each with its reason (nothing when every one does)."""
    for line in not_applicable(cases):
        print(line)
