"""Which of a clone's git hooks are the loop's own and unchanged, and their removal, all or nothing."""
import hashlib
import os
import re
import stat
import sys

import check_backlog
import loop_paths
import loop_paths_files
import person_step
import records_place
from gate_base import HOOK_VERSION, git, read
from gate_hooks import HOOK_CHECKS, HOOK_MARK, HOOK_SCRIPT

# the line that names the guard differs by install; only one plainly quoted word counts as written by the loop
GATE_LINE = re.compile(r"""(?m)^GATE=(?:[\w@%+=:,./-]+|'(?:[^'\n]|'"'"')*')$""")

EARLIER = frozenset((  # the sha256 of the hooks of versions 3 to 5, the guard's line left out
    "ed400e7b8e11151571b43fb6047eeb1ea7987453141ae7dd07992796e43e888f",
    "770df19e39fa7ecb4a2b391e7a86ce8da38995a513f65987a2b84bd8b474b146",
    "6cf00d6ea557e100f44b0091b786f9b597df643a158e604cf6f78148c2481cd1",
    "d17f621785ae9837681c3cc60a97407b98cca46abb77b9a49b3365322a3e052a",
    "20d921d4f5a36212ca55d8d6858562c07e11c33ee8a8706f42bacfd6a275f69c",
    "4c156415d3a76968e2f461262ea78412bbb228e078b67a53222fe08107eb86a3",
    "4e05e4885fa611c6c651508febb0ac047276bb680ada54c2c761c70c8b153232",
    "c0c9e807dc4d02e89e6f91eeabb86a439198231c0ebb0542abd0bda3ae611379",
    "16298dae749ca761d25e9843bddb752d074304a44a97c4a6a034cb4e8af4dfca",
    "67de1dd8ccc7be0af2d8c9e4f56bc84535ce843d1fc9cfbf650683648604cafa",
    "f55ca0921dfceb94e7fa8cfe2ffec2eaa0559dd6a8de8fa57754e0a8a771b01b",
    "c8efc6c72e81da19aeda3f63579e03fb42cf0b86d2ec07438e3fa8ca90ad22a1",
))


def shape(text):
    """Return the sha256 of a hook's text without the line that names the guard."""
    return hashlib.sha256(GATE_LINE.sub("GATE=", text).encode("utf-8", "surrogatepass")).hexdigest()


def current(name):
    """Return the shape of the hook this version writes under a name."""
    text = HOOK_SCRIPT.replace("__MARK__", HOOK_MARK).replace("__VERSION__", str(HOOK_VERSION))
    return shape(text.replace("__GATE__", "guard").replace("__ARGS__", HOOK_CHECKS[name]))


def left_why(path, name):
    """Return why the hook at a path stays, or '' when it is the loop's own, unchanged."""
    if os.path.islink(path) or not os.path.isfile(path):
        return "it is not a plain file"
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            text = handle.read()
    except (OSError, ValueError):
        return "it cannot be read"
    if HOOK_MARK not in text:
        return "not the loop's"
    return "" if shape(text) == current(name) or shape(text) in EARLIER else "changed since the loop wrote it"


def found(repo):
    """Return (the loop's unchanged hooks, [(another hook, why it stays)]) of this clone's own hooks folder; hooks in
    a folder core.hooksPath names are never removed (the loop writes none there)."""
    root = loop_paths.production_root(repo)
    if root is None:
        return [], []
    own = os.path.join(loop_paths_files.git_dirs(records_place.main_root(root), contained=False)[-1], "hooks")
    ours, left = [], []
    for name in HOOK_CHECKS:
        path = os.path.join(own, name)
        if os.path.lexists(path):
            why = left_why(path, name)
            left.append((path, why)) if why else ours.append(path)
    other = (git(root, "config", "--get", "core.hooksPath", check=False) or "").strip()
    if other:
        folder = os.path.normpath(os.path.join(root, os.path.expanduser(other)))
        for name in HOOK_CHECKS:
            path = os.path.join(folder, name)
            if path not in ours and HOOK_MARK in (read(path) or ""):
                left.append((path, "it is in the folder core.hooksPath names"))
    return ours, left


def said(folder, words):
    """Return the sentences the permission prompt adds: what the words, run in folder, remove and leave."""
    repo = "."
    for index, word in enumerate(words):
        if word == "--repo" and index + 1 < len(words):
            repo = words[index + 1]
        elif word.startswith("--repo="):
            repo = word[len("--repo="):]
    try:
        ours, left = found(os.path.join(folder, os.path.expanduser(repo)))
    except (loop_paths.NotSet, OSError) as error:
        return f"What it removes cannot be listed ({error}); Deny and run it in your own terminal."
    return (f"It removes: {'; '.join(ours) or 'nothing'}. "
            f"It leaves: {'; '.join(f'{path}: {why}' for path, why in left) or 'nothing'}.")


def put_back(held):
    """Write removed hooks back as they were, their permissions too."""
    for path, data, mode in held:
        with open(path, "wb") as handle:
            handle.write(data)
        os.chmod(path, mode)


def remove(paths):
    """Remove these files, all or none."""
    held = []
    try:
        for path in paths:
            with open(path, "rb") as handle:
                data = handle.read()
            mode = stat.S_IMODE(os.stat(path).st_mode)
            os.remove(path)
            held.append((path, data, mode))
    except OSError:
        put_back(held)
        raise


def refused(argv):
    """Say whether this is an agent's shell without the person's Allow, and print the refusal then: removing the
    loop's protection is a person's step."""
    signal = check_backlog.agent_signal()
    why = person_step.use_grant("loop_gate.py", argv) if signal else ""
    if why:
        print(person_step.refusal("git-hooks remove", signal, why))
    return bool(why)


def command(repo, argv):
    """Run `loop_gate.py git-hooks remove`; return the exit code."""
    if refused(argv):
        return 1
    ours, left = found(repo)
    try:
        remove(ours)
    except OSError as error:
        print(f"error: nothing was removed: {error}", file=sys.stderr)
        return 1
    for path in ours:
        print(f"removed {path}")
    for path, why in left:
        print(f"left {path}: {why}")
    if not ours and not left:
        print("git-hooks remove: there is no hook to remove")
    return 0
